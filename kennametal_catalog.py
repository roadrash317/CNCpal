"""Read Kennametal cutting data from its catalogs (text PDFs), without an LLM.

Kennametal prints numbers with decimal commas ("0,061") and groups workpiece materials as
P0-P6, M1-M3, K1-K3, N1-N4, S1-S4, H1-H4. The ISO letter is printed once, centred on its block of
rows; the row numbers restart (0..6, then 1..3) where a new letter's block begins.

Layout handled so far:

* Solid end mill application data: per material group, the engagement (side milling ap/ae and
  slotting ap as multiples of D), a min-max cutting speed per tool variant (e.g. short / medium /
  long reach, each with its grade above it) and feed per tooth fz by cutter diameter.

Anything that cannot be placed exactly (a value outside every column, a row whose counts don't
match the header) skips the page with a warning. Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import Word, _cx, _lines

BRAND = "Kennametal"
NUM = r"\d+(?:,\d+)?"
GRADE_RE = re.compile(r"^(?:K[A-Z]{0,4}\d{1,4}[A-Z]{0,2}\d*|WP\d+\w*|WU\d+\w*|THM\w*)$")


def _printable(t: str) -> str:
    return "".join(ch for ch in t if ch.isprintable()).strip()


def num(t: str) -> float:
    return float(t.replace(",", "."))


def _title(lines) -> Tuple[str, str]:
    """(series, product line), e.g. ('High-Performance DUO-LOCK Modular End Mills', 'HARVI UKDV ...')."""
    series = product = ""
    for y, ws in lines[:12]:
        t = _printable(" ".join(w[4] for w in ws).replace("®", "").replace("™", ""))
        if y < 20 and not series:
            series = t
        elif 50 < y < 90 and "•" in t and not product:
            product = " ".join(p.strip() for p in t.split("•") if p.strip())
    return series, product


def parse_endmill_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    where = f"page {page.number + 1}"
    hdr = next(((i, y, ws) for i, (y, ws) in enumerate(lines)
                if {"Group", "ap", "ae"} <= {w[4] for w in ws} and "mm" in [w[4] for w in ws]), None)
    if not hdr:
        return [], []
    hi, hy, hws = hdr
    series, product = _title(lines)
    # vc column groups: each "min" ... "max" pair; diameters follow "mm"
    mins = [w for w in hws if w[4] == "min"]
    maxs = [w for w in hws if w[4] == "max"]
    mm_x = next(w[2] for w in hws if w[4] == "mm")
    diams = [(_cx(w), num(w[4])) for w in hws if w[0] > mm_x and re.fullmatch(NUM, w[4])]
    if not mins or len(mins) != len(maxs) or not diams:
        return [], [f"{where}: end mill table header not recognised; skipped"]
    vc_cols = [((a[0] + b[2]) / 2, a[0] - 8, b[2] + 8) for a, b in zip(mins, maxs)]
    # grade above each vc column, and an optional variant label (short / medium / long reach)
    above = [(y, ws) for y, ws in lines[:hi] if hy - 80 < y < hy]
    grades = [None] * len(vc_cols)
    variants = [""] * len(vc_cols)
    for y, ws in above:
        for w in ws:
            k = min(range(len(vc_cols)), key=lambda c: abs(vc_cols[c][0] - _cx(w)))
            if abs(vc_cols[k][0] - _cx(w)) > 40:
                continue
            if GRADE_RE.match(w[4]):
                grades[k] = w[4]
            elif w[4] in ("short", "medium", "long", "extra-long", "standard", "stub"):
                variants[k] = w[4]
    if None in grades:
        return [], [f"{where} ({product}): a speed column has no grade above it; skipped"]
    slot_note = "reduce fz by 20%" if re.search(r"slotting \(B\), reduce fz by 20%", " ".join(" ".join(w[4] for w in ws) for _, ws in lines)) else ""

    # rows: group number near the left, then engagement, vc min-max per column, "fz", fz per diameter
    rows = []
    letters = []   # (y, letter) of the centred ISO letters
    for y, ws in lines[hi + 1:]:
        texts = [w[4] for w in ws]
        if texts and texts[0] in ("NOTE:",) or y > 780:
            break
        for w in ws:
            if len(w[4]) == 1 and w[4] in "PMKNSH" and 20 < w[0] < 66:
                letters.append((y, w[4]))
        nw = next((w for w in ws if 60 < w[0] < 80 and re.fullmatch(r"\d", w[4])), None)
        if not nw or "fz" not in texts:
            continue
        rows.append((y, int(nw[4]), ws))
    if not rows:
        return [], [f"{where} ({product}): no material rows found; skipped"]
    # split into letter blocks where the numbering restarts, then match each block to the letter in its span
    blocks, cur = [], []
    for r in rows:
        if cur and r[1] <= cur[-1][1]:
            blocks.append(cur)
            cur = []
        cur.append(r)
    blocks.append(cur)
    out: List[Dict] = []
    for bi, block in enumerate(blocks):
        top = block[0][0] - 4
        bottom = blocks[bi + 1][0][0] - 4 if bi + 1 < len(blocks) else block[-1][0] + 6
        ls = {g for y, g in letters if top <= y <= bottom}
        if len(ls) != 1:
            return [], [f"{where} ({product}): block of rows {block[0][1]}-{block[-1][1]} has letters {sorted(ls)}; skipped"]
        letter = ls.pop()
        for y, n, ws in block:
            texts = [w[4] for w in ws]
            k = texts.index("fz")
            fz_words = [w for w in ws[k + 1:] if re.fullmatch(NUM, w[4])]
            if len(fz_words) != len(diams):
                return [], [f"{where} ({product}): row {letter}{n} has {len(fz_words)} fz values for {len(diams)} diameters; skipped"]
            # engagement: "<num> x D" occurrences, in order: side ap, side ae, slot ap
            eng, j = [], 0
            while j < k:
                if j + 2 < k and re.fullmatch(NUM, texts[j]) and texts[j + 1] == "x" and texts[j + 2].startswith("D"):
                    eng.append(num(texts[j]))
                    j += 3
                else:
                    j += 1
            # speeds: one number under each "min" and "max" heading (sometimes joined by a dash);
            # a lone dash under a column means the tool isn't recommended for this material
            speeds: List[object] = [None] * len(vc_cols)
            heads = [(_cx(mw), c, 0) for c, mw in enumerate(mins)] + [(_cx(xw), c, 1) for c, xw in enumerate(maxs)]
            got = [[None, None] for _ in vc_cols]
            dash = [False] * len(vc_cols)
            for w in ws[:k]:
                if w[0] < vc_cols[0][1] - 10:
                    continue
                hx, c, side_ = min(heads, key=lambda h: abs(h[0] - _cx(w)))
                if re.fullmatch(NUM, w[4]):
                    if abs(hx - _cx(w)) > 14 or got[c][side_] is not None:
                        return [], [f"{where} ({product}): row {letter}{n} has a speed outside the columns; skipped"]
                    got[c][side_] = num(w[4])
                elif w[4] in ("-", "–", "—") and vc_cols[c][1] <= _cx(w) <= vc_cols[c][2]:
                    dash[c] = True
            for c in range(len(vc_cols)):
                if got[c][0] is not None and got[c][1] is not None:
                    speeds[c] = (got[c][0], got[c][1])
                elif got[c] == [None, None] and dash[c]:
                    speeds[c] = "n/a"
            if None in speeds:
                return [], [f"{where} ({product}): row {letter}{n} is missing a speed; skipped"]
            side = f"side milling ap {eng[0]:g}xD ae {eng[1]:g}xD" if len(eng) >= 2 else ""
            for c, sp in enumerate(speeds):
                if sp == "n/a":
                    continue
                vmin, vmax = sp
                for (dx, d), fw in zip(diams, fz_words):
                    out.append({
                        "brand": BRAND, "grade": grades[c], "catalog_number": "",
                        "tool_family": product or series, "operation": "; ".join(x for x in (variants[c] and f"{variants[c]} reach", side) if x),
                        "iso_group": letter, "material_code": f"{letter}{n}", "cmc_no": "", "material": f"Kennametal {letter}{n}",
                        "hardness": "", "hardness_hb": None, "application": "MILLING",
                        "feed_type": "fz", "values_paired": False, "dc_min_mm": d, "dc_max_mm": d,
                        "fn_min_mm_rev": None, "fn_mid_mm_rev": num(fw[4]), "fn_max_mm_rev": None,
                        "vc_at_fn_min_m_min": vmin, "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": vmax,
                        "modifiers": {"ap_side_xD": eng[0] if len(eng) > 0 else None, "ae_side_xD": eng[1] if len(eng) > 1 else None,
                                      "ap_slot_xD": eng[2] if len(eng) > 2 else None,
                                      "slotting": slot_note or None, "series": series,
                                      "note": "lower speed for roughing / harder material in the group, higher for finishing"},
                        "source": source, "page": page.number + 1,
                    })
    return out, []


def parse_kennametal(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "Group" not in t or "m/min" not in t:
                continue
            if "fz" in t:
                r, w = parse_endmill_page(page, source)
            elif "Recommended Feed Rate" in t and "mm/r" in t:
                r, w = parse_solid_drill_page(page, source)
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings


# ---------------------------------------------------------------------------
# Solid carbide drills: "GOdrill • B04_CPG Series • Grade KC7325 • Flood Coolant • ... • Metric"
# ---------------------------------------------------------------------------
FEED_RANGE_RE = re.compile(r"^(\d+,\d+)-(\d+,\d+)$")


def _letter_blocks(rows, letters, where, product):
    """Split rows (y, number, ws) where numbering restarts; each block takes the one ISO letter
    printed within its span. Returns [(letter, block)] or raises ValueError with a reason."""
    blocks, cur = [], []
    for r in rows:
        if cur and r[1] <= cur[-1][1]:
            blocks.append(cur)
            cur = []
        cur.append(r)
    if cur:
        blocks.append(cur)
    out = []
    for bi, block in enumerate(blocks):
        top = block[0][0] - 4
        bottom = blocks[bi + 1][0][0] - 4 if bi + 1 < len(blocks) else block[-1][0] + 8
        ls = {g for y, g in letters if top <= y <= bottom}
        if len(ls) != 1:
            raise ValueError(f"{where} ({product}): block of rows {block[0][1]}-{block[-1][1]} has letters {sorted(ls)}")
        out.append((ls.pop(), block))
    return out


def parse_solid_drill_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    where = f"page {page.number + 1}"
    title = next((_printable(" ".join(w[4] for w in ws).replace("™", "").replace("®", "")) for y, ws in lines[:10]
                  if 55 < y < 90 and "Grade" in [w[4] for w in ws]), "")
    hdr = next(((i, y, ws) for i, (y, ws) in enumerate(lines)
                if {"Group", "min", "max"} <= {w[4] for w in ws} and "Value" in [w[4] for w in ws]), None)
    if not title or not hdr:
        return [], []
    hi, hy, hws = hdr
    parts = [p.strip() for p in title.split("•") if p.strip()]
    grade = next((p.split()[-1] for p in parts if p.startswith("Grade")), "")
    product = " ".join(p for p in parts[:2] if not p.startswith("Grade"))
    coolant = next((p for p in parts if "oolant" in p), "")
    if not GRADE_RE.match(grade):
        return [], [f"{where} ({product}): grade '{grade}' not recognised; skipped"]
    heads = {w[4]: _cx(w) for w in hws if w[4] in ("min", "Value", "max")}
    max_x = next(w[2] for w in hws if w[4] == "max")
    diams = [(_cx(w), num(w[4])) for w in hws if w[0] > max_x + 10 and re.fullmatch(NUM, w[4])]
    rows, letters = [], []
    for y, ws in lines[hi + 1:]:
        if y > 780:
            break
        for w in ws:
            if len(w[4]) == 1 and w[4] in "PMKNSH" and 20 < w[0] < 66:
                letters.append((y, w[4]))
        nw = next((w for w in ws if 60 < w[0] < 85 and re.fullmatch(r"\d", w[4])), None)
        if nw and "mm/r" in [w[4] for w in ws]:
            rows.append((y, int(nw[4]), ws))
    if not rows or not diams:
        return [], [f"{where} ({product}): no drill rows found; skipped"]
    try:
        blocks = _letter_blocks(rows, letters, where, product)
    except ValueError as e:
        return [], [f"{e}; skipped"]
    out: List[Dict] = []
    for letter, block in blocks:
        for y, n, ws in block:
            texts = [w[4] for w in ws]
            k = texts.index("mm/r")
            vc = {}
            for w in ws[:k]:
                if re.fullmatch(NUM, w[4]) and w[0] > heads["min"] - 20:
                    h = min(heads, key=lambda h: abs(heads[h] - _cx(w)))
                    if abs(heads[h] - _cx(w)) > 16 or h in vc:
                        return [], [f"{where} ({product}): row {letter}{n} speed outside the columns; skipped"]
                    vc[h] = num(w[4])
            feeds = [w for w in ws[k + 1:] if FEED_RANGE_RE.match(w[4]) or w[4] in ("-", "–")]
            if len(vc) != 3 or len(feeds) != len(diams):
                return [], [f"{where} ({product}): row {letter}{n} has {len(vc)} speeds / {len(feeds)} feeds "
                                    f"for {len(diams)} diameters; skipped"]
            for (dx, d), fw in zip(diams, feeds):
                if not FEED_RANGE_RE.match(fw[4]):
                    continue
                fmin, fmax = (num(v) for v in FEED_RANGE_RE.match(fw[4]).groups())
                out.append({
                    "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": product,
                    "operation": coolant, "iso_group": letter, "material_code": f"{letter}{n}", "cmc_no": "",
                    "material": f"Kennametal {letter}{n}", "hardness": "", "hardness_hb": None,
                    "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                    "dc_min_mm": d, "dc_max_mm": d,
                    "fn_min_mm_rev": fmin, "fn_mid_mm_rev": None, "fn_max_mm_rev": fmax,
                    "vc_at_fn_min_m_min": vc["min"], "vc_at_fn_mid_m_min": vc["Value"], "vc_at_fn_max_m_min": vc["max"],
                    "modifiers": {"note": "speed min / starting value / max; feed range at this drill diameter",
                                  "title": title},
                    "source": source, "page": page.number + 1,
                })
    return out, []
