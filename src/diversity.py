"""
Top-5 meaningfully diverse near-optimal timetables (handover S3.10), on top
of the Phase-1 CP-SAT model.

WHAT WAS SIMPLIFIED (stated explicitly, per the handover's own instruction
for when a full port isn't done): this is NOT a port of DiversiTree
(Ahanor & Medal 2022, arXiv:2204.03822). DiversiTree does diversity-aware
*tree search* -- it steers branching decisions inside the search itself so
diverse solutions are found together, efficiently, without re-solving from
scratch each time. Reimplementing that over OR-Tools CP-SAT's search
internals is a substantial undertaking on its own and out of proportion for
one term in a larger pipeline.

What this module does instead, which is the closest reasonable
approximation: solve once for the true optimum, then repeat solve_one_more()
up to 4 more times, each time (a) capping the total objective cost at (or
near) the best-found cost -- "near-optimal" -- and (b) replacing the
objective with "maximize Hamming distance from every previous solution's
event-to-slot-code choices" -- "meaningfully diverse". This is a plain
iterative no-good/distance-maximizing loop, not a no-good-cut loop in the
narrow sense (it does not simply forbid repeats; it actively rewards
difference), but it is a much simpler mechanism than DiversiTree's own, and
is presented here as exactly that -- a stand-in, not an equivalent.
"""
from ortools.sat.python import cp_model

from cpsat_model import Phase1Model


def _candidate_index_matching(candidates, atom_codes):
    """Which candidate index (if any) in `candidates` has exactly the same
    set of atom codes as a previous solution's choice for this event."""
    target = set(atom_codes)
    for k, session_list in enumerate(candidates):
        if {a["code"] for a in session_list} == target:
            return k
    return None


def generate_diverse_solutions(data, graph, review_flags, num_solutions=5,
                                near_optimal_slack=0.0, time_limit_s=60):
    """Returns a list of up to num_solutions dicts:
    {"assignment": {...}, "cost": float, "status": str}
    in order (solution 1 is the true optimum). Fewer than num_solutions are
    returned if the solver cannot find further distinct feasible solutions
    within time_limit_s -- reported via review_flags, not papered over."""
    solutions = []

    base_model = Phase1Model(data, graph, review_flags)
    status, solver = base_model.solve(time_limit_s=time_limit_s)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        review_flags.append({"reason": "Phase 1 base solve was not optimal/feasible", "status": solver.StatusName(status)})
        return solutions

    best_cost = int(round(solver.ObjectiveValue()))
    assignment = base_model.extract_assignment(solver)
    solutions.append({"assignment": assignment, "cost": best_cost, "status": solver.StatusName(status)})

    # All objective weights are built as plain ints (conflict_graph.py and
    # cpsat_model.py both round to int at construction) specifically so this
    # cap works: CP-SAT's Add() rejects float coefficients/bounds outright.
    cost_cap = best_cost + int(round(near_optimal_slack))

    for round_idx in range(1, num_solutions):
        model = Phase1Model(data, graph, review_flags)
        cost_terms = model.total_cost_terms()
        if cost_terms:
            cost_expr = cp_model.LinearExpr.WeightedSum([t for t, _ in cost_terms], [w for _, w in cost_terms])
            model.model.Add(cost_expr <= cost_cap)

        diversity_terms = []
        for event_id, cands in model.candidates.items():
            if not cands:
                continue
            for prev in solutions:
                prev_info = prev["assignment"].get(event_id)
                if not prev_info:
                    continue
                k_prev = _candidate_index_matching(cands, prev_info["atom_codes"])
                if k_prev is None:
                    continue
                # reward NOT repeating this previous solution's choice
                for k, b in enumerate(model.chosen[event_id]):
                    if k != k_prev:
                        diversity_terms.append(b)

        if not diversity_terms:
            review_flags.append({"reason": f"diversity round {round_idx+1}: no diversity terms available (degenerate model); stopping early"})
            break

        model.model.Maximize(cp_model.LinearExpr.Sum(diversity_terms))
        status, solver = model.solve(time_limit_s=time_limit_s)
        if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            review_flags.append({"reason": f"diversity round {round_idx+1} infeasible/unsolved within time limit; returning fewer than {num_solutions} solutions", "status": solver.StatusName(status)})
            break

        new_assignment = model.extract_assignment(solver)
        actual_cost = sum(solver.Value(t) * w if not isinstance(t, int) else t * w for t, w in cost_terms) if cost_terms else 0
        solutions.append({"assignment": new_assignment, "cost": actual_cost, "status": solver.StatusName(status)})

    return solutions


def diversity_distance(assignment_a, assignment_b):
    """Count of events whose chosen atom codes differ -- the simple
    Hamming-style measure this module optimizes toward, exposed so
    validate.py / a report can confirm the returned solutions are in fact
    distinct from each other, not just claimed to be."""
    diff = 0
    for event_id, info_a in assignment_a.items():
        info_b = assignment_b.get(event_id)
        if info_b is None or set(info_a["atom_codes"]) != set(info_b["atom_codes"]):
            diff += 1
    return diff


if __name__ == "__main__":
    import data_loader
    import conflict_graph

    data = data_loader.load_all()
    review_flags = []
    graph = conflict_graph.build(data, review_flags)
    solutions = generate_diverse_solutions(data, graph, review_flags, num_solutions=5)
    print(f"Solutions found: {len(solutions)}")
    for i, sol in enumerate(solutions):
        print(f"  #{i+1}: cost={sol['cost']}, status={sol['status']}")
    for i in range(len(solutions)):
        for j in range(i + 1, len(solutions)):
            d = diversity_distance(solutions[i]["assignment"], solutions[j]["assignment"])
            print(f"  distance(#{i+1}, #{j+1}) = {d} events differ")
