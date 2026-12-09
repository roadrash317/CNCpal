"""Read ISCAR drill cutting-data tables (Hole Making catalog) without an LLM.

Layout: per material group (No. column, 1-41) a cutting speed (vc, "80-120" or min-rec-max
"80-110-140") and a feed per drill diameter band ("D=4-4.9", "Ø3-5", "D=14-15.99"). One value often
covers several groups: it is printed once, centred in a merged cell. Each table column draws its own
horizontal rules, so a group's value in a column is the text of the column's cell that contains the
group's row.

The tables print no grade: each is for one drill family (SUMO-CHAM-IQ, solid carbide drills ...), so
the family is stored as the grade, with a note, as for Seco's solid drills.

Only page text and the table rules are read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from iscar_catalog import GROUP_RE, _section
from iscar_materials import BRAND
from sandvik_catalog import _cx, _lines

VC_RE = re.compile(r"^(\d{2,4})(?:-(\d{2,4}))?(?:-(\d{2,4}))?$")
FEED_RE = re.compile(r"^(\d?\.\d+)(?:-(\d?\.\d+))?$")
DIAM_RE = re.compile(r"^(?:DC?=|Ø|∅)?(\d+(?:\.\d+)?)-(?:Ø|∅)?(\d+(?:\.\d+)?)(?:mm)?$")     # "Ø4-Ø5" too


def _columns(page: pymupdf.Page, top: float) -> List[Tuple[float, float, List[float]]]:
    """(x0, x1, rule y's) per table column, from the horizontal rule segments below `top`."""
    segs = [(d["rect"].x0, d["rect"].x1, d["rect"].y0) for d in page.get_drawings()
            if d["rect"].height < 1 and d["rect"].width > 8 and d["rect"].y0 > top]
    cols: List[List] = []
    for x0, x1, y in sorted(segs):
        c = next((c for c in cols if abs(c[0] - x0) < 2.5 and abs(c[1] - x1) < 2.5), None)
        if c is None:
            cols.append([x0, x1, [y]])
        else:
            c[2].append(y)
    return [(x0, x1, sorted(set(round(y, 1) for y in ys))) for x0, x1, ys in cols if len(ys) >= 2]


def _cell(words, col, y: float) -> str:
    x0, x1, rules = col
    top = max((r for r in rules if r < y), default=None)
    bottom = min((r for r in rules if r > y), default=None)
    if top is None or bottom is None:
        return ""
    ws = [w for w in words if x0 - 1 <= _cx(w) <= x1 + 1 and top < (w[1] + w[3]) / 2 < bottom]
    return " ".join(w[4] for w in sorted(ws, key=lambda w: (round(w[1]), w[0])))


def _feeds(text: str) -> Optional[Tuple[Optional[float], Optional[float], Optional[float]]]:
    """'0.10-0.18' -> (min, None, max); '0.04 0.06 0.08' stacked -> (min, rec, max); '0.15' -> (None, 0.15, None)."""
    t = text.split()
    if len(t) == 1:     # misprint '0.10-.0.16' (stray dot after the dash) -> '0.10-0.16'
        t[0] = re.sub(r"(?<=-)\.(?=\d\.)", "", t[0])
        t[0] = re.sub(r"(?<=-)0\.0\.(?=\d)", "0.", t[0])     # '0.18-0.0.3' (Deep Drilling p144) -> '0.18-0.3
    if len(t) == 1 and FEED_RE.match(t[0]):
        a, b = FEED_RE.match(t[0]).groups()
        return (float(a), None, float(b)) if b else (None, float(a), None)
    m3 = re.fullmatch(r"(\d?\.\d+)-(\d?\.\d+)-(\d?\.\d+)", t[0]) if len(t) == 1 else None
    if m3:              # min-rec-max printed in one cell (SPADECHAM: "0.30-0.40-0.50")
        return tuple(float(x) for x in m3.groups())
    if len(t) == 3 and all(re.fullmatch(r"\d?\.\d+", x) for x in t):
        return tuple(float(x) for x in t)
    return None


def _title(lines, below: float) -> str:
    """The table's heading: the last matching line above the table header."""
    found = ""
    for y, ws in lines:
        t = " ".join(w[4] for w in ws)
        if y < below and 15 < len(t) < 110 and not t.startswith(("Material Groups", "Material Group")) and re.search(r"Recommended|Cutting Parameters|Machining Conditions|Cutting Conditions", t):
            found = re.sub(r"^(Recommended )?(Machining|Cutting) (Conditions|Data) for\s*", "", t, flags=re.I).strip()
    return found


def parse_drill_table_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    words = [w for y, ws in lines for w in ws]
    no = next((w for w in words if re.fullmatch(r"No\.(\(\d\))?|number", w[4])), None)
    vc_head = next((w for w in words if w[4].rstrip(",") in ("Vc", "V", "vc")), None)     # "Vc, m/min"
    if no is None or vc_head is None:
        return [], []
    groups = [w for w in words if w[1] > no[3] and abs(_cx(w) - _cx(no)) < 15 and GROUP_RE.match(w[4])]
    if len(groups) < 5:
        return [], []
    head_bottom = min(w[1] for w in groups) - 1
    cols = _columns(page, head_bottom - 2)
    vc_col = min(cols, key=lambda c: abs((c[0] + c[1]) / 2 - _cx(vc_head)), default=None)
    if vc_col is None or not (vc_col[0] - 15 < _cx(vc_head) < vc_col[1] + 15):
        return [], [f"{where}: speed column not found; skipped"]
    # diameter bands: header text above each feed column ("D=4-4.9", "Ø3-5")
    head = [w for w in words if w[1] < head_bottom and w[1] > no[1] - 60]
    # only columns of this table: they share the speed column's row rules (a drawing beside the table,
    # SPADECHAM p111's "Wear Limit 0.2-0.3", has
    # rules of their own, and stands apart from the table: keep columns that touch the one before)
    shares = lambda c: sum(1 for r in c[2] if any(abs(r - v) < 1.5 for v in vc_col[2])) >= 2
    bands, labels = [], {}
    edge = vc_col[1]
    for c in sorted(cols, key=lambda c: c[0]):
        if c[0] < vc_col[1] - 1 or not shares(c):
            continue
        if c[0] > edge + 12:
            break
        edge = max(edge, c[1])
        hs = [w for w in head if c[0] - 3 <= _cx(w) <= c[1] + 3 and DIAM_RE.match(w[4])]
        if not hs:          # "DC=33.0-40.0" printed once over two head-type columns (HFP-IQ, IFP-IQ)
            hs = [w for w in head if DIAM_RE.match(w[4]) and w[4].startswith("DC=") and w[0] < c[1] and w[2] > c[0]]
        lab = [w[4] for w in head if c[0] - 3 <= _cx(w) <= c[1] + 3 and re.fullmatch(r"[A-Z]{2,5}-[A-Z]{2,4}", w[4])]
        if hs:              # the lowest one: a title above the table can also name a diameter range
            a, b = (float(v) for v in DIAM_RE.match(max(hs, key=lambda w: w[1])[4]).groups())
            bands.append((c, a, b))
            if len(lab) == 1:
                labels[id(c)] = lab[0]
    title = _title(lines, no[1] - 5)
    # a solid drill's only grade sits as a column of the product table on the same page (SCCD-ACF: IC608)
    page_grades = sorted({w[4] for w in words if re.fullmatch(r"IC\d{2,4}", w[4])})
    if not re.search(r"DRILL|REAM|CHAM|DEEP|BTA|BOR|SCD|TWIST|GD-DH|MNSNT|ICN", f"{title} {_section(page)}", re.I):
        return [], []          # thread mills and end mills also give feeds per diameter; they aren't drills
    if not bands:
        # one feed column ("Feed mm/rev", "ZSGT 06 Feed [mm/rev]"); the diameter range, if any, is in the title
        fc = next((c for c in cols if c[0] >= vc_col[1] - 1 and any(
            c[0] - 3 <= _cx(w) <= c[1] + 3 and re.match(r"Feed|\[?mm/rev", w[4]) for w in head)), None)
        if fc is None:
            return [], [f"{where}: no drill diameter or feed columns; skipped"]
        m = re.search(r"\(?(?:D=)?(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\s*mm\)?", title)
        bands = [(fc, float(m.group(1)) if m else None, float(m.group(2)) if m else None)]
    family = re.sub(r"\s*(\(.*\)|D=[\d.\-]+mm)\s*$", "", title.split(" Cutting")[0]).strip() or _section(page)
    app = "REAMING" if re.search(r"REAM", title, re.I) else "BORING" if re.search(r"\bBOR", title, re.I) else "DRILLING"
    out, warnings = [], []
    for g in groups:
        y = (g[1] + g[3]) / 2
        vtext = _cell(words, vc_col, y)
        if not vtext or vtext in ("-", "–", "N.R", "N.R."):
            continue
        vm = VC_RE.match(vtext.replace(" ", ""))
        if not vm:
            warnings.append(f"{where} ({family}): group {g[4]} speed {vtext!r} not understood; skipped")
            continue
        lo, a2, a3 = vm.groups()
        vcs = (float(lo), float(a2), float(a3)) if a3 else (float(lo), None, float(a2)) if a2 else (None, float(lo), None)
        if vcs[0] is not None and vcs[2] < vcs[0]:
            warnings.append(f"{where} ({family}): group {g[4]} speed {vtext} runs backwards; skipped")
            continue
        lo_g, hi_g = GROUP_RE.match(g[4]).groups()
        for c, d0, d1 in bands:
            ftext = _cell(words, c, y)
            feeds = _feeds(ftext)
            if feeds is None:
                if ftext and ftext.strip() not in ("-", "–", "N.R", "N.R."):
                    warnings.append(f"{where} ({family}): group {g[4]} Ø{d0}-{d1} feed {ftext!r} not understood; skipped")
                continue
            fmin, fmid, fmax = feeds
            for n in range(int(lo_g), int(hi_g or lo_g) + 1):
                lab = labels.get(id(c), "")
                out.append({
                    "brand": BRAND, "grade": f"{family} {lab}".strip(), "catalog_number": lab,
                    "tool_family": title or family,
                    "operation": "", "iso_group": "", "material_code": str(n), "cmc_no": "",
                    "material": f"ISCAR group {n}", "hardness": "", "hardness_hb": None,
                    "application": app, "feed_type": "fn", "values_paired": False,
                    "dc_min_mm": d0, "dc_max_mm": d1,
                    "fn_min_mm_rev": fmin, "fn_mid_mm_rev": fmid, "fn_max_mm_rev": fmax,
                    "vc_at_fn_min_m_min": vcs[0], "vc_at_fn_mid_m_min": vcs[1], "vc_at_fn_max_m_min": vcs[2],
                    "ap_mm": None,
                    "modifiers": {"grade_note": "the table prints no grade; the drill family is used as the grade"
                                                + (f" (the product table on this page lists only {page_grades[0]})"
                                                   if len(page_grades) == 1 else ""),
                                  "speed_note": "min / recommended / max" if vcs[0] and vcs[1] else
                                                "min-max" if vcs[0] else "recommended starting speed"},
                    "source": source, "page": page.number + 1})
    return out, warnings


# ---------------------------------------------------------------------------
# TRI-DEEP: feed per insert size for two chipbreakers in one cell, told apart by colour
# ---------------------------------------------------------------------------
RED = 0xED1D24          # "GF" values are printed red, "DT" black


def _spans(page: pymupdf.Page):
    """(x0, y0, x1, y1, text, colour) for every text span."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            for sp in ln["spans"]:
                t = sp["text"].strip()
                if t:
                    out.append((*sp["bbox"], t, sp["color"]))
    return out


def parse_tri_deep_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """Per material group a speed and, per insert size (06 ... 13), a feed for the "GF" (red) and "DT"
    (black) chipbreakers. Cells merge across groups and across sizes; each value's cell is bounded by
    the horizontal rules of its column and the vertical rules at its height."""
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 570]) for y, ws in _lines(page)]
    words = [w for y, ws in lines for w in ws]
    no = next((w for w in words if w[4] == "No."), None)
    vh = next((w for w in words if w[4] == "m/min"), None)
    if no is None or vh is None:
        return [], []
    # insert sizes 06 ... 13 sit on the "m/min" line (Deep Drilling catalog) or the "No." line (Hole Making)
    sizes = [(_cx(w), w[4]) for w in words if (abs(w[1] - vh[1]) < 4 or abs(w[1] - no[1]) < 4)
             and re.fullmatch(r"\d{2}", w[4]) and w[0] > vh[2]]
    if not sizes:
        return [], [f"{where}: insert sizes not found; skipped"]
    groups = [((w[1] + w[3]) / 2, w[4]) for w in words if w[1] > no[3] + 4 and abs(_cx(w) - _cx(no)) < 14
              and re.fullmatch(r"\d{1,2}", w[4])]
    cols = _columns(page, no[1])
    vrules = [(d["rect"].x0, d["rect"].y0, d["rect"].y1) for d in page.get_drawings()
              if d["rect"].width < 1 and d["rect"].height > 5]
    left_edge = min(c[0] for c in cols if c[0] - 2 <= sizes[0][0] <= c[1] + 2)
    right_edge = max(c[1] for c in cols if c[0] - 2 <= sizes[-1][0] <= c[1] + 2)
    vc_col = next((c for c in cols if c[0] - 2 <= _cx(vh) <= c[1] + 2), None)

    def cell_of(x: float, y: float):
        col = next((c for c in cols if c[0] - 1 <= x <= c[1] + 1), None)
        if col is None:
            return None
        top = max((r for r in col[2] if r < y), default=None)
        bottom = min((r for r in col[2] if r > y), default=None)
        lft = max((vx for vx, y0, y1 in vrules if vx < x and y0 <= y <= y1 and vx >= left_edge - 1), default=left_edge)
        rgt = min((vx for vx, y0, y1 in vrules if vx > x and y0 <= y <= y1 and vx <= right_edge + 1), default=right_edge)
        return None if top is None or bottom is None else (lft, top, rgt, bottom)

    spans = [s for s in _spans(page) if re.fullmatch(r"\d*\.?\d+-\d*\.?\d+", s[4])]
    feeds = []
    for s in spans:
        cx, cy = (s[0] + s[2]) / 2, (s[1] + s[3]) / 2
        if left_edge - 1 <= cx <= right_edge + 1:
            c = cell_of(cx, cy)
            if c:
                feeds.append((c, "GF" if s[5] == RED else "DT", s[4]))
    title = next((" ".join(w[4] for w in ws) for y, ws in lines if re.search(r"TRI-?DEEP", " ".join(w[4] for w in ws))), "TRI-DEEP")
    m = re.search(r"\((\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\s*mm\)", title)
    dc = (float(m.group(1)), float(m.group(2))) if m else (None, None)
    out, warnings = [], []
    for gy, g in groups:
        vcs = {}
        if vc_col:
            top = max((r for r in vc_col[2] if r < gy), default=None)
            bottom = min((r for r in vc_col[2] if r > gy), default=None)
            for s in _spans(page):
                if top is not None and bottom is not None and vc_col[0] <= (s[0] + s[2]) / 2 <= vc_col[1] \
                        and top < (s[1] + s[3]) / 2 < bottom and re.fullmatch(r"\d{2,4}-\d{2,4}", s[4]):
                    vcs["GF" if s[5] == RED else "DT"] = tuple(float(x) for x in s[4].split("-"))
        for sx, size in sizes:
            for (lft, top, rgt, bottom), chip, text in feeds:
                if not (lft - 1 <= sx <= rgt + 1 and top < gy < bottom) or chip not in vcs:
                    continue
                f0, f1 = (float(x) for x in text.split("-"))
                v = vcs[chip]
                out.append({
                    "brand": BRAND, "grade": "TRI-DEEP", "catalog_number": "", "tool_family": title,
                    "operation": f"{chip} chipbreaker, insert size {size}", "iso_group": "", "material_code": g,
                    "cmc_no": "", "material": f"ISCAR group {g}", "hardness": "", "hardness_hb": None,
                    "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                    "dc_min_mm": dc[0], "dc_max_mm": dc[1],
                    "fn_min_mm_rev": f0, "fn_mid_mm_rev": None, "fn_max_mm_rev": f1,
                    "vc_at_fn_min_m_min": v[0], "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": v[1], "ap_mm": None,
                    "modifiers": {"grade_note": "the table prints no grade; the drill family is used as the grade",
                                  "chipbreaker": chip, "insert_size": size, "speed_note": "min-max",
                                  "colour_note": "GF values are printed red, DT black"},
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_dr_feed_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """DR-TWIST "Cutting Conditions" (ALUMINUM p116): one speed per material block (a merged cell over
    several groups) and one feed range per drill size (DR-04 ... DR-11/12, chipformer AL) that holds for
    every group. Each row is a group x drill size."""
    from iscar_catalog import _rules_at
    from iscar_reaming import _row, _rng
    where = f"page {page.number + 1}"
    words = page.get_text("words")
    heads = [w for w in words if re.fullmatch(r"DR-\d{2}(?:/\d{2})?", w[4])]
    if heads:   # the header line holds most DR- labels (the drawing above is labelled "DR-06" too)
        y0 = max((h[1] for h in heads), key=lambda y: sum(1 for h in heads if abs(h[1] - y) < 3))
        heads = sorted((h for h in heads if abs(h[1] - y0) < 3), key=lambda h: h[0])
    if len(heads) < 2:
        return [], [f"{where}: DR-TWIST size columns not found; skipped"]
    top = max(w[3] for w in heads)
    chip = {id(h): next((w[4] for w in words if w[1] > h[3] - 1 and w[1] < h[3] + 12
                         and abs(_cx(w) - _cx(h)) < 15 and re.fullmatch(r"[A-Z]{2}", w[4])), "") for h in heads}
    feeds = {}
    for h in heads:
        f = next((w for w in words if w[1] > top + 5 and abs(_cx(w) - _cx(h)) < 18 and _rng(w[4]) and "." in w[4]), None)
        if f:
            feeds[id(h)] = _rng(f[4])
    vcs = [w for w in words if w[1] > top and w[2] < heads[0][0] and re.fullmatch(r"\d{2,3}-\d{2,3}", w[4])]
    if not vcs or not feeds:
        return [], [f"{where}: DR-TWIST speeds or feeds not found; skipped"]
    rules = _rules_at(page, [_cx(vcs[0])])
    # the group column: numbers left of the speeds (the second of the two group columns, "Mat. No.")
    gx = max((w[0] for w in words if w[1] > top and w[2] < vcs[0][0] and GROUP_RE.fullmatch(w[4])), default=None)
    groups = [w for w in words if w[1] > top and gx is not None and abs(w[0] - gx) < 4 and GROUP_RE.fullmatch(w[4])]
    out, warnings = [], []
    for g in groups:
        cy = (g[1] + g[3]) / 2
        inside = [v for v in vcs if not any(min(cy, (v[1] + v[3]) / 2) < r < max(cy, (v[1] + v[3]) / 2) for r in rules)]
        if len(inside) != 1:
            warnings.append(f"{where}: DR-TWIST group {g[4]}: no single speed cell beside it; skipped")
            continue
        a, b = _rng(inside[0][4])
        for h in heads:
            if id(h) not in feeds:
                continue
            f0, f1 = feeds[id(h)]
            # one AL insert fits the drill bodies of several diameters; the catalog names no grade for it:
            # the drill family stands in for the grade, as for TRI-DEEP and SUMO-CHAM
            row = _row("DR-TWIST", "DR-TWIST indexable drills (cutting conditions)", "DRILLING", g[4], "DRILLING", "fn",
                       (f0, None, f1), (a, None, b), (None, None),
                       {"speed_note": "min-max", "chipformer": chip[id(h)],
                        "grade_note": "the table prints no grade; the drill family is used as the grade",
                        "feed_note": f"feed range for drill size {h[4]}",
                        "catalog_note": "for 4xD and 5xD drills, decrease cutting data by 15%; "
                                        "with external coolant only, reduce cutting speed by 10%"},
                       source, page.number + 1)
            row["catalog_number"] = h[4]
            out.append(row)
    return out, warnings


def parse_iscar_holemaking(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if re.search(r"\bSFM\b|\(Imperial\)|\[ksi\]", t) and "m/min" not in t:
                continue
            if re.search(r"Feed Per Insert Size", t, re.I) and '"GF"' in t:
                r, w = parse_tri_deep_page(page, source)
                rows += r
                warnings += w
            elif re.search(r"m/min", t) and re.search(r"mm/rev|\(mm/rev\)", t):
                r, w = parse_drill_table_page(page, source)
                if not r and "Feed Vs. Drill Diameter" in t and re.search(r"\bDR-\d{2}", t):
                    r, w = parse_dr_feed_page(page, source)     # DR-TWIST: one feed per drill size
                rows += r
                warnings += w
    return rows, warnings
