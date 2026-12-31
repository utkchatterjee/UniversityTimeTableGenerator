"""
Independent re-check of a produced solution against every HARD constraint,
from scratch, without trusting the CP-SAT solver's own feasibility claim
(handover's own instruction for this file: "never trust the solver's own
feasibility claim uncritically"). This module knows nothing about how the
assignment was built -- it only looks at the final (event -> cells, room)
data and re-derives whether the rules in handover S3.5 actually hold.

Checked here:
  - no two DIFFERENT courses in the same strict-curriculum group share a cell
    (same-course batches are explicitly allowed to coincide -- see
    cpsat_model.py's _course_occ docstring for why)
  - no instructor is double-booked across different courses
  - at every cell, scheduled lecture/tutorial events never exceed the total
    room count (the aggregate constraint) AND, more precisely, every
    lecture/tutorial event that Phase 2 claims a room for actually got a
    room whose capacity covers its headcount, and no room is double-booked
Not checked here (soft, not correctness bugs): elective-demand clashes,
credit-minimum shortfall, backlog weighting -- those are objective terms,
not pass/fail rules.
"""
from collections import defaultdict


def check_curriculum_groups(hard_groups, events_by_id, assignment):
    problems = []
    for key, event_ids in hard_groups.items():
        cell_to_courses = defaultdict(set)
        for e in event_ids:
            info = assignment.get(e)
            if not info:
                continue
            course = events_by_id[e]["course_code"]
            for cell in info["cells"]:
                cell_to_courses[cell].add(course)
        for cell, courses in cell_to_courses.items():
            if len(courses) > 1:
                problems.append({
                    "type": "curriculum_clash", "group": list(key), "cell": cell,
                    "courses": sorted(courses),
                })
    return problems


def check_faculty(events, events_by_id, assignment):
    problems = []
    by_instructor = defaultdict(list)
    for e in events:
        if e.get("instructor"):
            by_instructor[e["instructor"]].append(e["event_id"])
    for instructor, event_ids in by_instructor.items():
        cell_to_courses = defaultdict(set)
        for e in event_ids:
            info = assignment.get(e)
            if not info:
                continue
            course = events_by_id[e]["course_code"]
            for cell in info["cells"]:
                cell_to_courses[cell].add(course)
        for cell, courses in cell_to_courses.items():
            if len(courses) > 1:
                problems.append({
                    "type": "faculty_double_booking", "instructor": instructor, "cell": cell,
                    "courses": sorted(courses),
                })
    return problems


def check_room_aggregate(events, assignment, num_rooms):
    problems = []
    cell_counts = defaultdict(int)
    for e in events:
        if e["type"] not in ("lecture", "tutorial"):
            continue
        info = assignment.get(e["event_id"])
        if not info:
            continue
        for cell in info["cells"]:
            cell_counts[cell] += 1
    for cell, count in cell_counts.items():
        if count > num_rooms:
            problems.append({"type": "room_aggregate_exceeded", "cell": cell, "count": count, "num_rooms": num_rooms})
    return problems


def check_room_assignment(events_by_id, rooms, room_assignment):
    """Re-derive, from the final room_assignment alone, that: every
    (room, cell) pair is used at most once, and every assigned room's
    capacity actually covers the event's estimated headcount."""
    problems = []
    cell_room_to_events = defaultdict(list)
    for event_id, occurrences in room_assignment.items():
        for occ in occurrences:
            cell_room_to_events[(occ["cell"], occ["room"])].append(event_id)
            room = rooms.get(occ["room"])
            headcount = events_by_id[event_id]["estimated_headcount"]
            if room and room["capacity"] < headcount:
                problems.append({
                    "type": "room_capacity_violated", "event": event_id, "room": occ["room"],
                    "capacity": room["capacity"], "headcount": headcount,
                })
    for (cell, room), event_ids in cell_room_to_events.items():
        if len(set(event_ids)) > 1:
            problems.append({"type": "room_double_booked", "cell": cell, "room": room, "events": sorted(set(event_ids))})
    return problems


def check_lab_room_free(events, room_assignment):
    """Handover's explicit scope decision: labs get a time slot but NO
    room. Flag it (as a bug in the pipeline, not a scheduling problem) if a
    lab somehow acquired one."""
    problems = []
    for e in events:
        if e["type"] == "lab" and e["event_id"] in room_assignment:
            problems.append({"type": "lab_incorrectly_given_room", "event": e["event_id"]})
    return problems


def validate(data, graph, assignment, room_assignment):
    """Run every check; returns a flat list of problem dicts (empty means
    every hard rule verified clean). This is the thing to trust, not the
    solver's OPTIMAL/FEASIBLE status string."""
    events = data["events"]
    events_by_id = graph["events_by_id"]
    problems = []
    problems += check_curriculum_groups(graph["hard_groups"], events_by_id, assignment)
    problems += check_faculty(events, events_by_id, assignment)
    problems += check_room_aggregate(events, assignment, len(data["rooms"]))
    problems += check_room_assignment(events_by_id, data["rooms"], room_assignment)
    problems += check_lab_room_free(events, room_assignment)
    return problems


if __name__ == "__main__":
    import data_loader
    import conflict_graph
    import cpsat_model
    import room_matching

    data = data_loader.load_all()
    review_flags = []
    graph = conflict_graph.build(data, review_flags)
    model = cpsat_model.Phase1Model(data, graph, review_flags)
    status, solver = model.solve(time_limit_s=60)
    assignment = model.extract_assignment(solver)
    room_flags = []
    room_assignment = room_matching.solve(data, assignment, room_flags)

    problems = validate(data, graph, assignment, room_assignment)
    print(f"Phase 1 status: {solver.StatusName(status)}, objective: {solver.ObjectiveValue()}")
    print(f"Validation problems found: {len(problems)}")
    for p in problems[:20]:
        print(p)
