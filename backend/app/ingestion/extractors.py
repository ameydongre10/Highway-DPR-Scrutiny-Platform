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
from lxml import etree
from PIL import Image

from app.engine.normalizer import (
    normalize_entity_id,
    normalize_track,
    parse_chainage_to_meters,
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
    r"(?:SCHEDULE[\s\-]*D|APPROVED\s+DEVIATION).*?(?P<from>(?:CH\.?\s*)?\d+\+\d+(?:\.\d+)?)\s*(?:to|-|–)\s*(?P<to>(?:CH\.?\s*)?\d+\+\d+(?:\.\d+)?).*?(?P<param>horizontal_radius_m|superelevation_pct|transition_length_m|vertical_gradient_pct|vup_vertical_clearance_m|crest_k_value|sag_k_value)\s*[=:]?\s*(?P<val>\d+(?:\.\d+)?)(?:.*?REF(?:ERENCE)?\s*[=:]?\s*(?P<ref>[A-Z0-9/\-_]+))?",
    re.IGNORECASE,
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
                if etype == "PUP":
                    attrs["pup_vertical_clearance_m"] = float(cl_m.group(1))
                else:
                    attrs["vup_vertical_clearance_m"] = float(cl_m.group(1))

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

    try:
        result.page_count = len(doc)
        if result.page_count == 0:
            result.status = "FAILED"
            result.error_message = "PDF contains 0 pages."
            result.quality_issues.append(
                {"type": "UNREADABLE_DOCUMENT", "page_number": 1, "detail": result.error_message}
            )
            return result

        for page_idx in range(result.page_count):
            page = doc[page_idx]
            page_num = page_idx + 1
            rect = page.rect
            width_pt, height_pt = float(rect.width), float(rect.height)

            text = page.get_text("text") or ""
            stripped = text.strip()
            char_count = len(stripped)

            # Extract line-level bounding boxes
            text_dict = page.get_text("dict")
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
            images = page.get_images(full=True)
            est_dpi: Optional[float] = None
            max_img_cov = 0.0
            for img in images:
                xref = img[0]
                img_rects = page.get_image_rects(xref)
                try:
                    info = doc.extract_image(xref)
                    px_w = info.get("width", 0)
                    px_h = info.get("height", 0)
                except Exception:
                    px_w, px_h = 0, 0
                for ir in img_rects:
                    ir_w_in = max(ir.width / 72.0, 0.01)
                    ir_h_in = max(ir.height / 72.0, 0.01)
                    cov = (ir.width * ir.height) / max(width_pt * height_pt, 1.0)
                    max_img_cov = max(max_img_cov, cov)
                    if px_w > 0 and px_h > 0:
                        dpi_val = min(px_w / ir_w_in, px_h / ir_h_in)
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

            _scan_text_lines_for_entities(lines_with_bbox, page_num, doc_category, filename, result)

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
        doc.close()

    return result


def extract_excel_document(file_path: Path, doc_category: str, filename: str) -> DocumentExtractionResult:
    """Extract Excel sheets, live formulas, cached values, formula errors, BOQ, alignment, and Schedule B."""
    result = DocumentExtractionResult()
    try:
        wb_formulas = openpyxl.load_workbook(str(file_path), data_only=False, read_only=False)
        wb_values = openpyxl.load_workbook(str(file_path), data_only=True, read_only=False)
    except Exception as exc:
        result.status = "FAILED"
        result.error_message = f"Unreadable Excel workbook: {exc}"
        result.quality_issues.append(
            {"type": "UNREADABLE_DOCUMENT", "page_number": 1, "detail": result.error_message}
        )
        return result

    try:
        sheet_names = wb_formulas.sheetnames
        result.page_count = len(sheet_names)

        for sheet_idx, sheet_name in enumerate(sheet_names, start=1):
            ws_f = wb_formulas[sheet_name]
            ws_v = wb_values[sheet_name]
            rows_raw: List[List[Tuple[Any, Any, str]]] = []
            non_empty_cells = 0

            for r_idx in range(1, ws_f.max_row + 1):
                row_data: List[Tuple[Any, Any, str]] = []
                for c_idx in range(1, ws_f.max_column + 1):
                    cell_f = ws_f.cell(row=r_idx, column=c_idx)
                    cell_v = ws_v.cell(row=r_idx, column=c_idx)
                    f_val = cell_f.value
                    v_val = cell_v.value
                    coord = cell_f.coordinate
                    if f_val is not None or v_val is not None:
                        non_empty_cells += 1

                    # Detect live Excel formula errors in either formula string or cached value
                    for candidate in (f_val, v_val):
                        if isinstance(candidate, str):
                            upper_c = candidate.strip().upper()
                            for err_tok in EXCEL_FORMULA_ERRORS:
                                if err_tok in upper_c:
                                    result.formula_errors.append(
                                        FormulaErrorRecord(
                                            sheet_name=sheet_name,
                                            cell_ref=coord,
                                            row_number=r_idx,
                                            formula=str(f_val or ""),
                                            error_token=err_tok,
                                        )
                                    )
                                    break
                    row_data.append((f_val, v_val, coord))
                rows_raw.append(row_data)

            result.pages.append(
                ExtractedPageInfo(
                    page_number=sheet_idx,
                    width_pt=1000.0,
                    height_pt=1000.0,
                    estimated_dpi=None,
                    char_count=non_empty_cells * 6,
                    is_scanned_low_dpi=False,
                    is_empty=(non_empty_cells == 0),
                    has_raster_table=False,
                    text=f"Sheet '{sheet_name}' ({ws_f.max_row} rows x {ws_f.max_column} cols)",
                )
            )
            if non_empty_cells == 0:
                result.quality_issues.append(
                    {
                        "type": "EMPTY_ANNEXURE",
                        "page_number": sheet_idx,
                        "detail": f"Worksheet '{sheet_name}' is completely empty.",
                    }
                )

            _parse_excel_sheet_semantics(sheet_name, sheet_idx, rows_raw, doc_category, filename, result)
    finally:
        wb_formulas.close()
        wb_values.close()

    return result


def _parse_excel_sheet_semantics(
    sheet_name: str,
    sheet_idx: int,
    rows_raw: List[List[Tuple[Any, Any, str]]],
    doc_category: str,
    filename: str,
    result: DocumentExtractionResult,
) -> None:
    if not rows_raw:
        return

    # Find header row
    header_idx = 0
    headers: List[str] = []
    for idx, row in enumerate(rows_raw[:15]):
        texts = [str(c[1] if c[1] is not None else (c[0] or "")).strip().lower() for c in row]
        joined = " ".join(texts)
        if any(k in joined for k in ("item", "description", "chainage", "from", "curve", "radius", "pvi", "tcs", "quantity", "rate")):
            header_idx = idx
            headers = texts
            break

    if not headers:
        return

    def find_col(*keywords: str) -> Optional[int]:
        for i, h in enumerate(headers):
            if any(k in h for k in keywords):
                return i
        return None

    # 1. BOQ detection
    col_desc = find_col("description", "particular", "item name")
    col_qty = find_col("qty", "quantity")
    col_rate = find_col("rate", "unit rate")
    col_amt = find_col("amount", "total")
    col_item = find_col("item no", "sl", "s.no", "boq")
    col_unit = find_col("unit", "uom")

    if (doc_category == "BOQ" or "boq" in sheet_name.lower() or "boq" in filename.lower()) and col_desc is not None and (col_amt is not None or col_rate is not None):
        for r_offset, row in enumerate(rows_raw[header_idx + 1 :], start=header_idx + 2):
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
                )
            )
        return

    # 2. Schedule B / TCS segments
    col_from = find_col("from", "start ch", "start chainage")
    col_to = find_col("to", "end ch", "end chainage")
    col_tcs = find_col("tcs", "typical cross")
    col_len = find_col("length", "len")
    col_track = find_col("track", "carriageway", "side")

    if col_from is not None and col_to is not None:
        for r_offset, row in enumerate(rows_raw[header_idx + 1 :], start=header_idx + 2):
            def val(c_idx: Optional[int]) -> Any:
                if c_idx is None or c_idx >= len(row):
                    return None
                return row[c_idx][1] if row[c_idx][1] is not None else row[c_idx][0]

            s_m = parse_chainage_to_meters(val(col_from))
            e_m = parse_chainage_to_meters(val(col_to))
            if s_m is None or e_m is None:
                continue
            tcs_raw = str(val(col_tcs) or "").strip()
            tcs_id = normalize_entity_id(tcs_raw, "TCS")[0] if tcs_raw else None
            track = normalize_track(str(val(col_track) or ""), sheet_name)
            stated_len = float(_to_decimal(val(col_len))) if col_len is not None and val(col_len) is not None else None
            result.segments.append(
                ExtractedSegmentRecord(
                    track=track,
                    start_chainage_m=s_m,
                    end_chainage_m=e_m,
                    stated_length_m=stated_len,
                    tcs_id=tcs_id,
                    description=f"Sheet {sheet_name} row {r_offset}",
                    page_number=sheet_idx,
                )
            )

    # 3. Geometry / Curves / PVIs / Structures
    col_id = find_col("curve", "pvi", "structure", "id", "bridge", "culvert")
    col_ch = find_col("chainage", "station", "apex ch")
    col_r = find_col("radius")
    col_se = find_col("superelevation", "e (%)")
    col_tr = find_col("transition", "ls")
    col_tan = find_col("tangent")
    col_grad = find_col("gradient", "grade")
    col_k = find_col("k value", "k-value", "k_value")
    col_clr = find_col("clearance")

    if col_id is not None or col_ch is not None or col_r is not None:
        for r_offset, row in enumerate(rows_raw[header_idx + 1 :], start=header_idx + 2):
            def val(c_idx: Optional[int]) -> Any:
                if c_idx is None or c_idx >= len(row):
                    return None
                return row[c_idx][1] if row[c_idx][1] is not None else row[c_idx][0]

            raw_id = str(val(col_id) or f"ROW-{r_offset}").strip()
            ch_m = parse_chainage_to_meters(val(col_ch))
            if not raw_id and ch_m is None:
                continue
            inferred_type = "CURVE" if col_r is not None else ("PVI" if "pvi" in sheet_name.lower() or col_grad is not None else None)
            canon_id, etype = normalize_entity_id(raw_id, inferred_type)
            track = normalize_track(str(val(col_track) or ""), sheet_name)
            attrs: Dict[str, Any] = {}
            if col_r is not None and val(col_r) is not None:
                attrs["horizontal_radius_m"] = float(_to_decimal(val(col_r)))
            if col_se is not None and val(col_se) is not None:
                attrs["superelevation_pct"] = float(_to_decimal(val(col_se)))
            if col_tr is not None and val(col_tr) is not None:
                attrs["transition_length_m"] = float(_to_decimal(val(col_tr)))
            if col_tan is not None and val(col_tan) is not None:
                attrs["tangent_length_m"] = float(_to_decimal(val(col_tan)))
            if col_grad is not None and val(col_grad) is not None:
                attrs["vertical_gradient_pct"] = abs(float(_to_decimal(val(col_grad))))
            if col_k is not None and val(col_k) is not None:
                k_val = float(_to_decimal(val(col_k)))
                if "sag" in str(raw_id).lower() or "valley" in sheet_name.lower():
                    attrs["sag_k_value"] = k_val
                else:
                    attrs["crest_k_value"] = k_val
            if col_clr is not None and val(col_clr) is not None:
                clr_val = float(_to_decimal(val(col_clr)))
                if etype == "PUP":
                    attrs["pup_vertical_clearance_m"] = clr_val
                else:
                    attrs["vup_vertical_clearance_m"] = clr_val

            if ch_m is not None or attrs:
                result.entities.append(
                    ExtractedEntityRecord(
                        entity_type=etype,
                        canonical_id=canon_id,
                        raw_identifier=raw_id,
                        track=track,
                        chainage_m=ch_m,
                        page_number=sheet_idx,
                        snippet=f"{sheet_name}!R{r_offset}: {raw_id}",
                        attributes=attrs,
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
                if coords_parsed:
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
