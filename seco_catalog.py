"""Read Seco Tools cutting data from its catalogs (text PDFs), without an LLM.

Seco gives a nominal cutting speed per SMG (Seco Material Group) for a representative insert under
stated conditions (e.g. tool life 15 min, ap = 1 mm), for several grades at three feeds each. The
speed rows are printed twice: m/min, then SFM on the line below, with the SMG label between them.
The SFM line is used as a check: a metric row whose SFM partner doesn't agree is rejected.

Numbers use decimal commas in the metric lines ("0,15"). Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import Word, _cx, _lines

BRAND = "Seco Tools"
SMG_RE = re.compile(r"^[PMKNSHO]\d{1,2}$")
GRADE_RE = re.compile(r"^(?:[A-Z]{1,4}\d{2,4}[A-Z]?|\d{3,4}|KX)$")     # KX: Seco's uncoated grade for aluminium
FEED_RE = re.compile(r"^\d(?:,\d+)?$")       # a whole-number feed ("1") has no decimal comma
AP_RE = re.compile(r"^\d{1,2},\d+$")
INT_RE = re.compile(r"^\d{2,5}$")      # SFM reaches 5 digits (aluminium: 10825)
SFM_TOL = 0.07          # Seco rounds SFM (e.g. 820 m/min printed as 2650 sfm); allow 7 %


# hand-checked: (page, representative insert) whose SFM columns don't belong to the metric feeds
# (p110: inch feeds 0.004 / 0.008 / 0.012 under metric 0,1 / 0,15 / 0,2; p111: 0.024 in under 0,5 mm, 0.020 in
# under 0,6 mm), so the metric speeds are used alone
TRUST_METRIC = {(110, "CNMG120408-MF1"), (111, "LNMX191940-MR"), (111, "SNMM250724-R7")}


def num(t: str) -> float:
    return float(t.replace(",", "."))


DASHES = ("—", "–", "-")


def _numbers(ws: List[Word]) -> List[Word]:
    """Speed cells: numbers, or a dash where the grade isn't recommended for the SMG."""
    return [w for w in ws if INT_RE.match(w[4]) or w[4] in DASHES]


def parse_turning_tables(page: pymupdf.Page, source: str, application: str = "GENERAL TURNING") -> Tuple[List[Dict], List[str]]:
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]   # drop margin tabs
    lines = [(y, ws) for y, ws in lines if ws]
    where = f"page {page.number + 1}"
    starts = [i for i, (y, ws) in enumerate(lines) if [w[4] for w in ws[:2]] == ["Representative", "insert:"]]
    out: List[Dict] = []
    warnings: List[str] = []
    for t, si in enumerate(starts):
        end = starts[t + 1] if t + 1 < len(starts) else len(lines)
        block = lines[si:end]
        rep = " ".join(w[4] for w in block[0][1][2:]).split(" / ")[0]
        cond_line = next((" ".join(w[4] for w in ws) for y, ws in block[1:4] if "Tool" in [w[4] for w in ws]), "")
        life = re.search(r"Tool life = (\d+) min", cond_line)
        ap = re.search(r"ap = ([\d,.]+) mm", cond_line)
        holder = re.search(r"Holder: (\S+)", cond_line)
        gi = next((k for k, (y, ws) in enumerate(block) if len(ws) >= 1 and all(GRADE_RE.match(w[4]) for w in ws)
                   and not any(FEED_RE.match(w[4]) for w in ws) and k > 0), None)
        fi = next((k for k, (y, ws) in enumerate(block) if gi is not None and k > gi and ws
                   and all(FEED_RE.match(w[4]) for w in ws)), None)
        if gi is None or fi is None:
            warnings.append(f"{where}: table for {rep} - grade or feed header not found; skipped")
            continue
        grades = [(_cx(w), w[4]) for w in block[gi][1]]
        feeds = block[fi][1]
        if len(feeds) % len(grades):
            warnings.append(f"{where}: table for {rep} - {len(feeds)} feeds for {len(grades)} grades; skipped")
            continue
        per = len(feeds) // len(grades)
        cols = []   # (x, grade, feed)
        for g, (gx, grade) in enumerate(grades):
            for w in feeds[g * per:(g + 1) * per]:
                cols.append((_cx(w), grade, num(w[4])))
        # every feed group must sit under its grade name
        for g, (gx, grade) in enumerate(grades):
            xs = [c[0] for c in cols if c[1] == grade]
            if not (min(xs) - 20 <= gx <= max(xs) + 20):
                warnings.append(f"{where}: table for {rep} - grade {grade} is not above its feeds; skipped")
                cols = []
                break
        if not cols:
            continue
        body = block[fi + 2:]
        for k, (y, ws) in enumerate(body):
            lab = [w for w in ws if SMG_RE.match(w[4]) and w[0] < 60]
            if not lab:
                continue
            smg = lab[0][4]
            # metric speeds: the closest numeric line above the label; SFM: the closest below
            above = [(yy, _numbers(ww)) for yy, ww in body[:k + 1] if yy < y + 1 and len(_numbers(ww)) == len(cols)]
            below = [(yy, _numbers(ww)) for yy, ww in body[k:] if yy > y - 1 and len(_numbers(ww)) == len(cols)]
            same = len(_numbers(ws)) == len(cols)
            if same:      # label on the metric line itself
                metric, sfm = _numbers(ws), (below[1][1] if len(below) > 1 else None)
            else:
                metric = above[-1][1] if above else None
                sfm = below[0][1] if below else None
            if not metric or not sfm:
                warnings.append(f"{where}: {rep} {smg}: metric/SFM speed lines not found; row skipped")
                continue
            for c, mw, sw in zip(cols, metric, sfm):
                if abs(_cx(mw) - c[0]) > 14:
                    warnings.append(f"{where}: {rep} {smg}: speed outside its column; row skipped")
                    break
            else:
                pairs = list(zip(cols, metric, sfm))
                if any((m[4] in DASHES) != (s_[4] in DASHES) for _, m, s_ in pairs):
                    warnings.append(f"{where}: {rep} {smg}: dashes don't match between m/min and SFM; row skipped")
                    continue
                bad = [(m[4], s[4]) for _, m, s in pairs if m[4] not in DASHES
                       and abs(num(m[4]) * 3.28084 - num(s[4])) > max(SFM_TOL * num(s[4]), 20)]
                if bad and (page.number + 1, rep) in TRUST_METRIC:
                    bad = []     # the SFM columns sit under different feed headings than the metric ones
                if bad:
                    warnings.append(f"{where}: {rep} {smg}: m/min and SFM disagree {bad[:2]}; row skipped")
                    continue
                for grade in [g for _, g in grades]:
                    if any(m[4] in DASHES for c, m, s in pairs if c[1] == grade):
                        continue          # not recommended for this SMG
                    gp = [(c[2], num(m[4])) for c, m, s in pairs if c[1] == grade]
                    fn = [f for f, _ in gp]
                    vc = [v for _, v in gp]
                    out.append({
                        "brand": BRAND, "grade": grade, "catalog_number": "",
                        "tool_family": "", "operation": f"representative insert {rep}",
                        "iso_group": smg[0], "material_code": smg, "cmc_no": "", "material": f"SMG {smg}",
                        "hardness": "", "hardness_hb": None, "application": application,
                        "feed_type": "fn", "values_paired": True, "dc_min_mm": None, "dc_max_mm": None,
                        "fn_min_mm_rev": fn[0], "fn_mid_mm_rev": fn[1] if len(fn) == 3 else None, "fn_max_mm_rev": fn[-1],
                        "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": vc[1] if len(vc) == 3 else None,
                        "vc_at_fn_max_m_min": vc[-1],
                        "ap_mm": num(ap.group(1)) if ap else None,
                        "modifiers": {"representative_insert": rep, "tool_life_min": int(life.group(1)) if life else None,
                                      "holder": holder.group(1) if holder else None,
                                      "speed_note": "Seco nominal speed for the SMG; adjust for the actual "
                                                    "tensile strength / hardness (catalog adjustment table)"},
                        "source": source, "page": page.number + 1,
                    })
    return out, warnings


def parse_seco_turning(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "Representative insert" not in t or "SMG" not in t:
                continue
            r, w = parse_turning_tables(page, source)
            rows += r
            warnings += w
    return rows, warnings


# ---------------------------------------------------------------------------
# Milling: "<family> - Insert selection" page (per SMG: insert, grade, ap, fz at ae 100/30/10 %)
# and "<family> - Cutting data vc = (m/min)/(sf/min)" page (grade x ae % columns, m/min over SFM rows)
# ---------------------------------------------------------------------------
PCT_RE = re.compile(r"^(\d{1,3})%$")
INSERT_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-/]{5,}$")


def _family(lines, kind: str) -> str:
    for y, ws in lines[:8]:
        t = " ".join(w[4] for w in ws)
        if f"- {kind}" in t:
            # "R217/220.69-12 - Cutting data", also "335.29 Round 5- Cutting data" (no space before the dash)
            return re.split(rf"\s*-\s*{kind}", t)[0].strip()
    return ""


def parse_insert_selection(page: pymupdf.Page) -> Tuple[str, Dict[str, Dict], List[str]]:
    """Returns (family, {smg: {insert, grade, ap_mm, fz: {ae%: fz}}}, warnings)."""
    lines = [(y, [w for w in ws if 25 < w[0] < 565]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    fam = _family(lines, "Insert selection")
    if fam:
        fam = f"{fam}|{_chapter(lines)}"
    where = f"page {page.number + 1}"
    hdr = next(((i, ws) for i, (y, ws) in enumerate(lines) if len([w for w in ws if PCT_RE.match(w[4])]) >= 2), None)
    if not fam or not hdr:
        return fam, {}, []
    pcts = [(_cx(w), int(PCT_RE.match(w[4]).group(1))) for w in hdr[1] if PCT_RE.match(w[4])]
    # Column roles come from the labels above: page layouts differ ("ap | fz per ae%" on most cutters,
    # "fz | aso per ae%" on plunge cutters, where aso is the axial step-over in mm).
    label_line = next((ws for y, ws in reversed(lines[:hdr[0]]) if {w[4] for w in ws} & {"ap", "fz", "aso"}), [])
    labels = [(_cx(w), w[4]) for w in label_line if w[4] in ("ap", "fz", "aso")]
    pct_center = sum(p[0] for p in pcts) / len(pcts)
    first_pct = min(p[0] for p in pcts)
    single = min((l for l in labels if l[0] < first_pct - 10), key=lambda l: abs(l[0] - (first_pct - 60)), default=None)
    per_ae = min((l for l in labels if l[0] >= first_pct - 40), key=lambda l: abs(l[0] - pct_center), default=None)
    roles = (single[1] if single else None, per_ae[1] if per_ae else None)
    if roles not in (("ap", "fz"), ("fz", "aso"), (None, "fz")):
        return fam, {}, [f"{where} ({fam}): insert selection columns {roles} not recognised; skipped"]
    out: Dict[str, Dict] = {}
    for k, (y, ws) in enumerate(lines[hdr[0] + 1:], start=hdr[0] + 1):
        lab = [w for w in ws if SMG_RE.match(w[4]) and w[0] < 60]
        if not lab:
            continue
        smg = lab[0][4]
        ins = next((w[4] for w in ws if INSERT_RE.match(w[4]) and w[0] > lab[0][2]), "")
        grade = next((w[4] for w in ws if GRADE_RE.match(w[4]) and w[4] != ins and w[0] > lab[0][2]), "")
        above = next((ww for yy, ww in reversed(lines[:k]) if any(FEED_RE.match(w[4]) for w in ww)), None)
        if not above or not ins or not grade:
            continue
        per = {}
        for w in above:
            if not FEED_RE.match(w[4]):
                continue
            px, pct = min(pcts, key=lambda p: abs(p[0] - _cx(w)))
            if abs(px - _cx(w)) < 20:
                per[pct] = num(w[4])
        # the single column left of the ae columns: ap (up to 2 digits before the comma, e.g. 10,0) or fz
        first = next((num(w[4]) for w in above if AP_RE.match(w[4]) and _cx(w) < first_pct - 30), None)
        if len(per) != len(pcts) or (first is None and roles[0] is not None):
            return fam, {}, [f"{where} ({fam}): {smg} values don't match the columns; selection skipped"]
        if roles[0] is None and first is not None:
            return fam, {}, [f"{where} ({fam}): {smg} has an unlabelled column; selection skipped"]
        if roles in (("ap", "fz"), (None, "fz")):
            out[smg] = {"insert": ins, "grade": grade, "ap_mm": first, "fz": per, "aso_mm": {}}
        else:     # plunge: one fz for all engagements, axial step-over per engagement
            out[smg] = {"insert": ins, "grade": grade, "ap_mm": None, "fz": {p: first for p in per}, "aso_mm": per}
    return fam, out, []


def _chapter(lines) -> str:
    """Section heading at the top of the page, e.g. 'Square shoulder and slot milling', 'Helical milling'.
    The same cutter can appear in several chapters with different speeds."""
    return next((" ".join(w[4] for w in ws) for y, ws in lines[:3] if y < 45), "")


# Tables whose second (italic) line is not the SFM conversion of the first, although the heading says
# vc = (m/min)/(sf/min): checked by hand against the page, the first line (m/min) is used as printed.
SECOND_LINE_NOT_SFM = ("R217/220.69-16",)


def parse_milling_speeds(page: pymupdf.Page) -> Tuple[str, List[Tuple[str, str, int, float]], List[str]]:
    """Returns (family, [(smg, grade, ae%, vc m/min)], warnings)."""
    lines = [(y, [w for w in ws if 25 < w[0] < 565]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    fam = _family(lines, "Cutting data")
    if fam:
        fam = f"{fam}|{_chapter(lines)}"
    where = f"page {page.number + 1}"
    gi = next((i for i, (y, ws) in enumerate(lines) if len(ws) >= 1 and all(GRADE_RE.match(w[4]) for w in ws)
               and i < 12), None)
    pi = next((i for i, (y, ws) in enumerate(lines) if len([w for w in ws if PCT_RE.match(w[4])]) >= 2), None)
    if not fam or gi is None or pi is None:
        return fam, [], []
    grades = [(_cx(w), w[4]) for w in lines[gi][1]]
    pcts = [w for w in lines[pi][1] if PCT_RE.match(w[4])]
    if len(pcts) % len(grades):
        return fam, [], [f"{where} ({fam}): {len(pcts)} ae columns for {len(grades)} grades; skipped"]
    per = len(pcts) // len(grades)
    cols = [(_cx(w), grades[g][1], int(PCT_RE.match(w[4]).group(1)))
            for g in range(len(grades)) for w in pcts[g * per:(g + 1) * per]]
    out, warnings = [], []
    body = lines[pi + 1:]
    cols = _restore_full_engagement(cols, grades, per, body)
    for k, (y, ws) in enumerate(body):
        lab = [w for w in ws if SMG_RE.match(w[4]) and w[0] < 60]
        if not lab:
            continue
        smg = lab[0][4]
        no_sfm_check = any(fam.startswith(f) for f in SECOND_LINE_NOT_SFM)
        # the speed lines are the ones directly above (m/min) and below (SFM) the label; a full line further
        # away belongs to another SMG row
        above = [ww for yy, ww in body[max(k - 1, 0):k] if len(_numbers(ww)) == len(cols)]
        below = [ww for yy, ww in body[k + 1:k + 2] if len(_numbers(ww)) == len(cols)]
        if not above or not below:
            # a dash spanning several empty cells is one word, so the row has fewer cells than columns:
            # the lines right above and below the SMG label, each number placed in its column by x
            got = _cells_by_column(body, k, cols)
            if got is None:
                warnings.append(f"{where} ({fam}): {smg}: metric/SFM lines not found; row skipped")
                continue
            metric_c, sfm_c = got
            bad = [i for i in metric_c if i not in sfm_c or
                   abs(num(metric_c[i][4]) * 3.28084 - num(sfm_c[i][4])) > max(SFM_TOL * num(sfm_c[i][4]), 20)]
            if (bad or set(sfm_c) - set(metric_c)) and not no_sfm_check:
                warnings.append(f"{where} ({fam}): {smg}: m/min and SFM disagree; row skipped")
                continue
            for i, m in sorted(metric_c.items()):
                out.append((smg, cols[i][1], cols[i][2], num(m[4])))
            continue
        metric, sfm = _numbers(above[-1]), _numbers(below[0])
        if any(abs(_cx(m) - c[0]) > 14 for c, m in zip(cols, metric)):
            warnings.append(f"{where} ({fam}): {smg}: speed outside its column; row skipped")
            continue
        off = [i for i, (m, s) in enumerate(zip(metric, sfm)) if m[4] not in DASHES and s[4] not in DASHES
               and abs(num(m[4]) * 3.28084 - num(s[4])) > max(SFM_TOL * num(s[4]), 20)]
        # Minimaster copy milling (checked by hand, p761-833): the 10 % column's SFM is misprinted, mostly copied
        # from the 5 % column beside it, while the m/min line steps smoothly, so the metric value is kept
        copied = off and "Minimaster" in fam and all(cols[i][2] == 10 for i in off)
        if not no_sfm_check and (any((m[4] in DASHES) != (s[4] in DASHES) for m, s in zip(metric, sfm)) or (off and not copied)):
            warnings.append(f"{where} ({fam}): {smg}: m/min and SFM disagree; row skipped")
            continue
        for c, m in zip(cols, metric):
            if m[4] not in DASHES:
                out.append((smg, c[1], c[2], num(m[4])))
    return fam, out, warnings


def _restore_full_engagement(cols, grades, per: int, body):
    """Some pages (R218.19-160) print a 100 % ae column in every grade block without its '100%' label: the
    speed lines then hold one more evenly spaced number per grade, one column step left of the block's
    first label. Adds those columns as ae 100 %; otherwise returns cols unchanged."""
    if per < 2 or any(c[2] == 100 for c in cols):
        return cols
    line = next((ws for y, ws in body if len(_numbers(ws)) == len(cols) + len(grades)
                 and len(_numbers(ws)) == len(ws)), None)
    if line is None:
        return cols
    xs = sorted(_cx(w) for w in line)
    step = cols[1][0] - cols[0][0]
    out = []
    for g in range(len(grades)):
        block = cols[g * per:(g + 1) * per]
        x100 = block[0][0] - step
        if not any(abs(x - x100) < 4 for x in xs):
            return cols
        out += [(x100, block[0][1], 100)] + block
    return out


def _cells_by_column(body, k: int, cols) -> Optional[Tuple[Dict[int, Word], Dict[int, Word]]]:
    """The numbers on the lines directly above and below the SMG label at body[k], keyed by column index
    (nearest column centre within 14 pt). None unless both lines are speed lines whose every cell is a
    number or a dash and whose numbers all sit in a column."""
    def cells(ws):
        nums = _numbers(ws)
        if not nums or len(nums) != len(ws) or any(SMG_RE.match(w[4]) for w in ws):
            return None
        out = {}
        for w in nums:
            if w[4] in DASHES:
                continue
            i = min(range(len(cols)), key=lambda j: abs(cols[j][0] - _cx(w)))
            if abs(cols[i][0] - _cx(w)) > 14 or i in out:
                return None
            out[i] = w
        return out
    if k == 0 or k + 1 >= len(body):
        return None
    metric, sfm = cells(body[k - 1][1]), cells(body[k + 1][1])
    if not metric or sfm is None:
        return None
    return metric, sfm


def parse_seco_milling(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    selections: Dict[str, Dict] = {}
    speeds: List[Tuple[str, int, Tuple]] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "SMG" not in t:
                continue
            if "Insert selection" in t:
                fam, sel, w = parse_insert_selection(page)
                warnings += w
                if fam and sel:
                    selections.setdefault(fam, {}).update(sel)
            if "Cutting data" in t and "m/min" in t:
                fam, rows, w = parse_milling_speeds(page)
                warnings += w
                speeds += [(fam, page.number + 1, r) for r in rows]
    out: List[Dict] = []
    for fam, page_no, (smg, grade, ae, vc) in speeds:
        sel = selections.get(fam, {}).get(smg, {})
        fz = sel.get("fz", {}).get(ae)
        family, chapter = fam.split("|", 1)
        out.append({
            "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": family,
            "operation": (f"{chapter.lower()}; " if chapter else "") + f"ae {ae}% of D" + (f", ap {sel['ap_mm']:g} mm" if sel.get("ap_mm") else "")
                         + (f", axial step {sel['aso_mm'][ae]:g} mm" if sel.get("aso_mm", {}).get(ae) else ""),
            "iso_group": smg[0], "material_code": smg, "cmc_no": "", "material": f"SMG {smg}",
            "hardness": "", "hardness_hb": None, "application": "MILLING",
            "feed_type": "fz", "values_paired": False, "dc_min_mm": None, "dc_max_mm": None,
            "fn_min_mm_rev": None, "fn_mid_mm_rev": fz, "fn_max_mm_rev": None,
            "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": vc, "vc_at_fn_max_m_min": None,
            "ap_mm": sel.get("ap_mm"),
            "modifiers": {"ae_pct": ae, "recommended_insert": sel.get("insert"), "recommended_grade": sel.get("grade"),
                          "fz_note": "fz from the insert-selection table for this SMG and engagement" if fz else
                                     "no fz given for this cutter/SMG",
                          "speed_note": "Seco nominal speed for the SMG"},
            "source": source, "page": page_no,
        })
    return out, warnings
