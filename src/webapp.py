"""
Local web UI: a "Generate Timetables" button that runs the real pipeline
(main.main(), unchanged) and shows the result, plus an edit screen to add a
new course or remove an existing one before generating. Doing nothing and
clicking Generate uses the data already on disk -- add/remove just mutate
files/courses.json and files/offerings_<term>.json directly (the same files
every other script in this project already reads), so a later run (web UI
or `python main.py` from the command line) sees the change too.

A course only produces scheduled events if it has BOTH a courses.json entry
and a matching offerings.json entry with status "confirmed"/"declared"
(data_loader.build_events() iterates offerings, not courses, so a course
with no offerings row is silently never scheduled -- not a bug here, just
why "add a course" below writes to both files, not one).

Safety net: the first time this app touches either file it saves a
pristine copy (files/courses.json.original.json /
files/offerings_<term>.json.original.json). "Reset to original data"
restores both from that copy.

Run (from src/): python webapp.py
Then open http://127.0.0.1:5000/
"""
import json
import os
import re
import shutil

from flask import Flask, jsonify, render_template, request

import data_loader
import main as pipeline_main
import render_timetable

app = Flask(__name__)

COURSES_PATH = data_loader.COURSES_PATH
OFFERINGS_PATH = data_loader.OFFERINGS_PATH
COURSES_BACKUP_PATH = COURSES_PATH + ".original.json"
OFFERINGS_BACKUP_PATH = OFFERINGS_PATH + ".original.json"

CODE_RE = re.compile(r"^([A-Z]{2})([A-Z])(\d)(\d{2})$")


def _read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _write_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def ensure_backup():
    """Save a pristine copy of courses.json/offerings.json the first time
    this app runs against them, so edits made here are always reversible."""
    if not os.path.exists(COURSES_BACKUP_PATH):
        shutil.copyfile(COURSES_PATH, COURSES_BACKUP_PATH)
    if not os.path.exists(OFFERINGS_BACKUP_PATH):
        shutil.copyfile(OFFERINGS_PATH, OFFERINGS_BACKUP_PATH)


def compute_code_fields(code):
    """Best-effort only -- nothing in the live pipeline reads code_fields
    (render_timetable.py's own docstring notes it's already unreliable on
    slash-aliased codes); kept purely so an added course's courses.json
    entry has the same shape as every other entry."""
    base = code.split("/")[0]
    m = CODE_RE.match(base)
    if not m:
        return {"valid_format": False, "discipline_prefix": None, "nature": None, "level_digit": None}
    prefix, nature, level, _rest = m.groups()
    return {"valid_format": True, "discipline_prefix": prefix, "nature": nature, "level_digit": level}


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/courses", methods=["GET"])
def list_courses():
    courses = _read_json(COURSES_PATH)
    offerings = _read_json(OFFERINGS_PATH)
    rows = []
    for code, c in sorted(courses.items()):
        rows.append({
            "code": code,
            "name": c.get("name"),
            "discipline": c.get("discipline"),
            "programs": c.get("programs", []),
            "semesters": c.get("semesters", []),
            "categories": c.get("categories", []),
            "credits": (c.get("credits") or {}).get("value"),
            "instructor": (offerings.get(code) or {}).get("instructor"),
            "status": (offerings.get(code) or {}).get("status"),
            "placeholder_pending_approval": c.get("placeholder_pending_approval", False),
        })
    return jsonify(rows)


@app.route("/api/courses", methods=["POST"])
def add_course():
    body = request.get_json(force=True)
    code = (body.get("code") or "").strip().upper()
    if not code:
        return jsonify({"error": "Course code is required."}), 400

    courses = _read_json(COURSES_PATH)
    offerings = _read_json(OFFERINGS_PATH)
    if code in courses or code in offerings:
        return jsonify({"error": f"Course code {code} already exists. Remove it first if you want to replace it."}), 400

    try:
        l = float(body.get("l") or 0)
        t = float(body.get("t") or 0)
        p = float(body.get("p") or 0)
        credits = float(body.get("credits") or (l + t + p / 2))
    except (TypeError, ValueError):
        return jsonify({"error": "L, T, P and Credits must be numbers."}), 400

    programs = [p.strip() for p in (body.get("programs") or []) if p.strip()]
    semesters = [str(s).strip() for s in (body.get("semesters") or []) if str(s).strip()]
    category = (body.get("category") or "").strip()
    name = (body.get("name") or "").strip()
    discipline = (body.get("discipline") or "").strip() or None

    if not name:
        return jsonify({"error": "Course name is required."}), 400
    if not category:
        return jsonify({"error": "A category (IC/PL/PC/PE/OE/LA/NC/NCN/TC/Prep) is required."}), 400

    ensure_backup()

    courses[code] = {
        "name": name,
        "ltp": {"l": l, "t": t, "p": p} if (l or t or p) else None,
        "credits": {"value": credits, "raw": credits},
        "discipline": discipline,
        "programs": programs,
        "semesters": semesters,
        "categories": [category],
        "code_fields": compute_code_fields(code),
        "placeholder_pending_approval": True,
        "semester_source": "web_ui_added",
    }
    _write_json(COURSES_PATH, courses)

    status = (body.get("status") or "confirmed").strip()
    if status not in ("confirmed", "declared", "needs_review"):
        status = "confirmed"
    offerings[code] = {
        "status": status,
        "instructor": (body.get("instructor") or "").strip() or None,
        "venue": {"lecture": None, "tutorial": None, "lab": None},
    }
    _write_json(OFFERINGS_PATH, offerings)

    return jsonify({"ok": True, "code": code})


@app.route("/api/courses/<code>", methods=["DELETE"])
def remove_course(code):
    ensure_backup()
    courses = _read_json(COURSES_PATH)
    offerings = _read_json(OFFERINGS_PATH)
    removed = False
    if code in courses:
        del courses[code]
        _write_json(COURSES_PATH, courses)
        removed = True
    if code in offerings:
        del offerings[code]
        _write_json(OFFERINGS_PATH, offerings)
        removed = True
    if not removed:
        return jsonify({"error": f"{code} not found."}), 404
    return jsonify({"ok": True})


@app.route("/api/reset", methods=["POST"])
def reset_to_original():
    if not (os.path.exists(COURSES_BACKUP_PATH) and os.path.exists(OFFERINGS_BACKUP_PATH)):
        return jsonify({"error": "No backup exists yet -- nothing has been changed."}), 400
    shutil.copyfile(COURSES_BACKUP_PATH, COURSES_PATH)
    shutil.copyfile(OFFERINGS_BACKUP_PATH, OFFERINGS_PATH)
    return jsonify({"ok": True})


@app.route("/api/generate", methods=["POST"])
def generate():
    try:
        pipeline_main.main(num_solutions=5, time_limit_s=60)
    except Exception as exc:  # surface the real pipeline error to the UI instead of a bare 500
        return jsonify({"error": str(exc)}), 500
    return jsonify({"ok": True})


@app.route("/timetable")
def timetable():
    latest_timetable_1 = os.path.join(pipeline_main.LATEST_DIR, "timetable_1.json")
    if not os.path.exists(latest_timetable_1):
        return "<p style='font-family:sans-serif;color:#64748b;padding:24px'>No timetable generated yet -- click \"Generate Timetables\".</p>"
    return render_timetable.render_from_path(latest_timetable_1)


if __name__ == "__main__":
    app.run(debug=False, threaded=True)
