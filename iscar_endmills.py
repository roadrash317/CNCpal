"""Read ISCAR solid carbide end mill cutting data (Milling catalog) without an LLM.

- Transposed tables (one page per ISO class, "P (Steel Materials)"): one block per machining type
  ("ROUGH: AE = 40% - Full Cut , Ap = 2 x DC"); columns are ISCAR group ranges ("1-4", "5"); rows
  are "Vc (IC900/608) (m/min)" and "Fz (Ø6-8) (mm/t)" per cutter diameter band. The grades come from
  the Vc label.
- Per-group tables: a line per group number with a speed range and a feed per tooth.
  - "Average Cutting Data for ECP-H7...": vc range, starting fz and fz range (mm/tooth).
  - "Recommended Cutting Parameters to Start": vc range, fz as a fraction of the diameter
    ("0.005-0.01xD"), kept in modifiers since it isn't a fixed feed.
  These tables print no grade; the tool family is stored as the grade, with a note.

Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from iscar_catalog import split_grades
from iscar_materials import BRAND
from iscar_reaming import _row, expand_groups
from sandvik_catalog import _cx, _lines

RNG_RE = re.compile(r"^(\d*\.?\d+)-(\d*\.?\d+)$")
GROUP_COL_RE = re.compile(r"^\d{1,2}(?:-\d{1,2})?$")
BLOCK_RE = re.compile(r"^(ROUGH|SEMI-FINISH|FINISH|SLOT|HSM|H\.S\.M|PROFIL|TROCHOIDAL)", re.I)


def _rng(t: str) -> Optional[Tuple[float, float]]:
    # misprint '0.1-015' (decimal point dropped: Aluminum Machining p105, Milling p124) -> '0.1-0.15'
    t = re.sub(r"^(\d?\.\d+)-0(\d+)$", r"\1-0.\2", t)
    m = RNG_RE.match(t)
    return (float(m.group(1)), float(m.group(2))) if m else None


# ---------------------------------------------------------------------------
# Transposed tables
# ---------------------------------------------------------------------------
def parse_transposed_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 470]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    blocks = [i for i, (y, ws) in enumerate(lines) if BLOCK_RE.match(ws[0][4]) and ":" in " ".join(w[4] for w in ws)]
    out, warnings = [], []
    for b, bi in enumerate(blocks):
        end = blocks[b + 1] if b + 1 < len(blocks) else len(lines)
        op = re.sub(r"\s+,", ",", " ".join(w[4] for w in lines[bi][1]))
        part = lines[bi + 1:end]
        mg = next((y for y, ws in part if "Material" in [w[4] for w in ws] and "Group" in [w[4] for w in ws]), None)
        gl = next(((y, ws) for y, ws in part if mg is not None and y >= mg - 2
                   and any(w[0] > 110 and GROUP_COL_RE.match(w[4]) for w in ws)), None)
        if gl is None:
            warnings.append(f"{where} ({op[:30]}): no group columns; block skipped")
            continue
        cols = [(_cx(w), w[4]) for w in gl[1] if w[0] > 110 and GROUP_COL_RE.match(w[4])]
        # labels at the left ("Vc (IC900/608) (m/min)", "Fz (Ø6-8) (mm/t)"); a new one starts at Vc / Fz
        labels: List[List] = []
        for y, ws in part:
            if y <= gl[0]:
                continue
            lw = [w for w in ws if w[0] < 110]
            if lw and lw[0][4] in ("Vc", "Fz", "Vc(IC900/608)") or (lw and lw[0][4].startswith(("Vc", "Fz"))):
                labels.append([y, " ".join(w[4] for w in lw)])
            elif lw and labels:
                labels[-1][1] += " " + " ".join(w[4] for w in lw)
        vals = []
        for y, ws in part:
            if y <= gl[0]:
                continue
            rs = [w for w in ws if w[0] > 110 and _rng(w[4])]
            if len(rs) >= max(1, len(cols) // 2):
                vals.append((y, rs))
        grades, vc_row, fz_rows = [], None, []
        for y, rs in vals:
            lab = min(labels, key=lambda l: abs(l[0] - y), default=None)
            if lab is None or abs(lab[0] - y) > 25:
                continue
            text = lab[1]
            cells = {}
            for w in rs:
                k = min(range(len(cols)), key=lambda c: abs(cols[c][0] - _cx(w)))
                if abs(cols[k][0] - _cx(w)) < 25:
                    cells[k] = _rng(w[4])
            if text.startswith("Vc"):
                m = re.search(r"\(([A-Z]{2}\d[^)]*)\)", text)
                grades = split_grades(m.group(1).replace(" ", "")) if m else []
                vc_row = cells
            elif text.startswith("Fz"):
                m = re.search(r"Ø(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)", re.sub(r"\s", "", text))
                if m:
                    fz_rows.append(((float(m.group(1)), float(m.group(2))), cells))
        if not grades or vc_row is None or not fz_rows:
            warnings.append(f"{where} ({op[:30]}): speed, grade or feed rows not found; block skipped")
            continue
        for k, (cx, spec) in enumerate(cols):
            if k not in vc_row:
                continue
            v = vc_row[k]
            for (d0, d1), cells in fz_rows:
                if k not in cells:
                    continue
                f = cells[k]
                for grade in grades:
                    for g in expand_groups(spec):
                        out.append(_row(grade, "Solid carbide endmills (cutting data by material)", op, g, "MILLING", "fz",
                                        (f[0], None, f[1]), (v[0], None, v[1]), (d0, d1),
                                        {"speed_note": "min-max", "same_cell_as": "/".join(grades)}, source,
                                        page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# Per-group tables
# ---------------------------------------------------------------------------
def parse_group_rows_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    words = [w for y, ws in lines for w in ws]
    title = next((" ".join(w[4] for w in ws) for y, ws in lines
                  if re.search(r"Average Cutting Data|Recommended Cutting Parameters to Start", " ".join(w[4] for w in ws))), "")
    no = next((w for w in words if w[4] == "No." or w[4].startswith("No.(")), None)
    if not title or no is None:
        return [], []
    family = re.sub(r"^Table\s*-\s*", "", title).replace("Average Cutting Data for", "").strip(" .") or title
    if "to Start" in title:
        t = page.get_text()
        family = ("Barrel shaped endmills" if re.search(r"Barrel", title + source, re.I)
                  else "MULTI-MASTER profiling" if "PROFILING" in t and "MULTI" in source.upper()
                  else "Solid carbide endmills")
    else:
        family = family.rstrip(".")
    out, warnings = [], []
    for y, ws in lines:
        if y <= no[1] + 4:
            continue
        g = next((w for w in ws if abs(_cx(w) - _cx(no)) < 14 and re.fullmatch(r"\d{1,2}", w[4])), None)
        if g is None:
            continue
        right = [w for w in ws if w[0] > g[2]]
        xd = [w for w in right if w[4].endswith("xD")]
        if xd:            # "to start": vc, fz range xD, fz start xD
            vc = next((_rng(w[4]) for w in right if _rng(w[4]) and float(_rng(w[4])[0]) >= 5), None)
            fr = RNG_RE.match(xd[0][4][:-2]) if len(xd) >= 1 else None
            start = xd[1][4][:-2] if len(xd) >= 2 else None
            if not vc:
                continue
            mods = {"speed_note": "min-max", "grade_note": "the table prints no grade; the tool family is used as the grade",
                    "fz_times_D": [float(fr.group(1)), float(fr.group(2))] if fr else None,
                    "fz_start_times_D": float(start) if start else None,
                    "feed_note": "feed per tooth is given as a fraction of the cutter diameter D"}
            out.append(_row(family, title, "", g[4], "MILLING", "fz", (None, None, None), (vc[0], None, vc[1]),
                            (None, None), mods, source, page.number + 1))
            continue
        rngs = [w for w in right if _rng(w[4])]
        vc = next((w for w in rngs if float(_rng(w[4])[0]) >= 5 and "." not in w[4]), None)
        fz = next((w for w in rngs if w[0] > (vc[2] if vc else 1e9) and "." in w[4]), None)
        start = next((w for w in right if vc and fz and vc[2] < w[0] < fz[0] and re.fullmatch(r"\d?\.\d+", w[4])), None)
        if not vc or not fz:
            continue
        v, f = _rng(vc[4]), _rng(fz[4])
        out.append(_row(family, title, "", g[4], "MILLING", "fz", (f[0], float(start[4]) if start else None, f[1]),
                        (v[0], None, v[1]), (None, None),
                        {"speed_note": "min-max", "feed_note": "fz range with the starting value as fn_mid",
                         "grade_note": "the table prints no grade; the tool family is used as the grade"},
                        source, page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# Solid carbide thread mills: speed and feed per tooth per cutting diameter (2 ... 30 mm)
# ---------------------------------------------------------------------------
def parse_thread_mill_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    words = [w for y, ws in lines for w in ws]
    title = next((" ".join(w[4] for w in ws) for y, ws in lines if "Threading Endmills" in " ".join(w[4] for w in ws)
                  and "Machining Data" in " ".join(w[4] for w in ws)), "")
    no = next((w for w in words if w[4] == "No."), None)
    if not title or no is None:
        return [], []
    # the line of cutting diameters (2 3 4 6 ... 30) under "Cutting Diameter"
    dl = next(((y, ws) for y, ws in lines if sum(1 for w in ws if re.fullmatch(r"\d{1,2}", w[4]) and w[0] > no[2] + 40) >= 6), None)
    if dl is None:
        text = page.get_text()
        if "SFM" in text and "m/min" not in text:
            return [], []     # the inch twin (fractional diameters, in/tooth) of the metric page before it
        return [], [f"{where}: cutting diameter line not found; skipped"]
    diams = [(_cx(w), float(w[4])) for w in dl[1] if re.fullmatch(r"\d{1,2}", w[4]) and w[0] > no[2] + 40]
    m = [x for x in re.findall(r"\(([^)]*)\)", title) if x not in ("Metric", "Imperial")]
    family = (m[0] if m else re.sub(r"^.*Threading Endmills\s*|\s*\((Metric|Imperial)\)", "", title)).strip() \
        or "Solid carbide threading endmills"
    # a grade printed over the speed column ("Cutting Speed (m/min) IC908")
    head_grade = next((w[4] for w in words if dl[0] - 30 < w[1] < dl[0] + 4 and re.fullmatch(r"IC\d{2,4}", w[4])), None)
    out, warnings = [], []
    for y, ws in lines:
        if y <= dl[0] + 2:
            continue
        g = next((w for w in ws if abs(_cx(w) - _cx(no)) < 14 and re.fullmatch(r"\d{1,2}", w[4])), None)
        if g is None:
            continue
        right = [w for w in ws if w[0] > g[2]]
        vc = next((w for w in right if _rng(w[4]) and "." not in w[4]), None)
        if vc is None:
            continue
        v = _rng(vc[4])
        grade = head_grade or family
        mods = {"speed_note": "min-max"} | ({} if head_grade else
                                            {"grade_note": "the table prints no grade; the tool family is used as the grade"})
        n = 0
        for w in right:
            if not re.fullmatch(r"\d?\.\d+", w[4]) or w[0] < vc[2]:
                continue
            cx, d = min(diams, key=lambda t: abs(t[0] - _cx(w)))
            if abs(cx - _cx(w)) > 10:
                continue
            out.append(_row(grade, title, "thread milling", g[4], "MILLING", "fz", (None, float(w[4]), None),
                            (v[0], None, v[1]), (d, d), mods, source, page.number + 1))
            n += 1
        if not n:              # a speed with no feeds printed beside it
            out.append(_row(grade, title, "thread milling", g[4], "MILLING", "fz", (None, None, None),
                            (v[0], None, v[1]), (None, None), mods, source, page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# Barrel endmills: per group range a grade, a speed and fz per tool shape (HCT Taper, HLB Barrel, HLB Lens)
# ---------------------------------------------------------------------------
def parse_barrel_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    words = [w for y, ws in lines for w in ws]
    shapes = [(_cx(w), f"{w[4]} {n[4]}") for w in words if w[4] in ("HCT", "HLB")
              for n in words if abs(n[1] - w[3]) < 6 and abs(_cx(n) - _cx(w)) < 15 and n[4] in ("Taper", "Barrel", "Lens")]
    head_y = max((w[1] for w in words if w[4] in ("Taper", "Barrel", "Lens")), default=None)
    if not shapes or head_y is None:
        return [], []
    fz_shapes = sorted(shapes)[:3]           # the feed columns come first, depth of cut columns after
    grades = [((w[1] + w[3]) / 2, w[4]) for w in words if w[1] > head_y and re.fullmatch(r"IC\d{2,4}", w[4])]
    out, warnings = [], []
    for y, ws in lines:
        if y <= head_y + 4:
            continue
        g = next((w for w in ws if w[0] < 140 and re.fullmatch(r"\d{1,2}(?:-\d{1,2})?", w[4])), None)
        if g is None:
            continue
        cy = (g[1] + g[3]) / 2
        gr = min(grades, key=lambda t: abs(t[0] - cy), default=None)         # merged grade cells are centred
        gw = next((w for w in ws if re.fullmatch(r"IC\d{2,4}", w[4])), None)
        vc = next((w for w in ws if w[0] > (gw[2] if gw else gr[0] if False else 250) and _rng(w[4]) and "." not in w[4]), None)
        if gr is None or abs(gr[0] - cy) > 16 or vc is None:
            warnings.append(f"{where}: groups {g[4]}: grade or speed not found; skipped")
            continue
        v = _rng(vc[4])
        for w in ws:
            if w[0] <= vc[2] or not _rng(w[4]) or "." not in w[4]:
                continue
            cx, shape = min(fz_shapes, key=lambda t: abs(t[0] - _cx(w)))
            if abs(cx - _cx(w)) > 18:
                continue
            f = _rng(w[4])
            for n in expand_groups(g[4]):
                out.append(_row(gr[1], "Barrel shaped endmills", shape, n, "MILLING", "fz", (f[0], None, f[1]),
                                (v[0], None, v[1]), (None, None), {"speed_note": "min-max"}, source, page.number + 1))
    return out, warnings


def parse_iscar_endmills(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "Material Group" in t and re.search(r"\nVc", t) and "Fz" in t and re.search(r"ROUGH|FINISH", t):
                r, w = parse_transposed_page(page, source)
            elif "Threading Endmills" in t and "Cutting Diameter" in t:
                r, w = parse_thread_mill_page(page, source)
            elif "HCT" in t and "HLB" in t and "Barrel" in t and "Cutting" in t:
                r, w = parse_barrel_page(page, source)
            elif re.search(r"Average Cutting Data|Recommended Cutting Parameters to Start", t) \
                    and not re.search(r"Carbide\s+grade|grade\s+Carbide", t):     # Fast Feed tables: iscar_catalog
                r, w = parse_group_rows_page(page, source)
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings
