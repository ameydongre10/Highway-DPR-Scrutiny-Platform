"""Stage 4: Isolated bounded vision & quality-gate observation helper.

Strictly follows neuro-symbolic boundaries:
- Never modifies verified numeric results.
- Never generates statutory compliance decisions.
- All AI-assisted findings are tagged ai_assisted=True, ai_tainted=True, and capped at POTENTIAL.
- Operates cleanly offline when VISION_ASSIST_ENABLED=False.
"""

from typing import Dict, List
from app.core.config import get_settings
from app.engine.verifiers import EvidenceSpec, FindingCandidate
from app.models.core import Document, DocumentPage

settings = get_settings()


def _coverage_finding(doc: Document, page: int, *, title: str, description: str, extracted: str, severity: str = "MAJOR") -> FindingCandidate:
    """Report content that was not checked, so that silence is never mistaken for compliance."""
    return FindingCandidate(
        category="EXTRACTION_COVERAGE",
        severity=severity,
        proof_class="UNABLE_TO_VALIDATE",
        gate_1_blocker=False,
        title=title,
        description=description,
        verification_method="Stage-1 Extraction Coverage Check",
        extracted_value=extracted,
        expected_value="Machine-readable values for every technical table",
        evidences=[
            EvidenceSpec(
                document_id=doc.id,
                document_sha256=doc.sha256,
                page_number=page,
                bbox=None,
                comparison_role="PRIMARY",
                extracted_snippet=doc.original_filename,
            )
        ],
    )


def run_quality_and_vision_gate(
    documents: List[Document],
    pages_by_doc: Dict[str, List[DocumentPage]],
) -> List[FindingCandidate]:
    """Emit UNABLE_TO_VALIDATE findings for unreadable/empty/low-DPI docs and optional bounded AI notices."""
    findings: List[FindingCandidate] = []

    for doc in documents:
        # Unreadable or unsupported CAD (.dwg)
        if doc.extraction_status in ("FAILED", "PARTIAL"):
            findings.append(
                FindingCandidate(
                    category="DOCUMENT_QUALITY",
                    severity="MAJOR" if doc.extraction_status == "FAILED" else "ADVISORY",
                    proof_class="UNABLE_TO_VALIDATE",
                    gate_1_blocker=False,
                    title=f"Document Extraction {doc.extraction_status}: {doc.original_filename}",
                    description=doc.extraction_error or f"Document '{doc.original_filename}' could not be deterministically parsed.",
                    verification_method="Stage-1 Digital Quality Gate",
                    extracted_value=doc.extraction_status,
                    expected_value="Machine-readable structured document",
                    evidences=[
                        EvidenceSpec(
                            document_id=doc.id,
                            document_sha256=doc.sha256,
                            page_number=1,
                            bbox=None,
                            comparison_role="PRIMARY",
                            extracted_snippet=doc.extraction_error or doc.original_filename,
                        )
                    ],
                )
            )

        flags = doc.quality_flags or {}
        unread_pages = [i["page_number"] for i in flags.get("issues", []) if i["type"] == "UNREAD_TABLE"]
        for issue in flags.get("issues", []):
            if issue["type"] == "HIDDEN_SHEETS":
                count = len(issue["detail"].split(", "))
                findings.append(
                    _coverage_finding(
                        doc, 1, severity="ADVISORY",
                        title=f"{count} Hidden Sheet(s) Not Checked: {doc.original_filename}",
                        description=f"Hidden sheets were skipped because they usually hold superseded data: {issue['detail'][:600]}. Unhide any sheet that is part of the submission.",
                        extracted=f"{count} hidden sheet(s)",
                    )
                )
        if doc.extraction_status == "COMPLETED" and flags.get("checkable_records") == 0:
            findings.append(
                _coverage_finding(
                    doc, 1,
                    title=f"No Checkable Data Extracted: {doc.original_filename}",
                    description=(
                        f"The file was opened, but no {doc.category} values could be read from it, so none of its content was checked. "
                        "Upload a searchable PDF or the native Excel file, or review it manually."
                    ),
                    extracted="0 checkable records",
                )
            )
        elif unread_pages:
            listed = ", ".join(str(p) for p in unread_pages[:20]) + (" ..." if len(unread_pages) > 20 else "")
            findings.append(
                _coverage_finding(
                    doc, unread_pages[0],
                    title=f"Tables Not Checked on {len(unread_pages)} Page(s): {doc.original_filename}",
                    description=f"Technical tables on page(s) {listed} could not be read automatically and were not checked. Review them manually.",
                    extracted=f"{len(unread_pages)} page(s) with unread tables",
                )
            )

        for pg in pages_by_doc.get(doc.id, []):
            if pg.is_empty:
                findings.append(
                    FindingCandidate(
                        category="DOCUMENT_QUALITY",
                        severity="MAJOR",
                        proof_class="UNABLE_TO_VALIDATE",
                        gate_1_blocker=False,
                        title=f"Empty Page / Annexure Placeholder: {doc.original_filename} (p.{pg.page_number})",
                        description=f"Page {pg.page_number} of '{doc.original_filename}' contains insufficient engineering content ({pg.char_count} chars).",
                        verification_method="Stage-1 Page Completeness Check",
                        extracted_value=f"{pg.char_count} chars",
                        expected_value="Populated annexure / schedule content",
                        evidences=[
                            EvidenceSpec(
                                document_id=doc.id,
                                document_sha256=doc.sha256,
                                page_number=pg.page_number,
                                bbox=None,
                                comparison_role="PRIMARY",
                                extracted_snippet=pg.text_excerpt[:200] or "Empty page",
                            )
                        ],
                    )
                )
            if pg.is_scanned_low_dpi or pg.has_raster_table:
                if settings.VISION_ASSIST_ENABLED and settings.VISION_API_ENDPOINT:
                    # Bounded vision observation capped at POTENTIAL + ai_tainted=True
                    findings.append(
                        FindingCandidate(
                            category="VISION_OBSERVATION",
                            severity="ADVISORY",
                            proof_class="POTENTIAL",
                            gate_1_blocker=False,
                            title=f"AI-Assisted Visual Screening Required: {doc.original_filename} (p.{pg.page_number})",
                            description=(
                                f"Low-DPI / raster table detected on page {pg.page_number} "
                                f"(est. {pg.estimated_dpi or 'N/A'} DPI). Marked for manual engineering verification; OCR values are not deterministic facts."
                            ),
                            verification_method="Bounded Vision Assistance (Non-Authoritative)",
                            extracted_value=f"Raster / {pg.estimated_dpi or 'unknown'} DPI",
                            expected_value="Vector PDF >= 150 DPI or native Excel",
                            ai_assisted=True,
                            ai_tainted=True,
                            evidences=[
                                EvidenceSpec(
                                    document_id=doc.id,
                                    document_sha256=doc.sha256,
                                    page_number=pg.page_number,
                                    bbox=None,
                                    comparison_role="PRIMARY",
                                    extracted_snippet=pg.text_excerpt[:200] or "Raster region",
                                )
                            ],
                        )
                    )
                else:
                    findings.append(
                        FindingCandidate(
                            category="DOCUMENT_QUALITY",
                            severity="ADVISORY",
                            proof_class="UNABLE_TO_VALIDATE",
                            gate_1_blocker=False,
                            title=f"Low-DPI Scan / Flattened Raster Table: {doc.original_filename} (p.{pg.page_number})",
                            description=(
                                f"Page {pg.page_number} of '{doc.original_filename}' is a low-DPI scan or flattened raster table "
                                f"(est. {pg.estimated_dpi or 'N/A'} DPI). Deterministic text extraction unavailable; manual review required."
                            ),
                            verification_method="Stage-1 Raster & DPI Quality Gate",
                            extracted_value=f"DPI={pg.estimated_dpi or 'N/A'}, chars={pg.char_count}",
                            expected_value=">= 150 DPI vector/searchable PDF",
                            evidences=[
                                EvidenceSpec(
                                    document_id=doc.id,
                                    document_sha256=doc.sha256,
                                    page_number=pg.page_number,
                                    bbox=None,
                                    comparison_role="PRIMARY",
                                    extracted_snippet=pg.text_excerpt[:200] or "Low-DPI raster page",
                                )
                            ],
                        )
                    )

    return findings
