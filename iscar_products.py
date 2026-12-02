"""Read ISCAR product tables (solid drills, drill heads, reamers, taps, end mills, grooving and threading
inserts) without an LLM.

ISCAR's product pages print a "Designation" header row, the dimensions, and the grade names above the
right-hand columns, with a dot (•) under each grade the item is sold in. A designation can span
several words (SCD 089-035-100 AP3N); it is the text left of the first dimension column. The page's
product family is the bold title at the top left (SCD-AP3N (3xD), SUMO-CHAM ICP, ...).

Only page text is read.
"""
import re
from typing import Dict, List

import pymupdf

from iscar_catalog import _application
from sandvik_catalog import _cx, _lines

GRADE_RE = re.compile(r"^(?:I[A-Z]{1,2}\d{1,5}[A-Z]{0,3}|HSS-?E?|HSS-E-PM|RN\d\d|K\d\d|CBN\d*)$")
DIM_HEADS = ("DC", "D", "DCX", "DCN", "TD", "D1", "DCONMS")
NUM_RE = re.compile(r"^\d+(\.\d+)?$")


def parse_product_page(page: pymupdf.Page, default_app: str = "") -> List[Dict]:
    L = [(y, ws) for y, ws in _lines(page) if ws]
    application = _application(page, default_app)[0] if default_app else ""
    out: List[Dict] = []
    heads = [k for k, (y, ws) in enumerate(L) if any(w[4] == "Designation" and w[0] < 120 for w in ws)]
    title = " ".join(w[4] for y, ws in L if 35 < y < 70 for w in ws if 30 < w[0] < 170)
    for h, k in enumerate(heads):
        hy, hws = L[k]
        end = L[heads[h + 1]][0] - 50 if h + 1 < len(heads) else 10_000
        des = next(w for w in hws if w[4] == "Designation")
        dims = [w for w in hws if w[0] > des[2] + 5]
        first_dim = min((w[0] for w in dims), default=page.rect.width)
        dc = next((w for w in dims if w[4] in DIM_HEADS), None)
        prev_head = L[heads[h - 1]][0] if h else 0
        grades = [(_cx(w), w[4]) for y, ws in L if max(prev_head, hy - 60) < y <= hy + 3 for w in ws
                  if GRADE_RE.match(w[4]) and w[0] > first_dim]
        for y, ws in L:
            if not (hy < y < end):
                continue
            left = [w for w in ws if abs(w[0] - des[0]) < 10 or des[0] < w[0] < first_dim - 4]
            if not left or abs(left[0][0] - des[0]) > 10:
                continue
            code = " ".join(w[4] for w in left)
            if not re.search(r"\d", code) or not re.match(r"^[A-Z0-9]", code) or len(code) < 4:
                continue
            marks = []
            for w in ws:
                if w[4] in ("•", "●") and grades:
                    x, g = min(grades, key=lambda gr: abs(gr[0] - _cx(w)))
                    if abs(x - _cx(w)) < 12:
                        marks.append(g)
            d = None
            if dc is not None:
                v = [w for w in ws if abs(_cx(w) - _cx(dc)) < 14 and NUM_RE.match(w[4])]
                if v:
                    d = float(v[0][4])
            out.append({"code": code, "dc_mm": d, "grades": marks, "title": title, "application": application,
                        "page": page.number + 1})
    return out


def parse_iscar_products(path: str, default_app: str = "") -> List[Dict]:
    with pymupdf.open(path) as doc:
        return [r for page in doc for r in parse_product_page(page, default_app)]
