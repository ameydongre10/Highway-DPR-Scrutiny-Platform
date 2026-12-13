"""Versioned JSON rule-pack loader for IRC:SP:84-2019, IRC:SP:87-2019, and MoRTH SoR."""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.core import RuleVersion

settings = get_settings()

_PACK_FILES = {
    "IRC:SP:84-2019": "irc_sp_84_2019.json",
    "IRC:SP:87-2019": "irc_sp_87_2019.json",
    "MORTH-SOR-BASELINE": "morth_sor_reference.json",
}


def load_rule_pack(pack_id: str) -> Dict[str, Any]:
    """Load a versioned JSON rule pack from disk along with its SHA-256 digest."""
    rules_dir = settings.resolve_path(settings.RULES_DIR)
    filename = _PACK_FILES.get(pack_id)
    if not filename:
        # Fallback search by pack_id in json files
        for p in rules_dir.glob("*.json"):
            data = json.loads(p.read_text(encoding="utf-8"))
            if data.get("pack_id") == pack_id:
                raw_bytes = p.read_bytes()
                return {**data, "checksum_sha256": hashlib.sha256(raw_bytes).hexdigest()}
        raise FileNotFoundError(f"Rule pack '{pack_id}' not found in {rules_dir}")

    path = rules_dir / filename
    raw_bytes = path.read_bytes()
    data = json.loads(raw_bytes.decode("utf-8"))
    data["checksum_sha256"] = hashlib.sha256(raw_bytes).hexdigest()
    return data


def list_all_rule_packs() -> List[Dict[str, Any]]:
    """Return all available rule packs from the rules directory."""
    rules_dir = settings.resolve_path(settings.RULES_DIR)
    packs: List[Dict[str, Any]] = []
    if not rules_dir.exists():
        return packs
    for p in sorted(rules_dir.glob("*.json")):
        raw = p.read_bytes()
        data = json.loads(raw.decode("utf-8"))
        data["checksum_sha256"] = hashlib.sha256(raw).hexdigest()
        packs.append(data)
    return packs


def snapshot_rule_version(db: Session, pack_id: str) -> RuleVersion:
    """Persist or retrieve exact rule-pack version snapshot in the database."""
    pack = load_rule_pack(pack_id)
    existing = (
        db.query(RuleVersion)
        .filter(
            RuleVersion.pack_id == pack["pack_id"],
            RuleVersion.checksum_sha256 == pack["checksum_sha256"],
        )
        .first()
    )
    if existing:
        return existing
    rv = RuleVersion(
        pack_id=pack["pack_id"],
        version=pack.get("version", "1.0.0"),
        checksum_sha256=pack["checksum_sha256"],
        rules_payload=pack,
    )
    db.add(rv)
    db.flush()
    return rv


ROUNDING_TOLERANCE = 0.002  # 0.2 %: values this close to a limit are software rounding, not a design choice
_CONDITION_RE = re.compile(r"^(\w+)\s*(<=|>=|<|>)\s*(\d+(?:\.\d+)?)$")


def _condition_holds(applicability: Dict[str, Any], attributes: Dict[str, Any]) -> bool:
    """Evaluate e.g. 'horizontal_radius_m > 400'. A missing value fails it unless apply_if_unknown is set."""
    condition = applicability.get("condition")
    if not condition:
        return True
    m = _CONDITION_RE.match(condition)
    if not m:
        raise ValueError(f"Unsupported rule condition: {condition!r}")
    value = attributes.get(m.group(1))
    if value is None:
        return bool(applicability.get("apply_if_unknown", False))
    limit, operator = float(m.group(3)), m.group(2)
    # A value excused from one rule as rounding must still reach the next rule
    if operator in ("<=", ">=") and abs(float(value) - limit) <= ROUNDING_TOLERANCE * limit:
        return True
    return evaluate_operator(float(value), operator, limit)


def resolve_threshold(rule: Dict[str, Any], attributes: Dict[str, Any]) -> Optional[float]:
    """Return the numeric limit for this entity, or None when the rule sets no limit for it."""
    stepped = rule.get("threshold_steps")
    if not stepped:
        return float(rule["threshold"])
    value = attributes.get(stepped["parameter"])
    if value is None:
        return None
    # Steps are ascending; the limit of the next larger tabulated value avoids false violations between steps
    return next((float(limit) for upper, limit in stepped["steps"] if float(value) <= upper), None)


def is_rule_applicable(
    rule: Dict[str, Any],
    *,
    road_configuration: str,
    terrain_type: str,
    design_speed_kmph: int,
    track: str,
    attributes: Dict[str, Any],
) -> bool:
    """Evaluate statutory rule applicability conditions strictly."""
    app = rule.get("applicability", {})
    configs = app.get("road_configurations")
    if configs and road_configuration not in configs:
        return False

    terrains = app.get("terrain_types")
    if terrains and terrain_type not in terrains:
        return False

    req_speed = app.get("design_speed_kmph")
    if req_speed is not None and int(design_speed_kmph) != int(req_speed):
        return False

    tracks = app.get("tracks")
    if tracks and track not in tracks:
        return False

    return _condition_holds(app, attributes)


def evaluate_operator(actual: float, operator: str, threshold: float) -> bool:
    """Return True if actual complies with threshold under operator."""
    if operator == ">=":
        return actual >= threshold
    if operator == "<=":
        return actual <= threshold
    if operator == ">":
        return actual > threshold
    if operator == "<":
        return actual < threshold
    if operator == "==":
        return abs(actual - threshold) < 1e-6
    return True
