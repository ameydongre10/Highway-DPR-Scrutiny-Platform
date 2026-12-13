"""Stage 3: Deterministic verification modules (A: Reconciliation, B: Schedule B, C: Geometry, D: BOQ/Finance)."""

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
import hashlib
import json
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from app.core.config import get_settings
from app.engine.normalizer import format_meters_to_chainage
from app.engine.rules_loader import is_rule_applicable, load_rule_pack, resolve_threshold
from app.engine.schedule_d import check_with_schedule_d
from app.models.core import (
    BOQItem,
    CanonicalEntity,
    ChainageSegment,
    Document,
    Project,
    ScheduleDeviation,
)


ROUNDING_TOLERANCE = 0.002  # 0.2 %: values this close to a limit are software rounding, not a design choice


@dataclass
class EvidenceSpec:
    document_id: str
    document_sha256: str
    page_number: int
    bbox: Optional[Dict[str, float]]
    comparison_role: str  # PRIMARY or COMPARISON
    extracted_snippet: str


@dataclass
class FindingCandidate:
    category: str
    severity: str
    proof_class: str
    gate_1_blocker: bool
    title: str
    description: str
    verification_method: str
    extracted_value: str
    expected_value: str
    rule_id: Optional[str] = None
    rule_version: Optional[str] = None
    clause_ref: Optional[str] = None
    track: Optional[str] = None
    chainage_m: Optional[float] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    financial_impact_inr: Decimal = Decimal("0.00")
    ai_assisted: bool = False
    ai_tainted: bool = False
    schedule_d_suppressed: bool = False
    evidences: List[EvidenceSpec] = field(default_factory=list)

    def compute_fingerprint(self) -> str:
        payload = {
            "category": self.category,
            "title": self.title,
            "rule_id": self.rule_id,
            "track": self.track,
            "chainage_m": round(self.chainage_m, 2) if self.chainage_m is not None else None,
            "extracted": self.extracted_value,
            "expected": self.expected_value,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _ev_from_doc(doc: Document, page: Optional[int], bbox: Optional[Dict[str, float]], role: str, snippet: Optional[str]) -> EvidenceSpec:
    return EvidenceSpec(
        document_id=doc.id,
        document_sha256=doc.sha256,
        page_number=page or 1,
        bbox=bbox,
        comparison_role=role,
        extracted_snippet=(snippet or "")[:400],
    )


# ---------------------------------------------------------------------------
# MODULE A: THREE-WAY CORRIDOR RECONCILIATION (DPR vs SCHEDULE_B vs ALIGNMENT)
# ---------------------------------------------------------------------------
def verify_three_way_reconciliation(
    project: Project,
    entities: List[CanonicalEntity],
    segments: List[ChainageSegment],
    docs_by_id: Dict[str, Document],
) -> Tuple[List[FindingCandidate], List[Tuple[str, str, str, float]]]:
    """Cross-check DPR, Schedule B, and Alignment entities on isolated spatial tracks."""
    findings: List[FindingCandidate] = []
    entity_links: List[Tuple[str, str, str, float]] = []

    # 1. Start / End station span mismatch across sources per track
    by_source_track_segs: Dict[Tuple[str, str], List[ChainageSegment]] = defaultdict(list)
    for seg in segments:
        by_source_track_segs[(seg.source_type, seg.track)].append(seg)

    tracks_present = sorted({t for (_, t) in by_source_track_segs.keys()})
    for track in tracks_present:
        spans: Dict[str, Tuple[float, float, ChainageSegment]] = {}
        for src in ("DPR", "SCHEDULE_B", "ALIGNMENT"):
            s_list = by_source_track_segs.get((src, track), [])
            valid_s = [s for s in s_list if s.end_chainage_m > s.start_chainage_m]
            if valid_s:
                min_s = min(s.start_chainage_m for s in valid_s)
                max_e = max(s.end_chainage_m for s in valid_s)
                spans[src] = (min_s, max_e, valid_s[0])

        if len(spans) >= 2:
            src_keys = sorted(spans.keys())
            base_src = src_keys[0]
            base_s, base_e, base_seg = spans[base_src]
            for other_src in src_keys[1:]:
                o_s, o_e, o_seg = spans[other_src]
                if abs(base_s - o_s) > 50.0 or abs(base_e - o_e) > 50.0:
                    b_doc = docs_by_id[base_seg.source_document_id]
                    o_doc = docs_by_id[o_seg.source_document_id]
                    findings.append(
                        FindingCandidate(
                            category="CORRIDOR_RECONCILIATION",
                            severity="CRITICAL",
                            proof_class="CONFIRMED",
                            gate_1_blocker=True,
                            title=f"Corridor Start/End Station Mismatch on {track} ({base_src} vs {other_src})",
                            description=(
                                f"Track {track} span differs between {base_src} "
                                f"({format_meters_to_chainage(base_s)} to {format_meters_to_chainage(base_e)}) and {other_src} "
                                f"({format_meters_to_chainage(o_s)} to {format_meters_to_chainage(o_e)})."
                            ),
                            verification_method="Deterministic Three-Way Station Span Check",
                            extracted_value=f"{other_src}: {format_meters_to_chainage(o_s)} - {format_meters_to_chainage(o_e)}",
                            expected_value=f"{base_src}: {format_meters_to_chainage(base_s)} - {format_meters_to_chainage(base_e)}",
                            track=track,
                            chainage_m=o_s,
                            evidences=[
                                _ev_from_doc(b_doc, base_seg.source_page, base_seg.source_bbox, "PRIMARY", base_seg.description),
                                _ev_from_doc(o_doc, o_seg.source_page, o_seg.source_bbox, "COMPARISON", o_seg.description),
                            ],
                        )
                    )

    # 2. Structure & Curve reconciliation per (track, canonical_id)
    # Group by (track, entity_type, canonical_id) -> source_role -> list[CanonicalEntity]
    grouped: Dict[Tuple[str, str, str], Dict[str, List[CanonicalEntity]]] = defaultdict(lambda: defaultdict(list))
    roles_in_project = set()
    for ent in entities:
        listed_by_chainage = "structure_type" in (ent.attributes or {})  # compared in cross_document.py
        if ent.entity_type in ("BRIDGE", "CULVERT", "VUP", "PUP", "CURVE") and not listed_by_chainage:
            grouped[(ent.track, ent.entity_type, ent.canonical_id)][ent.source_role].append(ent)
            roles_in_project.add(ent.source_role)

    for (track, etype, canon_id), role_map in sorted(grouped.items()):
        # Check duplicate structure within the same source role on the same track
        for role, ent_list in role_map.items():
            if len(ent_list) > 1 and etype in ("BRIDGE", "CULVERT", "VUP", "PUP"):
                ch_strs = [format_meters_to_chainage(e.chainage_m) if e.chainage_m is not None else "N/A" for e in ent_list]
                doc0 = docs_by_id[ent_list[0].source_document_id]
                doc1 = docs_by_id[ent_list[1].source_document_id]
                findings.append(
                    FindingCandidate(
                        category="CORRIDOR_RECONCILIATION",
                        severity="MAJOR",
                        proof_class="CONFIRMED",
                        gate_1_blocker=False,
                        title=f"Duplicate Structure ID {canon_id} in {role} ({track})",
                        description=f"{canon_id} appears {len(ent_list)} times in {role} on track {track} at chainages {', '.join(ch_strs)}.",
                        verification_method="Deterministic Intra-Source Structure Uniqueness Check",
                        extracted_value=f"{len(ent_list)} entries ({', '.join(ch_strs)})",
                        expected_value="1 unique structure entry per track",
                        track=track,
                        chainage_m=ent_list[0].chainage_m,
                        lat=ent_list[0].lat,
                        lon=ent_list[0].lon,
                        evidences=[
                            _ev_from_doc(doc0, ent_list[0].source_page, ent_list[0].source_bbox, "PRIMARY", ent_list[0].raw_identifier),
                            _ev_from_doc(doc1, ent_list[1].source_page, ent_list[1].source_bbox, "COMPARISON", ent_list[1].raw_identifier),
                        ],
                    )
                )

        # Cross-source missing structure check (if both DPR and SCHEDULE_B exist in project)
        if etype in ("BRIDGE", "CULVERT", "VUP", "PUP") and {"DPR", "SCHEDULE_B"}.issubset(roles_in_project):
            if "DPR" in role_map and "SCHEDULE_B" not in role_map:
                e0 = role_map["DPR"][0]
                d0 = docs_by_id[e0.source_document_id]
                findings.append(
                    FindingCandidate(
                        category="CORRIDOR_RECONCILIATION",
                        severity="CRITICAL",
                        proof_class="CONFIRMED",
                        gate_1_blocker=True,
                        title=f"Structure {canon_id} in DPR Missing from Schedule B ({track})",
                        description=f"{etype} {canon_id} at {format_meters_to_chainage(e0.chainage_m) if e0.chainage_m is not None else 'unknown chainage'} is documented in DPR but absent in Schedule B.",
                        verification_method="Three-Way Structure Presence Matrix",
                        extracted_value="Missing in Schedule B",
                        expected_value=f"{canon_id} present in Schedule B ({track})",
                        track=track,
                        chainage_m=e0.chainage_m,
                        lat=e0.lat,
                        lon=e0.lon,
                        evidences=[_ev_from_doc(d0, e0.source_page, e0.source_bbox, "PRIMARY", e0.attributes.get("snippet", e0.raw_identifier))],
                    )
                )
            elif "SCHEDULE_B" in role_map and "DPR" not in role_map:
                e0 = role_map["SCHEDULE_B"][0]
                d0 = docs_by_id[e0.source_document_id]
                findings.append(
                    FindingCandidate(
                        category="CORRIDOR_RECONCILIATION",
                        severity="MAJOR",
                        proof_class="CONFIRMED",
                        gate_1_blocker=False,
                        title=f"Structure {canon_id} in Schedule B Missing from DPR ({track})",
                        description=f"{etype} {canon_id} appears in Schedule B but has no matching entry in the DPR package.",
                        verification_method="Three-Way Structure Presence Matrix",
                        extracted_value="Missing in DPR",
                        expected_value=f"{canon_id} documented in DPR ({track})",
                        track=track,
                        chainage_m=e0.chainage_m,
                        evidences=[_ev_from_doc(d0, e0.source_page, e0.source_bbox, "PRIMARY", e0.raw_identifier)],
                    )
                )

        # Chainage drift & Curve attribute conflict between available sources
        available_roles = sorted(role_map.keys())
        if len(available_roles) >= 2:
            left = role_map[available_roles[0]][0]
            for r_role in available_roles[1:]:
                right = role_map[r_role][0]
                if left.chainage_m is not None and right.chainage_m is not None:
                    delta = abs(left.chainage_m - right.chainage_m)
                    if delta > 25.0:
                        entity_links.append((left.id, right.id, "DRIFT", delta))
                        l_doc = docs_by_id[left.source_document_id]
                        r_doc = docs_by_id[right.source_document_id]
                        findings.append(
                            FindingCandidate(
                                category="CORRIDOR_RECONCILIATION",
                                severity="CRITICAL" if delta > 100.0 else "MAJOR",
                                proof_class="CONFIRMED",
                                gate_1_blocker=(delta > 100.0),
                                title=f"Chainage Drift for {canon_id} ({left.source_role} vs {right.source_role})",
                                description=(
                                    f"{canon_id} on {track} has chainage {format_meters_to_chainage(left.chainage_m)} in {left.source_role} "
                                    f"vs {format_meters_to_chainage(right.chainage_m)} in {right.source_role} (drift = {delta:.1f} m > 25 m tolerance)."
                                ),
                                verification_method="Deterministic Station Alignment Check",
                                extracted_value=f"{right.source_role}: {format_meters_to_chainage(right.chainage_m)} (Δ={delta:.1f} m)",
                                expected_value=f"{left.source_role}: {format_meters_to_chainage(left.chainage_m)}",
                                track=track,
                                chainage_m=right.chainage_m,
                                lat=right.lat or left.lat,
                                lon=right.lon or left.lon,
                                evidences=[
                                    _ev_from_doc(l_doc, left.source_page, left.source_bbox, "PRIMARY", left.raw_identifier),
                                    _ev_from_doc(r_doc, right.source_page, right.source_bbox, "COMPARISON", right.raw_identifier),
                                ],
                            )
                        )
                    else:
                        entity_links.append((left.id, right.id, "MATCHED", delta))

                # Curve radius conflict
                if etype == "CURVE":
                    lr = (left.attributes or {}).get("horizontal_radius_m")
                    rr = (right.attributes or {}).get("horizontal_radius_m")
                    if lr is not None and rr is not None and abs(float(lr) - float(rr)) > 5.0:
                        l_doc = docs_by_id[left.source_document_id]
                        r_doc = docs_by_id[right.source_document_id]
                        findings.append(
                            FindingCandidate(
                                category="CORRIDOR_RECONCILIATION",
                                severity="CRITICAL",
                                proof_class="CONFIRMED",
                                gate_1_blocker=True,
                                title=f"Curve Radius Conflict on {canon_id} ({left.source_role} vs {right.source_role})",
                                description=f"{canon_id} states Radius R={lr} m in {left.source_role} vs R={rr} m in {right.source_role}.",
                                verification_method="Cross-Document Curve Parameter Comparison",
                                extracted_value=f"{right.source_role}: R={rr} m",
                                expected_value=f"{left.source_role}: R={lr} m",
                                track=track,
                                chainage_m=right.chainage_m or left.chainage_m,
                                evidences=[
                                    _ev_from_doc(l_doc, left.source_page, left.source_bbox, "PRIMARY", f"{canon_id} R={lr}m"),
                                    _ev_from_doc(r_doc, right.source_page, right.source_bbox, "COMPARISON", f"{canon_id} R={rr}m"),
                                ],
                            )
                        )

    return findings, entity_links


# ---------------------------------------------------------------------------
# MODULE B: SCHEDULE B CONTINUITY, ARITHMETIC & TCS VERIFICATION
# ---------------------------------------------------------------------------
def verify_schedule_b(
    project: Project,
    segments: List[ChainageSegment],
    docs_by_id: Dict[str, Document],
) -> List[FindingCandidate]:
    """Verify Schedule B TCS interval continuity, gaps, overlaps, and length arithmetic per track."""
    findings: List[FindingCandidate] = []
    sched_segs = [s for s in segments if s.source_type == "SCHEDULE_B"]
    # Each schedule is swept on its own: two documents covering the same road are not an overlap
    by_track: Dict[Tuple[str, str], List[ChainageSegment]] = defaultdict(list)
    for seg in sched_segs:
        by_track[(seg.track, seg.source_document_id)].append(seg)

    for (track, _doc_id), segs in sorted(by_track.items(), key=lambda kv: kv[0]):
        segs_sorted = sorted(segs, key=lambda x: (x.start_chainage_m, x.end_chainage_m))
        prev: Optional[ChainageSegment] = None
        for seg in segs_sorted:
            doc = docs_by_id[seg.source_document_id]
            # Inverted interval check
            if seg.end_chainage_m <= seg.start_chainage_m:
                findings.append(
                    FindingCandidate(
                        category="SCHEDULE_B_AUDIT",
                        severity="CRITICAL",
                        proof_class="CONFIRMED",
                        gate_1_blocker=True,
                        title=f"Invalid Schedule B From/To Chainage Order ({track})",
                        description=(
                            f"Segment from {format_meters_to_chainage(seg.start_chainage_m)} to "
                            f"{format_meters_to_chainage(seg.end_chainage_m)} has End <= Start."
                        ),
                        verification_method="Deterministic Interval Ordering Check",
                        extracted_value=f"{format_meters_to_chainage(seg.start_chainage_m)} -> {format_meters_to_chainage(seg.end_chainage_m)}",
                        expected_value="End Chainage > Start Chainage",
                        track=track,
                        chainage_m=seg.start_chainage_m,
                        evidences=[_ev_from_doc(doc, seg.source_page, seg.source_bbox, "PRIMARY", seg.description)],
                    )
                )

            # Length arithmetic check
            computed_len = abs(seg.end_chainage_m - seg.start_chainage_m)
            if seg.stated_length_m is not None and abs(computed_len - seg.stated_length_m) > 2.0:
                findings.append(
                    FindingCandidate(
                        category="SCHEDULE_B_AUDIT",
                        severity="MAJOR",
                        proof_class="CONFIRMED",
                        gate_1_blocker=False,
                        title=f"Schedule B Length Arithmetic Mismatch ({track})",
                        description=(
                            f"Interval {format_meters_to_chainage(seg.start_chainage_m)}–{format_meters_to_chainage(seg.end_chainage_m)} "
                            f"computes to {computed_len:.1f} m, but Schedule B states {seg.stated_length_m:.1f} m."
                        ),
                        verification_method="Deterministic Chainage Subtraction Arithmetic",
                        extracted_value=f"Stated {seg.stated_length_m:.1f} m",
                        expected_value=f"Computed {computed_len:.1f} m",
                        track=track,
                        chainage_m=seg.start_chainage_m,
                        evidences=[_ev_from_doc(doc, seg.source_page, seg.source_bbox, "PRIMARY", seg.description)],
                    )
                )

            # Missing TCS reference
            if not seg.tcs_id:
                findings.append(
                    FindingCandidate(
                        category="SCHEDULE_B_AUDIT",
                        severity="MINOR",
                        proof_class="CONFIRMED",
                        gate_1_blocker=False,
                        title=f"Missing TCS Reference in Schedule B Segment ({track})",
                        description=f"Interval {format_meters_to_chainage(seg.start_chainage_m)}–{format_meters_to_chainage(seg.end_chainage_m)} lacks a Typical Cross-Section (TCS) ID.",
                        verification_method="Schedule B Mandatory TCS Check",
                        extracted_value="TCS missing",
                        expected_value="Valid TCS-ID",
                        track=track,
                        chainage_m=seg.start_chainage_m,
                        evidences=[_ev_from_doc(doc, seg.source_page, seg.source_bbox, "PRIMARY", seg.description)],
                    )
                )

            # Gap / Overlap checks against previous segment on same track
            if prev is not None and seg.end_chainage_m > seg.start_chainage_m and prev.end_chainage_m > prev.start_chainage_m:
                gap = seg.start_chainage_m - prev.end_chainage_m
                prev_doc = docs_by_id[prev.source_document_id]
                if gap > 1.0:
                    findings.append(
                        FindingCandidate(
                            category="SCHEDULE_B_AUDIT",
                            severity="CRITICAL",
                            proof_class="CONFIRMED",
                            gate_1_blocker=True,
                            title=f"Schedule B Chainage Gap of {gap:.1f} m on {track}",
                            description=(
                                f"Unassigned corridor gap from {format_meters_to_chainage(prev.end_chainage_m)} "
                                f"to {format_meters_to_chainage(seg.start_chainage_m)} ({gap:.1f} m) on track {track}."
                            ),
                            verification_method="Schedule B Continuity Sweep",
                            extracted_value=f"Gap {format_meters_to_chainage(prev.end_chainage_m)} -> {format_meters_to_chainage(seg.start_chainage_m)} ({gap:.1f} m)",
                            expected_value="Continuous contiguous chainage (0 m gap)",
                            track=track,
                            chainage_m=prev.end_chainage_m,
                            evidences=[
                                _ev_from_doc(prev_doc, prev.source_page, prev.source_bbox, "PRIMARY", prev.description),
                                _ev_from_doc(doc, seg.source_page, seg.source_bbox, "COMPARISON", seg.description),
                            ],
                        )
                    )
                elif gap < -1.0:
                    overlap = abs(gap)
                    findings.append(
                        FindingCandidate(
                            category="SCHEDULE_B_AUDIT",
                            severity="CRITICAL",
                            proof_class="CONFIRMED",
                            gate_1_blocker=True,
                            title=f"Schedule B Chainage Overlap of {overlap:.1f} m on {track}",
                            description=(
                                f"Overlapping TCS intervals on {track}: previous ends at {format_meters_to_chainage(prev.end_chainage_m)} "
                                f"while next starts at {format_meters_to_chainage(seg.start_chainage_m)} (overlap = {overlap:.1f} m)."
                            ),
                            verification_method="Schedule B Continuity Sweep",
                            extracted_value=f"Overlap {overlap:.1f} m",
                            expected_value="Non-overlapping intervals",
                            track=track,
                            chainage_m=seg.start_chainage_m,
                            evidences=[
                                _ev_from_doc(prev_doc, prev.source_page, prev.source_bbox, "PRIMARY", prev.description),
                                _ev_from_doc(doc, seg.source_page, seg.source_bbox, "COMPARISON", seg.description),
                            ],
                        )
                    )
            prev = seg

    return findings


# ---------------------------------------------------------------------------
# MODULE C: IRC/MORTH GEOMETRY VERIFICATION WITH SCHEDULE-D INTELLIGENCE
# ---------------------------------------------------------------------------
def verify_geometry_rules(
    project: Project,
    entities: List[CanonicalEntity],
    deviations: List[ScheduleDeviation],
    docs_by_id: Dict[str, Document],
) -> List[FindingCandidate]:
    """Evaluate extracted geometric attributes against versioned IRC JSON packs and Schedule D."""
    findings: List[FindingCandidate] = []
    pack = load_rule_pack(project.rule_pack_id)
    rules = pack.get("rules", [])

    for ent in entities:
        attrs = ent.attributes or {}
        if not attrs:
            continue
        doc = docs_by_id[ent.source_document_id]

        for rule in rules:
            param = rule["parameter"]
            if param not in attrs or attrs[param] is None:
                continue
            if not is_rule_applicable(
                rule,
                road_configuration=project.road_configuration,
                terrain_type=project.terrain_type,
                design_speed_kmph=int(attrs.get("design_speed_kmph") or project.design_speed_kmph),
                track=ent.track,
                attributes=attrs,
            ):
                continue

            actual_val = float(attrs[param])
            threshold = resolve_threshold(rule, attrs)
            if threshold is None or abs(actual_val - threshold) <= ROUNDING_TOLERANCE * threshold:
                continue
            operator = rule["operator"]

            res = check_with_schedule_d(
                deviations,
                track=ent.track,
                chainage_m=ent.chainage_m,
                parameter=param,
                actual_value=actual_val,
                operator=operator,
                base_threshold=threshold,
            )

            if res["compliant_base"]:
                continue

            if res["suppressed"] and res["deviation"] is not None:
                dev: ScheduleDeviation = res["deviation"]
                findings.append(
                    FindingCandidate(
                        category="SCHEDULE_D_EXCEPTION",
                        severity="INFORMATIONAL",
                        proof_class="CONFIRMED",
                        gate_1_blocker=False,
                        title=f"Approved Schedule-D Deviation Applied: {ent.canonical_id} ({param})",
                        description=(
                            f"{ent.canonical_id} at {format_meters_to_chainage(ent.chainage_m) if ent.chainage_m is not None else 'N/A'} "
                            f"has {param}={actual_val} {rule['unit']} (base {rule['standard']} limit {operator} {threshold} {rule['unit']}), "
                            f"covered by Schedule-D Ref {dev.approval_reference} (approved limit {dev.approved_value} {rule['unit']})."
                        ),
                        rule_id=rule["rule_id"],
                        rule_version=rule["rule_version"],
                        clause_ref=rule["clause_ref"],
                        verification_method="Deterministic IRC Rule + Schedule-D Exemption Check",
                        extracted_value=f"{actual_val} {rule['unit']}",
                        expected_value=f"Schedule-D {operator} {dev.approved_value} {rule['unit']} (Ref {dev.approval_reference})",
                        track=ent.track,
                        chainage_m=ent.chainage_m,
                        lat=ent.lat,
                        lon=ent.lon,
                        schedule_d_suppressed=True,
                        evidences=[_ev_from_doc(doc, ent.source_page, ent.source_bbox, "PRIMARY", ent.raw_identifier)],
                    )
                )
            else:
                findings.append(
                    FindingCandidate(
                        category="GEOMETRY_COMPLIANCE",
                        severity=rule["severity"],
                        proof_class=rule.get("proof_class", "CONFIRMED"),
                        gate_1_blocker=bool(rule.get("gate_1_blocker", False)),
                        title=f"{rule['standard']} Non-Compliance on {ent.canonical_id}: {param}",
                        description=(
                            f"{ent.canonical_id} ({ent.track}"
                            f"{', Ch ' + format_meters_to_chainage(ent.chainage_m) if ent.chainage_m is not None else ''}) "
                            f"has {param} = {actual_val} {rule['unit']}, violating {rule['standard']} {rule['clause_ref']} "
                            f"(required {operator} {threshold} {rule['unit']}). No valid Schedule-D deviation found."
                        ),
                        rule_id=rule["rule_id"],
                        rule_version=rule["rule_version"],
                        clause_ref=rule["clause_ref"],
                        verification_method="Deterministic Versioned Statutory Rule Evaluation",
                        extracted_value=f"{actual_val} {rule['unit']}",
                        expected_value=f"{operator} {threshold} {rule['unit']}",
                        track=ent.track,
                        chainage_m=ent.chainage_m,
                        lat=ent.lat,
                        lon=ent.lon,
                        evidences=[_ev_from_doc(doc, ent.source_page, ent.source_bbox, "PRIMARY", ent.raw_identifier)],
                    )
                )

    return findings


# ---------------------------------------------------------------------------
# MODULE D: BOQ & FINANCIAL VERIFICATION (DECIMAL + TF-IDF + STRATIFIED MAD)
# ---------------------------------------------------------------------------
def _match_sor_item(description: str, unit: str, sor_items: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    desc_l = description.lower()
    unit_u = unit.upper().strip()
    best, best_score = None, 0
    for item in sor_items:
        if item["unit"].upper() != unit_u:
            continue
        # The longest matching keyword is the most specific ("granular sub-base" beats "compacted")
        score = max((len(kw) for kw in item.get("description_keywords", []) if kw.lower() in desc_l), default=0)
        if score > best_score:
            best, best_score = item, score
    return best


def verify_boq_and_finance(
    boq_items: List[BOQItem],
    formula_errors: List[Dict[str, Any]],
    docs_by_id: Dict[str, Document],
) -> List[FindingCandidate]:
    """Run Decimal arithmetic, Excel formula error checks, MoRTH SoR checks, TF-IDF duplicates, and stratified MAD outliers."""
    findings: List[FindingCandidate] = []

    # 1. Live Excel formula errors (#REF!, #DIV/0!, #N/A, #VALUE!, #NAME?, #NUM!)
    grouped: Dict[Tuple[str, str, str], List[Dict[str, Any]]] = defaultdict(list)
    for err in formula_errors:
        grouped[(err["document_id"], err["sheet_name"], err["error_token"])].append(err)
    for (doc_id, sheet, token), errs in grouped.items():
        doc = docs_by_id[doc_id]
        cells = list(dict.fromkeys(e["cell_ref"] for e in errs))
        shown = ", ".join(cells[:10]) + (" ..." if len(cells) > 10 else "")
        where = f"{sheet}!{cells[0]}" if len(cells) == 1 else f"{len(cells)} Cells of {sheet}"
        findings.append(
            FindingCandidate(
                category="FORMULA_CORRUPTION",
                severity="CRITICAL",
                proof_class="CONFIRMED",
                gate_1_blocker=True,
                title=f"Excel Formula Error {token} in {where}",
                description=f"Workbook '{doc.original_filename}', sheet '{sheet}', shows {token} in: {shown}.",
                verification_method="OpenPyXL Formula & Cached Value Audit",
                extracted_value=f"{token} ({shown})"[:250],
                expected_value="Valid numeric calculation without Excel error tokens",
                evidences=[_ev_from_doc(doc, errs[0].get("page_number", 1), None, "PRIMARY", f"{sheet}!{shown}")],
            )
        )

    if not boq_items:
        return findings

    sor_pack = load_rule_pack("MORTH-SOR-BASELINE")
    sor_items = sor_pack.get("items", [])

    # 2. Row-level Decimal arithmetic (excluding lump-sum abstracts) & SoR rate deviations
    for item in boq_items:
        doc = docs_by_id[item.source_document_id]

        if item.formula_error:
            item.verified_amount = Decimal("0.00")
            item.arithmetic_variance = item.stated_amount
            continue

        if item.is_lump_sum:
            # Exclude lump-sum abstracts from ordinary quantity × rate multiplication
            item.verified_amount = item.stated_amount
            item.arithmetic_variance = Decimal("0.00")
            continue

        expected_amt = (Decimal(item.stated_quantity) * Decimal(item.stated_rate)).quantize(Decimal("0.01"))
        stated_amt = Decimal(item.stated_amount).quantize(Decimal("0.01"))
        variance = (stated_amt - expected_amt).quantize(Decimal("0.01"))
        item.verified_amount = expected_amt
        item.arithmetic_variance = variance

        if abs(variance) > max(Decimal("10.00"), abs(expected_amt) * Decimal("0.000001")):
            findings.append(
                FindingCandidate(
                    category="BOQ_ARITHMETIC",
                    severity="CRITICAL",
                    proof_class="CONFIRMED",
                    gate_1_blocker=True,
                    title=f"BOQ Arithmetic Mismatch on Item {item.item_no}",
                    description=(
                        f"Item {item.item_no} ({item.description[:90]}): Qty {item.stated_quantity} × Rate ₹{item.stated_rate} "
                        f"= ₹{expected_amt:,.2f}, but BOQ states ₹{stated_amt:,.2f} (variance ₹{variance:,.2f})."
                    ),
                    verification_method="Exact Decimal(Qty) × Decimal(Rate) Audit",
                    extracted_value=f"Stated ₹{stated_amt:,.2f}",
                    expected_value=f"Verified ₹{expected_amt:,.2f}",
                    financial_impact_inr=abs(variance),
                    evidences=[_ev_from_doc(doc, item.source_page, item.source_bbox, "PRIMARY", f"Item {item.item_no}: {item.description[:120]}")],
                )
            )

        # MoRTH SoR reference comparison
        sor_match = _match_sor_item(item.description, item.unit, sor_items)
        if sor_match and item.stated_rate > Decimal("0"):
            ref_rate = Decimal(sor_match["reference_rate_inr"])
            item.sor_code = sor_match["sor_code"]
            item.sor_reference_rate = ref_rate
            item.category = sor_match["category"]
            pct_diff = ((Decimal(item.stated_rate) - ref_rate) / ref_rate) * Decimal("100")
            tol = Decimal(str(sor_match.get("tolerance_pct", 20.0)))
            if get_settings().SOR_REFERENCE_CHECK and abs(pct_diff) > tol:
                exposure = (abs(Decimal(item.stated_rate) - ref_rate) * Decimal(item.stated_quantity)).quantize(Decimal("0.01"))
                findings.append(
                    FindingCandidate(
                        category="SOR_RATE_VARIANCE",
                        severity="MAJOR" if pct_diff > tol else "MINOR",
                        proof_class="POTENTIAL",
                        gate_1_blocker=False,
                        title=f"Unit Rate Deviation vs {sor_match['sor_code']} on Item {item.item_no}",
                        description=(
                            f"Item {item.item_no} rate ₹{item.stated_rate:,.2f}/{item.unit} differs by {pct_diff:+.1f}% "
                            f"from configurable MoRTH baseline {sor_match['sor_code']} (₹{ref_rate:,.2f}/{item.unit}, tolerance ±{tol}%)."
                        ),
                        rule_id=sor_match["sor_code"],
                        rule_version=sor_pack.get("version"),
                        clause_ref=f"MoRTH SoR Baseline {sor_match['sor_code']}",
                        verification_method="Configurable MoRTH/State SoR Rate Comparison",
                        extracted_value=f"₹{item.stated_rate:,.2f} / {item.unit}",
                        expected_value=f"₹{ref_rate:,.2f} ±{tol}% / {item.unit}",
                        financial_impact_inr=exposure,
                        evidences=[_ev_from_doc(doc, item.source_page, item.source_bbox, "PRIMARY", f"Item {item.item_no}: {item.description[:120]}")],
                    )
                )

    # 3. TF-IDF semantic duplicate billing detection (within same unit, non-lump-sum or matching descriptions)
    non_empty_items = [it for it in boq_items if len(it.description.strip()) >= 10]
    if len(non_empty_items) >= 2:
        corpus = [it.description for it in non_empty_items]
        vec = TfidfVectorizer(ngram_range=(1, 2), stop_words="english")
        try:
            tfidf_matrix = vec.fit_transform(corpus)
            sim_matrix = cosine_similarity(tfidf_matrix)
            seen_pairs = set()
            for i in range(len(non_empty_items)):
                for j in range(i + 1, len(non_empty_items)):
                    it_a = non_empty_items[i]
                    it_b = non_empty_items[j]
                    if it_a.unit != it_b.unit or not it_a.stated_amount or not it_b.stated_amount:
                        continue
                    # The same work item legitimately appears in several sub-estimates with its own quantity
                    if it_a.source_sheet != it_b.source_sheet and it_a.stated_quantity != it_b.stated_quantity:
                        continue
                    # Different rates mean different work, however alike the wording (soil vs rock excavation)
                    if abs(it_a.stated_rate - it_b.stated_rate) > max(it_a.stated_rate, it_b.stated_rate) * Decimal("0.005"):
                        continue
                    sim = float(sim_matrix[i, j])
                    if sim >= 0.84:
                        pair_key = tuple(sorted([it_a.id, it_b.id]))
                        if pair_key in seen_pairs:
                            continue
                        seen_pairs.add(pair_key)
                        cluster_id = f"DUP-{it_a.item_no}-{it_b.item_no}"
                        it_a.duplicate_cluster_id = cluster_id
                        it_b.duplicate_cluster_id = cluster_id
                        exposure = min(it_a.stated_amount, it_b.stated_amount)
                        doc_a = docs_by_id[it_a.source_document_id]
                        doc_b = docs_by_id[it_b.source_document_id]
                        findings.append(
                            FindingCandidate(
                                category="DUPLICATE_BILLING",
                                severity="CRITICAL" if sim >= 0.96 and it_a.stated_quantity == it_b.stated_quantity else "MAJOR",
                                proof_class="CONFIRMED" if sim >= 0.97 and it_a.stated_quantity == it_b.stated_quantity else "POTENTIAL",
                                gate_1_blocker=(sim >= 0.97 and it_a.stated_quantity == it_b.stated_quantity),
                                title=f"Potential Duplicate BOQ Billing: Items {it_a.item_no} & {it_b.item_no}",
                                description=(
                                    f"Items {it_a.item_no} ('{it_a.description[:60]}') and {it_b.item_no} ('{it_b.description[:60]}') "
                                    f"share {sim*100:.1f}% TF-IDF semantic similarity in unit '{it_a.unit}'."
                                ),
                                verification_method="TF-IDF Bigram Cosine Similarity (>= 0.84)",
                                extracted_value=f"Item {it_b.item_no}: ₹{it_b.stated_amount:,.2f} (sim={sim:.2f})",
                                expected_value=f"Distinct non-overlapping scope from Item {it_a.item_no}",
                                financial_impact_inr=exposure,
                                evidences=[
                                    _ev_from_doc(doc_a, it_a.source_page, it_a.source_bbox, "PRIMARY", f"{it_a.item_no}: {it_a.description[:120]}"),
                                    _ev_from_doc(doc_b, it_b.source_page, it_b.source_bbox, "COMPARISON", f"{it_b.item_no}: {it_b.description[:120]}"),
                                ],
                            )
                        )
        except ValueError:
            pass

    # 3b. The same item should carry the same rate in every sub-estimate
    by_item: Dict[Tuple[str, str], List[BOQItem]] = defaultdict(list)
    for it in boq_items:
        if len(it.description) >= 25 and it.stated_rate > 0 and it.stated_quantity > 0:
            by_item[(" ".join(it.description.lower().split()), it.unit.rstrip("."))].append(it)
    for group in by_item.values():
        low, high = min(group, key=lambda i: i.stated_rate), max(group, key=lambda i: i.stated_rate)
        if high.stated_rate - low.stated_rate <= low.stated_rate * Decimal("0.005"):
            continue
        findings.append(
            FindingCandidate(
                category="RATE_INCONSISTENCY",
                severity="MAJOR",
                proof_class="POTENTIAL",
                gate_1_blocker=False,
                title=f"Same Item Priced at {low.stated_rate:,.2f} and {high.stated_rate:,.2f} per {low.unit} (Items {low.item_no} & {high.item_no})",
                description=(
                    f"'{low.description[:120]}' is priced at ₹{low.stated_rate:,.2f} in sheet '{low.source_sheet}' "
                    f"but ₹{high.stated_rate:,.2f} in sheet '{high.source_sheet}'."
                ),
                verification_method="Rate Comparison Across Sub-estimates",
                extracted_value=f"{high.source_sheet}: ₹{high.stated_rate:,.2f}",
                expected_value=f"{low.source_sheet}: ₹{low.stated_rate:,.2f}",
                financial_impact_inr=((high.stated_rate - low.stated_rate) * high.stated_quantity).quantize(Decimal("0.01")),
                evidences=[
                    _ev_from_doc(docs_by_id[i.source_document_id], i.source_page, i.source_bbox, role, f"{i.source_sheet} item {i.item_no}: {i.description[:120]}")
                    for i, role in ((low, "PRIMARY"), (high, "COMPARISON"))
                ],
            )
        )

    # 4. Stratified MAD statistical outlier detection (N >= 8 guard, grouped by category & unit, k = 3.5, strictly POTENTIAL)
    strata: Dict[Tuple[str, str], List[BOQItem]] = defaultdict(list)
    for it in boq_items:
        if not it.is_lump_sum and it.stated_rate > Decimal("0"):
            strata[(it.category, it.unit)].append(it)

    for (cat, unit), group in strata.items():
        if cat == "GENERAL":  # Unclassified items are not alike, so their rates cannot be compared
            continue
        if len(group) < 8:
            # Mandatory N >= 8 safeguard
            continue
        rates = np.array([float(x.stated_rate) for x in group], dtype=float)
        median = float(np.median(rates))
        mad = float(np.median(np.abs(rates - median)))
        mean_ad = float(np.mean(np.abs(rates - median)))
        if mad <= 1e-9 and mean_ad <= 1e-9:
            continue
        for it, r_val in zip(group, rates):
            if mad > 1e-9:
                mod_z = 0.6745 * (r_val - median) / mad
            else:
                mod_z = (r_val - median) / (1.253314 * mean_ad)
            it.mad_z_score = round(float(mod_z), 3)
            if abs(mod_z) > 3.5:
                it.is_statistical_outlier = True
                doc = docs_by_id[it.source_document_id]
                findings.append(
                    FindingCandidate(
                        category="STATISTICAL_OUTLIER",
                        severity="ADVISORY",
                        proof_class="POTENTIAL",  # Strictly POTENTIAL, never automatically CONFIRMED
                        gate_1_blocker=False,
                        title=f"Stratified MAD Rate Outlier on Item {it.item_no} ({cat}/{unit})",
                        description=(
                            f"Item {it.item_no} unit rate ₹{it.stated_rate:,.2f}/{unit} has Modified Z-score = {mod_z:+.2f} "
                            f"(|Z| > 3.5 vs stratum median ₹{median:,.2f}, N={len(group)}). Requires officer review."
                        ),
                        verification_method="Stratified MAD Outlier Screening (N>=8, k=3.5)",
                        extracted_value=f"₹{it.stated_rate:,.2f} (Z={mod_z:+.2f})",
                        expected_value=f"Stratum median ₹{median:,.2f} (|Z| <= 3.5)",
                        financial_impact_inr=abs(Decimal(it.stated_rate) - Decimal(str(round(median, 2)))) * Decimal(it.stated_quantity),
                        evidences=[_ev_from_doc(doc, it.source_page, it.source_bbox, "PRIMARY", f"{it.item_no}: {it.description[:120]}")],
                    )
                )

    return findings
