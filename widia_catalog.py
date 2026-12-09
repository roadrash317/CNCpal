"""Read WIDIA cutting data (Master Catalog, text PDF) without an LLM.

WIDIA is a Kennametal brand and its catalog uses Kennametal's table designs and material groups
(P0-P6, M1-M3, K1-K3, N1-N4, S1-S4, H1-H4: the group names on the catalog's material page match
Kennametal's word for word). The Kennametal parsers read the end-mill and turning tables; this module
adds the indexable-milling "Recommended Starting Speeds [m/min]" tables and relabels the brand.

Starting-speed tables: a grade row, then per material group three speeds under each grade. The
columns carry no text label; the page notes that speed should fall as the average chip thickness
rises, the feed table below them is laid out Light / General Purpose / Heavy machining, and the three
values fall left to right in every row, so they are read as light / general purpose / heavy machining.
Only page text is read.
"""
import re
from typing import Dict, List, Tuple

import pymupdf

from kennametal_catalog import GRADE_RE as KMT_GRADE_RE, _letter_blocks, parse_kennametal
from kennametal_starting import parse_starting_speeds_table_page
from sandvik_catalog import _cx, _lines

BRAND = "Widia"
GRADE_RE = re.compile(r"^(?:[A-Z]{1,4}\d{2,4}[A-Z]{0,3}|THM(?:-U)?|THR)$")     # TN6510, WK15CM, WP25PM, THM-U, THR
LEVELS = ("light machining", "general purpose", "heavy machining")


def _title(lines) -> str:
    for y, ws in lines[:12]:
        t = " ".join(w[4] for w in ws)
        if "Recommended Starting Speeds" in t:
            return t.split("•")[0].strip()
    return ""


def parse_starting_speeds_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]   # drop the margin tabs
    lines = [(y, ws) for y, ws in lines if ws]
    # product = the title before "Recommended Starting Speeds", keeping the insert size ("M660 • SN1505..")
    product = next((" ".join(w[4] for w in ws).split("Recommended Starting Speeds")[0].strip(" •") for y, ws in lines
                    if "Recommended Starting Speeds" in " ".join(w[4] for w in ws)), "")
    out, warnings = [], []
    # each table: a line of grade names, then "Group", then numbered rows with ISO letters at the left
    gl = [i for i, (y, ws) in enumerate(lines) if len(ws) >= 2 and all(GRADE_RE.match(w[4]) for w in ws)]
    for t, gi in enumerate(gl):
        end = gl[t + 1] if t + 1 < len(gl) else len(lines)
        grades = [(_cx(w), w[4]) for w in lines[gi][1]]
        rows, letters = [], []
        part = lines[gi + 1:end]
        stop = next((y for y, ws in part if ws[0][4] == "NOTE:"), 1e9)
        part = [(y, ws) for y, ws in part if y < stop]
        words = [w for y, ws in part for w in ws]
        for y, ws in part:
            for w in ws:
                if w[4] in ("P", "M", "K", "N", "S", "H") and w[0] < 60:
                    letters.append((y, w[4]))
            nw = next((w for w in ws if 62 < w[0] < 90 and re.fullmatch(r"\d", w[4])), None)
            if not nw:
                continue
            # a row's cells can sit a point or two off its line: take words within 3 pt of the number
            vals = sorted((w for w in words if abs(w[1] - nw[1]) < 3 and w[0] > nw[2] + 4
                           and (re.fullmatch(r"\d{1,4}", w[4]) or w[4] in ("-", "–", "—"))), key=lambda w: w[0])
            if vals:
                rows.append((y, int(nw[4]), vals))
        if not rows:
            continue
        ncol = len(rows[0][2])
        if ncol != 3 * len(grades) or any(len(r[2]) != ncol for r in rows):
            warnings.append(f"{where} ({product}): {ncol} speed columns for {len(grades)} grades; table skipped")
            continue
        try:
            blocks = _letter_blocks(rows, letters, where, product)
        except ValueError as e:
            warnings.append(f"{e}; table skipped")
            continue
        for letter, block in blocks:
            for y, n, vals in block:
                for g, (gx, grade) in enumerate(grades):
                    cell = vals[3 * g:3 * g + 3]
                    if abs(_cx(cell[1]) - gx) > 25:
                        warnings.append(f"{where} ({product}): {letter}{n} {grade}: speeds not under the grade; skipped")
                        continue
                    if all(c[4] in ("-", "–", "—") for c in cell):
                        continue      # grade not recommended for this group
                    # "160 135 –" (M1200 Max P6 WP35CM): load the speeds printed, leave the dash empty
                    v = [None if c[4] in ("-", "–", "—") else float(c[4]) for c in cell]
                    gap_note = ({"catalog_note": "the catalog prints a dash for "
                                 + " and ".join(LEVELS[i] for i in range(3) if v[i] is None) + "; left empty"}
                                if None in v else {})
                    out.append({
                        "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": product,
                        "operation": "recommended starting speeds", "iso_group": letter,
                        "material_code": f"{letter}{n}", "cmc_no": "", "material": f"Widia {letter}{n}",
                        "hardness": "", "hardness_hb": None, "application": "MILLING",
                        "feed_type": "fz", "values_paired": True, "dc_min_mm": None, "dc_max_mm": None,
                        "fn_min_mm_rev": None, "fn_mid_mm_rev": None, "fn_max_mm_rev": None,
                        "vc_at_fn_min_m_min": v[0], "vc_at_fn_mid_m_min": v[1], "vc_at_fn_max_m_min": v[2],
                        "modifiers": {"speed_columns": list(LEVELS),
                                      "speed_note": "three unlabelled columns read as light / general purpose / heavy "
                                                    "machining (speed falls as average chip thickness rises)"} | gap_note,
                        "source": source, "page": page.number + 1})
    return out, warnings


def parse_turning_start_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """'Cutting Speed Recommendation • P • Metric': per group block, each grade's printed starting speed
    (the speed range itself is drawn as a bar chart and is not read)."""
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    product = " ".join(w[4] for w in lines[0][1]).replace("™", "").replace("®", "").split("•")[0].strip() if lines else ""
    heads = [i for i, (y, ws) in enumerate(lines) if [w[4] for w in ws][-1:] == ["Starting"]]
    out, warnings = [], []
    for k, hi in enumerate(heads):
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        desc = " ".join(w[4] for w in lines[hi][1][:-1])
        start_x = next((_cx(w) for y, ws in lines[hi:end] for w in ws if w[4] == "m/min" and w[0] > 450), None)
        body = []
        for y, ws in lines[hi + 1:end]:
            g = next((w for w in ws if all(GRADE_RE.match(x) for x in w[4].split("/"))), None)
            v = [w for w in ws if start_x and abs(_cx(w) - start_x) < 15 and re.fullmatch(r"\d{2,4}", w[4])]
            if g and len(v) == 1:
                body.append((g[4], float(v[0][4])))
        labels = [w[4] for y, ws in lines[hi + 1:end] for w in ws
                  if re.fullmatch(r"[PMKNSH]\d(?:/[PMKNSH]\d)*", w[4]) and w[0] < 90]
        if not body:
            continue
        if len(labels) != 1:
            warnings.append(f"{where} ({desc[:40]}): {len(labels)} group labels; block skipped")
            continue
        speeds = {}
        for grades, vc in body:
            for grade in grades.split("/"):
                speeds.setdefault(grade, set()).add(vc)
        # a grade listed twice in one block (p736 M3: WS10PT alone at 185 and in "WS10PT/WU25PT" at 150) is
        # a versatile grade: one row at the average of its printed starting speeds
        unclear = {g for g, v in speeds.items() if len(v) > 1}
        body = [(g, vc, {}) for grades, vc in body for g in grades.split("/") if g not in unclear] + \
               [(g, round(sum(speeds[g]) / len(speeds[g]), 1),
                 {"speed_combined": f"listed {len(speeds[g])} times in this block with starting speeds "
                                    f"{sorted(speeds[g])} m/min; the average is used"}) for g in sorted(unclear)]
        for grade, vc, combined in body:
            for code in labels[0].split("/"):
                out.append({
                    "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": product,
                    "operation": "turning, starting conditions", "iso_group": code[0], "material_code": code,
                    "cmc_no": "", "material": f"{code} {desc}", "hardness": "", "hardness_hb": None,
                    "application": "GENERAL TURNING", "feed_type": "fn", "values_paired": False,
                    "dc_min_mm": None, "dc_max_mm": None,
                    "fn_min_mm_rev": None, "fn_mid_mm_rev": None, "fn_max_mm_rev": None,
                    "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": vc, "vc_at_fn_max_m_min": None,
                    "modifiers": {"speed_note": "printed starting speed; the recommended range is drawn as a chart and not read"}
                                 | combined,
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_widia(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows, warnings = parse_kennametal(path, source)        # end mills, solid drills, turning speed tables
    with pymupdf.open(path) as doc:
        products = {}
        for r in rows:
            r["brand"] = BRAND
            if r["material"].startswith("Kennametal "):
                r["material"] = "Widia " + r["material"][len("Kennametal "):]
            if not r["tool_family"]:
                # Widia prints the product line a little lower than Kennametal ("VariMill I • Series 47N7 •
                # Application Data • WP15PE • Metric")
                if r["page"] not in products:
                    ls = _lines(doc[r["page"] - 1])
                    t = next((" ".join(w[4] for w in ws) for y, ws in ls if 85 < y < 115 and "Application Data" in
                              " ".join(w[4] for w in ws)), "")
                    products[r["page"]] = " ".join(p.strip() for p in t.replace("™", "").split("•") if p.strip())
                r["tool_family"] = products[r["page"]]
        for page in doc:
            t = page.get_text()
            head = t[:120]
            if "Recommended Starting Speeds" in t and any(c in head for c in ("Grooving", "Cut-Off", "Threading")):
                # grooving / threading: the Kennametal "Recommended Starting Speeds" layout
                r, w = parse_starting_speeds_table_page(page, source)
                for x in r:
                    x["brand"] = BRAND
                    x["material"] = x["material"].replace("Kennametal ", "Widia ", 1)
            elif "Recommended Starting Speeds" in t and "m/min" in t:
                r, w = parse_starting_speeds_page(page, source)
            elif "Cutting Speed Recommendation" in t and "Metric" in t:
                r, w = parse_turning_start_page(page, source)
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings
