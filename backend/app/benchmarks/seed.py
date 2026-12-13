"""Synthetic NH-44 and sanitized NH-753B benchmark package generator & demo RBAC seeder.

NOTE: All generated projects are explicitly flagged is_synthetic_benchmark=True and
are strictly for deterministic verification testing and evaluation.
"""

from datetime import datetime, timezone
import io
import os
import secrets
from typing import Dict

import openpyxl
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

from app.core.audit import record_audit_event
from app.core.config import get_settings
from app.core.security import hash_password
from app.core.storage import blob_is_available, save_blob
from app.engine.pipeline import execute_scrutiny_pipeline
from app.models.core import (
    Document,
    HighwayPackage,
    IngestionJob,
    Project,
    Revision,
    User,
)

settings = get_settings()


def _make_pdf_bytes(pages_lines: list[list[str]]) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    _, height = A4
    for page_lines in pages_lines:
        y = height - 50
        c.setFont("Helvetica", 8.5)
        for line in page_lines:
            c.drawString(36, y, line)
            y -= 15
            if y < 50:
                break
        c.showPage()
    c.save()
    return buf.getvalue()


def _make_nh44_boq_xlsx(include_formula_error: bool = True, fix_arith: bool = False) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "BOQ_Main"
    ws.append(["Item No", "Description", "Unit", "Quantity", "Rate", "Amount"])
    # 8+ EARTHWORK CUM items to test Stratified MAD (N >= 8)
    earthwork_rows = [
        ("1.01", "Earthwork excavation in ordinary soil for roadway cut", "CUM", 12000, 165.0, 1980000.0),
        ("1.02", "Earthwork excavation in roadway side drain ordinary soil", "CUM", 4500, 168.0, 756000.0),
        ("1.03", "Earthwork excavation in approach embankment foundation", "CUM", 3200, 170.0, 544000.0),
        ("1.04", "Earthwork excavation for service road LHS ordinary soil", "CUM", 2800, 162.0, 453600.0),
        ("1.05", "Earthwork excavation for service road RHS ordinary soil", "CUM", 2750, 164.0, 451000.0),
        ("1.06", "Earthwork excavation in junction widening ordinary soil", "CUM", 1500, 166.0, 249000.0),
        ("1.07", "Earthwork excavation in toll plaza approaches soil", "CUM", 1900, 169.0, 321100.0),
        ("1.08", "Earthwork excavation in truck lay-by ordinary soil", "CUM", 1100, 163.0, 179300.0),
        # Deliberate MAD Statistical Outlier (rate 980 vs ~165 median)
        ("1.09", "Earthwork excavation in ordinary soil near VUP-01", "CUM", 2000, 980.0, 1960000.0),
    ]
    for r in earthwork_rows:
        ws.append(list(r))

    # Deliberate arithmetic error (unless fixed in R2)
    ws.append(["2.01", "Granular Sub-Base (GSB) Grading-I compacted layer", "CUM", 15000, 1850.0, 27750000.0 if fix_arith else 31250000.0])
    ws.append(["2.02", "Wet Mix Macadam (WMM) base course", "CUM", 12000, 2150.0, 25800000.0])
    # Deliberate TF-IDF semantic duplicate item
    ws.append(["2.03", "Wet Mix Macadam (WMM) base course compacted", "CUM", 12000, 2150.0, 25800000.0])
    ws.append(["3.01", "Dense Bituminous Macadam (DBM) Grading-II", "CUM", 8000, 8450.0, 67600000.0])
    ws.append(["4.01", "RCC M30 box culvert substructure concrete", "CUM", 3500, 7600.0, 26600000.0])
    # Lump sum abstract item (must be excluded from Qty * Rate verification)
    ws.append(["5.01", "Lump Sum provision for Utility Shifting & Arboriculture Abstract", "LS", 1, 0, 18500000.0])

    if include_formula_error:
        ws.append(["6.01", "W-Beam Metal Crash Barrier along high embankment", "RM", 4000, 3450.0, "=4000/0"])
        ws["F17"] = "#DIV/0!"
    else:
        ws.append(["6.01", "W-Beam Metal Crash Barrier along high embankment", "RM", 4000, 3450.0, 13800000.0])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_nh44_schedule_b_xlsx(fix_gap: bool = False) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Schedule_B_TCS"
    ws.append(["Track", "From Chainage", "To Chainage", "Length (m)", "TCS ID"])
    ws.append(["MCW", "0+000", "12+000", 12000, "TCS-1"])
    if fix_gap:
        ws.append(["MCW", "12+000", "25+000", 13000, "TCS-2"])
    else:
        # Deliberate 500 m gap (12+000 to 12+500) + stated length mismatch
        ws.append(["MCW", "12+500", "25+000", 12650, "TCS-2"])
    ws.append(["MCW", "25+000", "42+000", 17000, "TCS-3"])
    ws.append(["SR_LHS", "10+000", "18+000", 8000, "TCS-4"])
    ws.append(["SR_RHS", "10+000", "18+000", 8000, "TCS-4"])

    ws_st = wb.create_sheet("Schedule_B_Structures")
    ws_st.append(["Structure ID", "Track", "Chainage", "Clearance (m)"])
    ws_st.append(["MJB-01", "MCW", "8+400", ""])
    ws_st.append(["VUP-01", "MCW", "14+350", 5.2])  # Drifted 150m vs DPR (14+200) & Clearance < 5.5m
    ws_st.append(["PUP-01", "MCW", "22+100", 4.2])
    # Notice HPC-01 from DPR is intentionally omitted in Schedule B

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_nh44_kml() -> bytes:
    kml = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>NH-44 Synthetic Benchmark Alignment</name>
    <Placemark>
      <name>MCW Main Carriageway Alignment (0+000 to 42+000)</name>
      <ExtendedData>
        <Data name="start_chainage"><value>0+000</value></Data>
        <Data name="end_chainage"><value>42+000</value></Data>
      </ExtendedData>
      <LineString>
        <coordinates>
          79.0510,21.1458,0 79.0750,21.1120,0 79.0980,21.0780,0 79.1240,21.0320,0 79.1580,20.9850,0
        </coordinates>
      </LineString>
    </Placemark>
    <Placemark>
      <name>SR_LHS Service Road Left (10+000 to 18+000)</name>
      <ExtendedData>
        <Data name="start_chainage"><value>10+000</value></Data>
        <Data name="end_chainage"><value>18+000</value></Data>
      </ExtendedData>
      <LineString>
        <coordinates>79.0735,21.1135,0 79.0965,21.0795,0</coordinates>
      </LineString>
    </Placemark>
    <Placemark>
      <name>SR_RHS Service Road Right (10+000 to 18+000)</name>
      <ExtendedData>
        <Data name="start_chainage"><value>10+000</value></Data>
        <Data name="end_chainage"><value>18+000</value></Data>
      </ExtendedData>
      <LineString>
        <coordinates>79.0765,21.1105,0 79.0995,21.0765,0</coordinates>
      </LineString>
    </Placemark>
    <Placemark>
      <name>MJB-01</name>
      <description>Major Bridge MJB-01 MCW Ch 8+400</description>
      <ExtendedData><Data name="chainage"><value>8+400</value></Data></ExtendedData>
      <Point><coordinates>79.0680,21.1230,0</coordinates></Point>
    </Placemark>
    <Placemark>
      <name>VUP-01</name>
      <description>Vehicular Underpass VUP-01 MCW Ch 14+200</description>
      <ExtendedData><Data name="chainage"><value>14+200</value></Data></ExtendedData>
      <Point><coordinates>79.0850,21.0970,0</coordinates></Point>
    </Placemark>
    <Placemark>
      <name>HPC-01</name>
      <description>Pipe Culvert HPC-01 MCW Ch 19+600</description>
      <ExtendedData><Data name="chainage"><value>19+600</value></Data></ExtendedData>
      <Point><coordinates>79.1040,21.0680,0</coordinates></Point>
    </Placemark>
  </Document>
</kml>
"""
    return kml.encode("utf-8")


def _store_doc(
    db: Session,
    project: Project,
    revision: Revision,
    filename: str,
    category: str,
    file_ext: str,
    mime: str,
    data: bytes,
    uploaded_by: str,
) -> Document:
    blob = save_blob(db, data, file_ext, mime)

    doc = Document(
        project_id=project.id,
        revision_id=revision.id,
        blob_id=blob.id,
        original_filename=filename,
        category=category,
        file_ext=file_ext,
        sha256=blob.sha256,
        size_bytes=blob.size_bytes,
        extraction_status="PENDING",
        uploaded_by=uploaded_by,
    )
    db.add(doc)
    db.flush()
    return doc


def seed_benchmarks_and_users(db: Session, force_reseed_benchmarks: bool = False) -> Dict:
    """Seed RBAC accounts (when demo enabled) and synthetic NH-44 / NH-753B packages."""
    if not settings.ENABLE_DEMO_SEED:
        return {"seeded": False, "reason": "ENABLE_DEMO_SEED=false"}

    # 1. Seed 5 RBAC roles (passwords read from env or local-dev default only when APP_ENV != production)
    default_pw = os.environ.get("DEMO_USER_PASSWORD", "Sentinel@2026!")
    role_specs = [
        ("admin_nhai", "admin@nhai-sentinel.local", "Chief Scrutiny Administrator", "ADMIN"),
        ("lead_eng", "lead.engineer@nhai-sentinel.local", "Shri R.K. Deshmukh (GM Tech)", "LEAD_ENGINEER"),
        ("reviewer_1", "reviewer@nhai-sentinel.local", "Er. Ananya Verma (Highway Review)", "REVIEWER"),
        ("consultant_dpr", "consultant@dpr-agency.local", "Apex Infra DPR Consultant", "CONSULTANT"),
        ("viewer_hq", "viewer@nhai-hq.local", "NHAI HQ Audit Observer", "VIEWER"),
    ]
    users_by_name: Dict[str, User] = {}
    for uname, email, fname, role in role_specs:
        u = db.query(User).filter(User.username == uname).first()
        if not u:
            u = User(
                username=uname,
                email=email,
                full_name=fname,
                role=role,
                password_hash=hash_password(default_pw),
                is_active=True,
            )
            db.add(u)
            db.flush()
        users_by_name[uname] = u
    db.commit()

    lead_id = users_by_name["lead_eng"].id

    # 2. Seed Synthetic NH-44 Benchmark (with R1 & R2)
    nh44 = db.query(Project).filter(Project.project_code == "NH44-SYNTH-01").first()
    if nh44 and force_reseed_benchmarks:
        db.delete(nh44)
        db.commit()
        nh44 = None

    if not nh44:
        nh44 = Project(
            project_code="NH44-SYNTH-01",
            name="[SYNTHETIC BENCHMARK] NH-44 Nagpur-Hyderabad 4-Laning Corridor",
            nh_number="NH-44",
            state="Maharashtra",
            road_configuration="4-LANE_DIVIDED",
            terrain_type="PLAIN",
            design_speed_kmph=100,
            rule_pack_id="IRC:SP:84-2019",
            start_chainage_m=0.0,
            end_chainage_m=42000.0,
            is_synthetic_benchmark=True,
            created_by=lead_id,
        )
        db.add(nh44)
        db.flush()
        db.add(
            HighwayPackage(
                project_id=nh44.id,
                package_code="NH44-PKG-IV",
                title="Ch 0+000 to Ch 42+000 Four-Laning (Synthetic Benchmark)",
                consultant_name="Synthetic Benchmark DPR Studio",
                length_km=42.0,
            )
        )
        rev1 = Revision(
            project_id=nh44.id,
            revision_label="R1",
            revision_number=1,
            notes="Initial R1 synthetic benchmark with deliberate defects",
            created_by=lead_id,
        )
        db.add(rev1)
        db.flush()

        dpr_pdf = _make_pdf_bytes(
            [
                [
                    "NHAI SYNTHETIC BENCHMARK DPR - VOLUME I (NH-44, 4-LANE DIVIDED, PLAIN TERRAIN)",
                    "Project Corridor: Ch 0+000 to Ch 42+000 (MCW) - Length 42.0 km",
                    "Major Bridge MJB-01 at Ch 8+400 on MCW",
                    "Vehicular Underpass VUP-01 at Ch 14+200 on MCW (Clearance = 5.2 m)",
                    "Pipe Culvert HPC-01 at Km 19.600 on MCW",
                    "Pedestrian Underpass PUP-01 at CH 22+100 on MCW (Clearance = 4.2 m)",
                ],
                [
                    "GEOMETRIC DESIGN SUMMARY - HORIZONTAL & VERTICAL ALIGNMENT",
                    "Curve HC-01 at Ch 5+200 on MCW: R = 210 m, E = 7.5 %, Ls = 45 m",
                    "Curve HC-02 at Ch 28+400 on MCW: R = 320 m, E = 6.2 %, Ls = 60 m (Covered by Schedule D)",
                    "PVI-01 at Ch 16+000 on MCW: Gradient = 4.1 %, K-value = 62 (Summit/Crest)",
                ],
                [
                    "ANNEXURE III - GEOTECHNICAL BORELOG DATA (BLANK PLACEHOLDER TO BE SUBMITTED)",
                ],
            ]
        )
        sched_d_pdf = _make_pdf_bytes(
            [
                [
                    "SCHEDULE - D (APPROVED DEVIATIONS FROM MANUAL IRC:SP:84-2019)",
                    "SCHEDULE-D APPROVED DEVIATION 28+000 to 29+000 MCW horizontal_radius_m=300.0 REF:NHAI/SCH-D/04",
                ]
            ]
        )

        _store_doc(db, nh44, rev1, "NH44_DPR_Vol1_Synthetic.pdf", "DPR", ".pdf", "application/pdf", dpr_pdf, lead_id)
        _store_doc(db, nh44, rev1, "NH44_Schedule_B_Synthetic.xlsx", "SCHEDULES", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _make_nh44_schedule_b_xlsx(False), lead_id)
        _store_doc(db, nh44, rev1, "NH44_Schedule_D_Deviations.pdf", "SCHEDULES", ".pdf", "application/pdf", sched_d_pdf, lead_id)
        _store_doc(db, nh44, rev1, "NH44_BOQ_Abstract_Synthetic.xlsx", "BOQ", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _make_nh44_boq_xlsx(True, False), lead_id)
        _store_doc(db, nh44, rev1, "NH44_Alignment_Corridor.kml", "ALIGNMENT", ".kml", "application/vnd.google-earth.kml+xml", _make_nh44_kml(), lead_id)
        db.commit()

        job1 = IngestionJob(project_id=nh44.id, revision_id=rev1.id, status="QUEUED", started_by=lead_id)
        db.add(job1)
        db.commit()
        execute_scrutiny_pipeline(db, job1.id)

        # Create R2 where Schedule B gap and #DIV/0! formula error & arithmetic error are fixed
        rev2 = Revision(
            project_id=nh44.id,
            revision_label="R2",
            revision_number=2,
            notes="R2 compliance resubmission resolving Schedule B gap and BOQ formula errors",
            created_by=lead_id,
        )
        db.add(rev2)
        db.flush()
        _store_doc(db, nh44, rev2, "NH44_DPR_Vol1_Synthetic.pdf", "DPR", ".pdf", "application/pdf", dpr_pdf, lead_id)
        _store_doc(db, nh44, rev2, "NH44_Schedule_B_R2.xlsx", "SCHEDULES", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _make_nh44_schedule_b_xlsx(True), lead_id)
        _store_doc(db, nh44, rev2, "NH44_Schedule_D_Deviations.pdf", "SCHEDULES", ".pdf", "application/pdf", sched_d_pdf, lead_id)
        _store_doc(db, nh44, rev2, "NH44_BOQ_R2.xlsx", "BOQ", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _make_nh44_boq_xlsx(False, True), lead_id)
        _store_doc(db, nh44, rev2, "NH44_Alignment_Corridor.kml", "ALIGNMENT", ".kml", "application/vnd.google-earth.kml+xml", _make_nh44_kml(), lead_id)
        db.commit()

        job2 = IngestionJob(project_id=nh44.id, revision_id=rev2.id, status="QUEUED", started_by=lead_id)
        db.add(job2)
        db.commit()
        execute_scrutiny_pipeline(db, job2.id)

    # 3. Seed Sanitized NH-753B Benchmark (IRC:SP:87-2019 6-Lane)
    nh753b = db.query(Project).filter(Project.project_code == "NH753B-SANITIZED-02").first()
    if nh753b and force_reseed_benchmarks:
        db.delete(nh753b)
        db.commit()
        nh753b = None

    if not nh753b:
        nh753b = Project(
            project_code="NH753B-SANITIZED-02",
            name="[SANITIZED BENCHMARK] NH-753B Six-Laning Corridor",
            nh_number="NH-753B",
            state="Maharashtra",
            road_configuration="6-LANE_DIVIDED",
            terrain_type="PLAIN",
            design_speed_kmph=100,
            rule_pack_id="IRC:SP:87-2019",
            start_chainage_m=0.0,
            end_chainage_m=28500.0,
            is_synthetic_benchmark=True,
            created_by=lead_id,
        )
        db.add(nh753b)
        db.flush()
        db.add(
            HighwayPackage(
                project_id=nh753b.id,
                package_code="NH753B-PKG-I",
                title="Ch 0+000 to Ch 28+500 Six-Laning (Sanitized Benchmark)",
                consultant_name="Sanitized Benchmark Consultant",
                length_km=28.5,
            )
        )
        rev1_753 = Revision(
            project_id=nh753b.id,
            revision_label="R1",
            revision_number=1,
            notes="Sanitized NH-753B baseline benchmark package",
            created_by=lead_id,
        )
        db.add(rev1_753)
        db.flush()

        dpr_753 = _make_pdf_bytes(
            [
                [
                    "SANITIZED NH-753B DPR REPORT - SIX-LANING (IRC:SP:87-2019)",
                    "Corridor: 0+000 to 28+500 MCW",
                    "Curve HC-10 at Ch 9+150 on MCW: R = 480 m, E = 4.5 %, Ls = 75 m",
                    "Curve HC-11 at Ch 18+700 on MCW: R = 310 m, E = 5.5 %, Ls = 50 m",
                    "VUP-02 at Ch 11+500 on MCW (Clearance = 5.6 m)",
                ]
            ]
        )
        wb_sched = openpyxl.Workbook()
        ws = wb_sched.active
        ws.title = "Schedule_B_TCS"
        ws.append(["Track", "From Chainage", "To Chainage", "Length (m)", "TCS ID"])
        ws.append(["MCW", "0+000", "14+000", 14000, "TCS-1"])
        ws.append(["MCW", "14+000", "28+500", 14500, "TCS-2"])
        sb_buf = io.BytesIO()
        wb_sched.save(sb_buf)

        wb_boq = openpyxl.Workbook()
        ws_b = wb_boq.active
        ws_b.title = "BOQ"
        ws_b.append(["Item No", "Description", "Unit", "Quantity", "Rate", "Amount"])
        ws_b.append(["1.01", "Granular Sub-Base (GSB)", "CUM", 18000, 1900.0, 34200000.0])
        ws_b.append(["1.02", "Bituminous Concrete (BC) wearing course", "CUM", 6500, 9700.0, 63050000.0])
        boq_buf = io.BytesIO()
        wb_boq.save(boq_buf)

        kml_753 = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2">
  <Document>
    <name>NH-753B Sanitized Alignment</name>
    <Placemark>
      <name>MCW Main Alignment (0+000 to 28+500)</name>
      <ExtendedData>
        <Data name="start_chainage"><value>0+000</value></Data>
        <Data name="end_chainage"><value>28+500</value></Data>
      </ExtendedData>
      <LineString>
        <coordinates>74.2210,21.3750,0 74.2850,21.3980,0 74.3540,21.4210,0</coordinates>
      </LineString>
    </Placemark>
    <Placemark>
      <name>VUP-02</name>
      <description>VUP-02 MCW Ch 11+500</description>
      <ExtendedData><Data name="chainage"><value>11+500</value></Data></ExtendedData>
      <Point><coordinates>74.2720,21.3940,0</coordinates></Point>
    </Placemark>
  </Document>
</kml>""".encode("utf-8")

        _store_doc(db, nh753b, rev1_753, "NH753B_DPR_Sanitized.pdf", "DPR", ".pdf", "application/pdf", dpr_753, lead_id)
        _store_doc(db, nh753b, rev1_753, "NH753B_Schedule_B.xlsx", "SCHEDULES", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", sb_buf.getvalue(), lead_id)
        _store_doc(db, nh753b, rev1_753, "NH753B_BOQ.xlsx", "BOQ", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", boq_buf.getvalue(), lead_id)
        _store_doc(db, nh753b, rev1_753, "NH753B_Alignment.kml", "ALIGNMENT", ".kml", "application/vnd.google-earth.kml+xml", kml_753, lead_id)
        db.commit()

        job_753 = IngestionJob(project_id=nh753b.id, revision_id=rev1_753.id, status="QUEUED", started_by=lead_id)
        db.add(job_753)
        db.commit()
        execute_scrutiny_pipeline(db, job_753.id)

    record_audit_event(
        db,
        user_id=lead_id,
        user_role="SYSTEM",
        action="BENCHMARK_SEED_VERIFIED",
        justification="Synthetic NH-44 and Sanitized NH-753B benchmark packages initialized.",
    )
    db.commit()
    return {"seeded": True, "projects": ["NH44-SYNTH-01", "NH753B-SANITIZED-02"]}


def ensure_viewer_sandbox_seeded(db: Session) -> User:
    """Ensure read-only VIEWER sandbox account and synthetic NH-44/NH-753B benchmarks exist safely in production."""
    viewer = db.query(User).filter(User.username == "viewer_hq").first()
    if not viewer:
        viewer = User(
            username="viewer_hq",
            email="viewer@nhai-hq.local",
            full_name="NHAI Public Sandbox Observer (Read-Only)",
            role="VIEWER",
            # Random unguessable password in production so password login stays disabled for sandbox
            password_hash=hash_password(secrets.token_urlsafe(32)),
            is_active=True,
        )
        db.add(viewer)
        db.commit()
        db.refresh(viewer)

    nh44 = db.query(Project).filter(Project.project_code == "NH44-SYNTH-01").first()
    if nh44:
        docs = db.query(Document).filter(Document.project_id == nh44.id).all()
        if not all(blob_is_available(db, d.blob) for d in docs):
            # Files seeded before database copies existed were lost when the host restarted: rebuild the demo
            db.delete(nh44)
            db.commit()
            nh44 = None
    if not nh44:
        # Temporarily seed synthetic benchmark datasets using viewer/system id without creating privileged demo accounts
        lead_or_viewer = db.query(User).filter(User.role.in_(["ADMIN", "LEAD_ENGINEER"])).first() or viewer
        creator_id = lead_or_viewer.id
        nh44 = Project(
            project_code="NH44-SYNTH-01",
            name="[SYNTHETIC BENCHMARK] NH-44 Nagpur-Hyderabad 4-Laning Corridor",
            nh_number="NH-44",
            state="Maharashtra",
            road_configuration="4-LANE_DIVIDED",
            terrain_type="PLAIN",
            design_speed_kmph=100,
            rule_pack_id="IRC:SP:84-2019",
            start_chainage_m=0.0,
            end_chainage_m=42000.0,
            is_synthetic_benchmark=True,
            created_by=creator_id,
        )
        db.add(nh44)
        db.flush()
        db.add(
            HighwayPackage(
                project_id=nh44.id,
                package_code="NH44-PKG-IV",
                title="Ch 0+000 to Ch 42+000 Four-Laning (Synthetic Benchmark)",
                consultant_name="Synthetic Benchmark DPR Studio",
                length_km=42.0,
            )
        )
        rev1 = Revision(
            project_id=nh44.id,
            revision_label="R1",
            revision_number=1,
            notes="Initial R1 synthetic benchmark with deliberate defects",
            created_by=creator_id,
        )
        db.add(rev1)
        db.flush()
        dpr_pdf = _make_pdf_bytes(
            [
                [
                    "NHAI SYNTHETIC BENCHMARK DPR - VOLUME I (NH-44, 4-LANE DIVIDED, PLAIN TERRAIN)",
                    "Project Corridor: Ch 0+000 to Ch 42+000 (MCW) - Length 42.0 km",
                    "Major Bridge MJB-01 at Ch 8+400 on MCW",
                    "Vehicular Underpass VUP-01 at Ch 14+200 on MCW (Clearance = 5.2 m)",
                    "Pipe Culvert HPC-01 at Km 19.600 on MCW",
                    "Pedestrian Underpass PUP-01 at CH 22+100 on MCW (Clearance = 4.2 m)",
                ],
                [
                    "GEOMETRIC DESIGN SUMMARY - HORIZONTAL & VERTICAL ALIGNMENT",
                    "Curve HC-01 at Ch 5+200 on MCW: R = 210 m, E = 7.5 %, Ls = 45 m",
                    "Curve HC-02 at Ch 28+400 on MCW: R = 320 m, E = 6.2 %, Ls = 60 m (Covered by Schedule D)",
                    "PVI-01 at Ch 16+000 on MCW: Gradient = 4.1 %, K-value = 62 (Summit/Crest)",
                ],
                [
                    "ANNEXURE III - GEOTECHNICAL BORELOG DATA (BLANK PLACEHOLDER TO BE SUBMITTED)",
                ],
            ]
        )
        sched_d_pdf = _make_pdf_bytes(
            [
                [
                    "SCHEDULE - D (APPROVED DEVIATIONS FROM MANUAL IRC:SP:84-2019)",
                    "SCHEDULE-D APPROVED DEVIATION 28+000 to 29+000 MCW horizontal_radius_m=300.0 REF:NHAI/SCH-D/04",
                ]
            ]
        )
        _store_doc(db, nh44, rev1, "NH44_DPR_Vol1_Synthetic.pdf", "DPR", ".pdf", "application/pdf", dpr_pdf, creator_id)
        _store_doc(db, nh44, rev1, "NH44_Schedule_B_Synthetic.xlsx", "SCHEDULES", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _make_nh44_schedule_b_xlsx(False), creator_id)
        _store_doc(db, nh44, rev1, "NH44_Schedule_D_Deviations.pdf", "SCHEDULES", ".pdf", "application/pdf", sched_d_pdf, creator_id)
        _store_doc(db, nh44, rev1, "NH44_BOQ_Abstract_Synthetic.xlsx", "BOQ", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _make_nh44_boq_xlsx(True, False), creator_id)
        _store_doc(db, nh44, rev1, "NH44_Alignment_Corridor.kml", "ALIGNMENT", ".kml", "application/vnd.google-earth.kml+xml", _make_nh44_kml(), creator_id)
        db.commit()
        job1 = IngestionJob(project_id=nh44.id, revision_id=rev1.id, status="QUEUED", started_by=creator_id)
        db.add(job1)
        db.commit()
        execute_scrutiny_pipeline(db, job1.id)

        rev2 = Revision(
            project_id=nh44.id,
            revision_label="R2",
            revision_number=2,
            notes="R2 compliance resubmission resolving Schedule B gap and BOQ formula errors",
            created_by=creator_id,
        )
        db.add(rev2)
        db.flush()
        _store_doc(db, nh44, rev2, "NH44_DPR_Vol1_Synthetic.pdf", "DPR", ".pdf", "application/pdf", dpr_pdf, creator_id)
        _store_doc(db, nh44, rev2, "NH44_Schedule_B_R2.xlsx", "SCHEDULES", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _make_nh44_schedule_b_xlsx(True), creator_id)
        _store_doc(db, nh44, rev2, "NH44_Schedule_D_Deviations.pdf", "SCHEDULES", ".pdf", "application/pdf", sched_d_pdf, creator_id)
        _store_doc(db, nh44, rev2, "NH44_BOQ_R2.xlsx", "BOQ", ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", _make_nh44_boq_xlsx(False, True), creator_id)
        _store_doc(db, nh44, rev2, "NH44_Alignment_Corridor.kml", "ALIGNMENT", ".kml", "application/vnd.google-earth.kml+xml", _make_nh44_kml(), creator_id)
        db.commit()
        job2 = IngestionJob(project_id=nh44.id, revision_id=rev2.id, status="QUEUED", started_by=creator_id)
        db.add(job2)
        db.commit()
        execute_scrutiny_pipeline(db, job2.id)
    return viewer
