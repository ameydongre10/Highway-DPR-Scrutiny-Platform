"""Reports & Exports API covering all 9 statutory & audit report deliverables."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session, joinedload

from app.core.audit import record_audit_event
from app.core.database import get_db
from app.core.security import ALL_ROLES, require_roles
from app.models.core import (
    AuditEvent,
    BOQItem,
    ChainageSegment,
    Document,
    Finding,
    Project,
    Revision,
    User,
)
from app.reports.generator import (
    generate_excel_workbook,
    generate_findings_csv,
    generate_pdf_report,
)

router = APIRouter(prefix="/reports", tags=["Reports & Exports"])

REPORT_TYPES = {
    "executive_summary_pdf": ("pdf", "Executive_Scrutiny_Summary.pdf"),
    "findings_register_pdf": ("pdf", "Detailed_Findings_Register.pdf"),
    "observation_register_xlsx": ("xlsx", "Engineering_Observation_Register.xlsx"),
    "boq_audit_xlsx": ("xlsx", "BOQ_Audit_Workbook.xlsx"),
    "schedule_audit_xlsx": ("xlsx", "Technical_Schedule_Audit.xlsx"),
    "irc_compliance_xlsx": ("xlsx", "IRC_Compliance_Report.xlsx"),
    "revision_comparison_xlsx": ("xlsx", "Revision_Comparison_Report.xlsx"),
    "audit_trail_pdf": ("pdf", "Complete_Audit_Trail.pdf"),
    "findings_csv": ("csv", "Findings_Export.csv"),
}


@router.get("/catalog")
def list_report_catalog(current_user: User = Depends(require_roles(ALL_ROLES))):
    return {
        "reports": [
            {"type": k, "format": v[0].upper(), "filename": v[1]}
            for k, v in REPORT_TYPES.items()
        ]
    }


@router.get("/export/{revision_id}/{report_type}")
def export_report(
    revision_id: str,
    report_type: str,
    compare_revision_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    if report_type not in REPORT_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported report type '{report_type}'.")

    rev = db.query(Revision).filter(Revision.id == revision_id).first()
    if not rev:
        raise HTTPException(status_code=404, detail="Revision not found")
    proj = db.query(Project).filter(Project.id == rev.project_id).first()

    docs = db.query(Document).filter(Document.revision_id == rev.id).all()
    findings = (
        db.query(Finding)
        .options(joinedload(Finding.evidences))
        .filter(Finding.revision_id == rev.id)
        .order_by(Finding.finding_code.asc())
        .all()
    )
    boq_items = db.query(BOQItem).filter(BOQItem.revision_id == rev.id).all()
    segments = db.query(ChainageSegment).filter(ChainageSegment.revision_id == rev.id).all()
    audit_events = db.query(AuditEvent).filter(AuditEvent.project_id == proj.id).order_by(AuditEvent.sequence_no.asc()).all()

    compare_findings = None
    if compare_revision_id:
        compare_findings = db.query(Finding).filter(Finding.revision_id == compare_revision_id).all()

    fmt, base_filename = REPORT_TYPES[report_type]
    filename = f"{proj.project_code}_{rev.revision_label}_{base_filename}"

    if fmt == "pdf":
        data = generate_pdf_report(
            report_type,
            proj,
            rev,
            docs,
            findings,
            audit_events=audit_events if report_type == "audit_trail_pdf" else None,
        )
        media = "application/pdf"
    elif fmt == "xlsx":
        data = generate_excel_workbook(
            report_type,
            proj,
            rev,
            docs,
            findings,
            boq_items,
            segments,
            audit_events,
            compare_target_findings=compare_findings,
        )
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        data = generate_findings_csv(docs, findings)
        media = "text/csv"

    record_audit_event(
        db,
        user_id=current_user.id,
        user_role=current_user.role,
        action="REPORT_EXPORTED",
        project_id=proj.id,
        revision_id=rev.id,
        justification=f"Exported {report_type} ({filename})",
    )
    db.commit()

    return Response(
        content=data,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
