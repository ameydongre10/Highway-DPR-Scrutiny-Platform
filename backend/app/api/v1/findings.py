"""Findings register, Dual-Pane Evidence Inspector, Reviewer Decisions, and Gate-2 Officer Sign-off."""

from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.core.security import ALL_ROLES, require_roles
from app.engine.gates import evaluate_gate_1
from app.models.core import (
    Document,
    Finding,
    Project,
    ReviewerDecision,
    Revision,
    User,
)
from app.schemas.api import EvidenceOut, FindingDecisionCreate, FindingOut, Gate2SignOffRequest

router = APIRouter(prefix="/findings", tags=["Findings & Evidence Inspector"])


def _serialize_finding(f: Finding, docs_map: dict[str, Document]) -> FindingOut:
    ev_list = []
    for ev in f.evidences:
        d = docs_map.get(ev.document_id)
        ev_list.append(
            EvidenceOut(
                id=ev.id,
                document_id=ev.document_id,
                document_filename=d.original_filename if d else None,
                document_sha256=ev.document_sha256,
                page_number=ev.page_number,
                bbox=ev.bbox,
                comparison_role=ev.comparison_role,
                extracted_snippet=ev.extracted_snippet,
                coordinates_available=ev.coordinates_available,
            )
        )
    return FindingOut(
        id=f.id,
        finding_code=f.finding_code,
        project_id=f.project_id,
        revision_id=f.revision_id,
        category=f.category,
        severity=f.severity,
        proof_class=f.proof_class,
        gate_1_blocker=f.gate_1_blocker,
        title=f.title,
        description=f.description,
        rule_id=f.rule_id,
        rule_version=f.rule_version,
        clause_ref=f.clause_ref,
        verification_method=f.verification_method,
        extracted_value=f.extracted_value,
        expected_value=f.expected_value,
        track=f.track,
        chainage_m=f.chainage_m,
        lat=f.lat,
        lon=f.lon,
        financial_impact_inr=f.financial_impact_inr,
        ai_assisted=f.ai_assisted,
        ai_tainted=f.ai_tainted,
        schedule_d_suppressed=f.schedule_d_suppressed,
        fingerprint_sha256=f.fingerprint_sha256,
        status=f.status,
        created_at=f.created_at,
        evidences=ev_list,
        decisions=f.decisions,
    )


@router.get("/revision/{revision_id}", response_model=List[FindingOut])
def list_findings(
    revision_id: str,
    severity: Optional[str] = None,
    proof_class: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    q = (
        db.query(Finding)
        .options(joinedload(Finding.evidences), joinedload(Finding.decisions))
        .filter(Finding.revision_id == revision_id)
    )
    if severity:
        q = q.filter(Finding.severity == severity.upper())
    if proof_class:
        q = q.filter(Finding.proof_class == proof_class.upper())
    if category:
        q = q.filter(Finding.category == category.upper())

    findings = q.order_by(Finding.finding_code.asc()).all()
    if search:
        s_l = search.lower()
        findings = [
            f for f in findings
            if s_l in f.title.lower() or s_l in f.description.lower() or s_l in f.finding_code.lower()
        ]

    docs = db.query(Document).filter(Document.revision_id == revision_id).all()
    docs_map = {d.id: d for d in docs}
    return [_serialize_finding(f, docs_map) for f in findings]


@router.get("/{finding_id}", response_model=FindingOut)
def get_finding_detail(
    finding_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    f = (
        db.query(Finding)
        .options(joinedload(Finding.evidences), joinedload(Finding.decisions))
        .filter(Finding.id == finding_id)
        .first()
    )
    if not f:
        raise HTTPException(status_code=404, detail="Finding not found")
    docs = db.query(Document).filter(Document.revision_id == f.revision_id).all()
    docs_map = {d.id: d for d in docs}
    return _serialize_finding(f, docs_map)


@router.post("/{finding_id}/decisions")
def record_finding_decision(
    finding_id: str,
    payload: FindingDecisionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "LEAD_ENGINEER", "REVIEWER"])),
):
    f = db.query(Finding).filter(Finding.id == finding_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Finding not found")

    dec = ReviewerDecision(
        finding_id=f.id,
        user_id=current_user.id,
        user_role=current_user.role,
        decision=payload.decision,
        justification=payload.justification,
    )
    db.add(dec)
    if payload.decision in ("APPROVED", "REJECTED"):
        f.status = payload.decision

    # Recompute Gate 1 on revision after officer decision
    rev = db.query(Revision).filter(Revision.id == f.revision_id).first()
    rev_findings = db.query(Finding).filter(Finding.revision_id == f.revision_id).all()
    gate1 = evaluate_gate_1(rev_findings)
    if rev:
        rev.gate1_status = gate1["gate1_status"]

    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action=f"FINDING_{payload.decision}",
        project_id=f.project_id,
        revision_id=f.revision_id,
        finding_id=f.id,
        justification=payload.justification,
        metadata_json={"finding_code": f.finding_code, "gate1_status": gate1["gate1_status"]},
    )
    db.commit()
    return {"status": f.status, "gate1": gate1}


@router.post("/gate2-signoff/{revision_id}")
def officer_gate2_signoff(
    revision_id: str,
    payload: Gate2SignOffRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "LEAD_ENGINEER"])),
):
    """Gate 2 Authorized Officer Sign-off (restricted to LEAD_ENGINEER and ADMIN)."""
    rev = db.query(Revision).filter(Revision.id == revision_id).first()
    if not rev:
        raise HTTPException(status_code=404, detail="Revision not found")

    rev_findings = db.query(Finding).filter(Finding.revision_id == revision_id).all()
    gate1 = evaluate_gate_1(rev_findings)
    if payload.decision == "SIGNED_OFF" and gate1["gate1_status"] == "BLOCKED":
        raise HTTPException(
            status_code=409,
            detail=f"Cannot complete Gate-2 Sign-off while Gate-1 has {gate1['blocker_count']} active CONFIRMED blocker(s).",
        )

    rev.gate2_status = payload.decision
    rev.gate2_signed_by = current_user.id
    rev.gate2_signed_at = datetime.now(timezone.utc)
    rev.gate2_remarks = payload.remarks

    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action=f"GATE2_{payload.decision}",
        project_id=rev.project_id,
        revision_id=rev.id,
        justification=payload.remarks,
        metadata_json={"gate1": gate1},
    )
    db.commit()
    return {
        "revision_id": rev.id,
        "gate1_status": rev.gate1_status,
        "gate2_status": rev.gate2_status,
        "signed_by": current_user.username,
        "notice": "Machine-Generated · For NHAI Officer Review",
    }
