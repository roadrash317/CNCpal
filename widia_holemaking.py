"""Read WIDIA hole-making cutting data (Master Catalog 2022, section C) without an LLM.

Layout ("Application Data • TDS Series • WP20PD™ • Through Coolant • Metric"): one table per title,
stacked down the page. Each row: ISO letter (printed once per block), group number, cutting-speed
range in m/min (min - max, or min / starting value / max), "mm/r", then a feed range for each tool
diameter in the header ("3,0 4,0 6,0 ..." or reamer ranges "1,40-3,15"). The TRM / TRF reaming heads
print "mm/z" and a min and a max feed per tooth for each diameter range.

Groups are WIDIA's (= Kennametal's) P0-P6, M1-M3, K1-K3, N1-N4, S1-S4, H1-H4.
Only page text is read; a table whose row doesn't fit its header is skipped with a warning.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from kennametal_catalog import _letter_blocks
from sandvik_catalog import _cx, _lines

BRAND = "Widia"
GRADE_RE = re.compile(r"^W[PUKMSN]\d{2}[A-Z]{2}$")
DIAM_RE = re.compile(r"^(\d+,\d+)(?:[-–](\d+,\d+))?(?:mm)?$")
FEED_RE = re.compile(r"^(\d+,\d+)[-–—](\d+,\d+)$")
NUM_RE = re.compile(r"^\d+(?:,\d+)?$")
DASHES = ("-", "–", "—")


def num(t: str) -> float:
    return float(t.replace(",", "."))


def _clean(t: str) -> str:
    return t.replace("™", "").replace("®", "").strip()


def _join_feeds(ws) -> List[str]:
    """'0,11', '-', '0,26' -> '0,11-0,26' (some tables space the dash)."""
    toks = [w[4] for w in ws]
    out, i = [], 0
    while i < len(toks):
        if i + 2 < len(toks) and NUM_RE.match(toks[i]) and toks[i + 1] in DASHES and NUM_RE.match(toks[i + 2]):
            out.append(f"{toks[i]}-{toks[i + 2]}")
            i += 3
        else:
            out.append(toks[i])
            i += 1
    return out


def _table(lines, title: str, where: str, source: str, page_no: int, chapter: str) -> Tuple[List[Dict], List[str]]:
    parts = [_clean(p) for p in title.split("•") if _clean(p)]
    parts = [p for p in parts if p not in ("Application Data", "Metric")]
    grade = next((p for p in parts if GRADE_RE.match(p)), "")
    coolant = next((p for p in parts if "oolant" in p), "")
    series = [p for p in parts if p != grade and p != coolant]
    reamer = any("Reamer" in p for p in series) or chapter == "REAMING"
    family = " ".join(series)
    if chapter and not reamer and not family.startswith(chapter.split()[0]):
        family = f"{chapter} {family}".strip()
    rows, letters = [], []
    for y, ws in lines:
        ws = [w for w in ws if 30 < w[0] < 560]
        for w in ws:
            if len(w[4]) == 1 and w[4] in "PMKNSH" and w[0] < 62:
                letters.append((y, w[4]))
        unit = next((w for w in ws if w[4] in ("mm/r", "mm/z")), None)
        nw = next((w for w in ws if 60 < w[0] < 90 and re.fullmatch(r"\d", w[4])), None)
        if unit and nw:
            rows.append((y, int(nw[4]), ws))
    if not rows:
        return [], [f"{where} ({title}): no rows found; skipped"]
    first_y = rows[0][0]
    unit_x = next(w[0] for w in rows[0][2] if w[4] in ("mm/r", "mm/z"))
    head = [(y, ws) for y, ws in lines if y < first_y - 1]
    diams = []
    for y, ws in reversed(head):
        ds = [(_cx(w), w[4]) for w in ws if w[0] > unit_x + 10 and DIAM_RE.match(w[4])]
        if ds:
            diams = ds
            break
    if not diams:
        return [], [f"{where} ({title}): diameters not found; skipped"]
    try:
        blocks = _letter_blocks(rows, letters, where, title)
    except ValueError as e:
        return [], [f"{e}; skipped"]
    out = []
    for letter, block in blocks:
        for y, n, ws in block:
            unit_w = next(w for w in ws if w[4] in ("mm/r", "mm/z"))
            fz = unit_w[4] == "mm/z"
            nx = next(w[2] for w in ws if 60 < w[0] < 90 and w[4] == str(n))
            speeds = [num(w[4]) for w in ws if NUM_RE.match(w[4]) and nx < w[0] < unit_w[0]]
            after = _join_feeds([w for w in ws if w[0] > unit_w[0] + 5])
            if fz and all(NUM_RE.match(t) for t in after) and len(after) == 2 * len(diams):
                feeds = [(num(after[2 * i]), num(after[2 * i + 1])) for i in range(len(diams))]
            else:
                if len(after) != len(diams) or not all(FEED_RE.match(t) or t in DASHES for t in after):
                    return [], [f"{where} ({title}): row {letter}{n} has {len(after)} feeds for {len(diams)} "
                                f"diameters; skipped"]
                feeds = [tuple(num(v) for v in FEED_RE.match(t).groups()) if FEED_RE.match(t) else None
                         for t in after]
            if len(speeds) not in (2, 3):
                return [], [f"{where} ({title}): row {letter}{n} has {len(speeds)} speeds; skipped"]
            vmin, vmax = speeds[0], speeds[-1]
            vstart = speeds[1] if len(speeds) == 3 else None
            if vmax < vmin:          # misprint: kept; the loader trusts the printed max
                warnings.append(f"{where} ({title}): row {letter}{n} speed {vmin}-{vmax} out of order; max used")
            for (dx, dtext), f in zip(diams, feeds):
                if not f:
                    continue
                m = DIAM_RE.match(dtext)
                dmin, dmax = num(m[1]), num(m[2] or m[1])
                out.append({
                    "brand": BRAND, "grade": grade or family, "catalog_number": "", "tool_family": family,
                    "operation": coolant, "iso_group": letter, "material_code": f"{letter}{n}", "cmc_no": "",
                    "material": f"Widia {letter}{n}", "hardness": "", "hardness_hb": None,
                    "application": "REAMING" if reamer else "DRILLING", "feed_type": "fz" if fz else "fn",
                    "values_paired": False, "dc_min_mm": dmin, "dc_max_mm": dmax,
                    "fn_min_mm_rev": f[0], "fn_mid_mm_rev": None, "fn_max_mm_rev": f[1],
                    "vc_at_fn_min_m_min": vmin, "vc_at_fn_mid_m_min": vstart, "vc_at_fn_max_m_min": vmax,
                    "ap_mm": None,
                    "modifiers": {"speed_note": "cutting speed range (min - max)" +
                                                (", middle value = WIDIA's starting value" if vstart else ""),
                                  "feed_note": "feed range for this tool diameter"}
                                 | ({"grade_note": "no grade printed; the series stands in for it"} if not grade else {}),
                    "source": source, "page": page_no})
    return out, []


def _chapter(doc, pno: int) -> str:
    """Product line from the page heading ("Solid Carbide Drills • VariDrill™ Series" -> "VariDrill"),
    looking back a few pages when the data page has none."""
    for k in range(pno, max(pno - 4, -1), -1):
        t = doc[k].get_text()
        if "Hole Finishing" in t[:800] or "Reamers" in t[:800]:
            return "REAMING"
        m = re.search(r"(?:Solid Carbide|Modular|Indexable) Drills\s*•\s*([^\n•]+)", t)
        if m:
            return _clean(m[1]).replace(" Series", "")
    return ""


LABEL_RE = re.compile(r"^[PMKNSH]\d$")
RANGE_D_RE = re.compile(r"^(\d+,\d+)-(\d+,\d+)$")
WGRADE_RE = re.compile(r"^W[A-Z]{1,3}\d{2}[A-Z]{2},?$")


def _nearest_label(labels, y: float, tol: float = 9) -> Optional[str]:
    near = [(abs(ly - y), lab) for ly, lab in labels if abs(ly - y) <= tol]
    return min(near)[1] if near else None


def parse_topcut_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """Top Cut 4 indexable drills: per group two lines (insert geometries), each with centre and
    periphery grade, vc min / start / max and a feed per revolution for each diameter range."""
    lines = _lines(page)
    where = f"page {page.number + 1}"
    labels = [(y, w[4]) for y, ws in lines for w in ws if w[0] < 75 and LABEL_RE.match(w[4])]
    heads = [(y, [(_cx(w), w[4]) for w in ws if w[0] > 340 and RANGE_D_RE.match(w[4]) and not w[4].startswith("0,")])
             for y, ws in lines]                  # diameter ranges, not the "0,06-0,08" feeds
    heads = [(y, d) for y, d in heads if d]
    out, warnings = [], []
    for i, (hy, diams) in enumerate(heads):
        end = heads[i + 1][0] if i + 1 < len(heads) else 1e9
        for y, ws in lines:
            if not (hy < y < end) or "mm/rev" not in [w[4] for w in ws]:
                continue
            lab = _nearest_label(labels, y)
            geo = next((w[4] for w in ws if w[4].startswith("-") and len(w[4]) > 1), "")
            grades = [w[4] for w in ws if WGRADE_RE.match(w[4])]
            ux = next(w[0] for w in ws if w[4] == "mm/rev")
            speeds = [num(w[4]) for w in ws if NUM_RE.match(w[4]) and 200 < w[0] < ux]
            feeds = []
            for w in (w for w in ws if w[0] > ux + 10):
                # "0,10" "-0,15" extracted as two words (S4 -V38): one range
                if feeds and re.fullmatch(r"-\d+,\d+", w[4]) and re.fullmatch(r"\d+,\d+", feeds[-1][4]) \
                        and w[0] - feeds[-1][2] < 4:
                    feeds[-1] = tuple(feeds[-1][:2]) + (w[2], feeds[-1][3], feeds[-1][4] + w[4]) + tuple(feeds[-1][5:])
                else:
                    feeds.append(w)
            if not lab or len(grades) != 2 or len(speeds) != 3 or len(feeds) != len(diams):
                warnings.append(f"{where} (Top Cut 4): line at y={y:.0f} doesn't fit the table; skipped")
                continue
            for (dx, dt), fw in zip(diams, feeds):
                fm = FEED_RE.match(fw[4])
                if not fm:
                    continue
                dm = RANGE_D_RE.match(dt)
                out.append({
                    "brand": BRAND, "grade": grades[1], "catalog_number": "", "tool_family": "Top Cut 4",
                    "operation": f"insert geometry {geo}", "iso_group": lab[0], "material_code": lab, "cmc_no": "",
                    "material": f"Widia {lab}", "hardness": "", "hardness_hb": None, "application": "DRILLING",
                    "feed_type": "fn", "values_paired": False, "dc_min_mm": num(dm[1]), "dc_max_mm": num(dm[2]),
                    "fn_min_mm_rev": num(fm[1]), "fn_mid_mm_rev": None, "fn_max_mm_rev": num(fm[2]),
                    "vc_at_fn_min_m_min": speeds[0], "vc_at_fn_mid_m_min": speeds[1], "vc_at_fn_max_m_min": speeds[2],
                    "ap_mm": None,
                    "modifiers": {"centre_insert_grade": grades[0].rstrip(","), "periphery_insert_grade": grades[1],
                                  "insert_geometry": geo,
                                  "speed_note": "cutting speed min / starting value / max, stable conditions; "
                                                "reduce 10 % for unstable conditions, 20 % for interrupted cuts"},
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_tap_page(page: pymupdf.Page, source: str, family: str) -> Tuple[List[Dict], List[str]]:
    """VariTap: per group, lines of tap style, grade(s) and vc min / starting value / max, for through
    holes (left half) and blind holes (right half)."""
    lines = _lines(page)
    where = f"page {page.number + 1}"
    labels = [(y, w[4]) for y, ws in lines for w in ws if w[0] < 100 and LABEL_RE.match(w[4])]
    taps = sorted(w[0] for y, ws in lines for w in ws if w[4] == "Tap" and 60 < w[0] < 560)
    if len(taps) < 2:
        return [], [f"{where}: tap table halves not found; skipped"]
    split = taps[1] - 15                       # the blind-holes "Tap Style" column
    out, warnings = [], []
    for y, ws in lines:
        if not any(w[4].startswith("VT-") for w in ws):
            continue
        lab = _nearest_label(labels, y, 20)    # labels sit centred on blocks of 3-5 lines
        if not lab:
            warnings.append(f"{where}: tap line at y={y:.0f} has no material group; skipped")
            continue
        for half, holes in (([w for w in ws if w[0] < split], "through holes"), ([w for w in ws if w[0] >= split], "blind holes")):
            style = " ".join(w[4] for w in half if w[4].startswith("VT-") or w[4] in ("NPT", "NPTF"))
            grades = [w[4].rstrip(",") for w in half if WGRADE_RE.match(w[4])]
            speeds = [num(w[4]) for w in half if NUM_RE.match(w[4]) and w[0] > 230 and (w[0] < split or w[0] > split + 100)]
            if not style or not grades or len(speeds) != 3:
                if style:
                    warnings.append(f"{where}: {lab} {style} ({holes}) doesn't fit the table; skipped")
                continue
            for g in grades:
                out.append({
                    "brand": BRAND, "grade": g, "catalog_number": "", "tool_family": f"{family} {style}".strip(),
                    "operation": holes, "iso_group": lab[0], "material_code": lab, "cmc_no": "",
                    "material": f"Widia {lab}", "hardness": "", "hardness_hb": None, "application": "TAPPING",
                    "feed_type": "fn", "values_paired": False, "dc_min_mm": None, "dc_max_mm": None,
                    "fn_min_mm_rev": None, "fn_mid_mm_rev": None, "fn_max_mm_rev": None,
                    "vc_at_fn_min_m_min": speeds[0], "vc_at_fn_mid_m_min": speeds[1], "vc_at_fn_max_m_min": speeds[2],
                    "ap_mm": None,
                    "modifiers": {"feed_note": "feed = thread pitch",
                                  "speed_note": "cutting speed min / starting value / max"}
                                 | ({"same_cell_as": "/".join(grades)} if len(grades) > 1 else {}),
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_widia_holemaking(path: str, source: str, pages: range = range(540, 740)) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    with pymupdf.open(path) as doc:
        for pno in pages:
            if pno >= len(doc):
                break
            page = doc[pno]
            t = page.get_text()
            if "Top Cut 4" in t and "Cutting Data" in t and "mm/rev" in t:
                r, w = parse_topcut_page(page, source)
                rows, warnings = rows + r, warnings + w
                continue
            if "Application Data" in t and "VT-" in t:
                r, w = parse_tap_page(page, source, "VariTap")
                rows, warnings = rows + r, warnings + w
                continue
            if "Application Data" not in t or not ("mm/r" in t or "mm/z" in t):
                continue
            lines = _lines(page)
            titles = [(y, " ".join(w[4] for w in ws if 30 < w[0] < 560)) for y, ws in lines
                      if "Application Data" in " ".join(w[4] for w in ws)]
            chapter = _chapter(doc, pno)
            for i, (ty, title) in enumerate(titles):
                end = titles[i + 1][0] if i + 1 < len(titles) else 1e9
                seg = [(y, ws) for y, ws in lines if ty < y < end]
                r, w = _table(seg, title, f"page {pno + 1}", source, pno + 1, chapter)
                rows += r
                warnings += w
    return rows, warnings


if __name__ == "__main__":
    import collections
    import sys
    rs, ws = parse_widia_holemaking(sys.argv[1], "x")
    print("\n".join(ws))
    print(len(rs), collections.Counter((r["page"], r["tool_family"], r["grade"], r["application"]) for r in rs))
