"""Section readers for Walter's cutting-data tables -> cutting_data rows.

Each reader takes a Spread (walter_catalog.Spread) and returns rows in the cutting_data shape. The tables:

* turning (General Catalogue 2017, A 2): vc at three feeds per grade (values_paired).
* Walter Cut grooving / parting off (A 3): one starting vc per grade; the right page holds both operations.
* thread turning (A 4): vc per grade for two pitch ranges.
* hole-making (Technical Compendium Holemaking 2024; Perform line catalogue 2021): per tool a vc and a feed
  rating number VRR; the feed comes from the VRR chart for each chart diameter in the tool's range.
* precision boring / boring (2024): vc per grade per overhang L/D (or per geometry).
* tapping (2017, B 7 / Perform line): vc per tap type and thread depth; feed = pitch.
* milling (2017, C): vc per grade (indexable) or product family (solid carbide / HSS) per ae/Dc.
"""
import re
from typing import Dict, List, Optional, Tuple

from walter_catalog import (BRAND, FEED_TOKEN, Spread, attrs_at, fz_for, grade_columns, grid, label_lines, num,
                            paired_rows, phrases, best_line, columns, assign, title, vrr_feed)

NUM = re.compile(r"^\d+(?:,\d+)?")


def iso(g: str) -> str:
    return g[0] if g[0] in "PMKNSH" else ""


def base(group: str, source: str, page: int, application: str, grade: str, **kw) -> Dict:
    r = {"brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": "", "operation": "",
         "material_code": group, "cmc_no": "", "hardness": "", "application": application, "feed_type": "fn",
         "dc_min_mm": None, "dc_max_mm": None, "iso_group": iso(group), "material": f"Walter machining group {group}",
         "fn_min_mm_rev": None, "fn_mid_mm_rev": None, "fn_max_mm_rev": None,
         "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": None,
         "values_paired": True, "ap_mm": None, "modifiers": {}, "source": source, "page": page}
    r.update(kw)
    return r


def lead(t: str) -> Optional[float]:
    m = NUM.match(t or "")
    return num(m.group(0)) if m else None


# ---- turning ---------------------------------------------------------------------------------------------------

def turning(sp: Spread, source: str, allow_star: bool = False) -> List[Dict]:
    t, sub = title(sp)
    shape = re.sub(r"^Cutting data for turning inserts\s*[–-]\s*", "", t).strip()
    family = f"Turning inserts – {shape}" if shape else "Turning inserts"
    out = []
    for page, pno in (("L", sp.left_index + 1), ("R", sp.left_index + 2)):
        for r in paired_rows(sp, page, allow_star):
            pairs = [(f, v) for f, v in zip(r["feeds"], r["speeds"]) if v is not None]
            if not pairs:
                continue
            for g in r["grades"]:
                row = base(r["group"], source, pno, "GENERAL TURNING", g, tool_family=family,
                           modifiers={"grade_type": r["type"], "speed_note": "vc at the feeds printed for this grade"})
                if r.get("starred"):
                    row["modifiers"]["catalog_note"] = "* comply with limit speeds"
                cols = (("fn_min_mm_rev", "vc_at_fn_min_m_min"), ("fn_mid_mm_rev", "vc_at_fn_mid_m_min"),
                        ("fn_max_mm_rev", "vc_at_fn_max_m_min"))
                if len(pairs) == 1:
                    use = [cols[1]]
                elif len(pairs) == 2:
                    use = [cols[0], cols[2]]
                else:
                    use = list(cols)
                for (fc, vcc), (f, v) in zip(use, pairs):
                    row[fc], row[vcc] = f, v
                out.append(row)
    return out


# ---- Walter Cut grooving / parting off ----------------------------------------------------------------------------

GRADE_PAT = re.compile(r"^(W[A-Z]{1,3}\d{2,3}[A-Z]?|WK1|WS10)$")


def walter_cut(sp: Spread, source: str) -> List[Dict]:
    """The left page and the first part of the right page are "1. Grooving and recessing"; "2. Parting off" starts
    at the first grade column printed a second time."""
    out, seen, parting = [], set(), False
    for page, pno in (("L", sp.left_index + 1), ("R", sp.left_index + 2)):
        for names, x0, x1, mt in grade_columns(sp.header(page)):
            if any(n in seen for n in names):
                parting = True
            seen.update(names)
            xc = (x0 + x1) / 2
            op = "parting off" if parting else "grooving and recessing"
            for g, y in sp.rows:
                vs = [w for w in sp.row_cells(y, page) if re.match(r"^\d{1,4}$", w.text) and abs(w.xc - xc) <= 16]
                if not vs:
                    continue
                for n in names:
                    out.append(base(g, source, pno, "PARTING AND GROOVING", n, tool_family="Walter Cut", operation=op,
                                    vc_at_fn_mid_m_min=float(vs[0].text), values_paired=False,
                                    modifiers={"speed_note": "starting value for the cutting speed"}))
    return out


# ---- thread turning ---------------------------------------------------------------------------------------------

PITCH = re.compile(r"^\d+(?:,\d+)?–\d+(?:,\d+)?$")


def thread_turning(sp: Spread, source: str) -> List[Dict]:
    out = []
    for page, pno in (("L", sp.left_index + 1), ("R", sp.left_index + 2)):
        head = sp.header(page)
        grades = grade_columns(head)
        if not grades:
            continue
        ps = phrases(head)
        mm = [p for p in ps if p.text == "Pitch [mm]"]
        if not mm:
            continue
        subs = sorted([p for p in ps if abs(p.y0 - mm[0].y0) < 3.5 and PITCH.match(p.text)], key=lambda p: p.x0)
        tpi = [p for p in ps if p.text == "Pitch [TPI]"]
        tpis = sorted([p for p in ps if tpi and abs(p.y0 - tpi[0].y0) < 3.5 and PITCH.match(p.text)], key=lambda p: p.x0)
        centers = [(g[1] + g[2]) / 2 for g in grades]
        for g, y in sp.rows:
            a = assign(sp.row_cells(y, page), [s.xc for s in subs], 16)
            for i, ws in a.items():
                v = lead(ws[0].text)
                if v is None:
                    continue
                gi = min(range(len(grades)), key=lambda k: abs(centers[k] - subs[i].xc))
                names, _, _, mt = grades[gi]
                lo, hi = [num(x) for x in subs[i].text.split("–")]
                tp = next((t.text for t in tpis if abs(t.xc - subs[i].xc) < 12), "")
                for n in names:
                    out.append(base(g, source, pno, "THREAD TURNING", n, operation=f"pitch {subs[i].text} mm",
                                    vc_at_fn_mid_m_min=v, values_paired=False,
                                    modifiers={"grade_type": mt, "pitch_mm": f"{lo}-{hi}", "pitch_tpi": tp,
                                               "feed_note": "feed = thread pitch"}))
    return out


# ---- hole-making: vc + VRR per tool ---------------------------------------------------------------------------------

VCSUB = re.compile(r"^(v ?c|VC ?RR|VRR)$")
DESIG = re.compile(r"^(?:[A-Z]{1,2}\d{3,5}[A-Z]*|[A-Z]\d{4}[A-Z]*)$")
RANGE = re.compile(r"^(\d+(?:,\d+)?)\s*[–-]\s*(\d+(?:,\d+)?)$")


def tool_columns(sp: Spread, page: str):
    """Hole-making tool columns: [(vc x, VRR x, centre, half-width, kind 'vc'|'VCRR')] from the "vc VRR" line."""
    ps = phrases(sp.header(page))
    subs = columns(best_line(ps, VCSUB))
    cols = []
    for i, (x, t, *_) in enumerate(subs):
        if t.replace(" ", "") in ("vc", "VCRR") and i + 1 < len(subs) and subs[i + 1][1] == "VRR":
            cols.append([x, subs[i + 1][0], t.replace(" ", "")])
    out = []
    for k, (xv, xr, kind) in enumerate(cols):
        c = (xv + xr) / 2
        nxt = cols[k + 1][0] if k + 1 < len(cols) else None
        prv = cols[k - 1][1] if k else None
        half = min([abs(c - (nxt or 9e9)), abs(c - (prv or -9e9))]) / 2 if (nxt or prv) else 35
        out.append((xv, xr, c, max(20, min(half, 45)), kind))
    return out


def tool_attrs(sp: Spread, page: str, c: float, half: float) -> Dict[str, str]:
    labels = sorted(label_lines(sp).items(), key=lambda kv: kv[1])
    out = {}
    for i, (name, y) in enumerate(labels):
        y2 = labels[i + 1][1] if i + 1 < len(labels) else y + 9
        ws = sp.L if page == "L" else sp.R
        xmin = (sp.label_x + 15) if page == "L" else 0
        lines = {}
        for w in ws:
            if y - 3 <= w.y0 < y2 - 3 and abs(w.xc - c) <= half and w.x0 > xmin:
                lines.setdefault(round(w.y0 / 3), []).append(w)
        txt = " / ".join(" ".join(w.text for w in sorted(l, key=lambda w: w.x0)) for _, l in sorted(lines.items()))
        key = name.split()[0].rstrip(".:/").lower()
        out[key] = txt
    return out


def _depth(sp: Spread, page: str, c: float) -> str:
    """Drilling depth ("3 × Dc") printed above the tool columns (it can span several)."""
    ws = sp.L if page == "L" else sp.R
    ys = [w.y0 for w in sp.L if w.text == "depth" and 100 < w.y0 < 130]
    if not ys:
        return ""
    ps = [p for p in phrases([w for w in ws if abs(w.y0 - ys[0]) < 3.5]) if "Dc" in p.text.replace(" ", "") and "×" in p.text]
    if not ps:
        return ""
    return re.sub(r"\s*×\s*D\s*c", " × Dc", min(ps, key=lambda p: abs(p.xc - c)).text)


def holemaking(sp: Spread, source: str, charts, application: str = "DRILLING", family_hint: str = "") -> List[Dict]:
    t, sub = title(sp)
    out = []
    for page, pno in (("L", sp.left_index + 1), ("R", sp.left_index + 2)):
        if page == "R" and not sp.R:
            continue
        for xv, xr, c, half, kind in tool_columns(sp, page):
            at = tool_attrs(sp, page, c, half)
            desig = at.get("designation", "")
            codes = [x for x in re.split(r"[\s/]+", desig) if DESIG.match(x)]
            name = " ".join(x for x in re.split(r"\s+", desig.replace(" / ", " ")) if x not in codes and x != "/").strip()
            if not codes:
                continue
            m = RANGE.match((at.get("dia") or at.get("diameter") or "").replace(" ", ""))
            dmin, dmax = (num(m.group(1)), num(m.group(2))) if m else (None, None)
            grade = at.get("coating/grade") or at.get("coating") or ""
            mat = at.get("cutting", "")
            if not grade or grade.lower() == "uncoated":
                grade = mat if mat else (grade or codes[0])
            depth = _depth(sp, page, c)
            dcs = sorted({d for dcs_, _ in charts for d in dcs_ if dmin is not None and dmin <= d <= dmax}) if charts else []
            for g, y in sp.rows:
                cells = [w for w in sp.row_cells(y, page) if abs(w.xc - c) <= half + 6]
                vcw = [w for w in cells if abs(w.xc - xv) <= 11 and re.match(r"^\d+$", w.text)]
                vrw = [w for w in cells if abs(w.xc - xr) <= 11 and re.match(r"^\d+(?:,\d+)?", w.text)]
                if not vcw or kind != "vc":
                    continue
                vc = float(vcw[0].text)
                vrr = lead(vrw[0].text) if vrw else None
                flags = "".join(w.text for w in cells if w.text in ("E", "O", "M", "L") and w.xc > xr)
                mods = {"speed_note": "starting value for the cutting speed", "coolant": flags}
                if depth:
                    mods["drilling_depth"] = depth
                if vrr is not None:
                    mods["vrr"] = vrr
                fam = name or family_hint or sub
                op = sub if sub and not sub.startswith("(") else ""
                if depth:
                    op = f"{op}; drilling depth {depth}" if op else f"drilling depth {depth}"
                bands = []
                if vrr is not None and dcs:
                    for i, d in enumerate(dcs):
                        lo = dmin if i == 0 else round((dcs[i - 1] + d) / 2, 3)
                        hi = dmax if i == len(dcs) - 1 else round((d + dcs[i + 1]) / 2, 3)
                        f = vrr_feed(charts, vrr, d)
                        if f:
                            bands.append((lo, hi, d, f))
                for code in codes:
                    if bands:
                        for lo, hi, d, f in bands:
                            out.append(base(g, source, pno, application, grade, catalog_number=code, tool_family=fam,
                                            operation=op, dc_min_mm=lo, dc_max_mm=hi, fn_mid_mm_rev=f,
                                            vc_at_fn_mid_m_min=vc, values_paired=False,
                                            modifiers=dict(mods, printed_diameter_mm=d,
                                                           feed_note=f"feed from Walter's feed rate chart, VRR {vrr:g} at Ø {d:g} mm")))
                    else:
                        out.append(base(g, source, pno, application, grade, catalog_number=code, tool_family=fam,
                                        operation=op, dc_min_mm=dmin, dc_max_mm=dmax, vc_at_fn_mid_m_min=vc,
                                        values_paired=False, modifiers=mods))
    return out


# ---- grade x sub-column tables (boring L/D, milling ae/Dc, tapping depth) ---------------------------------------------

def grade_grid(sp: Spread, source: str, sub_pat: re.Pattern, application: str, family: str, op_of, feed_type="fn",
               extra=None) -> List[Dict]:
    out = []
    for page, pno in (("L", sp.left_index + 1), ("R", sp.left_index + 2)):
        if page == "R" and not sp.R:
            continue
        owners, subs, rows = grid(sp, page, sub_pat, GRADE_PAT)
        if not owners:
            continue
        for g, cells in rows:
            for i, txt in cells.items():
                v = lead(txt)
                if v is None or not re.match(r"^\d", txt):
                    continue
                x, st, oi = subs[i]
                for n in owners[oi][1]:
                    mods = {"speed_note": "starting value for the cutting speed"}
                    if extra:
                        mods.update(extra(st))
                    out.append(base(g, source, pno, application, n, tool_family=family, operation=op_of(st),
                                    feed_type=feed_type, vc_at_fn_mid_m_min=v, values_paired=False, modifiers=mods))
    return out


# ---- solid carbide / HSS milling: vc per product family per ae/Dc, fz from the feed tables ---------------------------

AESUB = re.compile(r"^(1/\d+|VT)(?: \d)?$")
FAMILY = re.compile(r"^(?=.*\d)[A-Z]{1,3}[0-9A-Z]{3,8}$")


def solid_milling(sp: Spread, source: str, tables, application: str = "MILLING") -> List[Dict]:
    t, _ = title(sp)
    op_base = re.sub(r"^Cutting data for\s*", "", t)
    out = []
    for page, pno in (("L", sp.left_index + 1), ("R", sp.left_index + 2)):
        if page == "R" and not sp.R:
            continue
        ws = sp.L if page == "L" else sp.R
        xmin = (sp.label_x + 15) if page == "L" else 0
        ps = phrases(sp.header(page, 100))
        subs = columns(best_line(ps, AESUB))
        if not subs:
            continue
        # tool blocks end at each VT column
        blocks, cur = [], []
        for x, s in subs:
            cur.append((x, s))
            if s.startswith("VT"):
                blocks.append(cur); cur = []
        prod = [w for w in ws if w.text == "Product" and w.y0 < (sp.top or 0)]
        dia_ws = [w for w in ws if w.text == "Ø" and w.y0 < (sp.top or 0) and w.x0 > xmin]
        if not prod or not dia_ws:
            continue
        py = min(w.y0 for w in prod)
        dy = min(w.y0 for w in dia_ws)
        zy = [w.y0 for w in ws if w.text.lower() == "z" and dy < w.y0 < dy + 20]
        sv = [w.y0 for w in ws if w.text == "Starting" and w.y0 > dy]
        gy0 = (zy[0] if zy else dy) + 6
        gy1 = (sv[0] if sv else gy0 + 20) - 2
        for b in blocks:
            x0 = b[0][0] - 25
            x1 = b[-1][0] + 12
            inb = lambda w: x0 <= w.xc <= x1 and w.x0 > xmin
            codes = [w.text for w in ws if inb(w) and py + 8 < w.y0 < dy - 5 and FAMILY.match(w.text)]
            names = [w.text for w in ws if inb(w) and py + 8 < w.y0 < dy - 5 and not FAMILY.match(w.text)
                     and not re.match(r"^\d+°$", w.text) and w.text not in ("λ", "/")]
            drow = " ".join(w.text for w in sorted([w for w in ws if inb(w) and abs(w.y0 - dy) < 3], key=lambda w: w.x0))
            m = re.search(r"Ø\s*(\d+(?:,\d+)?)(?:\s*[–-]\s*(\d+(?:,\d+)?))?\s*mm", drow)
            if not codes or not m:
                continue
            dmin = num(m.group(1)); dmax = num(m.group(2)) if m.group(2) else dmin
            grade = " ".join(w.text for w in sorted([w for w in ws if inb(w) and gy0 <= w.y0 < gy1], key=lambda w: w.x0)).strip()
            grade = grade.replace(" / ", "/") or codes[0]
            kind = "HSS end mill" if op_base.startswith("HSS") else ("PCD end mill" if "PCD" in op_base else "Solid carbide end mill")
            fam = f"{kind} {' '.join(dict.fromkeys(names))}".strip()
            ratios = [(x, s) for x, s in b if not s.startswith("VT")]
            vtx = b[-1][0]
            for g, y in sp.rows:
                cells = sp.row_cells(y, page)
                vt = [w.text for w in cells if abs(w.xc - vtx) < 9 and re.match(r"^[A-Z]$", w.text)]
                letter = vt[0] if vt else ""
                for x, s in ratios:
                    v = [w for w in cells if abs(w.xc - x) < 12 and re.match(r"^\d+$", w.text)]
                    if not v:
                        continue
                    vc = float(v[0].text)
                    s = s.split("|")[0]
                    r = 1 / float(s.split("/")[1])
                    dcs = sorted({d for a, row in tables.get(letter, []) for d in row if dmin <= d <= dmax}) if letter else []
                    mods = {"speed_note": "starting value for the cutting speed", "ae_x_dc": round(r, 4),
                            "feed_table": letter}
                    if len(codes) > 1:
                        mods["catalog_numbers"] = codes
                    made = False
                    for i, d in enumerate(dcs):
                        fz = fz_for(tables, letter, r * d, d)
                        if not fz:
                            continue
                        lo = dmin if i == 0 else round((dcs[i - 1] + d) / 2, 3)
                        hi = dmax if i == len(dcs) - 1 else round((d + dcs[i + 1]) / 2, 3)
                        for code in codes[:1]:
                            out.append(base(g, source, pno, application, grade, catalog_number=code, tool_family=fam,
                                            operation=f"{op_base}; ae = {s} × Dc", feed_type="fz", dc_min_mm=lo, dc_max_mm=hi,
                                            fn_mid_mm_rev=fz, vc_at_fn_mid_m_min=vc, values_paired=False,
                                            modifiers=dict(mods, printed_diameter_mm=d,
                                                           feed_note=f"fz from Walter's feed table {letter} at ae = {r * d:g} mm on Ø {d:g} mm")))
                        made = True
                    if not made:
                        for code in codes[:1]:
                            out.append(base(g, source, pno, application, grade, catalog_number=code, tool_family=fam,
                                            operation=f"{op_base}; ae = {s} × Dc", feed_type="fz", dc_min_mm=dmin,
                                            dc_max_mm=dmax, vc_at_fn_mid_m_min=vc, values_paired=False, modifiers=mods))
    return out


# ---- tapping / thread forming: vc per tool type and thread depth ----------------------------------------------------

DEPTH = re.compile(r"^\d+(?:,\d+)? × D ?N$")


def tapping(sp: Spread, source: str) -> List[Dict]:
    out = []
    for page, pno in (("L", sp.left_index + 1), ("R", sp.left_index + 2)):
        if page == "R" and not sp.R:
            continue
        ws = sp.L if page == "L" else sp.R
        xmin = (sp.label_x + 15) if page == "L" else 0
        head = [w for w in sp.header(page, 100) if w.x0 > xmin]
        ps = phrases(head)
        subs = columns(best_line(ps, DEPTH))
        if not subs:
            continue
        sy = min(p.y0 for p in ps if DEPTH.match(p.text))
        # tool type lines (above the "vc [m/min]" line) and coating line, read per sub-column by the nearest phrase
        vcl = [p.y0 for p in ps if p.text.startswith("vc") or p.text.startswith("v c")]
        vy = min(vcl) if vcl else sy - 10
        type_ps = [p for p in ps if p.y0 < vy - 12 and not p.text.startswith(("The ", "For ", "Cutting", "="))
                   and not re.match(r"^(E|O|vc)\b", p.text) and p.text not in ("Coated", "Uncoated")
                   and re.search(r"HSS|[Cc]arbide|taps|formers|thread|\(PM\)", p.text)]
        coat_ps = [p for p in ps if p.text in ("Coated", "Uncoated")]
        # group the sub-columns into tool blocks of consecutive depths (1,5 / 2 / 2,5 × DN)
        blocks, cur = [], []
        for x, s in subs:
            if cur and s.startswith("1,5"):
                blocks.append(cur); cur = []
            cur.append((x, s))
        if cur:
            blocks.append(cur)
        for b in blocks:
            bx = sum(x for x, _ in b) / len(b)
            near = lambda cands: min(cands, key=lambda p: abs(p.xc - bx)) if cands else None
            lines = {}
            for p in type_ps:
                if abs(p.xc - bx) < 45:
                    lines.setdefault(round(p.y0 / 3), []).append(p)
            kind = " ".join(min(l, key=lambda p: abs(p.xc - bx)).text for _, l in sorted(lines.items()))
            kind = re.sub(r"\s+", " ", kind).strip()
            coat = near([p for p in coat_ps if abs(p.xc - bx) < 40])
            grade = f"{'HSS-E' if 'HSS' in kind else 'solid carbide'} {coat.text.lower() if coat else ''}".strip()
            app = "TAPPING"
            fam = kind or "taps"
            for g, y in sp.rows:
                cells = sp.row_cells(y, page)
                for x, s in b:
                    v = [w for w in cells if abs(w.xc - x) < 10 and re.match(r"^\d+$", w.text)]
                    if v:
                        s = s.replace("D N", "DN")
                        out.append(base(g, source, pno, app, grade, tool_family=fam, operation=f"thread depth {s}",
                                        vc_at_fn_mid_m_min=float(v[0].text), values_paired=False,
                                        modifiers={"speed_note": "cutting speed", "feed_note": "feed = thread pitch",
                                                   "thread_depth": s}))
    return out


# ---- thread milling (General Catalogue 2017, B 1120-1121): vc and fz per cutter type, coating and diameter band -------

# Column x ranges on the right page (x0 of the cell). The page prints three tool blocks: thread milling cutters
# (TC610 / TC611 / TMC / TMG / TME / TMI ...), orbital thread milling cutters (TMO) and drill thread milling cutters (TMD).
_TM_BLOCKS = [
    {"family": "Thread milling cutters", "catalog": "",
     "vc": {"uncoated": (55, 80), "coated": (80, 108)},
     "bands": [((108, 135), None, 3.0), ((135, 162), 3.0, 7.0), ((162, 190), 7.0, 9.0), ((190, 220), 9.0, None)],
     "note": "fz valid for a thread depth of 1 × DN; deeper threads may need more radial cuts"},
    {"family": "Orbital thread milling cutters TMO", "catalog": "TMO",
     "vc": {"uncoated": (220, 248), "coated": (248, 272)},
     "bands": [((272, 298), None, 1.5), ((298, 325), 1.5, 3.0), ((325, 355), 3.0, None)],
     "note": "fz for 3 × DN tools with Dc < 1.6 mm must be reduced by 30-50 %"},
    {"family": "Drill thread milling cutters TMD", "catalog": "TMD",
     "vc": {"coated": (355, 382)},
     "bands": [((382, 408), None, 5.0, (408, 436)), ((436, 462), 5.0, 10.0, (462, 490)), ((490, 518), 10.0, None, (518, 548))],
     "note": "fz valid for a thread depth of 1 × DN; emulsion must always be used"},
]
_CUTS = re.compile(r"^\(?(\d)\)?$")


def _tm_cell(cells, lo, hi):
    """(value, radial cuts) of the cell whose number starts in [lo, hi); the bracket that follows is the cut count."""
    for i, w in enumerate(cells):
        if lo <= w.x0 < hi and re.match(r"^\d", w.text):
            m = re.match(r"^(\d+(?:[,.]\d+)?)(?:\s*\(?(\d)\)?)?$", w.text)
            if not m:
                return None, None
            cuts = int(m.group(2)) if m.group(2) else None
            if cuts is None and i + 1 < len(cells):
                c = _CUTS.match(cells[i + 1].text)
                if c and cells[i + 1].x0 - w.x0 < 26:
                    cuts = int(c.group(1))
            return num(m.group(1)), cuts
    return None, None


def thread_milling(sp: Spread, source: str) -> List[Dict]:
    out = []
    pno = sp.left_index + 2
    for g, y in sp.rows:
        left = [w.text for w in sp.row_cells(y, "L") if w.text in ("E", "M", "A")]
        coolant = "".join(left)
        cells = sp.row_cells(y, "R")
        for b in _TM_BLOCKS:
            for coat, (lo, hi) in b["vc"].items():
                vc, _ = _tm_cell(cells, lo, hi)
                if not vc:
                    continue
                for band in b["bands"]:
                    (flo, fhi), dmin, dmax = band[0], band[1], band[2]
                    fz, cuts = _tm_cell(cells, flo, fhi)
                    if not fz:
                        continue
                    mods = {"speed_note": "average standard value", "feed_note": "fz = feed per tooth (mm)",
                            "radial_cuts": cuts or 1, "catalog_note": b["note"]}
                    if coolant:
                        mods["coolant"] = coolant
                    if len(band) > 3:
                        f, _ = _tm_cell(cells, *band[3])
                        if f:
                            mods["f_mm_rev"] = f
                    rng = ("≤ %g" % dmax) if dmin is None else (("> %g" % dmin) if dmax is None else "> %g to ≤ %g" % (dmin, dmax))
                    op = f"thread milling, Dc {rng} mm" + (f", {cuts} radial cuts" if cuts and cuts > 1 else "")
                    out.append(base(g, source, pno, "MILLING", f"solid carbide {coat}", tool_family=b["family"],
                                    catalog_number=b["catalog"], operation=op, feed_type="fz",
                                    dc_min_mm=dmin, dc_max_mm=dmax, fn_mid_mm_rev=fz, vc_at_fn_mid_m_min=vc,
                                    values_paired=True, modifiers=mods))
    return out
