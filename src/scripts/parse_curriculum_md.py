"""
Parse "IIT Bhilai -- Courses of Study (Canonical Master Dataset)" (a
point-in-time markdown snapshot the team supplied, already reconciled
against the original PDF's own internal typos/credit-sum discrepancies --
see the document's own "Coverage & Scope" line) into data/master_curriculum.json,
in the exact schema scripts/parse_curriculum_pdf.py already produces, so
nothing downstream (data_loader.py, conflict_graph.py) needs to change.

WHY THIS EXISTS INSTEAD OF PATCHING THE PDF PARSER: the PDF parser's
CATEGORY_HEADING_PATTERNS matches "PE/OE" (combined), "PE" (standalone) and
"OE" (standalone) as three independent regex searches against the same
text span -- a line like "Program elective (PE)/Open elective (OE) 12"
satisfies all three, so the same 12 credits gets summed three times. That
bug is structurally impossible to reproduce here because this parser never
splits a combined category label: "12 (PE/OE)" or "PE/OE: `12`" is parsed
as ONE category-credit entry under the literal key "PE/OE", full stop.

This document's own structure is uniform enough (one pipe-separated
"Credit Distribution"/"Credits" line per program; inline comma-separated or
bulleted named-course lists; one semester-credit bullet per semester) that
a single generic line-stripping + regex approach covers BTech, MSc and
MTech; PhD (section 8) is a different, table-shaped layout and gets its
own two parsers (8.1 Engineering: two entry-qualification rows per
discipline, kept DISTINCT per the task's own instruction, not collapsed
into one; 8.2 Science/LA: one row per discipline).

NOT done here (same as the old PDF parser, and the document's own section 2
preamble): PE/OE/LA are pools with no fixed course list in this document
either -- no attempt is made to enumerate specific PE/OE/LA course codes.
"""
import json
import os
import re
from collections import OrderedDict, defaultdict

MD_PATH = "files/IIT_Bhilai_Courses_of_Study_Canonical.md"
COURSES_PATH = "files/courses.json"
OUT_PATH = "src/data/master_curriculum.json"
FLAGS_PATH = "src/data/master_curriculum_review_flags.json"

ROMAN_SEM = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII"]
ROMAN_TO_INT = {r: i + 1 for i, r in enumerate(ROMAN_SEM)}

COURSE_CODE_RE = re.compile(r"^[A-Z]{2}[A-Z][0-9]{3}[A-Z]?$")

# Anchor on the L-T-P-C parenthetical itself (four hyphen-joined
# digit/X fields, optionally backtick-wrapped) rather than scanning forward
# from a course code for free-text Name -- a course title can itself
# contain parentheses (e.g. "Magnetic Resonance Imaging (MRI) and Contrast
# Agents"), which would truncate a forward scan at the wrong "(". Scanning
# BACKWARD from each L-T-P-C anchor to the nearest preceding `CODE` token
# instead means the Name in between may contain anything, parens included.
LTPC_PAREN_RE = re.compile(
    r"\(\s*`?([0-9Xx]+(?:\.[0-9]+)?-[0-9Xx]+(?:\.[0-9]+)?-[0-9Xx]+(?:\.[0-9]+)?-[0-9Xx]+(?:\.[0-9]+)?)`?\s*\)"
)
CODE_TOKEN_RE = re.compile(r"`([A-Za-z0-9/]+)`")


def last_field_credit(ltpc_text):
    """'3-0-2-4' -> 4.0 ; '`X-X-X-6`' -> 6.0 ; 'X-X-X-X' -> None ; anything
    that isn't a plain hyphen-joined L-T-P-C (e.g. a conditional-credit
    footnote) -> None, flagged by the caller rather than guessed."""
    cleaned = ltpc_text.replace("`", "").strip()
    parts = cleaned.split("-")
    if not parts:
        return None
    try:
        return float(parts[-1].strip())
    except ValueError:
        return None


def parse_credit_line(line):
    """'IC: `40.5` | PL: `4` | ... | **Total: `144 + 12 NC units**`' ->
    ({"IC": 40.5, "PL": 4.0, ...}, total_or_None).

    Stripping every backtick and asterisk first, then splitting on '|', is
    what makes the old parser's PE/OE-vs-PE-vs-OE triple-counting bug
    structurally impossible: each pipe segment is parsed as exactly one
    "<label>: <number>" pair, and a combined label like "PE/OE" is never
    matched by a second, narrower pattern afterwards."""
    stripped = line.replace("`", "").replace("*", "")
    credits = OrderedDict()
    total = None
    for segment in stripped.split("|"):
        m = re.match(r"\s*([A-Za-z][A-Za-z/ ]*?)\s*:\s*([\d.]+)", segment)
        if not m:
            continue
        label, value = m.group(1).strip(), float(m.group(2))
        if label.lower() == "total":
            total = value
        else:
            credits[label] = value
    return credits, total


def parse_named_items(text):
    """Every `CODE` [Name] (LTPC) occurrence in a block of text -> list of
    {"code": str, "alias": str|None, "name": str, "credits": float|None}.

    Finds every L-T-P-C parenthetical first, then walks backward to the
    nearest preceding `CODE` token (and, if present, that token's own
    `ALIAS`/ prefix) -- see LTPC_PAREN_RE's comment for why this direction
    beats scanning forward from the code."""
    code_matches = list(CODE_TOKEN_RE.finditer(text))
    result = []
    for pm in LTPC_PAREN_RE.finditer(text):
        content = pm.group(1)
        preceding = [cm for cm in code_matches if cm.end() <= pm.start()]
        if not preceding:
            continue
        token_m = preceding[-1]
        alias = None
        idx = code_matches.index(token_m)
        if idx > 0:
            prev_m = code_matches[idx - 1]
            if re.fullmatch(r"\s*/\s*", text[prev_m.end():token_m.start()]):
                alias = prev_m.group(1)
        name_raw = text[token_m.end():pm.start()]
        name = re.sub(r"\s+", " ", name_raw).strip(" -\n*")
        credits = last_field_credit(content)
        result.append({"code": token_m.group(1), "alias": alias, "name": name, "credits": credits, "raw": content})
    return result


def classify_course_entry(row):
    """Thesis courses are tagged THESIS regardless of which heading
    paragraph they were listed under (this document inlines them in the
    PC text) -- a thesis course is thesis, not program core."""
    if row["name"].strip().lower() == "thesis":
        return "THESIS"
    return None  # caller supplies the heading-derived category otherwise


def section_block(full_text, start_marker, end_markers):
    start = full_text.index(start_marker)
    end = len(full_text)
    for em in end_markers:
        idx = full_text.find(em, start + len(start_marker))
        if idx != -1:
            end = min(end, idx)
    return full_text[start:end]


def heading_span(text, heading_patterns, next_heading_patterns):
    """Find a heading matching any of heading_patterns, return the text
    from just after it up to the next heading in next_heading_patterns (or
    end of text). Returns None if no heading found."""
    start = None
    for pat in heading_patterns:
        m = re.search(pat, text)
        if m and (start is None or m.end() < start[1]):
            pass
    best = None
    for pat in heading_patterns:
        m = re.search(pat, text)
        if m and (best is None or m.start() < best.start()):
            best = m
    if best is None:
        return None
    rest = text[best.end():]
    end = len(rest)
    for pat in next_heading_patterns:
        m = re.search(pat, rest)
        if m:
            end = min(end, m.start())
    return rest[:end]


def parse_semester_bullets(text):
    """'**Sem III (19 Cr):** `MAL403` (3-1-0-4), ..., `LA` (X-X-X-2)' per
    bullet line -> list of semester dicts, same shape as the old PDF
    parser's (semester, slots, printed_total, computed_total)."""
    semesters = []
    sem_re = re.compile(r"\*\*Sem\s+([IVX]+)\s*\(([^)]*?)\s*Cr\)\s*:?\*\*\s*(.*)")
    for line in text.splitlines():
        m = sem_re.search(line)
        if not m:
            continue
        numeral, printed_raw, rest = m.group(1), m.group(2), m.group(3)
        if numeral not in ROMAN_TO_INT:
            continue
        try:
            printed_total = float(printed_raw)
        except ValueError:
            printed_total = None  # document itself states an ambiguous range, e.g. "17 or 18"

        slots = []
        ambiguous_flagged = []
        for row in parse_named_items(rest):
            code = row["code"]
            is_real_course = bool(COURSE_CODE_RE.match(code))
            slots.append({
                "code": code if is_real_course else None,
                "label": row["name"] if is_real_course else code,
                "credits": row["credits"],
            })
            if row["credits"] is None:
                ambiguous_flagged.append({"token": code, "raw": row["raw"]})

        computed_total = round(sum(s["credits"] for s in slots if s["credits"] is not None), 2)
        semesters.append({
            "semester": ROMAN_TO_INT[numeral],
            "slots": slots,
            "printed_total": printed_total,
            "printed_total_raw": printed_raw,
            "computed_total": computed_total,
            "ambiguous_items": ambiguous_flagged,
        })
    return semesters


def parse_ic_table(full_text, review_flags):
    """Section 4.1's 14-course Institute Core table -- identical for all 7
    BTech programs per the document's own section 4 preamble, so parsed
    once and applied to every BTech program rather than re-derived."""
    block = section_block(full_text, "### 4.1", ["### 4.2"])
    rows = []
    row_re = re.compile(r"^\|\s*`([A-Z0-9]+)`\s*\|\s*([^|]+?)\s*\|\s*([0-9Xx.\-]+)\s*\|", re.MULTILINE)
    for m in row_re.finditer(block):
        code, name, ltpc = m.group(1), m.group(2).strip(), m.group(3).strip()
        credits = last_field_credit(ltpc)
        if credits is None:
            review_flags.append({"reason": "IC table row: could not parse credits from L-T-P-C", "code": code, "ltpc": ltpc})
        rows.append({"code": code, "alias": None, "name": name, "credits": credits})
    if len(rows) != 14:
        review_flags.append({"reason": f"expected 14 common BTech IC courses in section 4.1, found {len(rows)}"})
    return rows


def add_named(named_courses_by_category, category, rows, review_flags, context):
    for row in rows:
        cat = classify_course_entry(row) or category
        named_courses_by_category.setdefault(cat, [])
        code = row["code"] if row["alias"] is None else f"{row['alias']}/{row['code']}"
        entry = {"code": code, "name": row["name"], "credits": row["credits"]}
        if row["credits"] is None:
            review_flags.append({"reason": "named course entry: could not parse credits", "context": context, "code": code})
        named_courses_by_category[cat].append(entry)


def cross_check_total(review_flags, program_key, label, category_credits, printed_total):
    graded = {c: v for c, v in category_credits.items() if c.upper() != "NC"}
    computed = round(sum(graded.values()), 2)
    if printed_total is None:
        review_flags.append({"program": program_key, "reason": f"{label}: document gives no single numeric total to cross-check against", "computed_total": computed})
        return computed
    if abs(computed - printed_total) > 0.01:
        review_flags.append({
            "program": program_key, "reason": f"{label}: computed category-credit sum does not match document's printed total",
            "printed_total": printed_total, "computed_total": computed, "category_credits": category_credits,
        })
    return computed


def parse_common_first_two_semesters(full_text, review_flags):
    """Section 4.2: Semester I and II are IDENTICAL across all 7 BTech
    programs (section 4's own preamble), so parsed once here and prepended
    to every program's semester list, rather than re-derived per program
    from a per-program table -- which is exactly where the old PDF parser's
    MSME-Sem-II garbling bug lived (a two-column-layout interleaving issue
    on that one page). There is no such per-program table in this document
    for Sem I/II, so that failure mode cannot recur."""
    block = section_block(full_text, "### 4.2", ["\n---"])
    semesters = []
    sem_re = re.compile(r"\*\*Semester\s+([IVX]+)\s*\(([^)]*?)\s*Credits?[^)]*\)\s*:?\*\*\s*(.*)")
    for line in block.splitlines():
        m = sem_re.search(line)
        if not m:
            continue
        numeral, printed_raw, rest = m.groups()
        try:
            printed_total = float(printed_raw)
        except ValueError:
            printed_total = None
        rows = parse_named_items(rest)
        slots = [{
            "code": r["code"] if COURSE_CODE_RE.match(r["code"]) else None,
            "label": r["name"] if COURSE_CODE_RE.match(r["code"]) else r["code"],
            "credits": r["credits"],
        } for r in rows]
        computed_total = round(sum(s["credits"] for s in slots if s["credits"] is not None), 2)
        if printed_total is not None and abs(printed_total - computed_total) > 0.01:
            review_flags.append({
                "reason": "common BTech semester (section 4.2): computed slot-credit sum does not match printed total",
                "semester": numeral, "printed_total": printed_total, "computed_total": computed_total,
            })
        semesters.append({
            "semester": ROMAN_TO_INT[numeral], "slots": slots,
            "printed_total": printed_total, "printed_total_raw": printed_raw,
            "computed_total": computed_total, "ambiguous_items": [],
        })
    if len(semesters) != 2:
        review_flags.append({"reason": f"expected 2 common BTech semesters (I, II) in section 4.2, found {len(semesters)}"})
    return semesters


def parse_btech(full_text, ic_rows, common_sems, review_flags):
    programs = OrderedDict()
    headers = list(re.finditer(r"### 5\.(\d+) BTech in (.+?)(?:\s*\([A-Z]+\))?\s*\n", full_text))
    for i, hm in enumerate(headers):
        program_name = hm.group(2).strip()
        if program_name == "Electronics and Communication Engineering":
            program_name = "Electronics & Communication Engineering"  # match section 1.3's canonical spelling
        start = hm.end()
        end = headers[i + 1].start() if i + 1 < len(headers) else full_text.index("## 6. MSc Curricula")
        block = full_text[start:end]

        key = f"BTech::{program_name}"
        credit_line_m = re.search(r"\*\*Credit Distribution:\*\*\s*(.+)", block)
        category_credits, printed_total = ({}, None)
        if credit_line_m:
            category_credits, printed_total = parse_credit_line(credit_line_m.group(1))
        else:
            review_flags.append({"program": key, "reason": "no 'Credit Distribution' line found"})

        named = OrderedDict()
        add_named(named, "IC", ic_rows, review_flags, key)

        pl_span = heading_span(block, [r"\*\*Program Linked \(PL[^:]*:\*\*"], [r"\*\*Program Core", r"\*\*Semester-wise"])
        if pl_span is not None:
            pl_rows = parse_named_items(pl_span)
            add_named(named, "PL", pl_rows, review_flags, key)

        pc_span = heading_span(block, [r"\*\*Program Core \(PC[^:]*:\*\*"], [r"\*\*Semester-wise"])
        if pc_span is not None:
            pc_rows = parse_named_items(pc_span)
            add_named(named, "PC", pc_rows, review_flags, key)
        else:
            review_flags.append({"program": key, "reason": "no 'Program Core (PC)' list found"})

        sem_span = heading_span(block, [r"\*\*Semester-wise Curriculum[^:]*:\*\*"], [r"\n---"])
        semesters = common_sems + (parse_semester_bullets(sem_span) if sem_span is not None else [])

        computed_total = cross_check_total(review_flags, key, "overall credit total", category_credits, printed_total)
        programs[key] = {
            "degree": "BTech", "program_name": program_name,
            "overall_category_credits": category_credits,
            "overall_minimum_total": computed_total,
            "named_courses_by_category": named,
            "semesters": semesters,
        }

        for sem in semesters:
            if sem["printed_total"] is not None and abs(sem["printed_total"] - sem["computed_total"]) > 0.01:
                review_flags.append({
                    "program": key, "semester": sem["semester"],
                    "reason": "computed slot-credit sum does not match printed semester total",
                    "printed_total": sem["printed_total"], "computed_total": sem["computed_total"],
                })
            if sem["ambiguous_items"]:
                review_flags.append({
                    "program": key, "semester": sem["semester"],
                    "reason": "one or more semester slots have a conditional/ambiguous credit value the document itself does not resolve to a single number",
                    "items": sem["ambiguous_items"],
                })
    if len(programs) != 7:
        review_flags.append({"reason": f"expected 7 BTech programs, parsed {len(programs)}"})
    return programs


def parse_msc(full_text, review_flags):
    programs = OrderedDict()
    section_end = full_text.index("## 7. MTech Curricula")
    section_text = full_text[full_text.index("## 6. MSc Curricula"):section_end]
    headers = list(re.finditer(r"### 6\.(\d+) MSc in (.+?)\s*\n", section_text))
    for i, hm in enumerate(headers):
        program_name = hm.group(2).strip()
        start = hm.end()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(section_text)
        block = section_text[start:end]
        key = f"MSc::{program_name}"

        credit_line_m = re.search(r"\*\*Credit Distribution:\*\*\s*(.+)", block)
        category_credits, printed_total = ({}, None)
        if credit_line_m:
            category_credits, printed_total = parse_credit_line(credit_line_m.group(1))
        else:
            review_flags.append({"program": key, "reason": "no 'Credit Distribution' line found"})

        named = OrderedDict()
        pc_span = heading_span(block, [r"\*\*Program Core \(PC\):\*\*"], [r"\*\*Semester-wise"])
        if pc_span is not None:
            add_named(named, "PC", parse_named_items(pc_span), review_flags, key)
        else:
            review_flags.append({"program": key, "reason": "no 'Program Core (PC)' list found"})

        sem_span = heading_span(block, [r"\*\*Semester-wise Curriculum:\*\*"], [r"\n---", r"### "])
        semesters = parse_semester_bullets(sem_span) if sem_span is not None else []

        computed_total = cross_check_total(review_flags, key, "overall credit total", category_credits, printed_total)
        programs[key] = {
            "degree": "MSc", "program_name": program_name,
            "overall_category_credits": category_credits,
            "overall_minimum_total": computed_total,
            "named_courses_by_category": named,
            "semesters": semesters,
        }
        for sem in semesters:
            if sem["printed_total"] is not None and abs(sem["printed_total"] - sem["computed_total"]) > 0.01:
                review_flags.append({
                    "program": key, "semester": sem["semester"],
                    "reason": "computed slot-credit sum does not match printed semester total",
                    "printed_total": sem["printed_total"], "computed_total": sem["computed_total"],
                })
    if len(programs) != 3:
        review_flags.append({"reason": f"expected 3 MSc programs, parsed {len(programs)}"})
    return programs


def parse_mtech(full_text, review_flags):
    programs = OrderedDict()
    section_end = full_text.index("## 8. PhD Curricula")
    section_text = full_text[full_text.index("## 7. MTech Curricula"):section_end]
    headers = list(re.finditer(r"### 7\.(\d+) MTech in (.+?)\s*\n", section_text))
    for i, hm in enumerate(headers):
        program_name = hm.group(2).strip()
        start = hm.end()
        end = headers[i + 1].start() if i + 1 < len(headers) else len(section_text)
        block = section_text[start:end]
        key = f"MTech::{program_name}"

        credit_line_m = re.search(r"\*\*Credits:\*\*\s*(.+)", block)
        category_credits, printed_total = ({}, None)
        if credit_line_m:
            category_credits, printed_total = parse_credit_line(credit_line_m.group(1))
        else:
            review_flags.append({"program": key, "reason": "no 'Credits' line found"})

        named = OrderedDict()
        pc_span = heading_span(block, [r"\*\*PC:\*\*"], [r"\*\*Semesters:\*\*"])
        if pc_span is not None:
            add_named(named, "PC", parse_named_items(pc_span), review_flags, key)
        else:
            review_flags.append({"program": key, "reason": "no 'PC' list found"})

        sem_span = heading_span(block, [r"\*\*Semesters:\*\*"], [r"\n---", r"### "])
        semesters = parse_semester_bullets(sem_span) if sem_span is not None else []

        computed_total = cross_check_total(review_flags, key, "overall credit total", category_credits, printed_total)
        programs[key] = {
            "degree": "MTech", "program_name": program_name,
            "overall_category_credits": category_credits,
            "overall_minimum_total": computed_total,
            "named_courses_by_category": named,
            "semesters": semesters,
        }
        for sem in semesters:
            if sem["printed_total"] is not None and abs(sem["printed_total"] - sem["computed_total"]) > 0.01:
                review_flags.append({
                    "program": key, "semester": sem["semester"],
                    "reason": "computed slot-credit sum does not match printed semester total",
                    "printed_total": sem["printed_total"], "computed_total": sem["computed_total"],
                })
    if len(programs) != 14:
        review_flags.append({"reason": f"expected 14 MTech programs, parsed {len(programs)}"})
    return programs


def parse_phd_engineering(full_text, review_flags):
    """Section 8.1: a table with TWO rows per discipline (PG-in-Engineering
    entry vs UG-Engg/PG-Science entry), each with its own PE/PE-OE/
    Thesis-PE-OE/Thesis/Total breakdown. Stored as two distinct
    entry-qualification variants per the task's explicit instruction, never
    collapsed into one number."""
    block = section_block(full_text, "### 8.1", ["### 8.2"])
    row_re = re.compile(
        r"\|\s*\*\*([^*]+?)\*\*\*?\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*\*\*(\d+)\*\*",
        re.MULTILINE,
    )
    programs = OrderedDict()
    for m in row_re.finditer(block):
        discipline, entry_qual, pe, pe_oe, thesis_mix, thesis, total = (g.strip() for g in m.groups())
        key = f"PhD::{discipline}"
        variant_slug = "PG_Engg" if entry_qual.lower().startswith("pg in engineering") else "UG_Engg_or_PG_Sci"

        cats = OrderedDict()
        if pe not in ("—", "-"):
            cats["PE"] = float(pe)
        if pe_oe not in ("—", "-"):
            cats["PE/OE"] = float(pe_oe)
        # "6 (Thesis/PE)" overrides the column's own default label
        # ("Thesis / PE / OE") with the label actually printed for that row
        # (Electrical Engineering is the one program where it differs).
        tm_m = re.match(r"([\d.]+)(?:\s*\((.+)\))?", thesis_mix)
        if tm_m:
            value = float(tm_m.group(1))
            label = tm_m.group(2).strip() if tm_m.group(2) else "Thesis/PE/OE"
            cats[label] = value
        cats["Thesis"] = float(thesis)
        total_val = float(total)

        computed = round(sum(cats.values()), 2)
        if abs(computed - total_val) > 0.01:
            review_flags.append({
                "program": key, "entry_qualification": variant_slug,
                "reason": "PhD Engineering table row: computed category-credit sum does not match printed Total Credits",
                "printed_total": total_val, "computed_total": computed, "category_credits": cats,
            })

        programs.setdefault(key, {
            "degree": "PhD", "program_name": discipline,
            "overall_category_credits": {}, "overall_minimum_total": None,
            "named_courses_by_category": {}, "semesters": [],
            "entry_qualification_variants": OrderedDict(),
        })
        programs[key]["entry_qualification_variants"][variant_slug] = {
            "entry_qualification_label": entry_qual,
            "overall_category_credits": cats,
            "overall_minimum_total": total_val,
        }
    if len(programs) != 9:
        review_flags.append({"reason": f"expected 9 PhD Engineering disciplines in section 8.1, parsed {len(programs)}"})
    for key, entry in programs.items():
        if len(entry["entry_qualification_variants"]) != 2:
            review_flags.append({"program": key, "reason": f"expected 2 entry-qualification variants, found {len(entry['entry_qualification_variants'])}"})
    return programs


def parse_phd_science(full_text, review_flags):
    """Section 8.2: one row per discipline; 'Coursework Requirement' holds
    the combined category directly in a parenthetical, e.g. '12 (PE/OE)' --
    parsed by extracting the category code out of the parenthetical, not by
    re-matching sub-strings against a list of patterns (the PDF parser's
    actual bug)."""
    block = section_block(full_text, "### 8.2", [])
    # Skip the preamble sentence; rows start at the table.
    table_start = block.index("| PhD Discipline")
    block = block[table_start:]
    row_re = re.compile(
        r"\|\s*\*\*([^*]+?)\*\*\s*\|\s*([\d.]+)\s*\(`([^`]+)`\)\s*\|\s*([\d.]+)\s*\|\s*\*\*(\d+)\*\*",
        re.MULTILINE,
    )
    programs = OrderedDict()
    for m in row_re.finditer(block):
        discipline, coursework_val, category_label, thesis_val, total = m.groups()
        key = f"PhD::{discipline.strip()}"
        cats = OrderedDict([(category_label, float(coursework_val)), ("Thesis", float(thesis_val))])
        total_val = float(total)
        computed = round(sum(cats.values()), 2)
        if abs(computed - total_val) > 0.01:
            review_flags.append({
                "program": key, "reason": "PhD Science/LA table row: computed category-credit sum does not match printed Total Credits",
                "printed_total": total_val, "computed_total": computed, "category_credits": cats,
            })
        programs[key] = {
            "degree": "PhD", "program_name": discipline.strip(),
            "overall_category_credits": {}, "overall_minimum_total": None,
            "named_courses_by_category": {}, "semesters": [],
            "entry_qualification_variants": OrderedDict([
                ("default", {
                    "entry_qualification_label": "PG Science/LA or UG/PG Engineering",
                    "overall_category_credits": cats,
                    "overall_minimum_total": total_val,
                }),
            ]),
        }
    if len(programs) != 4:
        review_flags.append({"reason": f"expected 4 PhD Science/LA disciplines in section 8.2, parsed {len(programs)}"})
    return programs


def backfill_blank_names(programs, review_flags):
    """Fallback only -- the markdown source names every course inline, so
    this should rarely fire; kept as a safety net per the task's explicit
    instruction, matched by course code against courses.json's own name."""
    with open(COURSES_PATH, encoding="utf-8") as f:
        courses = json.load(f)
    filled = 0
    for entry in programs.values():
        for cat, rows in entry.get("named_courses_by_category", {}).items():
            for row in rows:
                if not row.get("name"):
                    code = row["code"].split("/")[-1]
                    course = courses.get(code)
                    if course and course.get("name"):
                        row["name"] = course["name"]
                        filled += 1
                    else:
                        review_flags.append({"reason": "named course entry has a blank name and no courses.json fallback either", "code": row["code"]})
    return filled


def main():
    review_flags = []
    with open(MD_PATH, encoding="utf-8") as f:
        full_text = f.read()

    ic_rows = parse_ic_table(full_text, review_flags)
    common_sems = parse_common_first_two_semesters(full_text, review_flags)
    btech = parse_btech(full_text, ic_rows, common_sems, review_flags)
    msc = parse_msc(full_text, review_flags)
    mtech = parse_mtech(full_text, review_flags)
    phd_eng = parse_phd_engineering(full_text, review_flags)
    phd_sci = parse_phd_science(full_text, review_flags)

    programs = OrderedDict()
    for d in (btech, msc, mtech, phd_eng, phd_sci):
        programs.update(d)

    filled = backfill_blank_names(programs, review_flags)

    total_expected = 7 + 3 + 14 + 9 + 4
    if len(programs) != total_expected:
        review_flags.append({"reason": f"expected {total_expected} total program entries (7 BTech + 3 MSc + 14 MTech + 9 PhD-Engineering disciplines + 4 PhD-Science/LA disciplines), got {len(programs)}"})

    output = OrderedDict()
    output["_meta"] = {
        "source": "files/IIT_Bhilai_Courses_of_Study_Canonical.md",
        "generated_by": "scripts/parse_curriculum_md.py",
        "note": "Point-in-time markdown snapshot, not a repeatable PDF pipeline -- see README 'What's still needed'.",
    }
    output.update(programs)

    os.makedirs(os.path.dirname(OUT_PATH), exist_ok=True)
    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)
    with open(FLAGS_PATH, "w", encoding="utf-8") as f:
        json.dump(review_flags, f, indent=2, ensure_ascii=False)

    print(f"Programs parsed: {len(programs)} (expected {total_expected})")
    print(f"Names backfilled from courses.json: {filled}")
    print(f"Review flags: {len(review_flags)}")
    by_degree = defaultdict(int)
    for v in programs.values():
        by_degree[v["degree"]] += 1
    print("By degree:", dict(by_degree))


if __name__ == "__main__":
    main()
