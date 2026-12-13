"""Report & Export Generator (PDF, Excel Workbook, CSV) with full checksums & Officer Review notice."""

import csv
from datetime import datetime, timezone
from decimal import Decimal
import io
from typing import Any, Dict, List

import openpyxl
from openpyxl.styles import Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.engine.gates import evaluate_gate_1
from app.engine.revision_diff import compare_revisions
from app.models.core import (
    AuditEvent,
    BOQItem,
    ChainageSegment,
    Document,
    Finding,
    Project,
    Revision,
)

OFFICIAL_DISCLAIMER = "Machine-Generated · For NHAI Officer Review (Not Official NHAI Certification)"


def _pdf_header_elements(title: str, project: Project, revision: Revision, documents: List[Document]):
    styles = getSampleStyleSheet()
    elements = [
        Paragraph(f"<b>NHAI DPR SENTINEL — {title}</b>", styles["Title"]),
        Paragraph(f"<font color='#B91C1C'><b>{OFFICIAL_DISCLAIMER}</b></font>", styles["Normal"]),
        Spacer(1, 8),
        Paragraph(
            f"<b>Project:</b> {project.project_code} — {project.name} ({project.nh_number}, {project.state})<br/>"
            f"<b>Configuration:</b> {project.road_configuration} | Terrain: {project.terrain_type} | "
            f"Design Speed: {project.design_speed_kmph} km/h | Rule Pack: {project.rule_pack_id}<br/>"
            f"<b>Revision:</b> {revision.revision_label} | Gate-1: {revision.gate1_status} | Gate-2: {revision.gate2_status} | "
            f"Generated: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
            styles["Normal"],
        ),
        Spacer(1, 10),
    ]
    if documents:
        doc_rows = [["Doc ID", "Filename", "Category", "Pages", "Status", "SHA-256 Fingerprint"]]
        for d in documents:
            doc_rows.append([d.id[:8], d.original_filename[:28], d.category, str(d.page_count), d.extraction_status, d.sha256[:20] + "..."])
        t = Table(doc_rows, repeatRows=1)
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F2942")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
                ]
            )
        )
        elements.append(t)
        elements.append(Spacer(1, 12))
    return elements


def generate_pdf_report(
    report_type: str,
    project: Project,
    revision: Revision,
    documents: List[Document],
    findings: List[Finding],
    audit_events: List[AuditEvent] | None = None,
) -> bytes:
    """Generate Executive Summary PDF or Detailed Findings Register PDF."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(A4), leftMargin=24, rightMargin=24, topMargin=24, bottomMargin=24)
    styles = getSampleStyleSheet()
    elements = _pdf_header_elements(report_type.replace("_", " ").title(), project, revision, documents)

    gate1 = evaluate_gate_1(findings)
    elements.append(
        Paragraph(
            f"<b>Gate-1 Submission Status:</b> {gate1['gate1_status']} "
            f"(Confirmed Blockers: {gate1['blocker_count']}, Potential: {gate1['potential_count']}, "
            f"Unable to Validate: {gate1['unable_to_validate_count']})",
            styles["Normal"],
        )
    )
    elements.append(Spacer(1, 8))

    if findings:
        rows = [["Code", "Severity", "Proof Class", "Title", "Source & Page", "Extracted vs Expected", "Rule / Clause", "Impact (INR)", "Decision"]]
        for f in findings:
            ev_str = "N/A"
            if f.evidences:
                ev0 = f.evidences[0]
                bbox_note = "bbox" if ev0.coordinates_available else "no-bbox"
                ev_str = f"Doc {ev0.document_id[:6]} p.{ev0.page_number} ({bbox_note})"
            rows.append(
                [
                    f.finding_code,
                    f.severity,
                    f.proof_class,
                    Paragraph(f.title[:80], styles["Normal"]),
                    ev_str,
                    Paragraph(f"Ext: {f.extracted_value[:45]}<br/>Exp: {f.expected_value[:45]}", styles["Normal"]),
                    Paragraph(f"{f.rule_id or f.verification_method[:28]}<br/>{f.clause_ref or ''}", styles["Normal"]),
                    f"{f.financial_impact_inr:,.2f}",
                    f.status,
                ]
            )
        ft = Table(rows, repeatRows=1, colWidths=[68, 52, 68, 130, 88, 125, 105, 62, 52])
        ft.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1D4ED8")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.grey),
                ]
            )
        )
        elements.append(ft)

    if audit_events:
        elements.append(Spacer(1, 14))
        elements.append(Paragraph("<b>Hash-Chained Audit Ledger</b>", styles["Heading3"]))
        a_rows = [["Seq", "Timestamp", "User Role", "Action", "Event Hash (SHA-256)", "Justification"]]
        for a in audit_events[-50:]:
            a_rows.append([str(a.sequence_no), a.created_at.strftime("%Y-%m-%d %H:%M"), a.user_role, a.action, a.event_hash[:18] + "...", a.justification[:60]])
        at = Table(a_rows, repeatRows=1)
        at.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F2942")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 7),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.grey),
                ]
            )
        )
        elements.append(at)

    doc.build(elements)
    return buf.getvalue()


def generate_excel_workbook(
    report_type: str,
    project: Project,
    revision: Revision,
    documents: List[Document],
    findings: List[Finding],
    boq_items: List[BOQItem],
    segments: List[ChainageSegment],
    audit_events: List[AuditEvent],
    compare_target_findings: List[Finding] | None = None,
) -> bytes:
    """Generate multi-tab Excel workbooks for Observation Register, BOQ Audit, Schedule B, IRC, Revision Diff, or Audit Trail."""
    wb = openpyxl.Workbook()
    header_fill = PatternFill("solid", fgColor="0F2942")
    header_font = Font(color="FFFFFF", bold=True, size=10)

    def style_header(ws, cols: List[str]):
        ws.append([OFFICIAL_DISCLAIMER])
        ws.append([f"Project: {project.project_code} | Revision: {revision.revision_label} | Generated: {datetime.now(timezone.utc).isoformat()}"])
        ws.append(cols)
        for cell in ws[3]:
            cell.fill = header_fill
            cell.font = header_font

    ws_f = wb.active
    ws_f.title = "Findings_Register"
    style_header(
        ws_f,
        [
            "Finding ID",
            "Category",
            "Severity",
            "Proof Class",
            "Gate-1 Blocker",
            "Title",
            "Description",
            "Source Document",
            "Doc SHA-256",
            "Page",
            "BBox",
            "Extracted Value",
            "Expected Value",
            "Rule / Clause",
            "Verification Method",
            "Financial Impact (INR)",
            "AI Assisted",
            "Officer Decision",
        ],
    )
    docs_map = {d.id: d for d in documents}
    for f in findings:
        ev0 = f.evidences[0] if f.evidences else None
        doc_name = docs_map[ev0.document_id].original_filename if ev0 and ev0.document_id in docs_map else "N/A"
        ws_f.append(
            [
                f.finding_code,
                f.category,
                f.severity,
                f.proof_class,
                str(f.gate_1_blocker),
                f.title,
                f.description,
                doc_name,
                ev0.document_sha256 if ev0 else "",
                ev0.page_number if ev0 else "",
                str(ev0.bbox) if ev0 and ev0.bbox else "Unavailable",
                f.extracted_value,
                f.expected_value,
                f"{f.rule_id or ''} {f.clause_ref or ''}".strip(),
                f.verification_method,
                float(f.financial_impact_inr),
                str(f.ai_assisted),
                f.status,
            ]
        )

    # BOQ Audit Sheet
    ws_b = wb.create_sheet("BOQ_Audit")
    style_header(
        ws_b,
        [
            "Item No",
            "Description",
            "Category",
            "Unit",
            "Lump Sum",
            "Stated Qty",
            "Stated Rate (INR)",
            "Stated Amount (INR)",
            "Verified Amount (INR)",
            "Arithmetic Variance",
            "SoR Code",
            "SoR Ref Rate",
            "Formula Error",
            "Duplicate Cluster",
            "MAD Z-Score",
            "Outlier Flag",
        ],
    )
    for b in boq_items:
        ws_b.append(
            [
                b.item_no,
                b.description,
                b.category,
                b.unit,
                str(b.is_lump_sum),
                float(b.stated_quantity),
                float(b.stated_rate),
                float(b.stated_amount),
                float(b.verified_amount),
                float(b.arithmetic_variance),
                b.sor_code or "",
                float(b.sor_reference_rate) if b.sor_reference_rate is not None else "",
                b.formula_error or "",
                b.duplicate_cluster_id or "",
                b.mad_z_score if b.mad_z_score is not None else "",
                str(b.is_statistical_outlier),
            ]
        )

    # Schedule B Sheet
    ws_s = wb.create_sheet("Schedule_B_Segments")
    style_header(ws_s, ["Source Type", "Track", "Start (m)", "End (m)", "Computed Length (m)", "Stated Length (m)", "TCS ID", "Page"])
    for s in segments:
        ws_s.append(
            [
                s.source_type,
                s.track,
                s.start_chainage_m,
                s.end_chainage_m,
                abs(s.end_chainage_m - s.start_chainage_m),
                s.stated_length_m if s.stated_length_m is not None else "",
                s.tcs_id or "",
                s.source_page,
            ]
        )

    # Document Manifest & Checksums
    ws_m = wb.create_sheet("Document_Manifest")
    style_header(ws_m, ["Doc ID", "Filename", "Category", "Pages", "Size Bytes", "Status", "SHA-256"])
    for d in documents:
        ws_m.append([d.id, d.original_filename, d.category, d.page_count, d.size_bytes, d.extraction_status, d.sha256])

    # Audit Trail Sheet
    ws_a = wb.create_sheet("Audit_Trail")
    style_header(ws_a, ["Seq", "Timestamp", "User ID", "Role", "Action", "Justification", "Previous Hash", "Event Hash"])
    for a in audit_events:
        ws_a.append([a.sequence_no, a.created_at.isoformat(), a.user_id or "", a.user_role, a.action, a.justification, a.previous_hash, a.event_hash])

    if compare_target_findings is not None:
        diff = compare_revisions(findings, compare_target_findings)
        ws_d = wb.create_sheet("Revision_Comparison")
        style_header(ws_d, ["Bucket", "Finding Code", "Title", "Severity", "Proof Class"])
        for bucket_name, key in [
            ("NEW", "new_findings"),
            ("RESOLVED", "resolved_findings"),
            ("MODIFIED", "modified_findings"),
            ("UNCHANGED", "unchanged_findings"),
            ("REQUIRES_RECONSIDERATION", "requires_reconsideration"),
        ]:
            for item in diff[key]:
                ws_d.append([bucket_name, item.get("finding_code", ""), item.get("title", ""), item.get("severity", ""), item.get("proof_class", "")])

    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def generate_findings_csv(documents: List[Document], findings: List[Finding]) -> bytes:
    """Export findings register as RFC-4180 CSV with full provenance."""
    docs_map = {d.id: d for d in documents}
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([OFFICIAL_DISCLAIMER])
    writer.writerow(
        [
            "finding_code",
            "severity",
            "proof_class",
            "category",
            "title",
            "description",
            "source_document",
            "document_sha256",
            "page_number",
            "bbox",
            "extracted_value",
            "expected_value",
            "rule_id",
            "clause_ref",
            "verification_method",
            "financial_impact_inr",
            "status",
        ]
    )
    for f in findings:
        ev0 = f.evidences[0] if f.evidences else None
        doc_name = docs_map[ev0.document_id].original_filename if ev0 and ev0.document_id in docs_map else "N/A"
        writer.writerow(
            [
                f.finding_code,
                f.severity,
                f.proof_class,
                f.category,
                f.title,
                f.description,
                doc_name,
                ev0.document_sha256 if ev0 else "",
                ev0.page_number if ev0 else "",
                str(ev0.bbox) if ev0 and ev0.bbox else "Unavailable",
                f.extracted_value,
                f.expected_value,
                f.rule_id or "",
                f.clause_ref or "",
                f.verification_method,
                f"{f.financial_impact_inr:.2f}",
                f.status,
            ]
        )
    return buf.getvalue().encode("utf-8")
