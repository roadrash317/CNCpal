"""Read Sandvik Coromant's per-insert depth of cut and feed (Turning tools catalog, "Recommended depth of
cut and cutting feed, metric") without an LLM.

Each page has two column groups: Insert | ap Rec Min Max | fn Rec Min Max. The recommended value is the
catalog's starting value (fn_start / ap_start). The section title above the table names the insert
family (T-Max P insert for turning, CoroTurn 107 ...). Insert codes are printed without spaces
(CNMG120408-PM); insert_style is the shape (CNMG) and geometry the chipbreaker after the dash.

Only page text is read.
"""
import re
from typing import Dict, List, Tuple

import pymupdf

from sandvik_catalog import _lines

BRAND = "Sandvik Coromant"
NUM = re.compile(r"^\d+(\.\d+)?$")
CODE = re.compile(r"^[A-Z0-9][A-Z0-9\-/.]{5,}$")


def parse_sandvik_insert_ranges(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    with pymupdf.open(path) as doc:
        family = ""
        for page in doc:
            t = page.get_text()
            if "Recommended depth of cut and cutting feed, metric" not in t:
                continue
            L = _lines(page)
            heads = [x for y, ws in L if any(w[4] == "Rec" for w in ws) for x in [w[0] for w in ws if w[4] == "Rec"]]
            if len(heads) < 2:
                continue
            # group starts: the insert column left of each ap "Rec"
            starts = sorted({h for i, h in enumerate(sorted(heads)) if i % 2 == 0})
            bounds = [s - 90 for s in starts] + [page.rect.width]
            for y, ws in L:
                text = " ".join(w[4] for w in ws)
                if re.match(r"^(T-Max|CoroTurn|CoroCut|CoroThread|CoroBore|T-Max®|CoroTurn®)", text) and len(ws) < 10:
                    family = text.replace("®", "").strip()
                for g in range(len(starts)):
                    part = [w for w in ws if bounds[g] <= w[0] < bounds[g + 1]]
                    if len(part) != 7 or not CODE.match(part[0][4]) or not all(NUM.match(w[4]) for w in part[1:]):
                        continue
                    code = part[0][4]
                    a_rec, a_min, a_max, f_rec, f_min, f_max = (float(w[4]) for w in part[1:])
                    if not (a_min <= a_rec <= a_max and f_min <= f_rec <= f_max) or f_max > 5 or a_max > 50:
                        warnings.append(f"page {page.number + 1}: {code}: values out of order; skipped")
                        continue
                    shape = re.match(r"^([A-Z]{4})\d", code)
                    rows.append({"brand": BRAND, "application": "GENERAL TURNING",
                                 "insert_style": shape.group(1) if shape else code.split("-")[0],
                                 "geometry": code.rsplit("-", 1)[1] if "-" in code else "",
                                 "variant": "", "insert_code": code, "description": family,
                                 "fn_min_mm_rev": f_min, "fn_max_mm_rev": f_max, "fn_start_mm_rev": f_rec,
                                 "ap_min_mm": a_min, "ap_max_mm": a_max, "ap_start_mm": a_rec,
                                 "start_note": "the catalog's recommended starting value",
                                 "source": source, "page": page.number + 1})
    seen, out = set(), []
    for r in rows:
        if r["insert_code"] not in seen:
            seen.add(r["insert_code"])
            out.append(r)
    return out, warnings
