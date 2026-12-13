"""Versioned JSON rule-pack loader for IRC:SP:84-2019, IRC:SP:87-2019, and MoRTH SoR."""

import hashlib
import json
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

    cond = app.get("condition")
    if cond == "horizontal_radius_m < 2000":
        r = attributes.get("horizontal_radius_m")
        if r is None or float(r) >= 2000.0:
            return False

    return True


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
