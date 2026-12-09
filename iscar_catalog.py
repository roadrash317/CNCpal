"""Read ISCAR "speed by grade" tables without an LLM.

ISCAR's user-guide tables list, per material group (1-41, "Material Group No.", see
iscar_materials.py), a cutting speed range in m/min under each grade:

    ISO  Material  Condition  Tensile  HB  No.  IC330/  IC808/  IC810/  ...
                                                328     908     910
    P    non-alloy ... annealed  420   125   1   140-200 210-300 190-260 ...

- Grade names can be stacked over two lines ("IC808/" above "908"); a bare number takes the
  first grade's letters (IC808/908 -> IC808, IC908). Each grade gets its own row.
- Some tables also give a feed per tooth (fz) range, which goes in the feed columns.
- Turning spreads its table over two facing pages: the group numbers on the left page, the speeds
  on the right page at the same height. A page with speeds but no group column takes the group
  numbers of the previous page, matched by height.
- "-" means the grade isn't recommended for that group.

Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from iscar_materials import BRAND
from sandvik_catalog import _cx, _lines

GRADE_RE = re.compile(r"^(?:IC|IB|ID|IN|IS|IK|DT)\d{1,4}[A-Z]{0,2}/?$")
_G = r"(?:(?:IC|IB|ID|IN|IS|IK|DT)\d{1,4}[A-Z]{0,2}|\d{2,4}[A-Z]{0,2})"
PART_RE = re.compile(rf"^{_G}(?:/{_G})*/?$")      # "IC808/", "908", "IC808/1008", "IC228/328/528"
VC_RANGE_RE = re.compile(r"^(\d{2,4})-(\d{2,4})$")
FZ_RANGE_RE = re.compile(r"^(\d?\.\d+)-(\d?\.\d+)$")
GROUP_RE = re.compile(r"^(\d{1,2})(?:-(\d{1,2}))?$")
def _feed_text(t: str) -> str:
    """Feed cells with a misprint read by hand: '0.015-005' (decimal point dropped) -> '0.015-0.05';
    '0.015-0.7' (IC908 face machining, Turning part 1 p712: a zero dropped) -> '0.015-0.07'."""
    t = re.sub(r"^(\d?\.\d+)-0(\d+)$", r"\1-0.\2", t)
    return FEED_FIXES.get(t, t)


FEED_FIXES = {"0.015-0.7": "0.015-0.07"}


# Misprints read against the catalog page by hand: (file, page, group, printed) -> what the table means
SPEED_FIXES = {
    ("TURNING_CATALOG_part_1.pdf", 299, "11", "70-30"): "70-130",     # IC807 / IC907, group 11
}
DASHES = ("-", "–", "—")
SECTION_APPLICATION = [("THREAD", "THREAD TURNING"), ("GROOV", "PARTING AND GROOVING"), ("PARTING", "PARTING AND GROOVING"),
                       ("TURNING", "GENERAL TURNING"), ("DRILL", "DRILLING"), ("HOLE", "DRILLING"),
                       ("REAM", "REAMING"), ("BORING", "BORING"), ("MILL", "MILLING"), ("ENDMILL", "MILLING")]


def split_grades(cell: str) -> List[str]:
    """'IC808/908' -> [IC808, IC908]; 'IC228/328/528' -> [IC228, IC328, IC528]; 'IC900/IC608' -> both."""
    parts = [p for p in cell.split("/") if p]
    if not parts or not re.match(r"^[A-Z]{2}\d", parts[0]):
        return []
    prefix = re.match(r"^[A-Z]+", parts[0]).group(0)
    out = []
    for p in parts:
        g = p if re.match(r"^[A-Z]{2}\d", p) else prefix + p
        if not re.fullmatch(r"[A-Z]{2}\d{1,4}[A-Z]{0,2}", g):
            return []
        out.append(g)
    return out


def _section(page: pymupdf.Page) -> str:
    """The chapter tab printed vertically at the top of the page edge ("TURNING INSERTS", "GROOVE-TURN")."""
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            x0, y0 = ln["bbox"][0], ln["bbox"][1]
            t = "".join(sp["text"] for sp in ln["spans"]).strip()
            if ln["dir"] == (0.0, -1.0) and (x0 > 555 or x0 < 30) and y0 < 100 and t:
                return t
    return ""


def _application(page: pymupdf.Page, default: str, title: str = "") -> Tuple[str, str]:
    """(application, operation) from the running head / chapter tab ("THREADING", "GROOVING")."""
    if re.search(r"end\s?mill", title, re.I):
        return "MILLING", "thread milling" if re.search(r"thread", title, re.I) else ""
    head = " ".join(w[4] for w in page.get_text("words") if w[1] < 45 or w[0] < 30 or w[0] > 555).upper()
    for key, app in SECTION_APPLICATION:
        if key in head:
            if default == "MILLING" and app != "MILLING":
                return "MILLING", "thread milling" if key == "THREAD" else ""
            return app, ""
    return default, ""


def _title(lines) -> str:
    for y, ws in lines:
        t = " ".join(w[4] for w in ws)
        if t.startswith("Table -") and y < 700:
            return re.sub(r"^Table\s*-\s*", "", t).strip()
    for y, ws in lines:
        t = " ".join(w[4] for w in ws)
        if re.search(r"(Machining|Cutting) (Data|Conditions|Speed|Parameters)|Speed Recommendations", t) \
                and y < 400 and len(t) < 120 and "Dimensions" not in t:
            return re.sub(r"^Table\s*-\s*", "", t).strip()
    return ""


def _value_columns(rows, kind: str) -> List[float]:
    """Left x of the value columns (vc ranges, fz ranges or dashes), clustered over all rows."""
    xs = sorted(_cx(w) for _, _, vals in rows for w in vals if (kind == "vc" and (VC_RANGE_RE.match(w[4]) or w[4] in DASHES))
                or (kind == "fz" and FZ_RANGE_RE.match(_feed_text(w[4]))))
    cols: List[List[float]] = []
    for x in xs:
        if cols and x - cols[-1][-1] < 14:
            cols[-1].append(x)
        else:
            cols.append([x])
    # a column needs values from two rows, so stray matches don't make one; a table with a single row
    # (the turning guide's ISO M line: group 14 only) keeps its one-value columns
    need = 2 if len({y for y, _, _ in rows}) > 1 else 1
    return [sum(c) / len(c) for c in cols if len(c) >= need]


def parse_speed_table_page(page: pymupdf.Page, prev: Optional[pymupdf.Page], source: str,
                           default_app: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    no = next((w for y, ws in lines for w in ws if w[4] == "No."), None)
    # data rows: a group number in the No. column (or, on a right-hand page, the height of one on the
    # left-hand page), followed by speed ranges
    rows = []
    if no is not None:
        for y, ws in lines:
            if y <= no[1]:
                continue
            g = next((w for w in ws if abs(_cx(w) - _cx(no)) < 14 and GROUP_RE.match(w[4])), None)
            vals = [w for w in ws if w[0] > (g[2] if g else 1e9) + 2]
            if g and any(VC_RANGE_RE.match(w[4]) for w in vals):
                rows.append((y, g[4], vals))
    elif prev is not None:
        left = [(y, ws) for y, ws in _lines(prev)]
        lno = next((w for y, ws in left for w in ws if w[4] == "No."), None)
        if lno is not None:
            groups = [((w[1] + w[3]) / 2, w[4]) for y, ws in left for w in ws
                      if y > lno[1] and abs(_cx(w) - _cx(lno)) < 30 and GROUP_RE.match(w[4])]
            for y, ws in lines:
                if sum(1 for w in ws if VC_RANGE_RE.match(w[4])) >= 1:
                    cy = (ws[0][1] + ws[0][3]) / 2
                    g = min(groups, key=lambda t: abs(t[0] - cy), default=None)
                    if g and abs(g[0] - cy) < 3:
                        rows.append((y, g[1], ws))
    if len(rows) < 3:
        return [], []
    # a page can hold several tables, each under its own line(s) of grade names: a row belongs to the
    # nearest block of grade-name lines above it
    heads = [y for y, ws in lines if any(GRADE_RE.match(w[4]) or (PART_RE.match(w[4]) and "/" in w[4]) for w in ws)
             and not any(VC_RANGE_RE.match(w[4]) for w in ws)]
    blocks: List[List[float]] = []
    for y in heads:
        if blocks and y - blocks[-1][-1] < 16:
            blocks[-1].append(y)
        else:
            blocks.append([y])
    tables: Dict[int, list] = {}
    for r in rows:
        k = max((i for i, b in enumerate(blocks) if b[0] < r[0]), default=None)
        if k is not None:
            tables.setdefault(k, []).append(r)
    if not tables:
        # no grade-name lines at all: tables headed by tool name, or one tool's table; one table from just
        # above the column header ("Material" / "ISO" line) to the end
        hdr_y = max((y for y, ws in lines if y < rows[0][0] and any(w[4] in ("Material", "ISO", "Tensile") for w in ws)
                     and rows[0][0] - y < 80), default=None)
        if hdr_y is None:
            return [], [f"{where}: speed table without grade names; skipped"]
        blocks, tables = [[hdr_y - 25]], {0: rows}
    title = _title(lines) or f"{_section(page)} user guide".strip()
    app, op = _application(page, default_app, title)
    out, warnings = [], []
    for k, trows in tables.items():
        top = blocks[k][0] - 14
        head = [w for y, ws in lines if top < y < trows[0][0] - 2 for w in ws]
        r, w = _speed_table(trows, head, where, title, (app, op), source, page.number + 1)
        out, warnings = out + r, warnings + w
    return out, warnings


DIM_WORDS = {"LS", "OAL", "PL", "RE", "DC", "APMX", "LCF", "LU", "LH", "DCONMS", "BD", "HB", "HRC", "ISCAR", "ASTM", "DIN",
             "AISI/SAE/", "AISI/SAE", "ISO", "W.-NR.", "CHW", "KAPR", "FHA", "LPR", "TP", "MAX", "MIN"}
HEAD_WORDS = {"speed", "v", "vc", "m/min", "[m/min]", "fz", "feed", "mm/t", "(min)", "(max)", "cutting", "starting",
              "range", "coolant", "[mm/tooth]", "mm/tooth", "tensile", "hardness", "material", "strength", "typical",
              "materials", "no.", "group", "sfm", "(sfm)", "/", "-", "&", "and"}


def _tool_headings(head, vc_cols, metric, title, top: float) -> List[List[str]]:
    """Tables headed by tool rather than grade ('MM-TS', 'MM-GRIT K-TYPE'): the words stacked over each speed
    column. A table with a single speed column and no heading is the tool named in its title ('Average
    Cutting Data for ECP-H7...'). Solid tools are stored under their series name in place of a grade."""
    out: List[List[str]] = [[] for _ in vc_cols]
    if {w[4] for w in head} & {"Carbide", "Cermet"}:
        return out      # columns per cutting material (H-REAM: Carbide / Coated Carbide / Cermet / PCD / CBN): not a tool heading
    # dashes in empty feed cells make feed columns look like speed columns: keep the ones under a speed heading
    speed_x = [_cx(w) for w in head if w[4] in ("Speed", "m/min", "[m/min]", "vc")]
    if speed_x:
        metric = [k for k in metric if min(abs(vc_cols[k] - x) for x in speed_x) < 20] or metric
    words = [w for w in head if w[1] > top - 50 and w[4].lower() not in HEAD_WORDS
             and w[4].upper().rstrip("˚°") not in DIM_WORDS and re.search(r"[A-Z]{2}", w[4])]
    by_col: Dict[int, list] = {}
    for w in words:     # headings are centred over a speed column and its feed columns: the speed column at or left of it
        left = [j for j in metric if vc_cols[j] <= _cx(w) + 15]
        k = max(left, key=lambda j: vc_cols[j], default=None)
        if k is not None and _cx(w) - vc_cols[k] < 70:
            by_col.setdefault(k, []).append(w)
    for k, ws in by_col.items():
        out[k] = [" ".join(w[4] for w in sorted(ws, key=lambda w: (round(w[1] / 4), w[0])))]
    if not any(out) and len(metric) == 1 and title:
        name = re.sub(r"^.*?\b(?:Data|Conditions|Recommendations|Parameters)\s+for\s+", "", title).rstrip(". ")
        name = re.sub(r"\.\.\.$|…$", "", name).strip()
        if name and name != title and re.search(r"\b[A-Z]{2,}[\w-]*\d|\b[A-Z]{2,}-[A-Z]{2,}", name):     # a tool code
            out[metric[0]] = [name]
    return out


def _speed_table(rows, head, where, title, app_op, source, page_no) -> Tuple[List[Dict], List[str]]:
    app, op = app_op
    vc_cols, fz_cols = _value_columns(rows, "vc"), _value_columns(rows, "fz")
    if not vc_cols:
        return [], []
    # some tables give each grade an m/min and an SFM sub-column: drop the SFM ones
    sfm = [_cx(w) for w in head if w[4] in ("SFM", "sfm", "(SFM)")]
    metric = [k for k, c in enumerate(vc_cols) if not sfm or min(abs(c - x) for x in sfm) > 12]
    # grade names: grade-like words above the first row, stacked within a column
    grades = [[] for _ in vc_cols]
    names = [w for w in head if PART_RE.match(w[4]) and metric and min(abs(_cx(w) - vc_cols[k]) for k in metric) < 25]
    for k in metric:
        parts = sorted((w for w in names if min(metric, key=lambda c: abs(vc_cols[c] - _cx(w))) == k),
                       key=lambda w: (w[1], w[0]))
        grades[k] = split_grades("".join(w[4] for w in parts))
    tool_headed = False
    if not any(grades):
        grades = _tool_headings(head, vc_cols, metric, title, rows[0][0])
        tool_headed = True
    if not any(grades):
        return [], [f"{where}: speed table without grade names; skipped"]
    # a "speed column" holding only dashes is an empty feed column (fz min / fz max under a tool heading)
    real = {k for k in range(len(vc_cols)) if any(VC_RANGE_RE.match(w[4]) and abs(_cx(w) - vc_cols[k]) < 14
                                                  for _, _, vals in rows for w in vals)}
    missing = [round(vc_cols[k]) for k in metric if not grades[k] and k in real]
    out, warnings = [], []
    if missing:
        warnings.append(f"{where} ({title[:40]}): speed columns at x={missing} have no grade; those columns skipped")
    for y, group, vals in rows:
        lo_g, hi_g = GROUP_RE.match(group).groups()
        groups = [str(n) for n in range(int(lo_g), int(hi_g or lo_g) + 1)]
        cells = {}
        for w in vals:
            if VC_RANGE_RE.match(w[4]) or w[4] in DASHES:
                k = min(range(len(vc_cols)), key=lambda c: abs(vc_cols[c] - _cx(w)))
                if abs(vc_cols[k] - _cx(w)) < 14:
                    cells[k] = w[4]
        fz = next((FZ_RANGE_RE.match(_feed_text(w[4])).groups() for w in vals if FZ_RANGE_RE.match(_feed_text(w[4]))
                   and fz_cols and min(abs(c - _cx(w)) for c in fz_cols) < 14), None)
        for k, text in cells.items():
            if not grades[k] or text in DASHES:
                continue
            if tool_headed:
                # MULTI-MASTER groove heads: each tool's speed is followed by its own fz (min) and fz (max)
                # columns, plain numbers up to the next tool's speed column
                nxt = min((vc_cols[j] for j in metric if j in real and vc_cols[j] > vc_cols[k] + 14), default=1e9)
                vw = next(w for w in vals if w[4] == text and abs(_cx(w) - vc_cols[k]) < 14)
                fl = [w for w in vals if vw[2] < w[0] and _cx(w) < nxt - 14 and re.fullmatch(r"\d?\.\d+", w[4])]
                if len(fl) == 2:
                    fz = (fl[0][4], fl[1][4])
            text = SPEED_FIXES.get((source.rsplit("/", 1)[-1], page_no, group, text), text)
            a, b = (float(v) for v in VC_RANGE_RE.match(text).groups())
            if b < a:
                warnings.append(f"{where} ({title[:40]}): group {group} {'/'.join(grades[k])}: speed {text} "
                                f"runs backwards (misprint); skipped")
                continue
            for grade in grades[k]:
                for g in groups:
                    out.append({
                        "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": title,
                        "operation": op, "iso_group": "", "material_code": g, "cmc_no": "",
                        "material": f"ISCAR group {g}", "hardness": "", "hardness_hb": None,
                        "application": app, "feed_type": "fz" if fz else "fn", "values_paired": False,
                        "dc_min_mm": None, "dc_max_mm": None,
                        "fn_min_mm_rev": float(fz[0]) if fz else None, "fn_mid_mm_rev": None,
                        "fn_max_mm_rev": float(fz[1]) if fz else None,
                        "vc_at_fn_min_m_min": a, "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": b,
                        "ap_mm": None,
                        "modifiers": {"speed_note": "recommended cutting speed range (min-max)"}
                                     | ({"same_cell_as": "/".join(grades[k])} if len(grades[k]) > 1 else {}),
                        "source": source, "page": page_no})
    return out, warnings


def _rules_at(page: pymupdf.Page, xs: List[float]) -> List[float]:
    """Heights of the horizontal table rules that cross the column whose words sit at xs."""
    if not xs:
        return []
    cx = xs[len(xs) // 2]
    ys = set()
    for dr in page.get_drawings():
        for it in dr["items"]:
            if it[0] == "l" and abs(it[1].y - it[2].y) < 0.5 and min(it[1].x, it[2].x) < cx < max(it[1].x, it[2].x):
                ys.add(round(it[1].y, 1))
            elif it[0] == "re" and it[1].x0 < cx < it[1].x1:
                r = it[1]
                ys.update([round(r.y0, 1)] if r.height < 2 else [round(r.y0, 1), round(r.y1, 1)])
    return sorted(ys)


def parse_row_grade_page(page: pymupdf.Page, source: str, default_app: str) -> Tuple[List[Dict], List[str]]:
    """Tables with a "Carbide grade" column: each line names one grade, its recommended speed range,
    depth of cut and fz. The group (or group range, "1-5") sits in the No. column and is centred
    over the lines it covers, so each line takes the nearest group number by height."""
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    no = next((w for y, ws in lines for w in ws if w[4] == "No."), None)
    if no is None:      # FFQ4 Size 17: the heading "ISCAR Mat. Group*" is printed sideways
        no = next((w for y, ws in lines for w in ws if w[4] in ("Group*", "Group") and w[3] - w[1] > w[2] - w[0]), None)
    if no is None:
        return [], []
    # the group column starts under "No." and ends before the HB column (hardness can be a range too)
    hb = next((w for y, ws in lines for w in ws if w[4] == "HB" and w[0] > no[0] and abs(w[1] - no[1]) < 40), None)
    right_edge = hb[0] - 4 if hb else no[2] + 60
    groups = [((w[1] + w[3]) / 2, w[4]) for y, ws in lines for w in ws
              if y > no[1] and no[0] - 12 < w[0] and (w[0] + w[2]) / 2 < right_edge and GROUP_RE.match(w[4])]
    title = _title(lines) or f"{_section(page)} user guide".strip()
    app, op = _application(page, default_app, title)
    out, warnings = [], []
    # grade names, "IC830/" "IC928" stacked in one cell too
    grade_words = [w for y, ws in lines if y > no[1] for w in ws if GRADE_RE.match(w[4])]
    gx = sorted((w[0] + w[2]) / 2 for w in grade_words)
    # a group (or grade) printed once, centred over several lines, owns every line inside its ruled cell
    group_rules = _rules_at(page, sorted((w[0] + w[2]) / 2 for y, ws in lines for w in ws
                                          if y > no[1] and w[0] > no[0] - 12 and (w[0] + w[2]) / 2 < right_edge
                                          and GROUP_RE.match(w[4])))
    grade_rules = _rules_at(page, gx)

    allw = [w for y, ws in lines for w in ws]
    hrc_words = [w for w in allw if re.fullmatch(r"\d{2}[-\u2010-\u2013]\d{2}", w[4]) and w[0] > no[0] - 12
                 and any(v[4] == "HRC" and abs(v[0] - w[0]) < 20 and -3 < w[1] - v[1] < 14 for v in allw)]

    def same_cell(rules, a, b):
        return not rules or not any(min(a, b) < r < max(a, b) for r in rules)

    if not gx:
        return [], []
    grade_x1 = max(w[2] for w in grade_words)
    for y, ws in lines:
        if y <= no[1]:
            continue
        vc = next((w for w in ws if w[0] > grade_x1 - 2 and VC_RANGE_RE.match(w[4])), None)
        if vc is None:
            continue
        cy = (vc[1] + vc[3]) / 2
        # the grades of this line: every grade name in its ruled grade cell (one per line in FFQ4 tables;
        # "IC830/ IC928" over several material rows in TANG-PLUNGE p302; one IC808 over two hardness lines)
        if grade_rules:
            cell = [w for w in grade_words if same_cell(grade_rules, (w[1] + w[3]) / 2, cy)
                    and abs((w[1] + w[3]) / 2 - cy) < 60]
        else:
            cell = [w for w in ws if GRADE_RE.match(w[4])]
        names = list(dict.fromkeys(w[4].rstrip("/") for w in sorted(cell, key=lambda w: (w[1], w[0]))))
        if not names:
            continue
        fz = next((w for w in ws if w[0] > vc[2] and FZ_RANGE_RE.match(w[4])), None)
        inside = [t for t in groups if same_cell(group_rules, t[0], cy)]
        grp = min(inside or groups, key=lambda t: abs(t[0] - cy), default=None)
        # a group spanning four or five grade lines is printed once, centred, so its outer lines sit
        # up to two lines away from the label
        if grp is None or abs(grp[0] - cy) > (40 if inside and group_rules else 12):
            warnings.append(f"{where} ({title[:40]}): {'/'.join(names)} {vc[4]} has no group number beside it; skipped")
            continue
        # group 38 printed with two hardness lines (HRC 45-49 and HRC 58-62), each with its own speeds
        cell_hrc = [w for w in hrc_words if same_cell(group_rules, (w[1] + w[3]) / 2, cy)]
        hrc = [min(cell_hrc, key=lambda w: abs((w[1] + w[3]) / 2 - cy))] if len(cell_hrc) > 1 else []
        a, b = (float(v) for v in VC_RANGE_RE.match(vc[4]).groups())
        if b < a:
            warnings.append(f"{where} ({title[:40]}): group {grp[1]} {'/'.join(names)}: speed {vc[4]} runs backwards; skipped")
            continue
        lo_g, hi_g = GROUP_RE.match(grp[1]).groups()
        f = FZ_RANGE_RE.match(fz[4]).groups() if fz else None
        for name in names:
            for n in range(int(lo_g), int(hi_g or lo_g) + 1):
                out.append({
                    "brand": BRAND, "grade": name, "catalog_number": "", "tool_family": title,
                    "operation": op, "iso_group": "", "material_code": str(n), "cmc_no": "",
                    "material": f"ISCAR group {n}",
                    "hardness": "HRC " + re.sub(r"[\u2010-\u2013]", "-", hrc[0][4]) if hrc else "", "hardness_hb": None,
                    "application": app, "feed_type": "fz" if f else "fn", "values_paired": False,
                    "dc_min_mm": None, "dc_max_mm": None,
                    "fn_min_mm_rev": float(f[0]) if f else None, "fn_mid_mm_rev": None,
                    "fn_max_mm_rev": float(f[1]) if f else None,
                    "vc_at_fn_min_m_min": a, "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": b, "ap_mm": None,
                    "modifiers": {"speed_note": "recommended cutting speed range (min-max) for this grade"}
                                 | ({"same_cell_as": "/".join(names)} if len(names) > 1 else {}),
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_iscar(path: str, source: str, default_app: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        prev = None
        for page in doc:
            ws = [w[4] for w in page.get_text("words")]
            text = page.get_text()
            imperial = lambda t: bool(re.search(r"\(Imperial\)|\[ksi\]", t))
            if re.search(r"\bSFM\b|\bsfm\b|ft/min", text) and "m/min" not in text or imperial(text) \
                    or (prev is not None and imperial(prev.get_text())
                        and not re.search(r"N/mm2|Metric|m/min", text)):     # right-hand page of an imperial spread
                prev = page           # the inch / SFM edition of a table
                continue
            if "m/min" not in text and "Euronorm" in text and text.count("EN-GJ") >= 5:
                prev = page           # material designation cross-reference: "GSO 400-12" is a grade name, not a speed
                continue
            tap_guide = lambda t: "Tap Selection Guide" in t and "Material No" in t
            if tap_guide(text) or (prev is not None and tap_guide(prev.get_text()) and "SFM" not in text):
                prev = page           # tap guide (one page or a spread): iscar_tapping reads these
                continue
            if re.search(r"Cutting speed:\s*Vc\s*\(m/min\)\s*for\s+IC", text, re.I):
                prev = page           # multi-function tools (XCMT-MF, PICCO-MF): iscar_guides reads these
                continue
            if "Threading Endmills" in text and "Cutting Diameter" in text:
                prev = page           # speed + feed per cutting diameter: iscar_endmills reads these
                continue
            if sum(1 for w in ws if VC_RANGE_RE.match(w)) >= 10 and sum(1 for w in ws if PART_RE.match(w)) >= 1:
                r, w = parse_speed_table_page(page, prev, source, default_app)
                if re.search(r"Carbide\s+grade|grade\s+Carbide", page.get_text(), re.I):
                    # grade per row ("Carbide grade" column): read that way unless the column reading found more
                    # (p602: the column reading takes the title as a grade and finds 9 rows of 63)
                    r_, w_ = parse_row_grade_page(page, source, default_app)
                    if len(r_) > len(r):
                        r, w = r_, w_
                if not r and not re.search(r"m/min|\bV[cC]\b|[Ss]peed|SFM", text):
                    w = [x for x in w if "without grade names" not in x]     # no speeds named: "K DFN 30-40" seat codes (p106), W.-Nr. lists
                rows += r
                warnings += w
            prev = page
    return rows, warnings
