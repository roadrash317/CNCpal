"""Read ISCAR face grooving cutting data ("Machining Data for Face Machining", Face Grooving catalog).

Per material group (No. column) a cutting speed range and a feed for each tool line, one column
each, headed by the tool and its grade ("GFQR IC528", "PICCO IC228", "MIFR/MEFL 8 IC908",
"MIFR 10 IC908", "MIFR 15 IC908"). Speeds and feeds are often printed once for several groups in a
merged cell; each column draws its own rules, so a group's value is the cell of that column that
contains its row (as for the drill tables, iscar_holemaking).

Only page text and the table rules are read.
"""
import re
from typing import Dict, List, Tuple

import pymupdf

from iscar_catalog import _feed_text      # hand-checked feed misprints ('0.015-005', '0.015-0.7')
from iscar_holemaking import _cell, _columns, _feeds
from iscar_reaming import _row, _rng
from sandvik_catalog import _cx, _lines


def parse_face_machining_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 570]) for y, ws in _lines(page)]
    words = [w for y, ws in lines for w in ws]
    no = next((w for w in words if w[4] == "No."), None)
    vh = next((w for w in words if w[4] == "Speed"), None)
    if no is None or vh is None:
        return [], []
    groups = [w for w in words if w[1] > no[3] and abs(_cx(w) - _cx(no)) < 14 and re.fullmatch(r"\d{1,2}", w[4])]
    if len(groups) < 5:
        return [], []
    cols = _columns(page, min(w[1] for w in groups) - 4)
    vc_col = min(cols, key=lambda c: abs((c[0] + c[1]) / 2 - _cx(vh)))
    head = [w for w in words if no[1] - 50 < w[1] < no[3]]
    tools = []
    for c in cols:
        if c[0] < vc_col[1] - 1:
            continue
        hs = sorted((w for w in head if c[0] - 2 <= _cx(w) <= c[1] + 2), key=lambda w: (round(w[1]), w[0]))
        grade = next((w[4] for w in hs if re.fullmatch(r"IC\d{2,4}", w[4])), None)
        name = " ".join(w[4] for w in hs if not re.fullmatch(r"IC\d{2,4}|Feed|\(mm/rev\)", w[4])).replace("/ ", "/")
        if grade:
            tools.append((c, grade, name))
    if not tools:
        return [], [f"{where}: no tool columns with a grade; skipped"]
    out, warnings = [], []
    for g in groups:
        y = (g[1] + g[3]) / 2
        v = _rng(_cell(words, vc_col, y).replace(" ", ""))
        if not v:
            continue
        for c, grade, name in tools:
            f = _feeds(" ".join(_feed_text(t) for t in _cell(words, c, y).split()))
            if not f:
                continue
            out.append(_row(grade, name, "face grooving", g[4], "PARTING AND GROOVING", "fn", f, (v[0], None, v[1]),
                            (None, None), {"speed_note": "min-max"}, source, page.number + 1))
    return out, warnings


def parse_iscar_grooving(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            if "Machining Data for Face Machining" in page.get_text():
                r, w = parse_face_machining_page(page, source)
                rows += r
                warnings += w
    return rows, warnings
