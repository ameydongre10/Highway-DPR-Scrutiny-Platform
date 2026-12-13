"""Scrutiny execution, SSE/polling progress, Schedule B, Schedule D, GIS, BOQ, and IRC Rules endpoints."""

import asyncio
import json
from decimal import Decimal
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.database import SessionLocal, get_db
from app.core.security import ALL_ROLES, require_roles
from app.engine.pipeline import execute_scrutiny_pipeline, run_scrutiny_task
from app.engine.rules_loader import list_all_rule_packs
from app.models.core import (
    BOQItem,
    CanonicalEntity,
    ChainageSegment,
    Document,
    Finding,
    IngestionJob,
    Project,
    Revision,
    ScheduleDeviation,
    User,
)
from app.schemas.api import ScheduleDeviationCreate

router = APIRouter(prefix="/scrutiny", tags=["Scrutiny Engine & Analytics"])
settings = get_settings()


def _run_job_in_bg(job_id: str) -> None:
    db = SessionLocal()
    try:
        execute_scrutiny_pipeline(db, job_id)
    finally:
        db.close()


@router.post("/run/{project_id}/{revision_id}", status_code=status.HTTP_202_ACCEPTED)
def start_scrutiny(
    project_id: str,
    revision_id: str,
    background_tasks: BackgroundTasks,
    sync_mode: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "LEAD_ENGINEER", "CONSULTANT"])),
):
    proj = db.query(Project).filter(Project.id == project_id).first()
    rev = db.query(Revision).filter(Revision.id == revision_id, Revision.project_id == project_id).first()
    if not proj or not rev:
        raise HTTPException(status_code=404, detail="Project or revision not found")

    docs = db.query(Document).filter(Document.revision_id == rev.id).all()
    if not docs:
        raise HTTPException(status_code=400, detail="Upload at least one document before running scrutiny.")

    # Per-project active job isolation
    active_job = (
        db.query(IngestionJob)
        .filter(IngestionJob.project_id == project_id, IngestionJob.status.in_(["QUEUED", "RUNNING"]))
        .first()
    )
    if active_job:
        raise HTTPException(status_code=409, detail=f"Job {active_job.id} is already running for this project.")

    job = IngestionJob(
        project_id=proj.id,
        revision_id=rev.id,
        status="QUEUED",
        current_stage="QUEUED",
        total_files=len(docs),
        total_pages=sum(max(d.page_count, 1) for d in docs),
        started_by=current_user.id,
    )
    db.add(job)
    db.flush()

    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action="SCRUTINY_TRIGGERED",
        project_id=proj.id,
        revision_id=rev.id,
        justification=f"Triggered 5-stage deterministic scrutiny for {rev.revision_label} ({len(docs)} documents)",
        metadata_json={"job_id": job.id},
    )
    db.commit()

    if sync_mode:
        res = execute_scrutiny_pipeline(db, job.id)
        db.refresh(job)
        return {"job_id": job.id, "status": job.status, "result": res}

    if settings.CELERY_TASK_ALWAYS_EAGER:
        background_tasks.add_task(_run_job_in_bg, job.id)
    else:
        async_res = run_scrutiny_task.delay(job.id)
        job.celery_task_id = async_res.id
        db.commit()

    return {"job_id": job.id, "status": job.status, "current_stage": job.current_stage}


@router.get("/jobs/{project_id}")
def list_jobs(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    jobs = (
        db.query(IngestionJob)
        .filter(IngestionJob.project_id == project_id)
        .order_by(IngestionJob.created_at.desc())
        .limit(20)
        .all()
    )
    return {
        "jobs": [
            {
                "id": j.id,
                "revision_id": j.revision_id,
                "status": j.status,
                "current_stage": j.current_stage,
                "stages_completed": j.stages_completed,
                "total_stages": j.total_stages,
                "files_processed": j.files_processed,
                "total_files": j.total_files,
                "pages_processed": j.pages_processed,
                "total_pages": j.total_pages,
                "progress_pct": round((j.stages_completed / max(j.total_stages, 1)) * 100.0, 1),
                "error_message": j.error_message,
                "checkpoint_data": j.checkpoint_data or {},
                "started_at": j.started_at,
                "completed_at": j.completed_at,
            }
            for j in jobs
        ]
    }


@router.get("/jobs/{job_id}/stream")
async def stream_job_progress(
    job_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    """Server-Sent Events stream reporting real pipeline stage & file/page progress."""
    async def event_gen():
        for _ in range(120):
            s = SessionLocal()
            try:
                job = s.query(IngestionJob).filter(IngestionJob.id == job_id).first()
                if not job:
                    yield f"data: {json.dumps({'error': 'Job not found'})}\n\n"
                    break
                payload = {
                    "id": job.id,
                    "status": job.status,
                    "current_stage": job.current_stage,
                    "stages_completed": job.stages_completed,
                    "total_stages": job.total_stages,
                    "files_processed": job.files_processed,
                    "total_files": job.total_files,
                    "pages_processed": job.pages_processed,
                    "total_pages": job.total_pages,
                    "progress_pct": round((job.stages_completed / max(job.total_stages, 1)) * 100.0, 1),
                    "error_message": job.error_message,
                }
                yield f"data: {json.dumps(payload)}\n\n"
                if job.status in ("COMPLETED", "FAILED"):
                    break
            finally:
                s.close()
            await asyncio.sleep(0.5)

    return StreamingResponse(event_gen(), media_type="text/event-stream")


@router.get("/schedule-b/{revision_id}")
def get_schedule_b_audit(
    revision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    segments = (
        db.query(ChainageSegment)
        .filter(ChainageSegment.revision_id == revision_id)
        .order_by(ChainageSegment.track.asc(), ChainageSegment.start_chainage_m.asc())
        .all()
    )
    findings = (
        db.query(Finding)
        .filter(Finding.revision_id == revision_id, Finding.category == "SCHEDULE_B_AUDIT")
        .all()
    )
    return {
        "segments": [
            {
                "id": s.id,
                "source_type": s.source_type,
                "track": s.track,
                "start_chainage_m": s.start_chainage_m,
                "end_chainage_m": s.end_chainage_m,
                "computed_length_m": round(abs(s.end_chainage_m - s.start_chainage_m), 2),
                "stated_length_m": s.stated_length_m,
                "tcs_id": s.tcs_id,
                "description": s.description,
                "source_page": s.source_page,
            }
            for s in segments
        ],
        "audit_findings": [
            {
                "id": f.id,
                "finding_code": f.finding_code,
                "severity": f.severity,
                "title": f.title,
                "track": f.track,
                "chainage_m": f.chainage_m,
                "extracted_value": f.extracted_value,
                "expected_value": f.expected_value,
            }
            for f in findings
        ],
    }


@router.get("/deviations/{revision_id}")
def list_schedule_deviations(
    revision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    devs = db.query(ScheduleDeviation).filter(ScheduleDeviation.revision_id == revision_id).all()
    return {
        "deviations": [
            {
                "id": d.id,
                "track": d.track,
                "start_chainage_m": d.start_chainage_m,
                "end_chainage_m": d.end_chainage_m,
                "parameter": d.parameter,
                "approved_value": d.approved_value,
                "unit": d.unit,
                "approval_reference": d.approval_reference,
                "is_valid": d.is_valid,
                "notes": d.notes,
            }
            for d in devs
        ]
    }


@router.post("/deviations/{project_id}/{revision_id}", status_code=status.HTTP_201_CREATED)
def add_schedule_deviation(
    project_id: str,
    revision_id: str,
    payload: ScheduleDeviationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "LEAD_ENGINEER"])),
):
    dev = ScheduleDeviation(
        project_id=project_id,
        revision_id=revision_id,
        track=payload.track,
        start_chainage_m=min(payload.start_chainage_m, payload.end_chainage_m),
        end_chainage_m=max(payload.start_chainage_m, payload.end_chainage_m),
        parameter=payload.parameter,
        approved_value=payload.approved_value,
        unit=payload.unit,
        approval_reference=payload.approval_reference,
        is_valid=True,
        notes=payload.notes,
    )
    db.add(dev)
    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action="SCHEDULE_D_DEVIATION_ADDED",
        project_id=project_id,
        revision_id=revision_id,
        justification=f"Registered Schedule-D deviation Ref {payload.approval_reference} for {payload.parameter}",
    )
    db.commit()
    db.refresh(dev)
    return {"id": dev.id, "approval_reference": dev.approval_reference}


@router.get("/gis/{revision_id}")
def get_gis_corridor(
    revision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    """Return real parsed GIS alignment tracks, structure placemarks, and geolocated findings."""
    segments = (
        db.query(ChainageSegment)
        .filter(ChainageSegment.revision_id == revision_id, ChainageSegment.geometry_coords.is_not(None))
        .all()
    )
    entities = (
        db.query(CanonicalEntity)
        .filter(
            CanonicalEntity.revision_id == revision_id,
            CanonicalEntity.lat.is_not(None),
            CanonicalEntity.lon.is_not(None),
            CanonicalEntity.entity_type != "STATION",
        )
        .all()
    )
    findings = db.query(Finding).filter(Finding.revision_id == revision_id).all()

    return {
        "tracks": [
            {
                "id": s.id,
                "track": s.track,
                "description": s.description,
                "start_chainage_m": s.start_chainage_m,
                "end_chainage_m": s.end_chainage_m,
                "coords": s.geometry_coords,
            }
            for s in segments
        ],
        "structures": [
            {
                "id": e.id,
                "canonical_id": e.canonical_id,
                "entity_type": e.entity_type,
                "track": e.track,
                "chainage_m": e.chainage_m,
                "lat": e.lat,
                "lon": e.lon,
                "source_role": e.source_role,
            }
            for e in entities
        ],
        "findings": [
            {
                "id": f.id,
                "finding_code": f.finding_code,
                "title": f.title,
                "severity": f.severity,
                "proof_class": f.proof_class,
                "track": f.track,
                "chainage_m": f.chainage_m,
                "lat": f.lat,
                "lon": f.lon,
            }
            for f in findings
            if f.lat is not None and f.lon is not None
        ],
    }


@router.get("/boq/{revision_id}")
def get_boq_intelligence(
    revision_id: str,
    category: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    """Return deterministic BOQ financial dashboard computed strictly from stored Decimal audit rows."""
    q = db.query(BOQItem).filter(BOQItem.revision_id == revision_id)
    all_items = q.order_by(BOQItem.source_row.asc()).all()
    findings = db.query(Finding).filter(Finding.revision_id == revision_id).all()

    stated_total = sum((Decimal(b.stated_amount) for b in all_items), Decimal("0.00"))
    verified_total = sum((Decimal(b.verified_amount) for b in all_items), Decimal("0.00"))
    arithmetic_variance = sum((abs(Decimal(b.arithmetic_variance)) for b in all_items), Decimal("0.00"))

    dup_exposure = sum(
        (Decimal(f.financial_impact_inr) for f in findings if f.category == "DUPLICATE_BILLING"),
        Decimal("0.00"),
    )
    sor_exposure = sum(
        (Decimal(f.financial_impact_inr) for f in findings if f.category == "SOR_RATE_VARIANCE"),
        Decimal("0.00"),
    )
    outlier_exposure = sum(
        (Decimal(f.financial_impact_inr) for f in findings if f.category == "STATISTICAL_OUTLIER"),
        Decimal("0.00"),
    )
    unverified_total = sum(
        (Decimal(b.stated_amount) for b in all_items if b.formula_error or b.is_lump_sum),
        Decimal("0.00"),
    )

    # Category breakdown
    cat_map: dict[str, dict] = {}
    for b in all_items:
        entry = cat_map.setdefault(b.category, {"category": b.category, "stated_amount": 0.0, "verified_amount": 0.0, "count": 0})
        entry["stated_amount"] += float(b.stated_amount)
        entry["verified_amount"] += float(b.verified_amount)
        entry["count"] += 1

    filtered = all_items
    if category:
        filtered = [b for b in filtered if b.category == category]
    if search:
        s_l = search.lower()
        filtered = [b for b in filtered if s_l in b.description.lower() or s_l in b.item_no.lower()]

    return {
        "summary": {
            "stated_boq_total_inr": float(stated_total),
            "verified_boq_total_inr": float(verified_total),
            "arithmetic_variance_inr": float(arithmetic_variance),
            "duplicate_billing_exposure_inr": float(dup_exposure),
            "sor_deviation_exposure_inr": float(sor_exposure),
            "statistical_outlier_exposure_inr": float(outlier_exposure),
            "unverified_items_total_inr": float(unverified_total),
            "total_items": len(all_items),
        },
        "waterfall": [
            {"stage": "Stated BOQ", "amount": float(stated_total), "type": "BASE"},
            {"stage": "Arithmetic Variance", "amount": -float(arithmetic_variance), "type": "CONFIRMED_EXPOSURE"},
            {"stage": "Duplicate Billing", "amount": -float(dup_exposure), "type": "CONFIRMED_EXPOSURE"},
            {"stage": "SoR Deviations (Potential)", "amount": -float(sor_exposure), "type": "POTENTIAL_ANOMALY"},
            {"stage": "MAD Outliers (Potential)", "amount": -float(outlier_exposure), "type": "POTENTIAL_ANOMALY"},
            {"stage": "Verified Baseline", "amount": float(verified_total), "type": "TOTAL"},
        ],
        "category_breakdown": list(cat_map.values()),
        "items": [
            {
                "id": b.id,
                "item_no": b.item_no,
                "description": b.description,
                "category": b.category,
                "unit": b.unit,
                "is_lump_sum": b.is_lump_sum,
                "stated_quantity": float(b.stated_quantity),
                "stated_rate": float(b.stated_rate),
                "stated_amount": float(b.stated_amount),
                "verified_amount": float(b.verified_amount),
                "arithmetic_variance": float(b.arithmetic_variance),
                "sor_code": b.sor_code,
                "sor_reference_rate": float(b.sor_reference_rate) if b.sor_reference_rate is not None else None,
                "formula_error": b.formula_error,
                "duplicate_cluster_id": b.duplicate_cluster_id,
                "mad_z_score": b.mad_z_score,
                "is_statistical_outlier": b.is_statistical_outlier,
            }
            for b in filtered
        ],
    }


@router.get("/rules")
def get_statutory_rule_packs(current_user: User = Depends(require_roles(ALL_ROLES))):
    """Return all externalized versioned JSON rule packs with SHA-256 digests."""
    return {"packs": list_all_rule_packs()}
