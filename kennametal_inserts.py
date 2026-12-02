"""Read Kennametal insert / grade availability tables (Master Catalog 2018 Vol. 1, metric) without an LLM.

Kennametal's insert pages print, per page:

* a grade selection grid at the top: one line per ISO group (P M K N S H) with a first-choice
  (glyph \\x02, a filled marker) or alternate-choice (\\x03, an open marker) mark under each grade
  column;
* one or more insert tables: a geometry title (e.g. "CNMG-MP"), the grade names printed on a few
  staggered lines above the columns, a header line ending in "catalogue number", then one row per
  insert: ISO catalogue number, dimensions, and a cell per grade, "\\x02" where the insert is sold
  in that grade and "-" where it isn't.

Each sold insert x grade becomes one inserts row per ISO group the grid marks for that grade
(recommended / complementary), or one row with iso_group '' when the grid marks none.

Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _cx, _lines

BRAND = "Kennametal"
SOLD, FIRST, ALT = ("\x02", "•"), "\x02", "\x03"     # sold: Master catalog glyph, Innovations bullet
ISO = "PMKNSH"
GRADE_RE = re.compile(r"^(?:K[A-Z]{0,3}\d{1,4}[A-Z]?|KU25T|KY\d{4}|CD\d{3,4})$")
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-/]{4,}$")
# section (top of the page) -> cutting_data application
SECTIONS = [("groov", "PARTING AND GROOVING"), ("cut-off", "PARTING AND GROOVING"),
            ("thread", "THREAD TURNING"), ("mill", "MILLING"), ("drill", "DRILLING")]


def _application(top: str) -> str:
    for key, app in SECTIONS:
        if key in top.lower():
            return app
    return "GENERAL TURNING"


def parse_insert_page(page: pymupdf.Page, source: str, prev_title: str = "", brand: str = BRAND,
                      grade_re: re.Pattern = GRADE_RE, order_numbers: bool = False) -> Tuple[List[Dict], List[str]]:
    """order_numbers: the WIDIA layout, where a sold cell is blank and the order number is printed
    just above the row, under the grade column."""
    where = f"page {page.number + 1}"
    text = page.get_text()
    if not any(m in text for m in SOLD) or "umber" not in text:
        return [], []
    L = [(y, ws) for y, ws in _lines(page) if ws]
    top = " ".join(w[4] for y, ws in L if y < 30 for w in ws)
    application = _application(top)
    rows: List[Dict] = []
    warnings: List[str] = []
    # grade selection grids: lines with an ISO letter followed by first / alternate marks
    grids = []          # (y, iso, [(x, mark)])
    words = [w for y, ws in L for w in ws]     # _lines splits the marker glyphs into words
    for lw in words:
        if lw[4] in ISO and len(lw[4]) == 1 and lw[0] > 150:
            ly = (lw[1] + lw[3]) / 2
            # marks on the letter's row, right of it (the line grouping can split a row in two,
            # and the "first choice / alternate choice" legend shares rows with the grid, left of it)
            marks = [w for w in words if w[4] in (FIRST, ALT) and w[0] > lw[0]
                     and abs((w[1] + w[3]) / 2 - ly) < 4]
            if marks:
                grids.append((ly, lw[4], [(_cx(m), m[4]) for m in marks]))
    heads = [k for k, (y, ws) in enumerate(L)
             if any(w[4].lower() == "number" for w in ws) and ws[0][0] < 120]
    prev_end = 0.0
    for h, k in enumerate(heads):
        hy = L[k][0]
        end = L[heads[h + 1]][0] if h + 1 < len(heads) else 10_000
        # this table's grade names: between the previous table's last row and its header line
        band = [(y, ws) for y, ws in L if prev_end < y < hy]
        # grade names: vertical in the Master catalogs, horizontal in the Innovations catalogs; a
        # column spans the name's width
        spans = sorted({(round(w[0], 1), round(w[2], 1), w[4]) for y, ws in band for w in ws
                        if w[0] > 150 and grade_re.match(w[4])})
        cols = [(round((a + b) / 2, 1), g) for a, b, g in spans]
        # title: "■ CNMG-MP" (Master) or "Positive Inserts • CCMT-FP" (Innovations), nearest the table
        title = next((" ".join(w[4] for w in ws if w[4] not in (FIRST, ALT) and not grade_re.match(w[4]))
                      for y, ws in reversed(band) if ws[0][0] < (300 if order_numbers else 120) and len(ws) > 1
                      and ws[-1][0] < 560
                      and (ws[0][4] in (FIRST, ALT) or any(w[4] == "•" for w in ws))), "")
        if not title:
            # continuation page: "(Groove and Turn • Chip Control — continued)", else the page before's
            cont = next((" ".join(w[4] for w in ws if w[0] < 300) for y, ws in L
                         if "continued)" in " ".join(w[4] for w in ws)), "")
            title = re.sub(r"^\(|\s*—\s*continued\)$", "", cont).strip() or prev_title
        title = re.sub(r"^\(|\s*—\s*continued\)$", "", title).strip()
        prev_title = title
        hdr = L[k][1] + [w for y, ws in L if 0 < hy - y < 14 for w in ws]
        re_x = next((_cx(w) for w in hdr if w[4] in ("R\x04", "RE", "Rε")), None)
        body = [(y, ws) for y, ws in L if hy < y < end]
        ansi_col = any(w[4] == "ANSI" for w in hdr)
        # rows: a catalogue number (letters and digits; Innovations solid tools lead with a numeric
        # order number) and at least one cell ('-' or a sold mark) under the grade columns
        def codes(ws):
            return [w[4] for w in ws if w[0] < 260 and CODE_RE.match(w[4]) and re.search(r"[A-Z]", w[4])
                    and re.search(r"\d", w[4])]
        table_rows = [(y, ws) for y, ws in body if codes(ws) and ws[0][0] < 120
                      and any((w[4] == "-" or w[4] in SOLD) and w[0] > 150 for w in ws)]
        if table_rows:
            prev_end = table_rows[-1][0]
        if not table_rows:
            continue
        if not cols:
            warnings.append(f"{where}: table '{title}' without grade columns; skipped")
            continue
        xs = [c[0] for c in cols]
        gap = min((b - a for a, b in zip(xs, xs[1:])), default=10)
        half = [max(gap / 2 + 1, (b - a) / 2 + 4) for a, b, _ in spans]     # a mark sits under its name
        # the grid that belongs to this table: the nearest set of ISO lines above its grade names
        above = [g for g in grids if g[0] < hy]
        grid: Dict[str, Dict[str, str]] = {}           # grade -> {iso: mark}
        if above:
            gy = max(g[0] for g in above)
            block = [g for g in above if gy - 70 < g[0] <= gy]
            for _, iso, marks in block:
                for mx, mark in marks:
                    j = min(range(len(xs)), key=lambda j: abs(xs[j] - mx))
                    if abs(xs[j] - mx) <= half[j]:
                        grid.setdefault(cols[j][1], {})[iso] = mark
        for i, (y, ws) in enumerate(table_rows):
            cs = codes(ws)
            code, ansi = cs[0], (cs[1] if ansi_col and len(cs) > 1 else "")
            cells = [w for w in ws if (w[4] == "-" or w[4] in SOLD) and w[0] > min(xs) - gap - 20]
            if order_numbers:
                above_y = table_rows[i - 1][0] if i else hy
                cells += [w[:4] + (SOLD[0],) + tuple(w[5:]) for ly, lws in L if above_y < ly < y
                          for w in lws if re.fullmatch(r"\d{7}", w[4]) and w[0] > min(xs) - gap - 20]
            radius = next((float(w[4].replace(",", ".")) for w in ws[1:] if re_x is not None
                           and abs(_cx(w) - re_x) < 8 and re.fullmatch(r"\d+(,\d+)?", w[4])), None)
            for c in cells:
                if c[4] not in SOLD:
                    continue
                j = min(range(len(xs)), key=lambda j: abs(xs[j] - _cx(c)))
                if abs(xs[j] - _cx(c)) > half[j]:
                    warnings.append(f"{where}: {code}: mark at x={_cx(c):.0f} under no grade column")
                    continue
                grade = cols[j][1]
                shape = re.match(r"^([A-Z]{4})\d", code)
                base = {"brand": brand, "iso_code": code, "ansi_code": ansi,
                        "insert_shape": shape.group(1) if shape else "",
                        "chipbreaker": title.split("-", 1)[1] if re.fullmatch(r"[A-Z]{4}-[A-Z0-9]+", title) else "",
                        "corner_radius_mm": radius if radius is not None and radius <= 25 else None, "grade": grade, "product_family": title,
                        "application": application, "insert_size": "", "dc_min_mm": None, "dc_max_mm": None,
                        "tool_families": [], "source": source, "page": page.number + 1}
                marks = grid.get(grade, {})
                if not marks:
                    rows.append(base | {"iso_group": "", "recommendation": ""})
                for iso, mark in marks.items():
                    rows.append(base | {"iso_group": iso,
                                        "recommendation": "recommended" if mark == FIRST else "complementary"})
    return rows, warnings


def parse_single_grade_page(page: pymupdf.Page, source: str) -> List[Dict]:
    """Innovations Fall 2026 layout: one grade per table, named at the end of the header line
    ("ISO Catalog Number D D1 L10 S Rê KCP25C"), each row giving the order number under it; the
    geometry title ("DNMG-MV") and a one-column ISO grid (Primary / Secondary) sit above."""
    L = [(y, ws) for y, ws in _lines(page) if ws]
    rows: List[Dict] = []
    heads = [k for k, (y, ws) in enumerate(L) if any(w[4] == "Number" for w in ws) and ws[0][0] < 120
             and GRADE_RE.match(ws[-1][4])]
    for h, k in enumerate(heads):
        hy, hws = L[k]
        grade, gx = hws[-1][4], hws[-1][0]
        re_x = next((_cx(w) for w in hws if w[4] in ("Rê", "R\x04", "RE")), None)
        prev = L[heads[h - 1]][0] if h else 0
        title = next((ws[0][4] for y, ws in reversed(L[:k]) if prev < y < hy and len(ws) == 1
                      and ws[0][0] < 120 and re.fullmatch(r"[A-Z0-9]{4}-[A-Z0-9]+", ws[0][4])), "")
        grid = {}
        for y, ws in L:
            if prev < y < hy:
                letters = [w for w in ws if w[4] in ISO and len(w[4]) == 1 and w[0] > 400]
                marks = [w for w in ws if w[4] in (FIRST, ALT) and letters and w[0] > letters[0][0]]
                if letters and marks:
                    grid[letters[0][4]] = "recommended" if marks[0][4] == FIRST else "complementary"
        for y, ws in L[k + 1:]:
            if not (ws[0][0] < 120 and CODE_RE.match(ws[0][4]) and re.search(r"[A-Z]", ws[0][4])
                    and any(abs(w[0] - gx) < 15 and re.fullmatch(r"\d{6,8}", w[4]) for w in ws)):
                break
            code = ws[0][4]
            shape = re.match(r"^([A-Z]{4})\d", code)
            radius = next((float(w[4].replace(",", ".")) for w in ws if re_x is not None
                           and abs(_cx(w) - re_x) < 8 and re.fullmatch(r"\d+(,\d+)?", w[4])), None)
            base = {"brand": BRAND, "iso_code": code, "ansi_code": "",
                    "insert_shape": shape.group(1) if shape else "",
                    "chipbreaker": title.split("-", 1)[1] if title else "",
                    "corner_radius_mm": radius, "grade": grade, "product_family": title,
                    "application": "GENERAL TURNING", "insert_size": "", "dc_min_mm": None, "dc_max_mm": None,
                    "tool_families": [], "source": source, "page": page.number + 1}
            rows += [base | {"iso_group": iso, "recommendation": rec} for iso, rec in grid.items()] \
                or [base | {"iso_group": "", "recommendation": ""}]
    return rows


def parse_kennametal_inserts(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    title = ""
    with pymupdf.open(path) as doc:
        for page in doc:
            r, w = parse_insert_page(page, source, title)
            r = r or parse_single_grade_page(page, source)
            title = r[-1]["product_family"] if r else title
            rows += r
            warnings += w
    return rows, warnings
