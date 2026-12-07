"""
Build the conflict structure Phase 1 schedules against: strict-curriculum
hard-conflict groups, the elective-demand soft-conflict pools, and the
per-group stratum/backlog weights the objective uses (handover S3.4/S3.6-3.8).

Hard conflicts need only courses.json's own (semester, program, discipline)
fields -- the master curriculum document is not required for correctness
here, only for the elective-demand layer and the credit-minimum numbers
(data_loader.py's job). Keeping that separation means a gap in the PDF
extraction can never silently create a missing hard clash.
"""
import json
import os
import re
from collections import defaultdict

CONFIG_DIR = os.path.join(os.path.dirname(__file__), "config")

with open(os.path.join(CONFIG_DIR, "stratum_weights.json"), encoding="utf-8") as f:
    _STRATUM_CFG = json.load(f)

_MULTI_DISCIPLINE_SPLIT_RE = re.compile(r"\s*&\s*|\s*/\s*|\s+and\s+", re.IGNORECASE)


def normalize_disciplines(discipline_str):
    """'CS&DS&EE&ECE&MT&MA' -> ['CS','DS','EE','ECE','MT','MA'].
    'CSE - DSAI' is NOT split -- a hyphen-joined label here is itself one
    discipline's own name (e.g. a specialization track), not a join of two;
    only '&', '/' and ' and ' denote a genuine multi-discipline course."""
    if not discipline_str or discipline_str == "All":
        return ["All"]
    parts = _MULTI_DISCIPLINE_SPLIT_RE.split(discipline_str)
    return [p.strip() for p in parts if p.strip()]


def btech_year_for_semester(semester):
    return (int(semester) + 1) // 2


def stratum_weight(program, semester=None):
    base = _STRATUM_CFG["degree_tier"].get(program)
    if base is None:
        return _STRATUM_CFG["degree_tier"]["BTech"]  # unknown degree: safest low default
    if program == "BTech" and semester is not None:
        try:
            year = btech_year_for_semester(semester)
            # additive, not multiplicative: the year bump (max 9) must stay
            # far below the gap to the next degree tier (1000) regardless of
            # BTech's own base value.
            bump = _STRATUM_CFG["btech_year_multiplier"].get(str(year), 1)
            return base + bump
        except (ValueError, TypeError):
            return base
    return base


def curriculum_keys_for_event(event, all_disciplines_by_program_semester, review_flags):
    """Every (program, semester, discipline) tuple this event's hard-clash
    group participates in. An event whose discipline is 'All' (or a
    multi-discipline join) expands to one key per constituent discipline
    that actually has courses at that (program, semester) -- it is
    compulsory for all of them simultaneously, so it must not clash with
    ANY of their other courses."""
    keys = []
    disciplines = normalize_disciplines(event["discipline"])
    for program in event["programs"]:
        for semester in event["semesters"]:
            if disciplines == ["All"]:
                target_disciplines = all_disciplines_by_program_semester.get((program, semester))
                if not target_disciplines:
                    review_flags.append({
                        "event": event["event_id"],
                        "reason": "discipline='All' but no other discipline list known for this (program, semester); kept as its own 'All' group",
                    })
                    keys.append((program, semester, "All"))
                else:
                    keys.extend((program, semester, d) for d in target_disciplines)
            else:
                keys.extend((program, semester, d) for d in disciplines)
    return keys


def build_hard_groups(events, review_flags):
    """{(program, semester, discipline): [event_id, ...]} -- events in the
    same group must never share a grid cell (handover S3.4/S3.5 HARD rule)."""
    # First pass: discover the real discipline set per (program, semester)
    # from non-'All', non-multi events, so 'All' events know what to expand into.
    disciplines_by_ps = defaultdict(set)
    for event in events:
        disciplines = normalize_disciplines(event["discipline"])
        if disciplines == ["All"]:
            continue
        for program in event["programs"]:
            for semester in event["semesters"]:
                disciplines_by_ps[(program, semester)].update(disciplines)

    groups = defaultdict(list)
    for event in events:
        for key in curriculum_keys_for_event(event, disciplines_by_ps, review_flags):
            groups[key].append(event["event_id"])
    return dict(groups)


def build_elective_pools(events, review_flags):
    """{program_name_or_degree_key: [event_id, ...]} of ELECTIVE/LA-bucket
    events for that program, INCLUDING an event that is CORE for its home
    program but resolves to ELECTIVE/LA for another program via the master
    document (handover S3.4's "core-for-X, elective-for-Y" scenario) -- such
    an event stays in its home program's hard group AND also joins the other
    program's elective pool for the soft demand-clash check below."""
    pools = defaultdict(list)
    for event in events:
        for program_key, info in event.get("program_categories", {}).items():
            if info["bucket"] in ("ELECTIVE", "LA"):
                pools[program_key].append(event["event_id"])
    return dict(pools)


def demand_weight(event_i, event_j):
    """Proxy for 'number of students wanting both electives' (handover
    S3.6): no real joint-registration data exists, so the documented
    fallback is the smaller of the two courses' own historical-enrollment
    headcount estimates -- a joint audience can never exceed the smaller
    class. Both events' headcount_source are surfaced by the caller so
    real-vs-fallback is reported per handover's instruction."""
    return min(event_i["estimated_headcount"], event_j["estimated_headcount"])


def build_elective_demand_edges(elective_pools, events_by_id, backlog_demand, review_flags):
    """Pairwise soft-conflict edges within each elective pool, weighted by
    demand_weight() and boosted for courses with upcoming backlog retakes
    (handover S3.7: backlog priority is its own additive term; implemented
    here as a per-course boost on any clash penalty that course is party to,
    since a clash is more costly for a course specific backlog students are
    waiting to retake -- see README for this design choice)."""
    edges = []
    seen_pairs = set()
    backlog_by_course = defaultdict(int)
    for (degree, discipline, code), count in backlog_demand.items():
        backlog_by_course[code] += count

    for program_key, event_ids in elective_pools.items():
        unique_ids = sorted(set(event_ids))
        for idx_a in range(len(unique_ids)):
            for idx_b in range(idx_a + 1, len(unique_ids)):
                a, b = unique_ids[idx_a], unique_ids[idx_b]
                pair = (a, b) if a < b else (b, a)
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                ev_a, ev_b = events_by_id[a], events_by_id[b]
                if ev_a["course_code"] == ev_b["course_code"]:
                    continue  # same course's own lecture/tutorial/lab never "compete"
                base_weight = demand_weight(ev_a, ev_b)
                boost = backlog_by_course.get(ev_a["course_code"], 0) + backlog_by_course.get(ev_b["course_code"], 0)
                edges.append({
                    "event_a": a, "event_b": b,
                    "program": program_key,
                    "base_weight": base_weight,
                    "backlog_boost": boost,
                    # integer, not float: CP-SAT's Add() (used by
                    # diversity.py to cap total cost) rejects float
                    # coefficients outright, so every objective weight in
                    # this pipeline is kept as an int from the start.
                    "weight": round(base_weight * (1 + boost / 10.0)),
                })
    return edges


# courses.json's own free-text "discipline" field (as seen on PE-category
# events after flat/discipline-only category resolution) -> the ONE BTech
# program it unambiguously belongs to. Built by inspecting the discipline
# strings conflict_graph's elective pools actually produce; a label left
# OUT on purpose (a compound/cross-listed one like "CSE - DSAI/MT", or a
# service-department label like "CY"/"MA"/"PH" that is never itself a
# BTech program) is flagged by build_credit_coverage_requirements below,
# never guessed.
BTECH_DISCIPLINE_TO_PROGRAM = {
    "CSE": "Computer Science and Engineering",
    "DS": "Data Science and Artificial Intelligence",
    "DSAI": "Data Science and Artificial Intelligence",
    "EE": "Electrical Engineering",
    "ECE": "Electronics & Communication Engineering",
    "MSME": "Materials Science and Metallurgical Engineering",
    "ME": "Mechanical Engineering",
    "MT": "Mechatronics Engineering",
}


def build_credit_coverage_requirements(data, elective_pools, events_by_id, review_flags):
    """BUG2 fix: real per-program credit-minimum requirements, each paired
    with the actual pool of elective events that could satisfy it, for
    cpsat_model.py's credit-coverage soft term (replacing the old
    "credit_minimum_shortfall_risk" term, which never looked at credits or
    master_curriculum.json at all -- it was just the elective-demand clash
    variable reweighted by stratum).

    SCOPE, STATED HONESTLY: this is implemented for BTech programs' PE and
    OE categories only (14 of the ~100 possible program/category pairs
    across all 37 programs), because that is as far as the data will
    support it without guessing:
      - master_curriculum.json gives a clean per-program credit minimum for
        every program (see scripts/parse_curriculum_md.py), but PE/OE/LA are
        explicitly POOLS with no fixed course list anywhere in the source
        document (same for the old PDF) -- so resolve_program_categories
        can never tag a PE/OE/LA event with a specific full program key via
        the master document. The only per-event signal available for these
        is courses.json's own free-text "discipline" field, which:
          * for OE is moot -- OE is explicitly cross-disciplinary ("taken
            from parent or other disciplines", handover category 2.1), so
            every BTech student's OE pool is the SAME degree-wide pool
            (elective_pools["BTech::(flat)"]), not a per-program one;
          * for PE is only usable where the discipline string maps
            unambiguously to one BTech program (BTECH_DISCIPLINE_TO_PROGRAM
            above) -- a compound label like "CSE - DSAI/MT" is cross-listed
            across programs and is excluded, flagged, not assigned to one;
          * for MSc/MTech/PhD, the SAME discipline string is shared across
            sibling programs with no further field to disambiguate (e.g.
            "CY" is both MSc Chemistry's and PhD Chemistry's discipline) --
            there is no way to split it without inventing a rule the data
            doesn't support, so those three degrees are left out of this
            term entirely and flagged as out of scope, not approximated.
      - LA is excluded for the same reason as PE for MSc/MTech/PhD, and for
        BTech specifically there turned out to be no LA-tagged event in any
        elective pool at all (LA courses resolve via flat_fallback with no
        discipline split), so an LA requirement could never be matched to a
        BTech-program-specific pool either -- left out, same principle.
    """
    master = data.get("master_curriculum", {})
    requirements = []
    unmapped_discipline_pools = set()

    for program_key, entry in master.items():
        if program_key == "_meta" or entry.get("degree") != "BTech":
            continue
        cats = entry.get("overall_category_credits", {})
        program_name = entry["program_name"]

        if "OE" in cats:
            oe_events = [
                e for e in elective_pools.get("BTech::(flat)", [])
                if events_by_id[e].get("program_categories", {}).get("BTech::(flat)", {}).get("category") == "OE"
            ]
            requirements.append({
                "program": program_key, "category": "OE",
                "required_credits": cats["OE"], "event_ids": oe_events,
            })
            if not oe_events:
                review_flags.append({
                    "program": program_key, "category": "OE",
                    "reason": "credit-minimum coverage: no OE-category event resolved in the degree-wide OE pool; required credits cannot be met by any currently known event",
                    "required_credits": cats["OE"],
                })

        if "PE" in cats:
            pe_pool_key = next(
                (f"(discipline-only)::{d}" for d, p in BTECH_DISCIPLINE_TO_PROGRAM.items()
                 if p == program_name and f"(discipline-only)::{d}" in elective_pools),
                None,
            )
            pe_events = []
            if pe_pool_key:
                pe_events = [
                    e for e in elective_pools[pe_pool_key]
                    if events_by_id[e].get("program_categories", {}).get(pe_pool_key, {}).get("category") == "PE"
                ]
            requirements.append({
                "program": program_key, "category": "PE",
                "required_credits": cats["PE"], "event_ids": pe_events,
            })
            if not pe_events:
                review_flags.append({
                    "program": program_key, "category": "PE",
                    "reason": "credit-minimum coverage: no PE-category event resolved for this program's own discipline pool; required credits cannot be met by any currently known event",
                    "required_credits": cats["PE"], "pe_pool_key": pe_pool_key,
                })

    for key in elective_pools:
        if key in ("BTech::(flat)", "PhD::(flat)") or not key.startswith("(discipline-only)::"):
            continue
        disc = key.split("::", 1)[1]
        if disc not in BTECH_DISCIPLINE_TO_PROGRAM:
            unmapped_discipline_pools.add(disc)
    if unmapped_discipline_pools:
        review_flags.append({
            "reason": "credit-minimum coverage: these elective-pool discipline labels are cross-listed across programs or belong to a non-BTech-program service department; excluded from the per-program check rather than guessed",
            "discipline_pools": sorted(unmapped_discipline_pools),
        })
    review_flags.append({
        "reason": "credit-minimum coverage term covers BTech PE/OE only (see build_credit_coverage_requirements docstring for exactly why MSc/MTech/PhD and LA are out of scope given the data, not approximated)",
    })
    return requirements


def build(data, review_flags):
    """Top-level entry: data_loader.load_all()'s result -> conflict structure."""
    events = data["events"]
    events_by_id = {e["event_id"]: e for e in events}
    hard_groups = build_hard_groups(events, review_flags)
    elective_pools = build_elective_pools(events, review_flags)
    elective_edges = build_elective_demand_edges(elective_pools, events_by_id, data["backlog_demand"], review_flags)
    credit_coverage_requirements = build_credit_coverage_requirements(data, elective_pools, events_by_id, review_flags)
    return {
        "events_by_id": events_by_id,
        "hard_groups": hard_groups,
        "elective_pools": elective_pools,
        "elective_edges": elective_edges,
        "credit_coverage_requirements": credit_coverage_requirements,
    }


if __name__ == "__main__":
    import data_loader

    data = data_loader.load_all()
    review_flags = []
    graph = build(data, review_flags)
    print(f"Hard groups: {len(graph['hard_groups'])}")
    sizes = sorted((len(v) for v in graph["hard_groups"].values()), reverse=True)
    print(f"Largest hard groups (event count): {sizes[:10]}")
    print(f"Elective pools: {len(graph['elective_pools'])}")
    print(f"Elective-demand edges: {len(graph['elective_edges'])}")
    print(f"New review flags from conflict_graph: {len(review_flags)}")
    with open(os.path.join(os.path.dirname(__file__), "data", "conflict_graph_review_flags.json"), "w", encoding="utf-8") as f:
        json.dump(review_flags, f, indent=2, ensure_ascii=False)
