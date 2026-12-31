# Reconstructed IIT Bhilai Course Scheduler Dataset

This folder is a **test-ready reconstruction**, not an official institutional dataset.

## Files

- `courses.json` — 226 course records extracted from the uploaded `List of courses V.2.pdf`.
- `offerings_2026-27-odd.json` — corresponding offering records. Numeric L-T-P rows are marked `declared`; rows with missing/non-numeric L-T-P are marked `needs_review`.
- `rooms.json` — provisional room inventory with capacities described below.
- `Synthetic_Academic_History_v2.xlsx` — entirely artificial enrollment and backlog rows for testing.
- `List_of_courses_V.2.pdf` — original source PDF supplied for reconstruction.

## Provenance and assumptions

### Extracted from the PDF
Course code, course name, L-T-P, credits, discipline, program/degree label, semester, course category, instructor and the three reference slot-code columns were extracted from the PDF table. The original slot codes are retained under `reference_slots`; the optimizer is free to generate new slots.

Program and semester fields that are blank in the PDF remain blank. They have not been guessed. Courses with no program/semester cannot participate in strict curriculum-group constraints unless the source data supplies those fields; they may still participate in elective pools where category resolution supports it.

Credit ranges (for example, `6 to 30`) are represented by their arithmetic midpoint in `credits.value`, while the exact original text is retained in `credits.raw`.

One repeated placeholder code, `ECL5XX`, appears for two different course names. To avoid overwriting one course in JSON, generated keys `ECL5XX-A` and `ECL5XX-B` are used. These are synthetic identifiers, not official course codes; the original code is retained as `source_course_code`.

Rows with numeric L-T-P are marked `declared`. Rows with X-X-X, blank, TBD or otherwise non-numeric L-T-P are marked `needs_review` and excluded from event generation by the existing loader. This is deliberate: thesis/administrative rows without weekly contact hours should not be treated as ordinary scheduled teaching events.

### Rooms
The PDF table extraction exposes slot codes (such as A, F, H1, O23) in the slot columns; it does not provide a reliable list of physical room names and capacities. Therefore the room inventory is provisional:
- `L209`: 300 seats (as specified by the user).
- `LH300`: 300 seats (as specified by the user).
- `ED`: 150 seats (as specified by the user).
- Other `L...` rooms: 120 seats (as specified by the user).
- `Seminar-1`, `Seminar-2`, `Tutorial-1`, `Tutorial-2`: 120 seats each (provisional names/capacities for testing).

The extra room names are placeholders to make the room-matching phase testable. Replace them with the institute's verified room inventory before operational use.

### Synthetic enrollment and backlog workbook
Every row in `Synthetic_Academic_History_v2.xlsx` is artificial:
- `Student_Academic_Data` contains synthetic per-course registration rows. The loader counts rows per course to estimate enrollment.
- `Timetable_Demand_Upcoming` contains synthetic backlog-retake counts.
- The `Notes` sheet explicitly marks the workbook as synthetic.

These values are for software testing only. They are not real student registrations, actual backlog figures, or official academic records.

## Important limitations
1. This reconstruction does not establish that every PDF row is being offered in the 2026-27 odd semester. The `declared` status is a test assumption for rows with numeric L-T-P.
2. The PDF's pre-existing slot codes are retained as reference metadata; the optimization model generates its own timetable and does not treat these codes as fixed constraints.
3. Physical venue assignments were not recoverable from the extracted table. `rooms.json` is a provisional inventory.
4. The supplied `src/data/master_curriculum.json` is retained from the original ZIP. It is a separate curriculum snapshot and may not perfectly align with every row in the uploaded PDF.
5. Verify all generated schedules, course offering statuses, instructors, room capacities, and curriculum relationships with the institute before using them for real scheduling.
