"""
Phase 2 (handover S3.1): assign specific ROOMS to lecture/tutorial events
only, given Phase 1's frozen time-slot assignment. Lab events keep their
Phase-1 time slot but get no room here -- a deliberate scope decision
(departments handle lab-room logistics themselves), not a gap.

A grid cell's room pool is independent of every other cell (a room freed up
at 9:30 is irrelevant to who used it at 8:30), so this is 40 small,
independent bipartite-matching problems rather than one big one -- exactly
the "separate, smaller matching problem" the handover calls for. Each is
solved with CP-SAT (point 9: CP-SAT for BOTH phases, not a greedy heuristic),
feasibility-first: minimize the count of events that get no room at all,
which the aggregate constraint in Phase 1 bounds in number but NOT in
capacity-fit, so a residual leftover here is possible and is reported, never
hidden (validate.py re-checks this independently).
"""
from collections import defaultdict

from ortools.sat.python import cp_model

import slot_codes


def events_by_cell(events_by_id, assignment):
    """cell -> [event_id, ...] for lecture/tutorial events occupying it."""
    by_cell = defaultdict(list)
    for event_id, info in assignment.items():
        event = events_by_id[event_id]
        if event["type"] not in ("lecture", "tutorial"):
            continue
        for cell in info["cells"]:
            by_cell[cell].append(event_id)
    return by_cell


def match_cell(event_ids, events_by_id, rooms, time_limit_s=5):
    """One cell's room assignment. Returns {event_id: room_code} for those
    that could be matched; event_ids absent from the result got no room."""
    room_codes = list(rooms.keys())
    model = cp_model.CpModel()
    assign = {}
    feasible_rooms_for = {}
    for e in event_ids:
        headcount = events_by_id[e]["estimated_headcount"]
        feasible = [r for r in room_codes if rooms[r]["capacity"] >= headcount]
        feasible_rooms_for[e] = feasible
        for r in feasible:
            assign[(e, r)] = model.NewBoolVar(f"assign[{e}][{r}]")

    unmet = {}
    for e in event_ids:
        terms = [assign[(e, r)] for r in feasible_rooms_for[e]]
        unmet[e] = model.NewBoolVar(f"unmet[{e}]")
        if terms:
            model.Add(cp_model.LinearExpr.Sum(terms) + unmet[e] == 1)
        else:
            model.Add(unmet[e] == 1)

    for r in room_codes:
        terms = [assign[(e, r)] for e in event_ids if (e, r) in assign]
        if terms:
            model.Add(cp_model.LinearExpr.Sum(terms) <= 1)

    # Feasibility first, then prefer the tightest-fitting room (least wasted
    # capacity) among ties -- a reasonable secondary preference, not a
    # handover requirement.
    waste_terms = []
    for (e, r), var in assign.items():
        waste = rooms[r]["capacity"] - events_by_id[e]["estimated_headcount"]
        waste_terms.append((var, waste))

    model.Minimize(
        cp_model.LinearExpr.WeightedSum([unmet[e] for e in event_ids], [1_000_000] * len(event_ids))
        + cp_model.LinearExpr.WeightedSum([v for v, _ in waste_terms], [w for _, w in waste_terms])
    )

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    status = solver.Solve(model)

    result = {}
    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for (e, r), var in assign.items():
            if solver.Value(var):
                result[e] = r
    return result, status


def solve(data, assignment, review_flags, time_limit_s_per_cell=5):
    """Phase 1's assignment -> {event_id: room_code} for every lecture/
    tutorial event that could be matched. Anything unmatched is flagged with
    enough detail (cell, headcount, largest available room) for a human to
    act on, per the project's flag-don't-guess convention."""
    events_by_id = {e["event_id"]: e for e in data["events"]}
    rooms = data["rooms"]
    by_cell = events_by_cell(events_by_id, assignment)

    room_assignment = {}
    for cell, event_ids in by_cell.items():
        matched, status = match_cell(event_ids, events_by_id, rooms, time_limit_s_per_cell)
        room_assignment.update({(cell, e): r for e, r in matched.items()})
        unmatched = [e for e in event_ids if e not in matched]
        for e in unmatched:
            day, period = slot_codes.cell_to_day_period(cell)
            largest = max((info["capacity"] for info in rooms.values()), default=0)
            review_flags.append({
                "event": e,
                "reason": "no room could be matched at this cell (capacity-fit infeasible, not just a count issue)",
                "cell": cell, "day_index": day, "period_index": period,
                "estimated_headcount": events_by_id[e]["estimated_headcount"],
                "largest_room_capacity": largest,
            })

    # Re-key by event_id -> list of {cell, room} (an event can occupy >1
    # cell, e.g. a 3-period lecture spread across 3 days; each occurrence
    # gets its own room, which may differ day to day).
    by_event = defaultdict(list)
    for (cell, event_id), room in room_assignment.items():
        by_event[event_id].append({"cell": cell, "room": room})
    return dict(by_event)


if __name__ == "__main__":
    import data_loader
    import conflict_graph
    import cpsat_model

    data = data_loader.load_all()
    review_flags = []
    graph = conflict_graph.build(data, review_flags)
    model = cpsat_model.Phase1Model(data, graph, review_flags)
    status, solver = model.solve(time_limit_s=60)
    assignment = model.extract_assignment(solver)

    room_flags = []
    room_assignment = solve(data, assignment, room_flags)
    print(f"Lecture/tutorial events matched to a room: {len(room_assignment)}")
    print(f"Room-matching review flags: {len(room_flags)}")
