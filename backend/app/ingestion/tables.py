"""Helpers that make sense of tables as they are printed in real DPR packages."""

import re
from typing import Any, Dict, List, Optional, Tuple

CHAINAGE_RE = re.compile(r"\b(\d{1,4})\s*\+\s*(\d{3}(?:\.\d+)?)")
_SERIAL_RE = re.compile(r"^\(?(?:\d{1,3}|[ivx]{1,4}|[a-z])\)?\.?$", re.IGNORECASE)
_VALUE_RE = re.compile(r"^(?:rs\.?\s*)?[-+]?\d[\d.,\s x]*(?:nos?\.?|km|mm|m|cr\.?|%)?$", re.IGNORECASE)

# Order matters: the light/smaller types also contain the words "vehicular underpass"
_STRUCTURE_PATTERNS = (
    ("LVUP", r"\bLVUPS?\b|light\s+vehic\w*"),
    ("SVUP", r"\bSVUPS?\b|small(?:er)?\s+vehic\w*"),
    ("PUP", r"\b[PC]UPS?\b|pedestrian\s*/?\s*(?:cattle\s*)?(?:underpass|subway)|cattle\s*/?\s*(?:pedestrian\s*)?underpass"),
    ("VUP", r"\bVUPS?\b|vehic\w*\s+underpass"),
    ("FLYOVER", r"\bflyovers?\b"),
    ("MJB", r"major\s+bridges?"),
    ("MNB", r"minor\s+bridges?"),
    ("BOX", r"box\s+culverts?"),
    ("HPC", r"pipe\s+culverts?"),
    ("FOB", r"foot\s+over\s*bridges?"),
)
ENTITY_TYPE = {"LVUP": "VUP", "SVUP": "VUP", "VUP": "VUP", "PUP": "PUP", "BOX": "CULVERT", "HPC": "CULVERT"}


def structure_type(text: str) -> Optional[str]:
    """Return the single structure type named in the text, or None when there is none or more than one."""
    found = [t for t, pattern in _STRUCTURE_PATTERNS if re.search(pattern, text, re.IGNORECASE)]
    if "VUP" in found and len(found) > 1:
        found.remove("VUP")
    return found[0] if len(found) == 1 else None


def chainage_label(meters: float) -> str:
    return f"{int(meters // 1000)}+{int(meters % 1000):03d}"


def normalize_span(text: str) -> Optional[str]:
    """'1 x 20.00 m' -> '1x20'. Multi-part arrangements keep their order."""
    cleaned = re.sub(r"\s+|m\b|Ø|\(.*?\)", "", text.lower()).replace("×", "x").replace("*", "x")
    cleaned = re.sub(r"(\d+)\.0+(?=\D|$)", r"\1", cleaned)
    return cleaned if re.search(r"\d+x\d", cleaned) else None


def clean(cell: Any) -> str:
    return " ".join(str(cell if cell is not None else "").split())


def is_data_row(cells: List[str]) -> bool:
    texts = [t for t in cells if t]
    if not texts:
        return False
    if any(CHAINAGE_RE.search(t) for t in texts) or texts[0].lower() == "nil":
        return True
    values = sum(1 for t in texts if _VALUE_RE.match(t))
    return values >= 2 or (values >= 1 and len(texts) >= 2 and _SERIAL_RE.match(texts[0]) is not None)


def split_header(rows: List[List[Any]]) -> Tuple[int, List[str], List[int]]:
    """Return (first data row, header text per kept column, kept column indexes).

    Printed tables often place a heading one or two grid columns away from its values, so each heading
    is attached to the nearest column that actually holds data.
    """
    texts = [[clean(c) for c in r] for r in rows]
    first = next((i for i, r in enumerate(texts) if is_data_row(r)), len(texts))
    data = texts[first:]
    kept = [c for c in range(len(texts[0])) if any(c < len(r) and r[c] for r in data)]
    if not kept:
        return first, [], []
    parts: Dict[int, List[str]] = {c: [] for c in kept}
    for row in texts[:first]:
        for c, text in enumerate(row):
            if text:
                parts[min(kept, key=lambda k: (abs(k - c), k))].append(text)
    return first, [" ".join(parts[c]).lower() for c in kept], kept


def summary_records(rows: List[List[Any]]) -> List[Tuple[str, str, Dict[str, Any], int]]:
    """Read structure totals and sub-estimate amounts. Returns (kind, id, attributes, row index)."""
    texts = [[clean(c) for c in r] for r in rows]
    out: List[Tuple[str, str, Dict[str, Any], int]] = []

    def column(*names: str) -> Optional[int]:
        return next((c for r in texts for c, t in enumerate(r) if t.lower().rstrip(":") in names), None)

    joined = " ".join(" ".join(r) for r in texts).lower()
    total_col = column("total") if "structure" in joined else None
    if total_col is None and "proposed features" in joined:
        total_col = column("proposed")
    retain_col = column("retain", "retained")

    def count(row: List[str], col: Optional[int]) -> Optional[int]:
        m = re.fullmatch(r"(\d{1,3})\s*(?:nos?\.?)?", row[col], re.IGNORECASE) if col is not None and col < len(row) else None
        return int(m.group(1)) if m else None

    amount_col = next((c for r in texts for c, t in enumerate(r) if re.match(r"amount\b", t, re.IGNORECASE)), None)
    for i, row in enumerate(texts):
        label = next((t for t in row if re.search(r"[a-z]{3}", t, re.IGNORECASE)), "")
        kind = structure_type(label) if len(label) <= 45 else None
        total = count(row, total_col)
        if kind and total is not None:
            out.append(("STRUCTURE_COUNT", kind, {"structure_count": total - (count(row, retain_col) or 0)}, i))
        sub = re.match(r"sub[\s-]*estimate\s*no\.?\s*(\d+\s*[A-Z]?)\s*[:\-]", label, re.IGNORECASE)
        is_total = re.match(r"total civil cost\s*:?$", label, re.IGNORECASE)
        if sub or is_total:
            # A table continued from the previous page has no "Amount" heading: take its last money value
            money = [t for t in row if re.match(r"(?:rs\.?|₹)?\s*\d[\d,]{4,}(?:\.\d+)?$", t, re.IGNORECASE)]
            cell = row[amount_col] if amount_col is not None and amount_col < len(row) else (money[-1] if money else "")
            m = re.search(r"\d[\d,]*(?:\.\d+)?", cell)
            if m:
                key = f"SUB-ESTIMATE {sub.group(1).replace(' ', '').upper()}" if sub else "TOTAL CIVIL COST"
                out.append(("COST_SUMMARY", key, {"amount_inr": float(m.group(0).replace(",", "")), "label": label[:120]}, i))
    return out
