# University Master Timetable — algorithm/solver engine

Implements the hybrid two-phase CP-SAT engine described in the handover doc
("University Master Timetable — Project Handover.docx"): Phase 1 assigns
time slots to every lecture/tutorial/lab event under curriculum, faculty and
aggregate room-capacity constraints plus a weighted-sum soft objective;
Phase 2 assigns actual rooms to lecture/tutorial events; `diversity.py`
repeats Phase 1 to produce the top-5 diverse near-optimal timetables;
`validate.py` independently re-checks every hard rule on the final output.

## Run it

```bash
pip install ortools openpyxl pdfplumber flask
python scripts/parse_curriculum_md.py    # current: canonical markdown snapshot -> data/master_curriculum.json
python main.py                            # full pipeline -> output/<ISO-timestamp>/timetable_{1..5}.json
```

`main.py` takes under 20 seconds end-to-end on the real `files/` data (280
events, 5 solutions, each independently validated). Each run writes to its
own `output/<ISO-timestamp>/` directory (never overwriting a previous run)
and refreshes a plain-copy `output/latest/` pointing at the most recent one.

### Human-readable output

`python render_timetable.py` turns whichever run is in `output/latest/` into
one self-contained `output/latest/timetable_1.html` — a day/period grid for
all 5 solutions (switcher buttons at the top), with filters for degree,
branch and room, and a two-layer card per scheduled meeting (student
branch + year + backlog checkmark on top; room + the course's raw
offering-dept tag underneath). Open it directly in a browser, no server
needed.

### Web UI

```bash
python webapp.py    # http://127.0.0.1:5000/
```

The same pipeline and renderer, behind a "Generate Timetables" button —
click it and the current `files/courses.json` / `files/offerings_*.json`
are run through `main.main()` and the result is shown inline. A "Manage
courses" panel below it can add a new course (writes a `courses.json` entry
**and** a matching `offerings.json` entry — `data_loader.build_events()`
iterates offerings, not courses, so a course needs both to ever be
scheduled) or remove an existing one by code, and a "Reset to original
data" button restores both files from a pristine backup the app takes the
first time either file is touched (`files/courses.json.original.json` /
`files/offerings_<term>.json.original.json`). Doing nothing and clicking
Generate uses the data already on disk, unchanged.

**No command line needed**: double-click `Start Timetable App.bat` in this
folder. It starts `webapp.py` in a minimized console window and opens
`http://127.0.0.1:5000/` in your default browser a few seconds later. To
stop the server, open that minimized window from the taskbar and close it
(or press Ctrl+C inside it).

## Module map

| File | Role |
|---|---|
| `scripts/parse_curriculum_md.py` | **Current source**: "IIT Bhilai -- Courses of Study (Canonical Master Dataset)" markdown snapshot → `data/master_curriculum.json` |
| `scripts/parse_curriculum_pdf.py` | Superseded, kept unused: the original "Course of Study (Full).pdf" parser -- see "What's still needed" for why it's still in the repo |
| `slot_codes.py` + `config/slot_codes.json` | Day/time decode table (handover §4) + the atom catalog Phase 1 assigns from |
| `data_loader.py` | Loads all backend files, builds the event list, resolves per-program categories, estimates headcounts |
| `conflict_graph.py` + `config/stratum_weights.json` | Hard curriculum groups, elective-demand pools/edges, BTech PE/OE credit-coverage requirements, stratum weighting |
| `cpsat_model.py` | Phase 1: CP-SAT model (hard constraints + named soft objective terms) |
| `room_matching.py` | Phase 2: per-cell room assignment for lecture/tutorial events |
| `diversity.py` | Top-5 diverse near-optimal search on top of Phase 1 |
| `validate.py` | Independent re-check of the final solution against every hard rule |
| `main.py` | Orchestrates all of the above, writes `output/<ISO-timestamp>/*.json` + refreshes `output/latest/` |
| `render_timetable.py` | Renders `output/latest/timetable_*.json` as one filterable, multi-solution HTML page |
| `webapp.py` + `templates/index.html` | Local Flask UI: a Generate button plus add/remove-course editing on top of `files/courses.json` and `files/offerings_*.json` |
| `Start Timetable App.bat` | Double-click launcher: starts `webapp.py` and opens the page in your browser |

No `faculty_preferences.json` stub exists, per the handover's explicit
instruction (§3.5(5)) — that term is deferred, not stubbed.

## What's real data vs. placeholder/assumption

**Real, used as-is:** `courses.json`, `offerings_2026-27-odd.json`,
`rooms.json` (stable backend per the handover). The slot-code decode table
(§4) is transcribed verbatim and checked against both of the handover's own
worked examples (plain `E`, and `O23`).

**Derived by this project:** `master_curriculum.json`, now parsed from a
team-supplied markdown snapshot, "IIT Bhilai -- Courses of Study (Canonical
Master Dataset)" (`files/IIT_Bhilai_Courses_of_Study_Canonical.md`), by
`scripts/parse_curriculum_md.py`. This replaced the original PDF parser
after an audit found it was triple-counting combined categories (see "Two
real bugs fixed in this pass" below). The markdown source states it has
already reconciled the PDF's own internal typos/credit-sum discrepancies,
and that held up under independent re-checking, not just assumed:
**all 37 programs** (7 BTech, 3 MSc, 14 MTech, 13 PhD) parse with **0
mismatches** between the computed sum of category credits and the
document's own printed total, at both the whole-program level and the
per-semester level, verified by `python scripts/parse_curriculum_md.py`'s
own cross-checks (written to `data/master_curriculum_review_flags.json`,
16 entries, every one of them the *same* kind of entry: a Thesis course
listed as `(X-X-X-X)` with no explicit per-course credit number anywhere in
the source document -- a genuine gap in the document itself, not a parsing
failure; the degree-level Thesis total it rolls up into is still captured).
352 named IC/PL/PC/THESIS course rows were extracted, **0 with a blank
name** (a real improvement over the PDF parser, which left 82 of 346 blank).

The per-course **named IC/PL/PC lists** (used to resolve exactly which
program a shared course is compulsory for) are now complete for named
courses, but PE/OE/LA are still pools with **no fixed course list** in this
document either (same as the PDF) -- the document's own section 2 defines
them as discipline-declared/cross-disciplinary *bouquets*, not enumerated
lists. Where a course's category can't be resolved from the named lists,
the pipeline falls back to `courses.json`'s flat `categories` list and
**flags it** (`"source": "flat_fallback"` in the data; 66 "not found in
master document at all" entries in the current review flags -- down from
74 under the old PDF parser, because the richer/corrected named lists now
resolve more courses directly).

**Fallback proxies, flagged per-course (handover's own instruction, §3.6:
"report clearly which courses got real vs. fallback"):**
- **Headcount / batch size**: primary source is `Student_Academic_Data`'s
  row count for each course's current-odd-semester cohort (real registration
  data, not historical — see `data_loader.load_enrollment_estimates`'s
  docstring for why `Course_F_Summary`'s cumulative "first attempts" column
  was tried and rejected: it's a multi-year total, not one section's size,
  and using it directly produced a "lecture" needing a 1260-seat room).
  141 of 231 courses have this. The rest fall back to a (degree, discipline)
  median, then a generic default of 40 — both flagged.
- **Backlog demand**: the handover names a "Timetable_Backlog_Demand" sheet
  that does not exist in the delivered workbook by that name;
  `Timetable_Demand_Upcoming` holds the same kind of number and is used
  instead (a naming drift, not a data gap — see `load_backlog_demand`'s
  docstring).
- **Elective-demand weight**: no real joint-registration data exists, so
  the weight between two competing electives is `min(headcount_a,
  headcount_b)` (handover's own suggested fallback: historical enrollment
  counts, applied pairwise).

## Modeling choices worth knowing about (not in the handover doc verbatim)

- **Aggregate room-capacity constraint is a single pool, not per-category**
  (handover §3.1 names this as its own open assumption, §5): `rooms.json`
  carries no room "type" field (lecture hall vs. seminar room vs. anything
  else), so there is no finer category to split on. If real room-type data
  becomes available, `cpsat_model.py`'s `_add_hard_room_aggregate_constraint`
  is the one place to generalize into per-type pools.
- **Batching large courses**: a lecture/tutorial whose estimated headcount
  exceeds a single room's capacity is split into parallel batch events
  (sized to the *smallest* room's capacity, not the largest, so every batch
  is guaranteed to fit *some* room — sizing to the one 310-seat hall would
  have made two simultaneous large batches unmatchable). Batches share an
  instructor (no per-batch-instructor data exists) and are explicitly
  *allowed* to coincide in time with each other (that's the point of
  batching) while still being blocked from coinciding with any *other*
  course in their curriculum group — see `cpsat_model.Phase1Model._course_occ`.
- **Credit-minimum soft constraint is now two separate named terms**, kept
  additive per handover §3.5/§3.8/§3.12 ("sum of independently-named
  weighted terms"):
  - `credit_minimum_shortfall_risk` (unchanged, kept because demand-clash
    avoidance is useful on its own): the *same* elective-clash indicator
    variables as `elective_demand_clash`, reweighted by each affected
    cohort's stratum weight (`CREDIT_SHORTFALL_MULTIPLIER` in
    `cpsat_model.py`). This is explicitly **not** credit arithmetic — it
    never reads a single credit number from `master_curriculum.json` — it
    only makes a clash cost more for a higher-stratum cohort.
  - `credit_minimum_coverage_shortfall` (new, real credit arithmetic --
    `cpsat_model.Phase1Model._add_credit_coverage_term` +
    `conflict_graph.build_credit_coverage_requirements`): for each
    requirement, a fresh boolean `z_e` per candidate elective event means
    "this course's credits count toward the requirement"; pairs of
    candidates that structurally clash in time are forbidden from both
    being 1 (reusing the same overlap test `elective_demand_clash` uses);
    the penalty is `max(0, required_credits - sum(z_e * credit_e))`. Since
    `z_e` has no other cost, minimizing this shortfall makes CP-SAT itself
    search for the best *schedule-feasible* subset of a cohort's electives
    — a real best-case number, not a fabricated one.

    **Scope, stated honestly (this is the main simplification relative to
    a full student-choice simulation, which stays out of scope per the
    handover):** this only covers **BTech PE and OE** (14 requirement rows
    across the 7 BTech programs). The reason is a genuine, verified data
    gap, not a shortcut taken for convenience: PE/OE/LA are pools with no
    fixed course list anywhere in the source document (same limitation as
    the named-list gap above), so `resolve_program_categories` can never
    tag a PE/OE/LA event with one *specific* full program key the way it
    can for IC/PL/PC. The only per-event signal available is
    `courses.json`'s free-text `discipline` field, and:
    - **OE** is, by the handover's own category-2.1 definition, explicitly
      cross-disciplinary ("taken from parent or other disciplines"), so
      every BTech student's OE pool really is the one degree-wide pool —
      no discipline-matching needed there.
    - **PE** needed a small explicit lookup table
      (`conflict_graph.BTECH_DISCIPLINE_TO_PROGRAM`) from the discipline
      strings actually seen on PE events to the one BTech program each
      unambiguously belongs to; a compound/cross-listed label (e.g.
      `"CSE - DSAI/MT"`, `"CSE/MT"`) is left **out** of that table on
      purpose and reported via a review flag rather than guessed which
      program it should count toward.
    - **MSc/MTech/PhD and LA are excluded entirely**: the same discipline
      string is shared across *sibling* programs with no further field to
      disambiguate (e.g. `"CY"` is both MSc Chemistry's and PhD Chemistry's
      discipline), and no BTech elective ever resolved into an LA-specific
      discipline pool at all in the real data. Attempting either would be
      a guess, so both are flagged out of scope, not approximated.

    **What this surfaced, verified against the real backend (not asserted):**
    running the full pipeline shows `elective_demand_clash` and
    `credit_minimum_shortfall_risk` both contribute **0** to the optimal
    solution (the schedule is fully clash-free), while
    `credit_minimum_coverage_shortfall` contributes the **entire** optimal
    objective value of **11475** (half-credit units × stratum × multiplier).
    Almost all of that is one specific, genuine backend gap: **`courses.json`
    contains zero courses tagged `OE` anywhere** (not "unoffered this term" —
    the category simply has no member courses in the backend at all), so
    every one of the 7 BTech programs' 15-credit OE requirement shows a full
    shortfall; two programs (DSAI, ECE) additionally have no PE-category
    event resolved under their own discipline pool, for the same reason. The
    other 5 BTech programs' PE requirement is partially covered by the
    small number of PE-tagged events that do exist for their discipline.
    This is the pipeline correctly reporting a real backend-data
    completeness gap, not a scheduling defect — `validate.py` still
    confirms zero hard-constraint violations on the same run.
- **Elective-demand pools are grouped by program, not by (program,
  semester)** — a simplification; some pairwise edges may be slightly
  over-inclusive (treating two electives nominally several semesters apart
  as competing) but this only affects a soft penalty's weight, never a hard
  constraint.
- **Stratum weighting**: PhD > MSc > MTech > BTech, tiers 1000x apart
  (`config/stratum_weights.json`). Within BTech, year4 > year3 is confirmed
  by the handover; year1/year2 relative order is **explicitly undecided** —
  both are set equal here as a placeholder, flagged in the config file
  itself (`btech_year_order_placeholder: true`).
- **DiversiTree simplification** (handover §3.10 explicitly allows this):
  `diversity.py` is *not* a port of Ahanor & Medal 2022's diversity-aware
  tree search. It repeats Phase 1, each time capping total cost at the
  best-found value and maximizing a Hamming-distance-style term against all
  previous solutions. Verified on the real data (`python diversity.py`):
  all 5 solutions found are truly optimal (cost 11475 — see the credit-
  coverage note above for what that number is — identical across all 5, not
  just "near"), and pairwise differ in 276-277 of 280 events.
- **Infeasibility protocol** (handover §3.11: never auto-relax a hard
  constraint): credit-minimum is a pure soft cost in this model, so it
  structurally cannot cause infeasibility — `cpsat_model.diagnose_infeasibility`
  starts directly at the three hard families (curriculum / faculty / room)
  by rebuilding the model with each other family disabled, and reports which
  one(s) still fail to solve, for a human to act on.
- **Re-run stability and faculty preference** are wired as optional,
  off-by-default hooks (`Phase1Model(..., previous_assignment=..., previous_weight=...)`)
  per handover §3.5(5)/§3.12 — present in the architecture, not invoked by
  `main.py`'s v1 run, and no fake preference data was invented anywhere.

## Review flags

Every module writes its own `*_review_flags.json`. `scripts/parse_curriculum_md.py`
writes `data/master_curriculum_review_flags.json` (16 entries — see above,
all the same "Thesis course has no explicit per-course credit figure"
data gap). `main.py` separately concatenates the loader's and
`conflict_graph`'s flags into `output/<run>/review_flags.json` (**267
entries** on the real data, re-counted from the actual output file, not
carried forward from any earlier number). Breakdown of the largest
categories:

| Count | Reason |
|---|---|
| 66 | Course not in master curriculum document at all (expected — PE/OE/LA pools aren't named by code there) |
| 51 | No L-T-P on record (NCN/thesis-only entries — no classroom component, correctly produces 0 events) |
| 39 | `courses.json` has no Program/Semester for this course (a pre-existing data gap noted in the source data itself — "not in V3, see grid mapping") |
| 37 | No real enrollment data and no discipline average either; generic fallback headcount used |
| 29 | A course's headcount required batch-splitting into parallel sections |
| 25 | No real enrollment data; discipline-average fallback headcount used |
| 11 | Credit-minimum coverage: no candidate elective event resolved for this program/category (mostly the `courses.json` has-no-OE-courses-at-all gap — see above) |
| 3 | Offering status `needs_review`; excluded from scheduling rather than guessed |
| 3 | Tutorial hours = 0.5 (fractional); modeled as 1 weekly period |
| 2 | No category found in master document or `courses.json` for this program |
| 1 | Course has multiple flat categories in `courses.json` and no master-doc entry to disambiguate (`LAN102`: tagged both `LA` and `PC`) |

None of these are correctness bugs in the pipeline — `output/<run>/validation_report.json`
confirms 0 hard-constraint violations across all 5 generated solutions. They
are the honest list of places where the source data itself is incomplete.

One anomaly inside that 39-entry "no Program/Semester" bucket is worth
calling out on its own: two of those 39 courses, **`CSP352`** and **`ECL503`**,
are tagged category **`PC`** (program core) in `courses.json`, not `PE`/`OE`/`LA`.
Every other course missing a Program/Semester is a PE/OE/LA elective, where
"no fixed program" is expected (see `render_timetable.py`'s "Open PE
electives" handling — those 38 PE courses are deliberately rendered as
"BTech open elective, Y3/Y4" rather than blank). A *core* course with no
Program/Semester on record doesn't fit that pattern — a core course should
always belong to exactly one program by definition — so this looks like a
genuine data gap in `courses.json` rather than a design choice, and is
flagged rather than guessed into the same "open elective" bucket as the PE
courses.

## Two real bugs fixed in this pass (before/after, verified against regenerated output)

1. **PE/OE triple-counting in the old PDF parser.** `CATEGORY_HEADING_PATTERNS`
   matched `"PE/OE"`, `"PE"` and `"OE"` as three independent regexes against
   the same text span, so a line like "Program elective (PE)/Open elective
   (OE) 12" summed the same 12 credits three times. Before: 4 PhD programs'
   computed totals wildly exceeded their printed totals (e.g. PhD Chemistry:
   computed 96 vs. printed 72, confirmed again on the old
   `master_curriculum.json` before replacing it). After (markdown parser,
   which never splits a combined category label): PhD Chemistry computes
   72 vs. printed 72; **0 mismatches across all 37 programs**, both overall
   and per-semester.
2. **BTech MSME semester-row garbling.** The PDF parser's old `master_curriculum.json`
   showed `code: null` for every slot in BTech MSME's Sem II row, with a
   computed/printed mismatch (18.5 vs. 19.5). The canonical markdown source
   doesn't have a per-program Sem I/II table at all — Sem I/II are common to
   every BTech program (section 4.2) — so `parse_curriculum_md.py` parses
   that common table once and applies it to all 7 programs identically.
   After: BTech MSME Sem II is clean 6-course code/name/credit triples
   summing to 19.5, matching the printed 19.5 exactly.

A latent bug surfaced *while writing* the new parser (not present in the
old one, and now fixed before ever being used): an early version of the
per-semester-bullet regex looked for `")**"` right after the credit
parenthetical, but the document's actual markdown is `"):**"` (colon
*before* the double-asterisk) — this silently produced an empty semester
list for every program with no error. Caught by checking semester counts
on the very first real run, not assumed to be correct from a clean exit
code.

## What's still needed before a fully real run is meaningful

1. **Backend data: courses tagged `OE`.** `courses.json` currently has
   **zero** courses with category `OE` — not "none offered this term," none
   exist in the backend file at all. This is the single largest contributor
   to the new credit-coverage shortfall term and cannot be fixed by any
   change to this pipeline; it needs real `OE` course data.
2. **Real per-student elective registration data**, to replace the
   headcount-based demand-weight proxy with the handover's actual intent
   ("number of students wanting both electives"), and to let the new
   credit-coverage term simulate actual per-student choice instead of one
   best-case independent-set per cohort.
3. **A per-program (not per-discipline-string) tag on PE/OE/LA courses**,
   so the credit-coverage term can cover MSc/MTech/PhD and LA without
   guessing — see `conflict_graph.build_credit_coverage_requirements`'s
   docstring for exactly what's missing and why `BTECH_DISCIPLINE_TO_PROGRAM`
   can't be safely extended to those degrees today.
4. **Room type metadata** in `rooms.json` (lecture hall / seminar / lab-
   capable), to turn the aggregate room constraint from one pool into the
   per-category version the handover anticipates revisiting.
5. **Reconciling the markdown snapshot back into a repeatable PDF pipeline**:
   `master_curriculum.json` is now sourced from a point-in-time markdown
   snapshot (`files/IIT_Bhilai_Courses_of_Study_Canonical.md`), not a
   re-runnable extraction from the institute's own PDF. `scripts/parse_curriculum_pdf.py`
   is kept in the repo, unchanged and unused, for when a future PDF revision
   needs parsing again — at that point someone should either fix its
   PE/OE-splitting bug directly or re-derive a fresh markdown snapshot the
   same way this one was produced.
6. **A team decision on BTech year1 vs. year2 stratum order** (currently a
   flagged placeholder).
7. **A team confirmation on "faculty availability."** The handover's hard
   constraint is currently implemented as exactly one thing: the same
   instructor can't be double-booked across two different courses
   (`cpsat_model.Phase1Model._add_hard_faculty_constraints`). No
   availability-window data (which days/periods an instructor is actually
   free) exists anywhere in the backend, so that is the entire scope of
   "faculty availability" here. **This needs the team to confirm that's all
   that was meant** — if there's more to it (e.g. blocked-out periods per
   instructor), that would need new backend data, not a code change to this
   pipeline's existing logic.
8. **A team explanation for `CSP352` and `ECL503` having no Program/Semester
   in `courses.json`.** Both are tagged `PC` (program core), where a missing
   program doesn't fit the usual "elective, open to several branches/years"
   pattern the other 37 no-Program/Semester courses follow — see the Review
   flags section above. Until the team clarifies which program(s) and
   semester(s) these actually belong to, both are scheduled but shown in
   `render_timetable.py`'s output as "BTech sem ?" rather than guessed.
