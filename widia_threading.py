"""WIDIA thread-turning speeds: the threading catalog's "Speed Chart" (Threading Inserts, VDI 3323).

The WIDIA threading catalog (pages E1-E91, inch edition) prints one speed chart for its threading
inserts: per VDI 3323 material group (1-37, with groups 13 and 14 split into 13.1-13.2 and 14.1-14.4),
a min / start / max cutting speed in SFM for each of the two threading grades, TN6010 and TN6025.
The speeds are stored in m/min (SFM / 3.28084, the printed SFM kept in modifiers), with the start as
the middle value. Threading feed is the thread pitch, so no feed is stored.

Groups are VDI 3323 numbers, the same numbering as ISCAR's material groups; widia_material_codes.py
links them to materials from ISCAR's group links. The catalog doesn't describe its sub-groups
(13.1-13.2, 14.1-14.4), so a material in VDI group 13 or 14 gets every sub-group's row.

Only page text is read. Usage: see load_widia_threading.py.
"""
import re
from typing import Dict, List, Tuple

import pymupdf

BRAND = "Widia"
FAMILY = "Threading inserts speed chart"
GROUP_RE = re.compile(r"^(\d{1,2})(?:\.(\d))?$")
GRADE_RE = re.compile(r"^TN\d{4}$")
SFM_TO_M = 1 / 3.28084


def iso_letter(group: str) -> str:
    n = int(float(group))
    return "P" if n <= 13 else "M" if n == 14 else "K" if n <= 20 else "N" if n <= 30 else "S" if n <= 37 else "H"


def _lines(page: pymupdf.Page):
    words = sorted(page.get_text("words"), key=lambda w: (round(w[1]), w[0]))
    lines: List[Tuple[float, list]] = []
    for w in words:
        if lines and abs(lines[-1][0] - w[1]) < 3:
            lines[-1][1].append(w)
        else:
            lines.append((w[1], [w]))
    return [(y, sorted(ws, key=lambda w: w[0])) for y, ws in lines]


def parse_speed_chart_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    text = page.get_text()
    if "VDI 3323" not in text or "Cutting Speed" not in text or "SFM" not in text:
        return [], []
    out, warnings, grades = [], [], None
    for y, ws in _lines(page):
        toks = [w[4] for w in ws]
        g = [t for t in toks if GRADE_RE.match(t)]
        if g:
            grades = g                   # each block repeats the grade names: TN6010, TN6025
            continue
        # a data row: [ISO letter] group, then min start max for each grade
        # (the side heading "Threading • Speed and Feed Chart" runs through some rows: numbers only)
        nums = [t for t in toks if re.fullmatch(r"\d{1,4}(?:\.\d)?", t)]
        if not grades or len(nums) != 1 + 3 * len(grades) or not GROUP_RE.match(nums[0]) \
                or not all(re.fullmatch(r"\d{2,4}", t) for t in nums[1:]):
            continue
        group = nums[0]
        for k, grade in enumerate(grades):
            lo, start, hi = (int(t) for t in nums[1 + 3 * k:4 + 3 * k])
            if not lo <= start <= hi:
                warnings.append(f"{where}: group {group} {grade}: {lo}/{start}/{hi} SFM out of order; skipped")
                continue
            vdi = group.split(".")[0]
            out.append({
                "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": FAMILY, "operation": "",
                "iso_group": iso_letter(group), "material_code": group, "cmc_no": "",
                "material": f"VDI 3323 group {group}", "hardness": "", "hardness_hb": None,
                "application": "THREAD TURNING", "feed_type": "fn", "values_paired": False,
                "dc_min_mm": None, "dc_max_mm": None,
                "fn_min_mm_rev": None, "fn_mid_mm_rev": None, "fn_max_mm_rev": None,
                "vc_at_fn_min_m_min": round(lo * SFM_TO_M, 1), "vc_at_fn_mid_m_min": round(start * SFM_TO_M, 1),
                "vc_at_fn_max_m_min": round(hi * SFM_TO_M, 1), "ap_mm": None,
                "modifiers": {"speed_note": "cutting speed min / start / max, printed in SFM",
                              "printed_sfm": [lo, start, hi], "feed_note": "feed = thread pitch"}
                             | ({"sub_group_note": f"WIDIA sub-group of VDI 3323 group {vdi}; the catalog doesn't "
                                                   "describe its sub-groups"} if "." in group else {}),
                "source": source, "page": page.number + 1})
    return out, warnings


def parse_widia_threading(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    with pymupdf.open(path) as doc:
        for page in doc:
            r, w = parse_speed_chart_page(page, source)
            rows, warnings = rows + r, warnings + w
    return rows, warnings
