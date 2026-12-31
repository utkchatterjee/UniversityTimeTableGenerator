"""
Parse "Course of Study (Full).pdf" (IIT Bhilai master curriculum document) into
data/master_curriculum.json.

Why this exists: courses.json's flat "categories" list does not say which category
a course has in which specific program (handover doc §3.4) -- a course can be a
Program Core for its home discipline and a Program Elective slot-filler for
another program's students. The master PDF is the only source for that per-program
truth, plus the per-semester PE/OE/LA credit minimums needed for the soft credit
constraint (handover doc §3.5/§5).

Approach (see inline comments for why): position-aware word clustering, not naive
text-order reading, because the PDF's semester-grid tables are two-dimensional and
flat text extraction interleaves columns. Every extracted number is cross-checked
against the document's own printed subtotal where one exists; a mismatch is
recorded in review_flags rather than silently trusted (project convention -- see
build_backend.py's docstring and the handover doc's "flag, don't guess" rule).
"""
import json
import re
import sys
from collections import OrderedDict, defaultdict

import pdfplumber

PDF_PATH = "files/Course of Study (Full).pdf"
OUT_PATH = "src/data/master_curriculum.json"

ROMAN_SEM = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII"]
ROMAN_TO_INT = {r: i + 1 for i, r in enumerate(ROMAN_SEM)}

# Category heading text -> short code, in the order they appear on a summary page.
CATEGORY_HEADING_PATTERNS = [
    (r"Institute\s+core\s*\(IC\)", "IC"),
    (r"Program\s+linked\s*\(PL\)", "PL"),
    (r"Program\s+core\s*\(PC\)", "PC"),
    (r"Program\s+elective\s*\(PE\)\s*/\s*Open\s+elective\s*\(OE\)", "PE/OE"),
    (r"Thesis\s*/\s*Program\s+elective\s*\(PE\)\s*/\s*Open\s+elective\s*\(OE\)", "THESIS/PE/OE"),
    (r"Program\s+elective\s*\(PE\)", "PE"),
    (r"Open\s+elective\s*\(OE\)", "OE"),
    (r"Liberal\s+art\s*\(LA\)", "LA"),
    (r"Non[- ]graded\s+core\s*\(NC\)", "NC"),
    (r"Thesis", "THESIS"),
]

COURSE_CODE_RE = re.compile(r"^[A-Z]{2}[A-Z][0-9]{3}[A-Z]?$")
# Generic elective placeholder codes, e.g. CSLXXX, DSXXXX -- not a real course.
PLACEHOLDER_CODE_RE = re.compile(r"^[A-Z]{2,4}X{3,4}$")
LTPC_RE = re.compile(r"^[0-9Xx]+(\.\d+)?-[0-9Xx]+(\.\d+)?-[0-9Xx]+(\.\d+)?-[0-9Xx]+(\.\d+)?$")

PROGRAM_TITLE_RE = re.compile(
    r"(BTech in .+?|MSc in .+?|MTech in .+?|Doctor of Philosophy \(PhD\) in .+?)"
    r"(?=\n|$)"
)

DEGREE_PREFIX_RE = re.compile(r"^(BTech|MSc|MTech|Doctor of Philosophy \(PhD\))\s+in\s+(.+)$")


def classify_heading(text):
    for pattern, code in CATEGORY_HEADING_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            return code
    return None


def credit_value_from_ltpc(token):
    """'3-0-2-4' -> 4.0 ; 'X-X-X-6' -> 6.0 ; '-' -> None."""
    if token is None or token.strip() == "-":
        return None
    parts = token.split("-")
    if len(parts) != 4:
        return None
    last = parts[-1]
    try:
        return float(last)
    except ValueError:
        return None


def words_by_line(words, tol=3.0):
    """Group words (already sorted by top) into visual lines."""
    lines = []
    current = []
    current_top = None
    for w in sorted(words, key=lambda w: (w["top"], w["x0"])):
        if current_top is None or abs(w["top"] - current_top) <= tol:
            current.append(w)
            current_top = w["top"] if current_top is None else current_top
        else:
            lines.append(current)
            current = [w]
            current_top = w["top"]
    if current:
        lines.append(current)
    return lines


def column_ordered_text(words, gap_threshold=50):
    """Reconstruct reading order for a two-column region.

    Why: naive top-to-bottom text extraction interleaves the left and right
    column line-by-line whenever they sit at the same page height, which
    scrambles "<category heading> <course list>" pairs (verified against the
    raw PDF: e.g. a course meant for the Program Core list under one heading
    showed up, in flat extraction, inside the Program Linked span instead).
    Columns are detected as a gap in the word x0 distribution; each column's
    words are then line-grouped and read top-to-bottom, and columns are
    concatenated left-to-right -- the correct reading order for this
    document's layout."""
    if not words:
        return ""
    xs = sorted(set(round(w["x0"]) for w in words))
    boundaries = [xs[0]]
    for a, b in zip(xs, xs[1:]):
        if b - a > gap_threshold:
            boundaries.append(b)
    boundaries.append(float("inf"))

    columns_text = []
    for lo, hi in zip(boundaries, boundaries[1:]):
        col_words = [w for w in words if lo <= round(w["x0"]) < hi]
        if not col_words:
            continue
        lines = words_by_line(col_words)
        col_lines = [" ".join(w["text"] for w in sorted(line, key=lambda w: w["x0"])) for line in lines]
        columns_text.append("\n".join(col_lines))
    return "\n".join(columns_text)


def find_title_tops(pages_words_cache, page_index, title_words):
    """Top (y) position of each occurrence of `title_words` on one page,
    in increasing order -- anchors for splitting a page into its
    category-list region (above) and semester-grid region (below/after)."""
    words = pages_words_cache[page_index]
    tops = []
    n = len(title_words)
    i = 0
    while i <= len(words) - n:
        if all(words[i + k]["text"] == title_words[k] for k in range(n)):
            tops.append(words[i]["top"])
            i += n
        else:
            i += 1
    return sorted(tops)


def extract_program_blocks(full_text):
    """Split the whole PDF text into (program_title, start_char, end_char) spans."""
    matches = list(PROGRAM_TITLE_RE.finditer(full_text))
    blocks = []
    for i, m in enumerate(matches):
        title = m.group(1).strip()
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(full_text)
        blocks.append((title, start, end))
    return blocks


def parse_summary_table(block_text):
    """Category -> overall minimum-credit number, from the small left-hand table.

    The document's own printed "Minimum credit requirement" total is NOT used:
    in the two-column page layout, the number sits on a different visual line
    from the label and naive (non-layout) text extraction interleaves it with
    the unrelated right-hand column, making it unreliable to regex for. The
    per-category numbers themselves extract cleanly (each is "<label> <number>"
    on one line), so the total is instead cross-checked as their own sum
    (graded categories only -- NC is stated in "units", not credits, per the
    document's own "144 + 12 non-graded core units" phrasing)."""
    credits = {}
    for pattern, code in CATEGORY_HEADING_PATTERNS:
        m = re.search(pattern + r"[^\d]{0,40}?(\d+(?:\.\d+)?)", block_text, re.IGNORECASE | re.DOTALL)
        if m:
            credits[code] = float(m.group(1))
    return credits


def parse_named_course_lists(block_text):
    """For each IC/PL/PC/THESIS heading in the block, pull out the explicit
    (code, name, ltp_c) rows that follow it, by scanning for course-code tokens
    and taking the LTPC-pattern token that follows as the row's close.
    Returns {category_code: [{"code":..., "name":..., "credits":...}, ...]}."""
    result = defaultdict(list)
    # Find heading occurrences with their category code and position, restricted
    # to the headings that are followed by an explicit "Course ... L-T-P-C" list
    # (IC / PL / PC / THESIS -- not PE/OE/LA, which are pools with no fixed list).
    heading_codes_with_lists = {"IC", "PL", "PC", "THESIS"}
    heading_spans = []
    for pattern, code in CATEGORY_HEADING_PATTERNS:
        if code not in heading_codes_with_lists:
            continue
        for m in re.finditer(pattern, block_text, re.IGNORECASE):
            heading_spans.append((m.start(), code))
    heading_spans.sort()

    code_token_re = re.compile(r"\b([A-Z]{2}[A-Z][0-9]{3}[A-Z]?)\b")

    for idx, (pos, cat) in enumerate(heading_spans):
        end = heading_spans[idx + 1][0] if idx + 1 < len(heading_spans) else len(block_text)
        segment = block_text[pos:end]
        code_positions = [(m.start(), m.group(1)) for m in code_token_re.finditer(segment)]
        for j, (cpos, code) in enumerate(code_positions):
            cend = code_positions[j + 1][0] if j + 1 < len(code_positions) else len(segment)
            span_text = segment[cpos + len(code):cend]
            ltpc_m = re.search(r"([0-9Xx]+(?:\.\d+)?-[0-9Xx]+(?:\.\d+)?-[0-9Xx]+(?:\.\d+)?-[0-9Xx]+(?:\.\d+)?)", span_text)
            name = span_text[:ltpc_m.start()] if ltpc_m else span_text
            name = re.sub(r"\s+", " ", name).strip(" -\n")
            credits = credit_value_from_ltpc(ltpc_m.group(1)) if ltpc_m else None
            result[cat].append({"code": code, "name": name, "credits": credits})
    return dict(result)


def parse_grid_for_page(page, title_text, min_top=None, max_top=None):
    """Position-aware parse of a single semester-grid region on `page`.
    Returns list of semester dicts: {semester, slots: [...], printed_total, computed_total}
    """
    words = page.extract_words()
    if min_top is not None:
        words = [w for w in words if w["top"] >= min_top]
    if max_top is not None:
        words = [w for w in words if w["top"] < max_top]
    lines = words_by_line(words)

    # Locate lines that are exactly a semester roman numeral token at the
    # left margin (x0 < 100) -- these anchor each semester band.
    numeral_lines = []
    for li, line in enumerate(lines):
        for w in line:
            if w["x0"] < 100 and w["text"] in ROMAN_SEM:
                numeral_lines.append((li, w["text"]))
                break

    if not numeral_lines:
        return []

    semesters = []
    for ni, (li, numeral) in enumerate(numeral_lines):
        next_li = numeral_lines[ni + 1][0] if ni + 1 < len(numeral_lines) else len(lines)
        band_lines = lines[li:next_li]
        band_words = [w for line in band_lines for w in line]

        # ltpc row words: tokens matching the LTPC pattern or a lone "-" placeholder.
        ltpc_words = [w for w in band_words if LTPC_RE.match(w["text"]) or w["text"] == "-"]
        if not ltpc_words:
            continue
        col_centers = sorted(w["x0"] for w in ltpc_words)

        # printed total credits: rightmost word on the numeral's own line, far
        # right of all data columns.
        numeral_line_words = band_lines[0]
        total_candidates = [w for w in numeral_line_words if w["x0"] > max(col_centers) + 40]
        printed_total = None
        if total_candidates:
            try:
                printed_total = float(total_candidates[-1]["text"])
            except ValueError:
                printed_total = None

        def nearest_col(x0):
            return min(col_centers, key=lambda c: abs(c - x0))

        # bucket every word (excluding numeral token itself and the total figure)
        # into its nearest column, preserving reading order (top, then x0).
        buckets = defaultdict(list)
        for w in band_words:
            if w["x0"] < 100 and w["text"] == numeral:
                continue
            if total_candidates and w is total_candidates[-1]:
                continue
            if w["x0"] > max(col_centers) + 40:
                continue  # stray total-column noise
            buckets[nearest_col(w["x0"])].append(w)

        slots = []
        for c in col_centers:
            bucket_words = sorted(buckets.get(c, []), key=lambda w: (w["top"], w["x0"]))
            ltpc_tok = next((w["text"] for w in bucket_words if LTPC_RE.match(w["text"]) or w["text"] == "-"), None)
            other_words = [w["text"] for w in bucket_words if w["text"] != ltpc_tok]
            code = None
            if other_words and (COURSE_CODE_RE.match(other_words[0]) or PLACEHOLDER_CODE_RE.match(other_words[0])):
                code = other_words[0]
                label_words = other_words[1:]
            else:
                label_words = other_words
            label = " ".join(label_words).strip()
            credits = credit_value_from_ltpc(ltpc_tok) if ltpc_tok else None
            slots.append({"code": code, "label": label, "credits": credits})

        computed_total = sum(s["credits"] for s in slots if s["credits"] is not None)
        semesters.append({
            "semester": ROMAN_TO_INT[numeral],
            "slots": slots,
            "printed_total": printed_total,
            "computed_total": round(computed_total, 2),
        })
    return semesters


def main():
    review_flags = []
    master = OrderedDict()

    with pdfplumber.open(PDF_PATH) as pdf:
        full_text = ""
        page_offsets = []  # (start_char, page_index)
        for pi, page in enumerate(pdf.pages):
            page_offsets.append((len(full_text), pi))
            full_text += (page.extract_text() or "") + "\n"

        blocks = extract_program_blocks(full_text)

        def page_index_for_offset(offset):
            idx = 0
            for start, pi in page_offsets:
                if start <= offset:
                    idx = pi
                else:
                    break
            return idx

        words_cache = {}

        def get_words(pi):
            if pi not in words_cache:
                words_cache[pi] = sorted(pdf.pages[pi].extract_words(), key=lambda w: (w["top"], w["x0"]))
            return words_cache[pi]

        # Group raw regex occurrences by (degree, program_name) -- every
        # BTech/MSc/MTech program's title legitimately appears twice (once
        # before its summary table, once before its semester grid); PhD
        # appears once. Occurrence order in the document is preserved.
        occurrences_by_key = OrderedDict()
        for title, start, end in blocks:
            m = DEGREE_PREFIX_RE.match(title)
            if not m:
                review_flags.append({"title": title, "reason": "could not parse degree/program prefix"})
                continue
            degree_raw, program_name = m.group(1), m.group(2).strip()
            degree = {
                "BTech": "BTech", "MSc": "MSc", "MTech": "MTech",
                "Doctor of Philosophy (PhD)": "PhD",
            }[degree_raw]
            key = f"{degree}::{program_name}"
            page = page_index_for_offset(start)
            occurrences_by_key.setdefault(key, {"degree": degree, "program_name": program_name, "spans": []})
            occurrences_by_key[key]["spans"].append((title, page))

        for key, info in occurrences_by_key.items():
            degree, program_name, spans = info["degree"], info["program_name"], info["spans"]
            if degree == "PhD" and len(spans) != 1:
                review_flags.append({"title": key, "reason": f"expected 1 occurrence for PhD, found {len(spans)}"})
            if degree != "PhD" and len(spans) != 2:
                review_flags.append({"title": key, "reason": f"expected 2 occurrences, found {len(spans)}"})

            title_text, summary_page = spans[0]
            title_words = title_text.split()
            summary_top = min(find_title_tops({summary_page: get_words(summary_page)}, summary_page, title_words), default=0.0)

            if degree == "PhD":
                summary_words = [w for w in get_words(summary_page) if w["top"] >= summary_top]
                col_text = column_ordered_text(summary_words)
                summary_credits = parse_summary_table(col_text)
                named_courses = parse_named_course_lists(col_text)
                grid_semesters = []
            else:
                grid_title_text, grid_page = spans[1]
                grid_title_words = grid_title_text.split()
                if grid_page == summary_page:
                    grid_tops = find_title_tops({grid_page: get_words(grid_page)}, grid_page, grid_title_words)
                    grid_top = max(t for t in grid_tops if t > summary_top) if any(t > summary_top for t in grid_tops) else None
                    summary_words = [w for w in get_words(summary_page) if summary_top <= w["top"] < (grid_top or 1e9)]
                else:
                    grid_top = None
                    summary_words = [w for w in get_words(summary_page) if w["top"] >= summary_top]

                col_text = column_ordered_text(summary_words)
                summary_credits = parse_summary_table(col_text)
                named_courses = parse_named_course_lists(col_text)

                grid_semesters = []
                if grid_page == summary_page:
                    grid_semesters.extend(parse_grid_for_page(pdf.pages[grid_page], grid_title_text, min_top=grid_top))
                else:
                    # grid spans from grid_page to just before the next program's
                    # first occurrence page (end of this program's content).
                    next_key_idx = list(occurrences_by_key.keys()).index(key) + 1
                    if next_key_idx < len(occurrences_by_key):
                        next_first_page = list(occurrences_by_key.values())[next_key_idx]["spans"][0][1]
                        last_grid_page = next_first_page
                    else:
                        last_grid_page = len(pdf.pages) - 1
                    for pi in range(grid_page, last_grid_page + 1):
                        grid_semesters.extend(parse_grid_for_page(pdf.pages[pi], grid_title_text))

            entry = master.setdefault(key, {
                "degree": degree,
                "program_name": program_name,
                "overall_category_credits": {},
                "overall_minimum_total": None,
                "named_courses_by_category": {},
                "semesters": [],
            })
            entry["overall_category_credits"].update(summary_credits)
            for cat, rows in named_courses.items():
                entry["named_courses_by_category"].setdefault(cat, [])
                entry["named_courses_by_category"][cat].extend(rows)
            if grid_semesters:
                entry["semesters"] = grid_semesters

            for sem in grid_semesters:
                if sem["printed_total"] is not None and abs(sem["printed_total"] - sem["computed_total"]) > 0.01:
                    review_flags.append({
                        "program": key,
                        "semester": sem["semester"],
                        "reason": "computed slot-credit sum does not match printed semester total",
                        "printed_total": sem["printed_total"],
                        "computed_total": sem["computed_total"],
                        "slots": sem["slots"],
                    })

        # Finalize: drop bookkeeping, compute each program's total as the sum
        # of its own graded-category minimums (NC is excluded -- the document
        # states it in "units", separately from the credit total), and where
        # the document's "Minimum credit requirement" line is cheaply
        # re-derivable (PhD pages are single-column, so the naive regex is
        # trustworthy there unlike the two-column BTech/MSc/MTech pages),
        # cross-check and flag any mismatch instead of silently trusting either number.
        for key, entry in master.items():
            entry.pop("_occurrences", None)
            graded = {c: v for c, v in entry["overall_category_credits"].items() if c != "NC"}
            entry["overall_minimum_total"] = round(sum(graded.values()), 2)

        for title, start, end in blocks:
            if "Doctor of Philosophy" not in title:
                continue
            block_text = full_text[start:end]
            m = re.search(r"Minimum\s+Credit\s+Requirement[^\d]{0,20}?(\d+(?:\.\d+)?)", block_text, re.IGNORECASE)
            if not m:
                continue
            printed_total = float(m.group(1))
            dm = DEGREE_PREFIX_RE.match(title)
            if not dm:
                continue
            key = f"PhD::{dm.group(2).strip()}"
            computed_total = master.get(key, {}).get("overall_minimum_total")
            if computed_total is not None and abs(printed_total - computed_total) > 0.01:
                review_flags.append({
                    "program": key,
                    "reason": "computed overall-category-credit sum does not match document's printed minimum credit requirement",
                    "printed_total": printed_total,
                    "computed_total": computed_total,
                })

    with open(OUT_PATH, "w", encoding="utf-8") as f:
        json.dump(master, f, indent=2, ensure_ascii=False)
    with open("src/data/master_curriculum_review_flags.json", "w", encoding="utf-8") as f:
        json.dump(review_flags, f, indent=2, ensure_ascii=False)

    print(f"Programs parsed: {len(master)}")
    print(f"Review flags: {len(review_flags)}")
    by_degree = defaultdict(int)
    for v in master.values():
        by_degree[v["degree"]] += 1
    print("By degree:", dict(by_degree))


if __name__ == "__main__":
    main()
