"""Stage 2: Canonical entity, track, and chainage normalization engine."""

import re
from typing import Optional, Tuple


# Matches "14+200", "CH 14+200", "Ch. 14+200.5", "0+000"
_PLUS_CHAINAGE_RE = re.compile(
    r"(?:CH(?:AINAGE)?\.?\s*)?(\d{1,4})\s*\+\s*(\d{1,3}(?:\.\d+)?)",
    re.IGNORECASE,
)

# Matches "Km 14.200", "KM 14.2", "14.200 KM", "Km. 14+200" (handled above if '+')
_KM_PREFIX_RE = re.compile(
    r"\bKM\.?\s*(\d{1,4}(?:\.\d+)?)\b",
    re.IGNORECASE,
)
_KM_SUFFIX_RE = re.compile(
    r"\b(\d{1,4}(?:\.\d+)?)\s*KM\b",
    re.IGNORECASE,
)
_METER_RE = re.compile(
    r"\b(\d{1,7}(?:\.\d+)?)\s*M\b",
    re.IGNORECASE,
)


def parse_chainage_to_meters(raw: object) -> Optional[float]:
    """Convert any supported highway chainage string or number into canonical meters.

    Supported formats:
      - '14+200', 'CH 14+200', 'Ch. 14+200.50' -> 14200.0 / 14200.5
      - 'Km 14.200', '14.200 KM' -> 14200.0
      - '14200 m' -> 14200.0
    Returns None if unparseable (never fabricates a station).
    """
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if val >= 0 else None

    text = str(raw).strip()
    if not text:
        return None

    m = _PLUS_CHAINAGE_RE.search(text)
    if m:
        km = int(m.group(1))
        meters = float(m.group(2))
        if meters >= 1000.0:
            # Handle malformed e.g. 14+1200 defensively
            return round(km * 1000.0 + meters, 3)
        return round(km * 1000.0 + meters, 3)

    m = _KM_PREFIX_RE.search(text)
    if m:
        return round(float(m.group(1)) * 1000.0, 3)

    m = _KM_SUFFIX_RE.search(text)
    if m:
        return round(float(m.group(1)) * 1000.0, 3)

    m = _METER_RE.search(text)
    if m:
        return round(float(m.group(1)), 3)

    # Pure decimal number: treat <= 1500 as km if clearly small? No, ambiguous!
    # Do not guess unitless numbers unless caller explicitly knows unit.
    return None


def format_meters_to_chainage(meters: float) -> str:
    """Format canonical meters into standard NHAI 'KK+MMM' notation."""
    if meters < 0:
        return f"-{format_meters_to_chainage(abs(meters))}"
    km = int(meters // 1000)
    rem = meters - km * 1000
    if abs(rem - round(rem)) < 1e-3:
        return f"{km}+{int(round(rem)):03d}"
    return f"{km}+{rem:06.2f}"


def normalize_track(raw_track: Optional[str], context: str = "") -> str:
    """Normalize carriageway spatial tracks while keeping parallel tracks isolated."""
    combined = f"{raw_track or ''} {context or ''}".upper()
    if any(tok in combined for tok in ("SR_LHS", "SR-LHS", "LHS SERVICE", "SERVICE ROAD LHS", "SERVICE ROAD (LHS)", "LEFT SERVICE")):
        return "SR_LHS"
    if any(tok in combined for tok in ("SR_RHS", "SR-RHS", "RHS SERVICE", "SERVICE ROAD RHS", "SERVICE ROAD (RHS)", "RIGHT SERVICE")):
        return "SR_RHS"
    if any(tok in combined for tok in ("RAMP", "SLIP ROAD", "INTERCHANGE LOOP", "LOOP")):
        return "RAMP"
    if any(tok in combined for tok in ("MCW", "MAIN CARRIAGEWAY", "MAIN HIGHWAY", "CARRIAGEWAY")):
        return "MCW"
    if raw_track:
        cleaned = re.sub(r"[^A-Z0-9_]+", "_", raw_track.strip().upper()).strip("_")
        if cleaned:
            return cleaned
    return "MCW"


_ROMAN_MAP = {
    "I": "1",
    "II": "2",
    "III": "3",
    "IV": "4",
    "V": "5",
    "VI": "6",
    "VII": "7",
    "VIII": "8",
    "IX": "9",
    "X": "10",
}


def normalize_entity_id(raw_id: str, entity_type: Optional[str] = None) -> Tuple[str, str]:
    """Normalize structure, curve, PVI, and TCS identifiers into canonical tokens.

    Returns (canonical_id, inferred_entity_type).
    """
    text = re.sub(r"\s+", " ", raw_id.strip().upper())

    # TCS normalization e.g. "TCS - II" -> "TCS-2"
    tcs_m = re.search(r"\bTCS[\s\-_]*([IVX]+|\d+[A-Z]?|[A-Z])\b", text)
    if tcs_m or entity_type == "TCS":
        token = tcs_m.group(1) if tcs_m else text.split()[-1]
        token = _ROMAN_MAP.get(token, token)
        return f"TCS-{token}", "TCS"

    # Curve normalization e.g. "Curve 04", "HC-4" -> "HC-004"
    curve_m = re.search(r"\b(?:HC|CURVE|CRV)[\s\-_#]*(\d+)\b", text)
    if curve_m or entity_type == "CURVE":
        num = int(curve_m.group(1)) if curve_m else 0
        return (f"HC-{num:03d}" if num else text), "CURVE"

    # PVI normalization
    pvi_m = re.search(r"\bPVI[\s\-_#]*(\d+)\b", text)
    if pvi_m or entity_type == "PVI":
        num = int(pvi_m.group(1)) if pvi_m else 0
        return (f"PVI-{num:03d}" if num else text), "PVI"

    # VUP / PUP / CUP
    for prefix, etype in (("LVUP", "VUP"), ("SVUP", "VUP"), ("VUP", "VUP"), ("PUP", "PUP"), ("CUP", "PUP")):
        m = re.search(rf"\b{prefix}[\s\-_#]*(\d+)\b", text)
        if m:
            return f"{prefix}-{int(m.group(1)):03d}", etype

    # Bridges & ROBs
    for prefix in ("MJB", "MNB", "ROB", "RUB", "FLYOVER", "BRIDGE", "BR"):
        m = re.search(rf"\b{prefix}[\s\-_#]*(\d+)\b", text)
        if m:
            norm_prefix = "BR" if prefix in ("BRIDGE", "BR") else prefix
            return f"{norm_prefix}-{int(m.group(1)):03d}", "BRIDGE"

    # Culverts
    for prefix in ("HPC", "BOX", "SLAB", "CULVERT", "CUL"):
        m = re.search(rf"\b{prefix}[\s\-_#]*(\d+)\b", text)
        if m:
            norm_prefix = "CUL" if prefix in ("CULVERT", "CUL") else prefix
            return f"{norm_prefix}-{int(m.group(1)):03d}", "CULVERT"

    cleaned = re.sub(r"[^A-Z0-9\-]+", "-", text).strip("-")
    return cleaned or "UNKNOWN", (entity_type or "STRUCTURE")
