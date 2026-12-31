"""
Phase 1 (handover S3.1): a single CP-SAT model that assigns a time-slot code
(one of slot_codes.py's atoms) to every event, subject to:

  HARD  -- no two events in the same strict-curriculum group share a grid
            cell; no two events taught by the same instructor share a cell;
            lecture/tutorial events never exceed the institute's total
            general-purpose room count at any one cell (the aggregate
            room-capacity-by-category assumption flagged in the handover and
            in README -- rooms.json carries no room "type", so this is a
            single pool, not per-category; labs get a time but are excluded,
            matching Phase 2's own scope).

  SOFT  -- additive, named, weighted terms (handover S3.5/S3.8/S3.12: "sum of
            independently-named weighted terms, so a new term is additive").
            v1 has: elective-demand clashes (headcount-weighted), backlog
            boost (folded into the same edge weight by conflict_graph.py),
            credit-minimum SHORTFALL RISK (the elective-demand clash
            variables reweighted per handover's "unusually high" instruction
            -- kept as its own term because demand-clash avoidance is useful
            on its own, but it is NOT credit arithmetic: it never reads a
            single credit number), and credit-minimum COVERAGE SHORTFALL
            (_add_credit_coverage_term -- the real fix: an actual
            required-vs-attainable credit comparison against
            master_curriculum.json, scoped to BTech PE/OE -- see that
            method's and conflict_graph.build_credit_coverage_requirements's
            docstrings for why MSc/MTech/PhD and LA are out of scope given
            the data, not approximated). Faculty preference and re-run
            stability are wired as optional hooks, OFF by default (handover
            S3.5(5)/S3.12), so adding them later needs no restructuring.
"""
from collections import defaultdict

from ortools.sat.python import cp_model

import conflict_graph
import slot_codes

# "Unusually high" relative to typical headcount-scaled demand weights
# (tens to a few hundred) -- an explicit, documented choice, not derived
# from the handover doc (which names no number).
CREDIT_SHORTFALL_MULTIPLIER = 50

# Same spirit as CREDIT_SHORTFALL_MULTIPLIER above, roughly half its size
# because this term's shortfall units are HALF-credits (see
# _add_credit_coverage_term), so the raw numbers are already about 2x
# bigger for the same real credit shortfall.
CREDIT_COVERAGE_MULTIPLIER = 25

PATTERN_BY_TYPE = {"lecture": "spread", "tutorial": "spread", "lab": "block"}


def build_event_candidates(events, review_flags):
    """event_id -> list of candidate session-lists (each a list of 1-2 atom
    dicts from slot_codes.candidate_atoms)."""
    candidates = {}
    for event in events:
        pattern = PATTERN_BY_TYPE[event["type"]]
        cands = slot_codes.candidate_atoms(event["weekly_periods"], pattern)
        if not cands:
            review_flags.append({
                "event": event["event_id"],
                "reason": f"no valid slot-code candidates for weekly_periods={event['weekly_periods']} pattern={pattern}",
            })
        candidates[event["event_id"]] = cands
    return candidates


class Phase1Model:
    """Builds the CP-SAT model once; solve() can be called repeatedly with
    extra constraints/hints layered on (diversity.py's no-good-cut loop)."""

    def __init__(self, data, graph, review_flags, previous_assignment=None, previous_weight=0.0,
                 enable_curriculum=True, enable_faculty=True, enable_room=True, enable_objective=True):
        self.data = data
        self.graph = graph
        self.events_by_id = graph["events_by_id"]
        self.review_flags = review_flags
        self.candidates = build_event_candidates(data["events"], review_flags)
        self.num_rooms = len(data["rooms"])

        self.model = cp_model.CpModel()
        self.chosen = {}  # event_id -> list of BoolVar, one per candidate
        self.cells_covered = {}  # event_id -> list of set(cells), aligned with chosen
        self._build_choice_vars()

        self.occupies_expr = self._build_occupancy_exprs()
        self._course_occ_cache = {}
        # Each hard-constraint family can be switched off independently --
        # used by diagnose_infeasibility() to identify which one is binding
        # (handover S3.11: never auto-relax, but DO report which is at fault).
        if enable_curriculum:
            self._add_hard_curriculum_constraints()
        if enable_faculty:
            self._add_hard_faculty_constraints()
        if enable_room:
            self._add_hard_room_aggregate_constraint()

        self.objective_terms = {}  # name -> list of (BoolVar/expr, weight)
        if enable_objective:
            self._add_elective_demand_term()
            self._add_credit_coverage_term()
            if previous_assignment and previous_weight:
                self._add_stability_term(previous_assignment, previous_weight)
            self._set_objective()

    def _build_choice_vars(self):
        for event_id, cands in self.candidates.items():
            if not cands:
                self.chosen[event_id] = []
                self.cells_covered[event_id] = []
                continue
            bools = []
            cell_sets = []
            for k, session_list in enumerate(cands):
                b = self.model.NewBoolVar(f"choice[{event_id}][{k}]")
                bools.append(b)
                cells = set()
                for atom in session_list:
                    cells.update(atom["cells"])
                cell_sets.append(cells)
            self.model.AddExactlyOne(bools)
            self.chosen[event_id] = bools
            self.cells_covered[event_id] = cell_sets

    def _build_occupancy_exprs(self):
        """event_id -> {cell: LinearExpr} for cells any candidate could cover."""
        occupies = {}
        for event_id, bools in self.chosen.items():
            cell_sets = self.cells_covered[event_id]
            by_cell = defaultdict(list)
            for k, cells in enumerate(cell_sets):
                for c in cells:
                    by_cell[c].append(bools[k])
            occupies[event_id] = {c: cp_model.LinearExpr.Sum(v) for c, v in by_cell.items()}
        return occupies

    def _occ(self, event_id, cell):
        return self.occupies_expr.get(event_id, {}).get(cell, 0)

    def _course_occ(self, course_code, batch_event_ids, cell):
        """OR of a course's batch events' occupancy at one cell, cached.

        WHY: a course split into parallel batches (data_loader.py's
        headcount-driven batching) is still ONE course meeting as far as a
        student's own curriculum is concerned -- the whole point of
        batching is that all sections meet at (possibly) the same time in
        different rooms. The strict-curriculum hard constraint ("this
        cohort can only do one course at a time") must therefore see a
        course's batches as a single unit, not as that many independent
        events that would wrongly forbid them from coinciding. Standard
        boolean-OR linearization: y <= sum(x_i) and x_i <= y for each i."""
        if len(batch_event_ids) == 1:
            return self._occ(batch_event_ids[0], cell)
        key = (course_code, cell)
        if key in self._course_occ_cache:
            return self._course_occ_cache[key]
        batch_terms = [self._occ(e, cell) for e in batch_event_ids]
        batch_terms = [t for t in batch_terms if not isinstance(t, int)]
        if not batch_terms:
            self._course_occ_cache[key] = 0
            return 0
        y = self.model.NewBoolVar(f"course_occ[{course_code}][{cell}]")
        self.model.Add(y <= cp_model.LinearExpr.Sum(batch_terms))
        for t in batch_terms:
            self.model.Add(t <= y)
        self._course_occ_cache[key] = y
        return y

    def _add_no_overlap_for_group(self, event_ids, label):
        event_ids = [e for e in event_ids if self.candidates.get(e)]
        if len(event_ids) < 2:
            return
        batches_by_course = defaultdict(list)
        for e in event_ids:
            batches_by_course[self.events_by_id[e]["course_code"]].append(e)
        if len(batches_by_course) < 2:
            return  # only one distinct course (just its own batches): nothing to separate
        all_cells = set()
        for e in event_ids:
            for cells in self.cells_covered[e]:
                all_cells.update(cells)
        for cell in all_cells:
            terms = [self._course_occ(code, evs, cell) for code, evs in batches_by_course.items()]
            terms = [t for t in terms if not isinstance(t, int)]
            if terms:
                self.model.Add(cp_model.LinearExpr.Sum(terms) <= 1)

    def _add_hard_curriculum_constraints(self):
        for key, event_ids in self.graph["hard_groups"].items():
            self._add_no_overlap_for_group(event_ids, label=f"curriculum{key}")

    def _add_hard_faculty_constraints(self):
        by_instructor = defaultdict(list)
        for event in self.data["events"]:
            instructor = event.get("instructor")
            if instructor:
                by_instructor[instructor].append(event["event_id"])
        for instructor, event_ids in by_instructor.items():
            unique_courses = {self.events_by_id[e]["course_code"] for e in event_ids}
            if len(unique_courses) < 2:
                continue  # same course's own lecture/tutorial/lab: never a real double-booking
            self._add_no_overlap_for_group(event_ids, label=f"faculty:{instructor}")

    def _add_hard_room_aggregate_constraint(self):
        """Lecture/tutorial events only (handover S3.1/S3.3): at every grid
        cell, the number scheduled must not exceed the total room count.
        Single pool, not per room-type -- rooms.json has no type field; see
        README for why this is the flagged simplification, not the final
        per-category design the handover anticipates revisiting."""
        room_events = [e["event_id"] for e in self.data["events"] if e["type"] in ("lecture", "tutorial")]
        all_cells = set()
        for e in room_events:
            for cells in self.cells_covered.get(e, []):
                all_cells.update(cells)
        for cell in all_cells:
            terms = [self._occ(e, cell) for e in room_events]
            terms = [t for t in terms if not isinstance(t, int)]
            if terms:
                self.model.Add(cp_model.LinearExpr.Sum(terms) <= self.num_rooms)

    def _clash_var(self, event_a, event_b, label):
        """BoolVar forced to 1 whenever a and b share any occupied cell
        (linear OR-indicator, standard CP-SAT idiom); left free to be 0
        otherwise, so the objective's minimization naturally keeps it 0
        whenever a feasible non-overlapping choice exists."""
        if not self.candidates.get(event_a) or not self.candidates.get(event_b):
            return None
        shared_cells = set(c for cells in self.cells_covered[event_a] for c in cells) & \
                       set(c for cells in self.cells_covered[event_b] for c in cells)
        if not shared_cells:
            return None  # structurally impossible to overlap -- no var needed
        clash = self.model.NewBoolVar(f"clash[{label}]")
        for cell in shared_cells:
            oa, ob = self._occ(event_a, cell), self._occ(event_b, cell)
            if isinstance(oa, int) or isinstance(ob, int):
                continue
            self.model.Add(oa + ob - 1 <= clash)
        return clash

    def _add_elective_demand_term(self):
        """Named term 1: demand-weighted elective clashes (handover S3.6),
        with the backlog boost conflict_graph.py already folded into each
        edge's weight (S3.7), PLUS named term 2: credit-minimum shortfall
        risk (S3.5's 'unusually high' penalty), approximated by reweighting
        the SAME clash indicator per the stratum weight of the cohorts it
        affects (see module docstring and README for why this is an
        approximation rather than an exact per-student simulation)."""
        demand_terms = []
        credit_terms = []
        for edge in self.graph["elective_edges"]:
            clash = self._clash_var(edge["event_a"], edge["event_b"], f"{edge['event_a']}~{edge['event_b']}")
            if clash is None:
                continue
            demand_terms.append((clash, edge["weight"]))

            ev_a, ev_b = self.events_by_id[edge["event_a"]], self.events_by_id[edge["event_b"]]
            program = edge["program"].split("::")[0] if "::" in edge["program"] else edge["program"]
            semesters = (ev_a.get("semesters") or []) + (ev_b.get("semesters") or [])
            sem = semesters[0] if semesters else None
            s_weight = conflict_graph.stratum_weight(program, sem)
            # Integer by construction (stratum_weight returns an int; CREDIT_
            # SHORTFALL_MULTIPLIER is an int) -- CP-SAT's Add() (used by
            # diversity.py to cap total cost near-optimal) rejects float
            # coefficients, so nothing in this pipeline's objective may be one.
            credit_terms.append((clash, int(s_weight * CREDIT_SHORTFALL_MULTIPLIER)))

        self.objective_terms["elective_demand_clash"] = demand_terms
        self.objective_terms["credit_minimum_shortfall_risk"] = credit_terms

    def _pick_coverage_reps(self, event_ids):
        """One schedulable event per distinct course_code -- a course's
        credit value is a COURSE property (repeated identically on its own
        lecture/tutorial/lab events), so counting more than one of them
        toward the same requirement would double-count that course's
        credits."""
        by_course = {}
        for e in event_ids:
            if not self.candidates.get(e):
                continue
            code = self.events_by_id[e]["course_code"]
            if code not in by_course or self.events_by_id[e]["type"] == "lecture":
                by_course[code] = e
        return list(by_course.values())

    def _add_credit_coverage_term(self):
        """Named term 3 (BUG2 fix): a REAL credit-arithmetic coverage check,
        not a relabeled clash penalty. For each
        conflict_graph.build_credit_coverage_requirements() entry (program,
        category, required_credits, candidate pool events), introduce a
        fresh boolean z_e per candidate event meaning "this elective's
        credits count toward the requirement," forbid z_e + z_f > 1 for any
        pair that structurally clashes (reusing _clash_var -- the SAME
        overlap test the elective-demand term uses), and penalize
        max(0, required_credits - sum(z_e * credit_e)).

        Because z_e has no other constraint on it, minimizing the resulting
        shortfall variable makes CP-SAT itself search for the best
        achievable NON-CLASHING subset of that cohort's electives given the
        actual schedule it is building -- i.e. the number really reflects
        "could this cohort, in the schedule CP-SAT is choosing right now,
        reach its credit minimum," not a student-choice simulation (no
        attempt is made to model which individual student picks what, or
        registration limits on a given elective -- see conflict_graph's
        docstring for exactly which programs/categories this covers, since
        PE/OE/LA are pools with no fixed course list and MSc/MTech/PhD
        electives cannot be attributed to one specific program from the
        data available).

        Credits are scaled by HALF_UNIT so half-credit course values (e.g.
        1.5, 22.5) stay exact integers -- CP-SAT's Add() rejects floats."""
        HALF_UNIT = 2
        coverage_terms = []
        for req in self.graph.get("credit_coverage_requirements", []):
            reps = self._pick_coverage_reps(req["event_ids"])
            required_half = int(round(req["required_credits"] * HALF_UNIT))
            label = f"{req['program']}::{req['category']}"
            z_vars = {e: self.model.NewBoolVar(f"covers[{label}][{e}]") for e in reps}
            for i in range(len(reps)):
                for j in range(i + 1, len(reps)):
                    clash = self._clash_var(reps[i], reps[j], f"coverage:{label}:{reps[i]}~{reps[j]}")
                    if clash is not None:
                        self.model.Add(z_vars[reps[i]] + z_vars[reps[j]] <= 2 - clash)
            shortfall = self.model.NewIntVar(0, required_half, f"shortfall[{label}]")
            if reps:
                attainable = cp_model.LinearExpr.WeightedSum(
                    [z_vars[e] for e in reps],
                    [int(round((self.events_by_id[e].get("credits") or 0) * HALF_UNIT)) for e in reps],
                )
                self.model.Add(shortfall >= required_half - attainable)
            else:
                self.model.Add(shortfall == required_half)
            weight = conflict_graph.stratum_weight("BTech") * CREDIT_COVERAGE_MULTIPLIER
            coverage_terms.append((shortfall, weight))
        self.objective_terms["credit_minimum_coverage_shortfall"] = coverage_terms

    def _add_stability_term(self, previous_assignment, weight):
        """Optional, OFF by default (handover S3.12): minimize change from a
        previous semester's timetable. previous_assignment: {event_id: atom
        code string}. Wired but not invoked by the v1 pipeline run."""
        terms = []
        for event_id, prev_code in previous_assignment.items():
            cands = self.candidates.get(event_id)
            if not cands:
                continue
            for k, session_list in enumerate(cands):
                codes = {a["code"] for a in session_list}
                if prev_code not in codes:
                    terms.append((self.chosen[event_id][k], weight))
        self.objective_terms["stability_from_previous"] = terms

    def total_cost_terms(self):
        """Every (expr, weight) pair across all named objective terms --
        exposed so diversity.py can cap their weighted sum ("stay
        near-optimal") while replacing the model's objective with a
        diversity-maximizing one for rounds 2-5."""
        all_terms = []
        for terms in self.objective_terms.values():
            all_terms.extend(terms)
        return all_terms

    def total_cost_expr(self):
        all_terms = self.total_cost_terms()
        if not all_terms:
            return 0
        return cp_model.LinearExpr.WeightedSum([t for t, _ in all_terms], [w for _, w in all_terms])

    def _set_objective(self):
        all_terms = self.total_cost_terms()
        if all_terms:
            self.model.Minimize(cp_model.LinearExpr.WeightedSum(
                [t for t, _ in all_terms], [w for _, w in all_terms]
            ))

    def solve(self, time_limit_s=60, num_workers=8, extra_hints=None):
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = time_limit_s
        solver.parameters.num_search_workers = num_workers
        if extra_hints:
            extra_hints(self.model)
        status = solver.Solve(self.model)
        return status, solver

    def extract_assignment(self, solver):
        """{event_id: {"atom_codes": [...], "cells": [...]}}"""
        assignment = {}
        for event_id, bools in self.chosen.items():
            cands = self.candidates[event_id]
            if not cands:
                continue
            for k, b in enumerate(bools):
                if solver.Value(b):
                    session_list = cands[k]
                    assignment[event_id] = {
                        "atom_codes": [a["code"] for a in session_list],
                        "cells": sorted(self.cells_covered[event_id][k]),
                    }
                    break
        return assignment

def diagnose_infeasibility(data, graph, probe_time_limit_s=20):
    """Handover S3.11: never auto-relax a hard constraint -- instead report
    which family (curriculum clash / faculty availability / room capacity)
    is binding, by rebuilding the model with each OTHER family switched off
    and re-solving. Credit-minimum cannot itself cause infeasibility here
    (it is a pure soft cost), so diagnosis starts directly at the three hard
    families. A family that still fails to solve even alone is the binding
    one; a human decides how to resolve it (e.g. split an over-full cohort,
    hire more faculty for a slot, add rooms) -- this function only reports."""
    report = {}
    configs = {
        "curriculum_only": dict(enable_curriculum=True, enable_faculty=False, enable_room=False),
        "faculty_only": dict(enable_curriculum=False, enable_faculty=True, enable_room=False),
        "room_only": dict(enable_curriculum=False, enable_faculty=False, enable_room=True),
    }
    for name, flags in configs.items():
        flags_review = []
        probe_model = Phase1Model(data, graph, flags_review, enable_objective=False, **flags)
        status, solver = probe_model.solve(time_limit_s=probe_time_limit_s)
        report[name] = solver.StatusName(status)
    return report
