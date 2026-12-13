"""Append-only SHA-256 hash-chained audit ledger."""

from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Dict, Optional
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.core import AuditEvent

GENESIS_HASH = "0" * 64


def compute_event_hash(
    sequence_no: int,
    previous_hash: str,
    user_id: Optional[str],
    user_role: str,
    action: str,
    project_id: Optional[str],
    revision_id: Optional[str],
    finding_id: Optional[str],
    justification: str,
    metadata_json: Dict[str, Any],
    created_at_iso: str,
) -> str:
    """Compute deterministic SHA-256 digest over canonical audit payload."""
    canonical = json.dumps(
        {
            "sequence_no": sequence_no,
            "previous_hash": previous_hash,
            "user_id": user_id,
            "user_role": user_role,
            "action": action,
            "project_id": project_id,
            "revision_id": revision_id,
            "finding_id": finding_id,
            "justification": justification,
            "metadata_json": metadata_json,
            "created_at": created_at_iso,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def record_audit_event(
    db: Session,
    *,
    user_id: Optional[str],
    user_role: str,
    action: str,
    project_id: Optional[str] = None,
    revision_id: Optional[str] = None,
    finding_id: Optional[str] = None,
    justification: str = "",
    metadata_json: Optional[Dict[str, Any]] = None,
) -> AuditEvent:
    """Append an immutable hash-chained audit record to the ledger."""
    meta = metadata_json or {}
    last_event = (
        db.query(AuditEvent)
        .order_by(AuditEvent.sequence_no.desc())
        .first()
    )
    if last_event:
        seq = last_event.sequence_no + 1
        prev_hash = last_event.event_hash
    else:
        seq = 1
        prev_hash = GENESIS_HASH

    now = datetime.now(timezone.utc).replace(microsecond=0)
    event_hash = compute_event_hash(
        sequence_no=seq,
        previous_hash=prev_hash,
        user_id=user_id,
        user_role=user_role,
        action=action,
        project_id=project_id,
        revision_id=revision_id,
        finding_id=finding_id,
        justification=justification,
        metadata_json=meta,
        created_at_iso=now.isoformat(),
    )

    event = AuditEvent(
        sequence_no=seq,
        user_id=user_id,
        user_role=user_role,
        action=action,
        project_id=project_id,
        revision_id=revision_id,
        finding_id=finding_id,
        justification=justification,
        metadata_json=meta,
        previous_hash=prev_hash,
        event_hash=event_hash,
        created_at=now,
    )
    db.add(event)
    db.flush()
    return event


def verify_audit_chain(db: Session) -> Dict[str, Any]:
    """Verify full integrity of the hash-chained audit log."""
    events = db.query(AuditEvent).order_by(AuditEvent.sequence_no.asc()).all()
    expected_prev = GENESIS_HASH
    for idx, ev in enumerate(events, start=1):
        if ev.sequence_no != idx:
            return {"valid": False, "broken_at_sequence": ev.sequence_no, "reason": "Sequence gap"}
        if ev.previous_hash != expected_prev:
            return {"valid": False, "broken_at_sequence": ev.sequence_no, "reason": "Previous hash mismatch"}
        created_dt = ev.created_at
        if created_dt.tzinfo is None:
            created_dt = created_dt.replace(tzinfo=timezone.utc)
        recomputed = compute_event_hash(
            sequence_no=ev.sequence_no,
            previous_hash=ev.previous_hash,
            user_id=ev.user_id,
            user_role=ev.user_role,
            action=ev.action,
            project_id=ev.project_id,
            revision_id=ev.revision_id,
            finding_id=ev.finding_id,
            justification=ev.justification,
            metadata_json=ev.metadata_json or {},
            created_at_iso=created_dt.replace(microsecond=0).isoformat(),
        )
        if recomputed != ev.event_hash:
            return {"valid": False, "broken_at_sequence": ev.sequence_no, "reason": "Event hash tampered"}
        expected_prev = ev.event_hash
    return {"valid": True, "total_events": len(events), "latest_hash": expected_prev}
