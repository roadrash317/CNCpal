"""Walter insert / grade availability from the insert ordering pages (General Catalogue, Product Innovations).

Each insert table has one column per grade (rotated header), grouped into ISO bands (P blue, M yellow, K red,
N green, S orange, H grey) drawn as filled rectangles behind the columns, and one row per insert designation.
A grade is offered for an insert where the cell holds a Walter Select symbol: a = optimum (stored as
'recommended'), b = good ('complementary'), c = average (no rating: offered, not recommended). Marks are placed
by position: the row whose designation is level with the mark, the grade column above it inside the same band.

parse_page(page) -> list of dicts (iso_code, grade, iso_group, recommendation, corner_radius_mm, fn_min, fn_max,
ap_min, ap_max, y) for one page.
"""
import re

GRADE_RE = re.compile(r"^W[A-Z0-9]{2,8}$")
BAND_GROUPS = set("PMKNSHO")
MARK = {"a": "recommended", "b": "complementary", "c": ""}
NUM = r"\d+(?:,\d+)?"
RANGE = re.compile(rf"^({NUM})\s*[–-]\s*({NUM})$")


def _f(s):
    return float(s.replace(",", "."))


def _spans(page):
    out = []
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                text = "".join(c["c"] for c in s["chars"])
                out.append({"font": s["font"], "dir": tuple(round(x, 2) for x in l["dir"]), "bbox": s["bbox"],
                            "text": text, "chars": s["chars"]})
    return out


def _bands(page, spans):
    """Filled rectangles that are an ISO group's column band, with the group letter printed in their top."""
    bands = []
    for dr in page.get_drawings():
        r = dr.get("rect")
        if not dr.get("fill") or r is None or r.width < 8 or r.height < 40:
            continue
        letters = [s["text"].strip() for s in spans
                   if s["dir"] == (1.0, 0.0) and s["text"].strip() in BAND_GROUPS
                   and r.x0 - 1 <= (s["bbox"][0] + s["bbox"][2]) / 2 <= r.x1 + 1 and r.y0 - 1 <= s["bbox"][1] <= r.y0 + 20]
        if len(letters) == 1:
            bands.append({"group": letters[0], "rect": r})
    return bands


def hands(code: str) -> list:
    """'R/L' in a designation stands for the right- and left-hand inserts: NTS-ER/L-16 048UN -> NTS-ER-16 048UN,
    NTS-EL-16 048UN; GX09-1S1.00R/L -> ...R, ...L."""
    return [code.replace("R/L", "R"), code.replace("R/L", "L")] if "R/L" in code else [code]


def parse_page(page):
    spans = _spans(page)
    bands = _bands(page, spans)
    if not bands:
        return []
    # grade columns: rotated grade names inside a band
    cols = []
    for s in spans:
        t = s["text"].strip()
        if s["dir"] != (0.0, -1.0) or not GRADE_RE.match(t):
            continue
        x = (s["bbox"][0] + s["bbox"][2]) / 2
        y = (s["bbox"][1] + s["bbox"][3]) / 2
        for b in bands:
            r = b["rect"]
            if r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1:
                cols.append({"grade": t, "group": b["group"], "x": x, "y": s["bbox"][3], "band": r})
                break
    if not cols:
        return []
    left = min(c["band"].x0 for c in cols)
    # designations: upright text left of the bands, starting with a letter and holding a digit
    rows = []
    for s in spans:
        t = s["text"].strip()
        if s["dir"] != (1.0, 0.0) or s["bbox"][2] > left + 1 or s["font"] == "Select":
            continue
        if re.match(r"^[A-Z][A-Z0-9]{2,}[0-9A-Z.,\-/ ]*$", t) and re.search(r"\d", t) and not re.search(r"\s{2,}", t):
            rows.append({"code": t, "y": (s["bbox"][1] + s["bbox"][3]) / 2, "x": s["bbox"][0], "cells": []})
    if not rows:
        return []
    code_x = min(r["x"] for r in rows)
    rows = [r for r in rows if r["x"] <= code_x + 3]
    # the other upright cells on each row, left of the bands (corner radius, feed and depth ranges)
    for s in spans:
        t = s["text"].strip()
        if s["dir"] != (1.0, 0.0) or not t or s["bbox"][0] <= code_x + 3 or s["bbox"][2] > left + 1:
            continue
        y = (s["bbox"][1] + s["bbox"][3]) / 2
        near = min(rows, key=lambda r: abs(r["y"] - y))
        if abs(near["y"] - y) <= 3:
            near["cells"].append((s["bbox"][0], t))
    out = []
    for s in spans:
        if s["font"] != "Select":
            continue
        for c in s["chars"]:
            m = c["c"]
            if m not in MARK:
                continue
            x = (c["bbox"][0] + c["bbox"][2]) / 2
            y = (c["bbox"][1] + c["bbox"][3]) / 2
            inband = [k for k in cols if k["band"].x0 <= x <= k["band"].x1 and k["band"].y0 <= y <= k["band"].y1 and k["y"] < y]
            if not inband:
                continue
            col = min(inband, key=lambda k: abs(k["x"] - x))
            if abs(col["x"] - x) > 6:
                continue
            above = [r for r in rows if abs(r["y"] - y) <= 4]
            if not above:
                continue
            row = min(above, key=lambda r: abs(r["y"] - y))
            out.append({"row": row, "grade": col["grade"], "iso_group": col["group"], "mark": m, "x": x, "y": y})
    res = []
    for o in out:
        r = o["row"]
        cells = [t for _, t in sorted(r["cells"])]
        nums = [c for c in cells if re.match(rf"^{NUM}$", c)]
        rngs = [RANGE.match(c) for c in cells if RANGE.match(c)]
        res.append({"iso_code": r["code"], "grade": o["grade"], "iso_group": o["iso_group"],
                    "recommendation": MARK[o["mark"]], "mark": o["mark"],
                    "first_num": _f(nums[0]) if nums else None,
                    "ranges": [(_f(m.group(1)), _f(m.group(2))) for m in rngs], "y": round(r["y"], 1)})
    return res
