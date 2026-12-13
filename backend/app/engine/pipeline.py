"""Five-stage deterministic scrutiny pipeline with persistent checkpoints and Celery execution."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.celery_app import celery_app
from app.core.database import SessionLocal
from app.core.storage import local_blob_path
from app.engine.cross_document import SUGGESTED_ACTIONS, verify_cross_document
from app.engine.gates import evaluate_gate_1
from app.engine.rules_loader import snapshot_rule_version
from app.engine.verifiers import (
    FindingCandidate,
    verify_boq_and_finance,
    verify_geometry_rules,
    verify_schedule_b,
    verify_three_way_reconciliation,
)
from app.engine.vision_assist import run_quality_and_vision_gate
from app.ingestion.extractors import DocumentExtractionResult, dispatch_extraction
from app.models.core import (
    BOQItem,
    CanonicalEntity,
    ChainageSegment,
    Document,
    DocumentPage,
    EntityLink,
    Finding,
    FindingEvidence,
    IngestionJob,
    Project,
    Revision,
    ScheduleDeviation,
)


def _map_doc_role(category: str, filename: str) -> str:
    fn = filename.lower()
    if category == "DPR":
        return "DPR"
    if category == "SCHEDULES":
        if "schedule_d" in fn or "schedule-d" in fn or "deviation" in fn:
            return "SCHEDULE_D"
        return "SCHEDULE_B"
    if category == "ALIGNMENT":
        return "ALIGNMENT"
    if category == "DRAWINGS":
        return "DRAWING"
    return category


def _checkable_record_count(category: str, ext_res: DocumentExtractionResult) -> int:
    """Count extracted records that a verification module can actually test."""
    if category == "BOQ":
        return len(ext_res.boq_items)
    valued = [e for e in ext_res.entities if e.chainage_m is not None or e.attributes]
    return len(valued) + len(ext_res.segments) + len(ext_res.deviations)


def execute_scrutiny_pipeline(db: Session, job_id: str) -> Dict:
    """Execute Stages 1-5 deterministically for a project revision, persisting real progress."""
    job = db.query(IngestionJob).filter(IngestionJob.id == job_id).first()
    if not job:
        raise ValueError(f"IngestionJob {job_id} not found")

    project = db.query(Project).filter(Project.id == job.project_id).first()
    revision = db.query(Revision).filter(Revision.id == job.revision_id).first()
    if not project or not revision:
        raise ValueError("Project or Revision missing for scrutiny job")

    documents = (
        db.query(Document)
        .filter(Document.revision_id == revision.id)
        .order_by(Document.uploaded_at.asc())
        .all()
    )

    job.status = "RUNNING"
    job.started_at = datetime.now(timezone.utc)
    job.total_files = len(documents)
    job.total_stages = 5
    job.stages_completed = 0
    job.files_processed = 0
    job.pages_processed = 0
    job.total_pages = sum(max(d.page_count, 1) for d in documents)
    job.current_stage = "STAGE_1_EXTRACTION"
    revision.gate1_status = "PENDING"  # A failed run must not keep an earlier verdict
    db.commit()

    # Clear prior derived scrutiny state for this revision before re-running cleanly
    db.query(Finding).filter(Finding.revision_id == revision.id).delete()
    db.query(EntityLink).filter(EntityLink.revision_id == revision.id).delete()
    db.query(CanonicalEntity).filter(CanonicalEntity.revision_id == revision.id).delete()
    db.query(ChainageSegment).filter(ChainageSegment.revision_id == revision.id).delete()
    db.query(BOQItem).filter(BOQItem.revision_id == revision.id).delete()
    db.query(ScheduleDeviation).filter(ScheduleDeviation.revision_id == revision.id).delete()
    db.commit()

    # Snapshot rule packs used
    snapshot_rule_version(db, project.rule_pack_id)
    snapshot_rule_version(db, "MORTH-SOR-BASELINE")
    db.commit()

    docs_by_id: Dict[str, Document] = {d.id: d for d in documents}
    pages_by_doc: Dict[str, List[DocumentPage]] = {}
    all_formula_errors: List[Dict] = []

    try:
        # ------------------------------------------------------------------
        # STAGE 1 & STAGE 2: EXTRACTION, QUALITY GATE & NORMALIZATION
        # ------------------------------------------------------------------
        for idx, doc in enumerate(documents, start=1):
            doc.extraction_status = "PROCESSING"
            db.commit()

            local_path = local_blob_path(db, doc.blob)
            ext_res = dispatch_extraction(local_path, doc.file_ext, doc.category, doc.original_filename)

            doc.page_count = ext_res.page_count
            doc.extraction_status = ext_res.status
            doc.extraction_error = ext_res.error_message
            doc.quality_flags = {
                "issues": ext_res.quality_issues,
                "checkable_records": _checkable_record_count(doc.category, ext_res),
            }

            # Refresh DocumentPage index
            db.query(DocumentPage).filter(DocumentPage.document_id == doc.id).delete()
            doc_pages: List[DocumentPage] = []
            for p_info in ext_res.pages:
                pg = DocumentPage(
                    document_id=doc.id,
                    page_number=p_info.page_number,
                    width_pt=p_info.width_pt,
                    height_pt=p_info.height_pt,
                    estimated_dpi=p_info.estimated_dpi,
                    char_count=p_info.char_count,
                    is_scanned_low_dpi=p_info.is_scanned_low_dpi,
                    is_empty=p_info.is_empty,
                    has_raster_table=p_info.has_raster_table,
                    text_excerpt=p_info.text[:1500],
                    metadata_json={"lines_count": len(p_info.lines_with_bbox)},
                )
                db.add(pg)
                doc_pages.append(pg)
            pages_by_doc[doc.id] = doc_pages

            src_role = _map_doc_role(doc.category, doc.original_filename)
            for ent in ext_res.entities:
                db.add(
                    CanonicalEntity(
                        project_id=project.id,
                        revision_id=revision.id,
                        source_document_id=doc.id,
                        source_page=ent.page_number,
                        source_bbox=ent.bbox,
                        source_role=src_role,
                        entity_type=ent.entity_type,
                        canonical_id=ent.canonical_id,
                        raw_identifier=ent.raw_identifier,
                        track=ent.track,
                        chainage_m=ent.chainage_m,
                        end_chainage_m=ent.end_chainage_m,
                        lat=ent.lat,
                        lon=ent.lon,
                        attributes={**ent.attributes, "snippet": ent.snippet},
                    )
                )

            for seg in ext_res.segments:
                db.add(
                    ChainageSegment(
                        project_id=project.id,
                        revision_id=revision.id,
                        source_document_id=doc.id,
                        source_page=seg.page_number,
                        source_bbox=seg.bbox,
                        source_type="ALIGNMENT" if doc.category == "ALIGNMENT" else ("SCHEDULE_B" if src_role == "SCHEDULE_B" else "DPR"),
                        track=seg.track,
                        start_chainage_m=seg.start_chainage_m,
                        end_chainage_m=seg.end_chainage_m,
                        stated_length_m=seg.stated_length_m,
                        tcs_id=seg.tcs_id,
                        description=seg.description,
                        geometry_coords=seg.geometry_coords,
                    )
                )

            for b_item in ext_res.boq_items:
                db.add(
                    BOQItem(
                        project_id=project.id,
                        revision_id=revision.id,
                        source_document_id=doc.id,
                        source_page=b_item.page_number,
                        source_row=b_item.row_number,
                        source_sheet=b_item.sheet_name,
                        source_bbox=b_item.bbox,
                        item_no=b_item.item_no,
                        description=b_item.description,
                        unit=b_item.unit,
                        is_lump_sum=b_item.is_lump_sum,
                        stated_quantity=b_item.stated_quantity,
                        stated_rate=b_item.stated_rate,
                        stated_amount=b_item.stated_amount,
                        verified_amount=b_item.stated_amount,
                        arithmetic_variance=Decimal("0.00"),
                        formula_error=b_item.formula_error,
                    )
                )

            for dev in ext_res.deviations:
                db.add(
                    ScheduleDeviation(
                        project_id=project.id,
                        revision_id=revision.id,
                        source_document_id=doc.id,
                        source_page=dev.page_number,
                        track=dev.track,
                        start_chainage_m=dev.start_chainage_m,
                        end_chainage_m=dev.end_chainage_m,
                        parameter=dev.parameter,
                        approved_value=dev.approved_value,
                        unit=dev.unit,
                        approval_reference=dev.approval_reference,
                        is_valid=True,
                        notes=dev.notes,
                    )
                )

            for ferr in ext_res.formula_errors:
                all_formula_errors.append(
                    {
                        "document_id": doc.id,
                        "sheet_name": ferr.sheet_name,
                        "cell_ref": ferr.cell_ref,
                        "row_number": ferr.row_number,
                        "formula": ferr.formula,
                        "error_token": ferr.error_token,
                        "page_number": 1,
                    }
                )

            job.files_processed = idx
            job.pages_processed += max(ext_res.page_count, 1)
            job.total_pages = max(job.total_pages, job.pages_processed)
            job.checkpoint_data = {"last_document": doc.original_filename}
            db.commit()

        job.stages_completed = 2
        job.current_stage = "STAGE_3_DETERMINISTIC_VERIFICATION"
        db.commit()

        # Reload persisted canonical entities, segments, deviations, and BOQ items
        entities = db.query(CanonicalEntity).filter(CanonicalEntity.revision_id == revision.id).all()
        segments = db.query(ChainageSegment).filter(ChainageSegment.revision_id == revision.id).all()
        deviations = db.query(ScheduleDeviation).filter(ScheduleDeviation.revision_id == revision.id).all()
        boq_items = db.query(BOQItem).filter(BOQItem.revision_id == revision.id).all()

        # Coordinate enrichment: propagate GIS alignment coords to matching entities if missing
        coord_lookup = {
            (e.track, e.canonical_id): (e.lat, e.lon)
            for e in entities
            if e.lat is not None and e.lon is not None
        }
        for e in entities:
            if (e.lat is None or e.lon is None) and (e.track, e.canonical_id) in coord_lookup:
                e.lat, e.lon = coord_lookup[(e.track, e.canonical_id)]

        candidates: List[FindingCandidate] = []

        # 3A: Three-way reconciliation
        recon_findings, links = verify_three_way_reconciliation(project, entities, segments, docs_by_id)
        candidates.extend(recon_findings)
        for left_id, right_id, l_status, delta in links:
            db.add(
                EntityLink(
                    revision_id=revision.id,
                    left_entity_id=left_id,
                    right_entity_id=right_id,
                    link_status=l_status,
                    chainage_delta_m=delta,
                )
            )

        # 3A-2: TCS schedules, structure lists, structure totals and cost summaries across documents
        candidates.extend(verify_cross_document(entities, segments, docs_by_id))

        # 3B: Schedule B continuity & arithmetic
        candidates.extend(verify_schedule_b(project, segments, docs_by_id))

        # 3C & 3E: IRC/MoRTH Geometry + Schedule-D Exemption Intelligence
        candidates.extend(verify_geometry_rules(project, entities, deviations, docs_by_id))

        # 3D: BOQ & Financial Audit
        candidates.extend(verify_boq_and_finance(boq_items, all_formula_errors, docs_by_id))

        job.stages_completed = 3
        job.current_stage = "STAGE_4_QUALITY_AND_BOUNDED_VISION"
        db.commit()

        # ------------------------------------------------------------------
        # STAGE 4: DIGITAL QUALITY & OPTIONAL BOUNDED VISION GATE
        # ------------------------------------------------------------------
        candidates.extend(run_quality_and_vision_gate(documents, pages_by_doc))

        # Missing core categories check (never silently ignore missing documents)
        present_cats = {d.category for d in documents}
        for req_cat in ("DPR", "SCHEDULES", "BOQ", "ALIGNMENT"):
            if req_cat not in present_cats:
                candidates.append(
                    FindingCandidate(
                        category="MISSING_DOCUMENT",
                        severity="MAJOR",
                        proof_class="UNABLE_TO_VALIDATE",
                        gate_1_blocker=False,
                        title=f"Missing Mandatory Package Category: {req_cat}",
                        description=f"No {req_cat} document has been uploaded for {revision.revision_label}. Cross-verification against {req_cat} cannot be completed.",
                        verification_method="Package Completeness Manifest Check",
                        extracted_value="0 documents",
                        expected_value=f"At least 1 {req_cat} document",
                    )
                )

        job.stages_completed = 4
        job.current_stage = "STAGE_5_CLASSIFICATION_AND_GATES"
        db.commit()

        # ------------------------------------------------------------------
        # STAGE 5: PERSIST FINDINGS, EVIDENCE PROVENANCE & GATE 1 STATUS
        # ------------------------------------------------------------------
        persisted_findings: List[Finding] = []
        stations = [e for e in entities if e.entity_type == "STATION" and e.lat is not None]
        for idx, cand in enumerate(candidates, start=1):
            f_code = f"FND-{revision.revision_label}-{idx:04d}"
            lat, lon = cand.lat, cand.lon
            if (lat is None or lon is None) and cand.chainage_m is not None and stations:
                nearest = min(stations, key=lambda e: abs(e.chainage_m - cand.chainage_m))
                if abs(nearest.chainage_m - cand.chainage_m) <= 60.0:
                    lat, lon = nearest.lat, nearest.lon
            action = SUGGESTED_ACTIONS.get(cand.category)

            finding = Finding(
                finding_code=f_code,
                project_id=project.id,
                revision_id=revision.id,
                category=cand.category,
                severity=cand.severity,
                proof_class=cand.proof_class,
                gate_1_blocker=cand.gate_1_blocker,
                title=cand.title[:255],
                description=f"{cand.description} Suggested action: {action}" if action else cand.description,
                rule_id=cand.rule_id,
                rule_version=cand.rule_version,
                clause_ref=cand.clause_ref,
                verification_method=cand.verification_method,
                extracted_value=cand.extracted_value,
                expected_value=cand.expected_value,
                track=cand.track,
                chainage_m=cand.chainage_m,
                lat=lat,
                lon=lon,
                financial_impact_inr=cand.financial_impact_inr,
                ai_assisted=cand.ai_assisted,
                ai_tainted=cand.ai_tainted,
                schedule_d_suppressed=cand.schedule_d_suppressed,
                fingerprint_sha256=cand.compute_fingerprint(),
                status="OPEN",
            )
            db.add(finding)
            db.flush()

            for ev in cand.evidences:
                db.add(
                    FindingEvidence(
                        finding_id=finding.id,
                        document_id=ev.document_id,
                        document_sha256=ev.document_sha256,
                        page_number=ev.page_number,
                        bbox=ev.bbox,
                        comparison_role=ev.comparison_role,
                        extracted_snippet=ev.extracted_snippet,
                        coordinates_available=(ev.bbox is not None),
                    )
                )
            persisted_findings.append(finding)

        gate1 = evaluate_gate_1(persisted_findings)
        revision.gate1_status = gate1["gate1_status"]

        job.stages_completed = 5
        job.current_stage = "COMPLETED"
        job.status = "COMPLETED"
        job.completed_at = datetime.now(timezone.utc)
        job.checkpoint_data = {
            "findings_count": len(persisted_findings),
            "gate1": gate1,
        }

        record_audit_event(
            db,
            user_id=job.started_by,
            user_role="SYSTEM",
            action="SCRUTINY_PIPELINE_COMPLETED",
            project_id=project.id,
            revision_id=revision.id,
            justification=f"5-stage deterministic scrutiny completed with {len(persisted_findings)} findings; Gate-1={gate1['gate1_status']}.",
            metadata_json=gate1,
        )
        db.commit()
        return {"job_id": job.id, "findings_count": len(persisted_findings), "gate1": gate1}

    except Exception as exc:
        db.rollback()
        job = db.query(IngestionJob).filter(IngestionJob.id == job_id).first()
        if job:
            job.status = "FAILED"
            job.error_message = str(exc)
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
        raise


@celery_app.task(name="dpr_sentinel.run_scrutiny", bind=True, max_retries=2)
def run_scrutiny_task(self, job_id: str) -> Dict:
    """Celery task wrapper for asynchronous DPR scrutiny."""
    db = SessionLocal()
    try:
        return execute_scrutiny_pipeline(db, job_id)
    finally:
        db.close()
