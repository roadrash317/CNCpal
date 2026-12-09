"""Read ISCAR's "Tap Selection Guide and Cutting Speed Recommendations" (Tapping catalog) without an LLM.

The table spreads over two facing pages: the left page lists the material groups (Material No.)
with chip type and coolant, the right page gives one column per tap type with the speed range in
m/min per group row (matched by height). Each column is defined by its header rows: tap colour
code, tool material (HSS / HSS-E), surface treatment / coating (TI, ST, NI), flute (straight or
R40° spiral), lead according to DIN 2197 (B, C) and the hole types it suits. A cell is a speed range
followed by its suitability mark (• or ••), which is kept in modifiers. The SFM copy of the spread
(the next two pages) is skipped.

Tool material and coating are stored as the grade ("HSS-E TI"); the rest describes the tap in
`operation`. Taps feed one pitch per revolution, so no feed is stored.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from iscar_reaming import _row, _rng
from sandvik_catalog import _cx, _lines, _words

HEADER_ROWS = ["code", "material", "coating", "flute", "lead", "holes"]


def parse_tap_spread(left: pymupdf.Page, right: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {right.number + 1}"
    lines = [(y, [w for w in ws if 40 < w[0] < 560]) for y, ws in _lines(right)]
    lines = [(y, ws) for y, ws in lines if ws]
    unit = next(((y, ws) for y, ws in lines if sum(1 for w in ws if w[4].lower() == "m/min") >= 5), None)
    if unit is None:
        return [], []
    xs = [w[0] for w in unit[1] if w[4].lower() == "m/min"]
    bounds = [(x - 6, (xs[k + 1] - 6) if k + 1 < len(xs) else 560) for k, x in enumerate(xs)]
    col_of = lambda w: next((k for k, (a, b) in enumerate(bounds) if a <= w[0] < b), None)
    # header rows above the unit line, top to bottom. On a single page (ALUMINUM p59) the row labels sit
    # left of the columns and the hole-type cell wraps over three short lines ("1-2-3-" / "4-5"): keep
    # only words over the columns and merge lines printed within a few points of each other
    merged = []
    for y, ws in lines:
        if not (unit[0] - 160 < y < unit[0] - 2):
            continue
        ws = [w for w in ws if w[0] >= bounds[0][0] - 8]
        if not ws:
            continue
        if merged and y - merged[-1][2] < 7:
            merged[-1][1].extend(ws)
            merged[-1][2] = y
        else:
            merged.append([y, list(ws), y])
    head = []
    for y, ws, _ in merged:
        cols = {}
        for w in sorted(ws, key=lambda w: w[1]):
            k = min(range(len(xs)), key=lambda i: abs(_cx(w) - (bounds[i][0] + bounds[i][1]) / 2))
            cols.setdefault(k, []).append(w[4])
        if len(cols) >= len(xs) - 1:
            head.append((y, [(k, "".join(v)) for k, v in cols.items()]))
    head = head[-len(HEADER_ROWS):]
    if len(head) != len(HEADER_ROWS):
        return [], [f"{where}: tap header rows not found; skipped"]
    spec = [dict() for _ in xs]
    for name, (y, ws) in zip(HEADER_ROWS, head):
        for k, text in ws:
            spec[k][name] = text.replace("(1)", "")
    top = unit[0] if left is right else 150     # one page: the hole-type sketches above are numbered 1-5
    groups = [((w[1] + w[3]) / 2, w[4]) for w in _words(left) if w[0] < 70 and w[1] > top
              and re.fullmatch(r"\d{1,2}", w[4])]
    # the two facing pages need not be printed at the same height or row spacing: with as many speed
    # rows as groups, pair them in order; otherwise anchor the first row on the first group
    data = [((ws[0][1] + ws[0][3]) / 2, ws) for y, ws in lines if y > unit[0] + 2 and any(_rng(w[4]) for w in ws)]
    groups.sort()
    if len(data) == len(groups):
        pairs = [(g, ws) for (cy, ws), g in zip(data, groups)]
    else:
        shift = (groups[0][0] - data[0][0]) if data and groups else 0
        pairs = []
        for cy, ws in data:
            g = min(groups, key=lambda g: abs(g[0] - (cy + shift)), default=None)
            if g is None or abs(g[0] - (cy + shift)) > 3:
                warnings_ = f"{where}: {len(data)} speed rows for {len(groups)} groups don't line up; skipped"
                return [], [warnings_]
            pairs.append((g, ws))
    out, warnings = [], []
    for grp, ws in pairs:
        for w in ws:
            v = _rng(w[4])
            if not v or "." in w[4]:
                continue
            k = col_of(w)
            if k is None:
                continue
            mark = next((m[4] for m in ws if m[4] in ("•", "••") and col_of(m) == k and m[0] > w[0]), "")
            s = spec[k]
            grade = " ".join(x for x in (s.get("material", ""), s.get("coating", "")) if x and x != "-")
            flute = "straight flute" if s.get("flute") in ("-", None) else f"spiral flute {s['flute']}"
            op = f"tap colour code {s.get('code', '')}, {flute}, lead {s.get('lead', '')}, hole types {s.get('holes', '')}"
            out.append(_row(grade, "Taps (Tap Selection Guide)", op, grp[1], "TAPPING", "fn", (None, None, None),
                            (v[0], None, v[1]), (None, None),
                            {"speed_note": "min-max", "suitability": mark,
                             "feed_note": "taps feed one thread pitch per revolution"}, source, right.number + 1))
    return out, warnings


def parse_iscar_tapping(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for i in range(1, doc.page_count):
            left, right = doc[i - 1], doc[i]
            lt = left.get_text()
            if "Tap Selection Guide" in lt and "Material No" in lt and "SFM" not in right.get_text():
                # the whole table on one page (aluminium groups only) or spread over two
                one = lt.count("m/min") >= 5
                r, w = parse_tap_spread(left, left if one else right, source)
                rows += r
                warnings += w
    return rows, warnings
