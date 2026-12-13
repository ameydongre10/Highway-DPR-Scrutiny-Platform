"""Regression tests: PDF tables are read, unread data never passes Gate-1, IRC limits match the manuals,
and evidence files survive loss of the local blob directory."""

import io
import shutil

import pytest
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.storage import get_blob_store
from app.engine.gates import evaluate_gate_1
from app.engine.verifiers import verify_geometry_rules
from app.ingestion.extractors import extract_excel_document, extract_pdf_document
from app.models.core import CanonicalEntity, Document, Finding, Project
from tests.conftest import auth_headers

GRID = TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black)])


def make_pdf(*blocks, grid=True) -> bytes:
    """Build a PDF from (title, rows) blocks, one per page."""
    styles = getSampleStyleSheet()
    flow = []
    for title, rows in blocks:
        if flow:
            flow.append(PageBreak())
        flow += [Paragraph(title, styles["Heading2"]), Spacer(1, 8), Table(rows, style=GRID if grid else None)]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build(flow)
    return buf.getvalue()


def extract_pdf(tmp_path, data: bytes, category: str, name: str = "t.pdf"):
    path = tmp_path / name
    path.write_bytes(data)
    return extract_pdf_document(path, category, name)


def new_project(client, headers, code, **overrides):
    body = {
        "project_code": code, "name": f"Regression {code}", "nh_number": "NH-1", "state": "Bihar",
        "road_configuration": "4-LANE_DIVIDED", "terrain_type": "PLAIN", "design_speed_kmph": 100,
        "rule_pack_id": "IRC:SP:84-2019", "start_chainage_m": 0, "end_chainage_m": 10000, **overrides,
    }
    pid = client.post("/api/v1/projects", json=body, headers=headers).json()["id"]
    rid = client.get(f"/api/v1/projects/{pid}/revisions", headers=headers).json()[0]["id"]
    return pid, rid


def upload(client, headers, pid, rid, category, name, data):
    resp = client.post(
        f"/api/v1/documents/upload/{pid}/{rid}",
        data={"category": category}, files={"files": (name, io.BytesIO(data))}, headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["uploaded"][0]["id"]


def run(client, headers, pid, rid):
    assert client.post(f"/api/v1/scrutiny/run/{pid}/{rid}", headers=headers).status_code == 202
    rev = client.get(f"/api/v1/projects/{pid}/revisions", headers=headers).json()[0]
    return rev["gate1_status"], client.get(f"/api/v1/findings/revision/{rid}", headers=headers).json()


# --- 1. PDF tables -----------------------------------------------------------------------------

def test_pdf_curve_table_values_are_extracted_with_page_and_bbox(tmp_path):
    data = make_pdf(
        ("Introduction", [["Nothing", "here"]]),
        ("Curve details", [["Curve No", "Chainage", "Radius (m)", "Superelevation (%)", "Transition (m)"],
                           ["HC-01", "1+200", "120", "9.0", "20"]]),
    )
    res = extract_pdf(tmp_path, data, "DPR")
    (curve,) = [e for e in res.entities if e.canonical_id == "HC-001"]
    assert curve.chainage_m == 1200.0
    assert curve.attributes["horizontal_radius_m"] == 120.0
    assert curve.attributes["superelevation_pct"] == 9.0
    assert curve.attributes["transition_length_m"] == 20.0
    assert curve.page_number == 2
    assert curve.bbox and curve.bbox["y1"] > curve.bbox["y0"]


def test_pdf_schedule_b_and_boq_tables_are_extracted(tmp_path):
    tcs = extract_pdf(tmp_path, make_pdf(("Schedule B", [
        ["From", "To", "Length (m)", "TCS Type"], ["0+000", "4+000", "4000", "TCS-1"], ["5+000", "10+000", "5000", "TCS-2"],
    ])), "SCHEDULES")
    assert [(s.start_chainage_m, s.end_chainage_m, s.tcs_id) for s in tcs.segments] == [(0, 4000, "TCS-1"), (5000, 10000, "TCS-2")]

    boq = extract_pdf(tmp_path, make_pdf(("BOQ", [
        ["Item No", "Description", "Unit", "Quantity", "Rate", "Amount"],
        ["1.01", "Wet mix macadam base", "CUM", "100", "2,150.00", "9,99,999.00"],
    ])), "BOQ")
    (item,) = boq.boq_items
    assert (str(item.stated_quantity), str(item.stated_rate), str(item.stated_amount)) == ("100", "2150.00", "999999.00")


def test_pdf_table_continued_on_next_page_without_header_is_extracted(tmp_path):
    res = extract_pdf(tmp_path, make_pdf(
        ("Schedule B", [["From", "To", "Length (m)", "TCS Type"], ["0+000", "4+000", "4000", "TCS-1"]]),
        ("Schedule B (contd.)", [["4+000", "10+000", "6000", "TCS-2"]]),
    ), "SCHEDULES")
    assert [(s.start_chainage_m, s.end_chainage_m, s.page_number) for s in res.segments] == [(0, 4000, 1), (4000, 10000, 2)]


def test_unrelated_table_does_not_inherit_the_previous_headings(tmp_path):
    curves = [["Curve No", "Chainage", "Radius (m)"], ["HC-01", "1+200", "500"]]
    res = extract_pdf(tmp_path, make_pdf(
        ("Curves", curves), ("Sight distance", [["Speed", "Stopping", "Desirable"], ["100", "180", "360"], ["80", "130", "260"]]),
    ), "DPR")
    assert [e.attributes["horizontal_radius_m"] for e in res.entities] == [500.0]
    far = extract_pdf(tmp_path, make_pdf(("Curves", curves), ("Text", [["Notes"]]), ("Other", [["7", "2+100", "90"]])), "DPR")
    assert [e.attributes["horizontal_radius_m"] for e in far.entities] == [500.0]


def test_pdf_that_the_table_reader_cannot_open_is_still_processed(tmp_path, monkeypatch):
    import pdfplumber

    def refuse(*_args, **_kwargs):
        raise ValueError("damaged file")

    monkeypatch.setattr(pdfplumber, "open", refuse)
    res = extract_pdf(tmp_path, make_pdf(("Curves", [["Curve No", "Chainage", "Radius (m)"], ["HC-01", "1+200", "120"]])), "DPR")
    assert res.status == "COMPLETED"
    assert [q["page_number"] for q in res.quality_issues if q["type"] == "UNREAD_TABLE"] == [1]


def test_chainage_and_length_columns_labelled_km_are_converted(tmp_path):
    res = extract_pdf(tmp_path, make_pdf(("Schedule B", [
        ["Sl. No.", "From (Km)", "To (Km)", "Length (km)", "TCS Type"], ["1", "0.000", "4.500", "4.500", "TCS-1"],
    ])), "SCHEDULES")
    (seg,) = res.segments
    assert (seg.start_chainage_m, seg.end_chainage_m, seg.stated_length_m) == (0.0, 4500.0, 4500.0)


def test_title_row_is_not_mistaken_for_the_header(tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    for row in (["Schedule B - details of project item"], ["Sl. No.", "From (Km)", "To (Km)", "Length (km)", "TCS Type"],
                [1, 0.0, 4.0, 4.0, "TCS-1"]):
        wb.active.append(row)
    wb.save(tmp_path / "s.xlsx")
    res = extract_excel_document(tmp_path / "s.xlsx", "SCHEDULES", "s.xlsx")
    assert [(s.start_chainage_m, s.end_chainage_m) for s in res.segments] == [(0.0, 4000.0)]


def test_blank_or_dash_cells_do_not_become_zero_values(tmp_path):
    res = extract_pdf(tmp_path, make_pdf(("Structures", [
        ["Structure ID", "Chainage", "Vertical Clearance (m)"], ["VUP-01", "2+500", "-"], ["VUP-02", "3+500", "5.5 m"],
    ])), "DPR")
    by_id = {e.canonical_id: e.attributes for e in res.entities}
    assert "vup_vertical_clearance_m" not in by_id["VUP-001"]
    assert by_id["VUP-002"]["vup_vertical_clearance_m"] == 5.5


def test_from_to_table_that_is_not_tcs_does_not_create_schedule_b_gaps(tmp_path):
    res = extract_pdf(tmp_path, make_pdf(("RE wall locations", [
        ["From Chainage", "To Chainage", "Side"], ["1+000", "1+200", "LHS"], ["7+000", "7+300", "RHS"],
    ])), "SCHEDULES")
    assert res.segments == []


# --- 2. Unread data must never pass ------------------------------------------------------------

def test_faulty_table_pdfs_are_blocked_not_passed(client):
    h = auth_headers(client, "lead_eng")
    pid, rid = new_project(client, h, "REG-TABLES")
    upload(client, h, pid, rid, "DPR", "dpr.pdf", make_pdf(
        ("Curves", [["Curve No", "Chainage", "Radius (m)"], ["HC-01", "1+200", "120"]]),
        ("Structures", [["Structure", "Chainage", "Vertical Clearance (m)"], ["VUP-01", "2+500", "4.0"]]),
    ))
    upload(client, h, pid, rid, "SCHEDULES", "Schedule_B.pdf", make_pdf(("Schedule B", [
        ["From", "To", "Length (m)", "TCS Type"], ["0+000", "4+000", "4000", "TCS-1"], ["5+000", "10+000", "5000", "TCS-2"]])))
    upload(client, h, pid, rid, "BOQ", "BOQ.pdf", make_pdf(("BOQ", [
        ["Item No", "Description", "Unit", "Quantity", "Rate", "Amount"],
        ["1.01", "Wet mix macadam base", "CUM", "100", "2150", "999999"]])))
    gate, findings = run(client, h, pid, rid)
    assert gate == "BLOCKED"
    titles = " | ".join(f["title"] for f in findings if f["gate_1_blocker"])
    for expected in ("HC-001: horizontal_radius_m", "VUP-001: vup_vertical_clearance_m", "Gap of 1000.0 m", "Arithmetic Mismatch on Item 1.01"):
        assert expected in titles


def test_documents_with_nothing_readable_are_unable_to_validate(client):
    h = auth_headers(client, "lead_eng")
    pid, rid = new_project(client, h, "REG-UNREAD")
    prose = ("Report", [["The corridor was inspected by the survey team and the findings are described in later volumes."]])
    for cat, name in (("DPR", "dpr.pdf"), ("SCHEDULES", "sched.pdf"), ("BOQ", "boq.pdf")):
        upload(client, h, pid, rid, cat, name, make_pdf(prose))
    upload(client, h, pid, rid, "ALIGNMENT", "a.csv", b"id,chainage\nMJB-1,1+000\n")
    gate, findings = run(client, h, pid, rid)
    assert gate == "UNABLE_TO_VALIDATE"
    unread = {f["title"] for f in findings if f["category"] == "EXTRACTION_COVERAGE"}
    assert {t.rsplit(": ", 1)[-1] for t in unread} == {"dpr.pdf", "sched.pdf", "boq.pdf"}


def test_table_that_looks_technical_but_cannot_be_read_is_reported(tmp_path):
    borderless = make_pdf(("Curve details", [["Curve No", "Chainage", "Radius (m)"], ["HC-01", "1+200", "120"]]), grid=False)
    res = extract_pdf(tmp_path, borderless, "DPR")
    has_value = any("horizontal_radius_m" in e.attributes for e in res.entities)
    assert has_value or [q["page_number"] for q in res.quality_issues if q["type"] == "UNREAD_TABLE"] == [1]


def _finding(**kw):
    return Finding(**{"finding_code": "F1", "proof_class": "CONFIRMED", "gate_1_blocker": False, "status": "OPEN", **kw})


@pytest.mark.parametrize("findings, expected", [
    ([], "PASSED"),
    ([_finding(proof_class="UNABLE_TO_VALIDATE")], "UNABLE_TO_VALIDATE"),
    ([_finding(proof_class="UNABLE_TO_VALIDATE", status="REJECTED")], "PASSED"),
    ([_finding(proof_class="UNABLE_TO_VALIDATE"), _finding(gate_1_blocker=True)], "BLOCKED"),
])
def test_gate1_status(findings, expected):
    assert evaluate_gate_1(findings)["gate1_status"] == expected


# --- 3. IRC limits (IRC:SP:84-2019 / IRC:SP:87-2019 section 2, IRC:73-1980 Table 17) -------------

PACKS = [("IRC:SP:84-2019", "4-LANE_DIVIDED"), ("IRC:SP:87-2019", "6-LANE_DIVIDED")]


def check(pack, config, attrs, *, terrain="PLAIN", speed=100, canonical_id="X-001", etype="CURVE"):
    doc = Document(id="d", sha256="a" * 64, original_filename="d.pdf", category="DPR")
    proj = Project(id="p", road_configuration=config, terrain_type=terrain, design_speed_kmph=speed, rule_pack_id=pack)
    ent = CanonicalEntity(id="e", source_document_id="d", source_role="DPR", entity_type=etype, canonical_id=canonical_id,
                          raw_identifier=canonical_id, track="MCW", chainage_m=1000.0, attributes=attrs)
    return verify_geometry_rules(proj, [ent], [], {"d": doc})


@pytest.mark.parametrize("pack, config", PACKS)
@pytest.mark.parametrize("terrain, speed, attrs, limit, clause", [
    ("PLAIN", 100, {"horizontal_radius_m": 399}, 400, "2.9.4"),
    ("PLAIN", 80, {"horizontal_radius_m": 399}, 400, "2.9.4"),
    ("MOUNTAINOUS", 60, {"horizontal_radius_m": 149}, 150, "2.9.4"),
    ("PLAIN", 100, {"superelevation_pct": 7.5}, 7, "2.9.3"),
    ("MOUNTAINOUS", 60, {"superelevation_pct": 7.5}, 7, "2.9.3"),
    ("PLAIN", 100, {"superelevation_pct": 6, "horizontal_radius_m": 800}, 5, "2.9.3"),
    ("PLAIN", 100, {"vertical_gradient_pct": 3.1}, 2.5, "2.9.6.2"),
    ("PLAIN", 100, {"vertical_gradient_pct": 3.4}, 3.3, "2.9.6.2"),
    ("MOUNTAINOUS", 60, {"vertical_gradient_pct": 6.5}, 6, "2.9.6.2"),
    ("STEEP", 60, {"vertical_gradient_pct": 7.5}, 7, "2.9.6.2"),
    ("PLAIN", 100, {"paved_shoulder_width_m": 2.0}, 2.5, "2.6.1"),
    ("PLAIN", 100, {"vup_vertical_clearance_m": 5.4}, 5.5, "2.10.2"),
    ("PLAIN", 100, {"lvup_vertical_clearance_m": 3.9}, 4, "2.10.2"),
    ("PLAIN", 100, {"transition_length_m": 110, "horizontal_radius_m": 400}, 115, "IRC:73"),
    ("PLAIN", 80, {"transition_length_m": 50, "horizontal_radius_m": 400}, 55, "IRC:73"),
])
def test_value_outside_manual_limit_gives_exactly_one_finding(pack, config, terrain, speed, attrs, limit, clause):
    found = check(pack, config, attrs, terrain=terrain, speed=speed)
    assert len(found) == 1, [f.title for f in found]
    assert float(found[0].expected_value.split()[1]) == limit
    assert clause in found[0].clause_ref


@pytest.mark.parametrize("pack, config", PACKS)
@pytest.mark.parametrize("terrain, speed, attrs", [
    ("PLAIN", 100, {"horizontal_radius_m": 400, "superelevation_pct": 7, "transition_length_m": 115}),
    ("PLAIN", 100, {"horizontal_radius_m": 800, "superelevation_pct": 5, "transition_length_m": 60}),
    ("PLAIN", 100, {"horizontal_radius_m": 2000, "superelevation_pct": 2.5, "transition_length_m": 10}),
    ("PLAIN", 100, {"vertical_gradient_pct": 2.5}),
    ("STEEP", 60, {"vertical_gradient_pct": 6}),
    ("MOUNTAINOUS", 60, {"horizontal_radius_m": 150, "superelevation_pct": 7, "paved_shoulder_width_m": 1.5}),
    ("PLAIN", 100, {"lvup_vertical_clearance_m": 4.0}),
])
def test_value_within_manual_limits_gives_no_finding(pack, config, terrain, speed, attrs):
    assert [f.title for f in check(pack, config, attrs, terrain=terrain, speed=speed)] == []


@pytest.mark.parametrize("sid, param", [
    ("VUP-01", "vup_vertical_clearance_m"), ("LVUP-01", "lvup_vertical_clearance_m"), ("SVUP-01", "lvup_vertical_clearance_m"),
    ("PUP-01", "pup_vertical_clearance_m"), ("MJB-01", None),
])
def test_clearance_is_assigned_to_the_matching_underpass_type(tmp_path, sid, param):
    expected = {param: 4.2} if param else {}
    table = extract_pdf(tmp_path, make_pdf(("S", [["Structure ID", "Chainage", "Vertical Clearance (m)"], [sid, "2+500", "4.2"]])), "DPR")
    line = extract_pdf(tmp_path, make_pdf(("S", [[f"{sid} at Ch 2+500 on MCW (Clearance = 4.2 m)"]]), grid=False), "DPR")
    for res in (table, line):
        (ent,) = res.entities
        assert {k: v for k, v in ent.attributes.items() if "clearance" in k} == expected


# --- 4. Evidence files survive a restart ---------------------------------------------------------

def _wipe_local_blobs():
    shutil.rmtree(get_blob_store().local_dir)


def test_document_and_scrutiny_still_work_after_local_storage_is_wiped(client):
    h = auth_headers(client, "lead_eng")
    pid, rid = new_project(client, h, "REG-WIPE")
    data = make_pdf(("Curves", [["Curve No", "Chainage", "Radius (m)"], ["HC-01", "1+200", "120"]]))
    doc_id = upload(client, h, pid, rid, "DPR", "dpr.pdf", data)
    _wipe_local_blobs()
    resp = client.get(f"/api/v1/documents/{doc_id}/content", headers=h)
    assert resp.status_code == 200 and resp.content == data
    _wipe_local_blobs()
    _, findings = run(client, h, pid, rid)
    assert any("HC-001: horizontal_radius_m" in f["title"] for f in findings)


def _forget_database_copies():
    from app.core.database import SessionLocal
    from app.models.core import BlobContent
    with SessionLocal() as db:
        db.query(BlobContent).delete()
        db.commit()


def test_permanently_lost_file_returns_410_and_reupload_heals_it(client):
    h = auth_headers(client, "lead_eng")
    pid, rid = new_project(client, h, "REG-LOST")
    data = make_pdf(("Lost", [["Curve No", "Chainage", "Radius (m)"], ["HC-09", "1+900", "500"]]))
    doc_id = upload(client, h, pid, rid, "DPR", "lost.pdf", data)
    _wipe_local_blobs()
    _forget_database_copies()
    resp = client.get(f"/api/v1/documents/{doc_id}/content", headers=h)
    assert resp.status_code == 410
    assert "upload" in resp.json()["detail"].lower()
    upload(client, h, pid, rid, "DPR", "lost.pdf", data)
    _wipe_local_blobs()
    assert client.get(f"/api/v1/documents/{doc_id}/content", headers=h).content == data


def test_viewer_sandbox_rebuilds_demo_project_whose_files_were_lost(client):
    _wipe_local_blobs()
    _forget_database_copies()
    token = client.post("/api/v1/auth/viewer-sandbox").json()["access_token"]
    h = {"Authorization": f"Bearer {token}"}
    (nh44,) = [p for p in client.get("/api/v1/projects", headers=h).json() if p["project_code"] == "NH44-SYNTH-01"]
    for rev in client.get(f"/api/v1/projects/{nh44['id']}/revisions", headers=h).json():
        docs = client.get(f"/api/v1/documents/manifest/{nh44['id']}/{rev['id']}", headers=h).json()["documents"]
        assert len(docs) == 5
        for d in docs:
            assert client.get(f"/api/v1/documents/{d['id']}/content", headers=h).status_code == 200
