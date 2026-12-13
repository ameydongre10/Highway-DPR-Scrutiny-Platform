"""Projects, Highway Packages, and Revisions endpoints."""

from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.core.security import ALL_ROLES, get_current_user, require_roles
from app.engine.revision_diff import compare_revisions
from app.models.core import (
    BOQItem,
    Document,
    Finding,
    HighwayPackage,
    Project,
    Revision,
    User,
)
from app.schemas.api import ProjectCreate, ProjectOut, RevisionCreate, RevisionOut

router = APIRouter(prefix="/projects", tags=["Projects & Revisions"])


@router.get("", response_model=List[ProjectOut])
def list_projects(db: Session = Depends(get_db), current_user: User = Depends(require_roles(ALL_ROLES))):
    return db.query(Project).order_by(Project.created_at.desc()).all()


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "LEAD_ENGINEER", "CONSULTANT"])),
):
    existing = db.query(Project).filter(Project.project_code == payload.project_code).first()
    if existing:
        raise HTTPException(status_code=409, detail=f"Project code '{payload.project_code}' already exists.")

    proj = Project(
        project_code=payload.project_code,
        name=payload.name,
        nh_number=payload.nh_number,
        state=payload.state,
        road_configuration=payload.road_configuration,
        terrain_type=payload.terrain_type,
        design_speed_kmph=payload.design_speed_kmph,
        rule_pack_id=payload.rule_pack_id,
        start_chainage_m=payload.start_chainage_m,
        end_chainage_m=payload.end_chainage_m,
        created_by=current_user.id,
    )
    db.add(proj)
    db.flush()

    pkg = HighwayPackage(
        project_id=proj.id,
        package_code=payload.package_code or f"{payload.project_code}-PKG1",
        title=payload.package_title or f"{payload.name} Main Package",
        consultant_name=payload.consultant_name or "DPR Consultant",
        length_km=max(0.0, (payload.end_chainage_m - payload.start_chainage_m) / 1000.0),
    )
    db.add(pkg)

    rev1 = Revision(
        project_id=proj.id,
        revision_label="R1",
        revision_number=1,
        notes="Initial DPR submission package",
        created_by=current_user.id,
    )
    db.add(rev1)
    db.flush()

    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action="PROJECT_CREATED",
        project_id=proj.id,
        revision_id=rev1.id,
        justification=f"Created project {proj.project_code} with initial revision R1",
    )
    db.commit()
    db.refresh(proj)
    return proj


@router.get("/{project_id}/overview")
def get_project_overview(
    project_id: str,
    revision_id: str | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    revisions = db.query(Revision).filter(Revision.project_id == project_id).order_by(Revision.revision_number.asc()).all()
    packages = db.query(HighwayPackage).filter(HighwayPackage.project_id == project_id).all()

    active_rev = None
    if revision_id:
        active_rev = next((r for r in revisions if r.id == revision_id), None)
    if not active_rev and revisions:
        active_rev = revisions[-1]

    docs = db.query(Document).filter(Document.revision_id == active_rev.id).all() if active_rev else []
    findings = db.query(Finding).filter(Finding.revision_id == active_rev.id).all() if active_rev else []
    boq_items = db.query(BOQItem).filter(BOQItem.revision_id == active_rev.id).all() if active_rev else []

    sev_counts = {"CRITICAL": 0, "MAJOR": 0, "MINOR": 0, "ADVISORY": 0, "INFORMATIONAL": 0}
    proof_counts = {"CONFIRMED": 0, "POTENTIAL": 0, "UNABLE_TO_VALIDATE": 0}
    for f in findings:
        sev_counts[f.severity] = sev_counts.get(f.severity, 0) + 1
        proof_counts[f.proof_class] = proof_counts.get(f.proof_class, 0) + 1

    stated_boq = sum(float(b.stated_amount) for b in boq_items)
    verified_boq = sum(float(b.verified_amount) for b in boq_items)
    confirmed_exposure = sum(float(f.financial_impact_inr) for f in findings if f.proof_class == "CONFIRMED")
    potential_exposure = sum(float(f.financial_impact_inr) for f in findings if f.proof_class == "POTENTIAL")

    return {
        "project": ProjectOut.model_validate(proj),
        "packages": [
            {
                "id": p.id,
                "package_code": p.package_code,
                "title": p.title,
                "consultant_name": p.consultant_name,
                "length_km": p.length_km,
            }
            for p in packages
        ],
        "revisions": [RevisionOut.model_validate(r) for r in revisions],
        "active_revision": RevisionOut.model_validate(active_rev) if active_rev else None,
        "metrics": {
            "documents_count": len(docs),
            "pages_indexed": sum(d.page_count for d in docs),
            "findings_total": len(findings),
            "severity_counts": sev_counts,
            "proof_counts": proof_counts,
            "stated_boq_total_inr": round(stated_boq, 2),
            "verified_boq_total_inr": round(verified_boq, 2),
            "confirmed_exposure_inr": round(confirmed_exposure, 2),
            "potential_exposure_inr": round(potential_exposure, 2),
        },
        "notice": "Machine-Generated · For NHAI Officer Review",
    }


@router.get("/{project_id}/revisions", response_model=List[RevisionOut])
def list_revisions(
    project_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    return db.query(Revision).filter(Revision.project_id == project_id).order_by(Revision.revision_number.asc()).all()


@router.post("/{project_id}/revisions", response_model=RevisionOut, status_code=status.HTTP_201_CREATED)
def create_revision(
    project_id: str,
    payload: RevisionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(["ADMIN", "LEAD_ENGINEER", "CONSULTANT"])),
):
    proj = db.query(Project).filter(Project.id == project_id).first()
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    existing = (
        db.query(Revision)
        .filter(Revision.project_id == project_id, Revision.revision_label == payload.revision_label)
        .first()
    )
    if existing:
        raise HTTPException(status_code=409, detail=f"Revision '{payload.revision_label}' already exists")

    max_num = db.query(Revision).filter(Revision.project_id == project_id).count()
    rev = Revision(
        project_id=project_id,
        revision_label=payload.revision_label,
        revision_number=max_num + 1,
        notes=payload.notes,
        created_by=current_user.id,
    )
    db.add(rev)
    db.flush()

    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action="REVISION_CREATED",
        project_id=project_id,
        revision_id=rev.id,
        justification=f"Created revision {rev.revision_label}",
    )
    db.commit()
    db.refresh(rev)
    return rev


@router.get("/{project_id}/revisions/compare")
def compare_project_revisions(
    project_id: str,
    base_revision_id: str,
    target_revision_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    base_rev = db.query(Revision).filter(Revision.id == base_revision_id, Revision.project_id == project_id).first()
    target_rev = db.query(Revision).filter(Revision.id == target_revision_id, Revision.project_id == project_id).first()
    if not base_rev or not target_rev:
        raise HTTPException(status_code=404, detail="Base or target revision not found")

    base_findings = db.query(Finding).filter(Finding.revision_id == base_rev.id).all()
    target_findings = db.query(Finding).filter(Finding.revision_id == target_rev.id).all()
    diff = compare_revisions(base_findings, target_findings)
    return {
        "project_id": project_id,
        "base_revision": base_rev.revision_label,
        "target_revision": target_rev.revision_label,
        **diff,
    }
