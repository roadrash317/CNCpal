"""ISCAR insert pages: recommended depth of cut and feed range for each insert.

ISCAR's insert tables ("Recommended Machining Data") give, for every insert designation, the
depth-of-cut range ap (mm) and the feed range f (mm/rev), plus a dot under each grade the insert is
sold in. A page can hold several tables, each with its own header row ("Designation", grade names,
"ap (mm)", "f (mm/rev)"). Rows are read by line; a value is assigned to the header column it sits
under. Only metric pages are read (inch pages print "(in)" / "(ipr)").
"""
import re
from typing import Dict, List, Tuple

import pymupdf

BRAND = "ISCAR"
GRADE = re.compile(r"^I[A-Z]{1,2}\d{1,5}[A-Z]{0,3}$")
RANGE = re.compile(r"^(\d+\.\d+)-(\d+\.\d+)$")
SHAPE = re.compile(r"^[A-Z]{4}$")


def _lines(words, tol=3.0):
    """Group words into lines by their vertical centre."""
    out: List[List] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        c = (w[1] + w[3]) / 2
        if out and abs(c - out[-1][0]) <= tol:
            out[-1][1].append(w)
        else:
            out.append([c, [w]])
    return [(c, sorted(ws, key=lambda w: w[0])) for c, ws in out]


def _cx(w):
    return (w[0] + w[2]) / 2


def parse_insert_page(page, source: str, application: str = "GENERAL TURNING") -> Tuple[List[Dict], List[str]]:
    words = page.get_text("words")
    text = page.get_text()
    if "Recommended" not in text or "(mm/rev)" not in text or "Designation" not in text:
        return [], []
    if "(ipr)" in text or "(in)" in text:
        return [], []
    warnings: List[str] = []
    heads = sorted((w for w in words if w[4] == "Designation"), key=lambda w: w[1])
    lines = _lines(words)
    out = []
    for k, hd in enumerate(heads):
        hy = hd[1]
        nxt = heads[k + 1][1] if k + 1 < len(heads) else 1e9
        ap_h = [w for w in words if w[4] in ("ap", "a p") and hy - 30 < w[1] < hy + 4]
        f_h = [w for w in words if w[4] == "(mm/rev)" and hy - 6 < w[1] < hy + 6]
        if not ap_h or not f_h:
            continue
        ap_x, f_x = _cx(ap_h[0]), _cx(f_h[0])
        grades = [w for w in words if GRADE.match(w[4]) and hy - 45 < w[1] < hy + 4 and hd[2] < w[0] < min(ap_x, f_x)]
        # product heading above the table, e.g. "CNMG-M3P" + description
        title = ""
        above = [ln for c, ln in lines if hy - 260 < c < hy and re.match(r"^[A-Z]{4}-[A-Z0-9]+$", ln[0][4])]
        if above:
            hl = above[-1]
            hc = (hl[0][1] + hl[0][3]) / 2
            hx = hl[0][0]
            desc = [" ".join(w[4] for w in ln if hx - 2 <= w[0] < hx + 200) for c, ln in lines if hc < c < hc + 30]
            desc = [d for d in desc if d]
            title = " ".join([hl[0][4]] + desc)
        for c, ln in lines:
            if not (hy + 6 < c < nxt - 2) or len(ln) < 3:
                continue
            if not SHAPE.match(ln[0][4]) or RANGE.match(ln[1][4]):
                continue
            code = ln[0][4] + " " + ln[1][4]
            ranges = [w for w in ln if RANGE.match(w[4])]
            ap = [w for w in ranges if abs(_cx(w) - ap_x) < abs(_cx(w) - f_x)]
            fn = [w for w in ranges if abs(_cx(w) - f_x) < abs(_cx(w) - ap_x)]
            if len(ap) != 1 or len(fn) != 1:
                warnings.append(f"page {page.number + 1} {code}: depth/feed columns not found")
                continue
            a_lo, a_hi = (float(v) for v in RANGE.match(ap[0][4]).groups())
            f_lo, f_hi = (float(v) for v in RANGE.match(fn[0][4]).groups())
            if not (0 < a_lo < a_hi <= 50 and 0 < f_lo < f_hi <= 5):
                warnings.append(f"page {page.number + 1} {code}: ap {a_lo}-{a_hi} / f {f_lo}-{f_hi} out of range")
                continue
            sold = sorted({g[4] for b in ln if b[4] == "•"
                           for g in grades if abs(_cx(g) - _cx(b)) < 7})
            m = re.search(r"-([A-Z0-9]+)$", ln[1][4])
            out.append({
                "brand": BRAND, "application": application,
                "insert_style": ln[0][4], "geometry": m.group(1) if m else "", "variant": "",
                "insert_code": code, "description": title, "operation": "", "iso_groups": [],
                "grades": sold,
                "fn_min_mm_rev": f_lo, "fn_max_mm_rev": f_hi, "fn_start_mm_rev": None,
                "ap_min_mm": a_lo, "ap_max_mm": a_hi, "ap_start_mm": None,
                "start_note": "", "source": source, "page": page.number + 1,
            })
    return out, warnings


def parse_iscar_insert_ranges(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    doc = pymupdf.open(path)
    rows, warnings, seen = [], [], set()
    for page in doc:
        if "TURNING" not in page.get_text()[:4000]:
            continue
        r, w = parse_insert_page(page, source)
        warnings += w
        for row in r:
            if row["insert_code"] in seen:          # the same insert printed again later in the catalog
                continue
            seen.add(row["insert_code"])
            rows.append(row)
    return rows, warnings
