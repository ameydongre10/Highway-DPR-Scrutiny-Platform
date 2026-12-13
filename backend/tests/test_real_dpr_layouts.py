"""Layouts found in real NHAI packages, reproduced with invented values (no project data is stored here)."""

import io

import openpyxl
import pytest
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.ingestion.extractors import extract_excel_document, extract_kml_or_kmz_document, extract_pdf_document
from tests.conftest import auth_headers
from tests.test_pdf_tables_irc_limits_storage import GRID, check, extract_pdf, make_pdf, new_project, run, upload


def workbook(sheets, hidden=(), formats=None) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
        ws.sheet_state = "hidden" if name in hidden else "visible"
        for cell, fmt in (formats or {}).get(name, {}).items():
            ws[cell].number_format = fmt
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def extract_xlsx(tmp_path, data, category):
    (tmp_path / "w.xlsx").write_bytes(data)
    return extract_excel_document(tmp_path / "w.xlsx", category, "w.xlsx")


# --- Layouts -------------------------------------------------------------------------------------

def test_header_text_offset_from_its_data_column_is_realigned(tmp_path):
    rows = [["", "Sr.", "", "", "Chainage (km)", "", "", "", "", "Length", "", "TCS No."],
            ["", "No.", "", "", "From", "", "", "To", "", "(m)", "", ""],
            ["1", "", "", "10+000", "", "", "10+500", "", "500", "", "", "TCS-7A"]]
    (seg,) = extract_pdf(tmp_path, make_pdf(("B-1", rows)), "SCHEDULES").segments
    assert (seg.start_chainage_m, seg.end_chainage_m, seg.stated_length_m, seg.tcs_id) == (10000, 10500, 500, "TCS-7A")


def structure_table(rows):
    return [["", "", "Super", "", "Minimum", ""], ["Sr.", "Design", "Structure", "*Clear Span", "Vertical", "Skew"],
            ["No.", "Chainage", "Provision in", "Arrangement", "Clearance", "Angle"], ["", "(Km)", "Median", "(m)", "(m)", "(Degree)"], *rows]


def test_structures_listed_by_chainage_take_their_type_from_the_heading(tmp_path):
    res = extract_pdf(tmp_path, make_pdf(
        ("2.9.2 Vehicle Underpasses (VUP)", structure_table([["1", "20+250", "Yes", "1 x 20", "5.5", "-"]])),
        ("2.9.3 Light Vehicle Underpasses (LVUP)", structure_table([["1", "21+400", "Yes", "1 x 12", "4.0", "20o"]])),
    ), "SCHEDULES")
    got = {e.canonical_id: e.attributes for e in res.entities}
    assert set(got) == {"VUP@20+250", "LVUP@21+400"}
    assert got["VUP@20+250"]["vup_vertical_clearance_m"] == 5.5
    assert got["LVUP@21+400"]["lvup_vertical_clearance_m"] == 4.0
    assert (got["LVUP@21+400"]["span"], got["LVUP@21+400"]["skew_deg"]) == ("1x12", 20.0)


def test_heading_left_at_the_bottom_of_the_previous_page_still_names_the_table(tmp_path):
    styles = getSampleStyleSheet()
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build([
        Paragraph("Vehicle Underpasses (VUP)", styles["Heading3"]), Table(structure_table([["1", "20+250", "Yes", "1 x 20", "5.5", "-"]]), style=GRID),
        Spacer(1, 20), Paragraph("Light Vehicle Underpasses (LVUP)", styles["Heading3"]), PageBreak(),
        Table(structure_table([["1", "21+400", "Yes", "1 x 12", "4.0", "-"]]), style=GRID)])
    assert [e.canonical_id for e in extract_pdf(tmp_path, buf.getvalue(), "SCHEDULES").entities] == ["VUP@20+250", "LVUP@21+400"]


def test_heading_row_alone_at_the_end_of_a_page_is_used_for_the_rows_on_the_next(tmp_path):
    table = structure_table([["1", "21+400", "Yes", "1 x 12", "4.0", "-"]])
    vup = structure_table([["1", "20+250", "Yes", "1 x 20", "5.5", "-"]])
    styles = getSampleStyleSheet()
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build([
        Paragraph("Vehicle Underpasses (VUP)", styles["Heading3"]), Table(vup, style=GRID), Spacer(1, 20),
        Paragraph("Light Vehicle Underpasses (LVUP)", styles["Heading3"]), Table(table[:4], style=GRID), PageBreak(), Table(table[4:], style=GRID)])
    res = extract_pdf(tmp_path, buf.getvalue(), "SCHEDULES")
    assert [e.canonical_id for e in res.entities] == ["VUP@20+250", "LVUP@21+400"]
    assert res.entities[1].attributes["span"] == "1x12"


def test_cost_summary_continued_on_the_next_page_is_read(tmp_path):
    head = ["Sr. No.", "Description", "Amount (Rs.)"]
    res = extract_pdf(tmp_path, make_pdf(("Cost", [head, ["1", "Sub Estimate No. 1 : Road", "Rs. 10,00,000"]]),
                                         ("Cost (contd.)", [["2", "Sub Estimate No. 2 : Drain", "Rs. 20,00,000"]])), "DPR")
    assert [(e.canonical_id, e.attributes["amount_inr"]) for e in res.entities] == [("SUB-ESTIMATE 1", 1000000.0), ("SUB-ESTIMATE 2", 2000000.0)]


def test_existing_structures_are_not_mixed_with_proposed_ones(tmp_path):
    rows = [["Sr. No.", "Existing Chainage (Km)", "Span (m)", "Skew"], ["1", "20+250", "1 x 20", "-"]]
    assert extract_pdf(tmp_path, make_pdf(("Minor Bridges", rows)), "SCHEDULES").entities == []


def test_structure_callouts_on_drawings_are_read(tmp_path):
    data = make_pdf(("Sheet 1", [["TYPE: LVUP"], ["CHAINAGE: 21+400"], ["SPAN: 1X12m"]]), grid=False)
    (ent,) = extract_pdf(tmp_path, data, "DRAWINGS").entities
    assert (ent.canonical_id, ent.attributes["span"]) == ("LVUP@21+400", "1x12")


def test_civil3d_horizontal_report_joins_spirals_to_their_curve(tmp_path):
    head = ["Sr. No.", "Radius", "Transition Length", "Start Station", "End Station", "Design Speed", "Super Elevation", "Type"]
    rows = [["Horizontal Alignment Report"], head,
            [1, None, None, "10+000.00m", "10+100.00m", "100 km/h", None, "Line"],
            [2, None, "75.000m", "10+100.00m", "10+175.00m", "80 km/h", None, "Spiral-Curve-Spiral"],
            [3, "301.000m", None, "10+175.00m", "10+220.00m", "80 km/h", 7, "Spiral-Curve-Spiral"],
            [4, None, "80.000m", "10+220.00m", "10+300.00m", "80 km/h", None, "Spiral-Curve-Spiral"]]
    (curve,) = extract_xlsx(tmp_path, workbook({"HCR": rows}, formats={"HCR": {"G5": '0.0"%"'}}), "ALIGNMENT").entities
    assert curve.canonical_id == "CURVE@10+175"
    assert curve.attributes == {"horizontal_radius_m": 301.0, "superelevation_pct": 7.0, "transition_length_m": 75.0, "design_speed_kmph": 80.0}


def test_civil3d_vertical_report_reads_percent_cells_and_curve_kind(tmp_path):
    rows = [["Sr. No.", "PVI Station", "Grade In", "Grade Out", "A (Grade Change)", "Profile Curve Type", "K Value", "Design Speed"],
            [1, "10+000.00m", 0.01, -0.034, 0.044, "Crest", 40, "80 km/h"], [2, "11+000.00m", -0.034, 0.01, 0.044, "Sag", 25, "80 km/h"]]
    pct = {f"{c}{r}": "0.00%" for c in "CDE" for r in (2, 3)}
    crest, sag = extract_xlsx(tmp_path, workbook({"VCR": rows}, formats={"VCR": pct}), "ALIGNMENT").entities
    assert crest.canonical_id == "PVI@10+000"
    assert crest.attributes == {"vertical_gradient_pct": 3.4, "crest_k_value": 40.0, "design_speed_kmph": 80.0}
    assert sag.attributes["sag_k_value"] == 25.0


def test_hidden_sheets_are_skipped_and_reported(tmp_path):
    good = [["Item No", "Description", "Unit", "Quantity", "Rate", "Amount"], ["1", "Wet mix macadam", "CUM", 10, 100, 1000]]
    bad = [["Item No", "Description", "Unit", "Quantity", "Rate", "Amount"], ["1", "Old item", "CUM", 10, 100, "#REF!"]]
    res = extract_xlsx(tmp_path, workbook({"Abs": good, "Old": bad}, hidden=("Old",)), "BOQ")
    assert [b.description for b in res.boq_items] == ["Wet mix macadam"]
    assert res.formula_errors == []
    assert [q["detail"] for q in res.quality_issues if q["type"] == "HIDDEN_SHEETS"] == ["Old"]


def test_sheet_with_a_million_blank_rows_is_read_quickly(tmp_path):
    import time
    wb = openpyxl.Workbook()
    wb.active.append(["Curve No", "Chainage", "Radius (m)"])
    wb.active.append(["HC-01", "1+200", 500])
    wb.active.cell(row=1_048_000, column=1).value = " "
    wb.save(tmp_path / "big.xlsx")
    start = time.perf_counter()
    res = extract_excel_document(tmp_path / "big.xlsx", "ALIGNMENT", "big.xlsx")
    assert len(res.entities) == 1 and time.perf_counter() - start < 10


def test_cost_recap_rows_are_not_boq_items_and_are_kept_for_comparison(tmp_path):
    rows = [["RECAP"], ["Sr. No.", "Description", "Amount (Rs.)", "Old Amount"],
            [1, "Sub Estimate No. 9A : Major Bridges", 5000000, 1], ["", "Total Civil Cost:", 5000000, 1]]
    res = extract_xlsx(tmp_path, workbook({"RECAP": rows}), "BOQ")
    assert res.boq_items == []
    assert {(e.canonical_id, e.attributes["amount_inr"]) for e in res.entities} == {("SUB-ESTIMATE 9A", 5000000.0), ("TOTAL CIVIL COST", 5000000.0)}


def test_kml_chainage_labels_become_stations_and_one_track(tmp_path):
    pts = "".join(f"<Placemark><name>{10 + i // 10}+{i % 10}00</name><Point><coordinates>73.{i:03d},21.5,0</coordinates></Point></Placemark>" for i in range(12))
    cad = "<Placemark><LineString><coordinates>73,21 73.1,21.1</coordinates></LineString></Placemark>" * 30
    (tmp_path / "a.kml").write_text(f'<kml xmlns="http://www.opengis.net/kml/2.2"><Document>{pts}{cad}</Document></kml>')
    res = extract_kml_or_kmz_document(tmp_path / "a.kml", "a.kml")
    (seg,) = res.segments
    assert (seg.start_chainage_m, seg.end_chainage_m, len(seg.geometry_coords)) == (10000.0, 11100.0, 12)
    assert len([e for e in res.entities if e.entity_type == "STATION"]) == 12


# --- Rules ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("attrs, severity, limit", [
    ({"horizontal_radius_m": 230}, "CRITICAL", 250),   # below the absolute minimum
    ({"horizontal_radius_m": 301}, "MAJOR", 400),      # allowed only where Schedule B lists the section
    ({"crest_k_value": 38.0, "design_speed_kmph": 80}, "CRITICAL", 38.4),
    ({"sag_k_value": 27.0, "design_speed_kmph": 80}, "MAJOR", 27.9),
])
def test_curve_rules_by_severity_and_the_curves_own_design_speed(attrs, severity, limit):
    (f,) = check("IRC:SP:84-2019", "4-LANE_DIVIDED", attrs)
    assert (f.severity, float(f.expected_value.split()[1])) == (severity, limit)


def test_value_rounded_just_past_a_limit_falls_to_the_next_rule():
    (gradient,) = check("IRC:SP:84-2019", "4-LANE_DIVIDED", {"vertical_gradient_pct": 3.304})
    (radius,) = check("IRC:SP:84-2019", "4-LANE_DIVIDED", {"horizontal_radius_m": 249.8})
    assert (gradient.severity, gradient.expected_value) == ("MINOR", "<= 2.5 %")
    assert (radius.severity, radius.expected_value) == ("MAJOR", ">= 400.0 m")
    assert check("IRC:SP:84-2019", "4-LANE_DIVIDED", {"horizontal_radius_m": 399.9}) == []


def test_concrete_item_that_mentions_subgrade_is_not_grouped_with_earthwork():
    from app.engine.rules_loader import load_rule_pack
    from app.engine.verifiers import _match_sor_item
    items = load_rule_pack("MORTH-SOR-BASELINE")["items"]
    text = "Cement Concrete Pavement (Construction of un-reinforced plain cement concrete pavement over a prepared sub base, laid on compacted subgrade)"
    assert _match_sor_item(text, "CUM", items) is None
    assert _match_sor_item("Excavation for roadway in ordinary soil", "CUM", items)["category"] == "EARTHWORK"


# --- Cross-document checks -----------------------------------------------------------------------

TCS_HEAD = ["Sr. No.", "From", "To", "Length (m)", "TCS No."]


def package(client, code, schedule_pages, report_pages, extra=()):
    h = auth_headers(client, "lead_eng")
    pid, rid = new_project(client, h, code)
    upload(client, h, pid, rid, "SCHEDULES", "Schedule_B.pdf", make_pdf(*schedule_pages))
    if report_pages:
        upload(client, h, pid, rid, "DPR", "Main_Report.pdf", make_pdf(*report_pages))
    for cat, name, data in extra:
        upload(client, h, pid, rid, cat, name, data)
    return run(client, h, pid, rid)[1]


def titles(findings, category):
    return sorted(f["title"] for f in findings if f["category"] == category)


def test_tcs_difference_between_two_schedules_is_one_finding_and_no_false_overlap(client):
    b = [TCS_HEAD, ["1", "0+000", "2+000", "2000", "TCS-1"], ["2", "2+000", "3+000", "1000", "TCS-8A"]]
    t = [TCS_HEAD, ["1", "0+000", "2+000", "2000", "TCS-1"], ["2", "2+000", "3+000", "1000", "TCS-8B"]]
    found = package(client, "X-TCS", [("B-1", b)], None, [("SCHEDULES", "TCS_Schedule.pdf", make_pdf(("TCS", t)))])
    assert titles(found, "SCHEDULE_B_AUDIT") == []
    assert titles(found, "TCS_MISMATCH") == ["TCS Differs from 2+000 to 3+000: TCS-8A vs TCS-8B"]


def test_structures_are_compared_by_chainage(client):
    b = structure_table([["1", "21+400", "Yes", "1 x 12", "4.0", "-"], ["2", "26+310", "Yes", "1 x 12", "4.0", "-"],
                         ["3", "28+035", "Yes", "1 x 12", "4.0", "20o"], ["4", "29+900", "Yes", "1 x 12", "4.0", "-"]])
    r = [["Sr. No.", "Design Ch.", "Prop. Span Arrangement", "Skew"], ["1.", "21+400", "1 x 10", "-"],
         ["2.", "26+305", "1 x 12", "-"], ["3.", "28+035", "1 x 12", "-"]]
    found = package(client, "X-STR", [("2.9.3 Light Vehicle Underpasses (LVUP)", b)], [("Table 6-11 Light Vehicular Underpass", r)])
    assert titles(found, "STRUCTURE_MISMATCH") == [
        "LVUP at 21+400: Span Differs (1x12 vs 1x10)",
        "LVUP at 26+310: Chainage Differs by 5 m",
        "LVUP at 28+035: Skew Differs (20° vs none)",
        "LVUP at 29+900: Missing from Main_Report.pdf",
    ]
    assert titles(found, "CORRIDOR_RECONCILIATION") == []


def test_structure_totals_are_compared_with_each_other_and_with_the_list(client):
    pup = structure_table([["1", "21+400", "Yes", "1 x 7", "3", "-"], ["2", "26+310", "Yes", "1 x 7", "3", "-"]])
    summary = [["Sr. No.", "Structure", "Retain", "New", "Total"], ["1", "Minor Bridge", "04", "26 Nos.", "30 Nos."],
               ["2", "Pedestrian Underpass", "-", "01 Nos.", "01 Nos."]]
    features = [["Proposed features", "Current road", "Proposed"], ["Minor Bridges (Nos.)", "21", "26"],
                ["Pedestrian/Cattle Underpass (Nos.)", "-", "02"]]
    found = package(client, "X-CNT", [("Cattle/ Pedestrian Underpasses (PUP)", pup)], [("Summary", summary), ("Features", features)])
    assert titles(found, "QUANTITY_MISMATCH") == ["PUP Count Differs: 1 (Main_Report.pdf p.1) vs 2 (Main_Report.pdf p.2), 2 listed (Schedule_B.pdf)"]


def test_cost_summary_in_report_is_compared_with_the_estimate(client):
    report = [["Sr. No.", "Description", "Amount (Rs.)"], ["1", "Sub Estimate No. 3 : Drain", "Rs. 10,00,000"],
              ["2", "Sub Estimate No. 8 : Grade Separators", "Rs. 66,00,000"]]
    recap = [["Sr. No.", "Description", "Amount (Rs.)"], [1, "Sub Estimate No. 3 : Drain", 1000000.4], [2, "Sub Estimate No. 8 : Grade Separators", 6400000]]
    tcs = [TCS_HEAD, ["1", "0+000", "2+000", "2000", "TCS-1"]]
    found = package(client, "X-CST", [("B-1", tcs)], [("Cost", report)], [("BOQ", "Estimate.xlsx", workbook({"RECAP": recap}))])
    assert titles(found, "COST_MISMATCH") == ["SUB-ESTIMATE 8 Differs by ₹2,00,000 Between Main_Report.pdf and Estimate.xlsx"]
    assert [f["financial_impact_inr"] for f in found if f["category"] == "COST_MISMATCH"] == ["200000.00"]


def test_same_item_in_two_sub_estimates_is_not_duplicate_billing_but_rate_difference_is_flagged(client):
    head = ["Sr. No.", "Quantity", "Unit", "Description of Items", "Rate", "Per", "Amount"]
    boq = workbook({"Abs-MCW": [head, [1, 100, "Cum", "Wet Mix Macadam laying using mechanical paver", 1800, "Cum", 180000],
                                [2, 50, "Cum", "Dense Graded Bituminous Macadam grading two", 8000, "Cum", 400000]],
                    "Abs-SR": [head, [1, 70, "Cum", "Wet Mix Macadam laying using mechanical paver", 1800, "Cum", 126000],
                               [2, 20, "Cum", "Dense Graded Bituminous Macadam grading two", 8400, "Cum", 168000]]})
    tcs = [TCS_HEAD, ["1", "0+000", "2+000", "2000", "TCS-1"]]
    found = package(client, "X-BOQ", [("B-1", tcs)], None, [("BOQ", "Estimate.xlsx", boq)])
    assert titles(found, "DUPLICATE_BILLING") == []
    assert titles(found, "RATE_INCONSISTENCY") == ["Same Item Priced at 8,000.00 and 8,400.00 per CUM (Items 2 & 2)"]
    assert titles(found, "SOR_RATE_VARIANCE") == []


def test_every_finding_carries_a_suggested_action(client):
    h = auth_headers(client, "lead_eng")
    nh44 = next(p for p in client.get("/api/v1/projects", headers=h).json() if p["project_code"] == "NH44-SYNTH-01")
    rev = client.get(f"/api/v1/projects/{nh44['id']}/revisions", headers=h).json()[0]
    found = client.get(f"/api/v1/findings/revision/{rev['id']}", headers=h).json()
    assert found and all("Suggested action: " in f["description"] for f in found)
