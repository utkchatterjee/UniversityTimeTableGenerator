"""
End-to-end pipeline entry point (handover S7, deliverable 3): load data,
build the conflict graph, run Phase 1 + diversity search for the top-5
timetables, run Phase 2 room matching on each, independently validate each,
and write everything to JSON under src/output/<ISO-timestamp>/, so a re-run
never silently overwrites (and so destroys) a previous run's output.
src/output/latest/ is kept as a plain copy (not a symlink -- those need
elevated privileges on Windows, where this project runs) of the most
recent run, for anything that just wants "the current result" without
caring about the timestamp.

Run: python main.py
"""
import datetime
import json
import os
import shutil
import time

import conflict_graph
import data_loader
import room_matching
import slot_codes
import validate
from diversity import generate_diverse_solutions

OUTPUT_ROOT = os.path.join(os.path.dirname(__file__), "output")
LATEST_DIR = os.path.join(OUTPUT_ROOT, "latest")


def cells_to_meetings(cells):
    """[(day_index,period_index), ...] (as the atom's cell list) rendered as
    human-readable {day, start, end} dicts for the JSON output."""
    meetings = []
    for cell in sorted(cells):
        day_idx, period_idx = slot_codes.cell_to_day_period(cell)
        period = slot_codes.period_info(period_idx)
        meetings.append({"day": slot_codes.DAYS[day_idx], "start": period["start"], "end": period["end"]})
    return meetings


def build_output_timetable(data, graph, solution, room_assignment):
    events_by_id = graph["events_by_id"]
    timetable = []
    for event_id, info in solution["assignment"].items():
        event = events_by_id[event_id]
        rooms_for_event = {r["cell"]: r["room"] for r in room_assignment.get(event_id, [])}
        timetable.append({
            "event_id": event_id,
            "course_code": event["course_code"],
            "course_name": event["course_name"],
            "type": event["type"],
            "instructor": event["instructor"],
            "programs": event["programs"],
            "semesters": event["semesters"],
            "discipline": event["discipline"],
            "estimated_headcount": event["estimated_headcount"],
            "headcount_source": event["headcount_source"],
            "slot_codes": info["atom_codes"],
            "meetings": [
                {**m, "room": rooms_for_event.get(slot_codes.cell_index(
                    slot_codes.DAYS.index(m["day"]),
                    slot_codes.period_index_for_start(m["start"]),
                ))}
                for m in cells_to_meetings(info["cells"])
            ],
        })
    timetable.sort(key=lambda e: e["event_id"])
    return timetable


def main(num_solutions=5, time_limit_s=60):
    run_id = datetime.datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
    OUTPUT_DIR = os.path.join(OUTPUT_ROOT, run_id)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    t0 = time.time()

    review_flags = []
    data = data_loader.load_all()
    review_flags.extend(data["review_flags"])
    graph = conflict_graph.build(data, review_flags)

    solutions = generate_diverse_solutions(data, graph, review_flags, num_solutions=num_solutions, time_limit_s=time_limit_s)
    print(f"Phase 1 + diversity: {len(solutions)} solution(s) in {time.time() - t0:.2f}s")

    all_problems = []
    for idx, solution in enumerate(solutions, start=1):
        room_flags = []
        room_assignment = room_matching.solve(data, solution["assignment"], room_flags)
        problems = validate.validate(data, graph, solution["assignment"], room_assignment)
        all_problems.append({"solution": idx, "problems": problems, "room_flags": room_flags})

        timetable = build_output_timetable(data, graph, solution, room_assignment)
        out_path = os.path.join(OUTPUT_DIR, f"timetable_{idx}.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump({
                "solution_rank": idx,
                "objective_cost": solution["cost"],
                "solver_status": solution["status"],
                "validation_problems": len(problems),
                "events": timetable,
            }, f, indent=2, ensure_ascii=False)
        print(f"  Solution {idx}: cost={solution['cost']}, status={solution['status']}, "
              f"validation problems={len(problems)}, room flags={len(room_flags)} -> {out_path}")

    with open(os.path.join(OUTPUT_DIR, "review_flags.json"), "w", encoding="utf-8") as f:
        json.dump(review_flags, f, indent=2, ensure_ascii=False)
    with open(os.path.join(OUTPUT_DIR, "validation_report.json"), "w", encoding="utf-8") as f:
        json.dump(all_problems, f, indent=2, ensure_ascii=False)

    if os.path.exists(LATEST_DIR):
        shutil.rmtree(LATEST_DIR)
    shutil.copytree(OUTPUT_DIR, LATEST_DIR)

    print(f"Total review flags across the whole pipeline: {len(review_flags)}")
    print(f"Done in {time.time() - t0:.2f}s. Output in {OUTPUT_DIR} (also copied to {LATEST_DIR})")


if __name__ == "__main__":
    main()
