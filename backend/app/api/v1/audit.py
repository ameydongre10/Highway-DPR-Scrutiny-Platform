"""Hash-chained append-only Audit Trail API (read-only; no edit/delete endpoints)."""

from typing import Optional
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.audit import verify_audit_chain
from app.core.database import get_db
from app.core.security import ALL_ROLES, require_roles
from app.models.core import AuditEvent, User

router = APIRouter(prefix="/audit", tags=["Audit Trail"])


@router.get("/events")
def list_audit_events(
    project_id: Optional[str] = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    q = db.query(AuditEvent)
    if project_id:
        q = q.filter(AuditEvent.project_id == project_id)
    events = q.order_by(AuditEvent.sequence_no.desc()).limit(min(limit, 500)).all()
    chain_status = verify_audit_chain(db)
    return {
        "chain_integrity": chain_status,
        "events": [
            {
                "id": e.id,
                "sequence_no": e.sequence_no,
                "user_id": e.user_id,
                "user_role": e.user_role,
                "action": e.action,
                "project_id": e.project_id,
                "revision_id": e.revision_id,
                "finding_id": e.finding_id,
                "justification": e.justification,
                "previous_hash": e.previous_hash,
                "event_hash": e.event_hash,
                "created_at": e.created_at,
            }
            for e in events
        ],
    }


@router.get("/verify")
def verify_ledger_integrity(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_roles(ALL_ROLES)),
):
    return verify_audit_chain(db)
