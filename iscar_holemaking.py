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
DIAM_RE = re.compile(r"^(?:D=|Ø|∅)?(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)(?:mm)?$")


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
    if len(t) == 1 and FEED_RE.match(t[0]):
        a, b = FEED_RE.match(t[0]).groups()
        return (float(a), None, float(b)) if b else (None, float(a), None)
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
    vc_head = next((w for w in words if w[4] in ("Vc", "V", "vc")), None)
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
    bands = []
    for c in cols:
        if c[0] < vc_col[1] - 1:
            continue
        hs = [w for w in head if c[0] - 3 <= _cx(w) <= c[1] + 3 and DIAM_RE.match(w[4])]
        if hs:              # the lowest one: a title above the table can also name a diameter range
            a, b = (float(v) for v in DIAM_RE.match(max(hs, key=lambda w: w[1])[4]).groups())
            bands.append((c, a, b))
    title = _title(lines, no[1] - 5)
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
                out.append({
                    "brand": BRAND, "grade": family, "catalog_number": "", "tool_family": title or family,
                    "operation": "", "iso_group": "", "material_code": str(n), "cmc_no": "",
                    "material": f"ISCAR group {n}", "hardness": "", "hardness_hb": None,
                    "application": app, "feed_type": "fn", "values_paired": False,
                    "dc_min_mm": d0, "dc_max_mm": d1,
                    "fn_min_mm_rev": fmin, "fn_mid_mm_rev": fmid, "fn_max_mm_rev": fmax,
                    "vc_at_fn_min_m_min": vcs[0], "vc_at_fn_mid_m_min": vcs[1], "vc_at_fn_max_m_min": vcs[2],
                    "ap_mm": None,
                    "modifiers": {"grade_note": "the table prints no grade; the drill family is used as the grade",
                                  "speed_note": "min / recommended / max" if vcs[0] and vcs[1] else
                                                "min-max" if vcs[0] else "recommended starting speed"},
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_iscar_holemaking(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if re.search(r"\bSFM\b|\(Imperial\)|\[ksi\]", t) and "m/min" not in t:
                continue
            if re.search(r"m/min", t) and re.search(r"mm/rev|\(mm/rev\)", t):
                r, w = parse_drill_table_page(page, source)
                rows += r
                warnings += w
    return rows, warnings
