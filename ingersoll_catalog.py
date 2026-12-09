"""Ingersoll Cutting Tools operating guidelines, read from page text without an LLM.

Ingersoll (an IMC company, like ISCAR) prints its hole-making guidelines (Gold-Rush unified catalog:
center drills 45Z, Spot-In FAK / Y, DR solid carbide drills, QuadDrill Q / QA / QF, QuadBore 15S /
15C, gun drills) as tables keyed on a "Material Number": the VDI 3323 groups 1-41, the same numbers as
ISCAR's material groups, so materials link through ISCAR's group list (load_ingersoll.py).

    ISO | Material Number | Cutting Speed (SFM) | Feed (in/rev) ø.118 - ø.185 | ... | [Insert Grade*]

A table has one speed column and a feed column per drill-diameter band, or (gun drills) a speed
column per band and no feed. Two tables can sit side by side (Spot-In FAK and Y). Where an "Insert
Grade" column is printed (QuadBore), a grade label sits in the middle of the rows it covers; each row
takes the nearest label in its ISO block.

Rows: one per material group x diameter band, speeds and feeds as independent ranges, converted to
metric (SFM / 3.28084, in x 25.4). grade = the insert grade where printed, else the tool series
("Q / QA / QF"); tool_family = the table's title.
"""
import collections
import itertools
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _cx

BRAND = "Ingersoll"
SFM_TO_M = 1 / 3.28084
ISO_BLOCKS = [("P", 1, 11), ("M", 12, 14), ("K", 15, 20), ("N", 21, 30), ("S", 31, 37), ("H", 38, 41)]
RANGE_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)$")
FEED_RE = re.compile(r"^(\.\d+)[\"”“]?\s*[-–]\s*(\.\d+)[\"”“]?$")
DIA_RE = re.compile(r"[øØE]\s?(\d*\.\d+)")
GRADE_RE = re.compile(r"^IN\s?\d{2,4}[A-Z]?$")


def iso_of(group: int) -> str:
    return next(letter for letter, lo, hi in ISO_BLOCKS if lo <= group <= hi)


def _words_lines(words, tol: float = 3.0):
    lines: List[List] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        if lines and abs((lines[-1][0][1] + lines[-1][0][3]) / 2 - (w[1] + w[3]) / 2) < tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(l, key=lambda w: w[0]) for l in lines]


def _diameters(text: str) -> Tuple[Optional[float], Optional[float]]:
    ds = [float(x) for x in DIA_RE.findall(text)]
    if not ds:
        return None, None
    return ds[0], ds[-1]


def family_name(title: str) -> str:
    """'SERIES 45Z - CENTER DRILL' -> 'Ingersoll 45Z - Center Drill'; 'SERIES Q, SERIES QA, SERIES QF' ->
    'Ingersoll Q, QA, QF'. Series codes (letters with digits, or up to 3 letters) keep their case."""
    t = re.sub(r"SERIES\s+", "", title).replace("GUN DRILL", "Gun Drill")
    words = [w if re.search(r"\d", w) else re.sub(r"[A-Z]{4,}", lambda m: m.group().capitalize(), w) for w in t.split()]
    return "Ingersoll " + " ".join(words)


def series_of(title: str) -> str:
    """'SERIES Q, SERIES QA, SERIES QF' -> 'Q / QA / QF'; '15S' -> '15S'; 'SERIES “FAK” DRILL' -> 'FAK'."""
    found = re.findall(r"SERIES\s+[“\"]?([A-Z0-9]+)[”\"]?", title)
    if found:
        return " / ".join(found)
    m = re.match(r"^([0-9]{1,2}[A-Z]|[A-Z]{1,3})\b", title)
    if m and m.group(1) not in ("GUN",):
        return m.group(1)
    return title.title()


def _title(lines, header_y: float, x0: float, x1: float) -> str:
    """The nearest title line above the table's header, within its x range: 'SERIES 45Z - CENTER DRILL'."""
    out: List[str] = []
    for ws in sorted(lines, key=lambda l: -l[0][1]):
        y = ws[0][1]
        if y >= header_y - 4:
            continue
        mine = [w for w in ws if x0 - 40 <= w[0] and w[2] <= x1 + 10 and w[4] != "(CONT.)"]
        text = " ".join(w[4] for w in mine).strip()
        if not text or text.upper() != text or len(text) > 70:
            if out:
                break
            continue
        if out and not text.endswith(","):
            break                     # the line above continues the title only if it ends with a comma
        if re.search(r"SERIES|GUIDELINES|DRILL", text):
            out.insert(0, text)
            if not text.endswith(",") and len(out) > 1:
                break
        elif out:
            break
    title = re.sub(r"\s*OPERATING GUIDELINES-?\s*", " ", " ".join(out)).strip(" -")
    return re.sub(r"\s+", " ", title)


def parse_group_tables(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            words = page.get_text("words")
            anchors = sorted((w for w in words if w[4] == "Number"), key=lambda w: w[0])
            if not anchors or "Material" not in {w[4] for w in words}:
                continue
            if "INGERSOLL ISO MATERIAL GROUPS" in page.get_text():
                continue          # p668: the group definitions themselves, no speeds
            where = f"page {page.number + 1}"
            lines = _words_lines(words)
            for k, a in enumerate(anchors):
                x0, x1 = a[0] - 30, (anchors[k + 1][0] - 45 if k + 1 < len(anchors) else page.rect.width)
                num_x = _cx(a)
                # data rows: a group number 1-41 under the "Number" heading
                data = []
                for ws in lines:
                    if ws[0][1] <= a[3]:
                        continue
                    g = next((w for w in ws if abs(_cx(w) - num_x) < 12 and re.fullmatch(r"\d{1,2}", w[4])), None)
                    if g and 1 <= int(g[4]) <= 41:
                        data.append((int(g[4]), (g[1] + g[3]) / 2, [w for w in ws if g[2] < w[0] < x1 - 2]))
                if len(data) < 10:
                    continue
                first_y = min(y for _, y, _ in data)
                # columns: the cell groups of the fullest data row (words closer than 8 pt form one cell)
                def groups(ws):
                    out = []
                    for w in ws:
                        if out and w[0] - out[-1][-1][2] < 8:
                            out[-1].append(w)
                        else:
                            out.append([w])
                    return out
                widest = max((groups(ws) for _, _, ws in data), key=len)
                cols: List[Dict] = [{"x": (g[0][0] + g[-1][2]) / 2, "text": ""} for g in widest]
                if grade_col_x := next((_cx(w) for w in words if w[4] in ("Insert", "Grade*", "Grade")
                                        and a[1] - 14 <= w[1] < first_y), None):
                    if not any(abs(c["x"] - grade_col_x) < 20 for c in cols):
                        cols.append({"x": grade_col_x, "text": ""})
                # headings: the words between the heading lines and the first data row, to the nearest column
                for w in sorted((w for w in words if a[1] - 14 <= w[1] < first_y - 6 and num_x + 15 < _cx(w) < x1),
                                key=lambda w: (round(w[1]), w[0])):
                    c = min(cols, key=lambda c: abs(c["x"] - _cx(w)))
                    if abs(c["x"] - _cx(w)) < 40:
                        c["text"] += " " + w[4]
                for c in cols:
                    t = c["text"]
                    c["kind"] = "speed" if "Speed" in t else "feed" if "Feed" in t else "grade" if "Grade" in t or "Insert" in t else ""
                    c["dia"] = _diameters(t)
                speed_cols = [c for c in cols if c["kind"] == "speed"]
                feed_cols = [c for c in cols if c["kind"] == "feed"]
                grade_col = next((c for c in cols if c["kind"] == "grade"), None)
                if not speed_cols:
                    warnings.append(f"{where}: table at x={num_x:.0f} has no speed column; skipped")
                    continue
                def cell(ws, c):
                    """The words of a row whose nearest column is c."""
                    near = [w for w in ws if min(cols, key=lambda c2: abs(c2["x"] - _cx(w))) is c
                            and abs(c["x"] - _cx(w)) < 40]
                    return " ".join(w[4] for w in near)

                # merged cells (a speed or feed printed once for several groups, QwikTwist drills) can't be
                # told apart from the rows' own borders: a block with some filled and some blank cells in a
                # column is skipped. A wholly blank block is "not recommended" (gun drills in S / H).
                merged = False
                for c in speed_cols + feed_cols:
                    for letter, lo_g, hi_g in ISO_BLOCKS:
                        filled = [bool(cell(ws, c).strip()) for g, _, ws in data if lo_g <= g <= hi_g and g not in (29, 30)]
                        if any(filled) and not all(filled):
                            merged = True
                if merged:
                    if "REPLACEABLE POINT DRILLS" not in page.get_text():      # QwikTwist: parse_qwiktwist
                        warnings.append(f"{where}: table at x={num_x:.0f} has merged cells (one value for "
                                        "several material groups); not read")
                    continue
                title = _title(lines, a[1], x0, x1)
                series = series_of(title)

                labels = []          # (group, grade) where a grade label is printed
                if grade_col:
                    for g, y, ws in data:
                        t = cell(ws, grade_col).replace(" ", "")
                        if re.fullmatch(r"IN\d{2,4}[A-Z]?", t):
                            labels.append((g, t))
                for g, y, ws in data:
                    iso = iso_of(g)
                    grade = series
                    if grade_col:
                        same = [(abs(g2 - g), gr) for g2, gr in labels if iso_of(g2) == iso]
                        if not same:
                            continue
                        grade = min(same)[1]
                    # (speed column, feed column, diameter band) per printed band
                    bands = []
                    if feed_cols:
                        for fc in feed_cols:
                            bands.append((speed_cols[0], fc, fc["dia"]))
                    else:
                        for sc in speed_cols:
                            bands.append((sc, None, sc["dia"]))
                    for sc, fc, (d0, d1) in bands:
                        sm = RANGE_RE.match(cell(ws, sc).replace(" ", "").replace("-", " - ").strip()) or \
                            RANGE_RE.match(cell(ws, sc).strip())
                        if not sm:
                            continue          # blank: not recommended (gun drills in S / H)
                        lo, hi = float(sm.group(1)), float(sm.group(2))
                        f0 = f1 = None
                        if fc:
                            fm = FEED_RE.match(cell(ws, fc).replace(" ", "").replace("-", " - ").replace("–", " - ").strip())
                            if not fm:
                                fm = FEED_RE.match(cell(ws, fc).replace(" ", ""))
                            if not fm:
                                warnings.append(f"{where}: group {g} feed {cell(ws, fc)!r} not read")
                                continue
                            f0, f1 = float(fm.group(1)), float(fm.group(2))
                        rows.append({
                            "brand": BRAND, "grade": grade, "catalog_number": "",
                            "tool_family": family_name(title), "operation": "",
                            "iso_group": iso, "material_code": str(g), "cmc_no": "",
                            "material": f"VDI 3323 group {g}", "hardness_hb": None, "hardness": "",
                            "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                            "dc_min_mm": round(d0 * 25.4, 3) if d0 else None,
                            "dc_max_mm": round(d1 * 25.4, 3) if d1 else None,
                            "fn_min_mm_rev": round(f0 * 25.4, 4) if f0 else None, "fn_mid_mm_rev": None,
                            "fn_max_mm_rev": round(f1 * 25.4, 4) if f1 else None,
                            "vc_at_fn_min_m_min": round(lo * SFM_TO_M, 1) if lo else None, "vc_at_fn_mid_m_min": None,
                            "vc_at_fn_max_m_min": round(hi * SFM_TO_M, 1),
                            "modifiers": {"printed_inch": {"sfm": [lo, hi], "ipr": [f0, f1] if fc else None,
                                                           "diameter_in": [d0, d1]},
                                          "series": series,
                                          "note": "speeds and feeds are independent ranges; start at the midpoint"}
                                         | ({"grade_note": "insert grade printed for a block of material groups"}
                                            if grade_col else {}),
                            "source": source, "page": page.number + 1,
                        })
    return rows, warnings


# ---------------------------------------------------------------------------
# Milling operating guidelines by named material (Gold-Rush catalog, end / face / contour mills, slotters)
# ---------------------------------------------------------------------------
# One table per cutter series list:
#
#     Series 12J1R, 12J1X, ...                                   Grades (rotated names)
#     Material                    | Brinell Hardness | SFM | Feed per Insert | 1 2 3 ... | Coolant
#     Steel  Alloyed Steel 4140, 4340 | 150-300      | 300-700 | .004-.010 | 3 . 1 1* 2 | No
#
# The materials are a fixed set of classes (aluminium, gray / nodular iron, low / high carbon, alloyed
# and tool steel, 300 / 400 / 13-8 PH stainless, nickel alloys, Ti-6Al-4V); a value printed once for
# several rows (merged cells) is resolved by the table's drawn cell borders, column by column. Grade
# ranks (1 = first choice, 1* = preferred at higher SFM) say which insert grades suit each material.
CLASSES = [
    # (key, pattern on "block label + material text", VDI 3323 groups (ISCAR numbering) or W.-Nr.)
    # first match wins, so the narrower classes come first
    ("Stainless steel, any", r"^Stainless Steel / -$", {"groups": ["12", "13", "14"]}),   # printed "-": the whole class
    ("Steel, any", r"^Steel / -$", {"groups": ["1", "2", "3", "4", "5", "6", "7", "8", "9", "10", "11"]}),
    ("Aluminum", r"Alumin|6061|7075", {"groups": ["21", "22"]}),
    ("Gray cast iron", r"Gr[ae]y", {"groups": ["15", "16"]}),
    ("Nodular cast iron", r"Nodular|Ductile", {"groups": ["17", "18"]}),
    ("Hardened steel", r"Hardened Steel\s*(?:/\s*)?ALL|^Hardened", {"groups": ["38", "39"]}),
    ("Stainless steel, 13-8 PH", r"13-8", {"wnrs": ["1.4534"]}),
    ("Stainless steel, free machining", r"Free Machining|\b303\b.*\b416\b", {"wnrs": ["1.4305", "1.4005"]}),
    ("Stainless steel, 300 series", r"300 Series|\b304\b|\b316\b", {"groups": ["14"]}),
    ("Stainless steel, 400 series / PH", r"400 Series|15-5|17-4|\b410\b|\b420\b", {"groups": ["12", "13"]}),
    ("Nickel alloys", r"Nickel|Inconel|Hastelloy", {"groups": ["33", "34", "35"]}),
    ("Titanium 6Al-4V", r"Titan|6AL-4V", {"groups": ["37"]}),
    ("Low carbon steel", r"Low Carbon|Mild|1018", {"groups": ["1", "2"]}),
    ("High carbon steel", r"High Carbon|F-6180|52100", {"groups": ["4", "5"]}),
    ("Cast steel", r"Cast Steel", {"groups": ["6", "7"]}),
    ("Tool steel", r"Tool Steel|Med Alloy|High Alloy|A-6|D-2|P-?20|A7", {"groups": ["10"]}),
    ("Alloyed steel", r"Alloyed|Low Alloy|4140", {"groups": ["6", "7", "8"]}),
]
ISO_OF_CLASS = {"Aluminum": "N", "Gray cast iron": "K", "Nodular cast iron": "K", "Stainless steel, 300 series": "M",
                "Stainless steel, free machining": "M", "Stainless steel, any": "M", "Hardened steel": "H",
                "Nickel alloys": "S", "Titanium 6Al-4V": "S"}
NAMED_GRADE_RE = re.compile(r"^(?:IN|DT|SH)[A-Z0-9/]*\d[A-Z0-9/]*$")
INSERT_TYPE_RE = re.compile(r"^SH[A-Z]{2}\d{2}$")


def classify(block: str, text: str) -> Optional[str]:
    both = f"{block} / {text}"
    for key, pat, _ in CLASSES:
        if re.search(pat, both, re.I):
            return key
    return None


def _vrules(page: pymupdf.Page, x_min: float, y0: float, y1: float) -> List[Tuple[float, float]]:
    """vertical rules right of x_min that cross the band y0-y1: [(x, line width)] sorted by x"""
    out: Dict[float, float] = {}
    for dr in page.get_drawings():
        for it in dr["items"]:
            if it[0] == "l" and abs(it[1].x - it[2].x) < 0.6 and abs(it[1].y - it[2].y) > 20:
                x, lo, hi, wd = it[1].x, min(it[1].y, it[2].y), max(it[1].y, it[2].y), dr.get("width") or 0
            elif it[0] == "re" and it[1].width < 2 and it[1].height > 20:
                x, lo, hi, wd = (it[1].x0 + it[1].x1) / 2, it[1].y0, it[1].y1, it[1].width
            else:
                continue
            if x > x_min and lo < y1 and hi > y0:
                k = round(x, 0)
                out[k] = max(out.get(k, 0), wd)
    return sorted(out.items())


def _visible_rules(page: pymupdf.Page) -> List[Tuple[float, float, float]]:
    """horizontal stroked lines that no later-drawn filled box hides (QwikTwist draws a full grid, then
    paints the merged cells over it)"""
    drs = page.get_drawings()
    fills = [(dr["seqno"], it[1]) for dr in drs if dr.get("fill") is not None
             for it in dr["items"] if it[0] == "re" and it[1].width > 10 and it[1].height > 10]
    segs = []
    for dr in drs:
        if dr["type"] == "f":
            continue
        for it in dr["items"]:
            if it[0] == "l" and abs(it[1].y - it[2].y) < 0.6 and abs(it[1].x - it[2].x) > 3:
                x0, x1, y = min(it[1].x, it[2].x), max(it[1].x, it[2].x), (it[1].y + it[2].y) / 2
                # judge each piece by the box over it: split at 10 pt steps
                xs = [x0 + k * 10 for k in range(int((x1 - x0) // 10) + 1)] + [x1]
                for a, b in zip(xs, xs[1:]):
                    m = (a + b) / 2
                    if not any(sq > dr["seqno"] and r.x0 + 1 < m < r.x1 - 1 and r.y0 + 1 < y < r.y1 - 1 for sq, r in fills):
                        segs.append((a, b, y))
    return segs


def _rules(page: pymupdf.Page, boxes: bool = True) -> List[Tuple[float, float, float]]:
    """horizontal rules (x0, x1, y); with boxes, also the top and bottom edges of wide boxes (tables drawn
    as row bands instead of lines). Not for tables whose rows each sit on a background box over merged
    cells (QwikTwist), where every row edge would split the merged cells."""
    segs = []
    for dr in page.get_drawings():
        for it in dr["items"]:
            if it[0] == "l":
                p0, p1 = it[1], it[2]
                if abs(p0.y - p1.y) < 0.6 and abs(p0.x - p1.x) > 3:
                    segs.append((min(p0.x, p1.x), max(p0.x, p1.x), (p0.y + p1.y) / 2))
            elif it[0] == "re":
                r = it[1]
                if r.height < 1.2 and r.width > 3:
                    segs.append((r.x0, r.x1, (r.y0 + r.y1) / 2))
                elif boxes and r.width > 100:              # a row band's box: its top and bottom edges
                    segs += [(r.x0, r.x1, r.y0), (r.x0, r.x1, r.y1)]
    return segs


def parse_named_tables(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    kind = "Ingersoll"
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "Brinell" not in text or "SFM" not in text or "Series" not in text:
                continue
            where = f"page {page.number + 1}"
            words = page.get_text("words")
            segs = _rules(page)
            # the guideline kind is printed on the left-hand page only: carry it to the facing page
            title = re.search(r"([A-Z][A-Z ,&/-]+?)\s+OPERATING GUIDELINES", text)
            if title:
                kind = "Ingersoll " + title.group(1).strip().capitalize()
            starts = sorted((w for w in words if w[4] == "Series" and w[0] < 110), key=lambda w: w[1])
            heads = sorted((w for w in words if w[4] == "Material" and w[0] < 200), key=lambda w: w[1])
            for k, s in enumerate(starts):
                head = next((h for h in heads if h[1] > s[1]), None)
                if not head:
                    continue
                top, hy = s[1], head[3]
                bottom = starts[k + 1][1] - 30 if k + 1 < len(starts) else page.rect.height
                foot = [w[1] for w in words if hy < w[1] < bottom and (w[4] in ("The", "Note:") or w[4].startswith("*")) and w[0] < 200]
                bottom = min(foot + [bottom])

                def hx(name):
                    c = [w for w in words if w[4] == name and top < w[1] < hy + 2]
                    return _cx(c[0]) if c else None
                x_hb, x_sfm, x_feed, x_cool = hx("Hardness"), hx("SFM"), hx("Insert"), hx("Coolant")
                if x_sfm is None:
                    warnings.append(f"{where}: table '{s[4]}' at y={top:.0f} has no SFM column; skipped")
                    continue
                band = [w for w in words if top - 40 < w[1] < hy + 1]
                series = " ".join(w[4] for w in sorted((w for w in band if s[0] <= w[0] < (x_feed or 400) + 20
                                                        and w[1] < hy - 22 and w[4] not in ("Series", "Brinell", "Feed", "per")),
                                                       key=lambda w: (round(w[1]), w[0]))).strip(" ,")
                series = re.sub(r"\s+(Insert|GUIDELINES:?)$", "", series).strip(" ,")
                # grade names are printed rotated (~45°): project each to the header's bottom edge
                grades = []
                for w in band:
                    if NAMED_GRADE_RE.match(w[4]) and not INSERT_TYPE_RE.match(w[4]) and (w[3] - w[1]) > (w[2] - w[0]) * 0.5:
                        grades.append({"name": w[4], "x": w[0] - (hy - w[3]) + 4, "top": w[2]})
                grades.sort(key=lambda g: g["x"])
                types = [w for w in band if INSERT_TYPE_RE.match(w[4]) or re.fullmatch(r"(Side|End)\W?", w[4])]
                # insert-type groups (SHLT11 | SHLT09): the grade columns are split by a thicker rule or a
                # narrow spacer column; the groups take the labels in order
                types = sorted(types, key=_cx)
                for g in grades:
                    g["insert"] = ""
                if len(types) > 1:
                    vl = _vrules(page, (x_feed or x_sfm) + 15, hy, bottom)
                    cols = [(a[0], b[0], b[1]) for a, b in zip(vl, vl[1:])]       # (x0, x1, right rule width)
                    widths = sorted(c[1] - c[0] for c in cols)
                    med = widths[len(widths) // 2] if widths else 0
                    real = [c for c in cols if c[1] - c[0] > 0.9 * med]
                    groups, cur = [], 0
                    for c in cols:
                        if c in real:
                            cur += 1
                        if c[2] > 0.75 or (c not in real and cur):           # separator after this column
                            groups.append(cur)
                            cur = 0
                    if cur:
                        groups.append(cur)
                    groups = [n for n in groups if n]
                    if len(real) != len(grades) or len(groups) != len(types):
                        warnings.append(f"{where}: table '{series[:30]}': {len(grades)} grades, {len(real)} columns, "
                                        f"{len(groups)} groups for {len(types)} labels "
                                        f"({', '.join(t[4] for t in types)}); skipped")
                        continue
                    i = 0
                    for n, t in zip(groups, types):
                        for g in grades[i:i + n]:
                            g["insert"] = re.sub(r"\W+$", "", t[4])
                        i += n
                if not grades:
                    warnings.append(f"{where}: table '{series[:30]}' has no grade names; skipped")
                    continue

                def cells_at(x):
                    ys = sorted({round(y, 1) for x0, x1, y in segs if x0 - 0.5 <= x <= x1 + 0.5 and hy < y < bottom + 4})
                    return [hy + 1] + [y for y in ys if y > hy + 3]

                def cell_of(bounds, y):
                    i = 0
                    while i + 1 < len(bounds) and bounds[i + 1] <= y:
                        i += 1
                    return i

                def column(x, pat, width=18):
                    """value per cell of the column at x: {cell index: text}"""
                    bounds = cells_at(x)
                    out: Dict[int, str] = {}
                    for w in sorted(words, key=lambda w: (w[1], w[0])):
                        cy = (w[1] + w[3]) / 2
                        if hy < cy < bottom and abs(_cx(w) - x) < width and re.fullmatch(pat, w[4]):
                            c = cell_of(bounds, cy)
                            out[c] = (out.get(c, "") + " " + w[4]).strip()
                    return bounds, out

                # material rows: the cells of the material text column
                # the material names are left-aligned: their common left edge splits them from the block labels
                mx = min(w[0] for w in words if w[4] == "Material" and top < w[1] < hy + 2)
                lefts = collections.Counter(round(w[0]) for w in words
                                            if hy < (w[1] + w[3]) / 2 < bottom and mx - 25 < w[0] < mx + 40)
                x_mat = max(lefts.items(), key=lambda kv: (kv[1], -kv[0]))[0] - 2 if lefts else mx + 8
                mb = cells_at(x_mat + 25)
                mat: Dict[int, List] = {}
                blk: Dict[int, str] = {}
                block_x = x_mat - 18
                for w in words:
                    cy = (w[1] + w[3]) / 2
                    if not (hy < cy < bottom):
                        continue
                    # a word printed across the column edge (e.g. "13-8") belongs to the material name
                    if (x_mat <= w[0] or w[2] > x_mat + 0.5) and w[0] < (x_hb or x_sfm) - 22 and w[0] > s[0] - 15:
                        mat.setdefault(cell_of(mb, cy), []).append(w)
                rows_here = []
                for c, ws in sorted(mat.items()):
                    t = " ".join(w[4] for w in sorted(ws, key=lambda w: (round(w[1]), w[0])))
                    cy = sum((w[1] + w[3]) / 2 for w in ws) / len(ws)
                    lines = collections.defaultdict(list)
                    for w in ws:
                        lines[round((w[1] + w[3]) / 2)].append(w)
                    rows_here.append((c, cy, t, [(y, " ".join(w[4] for w in sorted(lw, key=lambda w: w[0])))
                                                 for y, lw in sorted(lines.items())]))
                # block labels (Cast Iron, Steel, Stainless Steel, ...) left of the material column
                bb = cells_at(block_x)
                for w in words:
                    cy = (w[1] + w[3]) / 2
                    if hy < cy < bottom and w[2] <= x_mat + 0.5 and w[0] > s[0] - 15:
                        b = cell_of(bb, cy)
                        blk[b] = (blk.get(b, "") + " " + w[4]).strip()
                hb_b, hb_v = column(x_hb, r"[\d\-]+|Up|to", 22) if x_hb else ([], {})
                sfm_b, sfm_v = column(x_sfm, r"\d+[-–]\d+|\d+\+?|[-–+]|Up|to", 22)
                by_line: Dict[int, List] = collections.defaultdict(list)
                for w in words:
                    cy = (w[1] + w[3]) / 2
                    if hy < cy < bottom and abs(_cx(w) - x_sfm) < 22 and re.fullmatch(r"\d+[-–]\d+|\d+\+?|[-–+]|Up|to", w[4]):
                        by_line[round(cy)].append(w)
                sfm_lines = [(y, " ".join(w[4] for w in sorted(ws, key=lambda w: w[0])))
                             for y, ws in sorted(by_line.items())]
                sfm_lines = [(y, t) for y, t in sfm_lines if re.search(r"\d", t)]
                # feed columns: one, or one per insert type (e.g. "RPLT, RPLH (RPLP)" | "RPLW (RPLB)" ...)
                x_rank = min(g["x"] for g in grades) - 4
                # a range printed in pieces (".002 - .004") is one value: join pieces less than 6 pt apart
                pieces = sorted((w for w in words if hy < (w[1] + w[3]) / 2 < bottom and x_sfm + 15 < _cx(w) < x_rank
                                 and re.fullmatch(r"\.\d+[-–]?(\.\d+)?|[-–]", w[4])), key=lambda w: (round(w[1]), w[0]))
                spans: List[List[float]] = []
                for w in pieces:
                    if spans and round(w[1]) == spans[-1][2] and w[0] - spans[-1][1] < 6:
                        spans[-1][1] = w[2]
                    else:
                        spans.append([w[0], w[2], round(w[1])])
                fx = sorted((a + b) / 2 for a, b, _ in spans if b - a > 8)
                feed_x: List[float] = []
                for x in fx:
                    if feed_x and x - feed_x[-1][-1] < 15:
                        feed_x[-1].append(x)
                    else:
                        feed_x.append([x])
                feed_x = [sum(c) / len(c) for c in feed_x] or ([x_feed] if x_feed else [])
                doc_x = [w[0] for w in words if top < w[1] < hy and w[4] in ("DOC", "Depth")]
                if doc_x:                                  # depth-of-cut columns are not feeds
                    feed_x = [x for x in feed_x if x < min(doc_x) - 15] or feed_x[:1]
                feeds = []
                used = set()
                for x in feed_x:
                    label = ""
                    if len(feed_x) > 1:
                        # header words inside this feed column's drawn borders (else: nearest feed column)
                        edges = [e for e, _ in _vrules(page, x_sfm + 10, hy + 2, hy + 30) if e < x_rank + 4]
                        lft = max((e for e in edges if e < x), default=None)
                        rgt = min((e for e in edges if e > x), default=None)
                        if lft is not None and rgt is not None:
                            if (lft, rgt) in used:          # a second centre inside the same bordered column
                                continue
                            used.add((lft, rgt))

                        def mine(w, x=x, lft=lft, rgt=rgt):
                            if lft is not None and rgt is not None:
                                return lft < _cx(w) < rgt
                            return (min(feed_x) - 30 < _cx(w) < max(feed_x) + 30
                                    and min(feed_x, key=lambda f: abs(f - _cx(w))) == x)
                        label = " ".join(w[4] for w in sorted((w for w in words if top < w[1] < hy and mine(w)
                                                               and w[4] not in ("Feed", "per", "Insert", "by", "Width")),
                                                              key=lambda w: (round(w[1]), w[0])))
                    label = label.strip(" ,").replace(", (", " (")
                    if re.fullmatch(r"\.\d+", label):
                        label = f"width {label} in"
                    feeds.append((label, *column(x, r"\.\d+[-–]\.?\d+|\.\d+|[-–]", 24)))
                rank_cols = [(g, *column(g["x"], r"\d\*?|X", 6)) for g in grades]
                seen = set()
                for c, cy0, mtext0, lines in rows_here:
                    block = blk.get(cell_of(bb, cy0), "")
                    # a material cell can hold several SFM sub-rows (e.g. Nodular 300-650 | 1500+), ruled or not:
                    # one per printed SFM line inside the cell; none inside = a merged SFM cell, read by position
                    lo_y, hi_y = mb[c], (mb[c + 1] if c + 1 < len(mb) else bottom)
                    subs = [(y, t) for y, t in sfm_lines if lo_y < y < hi_y] or [(cy0, None)]
                    # one text line per SFM sub-row with no rule between them ("Gray" / "Nodular"): split the name
                    # ...but only when the lines are different materials: a name wrapped over two lines with
                    # two hardness rows ("Tool Steel A-6, / D-1, D-2, P-20") stays whole
                    split = (len(subs) > 1 and len(lines) == len(subs)
                             and len({classify(block, t) for _, t in lines}) == len(lines))
                    for cy, sfm_text in subs:
                        mtext = min(lines, key=lambda ln: abs(ln[0] - cy))[1] if split else mtext0
                        # a hardness range printed close to the name ("Mild 1018-1045 125-425"), stray commas
                        mtext = re.sub(r"\s+\d{2,3}-\d{3}$", "", mtext).strip(" ,")
                        if re.match(r"Recommended[\s/]*Starting Ranges", f"{block} {mtext}".strip()) or re.match(r"Recommended[\s/]*Starting Ranges", mtext):
                            continue          # p376: the note under the table, not a material
                        key = classify(block, mtext)
                        if not key:
                            warnings.append(f"{where}: '{block} / {mtext}' not a known material class; skipped")
                            continue
                        sfm = sfm_text or sfm_v.get(cell_of(sfm_b, cy), "")
                        up = re.fullmatch(r"Up to (\d+)", sfm)            # "Up to 300": a ceiling only
                        m = re.match(r"(\d+)(?:\s*[-–]\s*(\d+)|\s*\+)", sfm) or up
                        if not m:
                            warnings.append(f"{where}: {series[:20]} {key}: SFM {sfm!r}; skipped")
                            continue
                        if up:
                            lo, hi = None, float(up.group(1))
                        else:
                            lo = float(m.group(1))
                            hi = float(m.group(2)) if m.group(2) else lo    # "1800+": a minimum
                        hb = hb_v.get(cell_of(hb_b, cy), "") if x_hb else ""
                        hb = re.sub(r"(^|\s)-(\s|$)", " ", hb).strip()
                        hb = " ".join(dict.fromkeys(hb.split()))                  # "150-250 150-250": one value
                        hb = re.sub(r"^(Up\s+)?to\s+|^Up\s+", "≤ ", hb)
                        hb = re.sub(r"^(\d+) to (\d+)$", r"\1-\2", hb)
                        hb = "" if not re.search(r"\d", hb) else hb
                        ranks = [(g, rv.get(cell_of(rb, cy))) for g, rb, rv in rank_cols]
                        for flabel, feed_b, feed_v in feeds:
                            feed = feed_v.get(cell_of(feed_b, cy), "")
                            fm = re.match(r"(\.\d+)\s*[-–]\s*\.?(\d+)", feed)
                            if len(feeds) > 1 and not fm:
                                continue                                    # "-": that insert type isn't for it
                            f0 = float(fm.group(1)) if fm else None
                            f1 = float("." + fm.group(2).lstrip(".")) if fm else None
                            for g, rank in ranks:
                                if not rank:
                                    continue
                                op = ", ".join(x for x in (g["insert"], flabel) if x)
                                for grade in g["name"].split("/"):
                                    k = (grade, op, key, hb)
                                    if k in seen:
                                        warnings.append(f"{where}: {series[:20]} {key} {grade} {op}: second "
                                                        f"{sfm} SFM row kept out (same key)")
                                        continue
                                    seen.add(k)
                                    rows.append({
                                        "brand": BRAND, "grade": grade, "catalog_number": "",
                                        "tool_family": f"{kind}: series {series}", "operation": op,
                                        "iso_group": ISO_OF_CLASS.get(key, "P"), "material_code": key, "cmc_no": "",
                                        "material": f"{block} {mtext}".strip(), "hardness_hb": None,
                                        "hardness": f"{hb} HB" if hb else "",
                                        "application": "MILLING", "feed_type": "fz", "values_paired": False,
                                        "dc_min_mm": None, "dc_max_mm": None,
                                        "fn_min_mm_rev": round(f0 * 25.4, 4) if f0 else None, "fn_mid_mm_rev": None,
                                        "fn_max_mm_rev": round(f1 * 25.4, 4) if f1 else None,
                                        "vc_at_fn_min_m_min": round(lo * SFM_TO_M, 1) if lo else None, "vc_at_fn_mid_m_min": None,
                                        "vc_at_fn_max_m_min": round(hi * SFM_TO_M, 1),
                                        "modifiers": {"printed_inch": {"sfm": f"up to {hi:.0f}" if up else [lo, hi] if m.group(2) else f"{lo:.0f}+",
                                                                       "feed_per_insert_in": [f0, f1]},
                                                      "grade_rank": rank, "first_choice": rank[0] in "1X",
                                                      "series": series,
                                                      "rank_note": "1 = first choice; 1* = preferred for higher SFM; "
                                                                   "X = the grade for it"}
                                                     | ({"insert": op} if op else {})
                                                     | ({"catalog_note": f"The catalog prints an unusually wide speed window "
                                                                         f"({lo:.0f}-{hi:.0f} SFM); check before use"}
                                                        if lo and hi > 10 * lo else {}),
                                        "source": source, "page": page.number + 1,
                                    })
    return rows, warnings


# ---------------------------------------------------------------------------
# QwikTwist replaceable point drills: one table keyed on VDI groups whose speed and feed cells span
# several groups (merged cells). The cells are read from the drawn rules: each value goes to every group
# whose row lies inside its cell; a cell holding two values (ISO S feeds) gives each group the nearer one.

QT_FAMILY = "Ingersoll QwikTwist Replaceable Point Drills"
QT_GRADE = "QwikTwist"
QT_DIA_RE = re.compile(r"D=(\d*\.\d+)-(\d*\.\d+)")


def parse_qwiktwist(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "REPLACEABLE POINT DRILLS OPERATING GUIDELINES" not in text or "Feed vs. Drill Diameter" not in text:
                continue
            where = f"page {page.number + 1}"
            words = page.get_text("words")
            segs = _visible_rules(page)
            num = next(w for w in words if w[4] == "Number")
            speed = next(w for w in words if w[4] == "Speed")
            top = num[3] + 2
            groups = sorted(((int(w[4]), (w[1] + w[3]) / 2) for w in words
                             if re.fullmatch(r"\d{1,2}", w[4]) and abs(_cx(w) - _cx(num)) < 15 and w[1] > top),
                            key=lambda g: g[0])
            if [g for g, _ in groups] != list(range(1, 42)):
                warnings.append(f"{where}: QwikTwist group numbers not 1-41; skipped")
                continue
            bottom = groups[-1][1] + 12
            cols = [("speed", _cx(speed), None)]
            for w in words:
                m = QT_DIA_RE.fullmatch(w[4])
                if m:
                    cols.append(("feed", _cx(w), (float(m.group(1)), float(m.group(2)))))

            def values(x, pat, anchor=None):
                """{group: (text, y)} for the column at x, from its drawn cells; where a cell holds several
                values, each group takes the one nearest its anchor y (default: its own row)"""
                ys = sorted({round(y, 1) for x0, x1, y in segs if x0 - 0.5 <= x <= x1 + 0.5 and top < y < bottom + 4})
                bounds = [top] + [y for y in ys if y > top + 3] + [bottom + 5]
                vals = [(w[4], (w[1] + w[3]) / 2) for w in words
                        if abs(_cx(w) - x) < 25 and top < w[1] < bottom and re.fullmatch(pat, w[4])]
                out = {}
                for g, gy in groups:
                    lo = max(b for b in bounds if b <= gy)
                    hi = min(b for b in bounds if b > gy)
                    inside = [v for v in vals if lo < v[1] < hi]
                    if inside:
                        ay = (anchor or {}).get(g, gy)
                        out[g] = min(inside, key=lambda v: abs(v[1] - ay)) + ((lo + hi) / 2,)
                return out

            # a feed cell holding two values (ISO S) splits along the speed cells: anchor on their middles
            sfm = values(cols[0][1], r"\d+-\d+")
            mid = {g: v[2] for g, v in sfm.items()}
            for _, x, (d0, d1) in cols[1:]:
                feeds = values(x, r"\.\d+-\.\d+", mid)
                for g, _ in groups:
                    if g not in sfm:
                        continue                          # blank speed cell: not recommended (H 40-41)
                    if g not in feeds:
                        warnings.append(f"{where}: QwikTwist group {g} D={d0}-{d1}: no feed; skipped")
                        continue
                    lo, hi = (float(v) for v in sfm[g][0].split("-"))
                    f0, f1 = (float(v) for v in feeds[g][0].split("-"))
                    rows.append({
                        "brand": BRAND, "grade": QT_GRADE, "catalog_number": "", "tool_family": QT_FAMILY,
                        "operation": "", "iso_group": iso_of(g), "material_code": str(g), "cmc_no": "",
                        "material": f"VDI 3323 group {g}", "hardness_hb": None, "hardness": "",
                        "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                        "dc_min_mm": round(d0 * 25.4, 3), "dc_max_mm": round(d1 * 25.4, 3),
                        "fn_min_mm_rev": round(f0 * 25.4, 4), "fn_mid_mm_rev": None,
                        "fn_max_mm_rev": round(f1 * 25.4, 4),
                        "vc_at_fn_min_m_min": round(lo * SFM_TO_M, 1), "vc_at_fn_mid_m_min": None,
                        "vc_at_fn_max_m_min": round(hi * SFM_TO_M, 1),
                        "modifiers": {"printed_inch": {"sfm": [lo, hi], "ipr": [f0, f1], "diameter_in": [d0, d1]},
                                      "series": "QwikTwist",
                                      "note": "speeds and feeds are independent ranges; start at the midpoint; "
                                              "one printed cell covers several material groups"},
                        "source": source, "page": page.number + 1,
                    })
    return rows, warnings


# ---------------------------------------------------------------------------
# Chip Surfer and other solid carbide milling guidelines (pdf pages 462-470): rows by material block and
# diameter, in inch units. Each table type has its own column layout; rows are read line by line.

CS_CLASSES = [
    # (key, pattern on the block label, VDI 3323 groups or W.-Nr.); first match wins
    ("Hardened steel 48-54 HRC", r"Hardened.*48\s*-\s*54", {"groups": ["38"]}),
    ("Hardened steel 54-63 HRC", r"Hardened.*54\s*-\s*63", {"groups": ["39"]}),
    ("Hardened steel > 63 HRC", r"Hardened.*>\s*63", {"groups": ["39"]}),
    ("Hardened steel < 50 HRC", r"Hardened.*<\s*50", {"groups": ["38"]}),
    ("Hardened steel < 58 HRC", r"Hardened.*<\s*58", {"groups": ["38", "39"]}),
    ("Alloyed / tool steel", r"Alloyed\s*/\s*Tool", {"groups": ["6", "7", "8", "9", "10", "11"]}),
    ("Tool steel", r"^Tool Steel", {"groups": ["10"]}),
    ("Stainless steel, any", r"Stainless", {"groups": ["12", "13", "14"]}),
    ("Gray cast iron", r"Gray Cast", {"groups": ["15", "16"]}),
    ("Cast alloys (nodular, malleable iron)", r"Cast alloys", {"groups": ["17", "18", "19", "20"]}),
    ("High carbon steel", r"High Carbon", {"groups": ["4", "5"]}),
    ("Unalloyed steel", r"Unalloyed", {"groups": ["1", "2", "3"]}),
    ("Super alloys", r"Super", {"groups": ["31", "32", "33", "34", "35"]}),
    ("Aluminum", r"Alumin", {"groups": ["21", "22"]}),
    ("Plastics", r"Plastics", {"groups": ["29", "30"]}),
    ("Copper", r"Copper", {"groups": ["26", "27", "28"]}),
    ("Steel", r"^Steel", {"groups": ["1", "2", "3", "4", "5", "6", "7", "8", "9"]}),
]
CS_ISO = {"Stainless steel, any": "M", "Gray cast iron": "K", "Cast alloys (nodular, malleable iron)": "K",
          "Super alloys": "S", "Aluminum": "N", "Plastics": "N", "Copper": "N"}
CS_NUM = re.compile(r"^[.\d]")


def cs_class(label: str) -> Optional[str]:
    return next((k for k, pat, _ in CS_CLASSES if re.search(pat, label, re.I)), None)


def _cs_iso(key: str) -> str:
    return "H" if key.startswith("Hardened") else CS_ISO.get(key, "P")


def _chunks(line) -> List[Tuple[float, str]]:
    """join pieces printed apart (".0015" "-" ".0030") into values: [(centre x, text)]"""
    out: List[List] = []
    for w in sorted(line, key=lambda w: w[0]):
        if out and w[0] - out[-1][1] < 5:
            out[-1][1] = w[2]
            out[-1][2] += w[4]
        else:
            out.append([w[0], w[2], w[4]])
    return [((a + b) / 2, t.replace("–", "-")) for a, b, t in out]


def _range(t: str) -> Optional[Tuple[float, float]]:
    """'.0015-.0030' / '650-950' / '.012' -> (lo, hi), in printed order sorted"""
    nums = [float(x) for x in re.findall(r"\d*\.?\d+", t)]
    if not nums or len(nums) > 2:
        return None
    return (min(nums), max(nums))


def _cs_blocks(words, x_data: float):
    """[(block label, [data line chunks right of x_data])] in page order"""
    blocks: List[List] = []
    for ln in _words_lines(words):
        label = " ".join(w[4] for w in ln if w[2] < x_data - 3)
        data = [c for c in _chunks([w for w in ln if w[0] >= x_data - 3]) if CS_NUM.match(c[1])]
        if re.match(r"Workpiece|Series|SERIES|,", label):           # header / series lines, not materials
            label = ""
        if label and not re.fullmatch(r"[PMKNSH]|[<>\d].*", label):
            blocks.append([label, []])
        elif label and blocks:
            blocks[-1][0] += " " + label
        if data and blocks:
            blocks[-1][1].append(data)
    return blocks


def _cs_row(key, grade, family, op, dc, vc, fz, mods, source, page, label):
    d0, d1 = dc
    return {"brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": family, "operation": op,
            "iso_group": _cs_iso(key), "material_code": key, "cmc_no": "", "material": label,
            "hardness_hb": None, "hardness": (re.search(r"[<>]?\s*\d+\s*-?\s*\d*\s*HRC", label) or [""])[0],
            "application": "MILLING", "feed_type": "fz", "values_paired": False,
            "dc_min_mm": round(d0 * 25.4, 3) if d0 else None, "dc_max_mm": round(d1 * 25.4, 3) if d1 else None,
            "fn_min_mm_rev": round(fz[0] * 25.4, 4), "fn_mid_mm_rev": None, "fn_max_mm_rev": round(fz[1] * 25.4, 4),
            "vc_at_fn_min_m_min": round(vc[0] * SFM_TO_M, 1), "vc_at_fn_mid_m_min": None,
            "vc_at_fn_max_m_min": round(vc[1] * SFM_TO_M, 1),
            "modifiers": {"printed_inch": {"sfm": list(vc), "fz_in": list(fz), "diameter_in": [d0, d1]}} | mods,
            "source": source, "page": page}


def parse_chip_surfer(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        pages = {n: doc[n - 1] for n in range(455, 475)}
        texts = {n: p.get_text() for n, p in pages.items()}

        def bad(n, what):
            warnings.append(f"page {n}: {what}")

        for n, page in pages.items():
            t = texts[n]
            words = page.get_text("words")
            # 1. Chip Surfer round line ball nose / end mills: speed and fz for 4 cuts; engagement on the next page
            if "STANDARD BALL NOSE AND END MILLS" in t and "Feed rate per tooth" in t:
                eng = next((m for m in range(n + 1, n + 3) if "STANDARD BALL NOSE" in texts.get(m, "")
                            and "Cutting depth" in texts[m]), None)
                eng_rows = [r for _, rs in _cs_blocks(pages[eng].get_text("words"), 140) for r in rs] if eng else []
                family = "Ingersoll Chip Surfer round line ball nose / end mills"
                ops = [("ball nose roughing (copy milling)", "ball"), ("ball nose finishing (copy milling)", "ball"),
                       ("full slot", "slot"), ("shoulder", "end")]
                k = 0
                for label, data in _cs_blocks(words, 140):
                    key = cs_class(label)
                    for line in data:
                        e = eng_rows[k] if k < len(eng_rows) else None
                        k += 1
                        if not key:
                            bad(n, f"Chip Surfer block {label!r} not a known class; skipped")
                            continue
                        if len(line) != 9:
                            bad(n, f"Chip Surfer {key}: {len(line)} values on a row, not 9; skipped")
                            continue
                        dc = _range(line[0][1])
                        ap_ball = ap_end = ae = None
                        if e and len(e) == 4:
                            ap_ball, ap_end = (_range(e[1][1]) or [None])[0], (_range(e[2][1]) or [None])[0]
                            ae = float(e[3][1].rstrip("%"))
                        for i, (op, kind) in enumerate(ops):
                            vc, fz = _range(line[1 + i][1]), _range(line[5 + i][1])
                            if not vc or not fz:
                                continue
                            eng_m = {"ap_x_dc": ap_ball if kind == "ball" else ap_end}
                            if kind != "slot" and ae is not None:
                                eng_m["ae_pct"] = ae
                            grades = ["IN05S"] if key in ("Aluminum", "Plastics") else ["IN2005", "IN2006"]
                            for g in grades:
                                rows.append(_cs_row(key, g, family, op, dc, vc, fz,
                                                    {k2: v for k2, v in eng_m.items() if v is not None}
                                                    | {"series": "Chip Surfer round line",
                                                       "engagement_page": eng,
                                                       "grade_note": "IN05S for aluminum and duroplastics, "
                                                                     "IN2005 / IN2006 for other materials"},
                                                    source, n, label))
            # 2. High feed end mills (47A / 48A; 45A): diameter + radius, speed, fz, ap
            elif re.search(r"HIGH FEED END MILL \(4 AND/OR 6 FLUTE\)|SERIES 45A - HI FEED", t):
                is45 = "SERIES 45A" in t
                family = "Ingersoll 45A hi feed 2 flute end mills" if is45 else \
                    "Ingersoll Chip Surfer round line high feed end mills (47A, 48A)"
                for label, data in _cs_blocks(words, 150):
                    key = cs_class(label)
                    if not key:
                        bad(n, f"high feed block {label!r} not a known class; skipped")
                        continue
                    for line in data:
                        vals = [c[1] for c in line]
                        if len(vals) < 3:
                            continue                                    # page number
                        if len(vals) == 4 and "R" in vals[0]:            # ".375R.08": diameter and radius joined
                            vals = vals[0].split("R", 1) + vals[1:]
                            vals[1] = "R" + vals[1]
                        if len(vals) != 5 or not vals[1].startswith("R"):
                            bad(n, f"high feed {key}: row {vals} not read")
                            continue
                        d = float(vals[0])
                        vc, fz, ap = _range(vals[2]), _range(vals[3]), _range(vals[4])
                        rows.append(_cs_row(key, "45A" if is45 else "47A / 48A", family, "high feed", (d, d), vc, fz,
                                            {"ap_x_dc": round(ap[1] / d, 3), "ap_in": ap[1],
                                             "programming_radius_in": float(vals[1][1:]),
                                             "series": "45A" if is45 else "47A, 48A"}, source, n, label))
            # 3. 47Y solid carbide thread mills: one row per VDI group (the list on the page before), SFM and
            #    fz per cutting diameter; "-" = not for that group
            elif "SERIES 47Y" in t and "Feed (in/tooth)" in t:
                grade = next((w[4] for w in words if GRADE_RE.match(w[4])), "47Y")
                groups = [w[4] for w in sorted(pages[n - 1].get_text("words"), key=lambda w: w[1])
                          if w[0] > 510 and w[1] > 150 and re.fullmatch(r"\d{1,2}|-", w[4])]
                ws = sorted(words, key=lambda w: (round(w[1]), w[0]))
                dias = [float(b[4]) for a, b in zip(ws, ws[1:]) if a[4] == "Ø" and re.fullmatch(r"\d\.\d{3}", b[4])]
                lines = [ln for ln in (_chunks(l) for l in _words_lines(words))
                         if ln and 60 < ln[0][0] < 110 and re.match(r"[\d-]", ln[0][1])]
                if len(lines) != len(groups) or len(dias) != 12:
                    bad(n, f"47Y: {len(lines)} rows for {len(groups)} groups, {len(dias)} diameters; skipped")
                    continue
                for g, line in zip(groups, lines):
                    vc = _range(line[0][1])
                    if g == "-" or not vc or len(line) != 13:
                        continue
                    for d, (_, f) in zip(dias, line[1:]):
                        fz = _range(f)
                        if not fz:
                            continue
                        r = _cs_row(g, grade, "Ingersoll 47Y solid carbide thread mills", "thread milling", (d, d),
                                    vc, fz, {"series": "47Y", "note": "for cutters with a long cutting flute, "
                                                                       "reduce the feed by 40 %"},
                                    source, n, f"VDI 3323 group {g}")
                        r["iso_group"] = iso_of(int(g))
                        rows.append(r)
            # 4. T-slotter 18T: full slot / side cut
            elif "T-SLOTTER (18T)" in t:
                for label, data in _cs_blocks(words, 140):
                    key = cs_class(label)
                    if not key:
                        bad(n, f"T-slotter block {label!r} not a known class; skipped")
                        continue
                    for line in data:
                        vals = [c[1] for c in line]
                        if len(vals) != 4:
                            continue
                        for op, vc, fz in (("full slot", vals[0], vals[1]), ("side cut", vals[2], vals[3])):
                            rows.append(_cs_row(key, "18T", "Ingersoll Chip Surfer T-slotter (18T)", op, (None, None),
                                                _range(vc), _range(fz), {"series": "18T"}, source, n, label))
    return rows, warnings


# ---- ICTC solid carbide milling catalog (CAT-033): PrimoLine end mills ----
# Operating guidelines on pdf pages 16, 28 (PrimoLine for aluminum: rows per cutting diameter) and
# 40-42, 60 (PrimoSS-V / PrimoSS-H for stainless steel: rows per material type, a column per diameter,
# each feed cell merged over two material rows). Grades from the series pages (IN05S, IN2205).
ICTC_CLASSES = [
    # (key, pattern on the type + trade name examples, W.-Nr. of the printed examples)
    ("Stainless steel, 416 / 303 / 430F", r"\b416\b|\b303\b|430F", {"wnrs": ["1.4005", "1.4305", "1.4104"]}),
    ("Stainless steel, 420 / 304 / 316 / 440C", r"\b420\b|\b304\b|\b316\b|440C",
     {"wnrs": ["1.4021", "1.4301", "1.4401", "1.4125"]}),
    ("Stainless steel, PH (15-5, 17-4)", r"15-5|17-4", {"wnrs": ["1.4545", "1.4542"]}),
    ("Stainless steel, duplex (2205, 329)", r"Duplex|2205", {"wnrs": ["1.4462", "1.4460"]}),
]
ICTC_CHIP_THIN = "the printed fz already allows for chip thinning (mainly at Ae ≤ .25xD)"
ICTC_PAGES = {
    # page: (header text that must be on the page, grade, family, [(operation, engagement modifiers)])
    16: ("Ae > 0.4xD", "IN05S", "Ingersoll PrimoLine for aluminum, roughing (P3N2R)", [
        ("slotting (Ap 1xD)", {"ap_x_dc": 1.0, "ae_x_dc": 1.0}),
        ("slotting (Ap 1.5-2xD)", {"ap_x_dc": 2.0, "ae_x_dc": 1.0}),      # Ap ≤ 1.5xD up to .375": see add()
        ("shoulder milling (Ae ≤ 0.4xD)", {"ap_x_dc": 2.0, "ae_x_dc": 0.4, "catalog_note": ICTC_CHIP_THIN}),
        ("shoulder milling (Ae > 0.4xD)", {"ap_x_dc": 2.0, "ae_x_dc": 0.5, "ae_note": "Ae > 0.4xD (stored as 0.5xD)"}),
    ]),
    28: ("Ae ≤ 0.02xD", "IN05S", "Ingersoll PrimoLine for aluminum, finishing (P3N1F, P3N2F)", [
        ("finish shoulder milling", {"ap_x_dc": 7.0, "ae_x_dc": 0.02, "catalog_note": ICTC_CHIP_THIN}),
    ]),
    40: ("Ap = 1xD~1.5xD", "IN2205", "Ingersoll PrimoSS-V for stainless steel (P4M1V, P4M2V)", [
        ("slotting", {"ap_x_dc": 1.25, "ae_x_dc": 1.0, "ap_note": "Ap 1xD-1.5xD (stored as the middle)"}),
    ]),
    41: ("Ae = .3xD~.4xD", "IN2205", "Ingersoll PrimoSS-V for stainless steel (P4M1V, P4M2V)", [
        ("shoulder milling", {"ap_x_dc": 1.5, "ae_x_dc": 0.35, "ae_note": "Ae .3xD-.4xD (stored as the middle)"}),
    ]),
    42: ("Ae = .05xD~.15xD", "IN2205", "Ingersoll PrimoSS-V for stainless steel (P4M1V, P4M2V)", [
        ("HEM / finish milling", {"ap_x_dc": 2.0, "ae_x_dc": 0.1, "ae_note": "Ae .05xD-.15xD (stored as the middle)",
                                  "catalog_note": "as Ap increases to 2xD and for finishing use the low fz; "
                                                  "when Ae < .10xD use the high speed"}),
    ]),
    60: ("Ae = .05xD~.15xD", "IN2205", "Ingersoll PrimoSS-H for stainless steel (P5M1H, P6M1H, P5M2H, P6M2H)", [
        ("HEM / trochoidal milling", {"ap_x_dc": 2.0, "ae_x_dc": 0.1, "ae_note": "Ae .05xD-.15xD (stored as the middle)",
                                      "catalog_note": "as Ap increases to 4xD use the low fz; "
                                                      "when Ae < .10xD use the high speed"}),
    ]),
}
DC_RE = re.compile(r"^(?:\.\d{3}|1\.00)$")
SFM_RANGE_RE = re.compile(r"^\d{3,4}[–-]\d{3,4}$")


def ictc_class(text: str) -> Optional[str]:
    return next((k for k, pat, _ in ICTC_CLASSES if re.search(pat, text, re.I)), None)


def parse_ictc(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for n, (must, grade, family, ops) in ICTC_PAGES.items():
            page = doc[n - 1]
            text = page.get_text()
            if must not in text or "Operating Guidelines" not in text:
                warnings.append(f"ICTC page {n}: not the expected guidelines table ({must!r}); skipped")
                continue
            words = page.get_text("words")
            series = family.split("(")[-1].rstrip(")")
            max_dc = 1.0 if n == 16 else .75       # standard sizes on the series pages: P3N2R to 1.00", others .750"

            def add(key, label, dc, vc, fz, op, mods):
                mods = dict(mods)
                if n == 16 and op == "slotting (Ap 1.5-2xD)" and dc <= .375:
                    mods |= {"ap_x_dc": 1.5, "catalog_note": "Ap ≤ 1.5xD for tools .375\" DC or less"}
                if dc > max_dc:
                    note = f'{dc:.2f}" is not a standard size of this series (catalog sizes up to .750"; custom tools on request)'
                    mods["catalog_note"] = note + ("; " + mods["catalog_note"] if "catalog_note" in mods else "")
                r = _cs_row(key, grade, family, op, (dc, dc), vc, fz,
                            mods | {"series": series, "grade_note": "grade from the series page"},
                            source, n, label)
                r["iso_group"] = "N" if key == "Aluminum" else "M"
                rows.append(r)

            if n in (16, 28):        # one material (aluminum alloys), a row per cutting diameter
                sfm = next((w for w in words if SFM_RANGE_RE.match(w[4])), None)
                label = " ".join(w[4] for w in sorted(words, key=lambda w: (round(w[1]), w[0]))
                                 if 120 < w[0] < (sfm[0] if sfm else 0) and re.match(r"Alum|alloys|7075|6061", w[4]))
                dc_head = next((w for w in words if w[4] == "DC"), None)
                if not sfm or "Alumin" not in label or not dc_head:
                    warnings.append(f"ICTC page {n}: speed, material or DC column not found; skipped")
                    continue
                for dcw in (w for w in words if DC_RE.match(w[4]) and abs(w[0] - dc_head[0]) < 15
                            and w[1] > dc_head[3]):
                    yc = (dcw[1] + dcw[3]) / 2
                    vals = [c[1] for c in _chunks([w for w in words if w[0] > dcw[2] + 10
                                                   and abs((w[1] + w[3]) / 2 - yc) < 6])]
                    if len(vals) != len(ops):
                        warnings.append(f"ICTC page {n}: DC {dcw[4]}: {len(vals)} feeds, not {len(ops)}; skipped")
                        continue
                    for (op, mods), v in zip(ops, vals):
                        add("Aluminum", "Aluminum alloys (7075, 6061)", float(dcw[4]), _range(sfm[4]), _range(v),
                            op, mods)
                continue
            # stainless pages: diameters across, materials down, feed cells merged over two materials
            head = next((ln for ln in _words_lines(words) if sum(bool(DC_RE.match(w[4])) for w in ln) >= 8), None)
            if not head:
                warnings.append(f"ICTC page {n}: no diameter header; skipped")
                continue
            dcs = [((w[0] + w[2]) / 2, float(w[4])) for w in head if DC_RE.match(w[4])]
            y_head = max(w[3] for w in head if DC_RE.match(w[4]))     # (the side tab text joins the line)
            feeds = []                       # [(y centre, [range per diameter])]
            starts = sorted((w for w in words if w[1] > y_head and w[0] > 270 and re.fullmatch(r"\.\d{4}[–-]", w[4])),
                            key=lambda w: w[1])
            for y, grp in itertools.groupby(starts, key=lambda w: round(w[1])):
                cells = []
                for w in sorted(grp, key=lambda w: w[0]):
                    end = next((e for e in words if 0 < e[1] - w[1] < 16 and abs(e[0] - w[0]) < 4
                                and re.fullmatch(r"\.\d{4}", e[4])), None)
                    cells.append(((w[0] + w[2]) / 2, _range(w[4] + (end[4] if end else ""))))
                feeds.append((y + 6, cells))
            sfms = sorted((w for w in words if w[1] > y_head and 225 < w[0] < 270 and SFM_RANGE_RE.match(w[4])),
                          key=lambda w: w[1])
            for i, s in enumerate(sfms):
                y = (s[1] + s[3]) / 2
                lo = (sfms[i - 1][3] + s[1]) / 2 if i else y_head
                hi = (s[3] + sfms[i + 1][1]) / 2 if i + 1 < len(sfms) else y + 22
                cell = sorted((w for w in words if lo < (w[1] + w[3]) / 2 < hi and 120 < w[0] < 225),
                              key=lambda w: (round(w[1]), w[0]))
                label = " ".join([w[4] for w in cell if w[0] < 185] + [w[4] for w in cell if w[0] >= 185])
                key = ictc_class(label)
                if not key:
                    warnings.append(f"ICTC page {n}: material {label!r} not a known class; skipped")
                    continue
                fy, cells = min(feeds, key=lambda f: abs(f[0] - y))
                if len(cells) != len(dcs):
                    warnings.append(f"ICTC page {n}: {key}: {len(cells)} feeds for {len(dcs)} diameters; skipped")
                    continue
                for (x, d), (cx, fz) in zip(dcs, cells):
                    if abs(x - cx) > 12 or not fz:
                        warnings.append(f"ICTC page {n}: {key} DC {d}: feed cell not under its column; skipped")
                        continue
                    for op, mods in ops:
                        add(key, label, d, _range(s[4]), fz, op, mods)
    return rows, warnings
