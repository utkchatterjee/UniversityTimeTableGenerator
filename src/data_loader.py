"""
Load every backend data source into one in-memory model of "events" --
(course, event-type) pairs the solver schedules -- plus the per-program
category resolution and demand/backlog numbers the objective needs.

Backend files (courses.json, offerings_2026-27-odd.json, rooms.json) are
stable per the handover doc and read as-is. master_curriculum.json is this
project's own derived file (see scripts/parse_curriculum_pdf.py). Everything
this module cannot resolve with real data is flagged into review_flags
rather than guessed -- the project's own stated convention (see
build_backend.py's docstring and the handover doc throughout).
"""
import json
import os
from collections import OrderedDict, defaultdict

import openpyxl

FILES_DIR = os.path.join(os.path.dirname(__file__), "..", "files")
DATA_DIR = os.path.join(os.path.dirname(__file__), "data")

COURSES_PATH = os.path.join(FILES_DIR, "courses.json")
OFFERINGS_PATH = os.path.join(FILES_DIR, "offerings_2026-27-odd.json")
ROOMS_PATH = os.path.join(FILES_DIR, "rooms.json")
HISTORY_XLSX_PATH = os.path.join(FILES_DIR, "Synthetic_Academic_History_v2.xlsx")
MASTER_CURRICULUM_PATH = os.path.join(DATA_DIR, "master_curriculum.json")

RUNNING_STATUSES = {"confirmed", "declared"}

# courses.json's flat category -> this project's normalized bucket, used for
# the credit-minimum soft constraint and for deciding compulsory vs elective
# conflict handling. TC/Prep/NCN are not in the handover's IC/PL/PC/PE/OE/LA
# taxonomy; mapped to the closest sensible bucket and flagged as encountered.
CATEGORY_BUCKET = {
    "IC": "CORE", "PL": "CORE", "PC": "CORE",
    "PE": "ELECTIVE", "OE": "ELECTIVE",
    "LA": "LA",
    "NC": "NONGRADED", "NCN": "NONGRADED",
    "TC": "THESIS",
    "Prep": "OTHER",
}

DEGREE_NORM = {"BTech": "BTech", "MSc": "MSc", "MTech": "MTech", "PhD": "PhD"}


def load_courses():
    with open(COURSES_PATH, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=OrderedDict)


def load_offerings():
    with open(OFFERINGS_PATH, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=OrderedDict)


def load_rooms():
    with open(ROOMS_PATH, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=OrderedDict)


def load_master_curriculum():
    if not os.path.exists(MASTER_CURRICULUM_PATH):
        return {}
    with open(MASTER_CURRICULUM_PATH, encoding="utf-8") as f:
        return json.load(f, object_pairs_hook=OrderedDict)


def load_enrollment_estimates():
    """Course Code -> headcount, counted directly from Student_Academic_Data:
    one row per student per course, so counting rows for exactly the
    upcoming-odd-semester cohort gives each course's real current headcount,
    not a historical proxy. "Currently in the upcoming odd semester" is
    identified the same way the workbook's own Notes sheet defines it
    (Sem No. == 2*Year - 1, Semester type == 'Odd') -- Year is the student's
    current year, so this selects each student's own current-term row.

    A course with no rows here (first-time elective, no prior offering) has
    no real-data estimate; the caller falls back to a discipline average or
    a generic default and flags it, per the handover's "report clearly which
    courses got real vs. fallback" instruction (S3.6).

    NOTE on the number actually used downstream: Course_F_Summary's "First
    attempts (graded)" column was tried first and rejected -- it is a
    multi-year CUMULATIVE total (e.g. 1260 for a course run every semester
    for years), not a single section's headcount, and plugging it in
    directly produced nonsense room requirements (a "lecture" needing a
    1260-seat room). This per-current-semester count is the right scale."""
    wb = openpyxl.load_workbook(HISTORY_XLSX_PATH, data_only=True, read_only=True)
    ws = wb["Student_Academic_Data"]
    rows = ws.iter_rows(values_only=True)
    header = next(rows)
    col = {name: i for i, name in enumerate(header)}
    estimates = defaultdict(int)
    for r in rows:
        year, sem_no, sem_type, code = r[col["Year"]], r[col["Sem No."]], r[col["Semester type"]], r[col["Course Code"]]
        if not code or year is None or sem_no is None:
            continue
        if sem_type == "Odd" and sem_no == 2 * year - 1:
            estimates[code] += 1
    wb.close()
    return dict(estimates)


def load_backlog_demand():
    """(Degree, discipline, Course Code) -> upcoming backlog-retake count.

    NOTE (flagged): the handover doc names this source as the
    "Timetable_Backlog_Demand" sheet; the actual workbook has no sheet by
    that exact name. "Timetable_Demand_Upcoming" is the sheet that holds the
    same kind of number (backlog retakes upcoming, per course/discipline) and
    is used here instead -- a naming drift between the handover doc and the
    delivered file, not a data problem."""
    wb = openpyxl.load_workbook(HISTORY_XLSX_PATH, data_only=True, read_only=True)
    ws = wb["Timetable_Demand_Upcoming"]
    rows = ws.iter_rows(values_only=True)
    header = next(rows)
    col = {name: i for i, name in enumerate(header)}
    demand = {}
    for r in rows:
        code = r[col["Course Code"]]
        if not code:
            continue
        key = (r[col["Degree"]], r[col["discipline"]], code)
        demand[key] = demand.get(key, 0) + (r[col["Backlog retakes (upcoming)"]] or 0)
    wb.close()
    return demand


def _split_code_aliases(code):
    """'MAL403/IC105' -> ['MAL403', 'IC105']; 'CSL100' -> ['CSL100']."""
    return [c.strip() for c in code.split("/") if c.strip()]


def resolve_program_categories(courses, master_curriculum, review_flags):
    """For every (course, program) pair, resolve its category.

    Resolution order (handover S3.4: "defer to the master document for
    per-program categorization wherever the two could conflict"):
      1. master_curriculum's named IC/PL/PC/THESIS list for that program, by
         any of the course's slash-separated code aliases.
      2. courses.json's own flat `categories` list (fallback; flagged, since
         it cannot distinguish per-program differences when a course serves
         more than one program with different flat categories listed).

    Returns {course_code: {program_name_or_degree_key: {"category": str,
    "bucket": str, "source": "master_doc"|"flat_fallback"}}}.
    """
    # Build a reverse index: course code alias -> [(program_key, category), ...]
    code_to_program_category = defaultdict(list)
    for program_key, entry in master_curriculum.items():
        for cat, rows in entry.get("named_courses_by_category", {}).items():
            base_cat = cat.split("/")[0] if cat not in ("IC", "PL", "PC", "THESIS") else cat
            for row in rows:
                code = row.get("code")
                if code:
                    code_to_program_category[code].append((program_key, cat))

    resolved = {}
    for code, info in courses.items():
        resolved[code] = {}
        aliases = _split_code_aliases(code)
        flat_categories = info.get("categories", [])
        programs = info.get("programs", [])

        master_hits = []
        for alias in aliases:
            master_hits.extend(code_to_program_category.get(alias, []))

        if master_hits:
            for program_key, cat in master_hits:
                bucket = CATEGORY_BUCKET.get(cat, "OTHER")
                resolved[code][program_key] = {"category": cat, "bucket": bucket, "source": "master_doc"}

        # Fallback for any declared program not covered by a master-doc hit.
        covered_degrees = {pk.split("::")[0] for pk in resolved[code]}
        for program in programs:
            if program in covered_degrees:
                continue
            if len(flat_categories) == 1:
                cat = flat_categories[0]
                bucket = CATEGORY_BUCKET.get(cat, "OTHER")
                resolved[code][f"{program}::(flat)"] = {"category": cat, "bucket": bucket, "source": "flat_fallback"}
            elif len(flat_categories) > 1:
                review_flags.append({
                    "course": code, "program": program,
                    "reason": "multiple flat categories in courses.json and no master-doc entry for this program; cannot disambiguate",
                    "flat_categories": flat_categories,
                })
            else:
                review_flags.append({
                    "course": code, "program": program,
                    "reason": "no category found in master document or courses.json for this program",
                })

        if not programs:
            # courses.json carries no Program for this row at all (its own
            # "semester_source" note says so for these -- a pre-existing
            # data gap, not something to invent). The course still needs to
            # participate in elective-demand pooling, so fall back to a
            # discipline-keyed pseudo-program instead of dropping it
            # entirely; flagged so it is visibly excluded from any hard
            # curriculum group (no program/semester to build one from).
            review_flags.append({
                "course": code,
                "reason": "courses.json has no Program/Semester for this course; cannot place it in any hard curriculum group. Falling back to a discipline-keyed elective pool if its flat category is PE/OE/LA.",
                "discipline": info.get("discipline"),
                "flat_categories": flat_categories,
            })
            if len(flat_categories) == 1:
                cat = flat_categories[0]
                bucket = CATEGORY_BUCKET.get(cat, "OTHER")
                resolved[code][f"(discipline-only)::{info.get('discipline')}"] = {
                    "category": cat, "bucket": bucket, "source": "discipline_fallback_no_program",
                }
        elif not master_hits:
            review_flags.append({
                "course": code,
                "reason": "course not found in master curriculum document at all (per handover S3.4, likely a placeholder or newly-added course)",
                "programs": programs,
            })
    return resolved


def build_events(courses, offerings, review_flags, enrollment_estimates, discipline_degree_defaults, batch_target_capacity):
    """One event per (course, lecture|tutorial|lab) with weekly period count
    > 0, for every offering whose status is confirmed/declared. needs_review
    offerings are excluded and flagged (handover's own rule: never guess a
    missing category).

    A lecture/tutorial whose estimated headcount exceeds batch_target_capacity
    (the SMALLEST room's capacity, not the largest -- see load_all, it
    guarantees any one room can seat a batch rather than only the
    institute's single biggest hall, which there is only one of) is split
    into multiple parallel BATCH events (handover's own
    offerings schema anticipates this -- parse_venue's "batches" list in
    build_backend.py). Batches share an instructor (no per-batch-instructor
    data exists; flagged) and are deliberately NOT forced apart in time by
    the hard curriculum constraint -- running at the same time in different
    rooms is the whole point of batching; cpsat_model.py's course-level OR
    aggregation (see its docstring) is what makes that distinction. Lab
    events are not batch-split: Phase 2 never assigns them a room anyway
    (handover's own scope decision), so an oversized lab headcount has no
    room-capacity consequence here and is left to the department."""
    events = []
    for code, offering in offerings.items():
        if offering["status"] not in RUNNING_STATUSES:
            if offering["status"] == "needs_review":
                review_flags.append({"course": code, "reason": "offering status is needs_review; excluded from scheduling"})
            continue
        course = courses.get(code)
        if course is None:
            review_flags.append({"course": code, "reason": "in offerings.json but missing from courses.json"})
            continue
        ltp = course.get("ltp")
        if not ltp:
            review_flags.append({"course": code, "reason": "no L-T-P on record; no events generated"})
            continue

        headcount, hc_source = estimate_headcount(code, course, enrollment_estimates, discipline_degree_defaults, review_flags)

        for kind, hours in (("lecture", ltp["l"]), ("tutorial", ltp["t"]), ("lab", ltp["p"])):
            if not hours:
                continue
            periods = max(1, round(hours))
            if hours == 0.5:
                review_flags.append({"course": code, "reason": "tutorial hours = 0.5 (fractional); modeled as 1 weekly period"})

            n_batches = 1
            if kind in ("lecture", "tutorial") and batch_target_capacity and headcount > batch_target_capacity:
                n_batches = -(-headcount // batch_target_capacity)  # ceil div
                review_flags.append({
                    "course": code, "reason": f"{kind} headcount ({headcount}) exceeds the batch-sizing target ({batch_target_capacity}, the smallest room's capacity); split into {n_batches} parallel batches",
                })
            batch_headcount = -(-headcount // n_batches)  # ceil div, even split

            for b in range(n_batches):
                suffix = f"::batch{b+1}" if n_batches > 1 else ""
                events.append({
                    "event_id": f"{code}::{kind}{suffix}",
                    "course_code": code,
                    "course_name": course.get("name"),
                    "type": kind,
                    "weekly_periods": periods,
                    "instructor": offering.get("instructor"),
                    "discipline": course.get("discipline"),
                    "programs": course.get("programs", []),
                    "semesters": course.get("semesters", []),
                    "flat_categories": course.get("categories", []),
                    "credits": course.get("credits", {}).get("value"),
                    "estimated_headcount": batch_headcount,
                    "headcount_source": hc_source,
                    "batch_of": n_batches,
                })
    return events


def estimate_headcount(code, course, enrollment_estimates, discipline_degree_defaults, review_flags):
    """Per-course headcount estimate (handover S3.3), used both for batch
    splitting above and for Phase 2's room-capacity matching.
    Primary source: current-odd-semester registration counts from
    Student_Academic_Data (see load_enrollment_estimates -- this is real
    current-cohort data, not a historical proxy, for any course that has
    prior-offering history). Fallback: the median real headcount among
    courses in the same (degree, discipline) pair; if none exists either, a
    fixed generic default -- flagged either way, per the handover's explicit
    "report clearly which courses got real vs. fallback" rule."""
    for alias in _split_code_aliases(code):
        if alias in enrollment_estimates:
            return enrollment_estimates[alias], "current_semester_registration_count"

    programs = course.get("programs", []) or ["Unknown"]
    discipline = course.get("discipline") or "Unknown"
    for program in programs:
        default = discipline_degree_defaults.get((program, discipline))
        if default:
            review_flags.append({
                "course": code, "reason": "no historical enrollment data; used discipline-average fallback headcount",
                "fallback_headcount": default,
            })
            return default, "discipline_average_fallback"

    review_flags.append({
        "course": code, "reason": "no historical enrollment data and no discipline average; used generic fallback headcount",
        "fallback_headcount": 40,
    })
    return 40, "generic_fallback"


def compute_discipline_degree_defaults(enrollment_estimates, courses):
    """Median known headcount per (degree, discipline), for events with no
    direct historical data of their own."""
    buckets = defaultdict(list)
    for code, count in enrollment_estimates.items():
        course = courses.get(code)
        if not course:
            continue
        discipline = course.get("discipline")
        for program in course.get("programs", []):
            buckets[(program, discipline)].append(count)
    defaults = {}
    for key, counts in buckets.items():
        counts.sort()
        defaults[key] = counts[len(counts) // 2]
    return defaults


def load_all():
    """Convenience entry point: load everything and assemble events +
    category resolution + headcount estimates in one pass. Returns a dict
    with every piece the downstream modules need, plus the combined
    review_flags list (also written to data/loader_review_flags.json)."""
    review_flags = []
    courses = load_courses()
    offerings = load_offerings()
    rooms = load_rooms()
    master_curriculum = load_master_curriculum()
    enrollment_estimates = load_enrollment_estimates()
    backlog_demand = load_backlog_demand()

    discipline_defaults = compute_discipline_degree_defaults(enrollment_estimates, courses)
    # Batch-sizing target is the SMALLEST room's capacity, not the largest:
    # sizing to the one 310-seat hall would produce batches only that one
    # room can fit, so two batches needing a big room at the same cell could
    # never both be matched in Phase 2. Sizing to the smallest guarantees
    # every batch fits in any room in the inventory.
    batch_target_capacity = min((r["capacity"] for r in rooms.values()), default=0)
    events = build_events(courses, offerings, review_flags, enrollment_estimates, discipline_defaults, batch_target_capacity)
    categories = resolve_program_categories(courses, master_curriculum, review_flags)

    for event in events:
        event["program_categories"] = categories.get(event["course_code"], {})

    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, "loader_review_flags.json"), "w", encoding="utf-8") as f:
        json.dump(review_flags, f, indent=2, ensure_ascii=False)

    return {
        "courses": courses,
        "offerings": offerings,
        "rooms": rooms,
        "master_curriculum": master_curriculum,
        "events": events,
        "backlog_demand": backlog_demand,
        "review_flags": review_flags,
    }


if __name__ == "__main__":
    data = load_all()
    print(f"Events: {len(data['events'])}")
    by_type = defaultdict(int)
    for e in data["events"]:
        by_type[e["type"]] += 1
    print("By type:", dict(by_type))
    print(f"Review flags: {len(data['review_flags'])}")
    sources = defaultdict(int)
    for e in data["events"]:
        sources[e["headcount_source"]] += 1
    print("Headcount sources:", dict(sources))
