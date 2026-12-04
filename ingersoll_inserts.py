"""Ingersoll insert / grade availability from the Gold-Rush Unified Catalog, read from page drawings.

Ingersoll's insert tables print a part-number column and a row of grade names (often rotated); which
grades an insert is sold in, and for which ISO groups, is drawn: small coloured marks in the grid cell,
one colour per ISO group (legend "■ = P ■ = M ■ = K ■ = N ■ = S"; a cell for several groups is split
into coloured pieces). Each mark is read as (part number on its line, grade column above it,
ISO group from its hue). Turning pages use stronger shades of the same hues, so the colour is
classified by hue, not matched exactly.

Rows go to the inserts table: iso_code = Ingersoll part number, grade, iso_group, product_family = the
page's series / chipbreaker heading, application from the catalog section.
"""
import colorsys
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

BRAND = "Ingersoll"
GRADE_RE = re.compile(r"^(?:IN\d{2,4}[A-Z]?|TT\d{4}|CT\d{4}|PV\d{4}|K\d{2}|P\d{2}|KB\d{2}A?|TB\d{3}|"
                      r"AW\d{2}|AB\d{2,4}|AS\d{2}|SC\d{2})$")
PART_RE = re.compile(r"^(?=.*\d)(?=.*[A-Z])[A-Z0-9][A-Z0-9.\-/]{4,}$")
# pdf page ranges of the catalog sections (Gold-Rush Unified Catalog)
SECTIONS = [(1, 470, "MILLING"), (471, 720, "DRILLING"), (881, 1199, "GENERAL TURNING"),
            (1200, 1299, "THREAD TURNING"), (1300, 1440, "PARTING AND GROOVING")]


def iso_from_fill(rgb) -> Optional[str]:
    r, g, b = rgb
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if s < 0.25 or v < 0.2:
        return None                      # black / white / grey: table rules and shading, not a mark
    deg = h * 360
    if 180 <= deg <= 250:
        return "P"
    if 40 <= deg < 70:
        return "M"
    if deg >= 340 or deg < 12:
        return "K"
    if 70 <= deg < 160:
        return "N"
    if 12 <= deg < 40:
        return "S"
    return None


def _section(pno: int) -> Optional[str]:
    return next((app for a, b, app in SECTIONS if a <= pno <= b), None)


def _family(page: pymupdf.Page) -> str:
    for l in page.get_text().split("\n"):
        t = l.strip()
        if re.search(r"\bSERIES\b|CHIPBREAKER", t) and len(t) < 80:
            return re.sub(r"\s+", " ", t)
    return ""


def parse_page(page: pymupdf.Page, source: str, application: str) -> Tuple[List[Dict], List[str]]:
    words = page.get_text("words")
    grades = [((w[0] + w[2]) / 2, (w[1] + w[3]) / 2, w[4]) for w in words if GRADE_RE.match(w[4])]
    if len(grades) < 1:
        return [], []
    parts = [((w[0] + w[2]) / 2, (w[1] + w[3]) / 2, w[0], w[4]) for w in words
             if PART_RE.match(w[4]) and not GRADE_RE.match(w[4])]
    marks = []
    for d in page.get_drawings():
        f, r = d.get("fill"), d["rect"]
        if not f or not (2.5 < r.width < 13 and 2.5 < r.height < 13):
            continue
        iso = iso_from_fill(f)
        if iso:
            marks.append(((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2, iso))
    fam = _family(page)
    out: Dict[Tuple[str, str, str], Dict] = {}
    for mx, my, iso in marks:
        # grade column: a grade name above the mark, within half a column of its x
        cols = [(abs(gx - mx), gy, g) for gx, gy, g in grades if gy < my and abs(gx - mx) < 8 and my - gy < 450]
        if not cols:
            continue
        _, gy, grade = min(cols)
        row = [(px, w) for px, py, x0, w in parts if abs(py - my) < 4.5 and px < mx - 10]
        if not row:
            continue
        part = max(row)[1]                       # the part number nearest the grid on that line
        out.setdefault((part, grade, iso), {
            "brand": BRAND, "iso_code": part, "ansi_code": "", "insert_shape": "", "chipbreaker": "",
            "corner_radius_mm": None, "grade": grade, "iso_group": iso, "recommendation": "",
            "product_family": fam, "application": application, "source": source, "page": page.number + 1})
    return list(out.values()), []


def parse_ingersoll_inserts(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    with pymupdf.open(path) as doc:
        for page in doc:
            app = _section(page.number + 1)
            if not app or "Grade" not in page.get_text():
                continue
            r, w = parse_page(page, source, app)
            rows += r
            warnings += w
    return rows, warnings


if __name__ == "__main__":
    import collections
    import sys
    rs, ws = parse_ingersoll_inserts(sys.argv[1], "x")
    print(len(rs), "rows,", len({r["iso_code"] for r in rs}), "inserts,", collections.Counter(r["application"] for r in rs))
    print(collections.Counter(r["grade"] for r in rs).most_common(30))
    print(collections.Counter(r["iso_group"] for r in rs))
