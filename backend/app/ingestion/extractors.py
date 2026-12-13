"""Stage 1: Multi-modal document extraction & digital quality gate."""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
import csv
import io
import re
from typing import Any, Dict, List, Optional, Tuple
import zipfile

import fitz  # PyMuPDF
import openpyxl
import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException
from lxml import etree
from PIL import Image

from app.engine.normalizer import (
    normalize_entity_id,
    normalize_track,
    parse_chainage_to_meters,
)
from app.ingestion.tables import (
    CHAINAGE_RE,
    ENTITY_TYPE,
    chainage_label,
    normalize_span,
    split_header,
    structure_type,
    summary_records,
)

EXCEL_FORMULA_ERRORS = ("#REF!", "#DIV/0!", "#N/A", "#VALUE!", "#NAME?", "#NUM!")

SUPPORTED_EXTENSIONS = {
    "DPR": {".pdf"},
    "SCHEDULES": {".pdf", ".xlsx", ".xls"},
    "BOQ": {".xlsx", ".xls", ".csv", ".pdf"},
    "ALIGNMENT": {".kmz", ".kml", ".xlsx", ".csv"},
    "DRAWINGS": {".pdf", ".png", ".jpg", ".jpeg"},
    "CAD": {".dxf"},  # .dwg is explicitly tracked as unsupported future integration
}


@dataclass
class ExtractedPageInfo:
    page_number: int
    width_pt: float
    height_pt: float
    estimated_dpi: Optional[float]
    char_count: int
    is_scanned_low_dpi: bool
    is_empty: bool
    has_raster_table: bool
    text: str
    lines_with_bbox: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class FormulaErrorRecord:
    sheet_name: str
    cell_ref: str
    row_number: int
    formula: str
    error_token: str


@dataclass
class ExtractedEntityRecord:
    entity_type: str
    canonical_id: str
    raw_identifier: str
    track: str
    chainage_m: Optional[float]
    end_chainage_m: Optional[float] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    page_number: int = 1
    bbox: Optional[Dict[str, float]] = None
    snippet: str = ""
    attributes: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ExtractedSegmentRecord:
    track: str
    start_chainage_m: float
    end_chainage_m: float
    stated_length_m: Optional[float]
    tcs_id: Optional[str]
    description: str
    page_number: int = 1
    bbox: Optional[Dict[str, float]] = None
    geometry_coords: Optional[List[List[float]]] = None


@dataclass
class ExtractedBOQRecord:
    sheet_name: str
    row_number: int
    page_number: int
    item_no: str
    description: str
    unit: str
    stated_quantity: Decimal
    stated_rate: Decimal
    stated_amount: Decimal
    is_lump_sum: bool
    formula_error: Optional[str] = None
    bbox: Optional[Dict[str, float]] = None


@dataclass
class ExtractedDeviationRecord:
    track: str
    start_chainage_m: float
    end_chainage_m: float
    parameter: str
    approved_value: float
    unit: str
    approval_reference: str
    page_number: int = 1
    notes: str = ""


@dataclass
class DocumentExtractionResult:
    page_count: int = 0
    pages: List[ExtractedPageInfo] = field(default_factory=list)
    formula_errors: List[FormulaErrorRecord] = field(default_factory=list)
    entities: List[ExtractedEntityRecord] = field(default_factory=list)
    segments: List[ExtractedSegmentRecord] = field(default_factory=list)
    boq_items: List[ExtractedBOQRecord] = field(default_factory=list)
    deviations: List[ExtractedDeviationRecord] = field(default_factory=list)
    quality_issues: List[Dict[str, Any]] = field(default_factory=list)
    status: str = "COMPLETED"
    error_message: Optional[str] = None


def _norm_bbox(rect: Tuple[float, float, float, float], w: float, h: float) -> Optional[Dict[str, float]]:
    if w <= 0 or h <= 0:
        return None
    x0, y0, x1, y1 = rect
    return {
        "x0": round(max(0.0, min(1.0, x0 / w)), 5),
        "y0": round(max(0.0, min(1.0, y0 / h)), 5),
        "x1": round(max(0.0, min(1.0, x1 / w)), 5),
        "y1": round(max(0.0, min(1.0, y1 / h)), 5),
    }


def _to_decimal(val: Any) -> Decimal:
    if val is None or isinstance(val, bool):
        return Decimal("0")
    if isinstance(val, Decimal):
        return val
    text = str(val).strip().replace(",", "").replace("₹", "").replace("Rs.", "").replace("INR", "").strip()
    if not text or text in ("-", "--", "NA", "N/A"):
        return Decimal("0")
    try:
        return Decimal(text)
    except InvalidOperation:
        return Decimal("0")


_NUMBER_RE = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?")
_PLAIN_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_RATIO_RE = re.compile(r"\d\s*(?:in|:)\s*\d", re.IGNORECASE)


def _to_float(val: Any) -> Optional[float]:
    """Return the first number in a cell ('5.5 m' -> 5.5), or None when the cell holds no usable number."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float, Decimal)):
        return float(val)
    text = str(val)
    if _RATIO_RE.search(text):  # '1 in 40' is a ratio, not the value 1
        return None
    m = _NUMBER_RE.search(text)
    return float(m.group(0).replace(",", "")) if m else None


def _header_has(header: str, keyword: str) -> bool:
    """Match a keyword at a word start; keywords of up to 3 letters must match the whole word."""
    tail = r"(?![a-z0-9])" if len(keyword) <= 3 else ""
    return re.search(rf"(?<![a-z0-9]){re.escape(keyword)}{tail}", header) is not None


_TECHNICAL_KEYWORDS = (
    "chainage", "radius", "superelevation", "super elevation", "transition", "gradient", "clearance",
    "quantity", "qty", "rate", "amount", "tcs", "typical cross", "pvi", "curve",
)
_HEADER_KEYWORDS = _TECHNICAL_KEYWORDS + (
    "item", "description", "particular", "unit", "from", "to", "length", "structure", "bridge", "culvert",
    "station", "track", "carriageway", "side", "id", "sl", "sr", "design ch", "span", "skew", "k value", "k-value", "tangent", "grade",
)


def _cell_texts(row: List[Tuple[Any, Any, str]]) -> List[str]:
    return [" ".join(str(v if v is not None else (f if f is not None else "")).split()).lower() for f, v, _ in row]


def _keyword_cells(texts: List[str], keywords: Tuple[str, ...]) -> int:
    return sum(1 for t in texts if 0 < len(t) <= 60 and any(_header_has(t, k) for k in keywords))


def _technical_keyword_count(texts: List[str]) -> int:
    short = [t.lower() for t in texts if len(t) <= 60]
    return sum(1 for k in _TECHNICAL_KEYWORDS if any(_header_has(t, k) for t in short))


def _find_header(rows_raw: List[List[Tuple[Any, Any, str]]]) -> Tuple[int, List[str]]:
    """Locate the header (merging a two-row header). Returns (index of first data row, header texts)."""
    texts = [_cell_texts(r) for r in rows_raw[:15]]
    scores = [_keyword_cells(t, _HEADER_KEYWORDS) for t in texts]
    if not scores or max(scores) < 2:
        return 0, []
    idx = scores.index(max(scores))

    def is_header_like(i: int) -> bool:
        return (
            0 <= i < len(texts)
            and scores[i] >= 1
            and sum(1 for t in texts[i] if t) >= 2
            and not any(re.search(r"\d", t) for t in texts[i])
        )

    if is_header_like(idx + 1):
        first, last = idx, idx + 1
    elif is_header_like(idx - 1):
        first, last = idx - 1, idx
    else:
        first, last = idx, idx
    merged = [" ".join(p for p in parts if p) for parts in zip(*texts[first : last + 1])]
    return last + 1, merged


def _is_column_number_row(row: List[Tuple[Any, Any, str]]) -> bool:
    """Detect the '1 | 2 | 3 | 4' row that often sits under a printed table header."""
    cells = [t.strip("()") for t in _cell_texts(row) if t]
    return len(cells) >= 3 and cells == [str(i) for i in range(1, len(cells) + 1)]


def _clearance_param(canonical_id: str, context: str) -> Optional[str]:
    """Map a clearance value to the rule parameter for its underpass type (None for bridges, ROBs etc.)."""
    text = f"{canonical_id} {context}".upper()
    if re.search(r"\b(?:LVUP|SVUP)\b|LIGHT VEHIC|SMALL(?:ER)? VEHIC", text):
        return "lvup_vertical_clearance_m"
    if re.search(r"\b(?:PUP|CUP)\b|PEDESTRIAN|CATTLE", text):
        return "pup_vertical_clearance_m"
    if re.search(r"\bVUP\b|VEHICULAR UNDERPASS", text):
        return "vup_vertical_clearance_m"
    return None


_STRUCT_LINE_RE = re.compile(
    r"\b(?P<id>(?:MJB|MNB|ROB|RUB|VUP|LVUP|SVUP|PUP|CUP|HPC|BOX|SLAB|CULVERT|BRIDGE|HC|CURVE|PVI|TCS)[\s\-_#]*(?:[IVX]+|\d+[A-Z]?))\b",
    re.IGNORECASE,
)
_CHAINAGE_ANY_RE = re.compile(
    r"(?:CH(?:AINAGE)?\.?\s*\d{1,4}\s*\+\s*\d{1,3}(?:\.\d+)?|\b\d{1,4}\s*\+\s*\d{1,3}(?:\.\d+)?|\bKM\.?\s*\d{1,4}(?:\.\d+)?|\b\d{1,4}(?:\.\d+)?\s*KM\b)",
    re.IGNORECASE,
)
_RADIUS_RE = re.compile(r"\b(?:R|RADIUS)\s*[=:]?\s*(\d+(?:\.\d+)?)\s*M?\b", re.IGNORECASE)
_SUPERELEV_RE = re.compile(r"\b(?:E|SE|SUPERELEVATION)\s*[=:]?\s*(\d+(?:\.\d+)?)\s*%", re.IGNORECASE)
_TRANSITION_RE = re.compile(r"\b(?:LS|TRANSITION(?:\s*LENGTH)?)\s*[=:]?\s*(\d+(?:\.\d+)?)\s*M?\b", re.IGNORECASE)
_GRADIENT_RE = re.compile(r"\b(?:GRADIENT|GRADE|G1|G2)\s*[=:]?\s*([+-]?\d+(?:\.\d+)?)\s*%", re.IGNORECASE)
_KVAL_RE = re.compile(r"\bK[\s\-_]*(?:VALUE)?\s*[=:]?\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
_CLEARANCE_RE = re.compile(r"\b(?:CLEARANCE|VERT\.?\s*CLEARANCE)\s*[=:]?\s*(\d+(?:\.\d+)?)\s*M?\b", re.IGNORECASE)
_TCS_INTERVAL_RE = re.compile(
    r"(?P<from>(?:CH\.?\s*)?\d+\+\d+(?:\.\d+)?|\bKm\s*\d+\.\d+)\s*(?:to|-|–)\s*(?P<to>(?:CH\.?\s*)?\d+\+\d+(?:\.\d+)?|\bKm\s*\d+\.\d+).*?(?P<tcs>TCS[\s\-_]*(?:[IVX]+|\d+[A-Z]?|[A-Z]))",
    re.IGNORECASE,
)
_LENGTH_M_RE = re.compile(r"\b(?:LEN(?:GTH)?\s*[=:]?\s*|L\s*=\s*)(\d+(?:\.\d+)?)\s*(KM|M)?\b", re.IGNORECASE)
_DEVIATION_RE = re.compile(
    r"(?:SCHEDULE[\s\-]*D|APPROVED\s+DEVIATION).*?(?P<from>(?:CH\.?\s*)?\d+\+\d+(?:\.\d+)?)\s*(?:to|-|–)\s*(?P<to>(?:CH\.?\s*)?\d+\+\d+(?:\.\d+)?).*?(?P<param>horizontal_radius_m|superelevation_pct|transition_length_m|vertical_gradient_pct|lvup_vertical_clearance_m|pup_vertical_clearance_m|vup_vertical_clearance_m|crest_k_value|sag_k_value)\s*[=:]?\s*(?P<val>\d+(?:\.\d+)?)(?:.*?REF(?:ERENCE)?\s*[=:]?\s*(?P<ref>[A-Z0-9/\-_]+))?",
    re.IGNORECASE,
)


_CALLOUT_RE = re.compile(
    r"TYPE:?\s*(?P<type>[A-Z ]+?)\s*\n\s*CHAINAGE:?\s*(?P<ch>\d{1,4}\+\d{3})\b\s*\n\s*SPAN:?\s*(?P<span>[^\n]+)",
    re.IGNORECASE,
)


def _scan_structure_callouts(lines: List[Dict[str, Any]], page_number: int, result: DocumentExtractionResult) -> None:
    """Read 'TYPE / CHAINAGE / SPAN' labels printed beside structures on plan & profile sheets."""
    text, starts = "", []
    for ln in lines:
        starts.append((len(text), ln.get("bbox")))
        text += ln["text"].strip() + "\n"
    for m in _CALLOUT_RE.finditer(text):
        kind = structure_type(m.group("type"))
        ch_m = parse_chainage_to_meters(m.group("ch"))
        if not kind or ch_m is None:
            continue
        attributes: Dict[str, Any] = {"structure_type": kind}
        if span := normalize_span(m.group("span")):
            attributes["span"] = span
        result.entities.append(
            ExtractedEntityRecord(
                entity_type=ENTITY_TYPE.get(kind, "BRIDGE"), canonical_id=f"{kind}@{chainage_label(ch_m)}",
                raw_identifier=m.group("type").strip(), track="MCW", chainage_m=ch_m, page_number=page_number,
                bbox=next((box for p, box in reversed(starts) if p <= m.start("ch")), None),
                snippet=" ".join(m.group(0).split()), attributes=attributes,
            )
        )


def _scan_text_lines_for_entities(
    lines_with_bbox: List[Dict[str, Any]],
    page_number: int,
    doc_category: str,
    filename: str,
    result: DocumentExtractionResult,
) -> None:
    """Deterministically extract canonical structures, TCS intervals, and Schedule-D entries."""
    is_sched_d = "schedule_d" in filename.lower() or "schedule-d" in filename.lower() or "deviation" in filename.lower()
    is_sched_b = doc_category == "SCHEDULES" or "schedule_b" in filename.lower() or "schedule-b" in filename.lower()

    for line in lines_with_bbox:
        text = line["text"].strip()
        if not text:
            continue
        bbox = line.get("bbox")
        track = normalize_track(None, text)

        # Schedule-D deviation parsing
        dev_m = _DEVIATION_RE.search(text)
        if dev_m or (is_sched_d and "approved" in text.lower()):
            if dev_m:
                start_m = parse_chainage_to_meters(dev_m.group("from"))
                end_m = parse_chainage_to_meters(dev_m.group("to"))
                if start_m is not None and end_m is not None:
                    result.deviations.append(
                        ExtractedDeviationRecord(
                            track=track,
                            start_chainage_m=min(start_m, end_m),
                            end_chainage_m=max(start_m, end_m),
                            parameter=dev_m.group("param").lower(),
                            approved_value=float(dev_m.group("val")),
                            unit="",
                            approval_reference=(dev_m.group("ref") or f"SCH-D-P{page_number}"),
                            page_number=page_number,
                            notes=text[:240],
                        )
                    )

        # Schedule B / Corridor TCS intervals
        tcs_m = _TCS_INTERVAL_RE.search(text)
        if tcs_m:
            s_m = parse_chainage_to_meters(tcs_m.group("from"))
            e_m = parse_chainage_to_meters(tcs_m.group("to"))
            tcs_id, _ = normalize_entity_id(tcs_m.group("tcs"), "TCS")
            stated_len = None
            len_m = _LENGTH_M_RE.search(text)
            if len_m:
                raw_l = float(len_m.group(1))
                unit = (len_m.group(2) or "M").upper()
                stated_len = raw_l * 1000.0 if unit == "KM" else raw_l
            if s_m is not None and e_m is not None:
                result.segments.append(
                    ExtractedSegmentRecord(
                        track=track,
                        start_chainage_m=s_m,
                        end_chainage_m=e_m,
                        stated_length_m=stated_len,
                        tcs_id=tcs_id,
                        description=text[:250],
                        page_number=page_number,
                        bbox=bbox,
                    )
                )

        # Structure / Curve / PVI identifiers
        struct_m = _STRUCT_LINE_RE.search(text)
        if struct_m:
            raw_id = struct_m.group("id")
            canon_id, etype = normalize_entity_id(raw_id)
            if etype == "TCS" and tcs_m:
                continue
            ch_matches = _CHAINAGE_ANY_RE.findall(text)
            ch_m = parse_chainage_to_meters(ch_matches[0]) if ch_matches else None
            end_ch_m = parse_chainage_to_meters(ch_matches[1]) if len(ch_matches) > 1 else None

            attrs: Dict[str, Any] = {}
            if r_m := _RADIUS_RE.search(text):
                attrs["horizontal_radius_m"] = float(r_m.group(1))
            if se_m := _SUPERELEV_RE.search(text):
                attrs["superelevation_pct"] = float(se_m.group(1))
            if tr_m := _TRANSITION_RE.search(text):
                attrs["transition_length_m"] = float(tr_m.group(1))
            if gr_m := _GRADIENT_RE.search(text):
                attrs["vertical_gradient_pct"] = abs(float(gr_m.group(1)))
            if kv_m := _KVAL_RE.search(text):
                if "sag" in text.lower() or "valley" in text.lower():
                    attrs["sag_k_value"] = float(kv_m.group(1))
                else:
                    attrs["crest_k_value"] = float(kv_m.group(1))
            if cl_m := _CLEARANCE_RE.search(text):
                clr_param = _clearance_param(canon_id, text)
                if clr_param:
                    attrs[clr_param] = float(cl_m.group(1))

            result.entities.append(
                ExtractedEntityRecord(
                    entity_type=etype,
                    canonical_id=canon_id,
                    raw_identifier=raw_id,
                    track=track,
                    chainage_m=ch_m,
                    end_chainage_m=end_ch_m,
                    page_number=page_number,
                    bbox=bbox,
                    snippet=text[:300],
                    attributes=attrs,
                )
            )


def _count_records(result: DocumentExtractionResult) -> int:
    return len(result.entities) + len(result.segments) + len(result.boq_items) + len(result.deviations)


def _add_summary_records(
    rows: List[List[Any]],
    page_number: int,
    sheet: str,
    result: DocumentExtractionResult,
    bboxes: Optional[List[Optional[Dict[str, float]]]] = None,
) -> int:
    """Store structure totals and sub-estimate amounts for cross-document comparison."""
    records = summary_records(rows)
    for kind, key, attributes, i in records:
        result.entities.append(
            ExtractedEntityRecord(
                entity_type=kind, canonical_id=key, raw_identifier=str(attributes.get("label", key)), track="MCW",
                chainage_m=None, page_number=page_number, bbox=bboxes[i] if bboxes else None,
                snippet=f"{sheet}: {key}", attributes=attributes,
            )
        )
    return len(records)


@dataclass
class _TableContext:
    """What the last table on a page passes on to a table that continues on the next page."""

    headers: List[str] = field(default_factory=list)
    structure: Optional[str] = None


def _extract_pdf_tables(
    page: Any,
    page_num: int,
    doc_category: str,
    filename: str,
    result: DocumentExtractionResult,
    carried: _TableContext,
    lines: List[Dict[str, Any]],
) -> Tuple[List[Any], _TableContext, bool]:
    """Read ruled tables on a page through the same semantics as Excel sheets.

    Returns (areas of tables that were read, context for the next page, whether a technical table was
    found that could not be read). Context is used only by the first table of the next page, when that
    table starts directly with data or repeats the same headings.
    """
    read_areas: List[Any] = []
    unread = False
    context = _TableContext()
    left, top, _, _ = page.bbox

    def normalized(box: Tuple[float, float, float, float]) -> Optional[Dict[str, float]]:
        x0, y0, x1, y1 = box
        return _norm_bbox((x0 - left, y0 - top, x1 - left, y1 - top), float(page.width), float(page.height))

    # One-column fragments are cells of a larger table's heading
    tables = [t for t in page.find_tables() if max((len(r.cells) for r in t.rows), default=0) > 1]
    tables.sort(key=lambda t: t.bbox[1])
    previous_bottom = 0.0
    for table_no, table in enumerate(tables):
        area = normalized(table.bbox)
        rows = table.extract()
        bboxes = [normalized(r.bbox) for r in table.rows]
        above = [
            ln["text"] for ln in lines
            if area and ln["bbox"] and previous_bottom <= ln["bbox"]["y0"] and ln["bbox"]["y1"] <= area["y0"] + 0.005
        ]
        previous_bottom = area["y1"] if area else previous_bottom
        heading = next((t for t in map(structure_type, reversed(above[-8:])) if t), None)

        if _add_summary_records(rows, page_num, filename, result, bboxes):
            read_areas.append(area)
            context = _TableContext()
            continue

        first, headers, kept = split_header(rows)
        if not kept:
            # Only the heading rows fit on this page: the values open the next one
            columns = [" ".join(" ".join(str(c or "").split()) for c in col).strip().lower() for col in zip(*rows)]
            if _keyword_cells(columns, _HEADER_KEYWORDS) >= 2:
                context = _TableContext(columns, heading)
            continue
        if first == 0:
            if table_no == 0 and len(carried.headers) == len(kept):
                headers = carried.headers
            else:
                unread = unread or _technical_keyword_count([str(c or "") for c in rows[0]]) >= 1
                context = _TableContext()
                continue
        elif _keyword_cells(headers, _HEADER_KEYWORDS) < 2:
            unread = unread or _technical_keyword_count(headers) >= 1
            context = _TableContext()
            continue
        repeats_headings = set(" ".join(headers).split()) == set(" ".join(carried.headers).split())
        if heading is None and table_no == 0 and (repeats_headings or not carried.headers):
            heading = carried.structure
        context = _TableContext(headers, heading)
        before = _count_records(result)
        _parse_excel_sheet_semantics(
            "Table", page_num, [[(r[c], r[c], "") for c in kept] for r in rows], doc_category, filename, result,
            header=(first, headers), row_bboxes=bboxes, structure=heading,
        )
        is_nil = any(str(c or "").strip().lower() == "nil" for c in rows[first])
        if _count_records(result) > before or is_nil:
            read_areas.append(area)
        elif _technical_keyword_count(headers) >= 2:
            unread = True
    # A heading printed after the last table belongs to the table that opens the next page
    trailing = [ln["text"] for ln in lines if ln["bbox"] and ln["bbox"]["y0"] >= previous_bottom]
    if next_heading := next((t for t in map(structure_type, reversed(trailing[-8:])) if t), None):
        context = _TableContext(context.headers, next_heading)
    return read_areas, context, unread


def _inside_any(bbox: Optional[Dict[str, float]], areas: List[Any]) -> bool:
    if not bbox:
        return False
    cx, cy = (bbox["x0"] + bbox["x1"]) / 2, (bbox["y0"] + bbox["y1"]) / 2
    return any(a and a["x0"] <= cx <= a["x1"] and a["y0"] <= cy <= a["y1"] for a in areas)


def extract_pdf_document(file_path: Path, doc_category: str, filename: str) -> DocumentExtractionResult:
    """Stream-extract PDF text, lines, bounding boxes, and page quality metrics."""
    result = DocumentExtractionResult()
    try:
        doc = fitz.open(str(file_path))
    except Exception as exc:
        result.status = "FAILED"
        result.error_message = f"Unreadable PDF: {exc}"
        result.quality_issues.append(
            {
                "type": "UNREADABLE_DOCUMENT",
                "page_number": 1,
                "detail": result.error_message,
            }
        )
        return result

    table_pages: List[Any] = []
    if doc_category not in ("DRAWINGS", "CAD"):
        try:
            table_pages = list(pdfplumber.open(str(file_path)).pages)
        except Exception:  # Lines are still scanned; pages with technical tables are reported as unread
            table_pages = []
    try:
        result.page_count = len(doc)
        if result.page_count == 0:
            result.status = "FAILED"
            result.error_message = "PDF contains 0 pages."
            result.quality_issues.append(
                {"type": "UNREADABLE_DOCUMENT", "page_number": 1, "detail": result.error_message}
            )
            return result

        carried = _TableContext()
        for page_idx in range(result.page_count):
            page = doc[page_idx]
            page_num = page_idx + 1
            rect = page.rect
            width_pt, height_pt = float(rect.width), float(rect.height)

            text = page.get_text("text") or ""
            stripped = text.strip()
            char_count = len(stripped)

            # Extract line-level bounding boxes
            text_dict = page.get_text("dict", flags=fitz.TEXTFLAGS_DICT & ~fitz.TEXT_PRESERVE_IMAGES)
            lines_with_bbox: List[Dict[str, Any]] = []
            for block in text_dict.get("blocks", []):
                if block.get("type") != 0:
                    continue
                for line in block.get("lines", []):
                    spans_text = "".join(s.get("text", "") for s in line.get("spans", []))
                    if spans_text.strip():
                        lines_with_bbox.append(
                            {
                                "text": spans_text.strip(),
                                "bbox": _norm_bbox(tuple(line["bbox"]), width_pt, height_pt),
                            }
                        )

            # Estimate raster image DPI and scan coverage
            images = page.get_image_info()  # Sizes only: decoding every image is very slow on drawing sets
            est_dpi: Optional[float] = None
            max_img_cov = 0.0
            for img in images:
                ir = fitz.Rect(img["bbox"])
                max_img_cov = max(max_img_cov, (ir.width * ir.height) / max(width_pt * height_pt, 1.0))
                if img["width"] > 0 and img["height"] > 0:
                    dpi_val = min(img["width"] / max(ir.width / 72.0, 0.01), img["height"] / max(ir.height / 72.0, 0.01))
                    est_dpi = dpi_val if est_dpi is None else min(est_dpi, dpi_val)

            is_scanned_low_dpi = bool(
                images and char_count < 60 and (est_dpi is not None and est_dpi < 150.0)
            )
            is_empty = bool(
                char_count < 25 and not images
            ) or bool(
                "annexure" in stripped.lower() and char_count < 90 and ("blank" in stripped.lower() or "to be submitted" in stripped.lower() or len(lines_with_bbox) <= 2)
            )
            has_raster_table = bool(
                images and max_img_cov > 0.25 and char_count < 120 and doc_category in ("SCHEDULES", "BOQ", "DPR")
            )

            if is_scanned_low_dpi:
                result.quality_issues.append(
                    {
                        "type": "LOW_DPI_SCAN",
                        "page_number": page_num,
                        "detail": f"Scanned page estimated at {est_dpi:.1f} DPI (< 150 DPI threshold) with minimal selectable text.",
                    }
                )
            if has_raster_table:
                result.quality_issues.append(
                    {
                        "type": "FLATTENED_RASTER_TABLE",
                        "page_number": page_num,
                        "detail": "Large raster image detected in table-bearing document with insufficient vector text.",
                    }
                )
            if is_empty:
                result.quality_issues.append(
                    {
                        "type": "EMPTY_ANNEXURE",
                        "page_number": page_num,
                        "detail": f"Page {page_num} appears empty or contains an unpopulated annexure placeholder.",
                    }
                )

            read_areas: List[Any] = []
            unread_table = False
            line_texts = [ln["text"] for ln in lines_with_bbox]
            looks_technical = _technical_keyword_count(line_texts) >= 1 or any(
                structure_type(t) or "estimate" in t.lower() for t in line_texts
            )
            if page_idx < len(table_pages) and (looks_technical or carried.headers):
                table_page = table_pages[page_idx]
                try:
                    read_areas, carried, unread_table = _extract_pdf_tables(
                        table_page, page_num, doc_category, filename, result, carried, lines_with_bbox
                    )
                except PdfminerException:  # Malformed object on this page
                    carried, unread_table = _TableContext(), True
                table_page.close()  # Release cached page objects to keep memory bounded
            _scan_structure_callouts(lines_with_bbox, page_num, result)
            _scan_text_lines_for_entities(
                [ln for ln in lines_with_bbox if not _inside_any(ln["bbox"], read_areas)],
                page_num, doc_category, filename, result,
            )
            got_values = any(
                e.attributes or e.chainage_m is not None for e in result.entities if e.page_number == page_num
            ) or any(r.page_number == page_num for r in (*result.segments, *result.deviations))
            if not read_areas and not got_values:
                # Column headings printed without ruled lines cannot be read reliably: say so instead of guessing
                unread_table = unread_table or _technical_keyword_count(line_texts) >= 3
            if unread_table and doc_category != "DRAWINGS":
                result.quality_issues.append(
                    {"type": "UNREAD_TABLE", "page_number": page_num, "detail": "Technical table found but its values could not be read."}
                )

            result.pages.append(
                ExtractedPageInfo(
                    page_number=page_num,
                    width_pt=width_pt,
                    height_pt=height_pt,
                    estimated_dpi=round(est_dpi, 1) if est_dpi is not None else None,
                    char_count=char_count,
                    is_scanned_low_dpi=is_scanned_low_dpi,
                    is_empty=is_empty,
                    has_raster_table=has_raster_table,
                    text=stripped[:1500],
                    lines_with_bbox=lines_with_bbox,
                )
            )
            # Explicitly drop per-page references for memory-bounded 2GB target
            del page
            del text_dict
    finally:
        if table_pages:
            table_pages[0].pdf.stream.close()
        doc.close()

    return result


def extract_excel_document(file_path: Path, doc_category: str, filename: str) -> DocumentExtractionResult:
    """Extract Excel sheets, live formulas, cached values, formula errors, BOQ, alignment, and Schedule B."""
    result = DocumentExtractionResult()
    try:
        wb_formulas = openpyxl.load_workbook(str(file_path), data_only=False, read_only=True)
        wb_values = openpyxl.load_workbook(str(file_path), data_only=True, read_only=True)
    except Exception as exc:
        result.status = "FAILED"
        result.error_message = f"Unreadable Excel workbook: {exc}"
        result.quality_issues.append(
            {"type": "UNREADABLE_DOCUMENT", "page_number": 1, "detail": result.error_message}
        )
        return result

    try:
        result.page_count = len(wb_formulas.sheetnames)
        hidden: List[str] = []
        for sheet_idx, sheet_name in enumerate(wb_formulas.sheetnames, start=1):
            if wb_formulas[sheet_name].sheet_state != "visible":
                hidden.append(sheet_name)  # Superseded working sheets would create false findings
                continue
            rows_raw = _read_sheet_rows(wb_formulas[sheet_name], wb_values[sheet_name])
            non_empty_cells = 0
            for row in rows_raw:
                for f_val, v_val, coord in row:
                    if f_val is None and v_val is None:
                        continue
                    non_empty_cells += 1
                    token = next(
                        (t for c in (v_val, f_val) if isinstance(c, str) for t in EXCEL_FORMULA_ERRORS if t in c.upper()), None
                    )
                    if token:
                        result.formula_errors.append(
                            FormulaErrorRecord(
                                sheet_name=sheet_name, cell_ref=coord, row_number=int(re.sub(r"\D", "", coord)),
                                formula=str(f_val or ""), error_token=token,
                            )
                        )
            result.pages.append(
                ExtractedPageInfo(
                    page_number=sheet_idx, width_pt=1000.0, height_pt=1000.0, estimated_dpi=None,
                    char_count=non_empty_cells * 6, is_scanned_low_dpi=False, is_empty=(non_empty_cells == 0),
                    has_raster_table=False, text=f"Sheet '{sheet_name}' ({len(rows_raw)} rows read)",
                )
            )
            if non_empty_cells == 0:
                result.quality_issues.append(
                    {"type": "EMPTY_ANNEXURE", "page_number": sheet_idx, "detail": f"Worksheet '{sheet_name}' is completely empty."}
                )
            values = [[v if v is not None else f for f, v, _ in row] for row in rows_raw]
            _add_summary_records(values, sheet_idx, sheet_name, result)
            _parse_excel_sheet_semantics(sheet_name, sheet_idx, rows_raw, doc_category, filename, result)
        if hidden:
            result.quality_issues.append({"type": "HIDDEN_SHEETS", "page_number": 1, "detail": ", ".join(hidden)})
    finally:
        wb_formulas.close()
        wb_values.close()

    return result


_MAX_BLANK_ROWS = 300


def _read_sheet_rows(ws_formulas: Any, ws_values: Any) -> List[List[Tuple[Any, Any, str]]]:
    """Stream (formula, value, cell) rows, stopping after a long blank run.

    Civil 3D exports can declare a million rows. Percent-formatted numbers become text such as '3.4%'.
    """
    for ws in (ws_formulas, ws_values):
        ws.reset_dimensions()
    rows: List[List[Tuple[Any, Any, str]]] = []
    blank = 0
    for row_f, row_v in zip(ws_formulas.iter_rows(), ws_values.iter_rows()):
        row: List[Tuple[Any, Any, str]] = []
        for i in range(max(len(row_f), len(row_v))):
            cell_f = row_f[i] if i < len(row_f) else None
            cell_v = row_v[i] if i < len(row_v) else None
            f_val, v_val = getattr(cell_f, "value", None), getattr(cell_v, "value", None)
            if isinstance(v_val, (int, float)) and not isinstance(v_val, bool):
                if "%" in re.sub(r'"[^"]*"', "", cell_v.number_format or ""):
                    v_val = f"{v_val * 100:.10g}%"
            row.append((f_val, v_val, getattr(cell_f, "coordinate", None) or getattr(cell_v, "coordinate", "A0")))
        if any(str(v if v is not None else (f if f is not None else "")).strip() for f, v, _ in row):
            blank = 0
        else:
            blank += 1
        rows.append(row)
        if blank > _MAX_BLANK_ROWS:
            break
    return rows[: len(rows) - blank]


def _parse_excel_sheet_semantics(
    sheet_name: str,
    sheet_idx: int,
    rows_raw: List[List[Tuple[Any, Any, str]]],
    doc_category: str,
    filename: str,
    result: DocumentExtractionResult,
    header: Optional[Tuple[int, List[str]]] = None,
    row_bboxes: Optional[List[Optional[Dict[str, float]]]] = None,
    structure: Optional[str] = None,
) -> None:
    """Turn a table (Excel sheet, CSV or PDF table) into BOQ items, TCS segments or geometry entities.

    `row_bboxes` is given only for PDF tables, where it supplies the evidence location of each row.
    `structure` is the structure type named in the heading above a PDF table.
    """
    if not rows_raw:
        return
    is_pdf = row_bboxes is not None
    first_data, headers = header if header is not None else _find_header(rows_raw)
    if not headers:
        return
    data_rows = [
        (i + 1, row, row_bboxes[i] if row_bboxes else None)
        for i, row in enumerate(rows_raw)
        if i >= first_data and not _is_column_number_row(row)
    ]

    def find_col(*keywords: str) -> Optional[int]:
        for i, h in enumerate(headers):
            if any(_header_has(h, k) for k in keywords):
                return i
        return None

    def in_km(c_idx: Optional[int]) -> bool:
        return c_idx is not None and _header_has(headers[c_idx], "km")

    def chainage(raw: Any, c_idx: Optional[int]) -> Optional[float]:
        if in_km(c_idx):
            if isinstance(raw, (int, float)) or _PLAIN_NUMBER_RE.fullmatch(str(raw or "").strip()):
                return round(float(raw) * 1000.0, 3)
        return parse_chainage_to_meters(raw)

    # 1. BOQ detection
    col_desc = find_col("description", "particular", "item name")
    col_qty = find_col("qty", "quantity")
    col_rate = find_col("rate", "unit rate")
    col_amt = find_col("amount", "total")
    col_item = find_col("item no", "sl", "sr", "s.no", "s. no", "boq")
    col_unit = find_col("unit", "uom")

    is_boq = doc_category == "BOQ" or "boq" in sheet_name.lower() or "boq" in filename.lower()
    # A recap (description and amount only) or a measurement sheet has nothing to multiply
    if is_boq and None not in (col_desc, col_qty, col_rate, col_amt):
        for r_offset, row, row_bbox in data_rows:
            def val(c_idx: Optional[int]) -> Any:
                if c_idx is None or c_idx >= len(row):
                    return None
                f_v, v_v, _ = row[c_idx]
                return v_v if v_v is not None else f_v

            desc_raw = str(val(col_desc) or "").strip()
            if not desc_raw:
                continue
            item_no = str(val(col_item) or f"R{r_offset}").strip()
            unit = str(val(col_unit) or "").strip().upper()
            qty_raw = val(col_qty)
            rate_raw = val(col_rate)
            amt_raw = val(col_amt)

            # Check if row has formula error
            row_err = None
            for f_v, v_v, _ in row:
                for cand in (f_v, v_v):
                    if isinstance(cand, str):
                        for err in EXCEL_FORMULA_ERRORS:
                            if err in cand.upper():
                                row_err = err
                                break

            lower_desc = desc_raw.lower()
            if any(skip in lower_desc for skip in ("grand total", "sub total", "subtotal", "total amount", "carried over")):
                continue

            is_ls = unit in ("LS", "L.S.", "LUMP SUM", "LUMPSUM") or "lump sum" in lower_desc or "abstract" in lower_desc
            qty = _to_decimal(qty_raw)
            rate = _to_decimal(rate_raw)
            amt = _to_decimal(amt_raw)
            if amt == Decimal("0") and qty > 0 and rate > 0 and not row_err:
                amt = (qty * rate).quantize(Decimal("0.01"))

            result.boq_items.append(
                ExtractedBOQRecord(
                    sheet_name=sheet_name,
                    row_number=r_offset,
                    page_number=sheet_idx,
                    item_no=item_no,
                    description=desc_raw,
                    unit=unit or ("LS" if is_ls else "NOS"),
                    stated_quantity=qty,
                    stated_rate=rate,
                    stated_amount=amt,
                    is_lump_sum=is_ls,
                    formula_error=row_err,
                    bbox=row_bbox,
                )
            )
        return

    # 2. Schedule B / TCS segments
    col_from = find_col("from", "start ch", "start chainage")
    col_to = find_col("to", "end ch", "end chainage")
    col_tcs = find_col("tcs", "typical cross")
    col_len = find_col("length", "len")
    col_r = find_col("radius")
    col_grad = find_col("gradient", "grade")
    col_track = find_col("track", "carriageway", "side")

    # From/To tables of curves, gradients, RE walls, drains etc. are not carriageway (TCS) intervals
    is_tcs_table = col_from is not None and col_to is not None and col_r is None and col_grad is None
    if is_tcs_table and (col_tcs is not None or not is_pdf):
        for r_offset, row, row_bbox in data_rows:
            def val(c_idx: Optional[int]) -> Any:
                if c_idx is None or c_idx >= len(row):
                    return None
                return row[c_idx][1] if row[c_idx][1] is not None else row[c_idx][0]

            s_m = chainage(val(col_from), col_from)
            e_m = chainage(val(col_to), col_to)
            if s_m is None or e_m is None:
                continue
            tcs_raw = str(val(col_tcs) or "").strip()
            tcs_id = normalize_entity_id(tcs_raw, "TCS")[0] if tcs_raw else None
            track = normalize_track(str(val(col_track) or ""), sheet_name)
            stated_len = _to_float(val(col_len))
            if stated_len is not None and in_km(col_len):
                stated_len = round(stated_len * 1000.0, 3)
            result.segments.append(
                ExtractedSegmentRecord(
                    track=track,
                    start_chainage_m=s_m,
                    end_chainage_m=e_m,
                    stated_length_m=stated_len,
                    tcs_id=tcs_id,
                    description=f"Sheet {sheet_name} row {r_offset}",
                    page_number=sheet_idx,
                    bbox=row_bbox,
                )
            )
        if col_tcs is not None:
            return

    def cell(row: List[Tuple[Any, Any, str]], c_idx: Optional[int]) -> Any:
        if c_idx is None or c_idx >= len(row):
            return None
        return row[c_idx][1] if row[c_idx][1] is not None else row[c_idx][0]

    col_ch = find_col("chainage", "station", "apex ch", "design ch")
    col_clr = next(
        (i for i, h in enumerate(headers) if "clearance" in h and not re.search(r"horizontal|lateral", h)), None
    )

    # 3. Structures listed by chainage under a heading such as "Minor Bridges"
    col_kind = next((i for i, h in enumerate(headers) if re.search(r"(?:culvert|structure)\s+type|type of structure", h)), None)
    is_list = (structure or col_kind is not None) and col_ch is not None and col_from is None and col_r is None
    if is_list and "existing" not in headers[col_ch]:
        col_skew = find_col("skew")
        span_cols = [i for i, h in enumerate(headers) if re.search(r"span|nos\.?$|^x$", h) and i != col_ch]
        added = False
        for r_offset, row, row_bbox in data_rows:
            ch_m = chainage(cell(row, col_ch), col_ch)
            kind = structure_type(str(cell(row, col_kind) or "")) or structure
            texts = _cell_texts(row)
            if ch_m is None or not kind or _STRUCT_LINE_RE.search(" ".join(texts)):
                continue
            attributes: Dict[str, Any] = {"structure_type": kind}
            if span_cols and (span := normalize_span("".join(texts[span_cols[0] : span_cols[-1] + 1]))):
                attributes["span"] = span
            if col_skew is not None:
                attributes["skew_deg"] = _to_float(cell(row, col_skew)) or 0.0
            clearance, param = _to_float(cell(row, col_clr)), _clearance_param(kind, "")
            if clearance is not None and param:
                attributes[param] = clearance
            result.entities.append(
                ExtractedEntityRecord(
                    entity_type=ENTITY_TYPE.get(kind, "BRIDGE"), canonical_id=f"{kind}@{chainage_label(ch_m)}",
                    raw_identifier=f"{kind} {chainage_label(ch_m)}", track="MCW", chainage_m=ch_m, page_number=sheet_idx,
                    bbox=row_bbox, snippet=" | ".join(t for t in texts if t)[:240], attributes=attributes,
                )
            )
            added = True
        if added:
            return

    # 4. Geometry: curves, PVIs and structures with their own IDs
    col_id = find_col("structure", "id", "bridge", "culvert", "curve", "pvi")
    col_se = find_col("superelevation", "super elevation", "super-elevation", "e (%)")
    col_tr = find_col("transition", "ls")
    col_tan = find_col("tangent")
    col_k = find_col("k value", "k-value", "k_value")
    col_speed = find_col("design speed")
    grade_cols = [
        i for i, h in enumerate(headers) if re.search(r"(?<![a-z])grad(?:e|ient)", h) and not re.search(r"change|diff", h)
    ]
    if col_id is None and col_ch is None and col_r is None:
        return

    for n, (r_offset, row, row_bbox) in enumerate(data_rows):
        ch_m = chainage(cell(row, col_ch), col_ch)
        radius = _to_float(cell(row, col_r)) or None  # 0 marks a straight
        transition = _to_float(cell(row, col_tr))
        if col_r is not None and radius is None and (transition is not None or ch_m is not None):
            continue  # Straights, and spirals that are joined to their curve below
        if col_r is not None and transition is None and col_tr is not None:
            # Civil 3D lists spiral, arc and spiral on separate rows: the shorter spiral governs
            spirals = [
                _to_float(cell(data_rows[i][1], col_tr))
                for i in (n - 1, n + 1)
                if 0 <= i < len(data_rows) and _to_float(cell(data_rows[i][1], col_r)) is None
            ]
            transition = min((t for t in spirals if t is not None), default=None)
        inferred_type = "CURVE" if col_r is not None else ("PVI" if "pvi" in sheet_name.lower() or grade_cols else None)
        raw_id = str(cell(row, col_id) or "").strip()
        if inferred_type and ch_m is not None and not re.search(r"(?:HC|CURVE|CRV|PVI)[\s\-_#.]*\d+$", raw_id, re.IGNORECASE):
            raw_id = canon_id = f"{inferred_type}@{chainage_label(ch_m)}"
            etype = inferred_type
        else:
            raw_id = raw_id or f"ROW-{r_offset}"
            canon_id, etype = normalize_entity_id(raw_id, inferred_type)
        texts = _cell_texts(row)
        grades = [abs(g) for g in (_to_float(cell(row, c)) for c in grade_cols) if g is not None]
        attrs: Dict[str, Any] = {}
        for param, number in (
            ("horizontal_radius_m", radius),
            ("superelevation_pct", _to_float(cell(row, col_se))),
            ("transition_length_m", transition),
            ("tangent_length_m", _to_float(cell(row, col_tan))),
            ("vertical_gradient_pct", max(grades, default=None)),
        ):
            if number is not None:
                attrs[param] = number
        k_val = _to_float(cell(row, col_k))
        if k_val is not None:
            is_sag = any(re.search(r"\b(?:sag|valley)\b", t) for t in (*texts, sheet_name.lower()))
            attrs["sag_k_value" if is_sag else "crest_k_value"] = k_val
        clr_val = _to_float(cell(row, col_clr))
        if clr_val is not None and (clr_param := _clearance_param(canon_id, " ".join(texts))):
            attrs[clr_param] = clr_val
        speed = _to_float(cell(row, col_speed))
        if speed is not None and attrs:
            attrs["design_speed_kmph"] = speed

        if attrs or (ch_m is not None and etype != "STRUCTURE"):  # A chainage alone identifies nothing
            result.entities.append(
                ExtractedEntityRecord(
                    entity_type=etype, canonical_id=canon_id, raw_identifier=raw_id,
                    track=normalize_track(str(cell(row, col_track) or ""), sheet_name), chainage_m=ch_m, page_number=sheet_idx,
                    bbox=row_bbox, snippet=f"{sheet_name}!R{r_offset}: {raw_id}", attributes=attrs,
                )
            )


def extract_csv_document(file_path: Path, doc_category: str, filename: str) -> DocumentExtractionResult:
    """Extract CSV BOQ or alignment data cleanly."""
    result = DocumentExtractionResult(page_count=1)
    try:
        raw_text = file_path.read_text(encoding="utf-8-sig", errors="replace")
        reader = list(csv.reader(io.StringIO(raw_text)))
        rows_raw = [[(c, c, f"R{ri}C{ci}") for ci, c in enumerate(r, start=1)] for ri, r in enumerate(reader, start=1)]
        result.pages.append(
            ExtractedPageInfo(
                page_number=1,
                width_pt=1000.0,
                height_pt=1000.0,
                estimated_dpi=None,
                char_count=len(raw_text),
                is_scanned_low_dpi=False,
                is_empty=(len(reader) <= 1),
                has_raster_table=False,
                text=raw_text[:1000],
            )
        )
        _parse_excel_sheet_semantics("CSV", 1, rows_raw, doc_category, filename, result)
    except Exception as exc:
        result.status = "FAILED"
        result.error_message = f"Unreadable CSV: {exc}"
    return result


def extract_kml_or_kmz_document(file_path: Path, filename: str) -> DocumentExtractionResult:
    """Safely parse KML or KMZ alignment tracks and structure placemarks with real WGS84 coordinates."""
    result = DocumentExtractionResult(page_count=1)
    try:
        if file_path.suffix.lower() == ".kmz":
            with zipfile.ZipFile(str(file_path), "r") as zf:
                kml_names = [n for n in zf.namelist() if n.lower().endswith(".kml")]
                if not kml_names:
                    raise ValueError("KMZ archive contains no .kml file.")
                kml_bytes = zf.read(kml_names[0])
        else:
            kml_bytes = file_path.read_bytes()

        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        root = etree.fromstring(kml_bytes, parser=parser)

        placemarks = root.xpath(".//*[local-name()='Placemark']")
        stations: Dict[float, List[float]] = {}
        for pm in placemarks:
            name_el = pm.xpath("./*[local-name()='name']")
            desc_el = pm.xpath("./*[local-name()='description']")
            name = (name_el[0].text or "").strip() if name_el else ""
            desc = (desc_el[0].text or "").strip() if desc_el else ""
            combined = f"{name} {desc}"
            track = normalize_track(None, combined)

            # ExtendedData attributes if present
            ext_data: Dict[str, str] = {}
            for d_el in pm.xpath(".//*[local-name()='Data']"):
                k = d_el.get("name")
                val_els = d_el.xpath("./*[local-name()='value']")
                if k and val_els and val_els[0].text:
                    ext_data[k.lower()] = val_els[0].text.strip()

            # LineString coordinates
            line_coords_els = pm.xpath(".//*[local-name()='LineString']/*[local-name()='coordinates']")
            if line_coords_els and line_coords_els[0].text:
                coords_parsed: List[List[float]] = []
                for token in line_coords_els[0].text.strip().split():
                    parts = token.split(",")
                    if len(parts) >= 2:
                        lon = float(parts[0])
                        lat = float(parts[1])
                        coords_parsed.append([lat, lon])
                start_m = parse_chainage_to_meters(ext_data.get("start_chainage") or ext_data.get("from")) or 0.0
                end_m = parse_chainage_to_meters(ext_data.get("end_chainage") or ext_data.get("to")) or 0.0
                # CAD exports hold thousands of drafting lines: in those, only lines that state a chainage are tracks
                if coords_parsed and (end_m > start_m or len(placemarks) < 20):
                    result.segments.append(
                        ExtractedSegmentRecord(
                            track=track,
                            start_chainage_m=start_m,
                            end_chainage_m=end_m,
                            stated_length_m=abs(end_m - start_m) if end_m > start_m else None,
                            tcs_id=None,
                            description=name or "GIS Alignment Track",
                            page_number=1,
                            geometry_coords=coords_parsed,
                        )
                    )

            # Point coordinates
            pt_coords_els = pm.xpath(".//*[local-name()='Point']/*[local-name()='coordinates']")
            if pt_coords_els and pt_coords_els[0].text:
                parts = pt_coords_els[0].text.strip().split(",")[0:2]
                if len(parts) == 2:
                    lon = float(parts[0])
                    lat = float(parts[1])
                    if CHAINAGE_RE.fullmatch(name):
                        stations[parse_chainage_to_meters(name)] = [lat, lon]
                        continue
                    ch_m = parse_chainage_to_meters(ext_data.get("chainage") or combined)
                    canon_id, etype = normalize_entity_id(name or "STATION")
                    result.entities.append(
                        ExtractedEntityRecord(
                            entity_type=etype,
                            canonical_id=canon_id,
                            raw_identifier=name or canon_id,
                            track=track,
                            chainage_m=ch_m,
                            lat=lat,
                            lon=lon,
                            page_number=1,
                            snippet=combined[:240],
                            attributes=ext_data,
                        )
                    )

        for ch_m, (lat, lon) in sorted(stations.items()):
            label = chainage_label(ch_m)
            result.entities.append(
                ExtractedEntityRecord(
                    entity_type="STATION", canonical_id=f"STATION@{label}", raw_identifier=label, track="MCW",
                    chainage_m=ch_m, lat=lat, lon=lon, snippet=f"Chainage label {label}",
                )
            )
        if len(stations) >= 2 and not result.segments:
            result.segments.append(
                ExtractedSegmentRecord(
                    track="MCW", start_chainage_m=min(stations), end_chainage_m=max(stations), stated_length_m=None, tcs_id=None,
                    description="Alignment through chainage labels", geometry_coords=[stations[c] for c in sorted(stations)],
                )
            )

        result.pages.append(
            ExtractedPageInfo(
                page_number=1,
                width_pt=1000.0,
                height_pt=1000.0,
                estimated_dpi=None,
                char_count=len(kml_bytes),
                is_scanned_low_dpi=False,
                is_empty=(len(placemarks) == 0),
                has_raster_table=False,
                text=f"KML/KMZ parsed: {len(placemarks)} placemarks, {len(result.segments)} line tracks, {len(result.entities)} point entities.",
            )
        )
    except Exception as exc:
        result.status = "FAILED"
        result.error_message = f"Unreadable GIS KML/KMZ: {exc}"
        result.quality_issues.append(
            {"type": "UNREADABLE_DOCUMENT", "page_number": 1, "detail": result.error_message}
        )
    return result


def extract_dxf_document(file_path: Path) -> DocumentExtractionResult:
    """Parse CAD DXF entities using ezdxf."""
    import ezdxf

    result = DocumentExtractionResult(page_count=1)
    try:
        doc = ezdxf.readfile(str(file_path))
        msp = doc.modelspace()
        texts = []
        for ent in msp:
            if ent.dxftype() in ("TEXT", "MTEXT"):
                txt = ent.dxf.text if ent.dxftype() == "TEXT" else ent.text
                if txt:
                    texts.append({"text": str(txt), "bbox": None})
        _scan_text_lines_for_entities(texts, 1, "CAD", file_path.name, result)
        result.pages.append(
            ExtractedPageInfo(
                page_number=1,
                width_pt=1000.0,
                height_pt=1000.0,
                estimated_dpi=None,
                char_count=sum(len(t["text"]) for t in texts),
                is_scanned_low_dpi=False,
                is_empty=(len(texts) == 0),
                has_raster_table=False,
                text=f"DXF modelspace parsed ({len(texts)} text annotations).",
            )
        )
    except Exception as exc:
        result.status = "FAILED"
        result.error_message = f"Unreadable DXF: {exc}"
        result.quality_issues.append(
            {"type": "UNREADABLE_DOCUMENT", "page_number": 1, "detail": result.error_message}
        )
    return result


def extract_image_document(file_path: Path) -> DocumentExtractionResult:
    """Inspect PNG/JPG drawing image DPI and dimensions."""
    result = DocumentExtractionResult(page_count=1)
    try:
        with Image.open(file_path) as im:
            w, h = im.size
            dpi_info = im.info.get("dpi", (72, 72))
            est_dpi = float(min(dpi_info[0], dpi_info[1])) if isinstance(dpi_info, tuple) else float(dpi_info)
            is_low = est_dpi < 150.0
            if is_low:
                result.quality_issues.append(
                    {
                        "type": "LOW_DPI_SCAN",
                        "page_number": 1,
                        "detail": f"Raster drawing image ({w}x{h}px) reported at {est_dpi:.1f} DPI (< 150 DPI).",
                    }
                )
            result.pages.append(
                ExtractedPageInfo(
                    page_number=1,
                    width_pt=float(w),
                    height_pt=float(h),
                    estimated_dpi=est_dpi,
                    char_count=0,
                    is_scanned_low_dpi=is_low,
                    is_empty=False,
                    has_raster_table=True,
                    text=f"Raster drawing {w}x{h}px ({im.format})",
                )
            )
    except Exception as exc:
        result.status = "FAILED"
        result.error_message = f"Unreadable image drawing: {exc}"
        result.quality_issues.append(
            {"type": "UNREADABLE_DOCUMENT", "page_number": 1, "detail": result.error_message}
        )
    return result


def dispatch_extraction(file_path: Path, file_ext: str, doc_category: str, original_filename: str) -> DocumentExtractionResult:
    """Route a file to the appropriate deterministic Stage-1 extractor."""
    ext = file_ext.lower()
    if ext == ".pdf":
        return extract_pdf_document(file_path, doc_category, original_filename)
    if ext in (".xlsx", ".xls"):
        return extract_excel_document(file_path, doc_category, original_filename)
    if ext == ".csv":
        return extract_csv_document(file_path, doc_category, original_filename)
    if ext in (".kml", ".kmz"):
        return extract_kml_or_kmz_document(file_path, original_filename)
    if ext == ".dxf":
        return extract_dxf_document(file_path)
    if ext in (".png", ".jpg", ".jpeg"):
        return extract_image_document(file_path)
    if ext == ".dwg":
        res = DocumentExtractionResult(
            page_count=1,
            status="PARTIAL",
            error_message="DWG is logged as a future CAD integration; please export to DXF or PDF for deterministic geometry extraction.",
        )
        res.quality_issues.append(
            {"type": "UNSUPPORTED_CAD_DWG", "page_number": 1, "detail": res.error_message}
        )
        return res
    res = DocumentExtractionResult(
        status="FAILED",
        error_message=f"Unsupported file extension '{ext}'.",
    )
    res.quality_issues.append(
        {"type": "UNREADABLE_DOCUMENT", "page_number": 1, "detail": res.error_message}
    )
    return res
