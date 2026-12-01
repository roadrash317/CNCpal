"""Kennametal "Chip Control Geometries" pages: feed and depth-of-cut range per insert geometry.

Each page is a table "Select the geometry — based on feed rate and depth of cut". A row is one
insert geometry (e.g. MG-FW, MG-MP, -MS single sided). In the chart area each row has two boxes:
the upper one is the feed range (mm/rev) and the lower one the depth-of-cut range (mm). Six small
squares per row mark the ISO material groups (P M K N S H): a strong colour means the geometry is
for that group, a pale one that it isn't. The operation column ("finishing", "medium machining")
is a merged cell spanning several rows.

The table rules are thin filled rectangles, which give the row and operation-cell boundaries.
Kennametal prints ranges only, no starting value, so fn_start / ap_start stay empty.
"""
import re
from typing import Dict, List, Tuple

import pymupdf

BRAND = "Kennametal"
ISO = "PMKNSH"
START_NOTE = "Kennametal: for best results use the centre 60% of the feed range (catalogue page B30)"
RANGE = re.compile(r"^(\d+(?:,\d+)?)\s*[–-]\s*(\d+(?:,\d+)?)$")


def _num(s: str) -> float:
    return float(s.replace(",", "."))


def _thin_rules(page) -> List[Tuple[float, float, float]]:
    """(x0, x1, y) of the thin horizontal rectangles that draw the table rules."""
    out = []
    for g in page.get_drawings():
        for it in g["items"]:
            if it[0] == "re":
                r = it[1]
                if r.x0 >= 0 and r.height < 2.5 and r.width > 30:
                    out.append((r.x0, r.x1, (r.y0 + r.y1) / 2))
    return out


def _squares(page) -> List[Tuple[float, float, bool]]:
    """(x0, y0, strong) of the small ISO-group squares; strong = a saturated colour."""
    out = []
    for g in page.get_drawings():
        fill = g.get("fill")
        if not fill:
            continue
        for it in g["items"]:
            if it[0] == "re":
                r = it[1]
                if r.x0 >= 0 and 5 < r.width < 15 and 5 < r.height < 15:
                    out.append((r.x0, r.y0, min(fill) < 0.7))
    return out


def _bands(ys: List[float], top: float, bottom: float) -> List[Tuple[float, float]]:
    ys = sorted({round(y, 0) for y in ys if top - 1 <= y <= bottom + 1})
    return [(a, b) for a, b in zip(ys, ys[1:]) if b - a > 8]


def parse_geometry_page(page, source: str) -> Tuple[List[Dict], List[str]]:
    words = page.get_text("words")
    text = page.get_text()
    if "Select the geometry" not in text or "depth of cut" not in text or "Pictorial View" in text:
        return [], []           # (the Overview page explains the table with one example row)
    warnings: List[str] = []
    label = re.search(r"\n\s*([A-Z]\d{1,3})\s*\n", text)
    page_label = label.group(1) if label else str(page.number + 1)

    head = [w for w in words if w[4] == "operation"]
    style_head = [w for w in words if w[4] == "style"]
    geo_head = [w for w in words if w[4] == "geometry" and style_head and abs(w[1] - style_head[0][1]) < 15]
    if not head or not style_head or not geo_head:
        return [], [f"page {page_label}: table header not found"]
    top = max(head[0][3], style_head[0][3])
    rules = _thin_rules(page)
    # column edges: the distinct left ends of the rules (operation | insert style | geometry | ...)
    edges: List[float] = []
    for x0 in sorted(x0 for x0, _, y in rules if y > top - 2):
        if not edges or x0 - edges[-1] > 8:
            edges.append(x0)
    left_of = lambda x: max((e for e in edges if e <= x + 2), default=None)
    op_x0, style_x0, geo_x0 = left_of(head[0][0]), left_of(style_head[0][0]), left_of(geo_head[0][0])
    if None in (op_x0, style_x0, geo_x0) or not op_x0 < style_x0 < geo_x0:
        return [], [f"page {page_label}: table columns not found"]

    # rows: rules starting at the insert style column; operation cells: rules starting at the table edge
    row_rules = [y for x0, x1, y in rules if abs(x0 - style_x0) < 4 and y > top - 2]
    op_rules = [y for x0, x1, y in rules if abs(x0 - op_x0) < 4 and x1 <= style_x0 + 2 and y > top - 2]
    bottom = max(row_rules + op_rules) if row_rules else 0
    rows = _bands(row_rules + ([min(op_rules), max(op_rules)] if op_rules else []), top, bottom)
    ops = _bands(op_rules, top, bottom)
    scale = [w for w in words if w[4] in ("0,04", "0,1") and w[1] < top]
    chart_x0 = min(w[0] for w in scale) - 6 if scale else geo_x0 + 120
    squares = _squares(page)

    out = []
    for y0, y1 in rows:
        inside = [w for w in words if y0 < (w[1] + w[3]) / 2 < y1]
        style_words = sorted((w for w in inside if style_x0 <= w[0] < geo_x0 - 8), key=lambda w: (round(w[1]), w[0]))
        if not style_words:
            continue
        lines: Dict[int, List[str]] = {}
        for w in style_words:
            lines.setdefault(round(w[1] / 3), []).append(w[4])
        style_lines = [" ".join(v) for _, v in sorted(lines.items())]
        style = style_lines[0].replace("*", "").strip().lstrip(".")
        variant = " ".join(style_lines[1:]).strip()
        m = re.search(r"[-_]([A-Z0-9]+)$", style)
        if m:
            geometry = m.group(1)
        elif re.fullmatch(r"[A-Z]{2,4}", style):
            geometry = ""               # insert without a chipbreaker (flat top), e.g. MG, DCGR
        else:
            warnings.append(f"page {page_label}: no geometry name in '{style}'")
            continue
        boxes = sorted((w for w in inside if w[0] >= chart_x0 and RANGE.match(w[4])), key=lambda w: w[1])
        if len(boxes) != 2:
            warnings.append(f"page {page_label} {style}: {len(boxes)} range boxes, expected feed and depth")
            continue
        f_lo, f_hi = (_num(v) for v in RANGE.match(boxes[0][4]).groups())
        a_lo, a_hi = (_num(v) for v in RANGE.match(boxes[1][4]).groups())
        if not (f_lo < f_hi <= 5 and a_lo < a_hi and f_hi < a_hi * 2):
            warnings.append(f"page {page_label} {style}: feed {f_lo}-{f_hi} / depth {a_lo}-{a_hi} look swapped or wrong")
            continue
        sq = sorted((s for s in squares if style_x0 < s[0] < geo_x0 and y0 - 2 < s[1] < y1), key=lambda s: s[1])
        groups = [ISO[i] for i, s in enumerate(sq[:6]) if s[2]] if len(sq) >= 6 else []
        if len(sq) < 6:
            warnings.append(f"page {page_label} {style}: {len(sq)} ISO squares, groups left empty")
        mid = (y0 + y1) / 2
        op_band = next(((a, b) for a, b in ops if a <= mid <= b), None)
        op_words = [w for w in words if w[0] < style_x0 - 4 and w[0] >= op_x0
                    and op_band and op_band[0] < w[1] < op_band[1]]
        operation = re.sub(r"\s+", " ", " ".join(w[4] for w in sorted(op_words, key=lambda w: (round(w[1]), w[0]))))
        operation = re.sub(r"(ﬁ|fi) ?(?=n)", "fi", operation)
        out.append({
            "brand": BRAND, "application": "GENERAL TURNING",
            "insert_style": style, "geometry": geometry, "variant": variant,
            "operation": operation, "iso_groups": groups,
            "fn_min_mm_rev": f_lo, "fn_max_mm_rev": f_hi, "fn_start_mm_rev": None,
            "ap_min_mm": a_lo, "ap_max_mm": a_hi, "ap_start_mm": None,
            "start_note": START_NOTE,
            "source": source, "page": page.number + 1,
        })
    return out, warnings


def parse_kennametal_geometry(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    doc = pymupdf.open(path)
    rows, warnings = [], []
    for page in doc:
        r, w = parse_geometry_page(page, source)
        rows += r
        warnings += w
    return rows, warnings
