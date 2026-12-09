"""Read Seco Tools holemaking cutting data (drilling, boring, reaming catalog) without an LLM.

Three layouts:
  * drill feed tables ("<series> - ∅ 3-20 mm"): one row per SMG with a feed per drill diameter (mm/rev,
    inch/rev on the line below) and one cutting speed (m/min, SFM below). Some tables add an ISO letter,
    a geometry (FB) or an insert geometry + grade (Perfomax: P1 DP2000).
  * speed-by-grade tables (Perfomax "Cutting speed"): SMG rows x grade columns, m/min line above the SMG
    label and SFM below, as in Seco's turning tables.
  * boring speed ranges ("Recommended cutting speeds for boring ... - metric"): SMG rows x insert-grade
    columns of "min-max" m/min ranges; the following "- Inch" page repeats them in SFM, used as a check.
Every m/min value must agree with its SFM twin, or the row is skipped. Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import Word, _cx, _lines
from seco_catalog import BRAND, SFM_TOL, num

SMG_RE = re.compile(r"^(?:[PMKNSHO]|PM)\d{1,2}$")
MM_RE = re.compile(r"^\d,\d+$")           # metric feeds use a decimal comma
IN_RE = re.compile(r"^\d?\.\d+$")         # inch feeds use a point
INT_RE = re.compile(r"^\d{1,4}$")
GRADE_RE = re.compile(r"^(?:[A-Z]{1,4}\d{2,4}[A-Z]?|T\d{3}[A-Z])$")   # TP1501, CBN200, PCD20, T250D
SERIES_RE = re.compile(r"^SD[\w\-,]+$")
RANGE_RE = re.compile(r"^(\d{2,4})-(\d{2,4})$")
DASHES = ("—", "–", "-")


def _sfm_ok(m: float, s: float) -> bool:
    return abs(m * 3.28084 - s) <= max(SFM_TOL * s, 20)


def _diameter(t: str) -> Optional[Tuple[float, float]]:
    m = re.match(r"^(\d+[.,]\d+)(?:-(\d+[.,]\d+))?$", t)
    if not m:
        return None
    a = num(m.group(1))
    return a, num(m.group(2)) if m.group(2) else a


def _diameter_columns(ws: List[Word]) -> List[Tuple[float, float, float]]:
    """'Ø 3,00 Ø 4,00' or 'Ø9.00-11,99 Ø12,00-14.99' -> [(x centre, dmin, dmax)]."""
    cols = []
    for i, w in enumerate(ws):
        if not w[4].startswith("Ø"):
            continue
        t, ref = (w[4][1:], w) if len(w[4]) > 1 else ((ws[i + 1][4], ws[i + 1]) if i + 1 < len(ws) else ("", w))
        d = _diameter(t)
        if d:
            cols.append(((w[0] + ref[2]) / 2, d[0], d[1]))
    return cols


def _title(lines) -> str:
    for y, ws in lines[:3]:
        t = " ".join(w[4] for w in ws)
        for app in ("Drilling", "Reaming", "Boring"):
            if t.startswith(app + " - ") or t.startswith(app + " – "):
                return t[len(app) + 3:].strip()
    return ""


def _row(series: str, grade: str, family: str, operation: str, smg: str, application: str,
         dc: Tuple[Optional[float], Optional[float]], fn: Optional[float], vcs: Tuple, modifiers: Dict,
         source: str, page: int) -> Dict:
    lo, mid, hi = vcs
    return {"brand": BRAND, "grade": grade, "catalog_number": series, "tool_family": family, "operation": operation,
            "iso_group": smg[0], "material_code": smg, "cmc_no": "", "material": f"SMG {smg}", "hardness": "",
            "hardness_hb": None, "application": application, "feed_type": "fn", "values_paired": False,
            "dc_min_mm": dc[0], "dc_max_mm": dc[1], "fn_min_mm_rev": None, "fn_mid_mm_rev": fn, "fn_max_mm_rev": None,
            "vc_at_fn_min_m_min": lo, "vc_at_fn_mid_m_min": mid, "vc_at_fn_max_m_min": hi, "ap_mm": None,
            "modifiers": modifiers | {"speed_note": "Seco start values for the SMG"}, "source": source, "page": page}


def parse_drill_feed_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    where = f"page {page.number + 1}"
    family = _title(lines)
    head = next(((y, ws) for y, ws in lines[:6] if SERIES_RE.match(ws[0][4]) and "∅" in [w[4] for w in ws]), None)
    hdr = next(((k, ws) for k, (y, ws) in enumerate(lines) if "vc" in [w[4] for w in ws] and "f" in [w[4] for w in ws]), None)
    if not head or not hdr:
        return [], []
    series = " ".join(w[4] for w in head[1]).split(" - ")[0].split(" ∅")[0].strip().replace(" -", "-")
    vc_x = _cx(next(w for w in hdr[1] if w[4] == "vc"))
    k0 = hdr[0]
    dline = next((k for k in range(k0, min(k0 + 4, len(lines))) if len(_diameter_columns(lines[k][1])) >= 1), None)
    if dline is None:
        return [], [f"{where}: {series} - diameter columns not found; skipped"]
    cols = _diameter_columns(lines[dline][1])
    out: List[Dict] = []
    warnings: List[str] = []
    body = lines[dline + 2:]
    for k, (y, ws) in enumerate(body):
        if not (SMG_RE.match(ws[0][4]) and ws[0][0] < 70):
            continue
        smg = ws[0][4]
        left = cols[0][0] - 25           # anything left of the first diameter column is a label (P, FB, 85 DP2501)
        labels = [w for w in ws[1:] if _cx(w) < left]
        grade = next((w[4] for w in labels if GRADE_RE.match(w[4])), "")
        geometry = " ".join(w[4] for w in labels if not GRADE_RE.match(w[4]))   # e.g. "P", "M" (variant), "FB", "P1"
        nums = [w for w in ws[1:] if _cx(w) >= left and (MM_RE.match(w[4]) or INT_RE.match(w[4]) or w[4] in DASHES)]
        vc_w = [w for w in nums if abs(_cx(w) - vc_x) < 20 and INT_RE.match(w[4])]
        feeds = [w for w in nums if w not in vc_w]
        nxt = body[k + 1][1] if k + 1 < len(body) else []
        # a metric feed printed with a point ("0.070", SD205A-MS S13 p158): metric when the inch value
        # under it converts to the same feed (0.0028 in = 0.071 mm)
        for w in ws[1:]:
            if _cx(w) >= left and re.fullmatch(r"0\.\d{2,3}", w[4]) and abs(_cx(w) - vc_x) >= 20:
                under = [v for v in nxt if IN_RE.match(v[4]) and abs(_cx(v) - _cx(w)) < 10]
                if len(under) == 1 and abs(float(under[0][4]) * 25.4 / float(w[4]) - 1) < 0.08:
                    feeds.append(tuple(w[:4]) + (w[4].replace(".", ","),) + tuple(w[5:]))
        feeds.sort(key=lambda w: w[0])
        sfm_w = [w for w in nxt if abs(_cx(w) - vc_x) < 20 and INT_RE.match(w[4])]
        if len(vc_w) != 1 or len(sfm_w) != 1:
            warnings.append(f"{where}: {series} {smg}: speed / SFM not found; row skipped")
            continue
        vc, sfm = num(vc_w[0][4]), num(sfm_w[0][4])
        if not _sfm_ok(vc, sfm):
            warnings.append(f"{where}: {series} {smg}: {vc:g} m/min vs {sfm:g} sfm disagree; row skipped")
            continue
        placed = {}
        for w in feeds:
            c = min(cols, key=lambda c: abs(c[0] - _cx(w)))
            if abs(c[0] - _cx(w)) > 22 or c in placed:
                placed = None
                break
            placed[c] = w
        inch = [w for w in nxt if IN_RE.match(w[4]) and _cx(w) >= left]
        if placed is None or len(inch) != len([w for w in placed.values() if w[4] not in DASHES]):
            warnings.append(f"{where}: {series} {smg}: feeds don't line up with diameters / inch line; row skipped")
            continue
        for c, w in placed.items():
            if w[4] in DASHES:
                continue
            ii = min(inch, key=lambda v: abs(_cx(v) - _cx(w)))
            if abs(num(w[4]) / 25.4 - float(ii[4])) > max(0.12 * float(ii[4]), 0.0006):
                warnings.append(f"{where}: {series} {smg} Ø{c[1]:g}: {w[4]} mm/rev vs {ii[4]} inch/rev disagree; skipped")
                continue
            mods = {"geometry": geometry} if geometry else {}
            if not grade:
                mods["grade_note"] = "Seco prints no separate grade for this drill series; the series is used as the grade"
            out.append(_row(series, grade or series.split(",")[0].split(" & ")[0], family,
                            "drilling, feed per diameter" + (f", {geometry}" if geometry else ""),
                            smg, "DRILLING", (c[1], c[2]), num(w[4]), (None, vc, None), mods, source, page.number + 1))
    return out, warnings


def _header_columns(hdr_lines) -> List[Tuple[float, str]]:
    """Grade names, possibly over two or three lines, clustered by x into columns."""
    ws = sorted([w for ws in hdr_lines for w in ws], key=lambda w: w[0])
    cols: List[List[Word]] = []
    for w in ws:
        if cols and w[0] - max(v[2] for v in cols[-1]) < 6:
            cols[-1].append(w)
        else:
            cols.append([w])
    return [(_cx_group(c), " ".join(v[4] for v in sorted(c, key=lambda v: (round(v[1]), v[0])))) for c in cols]


def _cx_group(ws: List[Word]) -> float:
    return (min(w[0] for w in ws) + max(w[2] for w in ws)) / 2


def _grade_table(lines) -> Optional[Tuple[List[Tuple[float, str]], List[Tuple[float, List[Word]]]]]:
    k = next((i for i, (y, ws) in enumerate(lines) if ws[0][4] == "SMG" and len(ws) == 1), None)
    if k is None:
        return None
    first = next((i for i in range(k + 1, len(lines)) if SMG_RE.match(lines[i][1][0][4])), None)
    if first is None:
        return None
    hdr = [[w for w in ws if w[0] > 70 and w[4] not in ("vc", "(m/min)", "(sf/min)")] for y, ws in lines[k + 1:first]]
    return _header_columns([h for h in hdr if h]), lines[first:]


def parse_boring_speed_pages(metric: pymupdf.Page, inch: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {metric.number + 1}"
    lm = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(metric)]
    li = [(y, [w for w in ws if 30 < w[0] < 570]) for y, ws in _lines(inch)]
    tm, ti = _grade_table([(y, ws) for y, ws in lm if ws]), _grade_table([(y, ws) for y, ws in li if ws])
    if not tm or not ti:
        return [], [f"{where}: boring speed table not found; skipped"]
    cols, body = tm
    icols, ibody = ti
    if [g for _, g in cols] != [g for _, g in icols]:
        return [], [f"{where}: metric and inch pages have different grade columns; skipped"]
    shift = icols[0][0] - cols[0][0]
    # header text that isn't a grade name: bare numbers whose suffix isn't in the text ("26" for 26G6),
    # two grades sharing a column ("KX & HX") or a tool ("Axiabore")
    names = {x: g.split("/")[0].strip() for x, g in cols}
    # these load under the label printed (approved), with a note saying what the label is
    warnings_hdr = []
    inch_rows = {ws[0][4]: ws for y, ws in ibody if SMG_RE.match(ws[0][4])}
    out, warnings = [], warnings_hdr
    for y, ws in body:
        if not SMG_RE.match(ws[0][4]):
            continue
        smg = ws[0][4]
        iws = inch_rows.get(smg)
        if not iws:
            warnings.append(f"{where}: {smg} missing on the inch page; row skipped")
            continue
        cells = {}
        for w in ws[1:]:
            m = RANGE_RE.match(w[4])
            if not m:
                continue
            x, g = min(cols, key=lambda c: abs(c[0] - _cx(w)))
            iw = [v for v in iws[1:] if RANGE_RE.match(v[4]) and abs(_cx(v) - shift - x) < 22]
            if abs(x - _cx(w)) > 22 or len(iw) != 1:
                cells = None
                break
            im = RANGE_RE.match(iw[0][4])
            lo, hi, slo, shi = map(float, m.groups() + im.groups())
            if not (_sfm_ok(lo, slo) and _sfm_ok(hi, shi)):
                warnings.append(f"{where}: {smg} {g}: {w[4]} m/min vs {iw[0][4]} sfm disagree; cell skipped")
                continue
            cells[g] = (lo, hi)
        if cells is None:
            warnings.append(f"{where}: {smg}: a speed is outside its grade column; row skipped")
            continue
        for g, (lo, hi) in cells.items():
            label = names[next(x for x, gg in cols if gg == g)]
            if GRADE_RE.match(label):
                grades, mod = [label], {}
            elif "&" in label:      # "KX & HX": two grades sharing the column
                grades = [p.strip() for p in label.split("&")]
                mod = {"catalog_note": f"column headed '{label}' in the catalog: both grades share these speeds"}
            elif label.isdigit():   # "26", "03": the grade's full name isn't printed
                grades = [label]
                mod = {"catalog_note": f"column headed only '{label}' in the catalog; the full grade name isn't printed"}
            else:                   # "Axiabore": a tool named in place of a grade
                grades = [label]
                mod = {"catalog_note": f"column headed '{label}' (a tool, not a grade) in the catalog"}
            for grade in grades:
                out.append(_row("", grade, "Boring", "recommended speed range by insert grade", smg, "BORING",
                                (None, None), None, (lo, None, hi), dict(mod), source, metric.number + 1))
    return out, warnings


def parse_speed_by_grade_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """Perfomax 'Cutting speed' page: m/min line above each SMG label, SFM line below."""
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    where = f"page {page.number + 1}"
    head = next((ws for y, ws in lines[:6] if SERIES_RE.match(ws[0][4])), None)
    gl = next(((k, ws) for k, (y, ws) in enumerate(lines) if len(ws) >= 2 and all(GRADE_RE.match(w[4]) for w in ws)), None)
    if not head or not gl:
        return [], []
    series = " ".join(w[4] for w in head).split(" Cutting")[0].strip()
    grades = [(_cx(w), w[4]) for w in gl[1]]
    body = lines[gl[0] + 1:]
    is_num = lambda ws: [w for w in ws if INT_RE.match(w[4]) or w[4] in DASHES]
    numeric = [(y, is_num(ws)) for y, ws in body if len(is_num(ws)) == len(grades) and len(is_num(ws)) == len(ws)]
    out, warnings = [], []
    for y, ws in body:
        if not (len(ws) == 1 and SMG_RE.match(ws[0][4])):
            continue
        smg = ws[0][4]
        above = [n for yy, n in numeric if y - 9 < yy < y]
        below = [n for yy, n in numeric if y < yy < y + 9]
        if len(above) != 1 or len(below) != 1:
            warnings.append(f"{where}: {series} {smg}: m/min / SFM lines not found; row skipped")
            continue
        for (gx, g), m, s in zip(grades, above[0], below[0]):
            if abs(_cx(m) - gx) > 20 or (m[4] in DASHES) != (s[4] in DASHES):
                warnings.append(f"{where}: {series} {smg}: speeds don't line up with grades; row skipped")
                break
        else:
            for (gx, g), m, s in zip(grades, above[0], below[0]):
                if m[4] in DASHES:
                    continue
                if not _sfm_ok(num(m[4]), num(s[4])):
                    warnings.append(f"{where}: {series} {smg} {g}: {m[4]} m/min vs {s[4]} sfm disagree; skipped")
                    continue
                out.append(_row(series, g, _title(lines), "drilling, cutting speed by grade", smg, "DRILLING",
                                (None, None), None, (None, num(m[4]), None), {}, source, page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# Reaming: "Cutting data - <reamer> - metric". Each SMG row holds ap ranges and feed ranges (per number
# of teeth z or per diameter) and, under each grade, a speed with its range ("10 (8-15)" or "-").
# Cells may be split over two or three lines ("0,08" over "-0,15"), so cells are rebuilt from words
# whose x extents overlap within the row's band of lines.
# ---------------------------------------------------------------------------
# the inch twin (p428) of the Pxx-EN1/EN2-06 table prints its K6 / K7 rows shifted a column and leaves CP15
# empty; the metric page agrees with the rows around it, so its value is used (approved)
TRUST_METRIC = {(427, "K6", "CP15"), (427, "K7", "CP15")}
FRANGE_RE = re.compile(r"^(\d*[.,]\d+)-(\d*[.,]\d+|\d+)$")   # inch pages drop the leading 0 (".004-.006"); Nanojet prints "0,5-1"
VC_RE = re.compile(r"^(\d{1,4})(?:\((\d{1,4})-(\d{1,4})\))?$")


def _cells(words: List[Word], slack: float = 1.5) -> List[Tuple[float, float, str]]:
    """Merge words whose x extents overlap into cells: [(x0, x1, text)], text joined in reading order."""
    groups: List[List[Word]] = []
    for w in sorted(words, key=lambda w: w[0]):
        last = max(groups[-1], key=lambda v: v[2]) if groups else None
        # overlapping extents (stacked lines), or a "(range)" right after its number on the same line
        if last and (w[0] <= last[2] + slack or (w[4].startswith("(") and abs(w[1] - last[1]) < 2 and w[0] <= last[2] + 4)):
            groups[-1].append(w)
        else:
            groups.append([w])
    return [(min(v[0] for v in g), max(v[2] for v in g), "".join(v[4] for v in sorted(g, key=lambda v: (round(v[1]), v[0]))))
            for g in groups]


SUBTITLE_RE = re.compile(r"^Cutting data [-–] .*\b(metric|inch)$")


def _sections(page: pymupdf.Page) -> Dict[str, List]:
    """A page can hold a metric table and its inch twin, each under a 'Cutting data - ... metric/inch' line."""
    lines = [(y, [w for w in ws if 30 < w[0] < 565 and w[4] not in ("Introduction", "Drilling", "Reaming", "Boring", "Annex")])
             for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    marks = [(i, SUBTITLE_RE.match(" ".join(w[4] for w in ws)).group(1)) for i, (y, ws) in enumerate(lines)
             if SUBTITLE_RE.match(" ".join(w[4] for w in ws))]
    return {unit: lines[i:(marks[j + 1][0] if j + 1 < len(marks) else len(lines))] for j, (i, unit) in enumerate(marks)}


def _reaming_table(page: pymupdf.Page, unit: str = "metric"):
    lines = _sections(page).get(unit)
    if not lines:
        return None
    hdr = next(((k, ws) for k, (y, ws) in enumerate(lines) if "vc" in [w[4] for w in ws]), None)
    if not hdr:
        return None
    lab = {w[4]: _cx(w) for w in hdr[1] if w[4] in ("ap", "f", "vc")}
    k = next((i for i in range(hdr[0], len(lines)) if any(w[4] == "SMG" for w in lines[i][1])), hdr[0])
    for w in lines[k][1]:
        if w[4] in ("ap", "f"):
            lab[w[4]] = _cx(w) if w[4] == "f" else (w[0] + 18)
    grade_line = max(lines[hdr[0]:hdr[0] + 6], key=lambda l: sum(bool(GRADE_RE.match(w[4])) for w in l[1]))
    gws = [w for w in grade_line[1] if GRADE_RE.match(w[4]) or w[4] == "CF"]
    first_grade_x = min(w[0] for w in gws) - 8
    grades = [((w[0] + w[2]) / 2, w[4]) for w in gws if w[0] >= first_grade_x]
    rows = []
    for i, (y, ws) in enumerate(lines):
        if not (SMG_RE.match(ws[0][4]) and ws[0][0] < 60 and i > hdr[0]):
            continue
        band = [w for yy, ww in lines if abs(yy - y) <= 7 for w in ww if w is not ws[0]]
        rows.append((y, ws[0][4], band))
    # sub-headers (z=6, Ø < 9) sit between the header line and the first row's band
    top = rows[0][0] - 7 if rows else 0
    sub = [w for y, ws in lines[hdr[0] + 1:] if y < top for w in ws
           if w[0] < first_grade_x and w[4] not in ("SMG", "ap", "(∅)", "f", "-")]
    return lab, grades, first_grade_x, _cells(sub, slack=4), [(smg, band) for _, smg, band in rows]


def parse_reaming_page(page: pymupdf.Page, source: str, twin: Optional[pymupdf.Page] = None) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    t = _reaming_table(page)
    reamer = _reamer_name(page)
    if not t or not t[4]:
        return [], [f"{where}: reaming table not found; skipped"]
    lab, grades, gx0, sub, rows = t
    feed_cols: Optional[List[float]] = None
    out, warnings = [], []
    sfm = _twin_speeds(twin) if twin is not None else None
    for smg, band in rows:
        cells = _cells(band)
        label = " ".join(c[2] for c in cells if c[1] < (feed_cols[0] - 15 if feed_cols else 120) and not FRANGE_RE.match(c[2]))
        fc = [c for c in cells if FRANGE_RE.match(c[2]) and c[1] < gx0]
        vcs = _vc_cells(band, gx0)
        xs = [(c[0] + c[1]) / 2 for c in fc]
        if feed_cols is None:
            feed_cols = xs
        if len(xs) != len(feed_cols) or any(abs(a - b) > 10 for a, b in zip(xs, feed_cols)):
            warnings.append(f"{where}: {reamer} {smg}: feed cells don't line up; row skipped")
            continue
        # split the feed cells into ap and f: the labels are centred over their columns
        k_ap = 0
        if "ap" in lab and "f" in lab:
            k_ap = min(range(1, len(xs)), key=lambda k: abs(sum(xs[:k]) / k - lab["ap"]) + abs(sum(xs[k:]) / (len(xs) - k) - lab["f"]))
        subl = lambda x: re.sub(r"(\d)(z=)", r"\1/\2", next((c[2] for c in sub if abs((c[0] + c[1]) / 2 - x) < 14), ""))
        ap = {subl(x) or "all": c[2] for x, c in zip(xs[:k_ap], fc[:k_ap])}
        feeds = [(subl(x), c[2]) for x, c in zip(xs[k_ap:], fc[k_ap:])]
        cellmap = _grade_cells(vcs, grades)
        if cellmap is None:
            warnings.append(f"{where}: {reamer} {smg}: a speed is outside its grade column; row skipped")
            continue
        for g, v in cellmap.items():
            if v in DASHES:
                continue
            m = VC_RE.match(v)
            if not m:
                warnings.append(f"{where}: {reamer} {smg} {g}: speed cell {v!r} not understood; skipped")
                continue
            mid = float(m.group(1))
            lo, hi = (float(m.group(2)), float(m.group(3))) if m.group(2) else (None, None)
            trusted = (page.number + 1, smg, g) in TRUST_METRIC
            if sfm is not None and not trusted:
                s = sfm.get((smg, g))
                if s is None or not _sfm_ok(mid, s):
                    warnings.append(f"{where}: {reamer} {smg} {g}: {mid:g} m/min has no matching sfm ({s}) on the inch page; skipped")
                    continue
            for zl, fr in feeds:
                a, b = (num(x) for x in FRANGE_RE.match(fr).groups())
                row = _row(reamer, g, "Reaming", "reaming" + (f", {zl}" if zl else ""), smg, "REAMING",
                           (None, None), None, (lo, mid, hi), {"reamer": label, "ap_mm": ap} if ap else {"reamer": label},
                           source, page.number + 1)
                row["fn_min_mm_rev"], row["fn_max_mm_rev"] = a, b
                if trusted:
                    row["modifiers"]["catalog_note"] = ("the inch page prints this row shifted (no CP15 value); "
                                                        "the metric page's value is used")
                out.append(row)
    return out, warnings


def _vc_cells(band: List[Word], gx0: float) -> List[Tuple[float, float, str]]:
    """Speed cells: each number (or dash) is a cell; a "(min-max)" range joins the nearest number."""
    ws = [w for w in band if w[0] >= gx0 - 4]
    anchors = sorted([w for w in ws if INT_RE.match(w[4]) or w[4] in DASHES], key=lambda w: w[0])
    ranges = [w for w in ws if re.match(r"^\(\d+-\d+\)$", w[4])]
    attached: Dict[int, List[str]] = {}
    for r in ranges:
        if not anchors:
            return []
        i = min(range(len(anchors)), key=lambda i: abs(_cx(anchors[i]) - _cx(r)))
        attached.setdefault(i, []).append(r[4])
    return [(a[0], a[2], a[4] + "".join(attached.get(i, []))) for i, a in enumerate(anchors)]


def _grade_cells(cells, grades) -> Optional[Dict[str, str]]:
    """Speed cells -> {grade: text}. Each cell must sit under its grade name; where a row has exactly
    one cell per grade (some pages print a bullet before each name, shifting the names left), the
    cells are matched to the grades in order within a wider tolerance."""
    out = {}
    for c in cells:
        cx = (c[0] + c[1]) / 2
        g = min(grades, key=lambda g: abs(g[0] - cx))
        if abs(g[0] - cx) > 16 or g[1] in out:
            break
        out[g[1]] = c[2]
    else:
        return out
    if len(cells) == len(grades) and all(abs((c[0] + c[1]) / 2 - g[0]) <= 30 for c, g in zip(cells, grades)):
        return {g[1]: c[2] for c, g in zip(cells, grades)}
    return None


def _reamer_name(page: pymupdf.Page) -> str:
    for y, ws in _lines(page)[:6]:
        t = " ".join(w[4] for w in ws)
        m = re.match(r"^Cutting data [-–] (.*)$", t)
        if m:
            return re.sub(r"\s*[-–]?\s*(metric|inch)\s*$", "", m.group(1)).strip()
    return ""


def _smg_list(page: pymupdf.Page, unit: str = "metric") -> List[str]:
    t = _reaming_table(page, unit)
    return [smg for smg, _ in t[4]] if t else []


def _twin_speeds(page: pymupdf.Page) -> Dict[Tuple[str, str], float]:
    t = _reaming_table(page, "inch")
    if not t:
        return {}
    lab, grades, gx0, sub, rows = t
    out = {}
    for smg, band in rows:
        for g, v in (_grade_cells(_vc_cells(band, gx0), grades) or {}).items():
            m = VC_RE.match(v)
            if m:
                out[(smg, g)] = float(m.group(1))
    return out


def _sream_table(page: pymupdf.Page, unit: str):
    """S-Ream Core: 'f ∅ < 3 mm', 'f ∅ > 3 mm' (z=3, z=4), 'vc ∅ < 3 mm', 'vc ∅ > 3 mm' for one grade."""
    t = _reaming_table(page, unit)
    if not t:
        return None
    lab, grades, gx0, sub, rows = t
    out = {}
    for smg, band in rows:
        fc = [c for c in _cells(band) if FRANGE_RE.match(c[2]) and c[1] < gx0]
        vc = _vc_cells(band, max(c[1] for c in fc) + 8) if fc else []    # both speed columns sit right of the feeds
        out[smg] = (fc, vc, grades)
    return sub, out


# S-Ream Core speeds misprinted in the metric table, read by hand: (pdf page, SMG, 0 = Ø < 3 mm / 1 = Ø > 3 mm)
# -> the cell's value. EB30 K1 Ø < 3 mm prints 25 (15-30); the other K rows and the inch twin (30 (15-65) sfm)
# give 10 (5-20).
SREAM_FIXES = {(408, "K1", 0): "10(5-20)"}


def parse_sream_page(page: pymupdf.Page, source: str, twin: Optional[pymupdf.Page]) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    m, i = _sream_table(page, "metric"), (_sream_table(twin, "inch") if twin is not None else None)
    if not m or not i:
        return [], [f"{where}: S-Ream Core table or its inch twin not found; skipped"]
    sub, rows = m
    reamer = _reamer_name(page)
    out, warnings = [], []
    for smg, (fc, vc, grades) in rows.items():
        iv = i[1].get(smg, ([], [], []))[1]
        if len(fc) != 4 or len(vc) != 2 or len(grades) != 1 or len(iv) != 2:
            warnings.append(f"{where}: {reamer} {smg}: expected ap, 3 feeds and 2 speeds; row skipped")
            continue
        grade = grades[0][1]
        zl = [re.sub(r"\s", "", c[2]) for c in sub if c[2].startswith("z=")]
        sides = [((None, 3.0), [("", fc[1])], vc[0], iv[0]),
                 ((3.0, None), list(zip(zl if len(zl) == 2 else ["", ""], fc[2:])), vc[1], iv[1])]
        for side_no, (dc, feeds, v, s) in enumerate(sides):
            fixed = SREAM_FIXES.get((page.number + 1, smg, side_no))
            mm = VC_RE.match(fixed or v[2])
            ss = VC_RE.match(s[2])
            if not mm or not ss or not _sfm_ok(float(mm.group(1)), float(ss.group(1))):
                warnings.append(f"{where}: {reamer} {smg}: {v[2]} m/min vs {s[2]} sfm disagree; skipped")
                continue
            mid = float(mm.group(1))
            lo, hi = (float(mm.group(2)), float(mm.group(3))) if mm.group(2) else (None, None)
            for zlab, f in feeds:
                a, b = (num(x) for x in FRANGE_RE.match(f[2]).groups())
                side = "Ø < 3 mm" if dc[1] else "Ø > 3 mm"
                row = _row(reamer, grade, "Reaming", f"reaming, {side}" + (f", {zlab}" if zlab else ""), smg, "REAMING",
                           dc, None, (lo, mid, hi), {"ap_mm": fc[0][2]}, source, page.number + 1)
                row["fn_min_mm_rev"], row["fn_max_mm_rev"] = a, b
                out.append(row)
    return out, warnings


def parse_seco_holemaking(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "SMG" not in t:
                continue
            if "Recommended cutting speeds for boring" in t and re.search(r"[-–] metric", t) and page.number + 1 < doc.page_count:
                r, w = parse_boring_speed_pages(page, doc[page.number + 1], source)
            elif "Cutting speed" in t and "sf/min" in t:
                r, w = parse_speed_by_grade_page(page, source)
            elif "S-Ream Core" in t and re.search(r"Cutting data [-–] .*metric", t):
                twin = doc[page.number + 1] if page.number + 1 < doc.page_count else None
                r, w = parse_sream_page(page, source, twin)
            elif re.search(r"Cutting data [-–] .*metric", t) and "ap" in t and "vc" in t:
                smgs = _smg_list(page)
                twin = next((doc[i] for i in range(page.number, min(page.number + 4, doc.page_count))
                             if _smg_list(doc[i], "inch") == smgs), None)
                r, w = parse_reaming_page(page, source, twin)
            elif "Cutting data" in t and "IPR" in t:
                r, w = parse_drill_feed_page(page, source)
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings
