"""Unit tests for deterministic engine algorithms (Section 17)."""

from decimal import Decimal
import io
from pathlib import Path
import tempfile

import openpyxl

from app.core.storage import BlobStore
from app.engine.normalizer import (
    format_meters_to_chainage,
    normalize_entity_id,
    normalize_track,
    parse_chainage_to_meters,
)
from app.engine.verifiers import verify_boq_and_finance, verify_geometry_rules, verify_schedule_b
from app.ingestion.extractors import extract_excel_document
from app.models.core import BOQItem, ChainageSegment, CanonicalEntity, Document, Project, ScheduleDeviation


def test_chainage_normalization_formats():
    assert parse_chainage_to_meters("14+200") == 14200.0
    assert parse_chainage_to_meters("Km 14.200") == 14200.0
    assert parse_chainage_to_meters("CH 14+200") == 14200.0
    assert parse_chainage_to_meters("14.200 KM") == 14200.0
    assert parse_chainage_to_meters("Ch. 0+050.5") == 50.5
    assert parse_chainage_to_meters("invalid") is None
    assert format_meters_to_chainage(14200.0) == "14+200"


def test_spatial_track_isolation():
    assert normalize_track("MCW", "") == "MCW"
    assert normalize_track("", "Service Road LHS widening") == "SR_LHS"
    assert normalize_track("", "SR-RHS Ch 10+000") == "SR_RHS"
    assert normalize_track("Ramp-A", "Interchange Loop") == "RAMP"
    assert normalize_track("SR_LHS", "") != normalize_track("SR_RHS", "")


def test_entity_id_normalization():
    assert normalize_entity_id("TCS - II", "TCS") == ("TCS-2", "TCS")
    assert normalize_entity_id("Curve 4", "CURVE") == ("HC-004", "CURVE")
    assert normalize_entity_id("VUP 1") == ("VUP-001", "VUP")
    assert normalize_entity_id("MJB-2") == ("MJB-002", "BRIDGE")


def test_boq_decimal_and_lump_sum_and_mad_guard():
    doc = Document(
        id="doc1",
        project_id="p1",
        revision_id="r1",
        blob_id="b1",
        original_filename="boq.xlsx",
        category="BOQ",
        file_ext=".xlsx",
        sha256="a" * 64,
        size_bytes=100,
    )
    docs_map = {"doc1": doc}

    # Case A: N=7 items in EARTHWORK/CUM -> MAD MUST NOT trigger (N < 8 guard)
    items_under_8 = [
        BOQItem(
            id=f"b{i}",
            project_id="p1",
            revision_id="r1",
            source_document_id="doc1",
            source_page=1,
            source_row=i + 1,
            item_no=f"1.{i}",
            description=f"Earthwork item {i} distinct scope alpha_{i}",
            category="EARTHWORK",
            unit="CUM",
            is_lump_sum=False,
            stated_quantity=Decimal("100"),
            stated_rate=Decimal("165.00") if i < 6 else Decimal("5000.00"),
            stated_amount=Decimal("16500.00") if i < 6 else Decimal("500000.00"),
        )
        for i in range(7)
    ]
    # Include Lump Sum item with quantity=1, rate=0, amount=1000000 (must NOT raise arithmetic error)
    items_under_8.append(
        BOQItem(
            id="ls1",
            project_id="p1",
            revision_id="r1",
            source_document_id="doc1",
            source_page=1,
            source_row=99,
            item_no="LS.1",
            description="Lump sum utility shifting abstract",
            category="GENERAL",
            unit="LS",
            is_lump_sum=True,
            stated_quantity=Decimal("1"),
            stated_rate=Decimal("0"),
            stated_amount=Decimal("1000000.00"),
        )
    )
    res_under_8 = verify_boq_and_finance(items_under_8, [], docs_map)
    assert not any(f.category == "STATISTICAL_OUTLIER" for f in res_under_8)
    assert not any(f.category == "BOQ_ARITHMETIC" for f in res_under_8)

    # Case B: N=9 items with 1 outlier + 1 arithmetic mismatch -> MAD triggers POTENTIAL, arithmetic triggers CONFIRMED
    items_9 = list(items_under_8[:-1]) + [
        BOQItem(
            id="b7",
            project_id="p1",
            revision_id="r1",
            source_document_id="doc1",
            source_page=1,
            source_row=8,
            item_no="1.7",
            description="Earthwork item 7 distinct scope beta",
            category="EARTHWORK",
            unit="CUM",
            is_lump_sum=False,
            stated_quantity=Decimal("100"),
            stated_rate=Decimal("166.00"),
            stated_amount=Decimal("16600.00"),
        ),
        BOQItem(
            id="b8",
            project_id="p1",
            revision_id="r1",
            source_document_id="doc1",
            source_page=1,
            source_row=9,
            item_no="1.8",
            description="Earthwork item 8 distinct scope gamma",
            category="EARTHWORK",
            unit="CUM",
            is_lump_sum=False,
            stated_quantity=Decimal("100"),
            stated_rate=Decimal("167.00"),
            stated_amount=Decimal("99999.00"),  # Arithmetic mismatch!
        ),
    ]
    res_9 = verify_boq_and_finance(items_9, [], docs_map)
    outliers = [f for f in res_9 if f.category == "STATISTICAL_OUTLIER"]
    arith = [f for f in res_9 if f.category == "BOQ_ARITHMETIC"]
    assert len(outliers) == 1
    assert outliers[0].proof_class == "POTENTIAL"
    assert len(arith) == 1
    assert arith[0].proof_class == "CONFIRMED"


def test_excel_formula_error_detection():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOQ"
    ws.append(["Item No", "Description", "Unit", "Quantity", "Rate", "Amount"])
    ws.append(["1.1", "Roadway excavation", "CUM", 100, 165, "#REF!"])
    with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
        wb.save(tf.name)
        path = Path(tf.name)
    try:
        res = extract_excel_document(path, "BOQ", "boq_err.xlsx")
        assert any(e.error_token == "#REF!" for e in res.formula_errors)
    finally:
        path.unlink(missing_ok=True)


def test_schedule_b_continuity_and_overlap():
    doc = Document(
        id="d_sb", project_id="p1", revision_id="r1", blob_id="b1",
        original_filename="sb.xlsx", category="SCHEDULES", file_ext=".xlsx", sha256="b" * 64, size_bytes=50,
    )
    proj = Project(id="p1", project_code="T1", name="Test", nh_number="NH-1", state="MH")
    segs = [
        ChainageSegment(id="s1", project_id="p1", revision_id="r1", source_document_id="d_sb", source_type="SCHEDULE_B", track="MCW", start_chainage_m=0, end_chainage_m=5000, stated_length_m=5000, tcs_id="TCS-1"),
        ChainageSegment(id="s2", project_id="p1", revision_id="r1", source_document_id="d_sb", source_type="SCHEDULE_B", track="MCW", start_chainage_m=5500, end_chainage_m=10000, stated_length_m=4500, tcs_id="TCS-2"),
        ChainageSegment(id="s3", project_id="p1", revision_id="r1", source_document_id="d_sb", source_type="SCHEDULE_B", track="MCW", start_chainage_m=9800, end_chainage_m=12000, stated_length_m=2200, tcs_id="TCS-3"),
    ]
    findings = verify_schedule_b(proj, segs, {"d_sb": doc})
    titles = [f.title for f in findings]
    assert any("Gap of 500.0 m" in t for t in titles)
    assert any("Overlap of 200.0 m" in t for t in titles)


def test_geometry_rules_and_schedule_d_exemption():
    doc = Document(
        id="d_dpr", project_id="p1", revision_id="r1", blob_id="b1",
        original_filename="dpr.pdf", category="DPR", file_ext=".pdf", sha256="c" * 64, size_bytes=50,
    )
    proj = Project(
        id="p1", project_code="T1", name="Test", nh_number="NH-1", state="MH",
        road_configuration="4-LANE_DIVIDED", terrain_type="PLAIN", design_speed_kmph=100, rule_pack_id="IRC:SP:84-2019",
    )
    entities = [
        CanonicalEntity(
            id="e1", project_id="p1", revision_id="r1", source_document_id="d_dpr", source_role="DPR",
            entity_type="CURVE", canonical_id="HC-001", raw_identifier="HC-01", track="MCW", chainage_m=5000.0,
            attributes={"horizontal_radius_m": 200.0},
        ),
        CanonicalEntity(
            id="e2", project_id="p1", revision_id="r1", source_document_id="d_dpr", source_role="DPR",
            entity_type="CURVE", canonical_id="HC-002", raw_identifier="HC-02", track="MCW", chainage_m=15000.0,
            attributes={"horizontal_radius_m": 320.0},
        ),
    ]
    deviations = [
        ScheduleDeviation(
            id="sd1", project_id="p1", revision_id="r1", track="MCW",
            start_chainage_m=14500.0, end_chainage_m=15500.0, parameter="horizontal_radius_m",
            approved_value=300.0, unit="m", approval_reference="NHAI/SCH-D/01", is_valid=True,
        )
    ]
    findings = verify_geometry_rules(proj, entities, deviations, {"d_dpr": doc})
    hc1 = [f for f in findings if "HC-001" in f.title]
    hc2 = [f for f in findings if "HC-002" in f.title]
    assert hc1 and hc1[0].severity == "CRITICAL" and not hc1[0].schedule_d_suppressed
    assert hc2 and hc2[0].schedule_d_suppressed and hc2[0].severity == "INFORMATIONAL"


def test_sha256_fingerprinting():
    digest = BlobStore.compute_sha256(b"NHAI-DPR-SENTINEL")
    assert len(digest) == 64
    assert digest == BlobStore.compute_sha256(b"NHAI-DPR-SENTINEL")
