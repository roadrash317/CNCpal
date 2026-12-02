"""Read Seco Tools solid-tool product tables (drills, reamers, taps, thread mills) without an LLM.

Seco's product pages list one tool per row: "Designation" (SD203A-C45-3.3-11.4-6R5), item number and
dimensions, metric values on the line above the designation and inch values below it. The cutting
diameter is the "DC" column (taps: the thread size column instead). Each tool becomes one product row
(code, diameter, page title); seco_tool_links.py matches products to the cutting data.

Only page text is read.
"""
import re
from typing import Dict, List, Tuple

import pymupdf

from sandvik_catalog import _cx, _lines

CODE_RE = re.compile(r"^[A-Z0-9][A-Za-z0-9.\-/,]{4,}$")
MM_RE = re.compile(r"^\d+(,\d+)?$")
DC_HEADS = ("DC", "DCX", "DCN", "TD", "DC1")
MARKS = {"[": "stock", "]": "non-stock", "-": "", "–": ""}     # ■ stock standard, □ non-stock standard


def parse_product_page(page: pymupdf.Page) -> List[Dict]:
    L = [(y, ws) for y, ws in _lines(page) if ws]
    out: List[Dict] = []
    heads = [k for k, (y, ws) in enumerate(L) if ws[0][4] == "Designation"
             or (ws[0][4] == "Insert" and len(ws) > 1 and ws[1][4] == "Part")]     # threading inserts
    # the product title at the top left; on a continuation page the table header starts there instead
    title = " ".join(w[4] for y, ws in L if 75 < y < 110 and ws[0][4] not in ("Designation", "Insert")
                     and not any(w[4] in ("mm", "Inch", "inch") for w in ws) for w in ws if w[0] < 330)
    section = " ".join(w[4] for y, ws in L if y < 45 for w in ws)
    for h, k in enumerate(heads):
        hy, hws = L[k]
        end = L[heads[h + 1]][0] if h + 1 < len(heads) else 10_000
        dc = next((w for w in hws if w[4] in DC_HEADS), None)
        code_x = hws[0][0]
        body = [(y, ws) for y, ws in L if hy < y < end]
        first_y = next((y for y, ws in body if abs(ws[0][0] - code_x) <= 8 and CODE_RE.match(ws[0][4])
                        and re.search(r"\d", ws[0][4])), end)
        # column labels for marks (reamer geometries / grades): words in the header band
        labels = [(_cx(w), w[4]) for y, ws in [(hy, hws)] + [(y, ws) for y, ws in body if y < first_y - 2]
                  for w in ws if re.fullmatch(r"[A-Z][A-Z0-9]{1,6}", w[4]) and w[0] > 300]
        for y, ws in body:
            first = ws[0]
            if abs(first[0] - code_x) > 8 or not CODE_RE.match(first[4]) or not re.search(r"\d", first[4]):
                continue
            d = None
            if dc is not None:
                near = [w for yy, wws in body if abs(yy - y) < 7 for w in wws
                        if abs(_cx(w) - _cx(dc)) < 14 and MM_RE.match(w[4])]
                near.sort(key=lambda w: abs(w[1] - first[1]))
                if near:
                    d = float(near[0][4].replace(",", "."))
            marks = {}
            for w in ws:
                # a mark, or (Bifix blades) the order number printed under the grade
                if (w[4] in MARKS or re.fullmatch(r"\d{8}", w[4]) and w[0] > 300) and labels:
                    x, lab = min(labels, key=lambda l: abs(l[0] - _cx(w)))
                    if abs(x - _cx(w)) < 12:
                        marks[lab] = MARKS.get(w[4], "stock")
            out.append({"code": first[4], "dc_mm": d, "title": title, "section": section,
                        "marks": marks, "page": page.number + 1})
    return out


def parse_seco_products(path: str) -> List[Dict]:
    with pymupdf.open(path) as doc:
        return [r for page in doc for r in parse_product_page(page)]
