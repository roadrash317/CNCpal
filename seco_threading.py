"""Read Seco Tools Threading catalog cutting data (Threading 2026 SN2) without an LLM.

Three kinds of table, all with one row per SMG printed over three lines (metric value above the SMG
label, inch / sf/min value below it, as in Seco's other catalogs):

* Thread tapping ("Cutting data T30"): a speed vc per tap type (T30-PUB, T30-R40UC ...); the feed
  is the thread pitch.
* Thread milling ("Threadmaster - Cutting data"): fz and vc per cutter line (TM, TM-900, TM-H ...).
* Thread turning / MDT ("Cutting speed - MDT"): vc per grade (CP500 ...).

Every metric value is checked against its inch partner (vc x 3.28 = sf/min, fz / 25.4 = inch); a
value that doesn't agree is left out. "—" means not recommended. Where a table names tools rather
than grades, the tool name is stored as the grade, with a note.

Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _cx, _lines

BRAND = "Seco Tools"
SMG_RE = re.compile(r"^(?:[PMKNSH]\d{1,2}|TS\d|TP\d|GR)$")
NUM = re.compile(r"^(?:\d+(?:[.,]\d+)?|[.,]\d+)$")
DASH = {"—", "–", "-"}
UNIT_WORDS = {"vc", "fz", "m/min", "sf/min", "SMG", "(Inch)", "Inch", "metric", "mm", "inch"}
GRADE_RE = re.compile(r"^(?:CP|TP|CM|CX|MP|F|T|TH|TX|CBN)\d{2,4}[A-Z]?$")
SECTIONS = [("Thread tapping", "TAPPING"), ("Thread milling", "MILLING"), ("MDT", "GENERAL TURNING"),
            ("Thread turning", "THREAD TURNING")]
VC_TOL, FZ_TOL = 0.08, 0.15
# hand-checked: pages where a row prints its m/min and sf/min the wrong way round (T35 p261 K4: 49 | 15)
SWAPPED = {(261, "vc")}
# hand-checked: rows printing the metric value in the inch column too (p209 H21 TM-H / TM-MINI: 0,0019 | 0,0019,
# 36 | 36); the metric reading is used
SAME_IN_BOTH = {(209, "H21")}


def num(t: str) -> float:
    t = t.replace(",", ".")
    return float("0" + t if t.startswith(".") else t)


def _section(L, width: float) -> Tuple[str, str]:
    """Running header at the top right: 'Thread tapping', 'Thread milling', 'MDT', 'Thread turning'."""
    top = " ".join(w[4] for y, ws in L if y < 62 for w in ws if w[0] > width / 2)
    for key, app in SECTIONS:
        if top.startswith(key) or f" {key}" in f" {top}":
            return key, app
    return "", ""


def parse_threading_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    edge = page.rect.width - 45
    L = [(y, [w for w in ws if 25 < w[0] < edge]) for y, ws in _lines(page)]
    L = [(y, ws) for y, ws in L if ws]
    section, application = _section(_lines(page), page.rect.width)
    if not application:
        return [], []
    rows: List[Dict] = []
    warnings: List[str] = []
    smg_lines = [(y, ws) for y, ws in L if ws[0][0] < 70 and SMG_RE.match(ws[0][4]) and len(ws) == 1]
    if not smg_lines or "SMG – Cutting data" in page.get_text():
        return [], []       # p20 "SMG – Cutting data" explains the material groups: no cutting data
    title = next((" ".join(w[4] for w in ws) for y, ws in L if 70 < y < 95 and ws[0][0] < 80), "")
    first_y = smg_lines[0][0]
    # a second table further down the page ("Drilling Threadmaster - Cutting data, drilling") has its own columns
    second = next(((y, " ".join(w[4] for w in ws)) for y, ws in L
                   if y > first_y and ws[0][0] < 80 and "Cutting data" in " ".join(w[4] for w in ws)), None)
    if second:
        extra, w2 = _parse_diameter_feed_table(page, source, [(y, ws) for y, ws in L if y > second[0]],
                                               second[1], section, where)
        rows_below, warnings_below = extra, w2
        smg_lines = [(y, ws) for y, ws in smg_lines if y < second[0]]
        L = [(y, ws) for y, ws in L if y < second[0]]
    else:
        rows_below, warnings_below = [], []
    # header: everything between the title and the first value line
    head = [(y, ws) for y, ws in L if 95 < y < first_y - 8]
    sub = [w for y, ws in head for w in ws if w[4] in ("fz", "vc")]
    names = []
    for y, ws in head:
        for w in ws:
            if w[4] in UNIT_WORDS or NUM.match(w[4]) or w[0] <= 70 or not re.search(r"[A-Z0-9]", w[4]):
                continue
            # a name printed as two words ("MTH-" "S041") is one column
            if names and abs(names[-1][1] - w[1]) < 2 and w[0] - names[-1][2] < 6:
                p = names.pop()
                w = (p[0], p[1], w[2], max(p[3], w[3]), p[4] + w[4] if p[4].endswith("-") else f"{p[4]} {w[4]}")
            names.append(w)
    if len(sub) >= 2:
        # fz / vc sub-columns under tool names (thread milling)
        cols = []
        for w in sub:
            tool = min(names, key=lambda n: abs(_cx(n) - _cx(w)), default=None)
            if tool is None:
                break
            cols.append((_cx(w), w[4], tool[4]))
        if len(cols) != len(sub):
            return [], [f"{where}: {title}: column headers not read; skipped"]
    else:
        cols = [(_cx(w), "vc", w[4]) for w in names]
    if not cols:
        return [], [f"{where}: {title}: no tool / grade columns; skipped"]
    # operation: the table title without "Cutting data / speed", "metric", "(Inch)" ("MDT", "T30", ...)
    op = re.sub(r"Cutting (?:data|speed)|metric|\(?Inch\)?|[-–,]", " ", title, flags=re.I)
    op = "; ".join(x for x in (section.lower(), re.sub(r"\s+", " ", op).strip()) if x)
    xs = sorted(c[0] for c in cols)
    gap = min((b - a for a, b in zip(xs, xs[1:])), default=60)
    value_lines = [(y, ws) for y, ws in L if y > first_y - 8 and ws[0][0] > 70]
    for sy, sws in smg_lines:
        smg = sws[0][4]
        metric = [ws for y, ws in value_lines if 0 < sy - y < 7]
        inch = [ws for y, ws in value_lines if 0 < y - sy < 7]
        if len(metric) != 1 or len(inch) != 1:
            warnings.append(f"{where}: {title} {smg}: metric / inch lines not found; skipped")
            continue

        def cell(line, x):
            w = min(line, key=lambda w: abs(_cx(w) - x))
            return w[4] if abs(_cx(w) - x) <= gap / 2 else None

        per_tool: Dict[str, Dict[str, float]] = {}
        for x, kind, tool in cols:
            m, i = cell(metric[0], x), cell(inch[0], x)
            if m is None or m in DASH or i is None or i in DASH:
                continue
            if not (NUM.match(m) and NUM.match(i)):
                continue
            mv, iv = num(m), num(i)
            if (page.number + 1, kind) in SWAPPED and abs(iv * 3.28084 - mv) <= VC_TOL * max(iv * 3.28084, mv):
                mv, iv = iv, mv      # printed sf/min first, m/min second
            if (page.number + 1, smg) in SAME_IN_BOTH and m == i:
                per_tool.setdefault(tool, {})[kind] = mv
                continue
            ok = (abs(mv * 3.28084 - iv) <= VC_TOL * max(mv * 3.28084, iv)) if kind == "vc" else \
                 (abs(mv / 25.4 - iv) <= FZ_TOL * max(mv / 25.4, iv) + 1e-6)
            if not ok:
                warnings.append(f"{where}: {title} {smg} {tool} {kind} {m} doesn't match inch {i}; skipped")
                continue
            per_tool.setdefault(tool, {})[kind] = mv
        for tool, v in per_tool.items():
            if "vc" not in v:
                continue
            real_grade = bool(GRADE_RE.match(tool))
            rows.append({
                "brand": BRAND, "grade": tool, "catalog_number": "", "tool_family": tool,
                "operation": op, "iso_group": smg[0] if smg[0] in "PMKNSH" and smg[:2] not in ("TS", "TP", "GR") else "O",
                "material_code": smg, "cmc_no": "", "material": f"SMG {smg}",
                "hardness_hb": None, "hardness": "", "kc1_n_mm2": None,
                "application": application, "feed_type": "fz" if "fz" in v else "fn",
                "values_paired": False, "dc_min_mm": None, "dc_max_mm": None,
                "fn_min_mm_rev": None, "fn_mid_mm_rev": v.get("fz"), "fn_max_mm_rev": None,
                "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": v["vc"], "vc_at_fn_max_m_min": None,
                "modifiers": ({} if real_grade else {"grade_note": "the table prints no grade; the tool name is used as the grade"})
                             | {"speed_note": "start value", "table": title}
                             | ({"feed_note": "feed = thread pitch"} if application == "TAPPING" else {})
                             | ({"feed_note": "fz = feed per tooth (mm)"} if "fz" in v else {}),
                "source": source, "page": page.number + 1,
            })
    return rows + rows_below, warnings + warnings_below


RANGE_RE = re.compile(r"^(\d+(?:[.,]\d+)?)-(\d+(?:[.,]\d+)?)$")


def _parse_diameter_feed_table(page, source, L, title, section, where) -> Tuple[List[Dict], List[str]]:
    """Feed f (mm/rev) per drill diameter range, then one vc, per SMG ("Drilling Threadmaster - drilling")."""
    rows: List[Dict] = []
    warnings: List[str] = []
    smg_lines = [(y, ws) for y, ws in L if ws[0][0] < 70 and SMG_RE.match(ws[0][4]) and len(ws) == 1]
    if not smg_lines:
        return [], [f"{where}: {title}: no SMG rows; skipped"]
    # metric diameter ranges: the first line of "Ø a-b" headings
    ranges = []
    for y, ws in L:
        if y >= smg_lines[0][0]:
            break
        rs = [(_cx(w), num(m[1]), num(m[2])) for w in ws for m in [RANGE_RE.match(w[4])] if m]
        if len(rs) >= 2:
            ranges = rs
            break
    if not ranges:
        return [], [f"{where}: {title}: diameter ranges not read; skipped"]
    gap = min(b[0] - a[0] for a, b in zip(ranges, ranges[1:]))
    value_lines = [(y, ws) for y, ws in L if ws[0][0] > 70]
    op = "; ".join(x for x in (section.lower(), "Drilling Threadmaster drilling") if x)
    for sy, sws in smg_lines:
        smg = sws[0][4]
        metric = [ws for y, ws in value_lines if 0 < sy - y < 7]
        inch = [ws for y, ws in value_lines if 0 < y - sy < 7]
        if len(metric) != 1 or len(inch) != 1 or len(metric[0]) != len(ranges) + 1 or len(inch[0]) != len(ranges) + 1:
            warnings.append(f"{where}: {title} {smg}: metric / inch lines not read; skipped")
            continue
        m, i = metric[0], inch[0]
        vc, sfm = num(m[-1][4]), num(i[-1][4])
        if abs(vc * 3.28084 - sfm) > VC_TOL * max(vc * 3.28084, sfm):
            warnings.append(f"{where}: {title} {smg} vc {vc:g} doesn't match sf/min {sfm:g}; skipped")
            continue
        for (cx, d0, d1), mw, iw in zip(ranges, m[:-1], i[:-1]):
            if abs(_cx(mw) - cx) > gap / 2 or not (NUM.match(mw[4]) and NUM.match(iw[4])):
                warnings.append(f"{where}: {title} {smg}: feed cells out of line; skipped")
                break
            f, fi = num(mw[4]), num(iw[4])
            if abs(f / 25.4 - fi) > FZ_TOL * max(f / 25.4, fi) + 1e-6:
                warnings.append(f"{where}: {title} {smg} f {f:g} doesn't match inch {fi:g}; cell skipped")
                continue
            rows.append({
                "brand": BRAND, "grade": "DTM", "catalog_number": "", "tool_family": "DTM",
                "operation": op, "iso_group": smg[0], "material_code": smg, "cmc_no": "", "material": f"SMG {smg}",
                "hardness_hb": None, "hardness": "", "kc1_n_mm2": None,
                "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                "dc_min_mm": d0, "dc_max_mm": d1,
                "fn_min_mm_rev": None, "fn_mid_mm_rev": f, "fn_max_mm_rev": None,
                "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": vc, "vc_at_fn_max_m_min": None,
                "modifiers": {"grade_note": "the table prints no grade; the tool name is used as the grade",
                              "speed_note": "start value", "table": title,
                              "feed_note": "f = feed per revolution (mm), related to the centre of the cutter"},
                "source": source, "page": page.number + 1,
            })
    return rows, warnings


def parse_seco_threading(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "SMG" not in text or not re.search(r"\bvc\b|v\s*c", text) or "Classification" in text:
                continue
            r, w = parse_threading_page(page, source)
            rows += r
            warnings += w
    from cncpal_common import CUTTING_DATA_DEFAULTS, CUTTING_DATA_KEY
    groups: Dict[tuple, List[Dict]] = {}
    for r in rows:
        groups.setdefault(tuple((CUTTING_DATA_DEFAULTS | r).get(c) for c in CUTTING_DATA_KEY), []).append(r)
    out = []
    for rs in groups.values():
        if len({(r["fn_mid_mm_rev"], r["vc_at_fn_mid_m_min"]) for r in rs}) == 1:
            out.append(rs[0])
        else:
            warnings.append(f"page {rs[0]['page']}: {rs[0]['tool_family']} {rs[0]['material_code']}: printed "
                            f"with different values; left out")
    return out, warnings
