"""Read Niagara Cutter (a Seco Tools company) solid end mill cutting data, without an LLM.

Source: "Navigator - Niagara Cutter Solid Milling Catalog - 2023" (US). Each table is titled
"<tools> - <OPERATION> - INCH|METRIC - START VALUES" and has one block per SMG range:

    n [min-1]   13790 10350 ...        <- rpm per cutter diameter
    E          425                     <- coolant, nominal speed (sf/min)
    1.00 1.00  fz [in]  0.0007 ...     <- ap x Dc, ae x Dc, feed per tooth (inch)
    1-2                                <- SMG numbers
    325 - 525  vf [in/min] 41 ...      <- speed range (sf/min), feed rate

All values are printed in inch units, also in the METRIC tables (which only give the cutter
diameters in mm); they are converted to m/min and mm. Each rpm is checked against the speed and
diameter (n = vc * 12 / (pi * D)); a column that doesn't agree is left out.

The catalog uses Seco's older numeric material groups (SMG 1-22, chart on page 15 of the catalog),
not today's P1, M1 ... codes, so they are stored as "SMG1" ... "SMG22" with their ISO group and
the chart's representative material.
"""
import math
import re
from fractions import Fraction
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _cx, _lines

BRAND = "Seco Tools"
# Old Seco material groups, from the catalog's "Workpiece material classification" chart
OLD_SMG = {
    1: ("P", "1010, very soft carbon steels"), 2: ("P", "1140, free-cutting steels"),
    3: ("P", "1045, structural / ordinary carbon steels (<0.5% C)"),
    4: ("P", "4140, medium hard steels for toughening, low-alloy steels"),
    5: ("P", "4340, harder steels for toughening, normal tool steels"),
    6: ("P", "D2, high-alloy steels with high hardness, difficult tool steels"),
    7: ("H", "A128 Grade A, hardened steels (42-56 HRc)"),
    8: ("M", "304, free-cutting stainless steels"), 9: ("M", "316, austenitic stainless steels"),
    10: ("M", "310, austenitic stainless steels"), 11: ("M", "330, duplex / difficult stainless steels"),
    12: ("K", "60-40-18, cast iron"), 13: ("K", "A536 80-55-06, malleable cast iron"),
    14: ("K", "A536 100-70-03, moderately difficult malleable cast iron"),
    15: ("K", "A536 120-90-02, difficult malleable cast iron"),
    16: ("N", "A380, aluminium alloys, low Si"), 17: ("N", "B390.0, aluminium alloys, high Si"),
    18: ("N", "CA937, copper alloys"), 19: ("S", "Discalloy, Fe-based superalloys"),
    20: ("S", "Stellite 21, Co-based superalloys"), 21: ("S", "Inconel 718, Ni-based superalloys"),
    22: ("S", "titanium alloys"),
}
TITLE_RE = re.compile(r"^(.+?)\s+-\s+(.+?)\s+-\s+(INCH|METRIC)\s+-\s+START VALUES$")
COOLANT = {"A": "air", "D": "dry", "E": "emulsion (flood)", "M": "mist"}
NUM_RE = re.compile(r"^\d*\.?\d+$")
RPM_TOL = 0.06


# Tables whose printed rpm is right and whose printed sf/min is not (checked by hand): (pdf page, tool prefix)
TRUST_RPM = {(133, "S545"), (78, "SB638")}     # p78: ball-nose copy finishing, rpm 1.5-2x under the sf/min at small diameters

# A block whose SMG label repeats an earlier block's on the page, with other values: (pdf page, tool prefix,
# printed SMGs) -> the SMGs it stands for (S545 p133: the second "E 12-13" block is ductile iron, E 14-15)
SMG_MISPRINTS = {(133, "S545", (12, 13)): (14, 15)}


def _diameter(t: str, unit: str) -> Optional[float]:
    """Header cell -> mm: '3', '12.5' (metric) or '1/8', '1-1/4', '1' (inch)."""
    t = re.sub(r"/{2,}", "/", t)        # "1//4" (Navigator p78, SB638): a doubled slash
    try:
        if unit == "METRIC":
            return float(t)
        whole, _, frac = t.partition("-") if "-" in t and "/" in t else ("0", "", t)
        return round(float(int(whole) + Fraction(frac)) * 25.4, 3)
    except (ValueError, ZeroDivisionError):
        return None


def _smgs(text: str) -> List[int]:
    """'1-2' -> [1, 2]; '12-13' -> [12, 13]; '8' -> [8]; '1-2, 5' -> [1, 2, 5]."""
    out = []
    for part in re.findall(r"\d+(?:\s*-\s*\d+)?", text):
        a, _, b = part.partition("-")
        out += list(range(int(a), int(b or a) + 1))
    return [n for n in out if n in OLD_SMG]


_OP_WORDS = re.compile(r"SLOT|MILLING|ROUGHING|FINISHING|RAMPING|PLUNG|PROFIL|CHAMFER|DEBURR|TROCHOIDAL|"
                       r"HELICAL|COPY|FACING|DRILL")


class _OpMatcher:
    """An operation banner: an all-caps line (letters, spaces, / and -) naming a milling operation."""
    @staticmethod
    def match(text: str) -> bool:
        return bool(re.fullmatch(r"[A-Z /-]+", text)) and bool(_OP_WORDS.search(text))


OP_RE = _OpMatcher()


def _is_fz(t: str) -> bool:
    """The fz label: "fz", or "fz(in)" in one word (MZN410R p153)."""
    return t == "fz" or t.lower().startswith("fz(")


def _is_n_line(ws) -> bool:
    return any(w[4] == "n" for w in ws) and any("min" in w[4] for w in ws)


def _cols(hdr, label_x, unit_hint):
    """Cutter diameter columns in mm. Inch headers use fractions (1/8, 1-1/4) and whole inches;
    metric headers use mm. unit_hint is 'INCH', 'METRIC' or '' (decided later from the rpm)."""
    words = []
    for w in (w for w in hdr if w[0] > label_x + 20):
        # "1 1/4" printed as two words -> "1-1/4"
        if words and "/" in w[4] and "/" not in words[-1][4] and w[0] - words[-1][2] < 8:
            p = words.pop()
            w = (p[0], p[1], w[2], w[3], f"{p[4]}-{w[4]}")
        words.append(w)
    if not words:
        return None, ""
    unit = unit_hint or ("INCH" if any("/" in w[4] for w in words) else "")
    out = []
    for w in words:
        mm = _diameter(w[4], unit or "METRIC")
        if mm is None:
            return None, ""
        out.append((_cx(w), mm, w[4]))
    return out, unit


def parse_niagara_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    L = _lines(page)
    rows: List[Dict] = []
    warnings: List[str] = []
    series = next((re.sub(r"^CUTTING DATA\s*-\s*", "", " ".join(w[4] for w in ws)).replace("™", "")
                   for y, ws in L[:3] if " ".join(w[4] for w in ws).startswith("CUTTING DATA")), "")
    titles = [(y, " ".join(w[4] for w in ws)) for y, ws in L if "START VALUES" in " ".join(w[4] for w in ws)]
    for t, (ty, title) in enumerate(titles):
        # "INCH" / "METRIC" in a title describes the data units, not always the diameters (a table titled
        # "- Inch" can list 2, 3, 4 mm cutters), so the rpm check decides unless the header has fractions
        unit_hint = ""
        head = re.sub(r"^CUTTING DATA\s*-\s*", "", title)
        parts = [p.strip() for p in re.split(r"\s+-\s+", head)]
        tools = parts[0].rstrip(",")
        if tools.upper().startswith("THREAD MILLS"):
            r, w = _parse_thread_mills(page, title, series, source)
            rows += r
            warnings += w
            continue
        title_ops = [p.lower() for p in parts[1:] if OP_RE.match(p.upper()) and "START VALUES" not in p.upper()]
        if not title_ops:
            # "CUTTING DATA -SR525, ... SLOT MILLING - START VALUES": operation glued to the tool list
            m = re.search(r"\s((?:SLOT|SIDE|FACE|COPY)[A-Z /]*)$", tools)
            if m:
                tools, title_ops = tools[:m.start()].rstrip(","), [m.group(1).lower()]
        # reach / length variants of one tool ("- 2 X D START VALUES", "- UP TO 4 X DIAMETER REACH LENGTH",
        # "E2 LENGTH") have their own tables; the variant is part of the operation
        reach = re.search(r"(?:UP TO\s+)?(\d+(?:\.\d+)?)\s*X\s*(?:D\b|DIAMETER)[A-Z ]*?(?=\s+-|\s+START|$)|\b(E\d) LENGTH",
                          title.upper())
        variant = (f"reach {reach.group(1)} x D" if reach.group(1) else f"{reach.group(2)} length") if reach else ""
        end = titles[t + 1][0] if t + 1 < len(titles) else 10_000
        band = [(y, ws) for y, ws in L if ty < y < end]
        zns = [int(ws[k + 2][4]) for y, ws in band[:12] for k in range(len(ws) - 2)
               if ws[k][4].upper() in ("ZN", "Z") and ws[k + 1][4] == "=" and ws[k + 2][4].isdigit()]
        zns += [int(m.group(1)) for y, ws in band[:12] for w in ws if (m := re.fullmatch(r"Zn?=(\d+)", w[4], re.I))]
        nlines = [(y, ws) for y, ws in band if _is_n_line(ws)]
        if not nlines:
            warnings.append(f"{where}: {tools}: no rpm lines; skipped")
            continue
        label_x = next(w[0] for w in nlines[0][1] if w[4] == "n")
        hdr = next(((y, ws) for y, ws in band if y < nlines[0][0] and any(w[4] in ("SMG", "GROUP") for w in ws)
                    and any(w[0] > label_x + 20 for w in ws)), None)
        if hdr is None:
            # SCS738R p82: the diameters (1/4 ... 3/4) sit on their own line just under "GROUP", above the rpm
            g_line = next(((y, ws) for y, ws in band if y < nlines[0][0] and any(w[4] in ("SMG", "GROUP") for w in ws)), None)
            below = next(((y, ws) for y, ws in band if g_line and g_line[0] < y < min(g_line[0] + 12, nlines[0][0])
                          and sum(1 for w in ws if w[0] > label_x + 20 and "/" in w[4] or re.fullmatch(r"\d+(?:\.\d+)?", w[4])
                                  and w[0] > label_x + 20) >= 2), None)
            # (DIAEPB p191: the diameters share their line with the "(max)" and "(sf / min)" labels; _cols
            # reads only the words right of the rpm label)
            if below is not None:
                hdr = (below[0], list(g_line[1]) + list(below[1]))
        if hdr is None:
            warnings.append(f"{where}: {tools}: diameter header not found; skipped")
            continue
        cols, unit = _cols(hdr[1], label_x, unit_hint)
        if cols is None:
            warnings.append(f"{where}: {tools}: cutter diameters not read; skipped")
            continue
        gap = min((b[0] - a[0] for a, b in zip(cols, cols[1:])), default=30)
        # Two tools side by side ("Zn = 4" over 2...12 mm, "Zn = 5" over 10, 12 mm): the diameter run
        # restarts where the second group begins; each group gets its own flute count.
        group_of, g = [], 0
        for k in range(len(cols)):
            if k and cols[k][1] <= cols[k - 1][1]:
                g += 1
            group_of.append(g)
        if g + 1 != max(len(zns), 1):
            # inch fractions ("1 1/4") hide where the next group starts: each column's flute count from its own
            # printed numbers, Zn = vf / (n x fz), snapped to the Zn values printed over the table
            by_numbers = _zn_by_numbers(band, nlines, cols, gap, label_x, zns) if len(zns) > 1 else None
            if by_numbers is None and (len(zns) > 1 or g):
                warnings.append(f"{where}: {tools}: {g + 1} column groups for {len(zns)} flute counts; skipped")
                continue
            if by_numbers is not None:
                group_of = by_numbers
        ap_x = next((_cx(w) for y, ws in band if y <= hdr[0] + 2 for w in ws if w[4] == "ap"), None)
        vc_x0 = next((w[0] for y, ws in band if y <= hdr[0] + 2 for w in ws if w[4].startswith("vc")), 200) - 15
        ae_x = next((_cx(w) for y, ws in band if y <= hdr[0] + 2 for w in ws if w[4] == "ae"), None)
        banners = [(y, " ".join(w[4] for w in ws).lower()) for y, ws in band
                   if OP_RE.match(" ".join(w[4] for w in ws).upper()) and not _is_n_line(ws)]

        def cells(ws):
            out = [None] * len(cols)
            for w in ws:
                if w[0] <= label_x + 20 or not NUM_RE.match(w[4]):
                    continue
                k = min(range(len(cols)), key=lambda i: abs(cols[i][0] - _cx(w)))
                if abs(cols[k][0] - _cx(w)) <= gap / 2:
                    out[k] = float(w[4])
            return out

        composite_group = ""
        seen_smgs = set()
        for b, (ny, nws) in enumerate(nlines):
            nxt = nlines[b + 1][0] if b + 1 < len(nlines) else end
            prev = nlines[b - 1][0] if b else hdr[0]
            # the coolant / nominal speed line sits between the rpm and fz lines; the SMG may be
            # printed a little above the rpm line, so the block starts just after the previous one
            block = [(y, ws) for y, ws in band if max(prev + 12, ny - 6) <= y < nxt - 6]
            if any(w[4] in ("Feed/tooth", "RPM") for y, ws in block for w in ws):
                continue        # the page legend ("fz [in] = Feed/tooth, vf [in/min] = Feed rate"), not a row
            fz_ws = next((ws for y, ws in block if any(_is_fz(w[4]) for w in ws)), None)
            vf_ws = next((ws for y, ws in block if any(w[4] == "vf" for w in ws)), None)
            if fz_ws is None or vf_ws is None:
                warnings.append(f"{where}: {tools}: block at y={ny:.0f} without fz / vf lines; skipped")
                continue
            vf_y = next(y for y, ws in block if ws is vf_ws)
            # high-feed cutters add a "max (ap)" line under vf: the largest depth of cut per diameter (p153)
            amax_ws = next((ws for y, ws in band if vf_y < y < nxt - 6 and any(w[4] == "max" for w in ws)
                            and any(w[4].startswith("(ap") for w in ws)), None)
            # the speed range is on the vf line or on a line just under it
            range_ws = vf_ws + [w for y, ws in block if vf_y < y <= vf_y + 12 for w in ws]
            block = [(y, ws) for y, ws in block if y <= vf_y + 1]
            left = [w for y, ws in block for w in ws if w[0] < label_x - 5]
            coolant = "/".join(w[4] for w in left if w[4] in COOLANT and w[0] < vc_x0)
            first_num_x = min(x for x in (vc_x0, ap_x, ae_x, 999) if x)
            # SMG cells: "1-2", "12 - 13", "7a", "(48-56 HRc)"; never a decimal like the ap value "2.00"
            smg_words = [w[4] for w in left if 55 < w[0] < first_num_x - 8 and re.match(r"^[\d(-]", w[4])
                         and "." not in w[4]]
            smg_text = " ".join(smg_words)
            sub = re.search(r"\b(\d+[a-z])\b", smg_text)          # "7a": a sub-group of SMG 7
            smgs = _smgs(re.sub(r"\(.*?\)|\(.*$", "", smg_text))   # drop "(48-56 HRc)"
            nominal = next((float(w[4]) for y, ws in block if ws is not fz_ws and ws is not vf_ws
                            for w in ws if vc_x0 < w[0] < label_x - 5 and NUM_RE.match(w[4])), None)
            rng = re.search(r"(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)",
                            " ".join(w[4] for w in range_ws if vc_x0 < w[0] < label_x - 5))
            ap = next((w[4] for w in fz_ws if ap_x and abs(_cx(w) - ap_x) < 15 and NUM_RE.match(w[4])), None)
            ae = next((w[4] for w in fz_ws if ae_x and abs(_cx(w) - ae_x) < 15 and NUM_RE.match(w[4])), None)
            # diamond-coated tools name the material instead ("GRAPHITE", "PLASTIC (SOFT)", "CFRP")
            named = " ".join(w[4] for w in left if w[0] < first_num_x - 8 and len(w[4]) > 1
                             and re.fullmatch(r"\(?[A-Z][A-Z/&-]*\)?", w[4]))
            # the vertical THERMOPLAST / THERMOSET label spans a CFRP and a GRP row but reads with the first:
            # carry it down to the composite rows under it (p191)
            q = re.search(r"\bTHERMO(?:PLAST|SET)\b", named)
            if q:
                composite_group = q.group(0)
            elif named in ("CFRP", "GRP") and composite_group:
                named = f"{named} {composite_group}"
            if not smgs and named and nominal is not None:
                smgs = [named]
            if not smgs or nominal is None:
                warnings.append(f"{where}: {tools}: SMG or speed not read at y={ny:.0f}; skipped")
                continue
            smg_fix = {}
            fix = next((v for (p_, t_, sm), v in SMG_MISPRINTS.items()
                        if p_ == page.number + 1 and tools.startswith(t_) and sm == tuple(smgs)), None)
            if fix and tuple(smgs) in seen_smgs:
                smg_fix = {"misprint": f"second block printed as SMG {smgs[0]}-{smgs[-1]}; read as "
                                       f"SMG {fix[0]}-{fix[-1]}, which the table otherwise lacks (checked by hand)"}
                smgs = list(fix)
            seen_smgs.add(tuple(smgs))
            rpm, fz = cells(nws), cells(fz_ws)
            amax = cells(amax_ws) if amax_ws else [None] * len(cols)
            # inch or metric header: the reading that makes the printed rpm agree with the speed
            if not unit:
                def fits(mm_of):
                    ok = [abs(r - nominal * 12 / (math.pi * mm_of(c) / 25.4)) <= RPM_TOL * r
                          for c, r in zip(cols, rpm) if r]
                    return sum(ok)
                as_mm = fits(lambda c: c[1])
                as_in = fits(lambda c: _diameter(c[2], "INCH") or 1e9)
                unit = "INCH" if as_in > as_mm else "METRIC"
                if unit == "INCH":
                    cols = [(c[0], _diameter(c[2], "INCH"), c[2]) for c in cols]
            lo, hi = (float(rng.group(1)), float(rng.group(2))) if rng else (None, None)
            if lo is not None and not lo <= nominal <= hi:
                warnings.append(f"{where}: {tools} SMG {smgs}: speed range {lo:g}-{hi:g} doesn't contain "
                                f"{nominal:g} sf/min; range left out")
                lo = hi = None
            operation = next((op for y, op in reversed(banners) if y < ny), None) or (title_ops[0] if title_ops else "")
            for k, (cx, dc, printed) in enumerate(cols):
                zn = zns[group_of[k]] if zns else None
                op = ", ".join(x for x in (operation, variant, f"ap = {ap} x Dc" if ap else "", f"ae = {ae} x Dc" if ae else "",
                                           f"Zn = {zn}" if zn else "") if x)
                if fz[k] is None:
                    continue
                expect = nominal * 12 / (math.pi * dc / 25.4)
                cell_sfm, rpm_note = nominal, {}
                if rpm[k] and abs(rpm[k] - expect) > RPM_TOL * expect and \
                        any(page.number + 1 == p and tools.startswith(t) for p, t in TRUST_RPM):
                    # the printed rpm is the one to run (checked by hand): the speed is worked back from it
                    cell_sfm = round(rpm[k] * math.pi * dc / 25.4 / 12)
                    rpm_note = {"speed_note": f"printed {nominal:g} sf/min doesn't match the printed rpm {rpm[k]:g}; "
                                              f"the rpm is trusted (checked by hand), so vc = {cell_sfm} sf/min"}
                elif rpm[k] is None or abs(rpm[k] - expect) > RPM_TOL * expect:
                    warnings.append(f"{where}: {tools} {operation} SMG {smgs} D {printed}: rpm {rpm[k]} doesn't "
                                    f"match {nominal:g} sf/min (expected {expect:.0f}); cell skipped")
                    continue
                for n in smgs:
                    if isinstance(n, str):          # named non-metallic material
                        iso, rep, code = "O", n.lower(), n
                    else:
                        iso, rep = OLD_SMG[n]
                        code = f"SMG{sub.group(1)}" if sub and len(smgs) == 1 else f"SMG{n}"
                    rows.append({
                        "brand": BRAND, "grade": tools, "catalog_number": "", "tool_family": f"Niagara {tools}",
                        "operation": op, "iso_group": iso, "material_code": code, "cmc_no": "",
                        "material": f"old SMG {code[3:]}: {rep}" if code.startswith("SMG") else rep, "hardness_hb": None, "hardness": "", "kc1_n_mm2": None,
                        "application": "MILLING", "feed_type": "fz", "values_paired": False,
                        "dc_min_mm": dc, "dc_max_mm": dc,
                        "fn_min_mm_rev": None, "fn_mid_mm_rev": round(fz[k] * 25.4, 4), "fn_max_mm_rev": None,
                        "vc_at_fn_min_m_min": round(lo / 3.28084, 1) if lo and not rpm_note else None,
                        "vc_at_fn_mid_m_min": round(cell_sfm / 3.28084, 1),
                        "vc_at_fn_max_m_min": round(hi / 3.28084, 1) if hi and not rpm_note else None,
                        "modifiers": {"grade_note": "the table prints no grade; the tool names are used as the grade",
                                      "series": series, "start_values": True,
                                      "printed_inch": {"vc_sfm": [lo, nominal, hi], "fz_in": fz[k], "diameter": printed},
                                      "material_group_note": "Niagara uses Seco's older numeric material groups "
                                                             "(SMG 1-22), not today's P1, M1 ... codes"}
                                     | rpm_note | smg_fix
                                     | ({"coolant": ", ".join(COOLANT[c] for c in coolant.split("/"))} if coolant else {})
                                     | ({"smg_printed": sub.group(1)} if sub else {})
                                     | ({"ap_x_dc": float(ap)} if ap else {}) | ({"ae_x_dc": float(ae)} if ae else {})
                                     | ({"ap_max_in": amax[k], "ap_max_mm": round(amax[k] * 25.4, 3)} if amax[k] else {}),
                        "source": source, "page": page.number + 1,
                    })
    return _fix_fz_misprints(rows, warnings, where), warnings


# Tools whose SMG 5-6 feeds are printed 10x too high (CM260 / CM290 p237, CM460 / CM490 p239 of the
# Navigator: 0.00240" for 0.00024"), checked by hand
DECIMAL_SLIP = {("CM260", 5), ("CM260", 6), ("CM460", 5), ("CM460", 6)}


def _fix_fz_misprints(rows: List[Dict], warnings: List[str], where: str) -> List[Dict]:
    """A feed far above the rest of its table column (> 5x the median at that diameter) is a misprint:
    SMG 19 rows in the "M" tables (printed ~ 0.003-0.0045 x Dc, ~25x the other groups) take the SMG 20
    feed of the same column (same speed and engagement); the DECIMAL_SLIP rows are divided by 10."""
    cols: Dict[tuple, List[Dict]] = {}
    for r in rows:
        cols.setdefault((r["grade"], r["operation"], r["dc_min_mm"]), []).append(r)
    for (tools, op, dc), rs in cols.items():
        fz = sorted(r["fn_mid_mm_rev"] for r in rs)
        med = fz[len(fz) // 2]
        for r in rs:
            if r["fn_mid_mm_rev"] <= 5 * med:
                continue
            code, printed = r["material_code"], r["fn_mid_mm_rev"]
            smg20 = next((x for x in rs if x["material_code"] == "SMG20"), None)
            if code == "SMG19" and smg20:
                r["fn_mid_mm_rev"] = smg20["fn_mid_mm_rev"]
                note = "SMG 19 feed printed ~25x the other groups (catalog formula error); the SMG 20 feed of the same column is used (same speed and engagement)"
            elif code[3:].isdigit() and any(tools.startswith(t) and int(code[3:]) == n for t, n in DECIMAL_SLIP):
                r["fn_mid_mm_rev"] = round(printed / 10, 5)
                note = "feed printed 10x too high (decimal slip, e.g. 0.00240 for 0.00024 in); divided by 10"
            else:
                warnings.append(f"{where}: {tools} {op} {code} D {dc:g}: feed {printed} mm is > 5x the column; kept as printed")
                continue
            r["modifiers"] = r["modifiers"] | {"misprint": note, "fz_printed_mm": printed}
    return rows


def _parse_thread_mills(page: pymupdf.Page, title: str, series: str, source: str) -> Tuple[List[Dict], List[str]]:
    """THREAD MILLS - INCH|METRIC tables (p278/279 of the catalog): one header row of cutter diameters under
    "Zn = 3" / "Zn = 4", then per SMG block: [coolant] SMG, nominal speed, n line, fz line, speed range,
    vf line. Unlike the other tables, the METRIC one is printed in m/min and mm."""
    where = f"page {page.number + 1}"
    rows: List[Dict] = []
    warnings: List[str] = []
    unit = "METRIC" if "METRIC" in title.upper() else "INCH"
    tok = [t.strip() for t in page.get_text().split("\n") if t.strip()]
    i = tok.index("THREAD MILLING")
    zi = [k for k in range(i, i + 15) if re.fullmatch(r"Zn = \d", tok[k])]
    if len(zi) != 2:
        return rows, [f"{where}: thread mill table: Zn headings not found; skipped"]
    k = zi[-1] + 1
    printed = []
    while not re.fullmatch(r"[PMKNSHO]", tok[k]):
        printed.append(tok[k])
        k += 1
    dcs = [_diameter(t, unit) for t in printed]
    # the narrower half of the columns sits under "Zn = 3" (9 inch / 12 metric cutters, split as printed)
    split = {"INCH": 6, "METRIC": 7}[unit]
    to_mm, sp_to_m = (25.4, 1 / 3.28084) if unit == "INCH" else (1.0, 1.0)
    n_lab = re.compile(r"^n [\[(]")
    nd = len(dcs)
    prev_end = k
    for j in [j for j in range(k, len(tok)) if n_lab.match(tok[j])]:
        rpm, fz = tok[j + 1:j + 1 + nd], tok[j + 2 + nd:j + 2 + 2 * nd]
        lo, hi = tok[j + 2 + 2 * nd], tok[j + 4 + 2 * nd]
        vf = tok[j + 6 + 2 * nd:j + 6 + 3 * nd]
        nominal = float(tok[j - 1])
        # walk back over the label cells: SMG numbers (or a named material), the coolant code, ISO letter
        back, prev_end = tok[prev_end:j - 1], j + 6 + 3 * nd
        back = [b for b in back if not re.fullmatch(r"[PMKNSH]", b) and not b.startswith(">")]
        coolant = next((b for b in back if re.fullmatch(r"[ADEM](?: / [ADEM])*", b)), "")
        label = next((b for b in back if b != coolant), "")
        try:
            rpm, fz, vf = [float(x) for x in rpm], [float(x) for x in fz], [float(x) for x in vf]
            lo, hi = float(lo), float(hi)
        except ValueError:
            warnings.append(f"{where}: thread mill block {label}: cells not read; skipped")
            continue
        smgs: list = _smgs(label) or ([label.upper()] if label.isalpha() else [])
        if not smgs:
            warnings.append(f"{where}: thread mill block at '{tok[j - 1]}': SMG not read; skipped")
            continue
        rng_note = {}
        if not lo <= nominal <= hi or hi > 2 * nominal:
            rng_note = {"range_note": f"printed range {lo:g}-{hi:g} doesn't fit the start speed {nominal:g} "
                                      f"(misprint); range left out"}
            lo = hi = None
        for c, dc in enumerate(dcs):
            zn = 3 if c < split else 4
            expect = (nominal * 12 / (math.pi * dc / 25.4)) if unit == "INCH" else nominal * 1000 / (math.pi * dc)
            if abs(rpm[c] - expect) > RPM_TOL * expect:
                warnings.append(f"{where}: thread mill SMG {label} D {printed[c]}: rpm {rpm[c]:g} doesn't match "
                                f"{nominal:g} (expected {expect:.0f}); cell skipped")
                continue
            for n in smgs:
                if isinstance(n, str):
                    iso, rep, code = "O", n.lower(), n
                else:
                    (iso, rep), code = OLD_SMG[n], f"SMG{n}"
                rows.append({
                    "brand": BRAND, "grade": "Thread Mills", "catalog_number": "", "tool_family": "Niagara thread mills",
                    "operation": f"thread milling, Zn = {zn}", "iso_group": iso, "material_code": code, "cmc_no": "",
                    "material": f"old SMG {n}: {rep}" if code.startswith("SMG") else rep,
                    "hardness_hb": None, "hardness": "", "kc1_n_mm2": None,
                    "application": "MILLING", "feed_type": "fz", "values_paired": False,
                    "dc_min_mm": dc, "dc_max_mm": dc,
                    "fn_min_mm_rev": None, "fn_mid_mm_rev": round(fz[c] * to_mm, 4), "fn_max_mm_rev": None,
                    "vc_at_fn_min_m_min": round(lo * sp_to_m, 1) if lo else None,
                    "vc_at_fn_mid_m_min": round(nominal * sp_to_m, 1),
                    "vc_at_fn_max_m_min": round(hi * sp_to_m, 1) if hi else None,
                    "modifiers": {"grade_note": "the table prints no grade; the tool names are used as the grade",
                                  "series": series, "start_values": True, "zn": zn,
                                  f"printed_{'inch' if unit == 'INCH' else 'metric'}": {
                                      "vc": [lo, nominal, hi], "fz": fz[c], "rpm": rpm[c], "vf": vf[c],
                                      "diameter": printed[c]},
                                  "feed_note": "the printed vf is n x fz x Zn at the cutting edge; on a helical "
                                               "interpolation program the tool-centre feed, vf x (thread major "
                                               "diameter - Dc) / thread major diameter for internal threads",
                                  "material_group_note": "Niagara uses Seco's older numeric material groups "
                                                         "(SMG 1-22), not today's P1, M1 ... codes"}
                                 | rng_note
                                 | ({"coolant": ", ".join(COOLANT[x.strip()] for x in coolant.split("/"))} if coolant else {}),
                    "source": source, "page": page.number + 1,
                })
    return rows, warnings


def _zn_by_numbers(band, nlines, cols, gap, label_x, zns) -> Optional[List[int]]:
    """Index into zns per column from the first block's rpm, fz and vf lines (vf = n x fz x Zn), or None
    when a column can't be matched within 15 % or the flute counts don't run left to right."""
    def cells(ws):
        out = [None] * len(cols)
        for w in ws:
            if w[0] <= label_x + 20 or not NUM_RE.match(w[4]):
                continue
            k = min(range(len(cols)), key=lambda i: abs(cols[i][0] - _cx(w)))
            if abs(cols[k][0] - _cx(w)) <= gap / 2:
                out[k] = float(w[4])
        return out
    ny = nlines[0][0]
    nxt = nlines[1][0] if len(nlines) > 1 else 10_000
    fz_ws = next((ws for y, ws in band if ny < y < nxt and any(_is_fz(w[4]) for w in ws)), None)
    vf_ws = next((ws for y, ws in band if ny < y < nxt and any(w[4] == "vf" for w in ws)), None)
    if fz_ws is None or vf_ws is None:
        return None
    n, fz, vf = cells(nlines[0][1]), cells(fz_ws), cells(vf_ws)
    zs = [float(z) for z in zns]
    out = []
    for a, b, c in zip(n, fz, vf):
        if not a or not b or not c:
            return None
        z = c / (a * b)
        i = min(range(len(zs)), key=lambda j: abs(zs[j] - z))
        if abs(zs[i] - z) > 0.15 * zs[i] + 0.5 or (out and i < out[-1]):
            return None
        out.append(i)
    return out


def parse_niagara(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            if "START VALUES" not in page.get_text():
                continue
            r, w = parse_niagara_page(page, source)
            rows += r
            warnings += w
    # A table printed twice gives identical rows (kept once); rows that collide with different values
    # can't be told apart and are left out.
    from cncpal_common import CUTTING_DATA_DEFAULTS, CUTTING_DATA_KEY
    groups: Dict[tuple, List[Dict]] = {}
    for r in rows:
        groups.setdefault(tuple((CUTTING_DATA_DEFAULTS | r).get(c) for c in CUTTING_DATA_KEY), []).append(r)
    out = []
    for rs in groups.values():
        vals = {(r["fn_mid_mm_rev"], r["vc_at_fn_min_m_min"], r["vc_at_fn_mid_m_min"], r["vc_at_fn_max_m_min"]) for r in rs}
        if len(vals) == 1:
            out.append(rs[0])
        else:
            warnings.append(f"page {rs[0]['page']}: {rs[0]['tool_family']} {rs[0]['operation']} {rs[0]['material_code']} "
                            f"D {rs[0]['dc_min_mm']:g}: printed with different values; left out")
    return out, warnings
