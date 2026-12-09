"""Read Kennametal starting-speed tables (Master Catalog 2018 Vol. 1 Turning Tools) without an LLM.

Two layouts:
- "Starting Conditions" (turning inserts, Step 3): per material block a list of grade cells
  (equivalent grades joined by "/", e.g. "KCP05B/KCP05/KTP10"), each with one printed starting speed in
  m/min and SFM; the Kennametal group label (P0/P1, K2 ...) sits on one of the block's rows. The
  recommended range around it is drawn as a bar chart and is not read. SFM is checked against m/min.
- "Recommended Starting Speeds [m/min]" (grooving and cut-off, threading): a line of grades, then
  per material group three speeds under each grade. The middle one is the catalog's first choice
  (bold); the others are for other average chip thicknesses. Group numbers can be ranges ("0-1",
  "1-2"), which give one row per group.

Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from kennametal_catalog import BRAND, KMT_GROUP_LABEL_RE, _grades, _letter_blocks, _sfm_ok
from sandvik_catalog import _cx, _lines

START_NOTE = "printed starting speed; the recommended range is drawn as a chart and not read"
TABLE_NOTE = ("vc_mid is the catalog's first-choice (bold) starting speed; vc_min / vc_max are its speeds for "
              "other average chip thicknesses (thicker chip -> lower speed)")
GROUP_NUM_RE = re.compile(r"^(\d)(?:[-–](\d))?$")
DASHES = ("-", "–", "—")
CHAPTER_APPLICATION = {"Grooving and Cut-Off": "PARTING AND GROOVING", "Threading": "THREAD TURNING"}



def _graph_scale(block, sx: float):
    """(x, m/min) points of the speed chart's header ('135 180 225 ...' above '(450) (600) ...'), or []."""
    for y, ws in block:
        nums = [w for w in ws if re.fullmatch(r"\d{2,3}", w[4]) and 300 < _cx(w) < sx - 20]
        if len(nums) >= 4:
            return sorted((_cx(w), float(w[4])) for w in nums)
    return []


def _marker_speed(page, scale, y: float):
    """m/min where the chart's diamond marker sits on the row at height y (linear between header ticks)."""
    if len(scale) < 2:
        return None
    marks = [d["rect"] for d in page.get_drawings() if 10 < d["rect"].width < 18 and 5 < d["rect"].height < 11
             and abs((d["rect"].y0 + d["rect"].y1) / 2 - y) < 5]
    if not marks:
        return None
    x = (marks[0].x0 + marks[0].x1) / 2
    for (x0, v0), (x1, v1) in zip(scale, scale[1:]):
        if x0 <= x <= x1 or (x < x0 and (x0, v0) == scale[0]) or (x > x1 and (x1, v1) == scale[-1]):
            return v0 + (v1 - v0) * (x - x0) / (x1 - x0)
    return None

def _clean(t: str) -> str:
    return " ".join(t.replace("™", "").replace("®", "").split())


def _body_lines(page: pymupdf.Page):
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]   # drop the chapter tabs
    return [(y, ws) for y, ws in lines if ws]


def _row(grade: str, cell: str, code: str, desc: str, product: str, operation: str, application: str,
         vcs: Tuple[Optional[float], Optional[float], Optional[float]], note: str, source: str, page: int) -> Dict:
    modifiers = {"speed_note": note}
    if "/" in cell:
        modifiers["same_row_as"] = cell
    return {"brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": product, "operation": operation,
            "iso_group": code[0], "material_code": code, "cmc_no": "", "material": f"{code} {desc}".strip(),
            "hardness": "", "hardness_hb": None, "application": application, "feed_type": "fn",
            "values_paired": False, "dc_min_mm": None, "dc_max_mm": None,
            "fn_min_mm_rev": None, "fn_mid_mm_rev": None, "fn_max_mm_rev": None,
            "vc_at_fn_min_m_min": vcs[0], "vc_at_fn_mid_m_min": vcs[1], "vc_at_fn_max_m_min": vcs[2],
            "ap_mm": None, "modifiers": modifiers, "source": source, "page": page}


# ---------------------------------------------------------------------------
# "Starting Conditions" blocks
# ---------------------------------------------------------------------------
def parse_starting_conditions_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = _body_lines(page)
    # running head, e.g. "Kennametal Inserts • Beyond™ Drive™"
    product = _clean(" ".join(w[4] for w in lines[0][1])) if lines and lines[0][0] < 15 else ""
    heads = [i for i, (y, ws) in enumerate(lines) if [w[4] for w in ws][-2:] == ["Starting", "Conditions"]]
    out, warnings = [], []
    for k, hi in enumerate(heads):
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        block = lines[hi + 1:end]
        texts = [w[4] for w in lines[hi][1]]
        desc = " ".join(texts[:texts.index("speed")] if "speed" in texts else texts[:-2])
        mx = [w for y, ws in block for w in ws if w[4] == "m/min" and w[0] > 400]
        if not mx:
            warnings.append(f"{where} ({desc[:40]}): no starting speed column; block skipped")
            continue
        sx = _cx(mx[0])
        graph = _graph_scale(block, sx)
        body = []
        for y, ws in block:
            g = next((w for w in ws if w[0] < 300 and _grades(w[4]) and not KMT_GROUP_LABEL_RE.match(w[4])), None)
            v = [w for w in ws if abs(_cx(w) - sx) < 15 and re.fullmatch(r"\d{2,4}", w[4])]
            if not g or len(v) != 1:
                continue
            s = next((w for w in ws if w[0] > v[0][2] and re.fullmatch(r"\d{2,5}", w[4])), None)
            if s is None or not _sfm_ok(float(v[0][4]), float(s[4])):
                # the bar chart's marker decides which of the two printed numbers is right (checked by hand:
                # B11 P4 KT315 prints 210 m/min / 530 SFM with the marker at ~160 m/min)
                gv = _marker_speed(page, graph, (g[1] + g[3]) / 2)
                m_vc, s_vc = float(v[0][4]), float(s[4]) / 3.28084 if s else None
                near = sorted((abs(c - gv), c) for c in (m_vc, s_vc) if c and gv and abs(c - gv) <= 0.12 * gv)
                pick = near[0][1] if near else None      # the one closer to the marker
                if pick is None:
                    warnings.append(f"{where} ({desc[:40]}) {g[4]}: m/min {v[0][4]} vs SFM {s and s[4]} disagree; skipped")
                    continue
                warnings.append(f"{where} ({desc[:40]}) {g[4]}: m/min {v[0][4]} vs SFM {s[4]} disagree; the chart "
                                f"marker (~{gv:.0f} m/min) agrees with {'m/min' if pick == m_vc else 'SFM'}, used")
                body.append((g[4], round(pick)))
                continue
            body.append((g[4], float(v[0][4])))
        labels = [w[4] for y, ws in block for w in ws if KMT_GROUP_LABEL_RE.match(w[4]) and w[0] < 110]
        if not body:
            continue
        if len(labels) != 1:
            warnings.append(f"{where} ({desc[:40]}): {len(labels)} group labels; block skipped")
            continue
        speeds: Dict[str, set] = {}
        for cell, vc in body:
            for grade in _grades(cell):
                speeds.setdefault(grade, set()).add(vc)
        unclear = sorted(g for g, v in speeds.items() if len(v) > 1)
        if unclear:
            warnings.append(f"{where} ({desc[:40]}): {unclear} listed twice with different speeds; left out")
        for cell, vc in body:
            for grade in _grades(cell):
                if grade in unclear:
                    continue
                for code in labels[0].split("/"):
                    out.append(_row(grade, cell, code, desc, product, "turning, starting conditions",
                                    "GENERAL TURNING", (None, vc, None), START_NOTE, source, page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# "Recommended Starting Speeds [m/min]" tables (grooving and cut-off, threading)
# ---------------------------------------------------------------------------
def _chapter(page: pymupdf.Page) -> str:
    """The chapter name printed vertically in the page-edge tab ("Grooving and Cut-Off")."""
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            x0 = ln["bbox"][0]
            if ln["dir"] == (0.0, -1.0) and (x0 < 30 or x0 > 555):
                t = "".join(s["text"] for s in ln["spans"]).strip()
                if t:
                    return t
    return ""


def _page_label(page: pymupdf.Page) -> str:
    """The printed catalog page number ("C91"), the second text line after the web address."""
    ls = [ln.strip() for ln in page.get_text().split("\n") if ln.strip()]
    return next((ln for ln in ls[:3] if re.fullmatch(r"[A-Z]\d{1,3}", ln)), "")


def parse_starting_speeds_table_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    if "How to Navigate" in page.get_text():
        return [], []        # vol. 2 p1103: a sample table in the catalog guide; the speeds are on X22-X37
    lines = _body_lines(page)
    chapter = _chapter(page)
    if chapter not in CHAPTER_APPLICATION:
        # WIDIA prints the chapter in the running head ("Grooving and Cut-Off • WGC™"), not in a tab
        head = " ".join(w[4] for y, ws in _lines(page) if y < 40 for w in ws)
        chapter = next((c for c in CHAPTER_APPLICATION if c in head), chapter)
    application = CHAPTER_APPLICATION.get(chapter)
    if not application:
        return [], [f"{where}: starting speed table in chapter {chapter!r}, not grooving or threading; skipped"]
    # product: after the "•" in the title, else the running head, else the chapter and catalog page
    title = next((_clean(" ".join(w[4] for w in ws)) for y, ws in lines if y < 40
                  and "Recommended Starting Speeds" in " ".join(w[4] for w in ws)), "")
    head = _clean(" ".join(w[4] for w in lines[0][1])) if lines and lines[0][0] < 15 else ""
    parts = [p.strip() for p in title.split("•") if p.strip() and p.strip() != "Recommended Starting Speeds"]
    product = (parts[0] if parts else head if head and head != "Application Data"
               else f"{chapter}, catalog page {_page_label(page)}")
    gl = [i for i, (y, ws) in enumerate(lines) if len(ws) >= 2 and all(_grades(w[4]) for w in ws)]
    gh = next((w for y, ws in lines for w in ws if w[4] == "Group"), None)
    if not gl or gh is None:
        return [], [f"{where} ({product}): grade line or Group column not found; skipped"]
    out, warnings = [], []
    for t, gi in enumerate(gl):          # a page can hold several tables, each under its own grade line
        end = gl[t + 1] if t + 1 < len(gl) else len(lines)
        r, w = _starting_speeds_table(lines[gi][1], lines[gi + 1:end], gh, product, application, where, source,
                                      page.number + 1)
        out, warnings = out + r, warnings + w
    return out, warnings


def _starting_speeds_table(grade_line, part, gh, product, application, where, source, page_no):
    grades = [(_cx(w), w[4]) for w in grade_line]
    stop = next((y for y, ws in part if ws[0][4] == "NOTE:"), 1e9)
    part = [(y, ws) for y, ws in part if y < stop]
    words = [w for y, ws in part for w in ws]
    rows, letters = [], []
    for y, ws in part:
        for w in ws:
            if w[4] in ("P", "M", "K", "N", "S", "H") and w[0] < gh[0] + 10:
                letters.append((y, w[4]))
        nw = next((w for w in ws if abs(_cx(w) - _cx(gh)) < 25 and GROUP_NUM_RE.match(w[4])), None)
        if not nw:
            continue
        # a row's cells can sit a point or two off its line: take words within 3 pt of the number
        vals = sorted((w for w in words if abs(w[1] - nw[1]) < 3 and w[0] > nw[2] + 4
                       and (re.fullmatch(r"\d{1,4}", w[4]) or w[4] in DASHES)), key=lambda w: w[0])
        lo, hi = GROUP_NUM_RE.match(nw[4]).groups()
        rows.append((y, int(lo), (vals, list(range(int(lo), int(hi or lo) + 1)))))
    if not rows:
        return [], [f"{where} ({product}): no material rows under {[g for _, g in grades]}; skipped"]
    ncol = len(rows[0][2][0])
    if ncol != 3 * len(grades) or any(len(r[2][0]) != ncol for r in rows):
        return [], [f"{where} ({product}): {ncol} speed columns for {len(grades)} grades; skipped"]
    try:
        blocks = _letter_blocks(rows, letters, where, product)
    except ValueError as e:
        return [], [f"{e}; skipped"]
    out, warnings = [], []
    for letter, block in blocks:
        for y, n, (vals, numbers) in block:
            for g, (gx, cell) in enumerate(grades):
                c = vals[3 * g:3 * g + 3]
                if abs(_cx(c[1]) - gx) > 25:
                    warnings.append(f"{where} ({product}): {letter}{n} {cell}: speeds not under the grade; skipped")
                    continue
                if all(v[4] in DASHES for v in c):
                    continue      # grade not recommended for this group
                if any(v[4] in DASHES for v in c):
                    warnings.append(f"{where} ({product}): {letter}{n} {cell}: partly empty; skipped")
                    continue
                vcs = tuple(float(v[4]) for v in c)
                for grade in _grades(cell):
                    for m in numbers:
                        out.append(_row(grade, cell, f"{letter}{m}", "", product, "recommended starting speeds",
                                        application, vcs, TABLE_NOTE, source, page_no))
    return out, warnings


def parse_kennametal_starting(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "Starting Conditions" in t and "m/min" in t:
                r, w = parse_starting_conditions_page(page, source)
            elif "Recommended Starting Speeds" in t and "[m/min]" in t:
                r, w = parse_starting_speeds_table_page(page, source)
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings
