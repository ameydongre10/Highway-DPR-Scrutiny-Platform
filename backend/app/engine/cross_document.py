"""Cross-document checks: TCS schedules, structures matched by chainage, structure totals and cost summaries."""

import re
from collections import defaultdict
from decimal import Decimal
from itertools import combinations
from typing import Any, Dict, List

from app.engine.normalizer import format_meters_to_chainage as ch
from app.engine.verifiers import FindingCandidate, _ev_from_doc
from app.models.core import CanonicalEntity, ChainageSegment, Document

MATCH_WINDOW_M = 50.0
EXISTING_ROAD_RE = re.compile(r"schedule[\s_\-]*a(?![a-z])", re.IGNORECASE)
MIN_SCHEDULE_ROWS = 2
COUNTED_LISTS = ("VUP", "LVUP", "SVUP", "PUP", "FLYOVER")  # Bridges and culverts also have retained ones that are not listed


def _entity_evidence(ent: CanonicalEntity, docs: Dict[str, Document], role: str):
    return _ev_from_doc(docs[ent.source_document_id], ent.source_page, ent.source_bbox, role, (ent.attributes or {}).get("snippet", ent.raw_identifier))


def verify_tcs_between_schedules(segments: List[ChainageSegment], docs: Dict[str, Document]) -> List[FindingCandidate]:
    """Compare the cross-section type stated for every metre by each pair of TCS schedules."""
    by_doc: Dict[str, List[ChainageSegment]] = defaultdict(list)
    for s in segments:
        if s.tcs_id and s.track == "MCW" and s.end_chainage_m > s.start_chainage_m:
            by_doc[s.source_document_id].append(s)
    findings: List[FindingCandidate] = []
    lists = sorted((d for d in by_doc.items() if len(d[1]) >= MIN_SCHEDULE_ROWS), key=lambda d: docs[d[0]].original_filename)
    for (doc_a, segs_a), (doc_b, segs_b) in combinations(lists, 2):
        cuts = sorted({p for s in (*segs_a, *segs_b) for p in (s.start_chainage_m, s.end_chainage_m)})
        runs: List[List[Any]] = []
        for start, end in zip(cuts, cuts[1:]):
            mid = (start + end) / 2
            a = next((s for s in segs_a if s.start_chainage_m <= mid < s.end_chainage_m), None)
            b = next((s for s in segs_b if s.start_chainage_m <= mid < s.end_chainage_m), None)
            ids = (a.tcs_id if a else "not listed", b.tcs_id if b else "not listed")
            if ids[0] == ids[1] or end - start < 1.0:
                continue
            if runs and runs[-1][1] == start and runs[-1][2] == ids:
                runs[-1][1] = end
            else:
                runs.append([start, end, ids, a, b])
        name_a, name_b = docs[doc_a].original_filename, docs[doc_b].original_filename
        for start, end, (id_a, id_b), a, b in runs:
            findings.append(FindingCandidate(
                category="TCS_MISMATCH", severity="MAJOR", proof_class="CONFIRMED", gate_1_blocker=False,
                title=f"TCS Differs from {ch(start)} to {ch(end)}: {id_a} vs {id_b}",
                description=f"Between {ch(start)} and {ch(end)} ({end - start:.0f} m), '{name_a}' gives {id_a} but '{name_b}' gives {id_b}.",
                verification_method="Metre-by-Metre TCS Schedule Comparison",
                extracted_value=f"{name_b}: {id_b}", expected_value=f"{name_a}: {id_a}", track="MCW", chainage_m=start,
                evidences=[_ev_from_doc(docs[s.source_document_id], s.source_page, s.source_bbox, role, f"{ch(s.start_chainage_m)} to {ch(s.end_chainage_m)}: {s.tcs_id}")
                           for s, role in ((a, "PRIMARY"), (b, "COMPARISON")) if s],
            ))
    return findings


def verify_structures_by_chainage(entities: List[CanonicalEntity], docs: Dict[str, Document]) -> List[FindingCandidate]:
    """Match structures of the same type between the Schedule and every other document that lists them."""
    lists: Dict[str, Dict[str, List[CanonicalEntity]]] = defaultdict(lambda: defaultdict(list))
    for e in entities:
        kind = (e.attributes or {}).get("structure_type")
        # Schedule A describes the existing road, so its structures are not comparable with proposed ones
        if kind and e.chainage_m is not None and not EXISTING_ROAD_RE.search(docs[e.source_document_id].original_filename):
            bucket = lists[kind][e.source_document_id]
            if not any(abs(x.chainage_m - e.chainage_m) < 1.0 for x in bucket):  # repeated on overlapping sheets
                bucket.append(e)

    findings: List[FindingCandidate] = []

    def add(kind: str, what: str, severity: str, text: str, extracted: str, expected: str, *evs: CanonicalEntity):
        findings.append(FindingCandidate(
            category="STRUCTURE_MISMATCH", severity=severity, proof_class="CONFIRMED", gate_1_blocker=False,
            title=f"{kind} at {ch(evs[0].chainage_m)}: {what}", description=text,
            verification_method="Structure List Comparison by Chainage", extracted_value=extracted, expected_value=expected,
            track=evs[0].track, chainage_m=evs[0].chainage_m,
            evidences=[_entity_evidence(e, docs, r) for e, r in zip(evs, ("PRIMARY", "COMPARISON"))],
        ))

    for kind, by_doc in sorted(lists.items()):
        base_id = next((d for d in sorted(by_doc, key=lambda d: -len(by_doc[d])) if docs[d].category == "SCHEDULES"), None)
        if base_id is None:
            continue
        base_name = docs[base_id].original_filename
        for other_id in (d for d in by_doc if d != base_id):
            other_name = docs[other_id].original_filename
            free = list(by_doc[other_id])
            unmatched: List[CanonicalEntity] = []
            for s in sorted(by_doc[base_id], key=lambda e: e.chainage_m):
                o = min(free, key=lambda e: abs(e.chainage_m - s.chainage_m), default=None)
                if o is None or abs(o.chainage_m - s.chainage_m) > MATCH_WINDOW_M:
                    unmatched.append(s)
                    continue
                free.remove(o)
                drift = abs(o.chainage_m - s.chainage_m)
                if drift >= 1.0:
                    add(kind, f"Chainage Differs by {drift:.0f} m", "MAJOR" if drift > 25 else "MINOR",
                        f"{kind} is at {ch(s.chainage_m)} in '{base_name}' but at {ch(o.chainage_m)} in '{other_name}'.",
                        f"{other_name}: {ch(o.chainage_m)}", f"{base_name}: {ch(s.chainage_m)}", s, o)
                sa, oa = s.attributes or {}, o.attributes or {}
                if sa.get("span") and oa.get("span") and sa["span"] != oa["span"]:
                    add(kind, f"Span Differs ({sa['span']} vs {oa['span']})", "MAJOR",
                        f"Span is {sa['span']} in '{base_name}' but {oa['span']} in '{other_name}'.",
                        f"{other_name}: {oa['span']}", f"{base_name}: {sa['span']}", s, o)
                if "skew_deg" in sa and "skew_deg" in oa and sa["skew_deg"] != oa["skew_deg"]:
                    shown = [f"{v:g}°" if v else "none" for v in (sa["skew_deg"], oa["skew_deg"])]
                    add(kind, f"Skew Differs ({shown[0]} vs {shown[1]})", "MINOR",
                        f"Skew angle is {shown[0]} in '{base_name}' but {shown[1]} in '{other_name}'.",
                        f"{other_name}: {shown[1]}", f"{base_name}: {shown[0]}", s, o)
            # Drawings label only some structures, so absence there proves nothing
            if docs[other_id].category in ("DRAWINGS", "CAD"):
                continue
            for s in unmatched:
                add(kind, f"Missing from {other_name}", "MAJOR", f"{kind} at {ch(s.chainage_m)} is listed in '{base_name}' but not in '{other_name}'.",
                    f"{other_name}: not listed", f"{base_name}: {ch(s.chainage_m)}", s)
            for o in free:
                add(kind, f"Missing from {base_name}", "MAJOR", f"{kind} at {ch(o.chainage_m)} is listed in '{other_name}' but not in '{base_name}'.",
                    f"{base_name}: not listed", f"{other_name}: {ch(o.chainage_m)}", o)
    return findings


def verify_structure_totals(entities: List[CanonicalEntity], docs: Dict[str, Document]) -> List[FindingCandidate]:
    """Compare stated structure totals with each other and with the number listed in the Schedule."""
    stated: Dict[str, List[CanonicalEntity]] = defaultdict(list)
    listed: Dict[str, Dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for e in entities:
        if e.entity_type == "STRUCTURE_COUNT":
            stated[e.canonical_id].append(e)
        elif (e.attributes or {}).get("structure_type") in COUNTED_LISTS and docs[e.source_document_id].category == "SCHEDULES":
            listed[e.attributes["structure_type"]][e.source_document_id].add(round(e.chainage_m))
    findings: List[FindingCandidate] = []
    for kind, rows in sorted(stated.items()):
        rows.sort(key=lambda e: (docs[e.source_document_id].original_filename, e.source_page or 0))
        lists = [(docs[d].original_filename, len(v)) for d, v in listed.get(kind, {}).items()]
        counts = {int(e.attributes["structure_count"]) for e in rows} | {n for _, n in lists}
        if len(counts) < 2:
            continue
        shown = " vs ".join(f"{e.attributes['structure_count']} ({docs[e.source_document_id].original_filename} p.{e.source_page})" for e in rows)
        shown += "".join(f", {n} listed ({name})" for name, n in lists)
        findings.append(FindingCandidate(
            category="QUANTITY_MISMATCH", severity="MAJOR", proof_class="CONFIRMED", gate_1_blocker=False,
            title=f"{kind} Count Differs: {shown}"[:255], description=f"The number of proposed {kind} structures is not consistent: {shown}. Retained structures are excluded.",
            verification_method="Structure Total Comparison", extracted_value=shown[:250], expected_value="The same total in every document",
            evidences=[_entity_evidence(e, docs, "PRIMARY" if i == 0 else "COMPARISON") for i, e in enumerate(rows)],
        ))
    return findings


def _inr(value: float) -> str:
    digits = str(int(round(value)))
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join([*groups, tail])


def verify_cost_summaries(entities: List[CanonicalEntity], docs: Dict[str, Document]) -> List[FindingCandidate]:
    """Compare each sub-estimate amount in the report with the cost estimate workbook."""
    rows: Dict[str, Dict[str, List[CanonicalEntity]]] = defaultdict(lambda: defaultdict(list))
    for e in entities:
        if e.entity_type == "COST_SUMMARY":
            rows[e.canonical_id]["BOQ" if docs[e.source_document_id].category == "BOQ" else "REPORT"].append(e)
    findings: List[FindingCandidate] = []
    for key, sides in sorted(rows.items()):
        for r in sides["REPORT"]:
            if not sides["BOQ"]:
                continue
            b = min(sides["BOQ"], key=lambda e: abs(e.attributes["amount_inr"] - r.attributes["amount_inr"]))
            diff = abs(b.attributes["amount_inr"] - r.attributes["amount_inr"])
            if diff <= 10:  # rounding to whole rupees
                continue
            names = docs[r.source_document_id].original_filename, docs[b.source_document_id].original_filename
            findings.append(FindingCandidate(
                category="COST_MISMATCH", severity="MAJOR", proof_class="CONFIRMED", gate_1_blocker=False,
                title=f"{key} Differs by {_inr(diff)} Between {names[0]} and {names[1]}"[:255],
                description=f"{r.attributes.get('label', key)}: the report states {_inr(r.attributes['amount_inr'])}, the estimate gives {_inr(b.attributes['amount_inr'])}.",
                verification_method="Cost Summary Comparison", extracted_value=f"{names[0]}: {_inr(r.attributes['amount_inr'])}",
                expected_value=f"{names[1]}: {_inr(b.attributes['amount_inr'])}", financial_impact_inr=Decimal(str(round(diff, 2))),
                evidences=[_entity_evidence(r, docs, "PRIMARY"), _entity_evidence(b, docs, "COMPARISON")],
            ))
    return findings


SUGGESTED_ACTIONS = {
    "TCS_MISMATCH": "Confirm the intended cross-section for this stretch and correct whichever schedule is wrong.",
    "STRUCTURE_MISMATCH": "Check the General Arrangement Drawing, then make the schedule, report and drawings agree.",
    "QUANTITY_MISMATCH": "Recount the structures against Schedule B and correct the summary tables.",
    "COST_MISMATCH": "Update the report from the latest estimate, or explain the difference.",
    "RATE_INCONSISTENCY": "Confirm from the rate analysis whether one rate should apply, and correct the other abstract.",
    "CORRIDOR_RECONCILIATION": "Reconcile the chainage and structure details across the DPR, Schedule B and alignment.",
    "SCHEDULE_B_AUDIT": "Correct the chainage limits, lengths or TCS reference in the schedule.",
    "GEOMETRY_COMPLIANCE": "Revise the design to meet the cited limit, or list the location as an approved deviation with justification.",
    "SCHEDULE_D_EXCEPTION": "Verify that the cited deviation is approved and covers this location.",
    "FORMULA_CORRUPTION": "Repair the broken formula links and reissue the workbook.",
    "BOQ_ARITHMETIC": "Correct the quantity, rate or amount and update the totals.",
    "DUPLICATE_BILLING": "Confirm that the two items cover different work, or remove one.",
    "SOR_RATE_VARIANCE": "Justify the rate with a rate analysis or the applicable Schedule of Rates.",
    "STATISTICAL_OUTLIER": "Check the rate against its rate analysis.",
    "MISSING_DOCUMENT": "Upload the missing document.",
    "EXTRACTION_COVERAGE": "Review the listed pages manually, or upload a machine-readable copy.",
    "DOCUMENT_QUALITY": "Provide a complete, readable copy of this page or file.",
    "VISION_OBSERVATION": "Verify this page manually.",
}


def verify_cross_document(entities, segments, docs) -> List[FindingCandidate]:
    return [
        *verify_tcs_between_schedules([s for s in segments if s.source_type == "SCHEDULE_B"], docs),
        *verify_structures_by_chainage(entities, docs),
        *verify_structure_totals(entities, docs),
        *verify_cost_summaries(entities, docs),
    ]
