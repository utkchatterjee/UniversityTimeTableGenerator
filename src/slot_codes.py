"""
Decode the institute's slot-code convention (handover doc S4) into concrete
(day, start, end) meeting times, and enumerate the valid slot-code "atoms" the
Phase-1 CP-SAT model may assign to an event.

WHY an atom catalog, not just decode(): Phase 1 does not interpret pre-existing
slot codes, it ASSIGNS them -- the venue data's existing slot_code/venue values
are informal faculty submissions (the reason this project exists is that those
clash), so the solver needs its own enumerated set of valid choices to pick
from, one per event, matching that event's required weekly contact hours.

Reverse-engineered convention (confirmed against two worked examples: plain
"E", and "O23" -- see handover S4) -- spot-check against real offerings before
fully trusting it; NOT drawn from an official institute spec.
"""
import itertools
import json
import os

_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "config", "slot_codes.json")

with open(_CONFIG_PATH, encoding="utf-8") as _f:
    _CFG = json.load(_f)

DAYS = _CFG["days"]
PERIODS = _CFG["periods"]
NUM_DAYS = len(DAYS)
NUM_PERIODS = len(PERIODS)
NUM_SLOTS = NUM_DAYS * NUM_PERIODS  # 40

_DAY_INDEX = {d: i for i, d in enumerate(DAYS)}
_PERIOD_START_INDEX = {p["start"]: p["index"] - 1 for p in PERIODS}
_PERIOD_END_INDEX = {p["end"]: p["index"] - 1 for p in PERIODS}
_PERIOD_BY_INDEX = {p["index"] - 1: p for p in PERIODS}

SINGLE_LETTER_CODES = _CFG["single_letter_codes"]
COMBINED_BLOCK_CODES = _CFG["combined_block_codes"]


def cell_index(day_index, period_index):
    """Flatten a (day, period) pair to 0..39, the grid cell used everywhere
    downstream (conflict matrices, room-capacity aggregation, diversity)."""
    return day_index * NUM_PERIODS + period_index


def cell_to_day_period(cell):
    return divmod(cell, NUM_PERIODS)


def period_info(period_index):
    """{"index": int, "start": "HH:MM", "end": "HH:MM"} for a 0-based period index."""
    return _PERIOD_BY_INDEX[period_index]


def period_index_for_start(start_time):
    return _PERIOD_START_INDEX[start_time]


def _occurrence_cells(code_letter):
    """(day_index, period_index) for every weekly occurrence of a single letter."""
    cells = []
    for day, start, _end in SINGLE_LETTER_CODES[code_letter]:
        cells.append((_DAY_INDEX[day], _PERIOD_START_INDEX[start]))
    return cells


def decode(code_string):
    """'<code>[<digit-suffix>]' -> list of (day_name, start, end) tuples.

    Single letters (A-M, X): recur on fixed days/times, almost always 3x/week
    (X once). A numeric suffix selects a SUBSET of occurrences by 1-based
    ordinal position in weekday order (e.g. E12 = Mon+Wed occurrences of E).

    Combined-block letters (N,O,P,Q,R,S,T,U,V,W): one contiguous 3-period
    block on one day. A numeric suffix selects a sub-range of periods WITHIN
    that block, in chronological order (O23 = periods 2-3 of O's block).
    """
    code_string = code_string.strip()
    letter = code_string[0]
    suffix = code_string[1:]

    if letter in SINGLE_LETTER_CODES:
        occurrences = SINGLE_LETTER_CODES[letter]  # [(day,start,end), ...]
        if not suffix:
            return [tuple(o) for o in occurrences]
        positions = [int(ch) for ch in suffix]
        return [tuple(occurrences[p - 1]) for p in positions]

    if letter in COMBINED_BLOCK_CODES:
        block = COMBINED_BLOCK_CODES[letter]
        day = block["day"]
        start_idx = _PERIOD_START_INDEX[block["start"]]
        end_idx = _PERIOD_END_INDEX[block["end"]]  # inclusive period index of block's last period
        block_periods = list(range(start_idx, end_idx + 1))  # 3 consecutive period indices
        if not suffix:
            chosen = block_periods
        else:
            positions = [int(ch) for ch in suffix]  # 1-based position within the block
            chosen = [block_periods[p - 1] for p in positions]
        # Merge consecutive chosen periods into one (day,start,end) meeting span.
        chosen = sorted(chosen)
        spans = []
        run_start = chosen[0]
        prev = chosen[0]
        for idx in chosen[1:]:
            if idx == prev + 1:
                prev = idx
                continue
            spans.append((run_start, prev))
            run_start = prev = idx
        spans.append((run_start, prev))
        return [
            (day, _PERIOD_BY_INDEX[s]["start"], _PERIOD_BY_INDEX[e]["end"])
            for s, e in spans
        ]

    raise ValueError(f"Unrecognized slot code letter: {code_string!r}")


def decode_to_cells(code_string):
    """Same as decode(), but as a list of flat grid-cell indices (0-39)."""
    code_string = code_string.strip()
    letter = code_string[0]
    suffix = code_string[1:]

    if letter in SINGLE_LETTER_CODES:
        occ_cells = _occurrence_cells(letter)
        if not suffix:
            positions = range(1, len(occ_cells) + 1)
        else:
            positions = [int(ch) for ch in suffix]
        return [cell_index(*occ_cells[p - 1]) for p in positions]

    if letter in COMBINED_BLOCK_CODES:
        block = COMBINED_BLOCK_CODES[letter]
        day_idx = _DAY_INDEX[block["day"]]
        start_idx = _PERIOD_START_INDEX[block["start"]]
        end_idx = _PERIOD_END_INDEX[block["end"]]
        block_periods = list(range(start_idx, end_idx + 1))
        if not suffix:
            chosen = block_periods
        else:
            positions = [int(ch) for ch in suffix]
            chosen = [block_periods[p - 1] for p in positions]
        return [cell_index(day_idx, p) for p in chosen]

    raise ValueError(f"Unrecognized slot code letter: {code_string!r}")


# ---------------------------------------------------------------------------
# Atom catalog for Phase 1: every valid slot-code the solver may assign to an
# event, grouped by how many weekly periods it occupies and whether it is a
# "spread" (single-letter, different day per occurrence -- for lecture/
# tutorial) or "block" (combined-letter, one contiguous sitting -- for lab)
# pattern.
# ---------------------------------------------------------------------------

_SPREAD_LETTERS = [l for l in SINGLE_LETTER_CODES if l != "X"]  # 3-occurrence letters
_BLOCK_LETTERS = list(COMBINED_BLOCK_CODES.keys())


def spread_atoms(n_periods):
    """Atoms for a lecture/tutorial needing n_periods one-hour meetings/week,
    each on a different day (the single-letter convention's own guarantee).
    n_periods in {1,2,3}."""
    if n_periods == 3:
        return [{"code": l, "cells": [cell_index(*c) for c in _occurrence_cells(l)]} for l in _SPREAD_LETTERS]
    if n_periods == 1:
        atoms = [{"code": "X", "cells": decode_to_cells("X")}]
        for l in _SPREAD_LETTERS:
            for pos in (1, 2, 3):
                atoms.append({"code": f"{l}{pos}", "cells": decode_to_cells(f"{l}{pos}")})
        return atoms
    if n_periods == 2:
        atoms = []
        for l in _SPREAD_LETTERS:
            for pair in itertools.combinations((1, 2, 3), 2):
                suffix = "".join(str(p) for p in pair)
                atoms.append({"code": f"{l}{suffix}", "cells": decode_to_cells(f"{l}{suffix}")})
        return atoms
    raise ValueError("spread_atoms supports n_periods in {1,2,3}")


def block_atoms(n_periods):
    """Atoms for a lab needing one contiguous sitting of n_periods hours on a
    single day. n_periods in {1,2,3}."""
    if n_periods == 3:
        return [{"code": l, "cells": decode_to_cells(l)} for l in _BLOCK_LETTERS]
    if n_periods in (1, 2):
        atoms = []
        for l in _BLOCK_LETTERS:
            windows = [(1, 2), (2, 3)] if n_periods == 2 else [(1,), (2,), (3,)]
            for w in windows:
                suffix = "".join(str(p) for p in w)
                atoms.append({"code": f"{l}{suffix}", "cells": decode_to_cells(f"{l}{suffix}")})
        return atoms
    raise ValueError("block_atoms supports n_periods in {1,2,3}")


def plan_sessions_for_hours(total_periods, pattern="spread"):
    """Split a required weekly period count into one or two sessions the
    atom catalog can realize, per-session period counts capped at 3 (the
    longest single sitting the grid supports).

    ASSUMPTION (flagged, not drawn from the handover doc): total_periods > 3
    is split into two sessions on different days (e.g. p=6 -> two 3-period
    lab sittings; p=4 -> one 3-period block + one single extra period).
    Observed L-T-P values in courses.json never exceed 6, so more than two
    sessions is never needed."""
    if total_periods <= 0:
        return []
    if total_periods <= 3:
        return [total_periods]
    if total_periods == 4:
        return [3, 1]
    if total_periods == 5:
        return [3, 2]
    if total_periods == 6:
        return [3, 3]
    raise ValueError(f"Unsupported weekly period count: {total_periods}")


def candidate_atoms(total_periods, pattern):
    """All valid (atom,) or (atom1, atom2) assignments for an event needing
    total_periods weekly hours, as lists of atom dicts. `pattern` is
    "spread" (lecture/tutorial) or "block" (lab)."""
    sessions = plan_sessions_for_hours(total_periods, pattern)
    atom_fn = spread_atoms if pattern == "spread" else block_atoms
    if not sessions:
        return []
    if len(sessions) == 1:
        return [[a] for a in atom_fn(sessions[0])]
    # two sessions: every combination, excluding same-day pairs (a lab/lecture
    # shouldn't need two sittings on the same day when one longer sitting
    # would do -- this is a modeling choice to keep the candidate set sane).
    combos = []
    first_atoms = atom_fn(sessions[0])
    second_atoms = atom_fn(sessions[1])
    for a1 in first_atoms:
        days1 = {cell_to_day_period(c)[0] for c in a1["cells"]}
        for a2 in second_atoms:
            days2 = {cell_to_day_period(c)[0] for c in a2["cells"]}
            if days1 & days2:
                continue
            combos.append([a1, a2])
    return combos
