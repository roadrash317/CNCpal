"""Read Seco Tools solid end mill cutting data (Solid End Mills catalog) without an LLM.

Each table is headed "Cutting data – <tool> <operation>" (e.g. "Cutting data – C5121 Side milling")
and has one row per SMG (Seco Material Group), printed over three lines:

    0,1   2    0,0048 0,0075 ... 0,06   150 (135 — 165)      <- metric: ae/DC, ap/DC, fz per DC, vc (min — max)
    P1  E                                                     <- SMG and coolant (A air, D dry, E emulsion, M mist)
    0.10  2.0  0.00019 0.00030 ...      490 (440 — 540)      <- inch: same in inches and sf/min

The fz columns are cutter diameters (mm) from the line under the header. The inch line is used as a
check: a metric value whose inch partner doesn't agree is left out. The tables print no grade (Seco
solid end mills are sold by tool name), so the tool name is stored as the grade with a note, as for
the other brands' solid tools.

Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _cx, _lines

BRAND = "Seco Tools"
# P1..P12, M1..M5, K1..K7, N1..N11, S1..S13, H3..H31, plus TS1 / TP1 (thermoset / thermoplastic) and GR
SMG_RE = re.compile(r"^(?:[PMKNSH]\d{1,2}|TS\d|TP\d|GR)$")
OTHER_SMG = {"TS": "thermoset plastics", "TP": "thermoplastics", "GR": "graphite"}
TITLE_RE = re.compile(r"^Cutting data\s*[–-]\s*(\S+)\s+(.+)$")
COOLANT = {"A": "air", "D": "dry", "E": "emulsion", "M": "mist spray"}
COOLANT_RE = re.compile(r"^[ADEM](?:/[ADEM])*$")
# Most tables print decimal commas on the metric line and points on the inch line, but some swap
# them ("0.012" over "0,00048"), so either separator is accepted and the line's position decides
# metric (above the SMG) or inch (below).
NUM = r"(?:\d+(?:[.,]\d+)?|[.,]\d+)"
METRIC_NUM = INCH_NUM = re.compile(rf"^{NUM}$")
VC_RE = re.compile(rf"^({NUM})\s*\(({NUM})\s*[—–-]\s*({NUM})\)$")
VC_SFM_TOL = 0.08       # Seco rounds sf/min
# hand-checked: tables whose inch columns are misprinted (JC877 slot milling p601: the inch fz repeat the
# metric numbers and the second speed line, 115 (92-130), isn't sf/min); metric values are used alone
METRIC_ONLY = {(601, "JC877", "Slot milling")}
# hand-checked single cells: (page, tool, metric, printed inch) where the inch figure is misprinted
# (V31 p254-255: fz 0,085 mm printed beside 0,0050 in, should be 0,0033) and the metric value is used
INCH_FZ_MISPRINT = {(254, "V31", "0,085", "0,0050"), (255, "V31", "0,085", "0,0050")}
# (page, tool, SMG) whose sf/min line is misprinted (XS5061 p707 S2: 44 sf/min min for 15 m/min); metric used
INCH_VC_MISPRINT = {(707, "XS5061", "S2")}
FZ_INCH_TOL = 0.12      # inch fz printed to 2 significant figures (0.00019 for 0,0048)


def num(t: str) -> float:
    t = t.replace(",", ".")
    return float("0" + t if t.startswith(".") else t)


def _vc(words) -> Optional[Tuple[float, float, float]]:
    """'150 (135 — 165)' split over several words -> (min, start, max)."""
    m = VC_RE.match(" ".join(w[4] for w in words).replace("( ", "(").replace(" )", ")"))
    return (num(m.group(2)), num(m.group(1)), num(m.group(3))) if m else None


def _close(metric: float, inch: float, factor: float, tol: float) -> bool:
    return abs(metric * factor - inch) <= tol * max(metric * factor, inch) + 1e-9


def parse_endmill_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    if "Insert selection" in page.get_text():
        return [], []       # Minimaster head pages: indexable milling layout, read by seco_catalog.parse_seco_milling
    # the chapter tabs printed down the page edges ("Steel and cast iron"; right on odd pages, left on
    # even ones) share lines with table rows
    edge = page.rect.width - 45
    L = [(y, [w for w in ws if 25 < w[0] < edge]) for y, ws in _lines(page)]
    L = [(y, ws) for y, ws in L if ws]
    rows: List[Dict] = []
    warnings: List[str] = []
    titles = [(y, m.group(1), m.group(2).strip()) for y, ws in L
              if (m := TITLE_RE.match(" ".join(w[4] for w in ws)))]
    # some tables are titled with the tool name alone ("C5141"); the operation is then left empty
    titles += [(y, ws[0][4], "") for y, ws in L
               if len(ws) == 1 and re.fullmatch(r"[A-Z]{1,4}\d{2,5}[A-Z]?(?:-\w+)?", ws[0][4]) and ws[0][0] < 80
               and not SMG_RE.match(ws[0][4]) and any(0 < hy - y < 30 for hy, hws in L
                                                      if any(w[4] == "fz" for w in hws))]
    titles.sort()
    heads = [k for k, (y, ws) in enumerate(L) if any(w[4] == "fz" for w in ws) and any(w[4] == "vc" for w in ws)]
    for h, k in enumerate(heads):
        y, ws = L[k]
        title = next(((tool, op) for ty, tool, op in reversed(titles) if ty < y), None)
        if title is None:
            warnings.append(f"{where}: cutting data table without a title; skipped")
            continue
        tool, operation = title
        if re.search(r"\binch$", operation, re.I):
            continue        # inch version of the metric table before it (inch cutter sizes)
        ae_x = next((_cx(w) for w in ws if w[4] == "ae/DC"), None)
        ap_x = next((_cx(w) for w in ws if w[4] == "ap/DC"), None)
        vc_x = next(_cx(w) for w in ws if w[4] == "vc")
        # cutter diameters: the line of numbers just under the header
        dline = next((dws for dy, dws in L[k + 1:k + 4] if 0 < dy - y < 30 and len(dws) >= 1
                      and all(METRIC_NUM.match(w[4]) for w in dws)), None)
        frac = lambda t: (int(t.split("/")[0]) / int(t.split("/")[1])) if "/" in t else float(t)
        inch_d = False
        if dline is None:
            # ST5341 p311: an inch-size tool (1/8 ... 1) with metric feeds; diameters converted to mm
            dline = next((dws for dy, dws in L[k + 1:k + 4] if 0 < dy - y < 30 and len(dws) >= 3
                          and all(re.fullmatch(r"\d+/\d+|1", w[4]) for w in dws)), None)
            inch_d = dline is not None
        if dline is None:
            warnings.append(f"{where}: {tool} {operation}: no cutter diameter line; skipped")
            continue
        cols = [(_cx(w), round(frac(w[4]) * 25.4, 3) if inch_d else num(w[4])) for w in dline]
        gap = min((b[0] - a[0] for a, b in zip(cols, cols[1:])), default=30)
        end = L[heads[h + 1]][0] if h + 1 < len(heads) else 10_000
        end = min([end] + [ty for ty, _, _ in titles if ty > y])
        body = [(by, bws) for by, bws in L[k + 1:] if by < end]
        for i, (by, bws) in enumerate(body):
            smg_w = next((w for w in bws if w[0] < 70 and SMG_RE.match(w[4])), None)
            if smg_w is None:
                continue
            smg = smg_w[4]
            coolant = next((w[4] for w in bws if COOLANT_RE.match(w[4]) and w[0] > smg_w[2]), "")
            metric = [bw for dy, bw in body[max(0, i - 2):i] if 0 < by - dy < 7]
            inch = [bw for dy, bw in body[i + 1:i + 3] if 0 < dy - by < 7]
            if len(metric) != 1 or len(inch) != 1:
                warnings.append(f"{where}: {tool} {operation} {smg}: metric / inch lines not found; skipped")
                continue
            m_ws, i_ws = metric[0], inch[0]

            def cell(line, x, pattern, tol=12):
                return next((w[4] for w in line if abs(_cx(w) - x) < tol and pattern.match(w[4])), None)

            ae = cell(m_ws, ae_x, METRIC_NUM) if ae_x else None
            ap = cell(m_ws, ap_x, METRIC_NUM) if ap_x else None
            vc = _vc([w for w in m_ws if w[0] > cols[-1][0] + gap / 2])
            vc_in = _vc([w for w in i_ws if w[0] > cols[-1][0] + gap / 2])
            if vc is None:
                warnings.append(f"{where}: {tool} {operation} {smg}: speed not read; skipped")
                continue
            range_note = {}
            if not vc[0] <= vc[1] <= vc[2]:
                # the printed target is trusted and the range widened to include it (checked by hand: Seco prints
                # a tool-specific target beside the family range, the same in m/min and sf/min; on copy milling the
                # rounded edge sends the cutting force up the spindle, so a higher maximum holds). A range printed
                # backwards (XSB720 150-140) is read low to high first
                widened = (min(vc), vc[1], max(vc))
                warnings.append(f"{where}: {tool} {operation} {smg}: target speed {vc[1]:g} outside its range "
                                f"{vc[0]:g}-{vc[2]:g}; range widened to {widened[0]:g}-{widened[2]:g}")
                range_note = {"misprint": {"note": "target outside the printed range; range widened to include it",
                                           "printed": {"vc_at_fn_min_m_min": vc[0], "vc_at_fn_max_m_min": vc[2]}}}
            speed_note = {}
            if (page.number + 1, tool, operation) in METRIC_ONLY or \
                    any(pg == page.number + 1 and t in f"{tool} {operation}" and sg == smg for pg, t, sg in INCH_VC_MISPRINT):
                # hand-checked: the inch columns repeat the metric feeds and the second speed line isn't sf/min
                vc_in = None
                speed_note = {"speed_note": "the catalog's inch columns are misprinted here; metric values used"}
            elif vc_in is None or not all(_close(a, b, 3.28084, VC_SFM_TOL) for a, b in zip(vc, vc_in)):
                if vc_in is not None and all(a * 3.28084 <= b * 1.1 for a, b in zip(vc, vc_in)):   # 10 %: values are rounded
                    # every m/min value is at or below its sf/min twin: run the lower, metric speeds. A faster
                    # side or slot milling speed than the catalog's lower figure risks breaking the end mill
                    # (checked by hand: C5121 / C5131 pages 48-56)
                    speed_note = {"speed_note": f"m/min {list(vc)} and sf/min {list(vc_in)} disagree; "
                                                f"the lower, metric speeds are used"}
                else:
                    warnings.append(f"{where}: {tool} {operation} {smg}: speed {vc} doesn't match sf/min {vc_in}; skipped")
                    continue
            if range_note:
                vc = (min(vc), vc[1], max(vc))
            op = "; ".join(x for x in (re.sub(r"^[-–]\s*", "", operation).lower(),
                                       ", ".join(x for x in (f"ae = {num(ae):g} x DC" if ae else "",
                                                             f"ap = {num(ap):g} x DC" if ap else "") if x)) if x)
            iso = smg[0] if smg[0] in "PMKNSH" and smg[:2] not in OTHER_SMG else "O"
            for cx, dc in cols:
                fz = cell(m_ws, cx, METRIC_NUM, gap / 2)
                fz_in = cell(i_ws, cx, INCH_NUM, gap / 2)
                if fz is None:
                    continue
                if (page.number + 1, tool, operation) not in METRIC_ONLY and \
                        (page.number + 1, tool, fz, fz_in) not in INCH_FZ_MISPRINT and \
                        (fz_in is None or not _close(num(fz), num(fz_in), 1 / 25.4, FZ_INCH_TOL)):
                    warnings.append(f"{where}: {tool} {operation} {smg} DC {dc:g}: fz {fz} doesn't match "
                                    f"inch {fz_in}; cell skipped")
                    continue
                rows.append({
                    "brand": BRAND, "grade": tool, "catalog_number": "", "tool_family": tool,
                    "operation": op, "iso_group": iso, "material_code": smg, "cmc_no": "",
                    "material": f"SMG {smg}" + (f" ({OTHER_SMG[smg[:2]]})" if smg[:2] in OTHER_SMG else ""),
                    "hardness_hb": None, "hardness": "", "kc1_n_mm2": None,
                    "application": "MILLING", "feed_type": "fz", "values_paired": False,
                    "dc_min_mm": dc, "dc_max_mm": dc,
                    "fn_min_mm_rev": None, "fn_mid_mm_rev": num(fz), "fn_max_mm_rev": None,
                    "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": vc[1], "vc_at_fn_max_m_min": vc[2],
                    "modifiers": {"grade_note": "the table prints no grade; the tool name is used as the grade",
                                  "speed_note": "target value with the catalog's range (min - max)",
                                  "feed_note": "fz = feed per tooth (mm) for this cutter diameter"}
                                 | ({"coolant": ", ".join(COOLANT[c] for c in coolant.split("/"))} if coolant else {})
                                 | ({"ae_x_dc": num(ae)} if ae else {}) | ({"ap_x_dc": num(ap)} if ap else {})
                                 | speed_note | range_note,
                    "source": source, "page": page.number + 1,
                })
    return rows, warnings


def parse_seco_endmills(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "SMG" not in text or "fz" not in text or "vc" not in text:
                continue
            r, w = parse_endmill_page(page, source)
            rows += r
            warnings += w
    return _dedupe(rows, warnings)


VALUE_COLS = ("fn_mid_mm_rev", "vc_at_fn_min_m_min", "vc_at_fn_mid_m_min", "vc_at_fn_max_m_min")


def _dedupe(rows: List[Dict], warnings: List[str]) -> Tuple[List[Dict], List[str]]:
    """Some tables are printed twice (in two chapters); identical copies collapse to one row, copies
    that disagree are all left out."""
    from cncpal_common import CUTTING_DATA_DEFAULTS, CUTTING_DATA_KEY
    groups: Dict[tuple, List[Dict]] = {}
    for r in rows:
        groups.setdefault(tuple((CUTTING_DATA_DEFAULTS | r).get(c) for c in CUTTING_DATA_KEY), []).append(r)
    out = []
    for rs in groups.values():
        if len({tuple(r[c] for c in VALUE_COLS) for r in rs}) == 1:
            out.append(rs[0])
        else:
            r = rs[0]
            warnings.append(f"page {r['page']}: {r['tool_family']} {r['operation']} {r['material_code']} DC "
                            f"{r['dc_min_mm']:g} printed twice with different values; left out")
    return out, warnings
