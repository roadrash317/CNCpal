"""Read WIDIA turning, grooving and threading speed charts (Master Catalog 2022, section E).

Layout ("Cutting Speed — vc m/min"): a line of grades (CW2015, WBH10P, TN6010, C2 ...), then a
"min Start max" triple under each grade, then rows of material groups: the group number
("0/1", "2" ...) with the ISO letter printed once per block, and per grade three speeds or dashes.
Some charts add "ap [mm]" and "f [mm/rev]" lines giving, under each grade's min and max columns, the
depth-of-cut and feed range; the nearest such line above a row applies (page-wide on some charts, per
ISO block on others).

Group "0/1" is stored as both P0 and P1. Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _cx, _lines

BRAND = "Widia"
NUM_RE = re.compile(r"^\d+(?:,\d+)?$")
GRADE_RE = re.compile(r"^(?:[A-Z]{1,4}\d{1,4}[A-Z]{0,3}|THM(?:-U)?|ALO)$")
GROUP_RE = re.compile(r"^\d(?:/\d)?$")
SKIP = {"Material", "Group", "Cutting", "Speed", "vc", "m/min", "—", "ISO"}


# hand-checked misprints (page, grade, printed max) -> max. WMT grooving p1075, N2-N6: the WU10PT / WU25PT
# max column prints 80, copied from the WU10HT block beside it; N1 of the same grade gives the real max
MAX_FIXES = {(1075, "WU10PT", 80.0): 160.0, (1075, "WU25PT", 80.0): 130.0}
# WMT p1075 N7 (aluminium-based MMC) prints max below min (WU10PT 140/150/120, WU25PT 110/120/105) and can't be
# trusted. CNCpal's own estimate, approved: N1 of the same grade scaled by WIDIA's N7 / N1 ratio for coated
# grooving grades (TN6010 / TN6025 on p1110: 550/600, 700/750, 850/900), rounded to 5 m/min
N7_RATIO = (550 / 600, 700 / 750, 850 / 900)
N7_ESTIMATE_PAGES = {1075}


def num(t: str) -> float:
    return float(t.replace(",", "."))


def _application(doc, pno: int) -> Tuple[str, str]:
    for k in range(pno, max(pno - 5, -1), -1):
        head = " ".join(doc[k].get_text().split("\n")[:14])
        for key, app in (("TopThread", "THREAD TURNING"), ("Thread", "THREAD TURNING"),
                         ("TopGroove", "PARTING AND GROOVING"), ("Grooving", "PARTING AND GROOVING"),
                         ("Cut-Off", "PARTING AND GROOVING"), ("LG System", "PARTING AND GROOVING")):
            if key in head:
                fam = re.search(r"(TopThread™?|TopGroove™?|Grooving and Cut-Off • \S+|LG System)", head)
                return app, (fam[1].replace("™", "") if fam else key)
    return "GENERAL TURNING", "Advanced materials" if "Advanced Material" in doc[pno].get_text()[:400] else "Speed and feed chart"


def parse_triple_page(page: pymupdf.Page, source: str, application: str, family: str) -> Tuple[List[Dict], List[str]]:
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    where = f"page {page.number + 1}"
    hdr = next(((i, y, ws) for i, (y, ws) in enumerate(lines)
                if [w[4] for w in ws].count("Start") >= 1 and [w[4] for w in ws].count("min") >= 1), None)
    if not hdr:
        return [], []
    hi, hy, hws = hdr
    mins = [_cx(w) for w in hws if w[4] == "min"]
    starts = [_cx(w) for w in hws if w[4] == "Start"]
    maxs = [_cx(w) for w in hws if w[4] == "max"]
    if not (len(mins) == len(starts) == len(maxs)):
        return [], [f"{where}: min / Start / max columns don't pair up; skipped"]
    grades = []
    for y, ws in reversed(lines[max(0, hi - 5):hi]):
        gs = [(_cx(w), w[4]) for w in ws if GRADE_RE.match(w[4]) and w[4] not in SKIP and w[0] > mins[0] - 40]
        if len(gs) == len(mins):
            grades = sorted(gs)
            break
    if not grades:
        return [], [f"{where}: no grade line with {len(mins)} grades above the speed columns; skipped"]
    cols = list(zip([g for _, g in grades], mins, starts, maxs))
    label_x = mins[0] - 15
    letters = [(y, w[4]) for y, ws in lines[hi + 1:] for w in ws if w[4] in tuple("PMKNSH") and w[0] < label_x - 10]
    ap = f = None
    out, warnings = [], []

    def cell(ws, x):
        near = [w for w in ws if abs(_cx(w) - x) < 11]
        return near[0][4] if near else None

    # pass 1: group rows and the ap / f lines in page order; split group rows into ISO blocks where
    # the numbering restarts, each block taking the one letter printed within its span
    seq = []
    for y, ws in lines[hi + 1:]:
        texts = [w[4] for w in ws]
        if "ap" in texts or "f" in texts:
            seq.append(("af", y, ws, texts))
            continue
        gw = next((w for w in ws if GROUP_RE.match(w[4]) and w[0] < label_x), None)
        if gw:
            seq.append(("row", y, ws, gw[4]))
    rows = [s for s in seq if s[0] == "row"]
    blocks, cur = [], []
    for r in rows:
        if cur and int(r[3][0]) <= int(cur[-1][3][-1]):
            blocks.append(cur)
            cur = []
        cur.append(r)
    if cur:
        blocks.append(cur)
    letter_of = {}
    for bi, block in enumerate(blocks):
        top = block[0][1] - 6
        bottom = blocks[bi + 1][0][1] - 6 if bi + 1 < len(blocks) else block[-1][1] + 10
        ls = {l for ly, l in letters if top <= ly <= bottom}
        if len(ls) != 1:
            warnings.append(f"{where}: rows {block[0][3]}-{block[-1][3]} have letters {sorted(ls)}; skipped")
            continue
        l = ls.pop()
        for r in block:
            letter_of[r[1]] = l
    n1_speeds: Dict[str, tuple] = {}
    for kind, y, ws, extra in seq:
        if kind == "af":
            vals = {g: (cell(ws, mn), cell(ws, mx)) for g, mn, st, mx in cols}
            vals = {g: (num(a), num(b)) for g, (a, b) in vals.items() if a and b and NUM_RE.match(a) and NUM_RE.match(b)}
            if "ap" in extra:
                ap = vals
            else:
                f = vals
            continue
        letter, grp = letter_of.get(y), extra
        if not letter:
            continue
        for g, mn, st, mx in cols:
            if letter == "N" and grp == "1":
                n1_speeds[g] = (cell(ws, mn), cell(ws, st), cell(ws, mx))
            a, b, c = cell(ws, mn), cell(ws, st), cell(ws, mx)
            if not (a and b and c and NUM_RE.match(a) and NUM_RE.match(c)):
                continue
            vs = [num(a), num(b) if NUM_RE.match(b) else None, num(c)]
            fix = MAX_FIXES.get((page.number + 1, g, vs[2]))
            misprint = {}
            n1 = n1_speeds.get(g)
            if (page.number + 1 in N7_ESTIMATE_PAGES and letter == "N" and grp == "7" and vs[2] < vs[0]
                    and n1 and all(x and NUM_RE.match(x) for x in n1)):
                est = [5 * round(num(x) * k / 5) for x, k in zip(n1, N7_RATIO)]
                misprint = {"misprint": {"note": "N7 printed max below min; not trusted",
                                         "printed": {"vc_at_fn_min_m_min": vs[0], "vc_at_fn_mid_m_min": vs[1],
                                                     "vc_at_fn_max_m_min": vs[2]}},
                            "catalog_note": "CNCpal estimate, not a catalog value: the catalog's N7 speeds are misprinted, "
                                            f"so these are this grade's N1 speeds scaled by WIDIA's own N7 / N1 ratio "
                                            f"for coated grooving grades (about 92-94%)"}
                vs = [float(x) for x in est]
                fix = None
            if fix and vs[2] < vs[0]:
                misprint = {"misprint": {"note": f"max printed {vs[2]:g}, copied from the next grade's column; "
                                                 f"{fix:g} as in N1", "printed": {"vc_at_fn_max_m_min": vs[2]}}}
                vs[2] = fix
            if vs[2] < vs[0]:
                warnings.append(f"{where}: {letter}{grp} {g}: speeds out of order; max used")
            for n in grp.split("/"):
                code = f"{letter}{n}"
                fr = (f or {}).get(g)
                out.append({
                    "brand": BRAND, "grade": g, "catalog_number": "", "tool_family": family,
                    "operation": "", "iso_group": letter, "material_code": code, "cmc_no": "",
                    "material": f"Widia {code}", "hardness": "", "hardness_hb": None, "application": application,
                    "feed_type": "fn", "values_paired": False, "dc_min_mm": None, "dc_max_mm": None,
                    "fn_min_mm_rev": fr[0] if fr else None, "fn_mid_mm_rev": None, "fn_max_mm_rev": fr[1] if fr else None,
                    "vc_at_fn_min_m_min": vs[0], "vc_at_fn_mid_m_min": vs[1], "vc_at_fn_max_m_min": vs[2],
                    "ap_mm": (ap or {}).get(g, (None, None))[1],
                    "modifiers": {"speed_note": "cutting speed min / starting value / max"} | misprint
                                 | ({"ap_range_mm": list(ap[g])} if ap and g in ap else {})
                                 | ({"printed_group": f"{letter}{grp}"} if "/" in grp else {}),
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_widia_turning(path: str, source: str, skip_pages=frozenset(), pages: range = range(738, 1252)) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    with pymupdf.open(path) as doc:
        for pno in pages:
            if pno >= len(doc) or pno + 1 in skip_pages:
                continue
            page = doc[pno]
            t = page.get_text()
            if "Cutting Speed" not in t or "Start" not in t or "m/min" not in t:
                continue
            app, fam = _application(doc, pno)
            r, w = parse_triple_page(page, source, app, fam)
            rows += r
            warnings += w
    return rows, warnings


if __name__ == "__main__":
    import collections
    import sys
    rs, ws = parse_widia_turning(sys.argv[1], "x")
    print("\n".join(ws))
    print(len(rs), collections.Counter((r["page"], r["application"], r["tool_family"]) for r in rs))
