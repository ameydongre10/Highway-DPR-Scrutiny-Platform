"""Stage 5: Technical Submission Gate (Gate 1) & Officer Sign-off Gate (Gate 2)."""

from typing import Dict
from app.models.core import Finding


def evaluate_gate_1(findings: list[Finding]) -> Dict:
    """Compute Gate 1 Technical Submission Gate status.

    Rules:
      - Only CONFIRMED findings with gate_1_blocker=True (not REJECTED) block submission.
      - POTENTIAL findings NEVER auto-block submission.
      - UNABLE_TO_VALIDATE findings never count as compliant: while any is open (not REJECTED by an
        officer) the gate reports UNABLE_TO_VALIDATE instead of PASSED.
    """
    blockers = [
        f for f in findings
        if f.proof_class == "CONFIRMED" and f.gate_1_blocker and f.status != "REJECTED"
    ]
    potential = [f for f in findings if f.proof_class == "POTENTIAL" and f.status != "REJECTED"]
    unable = [f for f in findings if f.proof_class == "UNABLE_TO_VALIDATE" and f.status != "REJECTED"]

    status = "BLOCKED" if blockers else ("UNABLE_TO_VALIDATE" if unable else "PASSED")
    return {
        "gate1_status": status,
        "blocker_count": len(blockers),
        "potential_count": len(potential),
        "unable_to_validate_count": len(unable),
        "blocker_ids": [b.finding_code for b in blockers],
        "notice": "Machine-Generated · For NHAI Officer Review",
    }
