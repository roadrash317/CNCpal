"""ISCAR tables keyed by a material description instead of a group number (Hole Making catalog).

- Boring guides (ITS BORE / BHR rough boring): per material and hardness ("carbon steel HB<200",
  "stainless steel austenitic", "gray cast iron GG 25-40"), per overhang (2.5 / 4 / 6.3 x D), Vc and f
  for each boring diameter range (18-28, 28-50 ...) split into two sub-columns with their own ap and
  corner radius (RE). "N.R." = not recommended.
- "Machining Conditions for Solid Carbide Reamers": per material and strength band, reaming allowance
  and feed per reamer diameter (up to 10, 10-25, 25-40) and one cutting speed.

The descriptions are mapped to ISCAR groups with BORING_GROUPS / REAMER_GROUPS (a project mapping, as
for the CBN tables; the reamer bands follow ISCAR's own tensile and hardness per group). The printed
material stays in `operation` and modifiers.material_category. Merged cells are read from each
column's rules.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from iscar_holemaking import _cell, _columns
from iscar_reaming import _row
from sandvik_catalog import _cx, _lines

RANGE_RE = re.compile(r"^(\d*\.?\d+)-(\d*\.?\d+)$")

BORING_GROUPS: List[Tuple[str, List[str]]] = [
    (r"carbon steel.*HB\s*<\s*200", ["1", "2"]),
    (r"carbon steel.*HB\s*>\s*200", ["3", "4", "5"]),
    (r"stainless.*austenitic", ["14"]),
    (r"stainless.*(ferritic|martensitic)", ["12", "13"]),
    (r"GG\s*10-25", ["15"]),
    (r"GG\s*25-40", ["16"]),
    (r"GGG|spheroidal", ["17", "18"]),
    (r"gray cast iron|grey cast iron", ["15", "16"]),
    (r"alumin.*>\s*12", ["25"]),
    (r"alumin", ["21", "22", "23", "24"]),
]
# (material, strength band) -> groups. Steel bands follow ISCAR's tensile strength per group
# (1: 420, 2: 650, 3: 850, 4: 750, 5: 1000, 6: 600, 7: 930, 8: 1000, 9: 1200, 10: 680, 11: 1100 N/mm2).
REAMER_GROUPS: List[Tuple[str, List[str]]] = [
    (r"^Cast Steel 400-500", ["1"]),
    (r"^Cast Steel 500-700", ["2", "6", "10"]),
    (r"^Steel up to 1000", ["1", "2", "3", "4", "5", "6", "7", "8", "10"]),
    (r"^Steel 1000-1400", ["9", "11"]),
    (r"Titanium", ["36", "37"]),
    (r"Grey Cast Iron up to 220", ["15"]),
    (r"Grey Cast Iron over 220", ["16"]),
    (r"Spheroidal|Malleable", ["17", "18", "19", "20"]),
    (r"^Copper", ["28"]),
    (r"Brass|Bronze", ["26", "27"]),
    (r"Thermoset|Polymer", ["29"]),
]


def _groups(table, text: str) -> Optional[List[str]]:
    for pat, groups in table:
        if re.search(pat, text, re.I):
            return groups
    return None


def _col_at(cols, x: float, y: float):
    """The column at x whose rules enclose height y (tables on one page may draw columns at slightly
    different x)."""
    cands = [c for c in cols if c[0] - 2 <= x <= c[1] + 2 and any(r < y for r in c[2]) and any(r > y for r in c[2])]
    return min(cands, key=lambda c: (c[1] - c[0]), default=None)


def _rng(t: str) -> Optional[Tuple[float, float]]:
    m = RANGE_RE.match(t.replace(" ", ""))
    return (float(m.group(1)), float(m.group(2))) if m else None


# ---------------------------------------------------------------------------
# Boring guides
# ---------------------------------------------------------------------------
def parse_boring_guide_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 570]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    words = [w for y, ws in lines for w in ws]
    title = next((" ".join(w[4] for w in ws) for y, ws in lines if 60 < y < 80), "")
    family = re.sub(r"\s*Cutting Data$", "", title).strip()
    if family.startswith("User Guide"):
        family = "ITS BORE boring heads (user guide)"
    cols = _columns(page, 0)
    heads = [y for y, ws in lines if [w[4] for w in ws].count("Boring") >= 2]
    out, warnings = [], []
    for k, hy in enumerate(heads):
        end = heads[k + 1] if k + 1 < len(heads) else 1e9
        part = [(y, ws) for y, ws in lines if hy < y < end]
        rl = next(((y, ws) for y, ws in part if sum(1 for w in ws if _rng(w[4]) and "." not in w[4]) >= 2), None)
        if rl is None:
            continue
        ranges = [(_cx(w), _rng(w[4])) for w in rl[1] if _rng(w[4]) and "." not in w[4]]
        apl = next(((y, ws) for y, ws in part if y > rl[0] and sum(1 for w in ws if _rng(w[4]) and "." in w[4]) >= 4), None)
        if apl is None:
            warnings.append(f"{where}: ap line not found; table skipped")
            continue
        subs = [(_cx(w), w[4]) for w in apl[1] if _rng(w[4]) or re.fullmatch(r"\d*\.?\d+", w[4])]
        subs = [s for s in subs if s[0] > ranges[0][0] - 60]
        rel = next(((y, ws) for y, ws in part if 0 < y - apl[0] < 16), None)
        re_vals = {}
        if rel:
            for w in rel[1]:
                if re.fullmatch(r"(R=)?\d*\.?\d+(-\d*\.?\d+)?", w[4]):
                    k2 = min(range(len(subs)), key=lambda i: abs(subs[i][0] - _cx(w)))
                    re_vals[k2] = w[4].replace("R=", "")
        mh = next((w for y, ws in part for w in ws if w[4] == "Material"), None)
        hh = next((w for y, ws in part for w in ws if w[4] == "HB"), None)
        oh_h = next((w for y, ws in part for w in ws if w[4].startswith("LDRED")), None)
        vc_lines = [(y, ws) for y, ws in part if any(w[4].startswith("V") for w in ws if 200 < w[0] < 260)
                    and any(_rng(w[4]) or w[4].startswith("N.R") for w in ws if w[0] > 260)]
        for y, ws in vc_lines:
            fl = next(((y2, ws2) for y2, ws2 in part if 0 < y2 - y < 16 and any(w[4] == "f" for w in ws2)), None)
            if fl is None:
                continue
            cy = (ws[0][1] + ws[0][3]) / 2
            mat_col = _col_at(cols, _cx(mh), cy) if mh else None
            hb_col = _col_at(cols, _cx(hh), cy) if hh else None
            oh_col = _col_at(cols, _cx(oh_h), cy) if oh_h else None
            mat = " ".join(x for x in (_cell(words, mat_col, cy) if mat_col else "",
                                       _cell(words, hb_col, cy) if hb_col else "") if x)
            oh = next((w[4] for w in ws if oh_col and oh_col[0] <= _cx(w) <= oh_col[1] and re.fullmatch(r"\d+(\.\d+)?", w[4])), "")
            groups = _groups(BORING_GROUPS, mat)
            if not groups:
                warnings.append(f"{where}: material {mat[:30]!r} has no ISCAR group in the mapping; skipped")
                continue
            vals = {min(range(len(subs)), key=lambda i: abs(subs[i][0] - _cx(w))): w[4] for w in ws if w[0] > 260}
            feeds = {min(range(len(subs)), key=lambda i: abs(subs[i][0] - _cx(w))): w[4] for w in fl[1] if w[0] > 260}
            for i, (sx, ap) in enumerate(subs):
                v, f = _rng(vals.get(i, "")), _rng(feeds.get(i, ""))
                if not v or not f:
                    continue
                fix = {}
                if f[0] > f[1] and f[0] / 10 < f[1]:     # dropped zero: '0.8-0.18' (BHR p531) -> 0.08-0.18
                    fix = {"misprint": f"feed printed {feeds[i]}; min read as {round(f[0] / 10, 3)}"}
                    f = (round(f[0] / 10, 3), f[1])
                elif f[0] == 0.01 and f[1] >= 0.25:     # extra zero: '0.01-0.25' (BHR p531, HB>200) -> 0.1-0.25
                    fix = {"misprint": f"feed printed {feeds[i]}; min read as 0.1 (checked against the page)"}
                    f = (0.1, f[1])
                d0, d1 = min(ranges, key=lambda r: abs(r[0] - sx))[1]
                op = f"{mat}, overhang {oh} x D, ap {ap} mm" + (f", RE {re_vals[i]}" if i in re_vals else "")
                for g in groups:
                    out.append(_row(family, family, op, g, "BORING", "fn", (f[0], None, f[1]), (v[0], None, v[1]),
                                    (d0, d1), {"material_category": mat, "overhang_xD": oh, "ap_mm": ap,
                                               "corner_radius": re_vals.get(i), "speed_note": "min-max",
                                               "grade_note": "the table prints no grade; the tool family is used as the grade",
                                               "group_note": "ISCAR prints a material description, mapped to ISCAR groups (project mapping)"} | fix,
                                    source, page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# Machining Conditions for Solid Carbide Reamers
# ---------------------------------------------------------------------------
def parse_reamer_guide_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 25 < w[0] < 570]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    words = [w for y, ws in lines for w in ws]
    # the header runs over two lines ("... Feed Speed" / "Material ... mm/rev m/min")
    fw = next((w for w in words if w[4] == "Feed"), None)
    mw = next((w for w in words if w[4] == "Material"), None)
    if fw is None or mw is None:
        return [], []
    hdr = (max(fw[1], mw[1]), [fw, mw])
    cols = _columns(page, hdr[0])
    x = {"Feed": _cx(fw), "Material": _cx(mw)}
    col_at = lambda cx: next((c for c in cols if c[0] - 2 <= cx <= c[1] + 2 and c[1] - c[0] < 200), None)
    feed_x = x["Feed"]
    family = "Solid carbide reamers"
    out, warnings = [], []
    for y, ws in lines:
        if y <= hdr[0] + 8:
            continue
        dia = " ".join(w[4] for w in ws if 300 < _cx(w) < 365)
        m = re.fullmatch(r"(?:up to\s*(\d+)|(\d+)-(\d+))", dia)
        feed = next((w for w in ws if abs(_cx(w) - feed_x) < 20 and _rng(w[4])), None)
        if not m or feed is None:
            continue
        d0, d1 = (None, float(m.group(1))) if m.group(1) else (float(m.group(2)), float(m.group(3)))
        cy = (ws[0][1] + ws[0][3]) / 2
        mat_col = _col_at(cols, x["Material"], cy)
        str_col = next((c for c in cols if mat_col and abs(c[0] - mat_col[1]) < 2 and any(r < cy for r in c[2])
                        and any(r > cy for r in c[2])), None)
        speed_col = next((c for c in cols if c[0] > feed_x + 10 and any(r < cy for r in c[2]) and any(r > cy for r in c[2])), None)
        mat = " ".join(x for x in (_cell(words, mat_col, cy) if mat_col else "",
                                   _cell(words, str_col, cy) if str_col else "") if x)
        speed = _cell(words, speed_col, cy) if speed_col else ""
        v = _rng(speed)
        groups = _groups(REAMER_GROUPS, mat)
        sets = [(groups, v, {})]
        si = re.fullmatch(r"Si<7%\s*(\d+-\d+)\s*Si<7%\s*(\d+-\d+)", speed)
        if re.match(r"Aluminum Alloy", mat) and si:
            # two speeds, both labelled Si<7% (p416): one label is a misprint for Si>7%. High-silicon
            # aluminium is the abrasive one, run slower: the lower speed goes to ISCAR's aged and
            # high-silicon cast groups, the higher one to wrought and low-silicon cast (all over 80 HB)
            lo, hi = sorted((_rng(si.group(1)), _rng(si.group(2))))
            note = {"misprint": f"speed printed {speed!r}: both labelled Si<7%; the lower speed read as Si>7%"}
            sets = [(["22", "23"], hi, note | {"silicon": "Si<7%"}), (["24", "25"], lo, note | {"silicon": "Si>7%"})]
            groups, v = ["22"], hi
        if not groups or not v:
            warnings.append(f"{where}: {mat[:30]!r} speed {speed!r}: no ISCAR group in the mapping or no single speed; skipped")
            continue
        allowance = next((w[4] for w in ws if 365 < _cx(w) < feed[0] and _rng(w[4]) and "." in w[4]), None)
        f = _rng(feed[4])
        for groups, v, extra in sets:
            for g in groups:
                out.append(_row(family, "Machining Conditions for Solid Carbide Reamers", mat, g, "REAMING", "fn",
                                (f[0], None, f[1]), (v[0], None, v[1]), (d0, d1),
                                {"material_category": mat, "reaming_allowance_mm": allowance, "speed_note": "min-max",
                                 "grade_note": "the table prints no grade; the tool family is used as the grade",
                                 "group_note": "ISCAR prints a material and strength band, mapped to ISCAR groups (project mapping)"}
                                | extra, source, page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# Multi-function tools (XCMT-MF inserts, PICCO-MF): one grade named in the speed header
# ("Cutting speed: Vc (m/min) for IC908"), a drilling and a turning speed per material, then
# ap and feed per insert size (or tool diameter) and machining type
# ---------------------------------------------------------------------------
MF_TYPES = ("External Turning", "Face Turning", "Drilling")
MF_VAL_RE = re.compile(r"^(\d*\.?\d+)\s*\((\d*\.?\d+)\s*-\s*(\d*\.?\d+)\)$")


def parse_multifunction_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [ln.strip() for ln in page.get_text().split("\n") if ln.strip()]
    hdr = next((i for i, ln in enumerate(lines) if re.match(r"Cutting speed:\s*Vc\s*\(m/min\)\s*for\s+(IC\w+)", ln, re.I)), None)
    if hdr is None or lines[hdr + 1:hdr + 3] != ["Drilling", "Turning & Boring"]:
        return [], []
    grade = re.search(r"for\s+(IC\w+)", lines[hdr]).group(1)
    title = next((ln for ln in lines if re.search(r"Recommended Cutting Conditions", ln)), "")
    family = re.sub(r"^Recommended Cutting Conditions for\s+|\s+Recommended Cutting Conditions$", "", title).strip() or grade
    # speed rows: material, VDI groups ("8, 9" / "15,16" / "21-24"), hardness, drilling speed, turning speed
    speeds: Dict[str, Tuple[str, Tuple[float, float], Tuple[float, float]]] = {}
    i = hdr + 3
    while i + 4 < len(lines) and not re.match(r"(Recommended Cutting Conditions|Feed \(f\))", lines[i]):
        mat, grp, _hb, vd, vt = lines[i:i + 5]
        d, t = _rng(vd), _rng(vt)
        m = re.fullmatch(r"(\d+)\s*-\s*(\d+)", grp)
        groups = ([str(n) for n in range(int(m.group(1)), int(m.group(2)) + 1)] if m
                  else re.findall(r"\d+", grp))
        if not d or not t or not groups:
            warnings_ = f"{where}: speed row {mat!r} not understood; table skipped"
            return [], [warnings_]
        for g in groups:
            speeds[g] = (mat, d, t)
        i += 5
    # feed tables: a size line (insert "XCMT 040104" or tool diameter "3-4"), then (type, ap, f) triples
    out: List[Dict] = []
    variant, size = "", None
    while i < len(lines):
        ln = lines[i]
        m = re.match(r"Feed \(f\) and Depth of Cut \(ap\)\s*(.*)$", ln)
        if m:
            variant = m.group(1).strip()
        elif ln in MF_TYPES and i + 2 < len(lines) and size is not None:
            ap, f = lines[i + 1], MF_VAL_RE.match(lines[i + 2].replace(" ", ""))
            if f:
                a = MF_VAL_RE.match(ap.replace(" ", ""))
                vi = 1 if ln == "Drilling" else 2
                op = f"{ln}" + (f", {variant} tool" if variant else "")
                dc = (float(size[0]), float(size[1])) if size[0] else (None, None)
                for g, sp in speeds.items():
                    row = _row(grade, family, op, g, "DRILLING" if ln == "Drilling" else "GENERAL TURNING", "fn",
                               (float(f.group(2)), float(f.group(1)), float(f.group(3))),
                               (sp[vi][0], None, sp[vi][1]), dc,
                               {"material_category": sp[0], "speed_note": "min-max",
                                "speed_column": "Drilling" if ln == "Drilling" else "Turning & Boring",
                                "ap_range_mm": ap if a else None}, source, page.number + 1)
                    row["catalog_number"] = size[2]
                    row["ap_mm"] = float(a.group(1)) if a else None
                    out.append(row)
                i += 3
                continue
        elif re.fullmatch(r"XCMT\s+[\w.]+", ln):
            size = (None, None, ln.replace("  ", " "))
        elif re.fullmatch(r"(\d+)-(\d+)", ln) and i + 1 < len(lines) and lines[i + 1] in MF_TYPES:
            a, b = ln.split("-")
            size = (a, b, "")
        i += 1
    return out, []


def parse_iscar_guides(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "Boring Range" in t and "Overhang" in t and "Workpiece" in t:
                r, w = parse_boring_guide_page(page, source)
            elif "Reaming Allowance" in t and "Reamer Diameter" in t and "Cutting" in t:
                r, w = parse_reamer_guide_page(page, source)
            elif re.search(r"Cutting speed:\s*Vc\s*\(m/min\)\s*for\s+IC", t, re.I):
                r, w = parse_multifunction_page(page, source)
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings
