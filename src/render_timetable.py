"""
Render solved timetable JSON files (output/latest/timetable_*.json) as a
single self-contained, filterable HTML page: a button bar to switch between
all discovered solutions, each shown as a fixed day x period grid (the same
40-cell grid Phase 1 schedules against) with every scheduled meeting as a
small two-layer card, plus client-side filters (degree, branch, year, room,
free-text search) -- plain JS, no server, so the result is one static file
you just open in a browser.

Year is `conflict_graph.btech_year_for_semester(sem)` = ceil(sem/2) applied
to every event's own `semesters`, not just BTech's: checked against
master_curriculum.json directly, BTech is 8 semesters (4 years), MSc and
MTech are both 4 semesters (2 years) -- the same ceil(sem/2) mapping lines
up with the expected shape in all three (confirmed, not assumed: BTech Y1 =
IC courses common to every branch; Y2 = branch-specific PC + LA; Y3/Y4 =
PE/OE electives -- and MSc/MTech's own 2-year structure is Y1 = core, Y2 =
electives/thesis the same way). PhD has 0 semesters anywhere in
master_curriculum.json -- there's no semester numbering to compute a year
from at all, so a PhD event's year is genuinely "Unknown" here, not a gap
to guess at.

The Year *filter*, though, is per-program -- "BTech Y1" and "MTech Y1" are
two different options, never pooled under one bare "Y1", because they are
two different cohorts of students even though the formula above computes
the same year number for both. Each dropdown option is a (program, year)
pair (`build_degree_year_tags`), e.g. "BTech Y1", "MSc Y2", "(none) -
Unknown year" -- an event offered to more than one program (e.g. a joint
IC course with programs=['BTech','MSc']) gets one tag per program it
belongs to, so it shows up under each program's own Year filter correctly.

Two displayed "discipline" values are genuinely different things in the
source data (confirmed by inspecting courses.json / master_curriculum.json /
the backlog-demand sheet directly, not assumed):
  - branch(es): courses.json's own `discipline` field, split on '&' / '/' /
    ' and ' (conflict_graph.normalize_disciplines), expanded for 'All'. This
    is the set of student branches whose curriculum requires this slot --
    e.g. MAL403/IC105 ("CS&DS&EE&ECE&MT&MA") is a Maths-numbered course that
    is compulsory for CSE/DSAI/EE/ECE/MT/MA students alike, and the backlog
    sheet itself records backlog counts keyed by (degree, BRANCH, course),
    e.g. ('BTech','CSE','EEL101') -- a CSE student's backlog in an
    EE-numbered course, discipline='CSE' there, confirming this field means
    the student's branch, not the teaching department.
  - dept/category tag: the SAME raw `discipline` string, unsplit, exactly as
    courses.json stores it. For a single-branch course this reads the same
    as the branch; for a joint/IC course it is the literal joint label
    courses.json uses to tag/categorize the course. There is no separate,
    reliably-populated "teaching department" field in the dataset (the one
    candidate, courses.json's code_fields.discipline_prefix, is None for
    every slash-aliased code such as "MAL403/IC105" or "MML204/ME151"), so
    this raw tag is the honest stand-in for "another perspective" on the
    course -- flagged here rather than guessed.

Backlog checkmark: data_loader.load_backlog_demand() keys are
(Degree, branch, base course code) -> upcoming backlog-retake count. Looked
up against the event's own branch list (not the raw tag) and every
slash-separated code alias, since that is the dimension the sheet itself
uses.

Open PE electives (confirmed, not guessed): every courses.json course tagged
category 'PE' with no Program/Semester of its own (38 of 43 PE courses; the
other 5 are PhD electives that DO carry programs=['PhD']) is, per the user,
a BTech elective open to any 3rd/4th-year student -- there is no single
fixed semester to show. Displayed as programs=['BTech'], years=[3,4], and an
"open elective" label instead of a blank "(none) sem ?". This fallback is
scoped to exactly that case (category=='PE' AND no program of its own); PC
events with the same blank programs/semesters (CSP352, ECL503 -- 3 events,
a separate and still-unexplained data gap) and LA electives (18 events) are
left as "(none)"/"?" rather than guessed into the same bucket.

Run (from src/): python render_timetable.py [timetable.json] [out.html]
With no arguments: reads output/latest/timetable_1.json (and every sibling
output/latest/timetable_*.json), writes output/latest/timetable_1.html.
"""
import glob
import json
import os
import re
import sys
from collections import defaultdict

import conflict_graph
import data_loader
import slot_codes

DEFAULT_IN = os.path.join(os.path.dirname(__file__), "output", "latest", "timetable_1.json")

TYPE_COLORS = {"lecture": "#2563eb", "tutorial": "#059669", "lab": "#d97706"}


def load_timetable(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _solution_sort_key(path):
    m = re.search(r"timetable_(\d+)\.json$", os.path.basename(path))
    return int(m.group(1)) if m else 999


def discover_timetables(primary_path):
    """Every timetable_*.json next to primary_path, primary_path included
    even if it doesn't match that naming pattern, sorted by solution number."""
    directory = os.path.dirname(primary_path) or "."
    paths = set(glob.glob(os.path.join(directory, "timetable_*.json")))
    if os.path.exists(primary_path):
        paths.add(primary_path)
    return sorted(paths, key=_solution_sort_key)


def build_pe_code_set(courses):
    """Base codes (and aliases) of every courses.json course tagged category
    'PE' with no Program of its own -- see the module docstring's "Open PE
    electives" note."""
    codes = set()
    for code, course in courses.items():
        if course.get("categories") == ["PE"] and not course.get("programs"):
            codes.update(c.strip() for c in code.split("/") if c.strip())
    return codes


def build_disciplines_by_ps(events):
    """(program, semester) -> set of real (non-'All') branch tokens seen in
    this timetable -- mirrors conflict_graph.build_hard_groups's own first
    pass, so an 'All' event expands into the same branches the solver itself
    treated it as clashing with."""
    m = defaultdict(set)
    for event in events:
        disciplines = conflict_graph.normalize_disciplines(event["discipline"])
        if disciplines == ["All"]:
            continue
        for program in event["programs"]:
            for semester in event["semesters"]:
                m[(program, semester)].update(disciplines)
    return m


def expand_branches(event, disciplines_by_ps):
    disciplines = conflict_graph.normalize_disciplines(event["discipline"])
    if disciplines != ["All"]:
        return disciplines
    branches = set()
    for program in event["programs"]:
        for semester in event["semesters"]:
            branches.update(disciplines_by_ps.get((program, semester), set()))
    return sorted(branches) if branches else ["All"]


def compute_years(semesters):
    years = []
    for s in semesters:
        try:
            years.append(conflict_graph.btech_year_for_semester(s))
        except (ValueError, TypeError):
            continue
    return sorted(set(years))


def compute_backlog_count(event, branches, backlog_demand):
    aliases = [c.strip() for c in event["course_code"].split("/") if c.strip()]
    total = 0
    for program in event["programs"]:
        for branch in branches:
            for alias in aliases:
                total += backlog_demand.get((program, branch, alias), 0)
    return total


def build_degree_year_tags(programs, semesters, is_open_pe):
    """Every degree's own Year 1, Year 2, ... is a separate thing -- a BTech
    Year 1 student and an MTech Year 1 student are different cohorts, even
    though both happen to compute to year number 1 via the same ceil(sem/2)
    formula. So the filterable tag is always (program, year), never a bare
    year number -- "BTech::1" and "MTech::1" are distinct, never pooled.

    When a joint event lists more than one program AND the same count of
    semesters, the two lists are positionally paired, not cross-producted --
    checked directly against courses.json: of the 5 courses with >1 program,
    2 (e.g. CSL303/MAL505: programs=['BTech','MSc'], semesters=['5','3'])
    give one semester per program -- BTech's own semester 5, MSc's own
    semester 3, not "either program at either semester". A cross-product
    here invented a nonexistent "MSc Year 3" (caught by checking actual tag
    counts on the real data, not assumed correct). The other 3 give a single
    shared semester for both programs, where a cross-product is the only
    sensible reading (there's no second number to pair positionally)."""
    progs = programs or ["(none)"]
    if is_open_pe:
        return sorted({f"{p}::{y}" for p in progs for y in (3, 4)})
    if not semesters:
        return sorted({f"{p}::unknown" for p in progs})

    if len(progs) > 1 and len(semesters) == len(progs):
        pairs = list(zip(progs, semesters))
    else:
        pairs = [(p, s) for p in progs for s in semesters]

    tags = set()
    for p, s in pairs:
        try:
            tags.add(f"{p}::{conflict_graph.btech_year_for_semester(s)}")
        except (ValueError, TypeError):
            tags.add(f"{p}::unknown")
    return sorted(tags)


def build_event_info(events, backlog_demand, pe_codes):
    """event_id -> {branches, years, programs, semester_label, backlog_count},
    computed once per event (not per meeting -- an event with two weekly
    meetings would otherwise redo this work twice for the same answer)."""
    disciplines_by_ps = build_disciplines_by_ps(events)
    info = {}
    for event in events:
        branches = expand_branches(event, disciplines_by_ps)
        aliases = [c.strip() for c in event["course_code"].split("/") if c.strip()]
        is_open_pe = not event["programs"] and any(a in pe_codes for a in aliases)

        programs = event["programs"] or (["BTech"] if is_open_pe else [])
        if event["semesters"]:
            years = compute_years(event["semesters"])
            semester_label = f"sem {'/'.join(str(s) for s in event['semesters'])}"
        elif is_open_pe:
            years = [3, 4]
            semester_label = "open elective (no fixed semester)"
        else:
            years = []
            semester_label = "sem ?"

        info[event["event_id"]] = {
            "branches": branches,
            "years": years,
            "programs": programs,
            "degree_year_tags": build_degree_year_tags(programs, event["semesters"], is_open_pe),
            "semester_label": semester_label,
            "backlog_count": compute_backlog_count(event, branches, backlog_demand),
        }
    return info


def build_grid(timetable, event_info):
    """day_index -> period_index -> [card, ...], one card per scheduled
    meeting (an event with two weekly meetings contributes two cards, one
    per cell -- matching how the solver itself treats each cell)."""
    grid = {d: {p: [] for p in range(slot_codes.NUM_PERIODS)} for d in range(slot_codes.NUM_DAYS)}
    for event in timetable["events"]:
        info = event_info[event["event_id"]]
        for meeting in event["meetings"]:
            day_idx = slot_codes.DAYS.index(meeting["day"])
            period_idx = slot_codes.period_index_for_start(meeting["start"])
            grid[day_idx][period_idx].append({
                "course_code": event["course_code"],
                "course_name": event["course_name"] or "",
                "type": event["type"],
                "instructor": event["instructor"] or "",
                "room": meeting.get("room") or "",
                "degree": "/".join(info["programs"]) if info["programs"] else "(none)",
                "branches": info["branches"],
                "dept_tag": event["discipline"] or "(none)",
                "years": info["years"],
                "degree_year_tags": info["degree_year_tags"],
                "semester_label": info["semester_label"],
                "headcount": event["estimated_headcount"],
                "backlog_count": info["backlog_count"],
            })
    return grid


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def degree_year_sort_key(tag):
    program, year = tag.split("::", 1)
    return (program == "(none)", program, year == "unknown", int(year) if year.isdigit() else 0)


def degree_year_label(tag):
    program, year = tag.split("::", 1)
    return f"{program} - Unknown year" if year == "unknown" else f"{program} Y{year}"


def render_card(c):
    branches_label = ", ".join(c["branches"])
    years_label = "/".join(f"Y{y}" for y in c["years"]) if c["years"] else "?"
    degree_year_data = "|".join(c["degree_year_tags"])
    if c["backlog_count"] > 0:
        backlog_html = f'<span class="backlog-badge has-backlog" title="{c["backlog_count"]} upcoming backlog retake(s) across this course\'s branch(es)">&#9745; Backlog ({c["backlog_count"]})</span>'
    else:
        backlog_html = '<span class="backlog-badge no-backlog" title="No upcoming backlog retakes recorded for this course\'s branch(es)">&#9744; Backlog</span>'

    return (
        f'<div class="card" style="border-left-color:{TYPE_COLORS.get(c["type"], "#64748b")}" '
        f'data-degree="{esc(c["degree"])}" data-branches="{esc("|".join(c["branches"]))}" '
        f'data-degree-year="{esc(degree_year_data)}" '
        f'data-room="{esc(c["room"])}" '
        f'data-search="{esc((c["course_code"] + " " + c["course_name"] + " " + c["instructor"]).lower())}">'
        f'<div class="code">{esc(c["course_code"])}</div>'
        f'<div class="name">{esc(c["course_name"])}</div>'
        f'<div class="layer layer1">'
        f'<span class="branch">{esc(branches_label)}</span> &middot; '
        f'<span class="year">{esc(years_label)}</span> &middot; '
        f'<span>{esc(c["degree"])} {esc(c["semester_label"])}</span>'
        f'<br>{backlog_html}'
        f'</div>'
        f'<div class="layer layer2">'
        f'<span class="room">{esc(c["room"] or "no room")}</span> &middot; '
        f'<span class="dept">dept: {esc(c["dept_tag"])}</span> &middot; '
        f'<span>{esc(c["type"])}</span>'
        f'</div>'
        f'<div class="meta">{esc(c["instructor"])} &middot; {c["headcount"]} students</div>'
        f'</div>'
    )


def render_solution_panel(rank, timetable, grid, active):
    header_cells = "".join(f'<th>{p["start"]}&ndash;{p["end"]}</th>' for p in slot_codes.PERIODS)

    rows_html = []
    for day_idx, day_name in enumerate(slot_codes.DAYS):
        cells = []
        for period_idx in range(slot_codes.NUM_PERIODS):
            cards = grid[day_idx][period_idx]
            card_html = "".join(render_card(c) for c in cards)
            cells.append(f'<td class="cell">{card_html}</td>')
        rows_html.append(f'<tr><th class="daylabel">{day_name}</th>{"".join(cells)}</tr>')

    cls = "solution-panel active" if active else "solution-panel"
    return f"""<div class="{cls}" id="solution-{rank}">
<div class="summary">
  Solution <b>{rank}</b> &middot;
  Objective cost: <b>{timetable.get("objective_cost", "?")}</b> &middot;
  Solver status: <b>{timetable.get("solver_status", "?")}</b> &middot;
  Validation problems: <b>{timetable.get("validation_problems", "?")}</b> &middot;
  Events shown: <b>{len(timetable.get("events", []))}</b>
</div>
<table>
  <tr><th></th>{header_cells}</tr>
  {"".join(rows_html)}
</table>
</div>"""


def render_html(panels_data):
    """panels_data: [(rank, timetable, grid), ...], ordered, first is active."""
    all_cards = [
        c
        for _, _, grid in panels_data
        for p in grid.values()
        for cards in p.values()
        for c in cards
    ]
    degrees = sorted({c["degree"] for c in all_cards})
    branches = sorted({b for c in all_cards for b in c["branches"]})
    rooms = sorted({c["room"] for c in all_cards if c["room"]})
    degree_year_tags = sorted({t for c in all_cards for t in c["degree_year_tags"]}, key=degree_year_sort_key)

    def options(values):
        return "\n".join(f'<option value="{esc(v)}">{esc(v)}</option>' for v in values)

    year_options = "".join(
        f'<option value="{esc(tag)}">{esc(degree_year_label(tag))}</option>' for tag in degree_year_tags
    )

    switcher_buttons = "".join(
        f'<button class="switch-btn{" active" if i == 0 else ""}" data-target="solution-{rank}">Solution {rank}</button>'
        for i, (rank, _, _) in enumerate(panels_data)
    )
    panels_html = "".join(
        render_solution_panel(rank, timetable, grid, active=(i == 0))
        for i, (rank, timetable, grid) in enumerate(panels_data)
    )

    legend = "".join(
        f'<span class="legend-item"><span class="swatch" style="background:{color}"></span>{t}</span>'
        for t, color in TYPE_COLORS.items()
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>IIT Bhilai Master Timetable</title>
<style>
  body {{ font-family: -apple-system, Segoe UI, Arial, sans-serif; margin: 0; padding: 16px 24px 40px; background: #f8fafc; color: #1e293b; }}
  h1 {{ font-size: 20px; margin: 0 0 4px; }}
  .summary {{ color: #475569; margin-bottom: 16px; font-size: 14px; }}
  .summary b {{ color: #0f172a; }}
  .switcher {{ display: flex; gap: 6px; margin-bottom: 14px; flex-wrap: wrap; }}
  .switch-btn {{ padding: 6px 14px; border: 1px solid #cbd5e1; border-radius: 6px; background: #fff; color: #334155; font-size: 13px; cursor: pointer; }}
  .switch-btn:hover {{ background: #f1f5f9; }}
  .switch-btn.active {{ background: #2563eb; color: #fff; border-color: #2563eb; }}
  .controls {{ display: flex; gap: 12px; flex-wrap: wrap; align-items: center; margin-bottom: 16px; background: #fff; padding: 10px 14px; border-radius: 8px; border: 1px solid #e2e8f0; }}
  .controls label {{ font-size: 12px; color: #64748b; display: block; margin-bottom: 2px; }}
  .controls select, .controls input {{ padding: 5px 8px; border: 1px solid #cbd5e1; border-radius: 6px; font-size: 13px; min-width: 160px; }}
  .legend {{ display: flex; gap: 14px; margin-bottom: 14px; font-size: 13px; color: #475569; }}
  .legend-item {{ display: flex; align-items: center; gap: 5px; }}
  .swatch {{ width: 10px; height: 10px; border-radius: 2px; display: inline-block; }}
  .solution-panel {{ display: none; }}
  .solution-panel.active {{ display: block; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; }}
  th, td {{ border: 1px solid #e2e8f0; vertical-align: top; }}
  th {{ background: #f1f5f9; font-size: 12px; padding: 6px 4px; color: #475569; font-weight: 600; }}
  .daylabel {{ writing-mode: horizontal-tb; white-space: nowrap; padding: 6px 10px; background: #e2e8f0; }}
  td.cell {{ min-width: 160px; max-width: 230px; padding: 3px; }}
  .card {{ border-left: 3px solid #2563eb; background: #f8fafc; border-radius: 4px; padding: 4px 6px; margin-bottom: 4px; font-size: 11.5px; line-height: 1.4; }}
  .card .code {{ font-weight: 700; color: #0f172a; }}
  .card .name {{ color: #334155; }}
  .card .layer {{ color: #475569; margin-top: 2px; }}
  .card .layer1 {{ color: #0f172a; }}
  .card .layer1 .branch {{ font-weight: 600; }}
  .card .layer2 {{ color: #64748b; }}
  .card .meta {{ color: #94a3b8; margin-top: 2px; }}
  .backlog-badge {{ display: inline-block; margin-top: 2px; font-size: 10.5px; padding: 1px 5px; border-radius: 3px; }}
  .backlog-badge.has-backlog {{ background: #fef3c7; color: #92400e; font-weight: 600; }}
  .backlog-badge.no-backlog {{ color: #cbd5e1; }}
  .card.hidden {{ display: none; }}
  .empty-note {{ color: #94a3b8; font-size: 11px; padding: 4px; }}
</style>
</head>
<body>
<h1>IIT Bhilai Master Timetable</h1>
<div class="switcher">{switcher_buttons}</div>
<div class="legend">{legend}</div>
<div class="controls">
  <div><label>Degree</label>
    <select id="degreeFilter"><option value="">All</option>{options(degrees)}</select>
  </div>
  <div><label>Branch (student's own program)</label>
    <select id="branchFilter"><option value="">All</option>{options(branches)}</select>
  </div>
  <div><label>Year (per program -- each degree's own Year 1, 2, ... is separate)</label>
    <select id="yearFilter"><option value="">All</option>{year_options}</select>
  </div>
  <div><label>Room</label>
    <select id="roomFilter"><option value="">All</option>{options(rooms)}</select>
  </div>
  <div><label>Search (code / name / instructor)</label>
    <input id="searchBox" type="text" placeholder="e.g. CSL304 or Sharma">
  </div>
</div>
{panels_html}
<script>
  const degreeSel = document.getElementById('degreeFilter');
  const branchSel = document.getElementById('branchFilter');
  const yearSel = document.getElementById('yearFilter');
  const roomSel = document.getElementById('roomFilter');
  const search = document.getElementById('searchBox');

  function applyFilters() {{
    const degree = degreeSel.value;
    const branch = branchSel.value;
    const year = yearSel.value;
    const room = roomSel.value;
    const q = search.value.trim().toLowerCase();
    document.querySelectorAll('.card').forEach(card => {{
      const okDegree = !degree || card.dataset.degree === degree;
      const okBranch = !branch || card.dataset.branches.split('|').includes(branch);
      const okYear = !year || card.dataset.degreeYear.split('|').includes(year);
      const okRoom = !room || card.dataset.room === room;
      const okSearch = !q || card.dataset.search.includes(q);
      card.classList.toggle('hidden', !(okDegree && okBranch && okYear && okRoom && okSearch));
    }});
  }}
  [degreeSel, branchSel, yearSel, roomSel].forEach(el => el.addEventListener('change', applyFilters));
  search.addEventListener('input', applyFilters);

  document.querySelectorAll('.switch-btn').forEach(btn => {{
    btn.addEventListener('click', () => {{
      document.querySelectorAll('.switch-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.solution-panel').forEach(p => p.classList.remove('active'));
      btn.classList.add('active');
      document.getElementById(btn.dataset.target).classList.add('active');
    }});
  }});
</script>
</body>
</html>
"""


def render_from_path(primary_path):
    """The same combined, multi-solution HTML main()/webapp.py both produce,
    given any one timetable_N.json -- every sibling timetable_*.json next to
    it is discovered and included. Returns the HTML string; writes nothing."""
    timetable_paths = discover_timetables(primary_path)
    backlog_demand = data_loader.load_backlog_demand()
    pe_codes = build_pe_code_set(data_loader.load_courses())

    panels_data = []
    for path in timetable_paths:
        timetable = load_timetable(path)
        event_info = build_event_info(timetable["events"], backlog_demand, pe_codes)
        grid = build_grid(timetable, event_info)
        rank = timetable.get("solution_rank", _solution_sort_key(path))
        panels_data.append((rank, timetable, grid))
    panels_data.sort(key=lambda t: t[0])

    return render_html(panels_data)


def main():
    in_path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_IN
    out_path = sys.argv[2] if len(sys.argv) > 2 else os.path.splitext(in_path)[0] + ".html"

    html = render_from_path(in_path)
    panel_count = html.count('class="solution-panel')

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(html)
    print(f"Wrote {out_path} ({panel_count} solution(s))")


if __name__ == "__main__":
    main()
