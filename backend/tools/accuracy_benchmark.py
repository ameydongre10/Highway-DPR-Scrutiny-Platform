"""Measure detection accuracy on generated DPR packages with planted errors.

Every package is written as real PDF and Excel files and goes through the full pipeline
(file reading, rules, cross-document checks). All values are invented.

    python tools/accuracy_benchmark.py [packages] [clean packages] [seed]
"""

import io
import json
import os
import random
import sys
import tempfile
from collections import Counter
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
WORK = Path(tempfile.mkdtemp(prefix="dpr_benchmark_"))
os.environ.update(
    APP_ENV="test", DATABASE_URL=f"sqlite:///{(WORK / 'b.db').as_posix()}", LOCAL_STORAGE_DIR=str(WORK / "blobs"),
    RULES_DIR=str(BACKEND.parent / "rules"), JWT_SECRET_KEY="benchmark-only-" + "x" * 40, DB_FILE_COPY_MAX_MB="0",
)
sys.path.insert(0, str(BACKEND))

import openpyxl  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import getSampleStyleSheet  # noqa: E402
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: E402

import app.models  # noqa: E402,F401
from app.benchmarks.seed import _store_doc  # noqa: E402
from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.engine.pipeline import execute_scrutiny_pipeline  # noqa: E402
from app.models.core import Finding, IngestionJob, Project, Revision  # noqa: E402

TRANSITION_100 = [(360, 130), (400, 115), (500, 95), (600, 80), (700, 70), (800, 60), (900, 55), (1000, 50), (1200, 40), (1500, 35), (1800, 30)]
TYPES = {"VUP": ("Vehicle Underpasses (VUP)", "1 x 20", 5.5), "LVUP": ("Light Vehicle Underpasses (LVUP)", "1 x 12", 4.0),
         "PUP": ("Cattle/ Pedestrian Underpasses (PUP)", "1 x 7", 3.0)}


def ch(m):
    return f"{int(m // 1000)}+{int(m % 1000):03d}"


def pdf(blocks):
    styles, flow = getSampleStyleSheet(), []
    for title, rows in blocks:
        flow += [Paragraph(title, styles["Heading3"]), Spacer(1, 6),
                 Table(rows, repeatRows=0, style=TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.black), ("FONTSIZE", (0, 0), (-1, -1), 8)])), Spacer(1, 14)]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=A4).build(flow)
    return buf.getvalue()


def xlsx(sheets, percent=()):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
        if name in percent:
            for row in ws.iter_rows(min_row=2, min_col=3, max_col=5):
                for c in row:
                    c.number_format = "0.00%"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build(rng, rate):
    """Return (files, planted). planted: list of (error type, test that recognises its findings)."""
    planted = []

    def plant(kind, test):
        planted.append((kind, test))

    def yes():
        return rng.random() < rate

    def has(category, *words):
        return lambda f: f.category == category and all(w in f.title for w in words)

    # --- TCS schedules
    start = rng.randrange(20, 90) * 1000
    cuts = [start]
    for _ in range(rng.randrange(14, 26)):
        cuts.append(cuts[-1] + rng.randrange(10, 180) * 10)
    tcs_b = [[a, b, b - a, f"TCS-{rng.choice(['1', '2', '5', '7A', '8B', '10', '12'])}"] for a, b in zip(cuts, cuts[1:])]
    tcs_t = [list(r) for r in tcs_b]
    slots = rng.sample(range(1, len(tcs_b) - 1), 3)
    if yes():
        r = tcs_t[slots[0]]
        r[3] = "TCS-13B"
        plant("TCS differs between schedules", has("TCS_MISMATCH", f"from {ch(r[0])}"))
    if yes():
        r = tcs_b[slots[1]]
        old = r[0]
        r[0] += 10 * rng.randrange(1, max(2, r[2] // 20))
        r[2] = r[1] - r[0]
        plant("Gap in Schedule B", lambda f, o=old: (f.category == "SCHEDULE_B_AUDIT" and "Gap" in f.title and abs(f.chainage_m - o) < 1)
              or (f.category == "TCS_MISMATCH" and abs(f.chainage_m - o) < 1))
    if yes():
        r = tcs_b[slots[2]]
        r[2] += rng.choice([-1, 1]) * rng.randrange(5, 90)
        plant("Wrong length in Schedule B", lambda f, o=r[0]: f.category == "SCHEDULE_B_AUDIT" and "Length" in f.title and abs(f.chainage_m - o) < 1)

    # --- Structures
    schedule, report, counts = {}, {}, {}
    for kind, (_, span, clearance) in TYPES.items():
        spots = sorted(rng.sample(range(start // 100, cuts[-1] // 100, 4), rng.randrange(5, 10)))
        schedule[kind] = [[s * 100 + rng.choice([0, 5, 20, 35]), span, clearance, rng.choice(["-", "-", "-", "12o", "20o"])] for s in spots]
        report[kind] = [list(r) for r in schedule[kind]]
        counts[kind] = len(spots)
        picks = rng.sample(range(len(spots)), 4)
        at = [f"{kind} at {ch(schedule[kind][i][0])}" for i in picks]
        if yes():
            report[kind][picks[0]][0] += rng.randrange(5, 45)
            plant("Structure chainage differs", has("STRUCTURE_MISMATCH", at[0], "Chainage"))
        if yes():
            report[kind][picks[1]][1] = "1 x 9"
            plant("Structure span differs", has("STRUCTURE_MISMATCH", at[1], "Span"))
        if yes():
            report[kind][picks[2]][3] = "35o"
            plant("Skew angle differs", has("STRUCTURE_MISMATCH", at[2], "Skew"))
        if yes():
            del report[kind][picks[3]]
            plant("Structure missing from report", has("STRUCTURE_MISMATCH", at[3], "Missing"))
        if yes():
            counts[kind] += rng.choice([-1, 1, 2])
            plant("Wrong structure total", has("QUANTITY_MISMATCH", f"{kind} Count"))
    if yes():
        r = schedule["VUP"][0]
        r[2] = 5.0
        plant("Underpass clearance too low", lambda f, o=r[0]: f.category == "GEOMETRY_COMPLIANCE" and "clearance" in f.title and abs(f.chainage_m - o) < 1)

    # --- Cost
    names = ["Road Work", "Service Roads", "Drain", "Miscellaneous", "Traffic Signs", "Toe Wall"]
    costs = [rng.randrange(10**7, 9 * 10**8) for _ in names]
    stated = list(costs)
    if yes():
        i = rng.randrange(len(names))
        stated[i] += rng.choice([-1, 1]) * rng.randrange(1000, 5 * 10**6)
        plant("Cost differs between report and estimate", has("COST_MISMATCH", f"SUB-ESTIMATE {i + 1} "))
    works = ["Clearing and grubbing road land including uprooting", "Excavation in soil using hydraulic excavator", "Construction of embankment with borrow material",
             "Granular sub-base grading one", "Wet mix macadam laying with paver", "Dense bituminous macadam grading two", "Bituminous concrete grading two", "Kerb casting with machine"]
    boq = [[i + 1, q := rng.randrange(100, 90000), "Cum", w, p := round(rng.uniform(40, 9000), 2), "Cum", round(q * p, 2)] for i, w in enumerate(works)]
    bad = rng.sample(range(len(boq)), 2)
    if yes():
        boq[bad[0]][6] = round(boq[bad[0]][6] * rng.uniform(1.02, 1.4), 2)
        plant("BOQ amount is not quantity x rate", has("BOQ_ARITHMETIC", f"Item {bad[0] + 1}"))
    if yes():
        boq[bad[1]][6] = "#REF!"
        plant("Broken Excel formula", lambda f: f.category == "FORMULA_CORRUPTION")

    # --- Alignment
    curves, station = [], start
    for _ in range(24):
        radius = rng.choice([400, 450, 600, 850, 1200, 1500])
        need = next(length for upper, length in TRANSITION_100 if radius <= upper)
        curves.append([station, radius, need + rng.choice([0, 5, 20]), rng.choice([5, 7]) if radius <= 400 else rng.choice([3.5, 4.4, 5])])
        station += rng.randrange(700, 1500)
    picks = rng.sample(range(24), 4)

    def geometry(m, word):
        return lambda f: f.category == "GEOMETRY_COMPLIANCE" and word in f.title and abs(f.chainage_m - m) < 1

    if yes():
        c = curves[picks[0]]
        c[1], c[2], c[3] = rng.randrange(150, 249), 130, 7
        plant("Radius below absolute minimum", geometry(c[0], "radius"))
    if yes():
        c = curves[picks[1]]
        c[1], c[2], c[3] = rng.randrange(255, 395), 130, 7
        plant("Radius below desirable minimum", geometry(c[0], "radius"))
    if yes():
        c = curves[picks[2]]
        c[2] = 25
        plant("Transition too short", geometry(c[0], "transition"))
    if yes():
        c = curves[picks[3]]
        c[1], c[2], c[3] = 600, 85, 6.5
        plant("Superelevation too high", geometry(c[0], "superelevation"))
    pvis = [[start + i * 900, round(rng.uniform(0.2, 2.4), 2), ("Crest", "Sag")[i % 2], rng.randrange(80, 250)] for i in range(20)]
    picks = rng.sample(range(20), 2)
    if yes():
        pvis[picks[0]][1] = round(rng.uniform(3.4, 5), 2)
        plant("Gradient above limiting value", geometry(pvis[picks[0]][0], "gradient"))
    if yes():
        pvis[picks[1]][3] = rng.randrange(15, 40)
        plant("Vertical curve K too low", geometry(pvis[picks[1]][0], "k_value"))

    # --- Files
    if rng.random() < 0.5:
        head = [["Sr. No.", "From", "To", "Length (m)", "TCS No."]]
    else:
        head = [["Sr.", "Chainage (km)", "", "Length", "TCS"], ["No.", "From", "To", "(m)", "No."]]

    def tcs_rows(rows):
        return head + [[str(i + 1), ch(a), ch(b), str(n), t] for i, (a, b, n, t) in enumerate(rows)]

    sched_head = [["Sr. No.", "Design Chainage (Km)", "Clear Span Arrangement (m)", "Minimum Vertical Clearance (m)", "Skew Angle (Degree)"]]
    rep_head = [["Sr. No.", "Design Ch.", "Prop. Span Arrangement", "Skew"]]
    summary = [["Sr. No.", "Structure", "Retain", "New Construction", "Total"]] + [
        [str(i + 1), n, "-", f"{counts[k]:02d} Nos.", f"{counts[k]:02d} Nos."]
        for i, (k, n) in enumerate((("VUP", "Vehicular Underpass"), ("LVUP", "Light Vehicular Underpass"), ("PUP", "Pedestrian Underpass")))]
    files = [
        ("SCHEDULES", "Schedule_B.pdf", pdf([("Appendix B-1: TCS", tcs_rows(tcs_b))] + [
            (TYPES[k][0], sched_head + [[str(i + 1), ch(r[0]), r[1], str(r[2]), r[3]] for i, r in enumerate(v)]) for k, v in schedule.items()])),
        ("SCHEDULES", "TCS_Schedule.pdf", pdf([("TCS Schedule", tcs_rows(tcs_t))])),
        ("DPR", "Main_Report.pdf", pdf([("Summary of Structures", summary)] + [
            (f"Proposed {TYPES[k][0]}", rep_head + [[f"{i + 1}.", ch(r[0]), r[1], r[3]] for i, r in enumerate(v)]) for k, v in report.items()] + [
            ("Summary of Cost", [["Sr. No.", "Description", "Amount (Rs.)"]] + [[str(i + 1), f"Sub Estimate No. {i + 1} : {n}", f"Rs. {c:,}"] for i, (n, c) in enumerate(zip(names, stated))])])),
        ("BOQ", "Estimate.xlsx", xlsx({
            "RECAP": [["RECAPITULATION"], ["Sr. No.", "Description", "Amount (Rs.)"]] + [[i + 1, f"Sub Estimate No. {i + 1} : {n}", c] for i, (n, c) in enumerate(zip(names, costs))],
            "Abs-Road": [["Sr. No.", "Quantity", "Unit", "Description of Items", "Rate", "Per", "Amount"]] + boq})),
        ("ALIGNMENT", "Curve_Report.xlsx", xlsx({
            "HCR": [["Sr. No.", "Radius", "Transition Length", "Start Station", "Design Speed", "Super Elevation", "Type"]] + [
                [i + 1, f"{c[1]}.000m", f"{c[2]}.000m", f"{ch(c[0])}.00m", "100 km/h", c[3], "Curve"] for i, c in enumerate(curves)],
            "VCR": [["Sr. No.", "PVI Station", "Grade In", "Grade Out", "A (Grade Change)", "Profile Curve Type", "K Value", "Design Speed"]] + [
                [i + 1, f"{ch(p[0])}.00m", 0.001, p[1] / 100, 0.01, p[2], p[3], "100 km/h"] for i, p in enumerate(pvis)]}, percent=("VCR",))),
    ]
    return files, planted


def scrutinize(db, number, files):
    project = Project(project_code=f"BENCH-{number}", name="Benchmark", nh_number="NH-0", state="Test", road_configuration="4-LANE_DIVIDED",
                      terrain_type="PLAIN", design_speed_kmph=100, rule_pack_id="IRC:SP:84-2019", start_chainage_m=0, end_chainage_m=1)
    db.add(project)
    db.flush()
    revision = Revision(project_id=project.id, revision_label="R1", revision_number=1)
    db.add(revision)
    db.flush()
    for category, name, data in files:
        _store_doc(db, project, revision, name, category, Path(name).suffix, "application/octet-stream", data, None)
    job = IngestionJob(project_id=project.id, revision_id=revision.id)
    db.add(job)
    db.commit()
    execute_scrutiny_pipeline(db, job.id)
    return db.query(Finding).filter(Finding.revision_id == revision.id).all()


def main(packages=40, clean=10, seed=2026):
    Base.metadata.create_all(engine)
    db, rng = SessionLocal(), random.Random(seed)
    total, found, extra, findings = Counter(), Counter(), Counter(), 0
    for n in range(packages + clean):
        files, planted = build(rng, 0.5 if n < packages else 0.0)
        results = scrutinize(db, n, files)
        findings += len(results)
        for kind, test in planted:
            total[kind] += 1
            if any(test(f) for f in results):
                found[kind] += 1
            else:
                print(f"MISSED in package {n}: {kind}")
        for f in results:
            if not any(test(f) for _, test in planted):
                extra[f.category] += 1
                print(f"UNEXPECTED in package {n}: {f.proof_class} {f.title} | {f.extracted_value} | {f.expected_value}")
    wrong = sum(extra.values())
    summary = {
        "packages_with_errors": packages, "clean_packages": clean, "seed": seed, "errors_planted": sum(total.values()), "errors_found": sum(found.values()),
        "findings": findings, "unexpected_findings": wrong, "by_type": {k: [found[k], total[k]] for k in sorted(total)}, "unexpected_by_category": dict(extra),
    }
    print(json.dumps(summary, indent=1))
    return summary


if __name__ == "__main__":
    main(*(int(a) for a in sys.argv[1:]))
