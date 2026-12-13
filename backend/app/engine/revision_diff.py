"""Revision comparison engine (R1 vs R2 vs R3) using finding fingerprints."""

from typing import Dict, List
from app.models.core import Finding


def compare_revisions(base_findings: List[Finding], target_findings: List[Finding]) -> Dict:
    """Compare two revision finding sets into New, Resolved, Modified, Unchanged, and Reconsideration buckets."""
    base_by_fp: Dict[str, Finding] = {f.fingerprint_sha256: f for f in base_findings}
    target_by_fp: Dict[str, Finding] = {f.fingerprint_sha256: f for f in target_findings}

    # Secondary index by (category, title) for detecting modified values on same logical issue
    base_by_key = {(f.category, f.title): f for f in base_findings}
    target_by_key = {(f.category, f.title): f for f in target_findings}

    new_items = []
    resolved_items = []
    modified_items = []
    unchanged_items = []
    reconsideration_items = []

    matched_base_fps = set()

    for tf in target_findings:
        if tf.fingerprint_sha256 in base_by_fp:
            bf = base_by_fp[tf.fingerprint_sha256]
            matched_base_fps.add(bf.fingerprint_sha256)
            entry = {
                "finding_code": tf.finding_code,
                "title": tf.title,
                "severity": tf.severity,
                "proof_class": tf.proof_class,
                "base_status": bf.status,
                "target_status": tf.status,
            }
            if bf.status == "APPROVED":
                reconsideration_items.append(entry)
            else:
                unchanged_items.append(entry)
        else:
            key = (tf.category, tf.title)
            if key in base_by_key:
                bf = base_by_key[key]
                matched_base_fps.add(bf.fingerprint_sha256)
                entry = {
                    "finding_code": tf.finding_code,
                    "title": tf.title,
                    "severity": tf.severity,
                    "proof_class": tf.proof_class,
                    "base_extracted": bf.extracted_value,
                    "target_extracted": tf.extracted_value,
                    "base_status": bf.status,
                }
                modified_items.append(entry)
                if bf.status == "APPROVED":
                    reconsideration_items.append(entry)
            else:
                new_items.append(
                    {
                        "finding_code": tf.finding_code,
                        "title": tf.title,
                        "severity": tf.severity,
                        "proof_class": tf.proof_class,
                        "extracted_value": tf.extracted_value,
                    }
                )

    for bf in base_findings:
        if bf.fingerprint_sha256 not in matched_base_fps and (bf.category, bf.title) not in target_by_key:
            resolved_items.append(
                {
                    "finding_code": bf.finding_code,
                    "title": bf.title,
                    "severity": bf.severity,
                    "proof_class": bf.proof_class,
                }
            )

    return {
        "summary": {
            "new_count": len(new_items),
            "resolved_count": len(resolved_items),
            "modified_count": len(modified_items),
            "unchanged_count": len(unchanged_items),
            "reconsideration_count": len(reconsideration_items),
        },
        "new_findings": new_items,
        "resolved_findings": resolved_items,
        "modified_findings": modified_items,
        "unchanged_findings": unchanged_items,
        "requires_reconsideration": reconsideration_items,
    }
