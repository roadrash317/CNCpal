"""Ingersoll turning cutting data (Gold-Rush Unified Catalog, inch), read from page text without an LLM.

Ingersoll's turning pages are TaeguTec's (both IMC companies; TT / CT / KB grades) and name materials
by description ("Carbon steel", "Gray cast iron (180 - 230 HB)") instead of the VDI 3323 group number
its milling and hole-making tables use. Each description is stored under the VDI groups it covers
(MATERIALS below; ISCAR numbering, as the rest of Ingersoll's rows), one row per group, with the
printed description kept in `material` and `operation` and in modifiers.printed_material.

* "CUTTING DATA FOR ISO TURNING" (pdf pp. 1147-1148): per ISO class, material and grade a cutting
  speed range in SFM.
* "CERAMIC INSERTS" / "CBN INSERTS - RECOMMENDED CUTTING CONDITIONS" (pp. 1161, 1163): per material
  and grade a speed range (V, SFM), feed range (f, IPR) and, for CBN, depth of cut (ap, inch); read by
  position, since a grade the material doesn't suit is left blank or dashed.

SFM -> m/min (/ 3.28084), inch -> mm (x 25.4).
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

BRAND = "Ingersoll"
SFM = 1 / 3.28084
RANGE_RE = re.compile(r"^(\d*\.?\d+)\s*-\s*(\d*\.?\d+)$")
GRADE_RE = re.compile(r"^(?:TT\d{4}|CT\d{4}|PV\d{4}|K\d{2}|KB\d{2}A?|TB\d{3}|A[WBS]\d{2,4}|SC\d{2}|TT\d{4})$")

ALL_P = [str(g) for g in range(1, 12)]
# printed material description -> VDI 3323 groups (ISCAR numbering)
MATERIALS = [
    (r"^Carbon steel", ["1", "2", "3", "4", "5"]),
    (r"^Structural steel", ["6", "7", "8", "9"]),
    (r"^High alloyed steel", ["10", "11"]),
    (r"^High alloy stainless", ["14"]),
    (r"^Stainless steel", ["12", "13", "14"]),
    (r"^Nodular", ["17", "18"]),
    (r"^Ductile", ["17", "18"]),
    (r"^Gr[ae]y cast iron", ["15", "16"]),
    (r"^Chilled cast iron", ["40"]),
    (r"^Hardened steel", ["38", "39"]),
    (r"^High temp\. ?(?:resisting )?alloy", ["31", "32", "33", "34", "35"]),
    (r"^Sintered metal", []),                  # no VDI group
    (r"^DCI rolled", []),
]
ISO_OF = {g: ("P" if int(g) <= 13 else "M" if g == "14" else "K" if int(g) <= 20 else "N" if int(g) <= 30
              else "S" if int(g) <= 37 else "H") for g in [str(i) for i in range(1, 42)]}


def groups_for(desc: str) -> Optional[List[str]]:
    return next((gs for pat, gs in MATERIALS if re.search(pat, desc, re.I)), None)


def _row(grade, family, desc, group, app, vc, fn, ap, source, page, extra=None) -> Dict:
    return {"brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": family,
            "operation": desc, "iso_group": ISO_OF[group], "material_code": group, "cmc_no": "",
            "material": f"VDI 3323 group {group}", "hardness": "", "hardness_hb": None, "application": app,
            "feed_type": "fn", "values_paired": False, "dc_min_mm": None, "dc_max_mm": None,
            "fn_min_mm_rev": fn[0] if fn else None, "fn_mid_mm_rev": None, "fn_max_mm_rev": fn[1] if fn else None,
            "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": vc[1],
            "ap_mm": ap[1] if ap else None,
            "modifiers": {"printed_material": desc, "speed_note": "cutting speed range (min - max), converted from SFM",
                          "group_note": "printed material description matched to VDI 3323 groups"}
                         | ({"ap_range_mm": list(ap)} if ap else {}) | (extra or {}),
            "source": source, "page": page}


def parse_iso_turning(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """Text stream: [ISO letter] material, then (coating) grade / ISO range / 'a - b' SFM per grade."""
    toks = [t.strip() for t in page.get_text().split("\n") if t.strip()]
    where = f"page {page.number + 1}"
    out, warnings = [], []
    desc, coating = None, ""
    i = 0
    while i < len(toks):
        t = toks[i]
        if t in ("CVD", "PVD", "Cermet"):
            coating = t
        elif GRADE_RE.match(t) and i + 2 < len(toks) and RANGE_RE.match(toks[i + 2].replace(" ", "")):
            iso_rng, sfm = toks[i + 1], RANGE_RE.match(toks[i + 2].replace(" ", ""))
            a, b = float(sfm[1]), float(sfm[2])
            gs = groups_for(desc or "")
            if gs is None:
                warnings.append(f"{where}: material '{desc}' not mapped; {t} skipped")
            else:
                if b < a:
                    warnings.append(f"{where}: {desc} {t}: speed {a}-{b} out of order; max used")
                for g in gs:
                    out.append(_row(t, "ISO turning inserts", desc, g, "GENERAL TURNING",
                                    (round(a * SFM), round(b * SFM)), None, None, source, page.number + 1,
                                    {"coating": coating, "iso_range": iso_rng}))
            i += 3
            continue
        elif groups_for(t) is not None:
            desc = t
        i += 1
    return out, warnings


def _lines(page):
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = "".join(s["text"] for s in l["spans"]).strip()
            if t:
                x0, y0, x1, _ = l["bbox"]
                out.append(((x0 + x1) / 2, y0, x0, t))
    return out


def _rng(t: Optional[str], scale: float) -> Optional[Tuple[float, float]]:
    m = RANGE_RE.match((t or "").replace(" ", ""))
    return (round(float(m[1]) * scale, 3), round(float(m[2]) * scale, 3)) if m else None


# Misprints read against the page by hand: (pdf page, material, grade, printed cell) -> what the table means
RANGE_FIXES = {
    (1161, "Gray cast iron", "AB30", ".004-.002"): ".004-.012",       # feed (IPR)
    (1161, "Ductile cast iron", "AW20", "9800-1970"): "980-1970",      # speed (SFM)
}


def parse_superhard(page: pymupdf.Page, source: str, kind: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    where = f"page {page.number + 1}"
    gy = next(y for x, y, x0, t in lines if t == "Grade")
    grades = sorted((x, t) for x, y, x0, t in lines if abs(y - gy) < 6 and GRADE_RE.match(t))
    vlines = sorted(y for x, y, x0, t in lines if t == "V" and x < 200)
    out, warnings = [], []
    for k, vy in enumerate(vlines):
        nxt = vlines[k + 1] if k + 1 < len(vlines) else vy + 40
        fy = next((y for x, y, x0, t in lines if t == "f" and x < 200 and vy < y < nxt), None)
        apy = next((y for x, y, x0, t in lines if t == "ap" and x < 200 and vy < y < nxt), None)
        desc = next((t for x, y, x0, t in sorted(lines, key=lambda r: r[1]) if x0 < 150 and vy - 6 < y < nxt - 6
                     and not t.startswith("(")), "")
        hard = next((t for x, y, x0, t in lines if x0 < 150 and vy - 6 < y < nxt - 6 and t.startswith("(")), "")
        gs = groups_for(desc)
        if gs is None:
            warnings.append(f"{where}: material '{desc}' not mapped; skipped")
            continue

        def cell(y, gx):
            if y is None:
                return None
            near = [(abs(x - gx), t) for x, yy, x0, t in lines if abs(yy - y) < 2 and abs(x - gx) < 25]
            return min(near)[1] if near else None

        def fixed(t, grade):
            t2 = (t or "").replace(" ", "")
            return RANGE_FIXES.get((page.number + 1, desc, grade, t2), t)

        for gx, grade in grades:
            vc, fn = _rng(fixed(cell(vy, gx), grade), SFM), _rng(fixed(cell(fy, gx), grade), 25.4)
            ap = _rng(cell(apy, gx), 25.4)
            if not vc:
                continue
            if vc[1] < vc[0] or (fn and fn[1] < fn[0]):
                warnings.append(f"{where}: {desc} {grade}: range out of order (misprint); max used")
            for g in gs:
                out.append(_row(grade, f"{kind} inserts", f"{desc} {hard}".strip(), g, "GENERAL TURNING",
                                (round(vc[0]), round(vc[1])), fn, ap, source, page.number + 1))
    return out, warnings


# T-Clamp Ultra cut-off & grooving (pdf p. 1369): the material rows in printed order, checked against the
# printed hardness; (hardness, description, VDI group or None where no group fits)
TCLAMP_ROWS = [
    ("150", "Carbon steel 0.2 % C, 150 HB", "1"), ("190", "Carbon steel 0.45 % C, 190 HB", "2"),
    ("250", "Carbon steel 0.83 % C, 250 HB", "4"), ("200", "Alloy steel < 200 HB", "6"),
    ("200-250", "Alloy steel 200-250 HB", "7"), ("275-325", "Alloy steel 275-325 HB", "8"),
    ("325-375", "Alloy steel 325-375 HB", "9"), ("375-425", "Alloy steel 375-425 HB", None),
    ("175-225", "Martensitic stainless steel 175-225 HB", "12"), ("275-325", "Martensitic stainless steel 275-325 HB", "13"),
    ("375-425", "Martensitic stainless steel 375-425 HB", None), ("135-175", "Austenitic stainless steel 135-175 HB", "14"),
    ("150", "Carbon cast steel 150 HB", "1"), ("150-200", "Carbon cast steel 150-200 HB", "2"),
    ("200-250", "Alloy cast steel 200-250 HB", "6"), ("250-300", "Alloy cast steel 250-300 HB", "7"),
]


def parse_tclamp_grooving(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    words = [(((w[0] + w[2]) / 2), w[1], w[4]) for w in page.get_text("words")]
    fy = next((y for x, y, t in words if t == "(ipr)"), None)
    wy = next((y for x, y, t in words if t == "Width" and x < 120), None)
    gy = next((y for x, y, t in words if t == "Grade" and x < 120), None)
    end = next((y for x, y, t in words if t == "➀" and x < 100 and y > (fy or 0) + 20), None)
    if None in (fy, wy, gy, end):
        return [], [f"{where}: T-Clamp table header not found; skipped"]
    feeds = sorted((x, float(t)) for x, y, t in words if abs(y - fy) < 3 and re.fullmatch(r"\.\d+", t) and x > 185)
    grades = [(x, t) for x, y, t in words if abs(y - gy) < 3 and GRADE_RE.match(t)]
    # width labels: "1.6", "2, 2.4", "4.8, 5, 6": join comma lists into one label at their middle
    wws = sorted((x, t) for x, y, t in words if abs(y - wy) < 3 and x > 185)
    widths, cur = [], []
    for x, t in wws:
        cur.append((x, t))
        if not t.endswith(","):
            widths.append((sum(c[0] for c in cur) / len(cur), " ".join(c[1] for c in cur)))
            cur = []
    bounds = [(a[0] + b[0]) / 2 for a, b in zip(widths, widths[1:])]
    hbs = sorted((y, t) for x, y, t in words if 150 < x < 172 and fy + 20 < y < end and re.fullmatch(r"\d+(?:-\d+)?", t))
    if [t for y, t in hbs] != [h for h, _, _ in TCLAMP_ROWS]:
        return [], [f"{where}: material rows {[t for y, t in hbs]} don't match the expected T-Clamp layout; skipped"]
    out, warnings = [], []
    for (hy, hb), (_, desc, group) in zip(hbs, TCLAMP_ROWS):
        if not group:
            continue
        for sx, sy, st in words:
            if abs(sy - hy) > 3 or sx < 185 or not st.isdigit():
                continue
            fx, fv = min(feeds, key=lambda f: abs(f[0] - sx))
            if abs(fx - sx) > 6:
                warnings.append(f"{where}: {desc}: speed {st} at x={sx:.0f} has no feed column; skipped")
                continue
            wi = sum(1 for b in bounds if fx > b)
            grade = min(grades, key=lambda g: abs(g[0] - widths[wi][0]))[1]
            fn = round(fv * 25.4, 3)
            vc = round(int(st) * SFM)
            out.append({"brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": "T-Clamp Ultra",
                        "operation": f"cut-off & grooving, width {widths[wi][1]} mm, f {fn:g} mm/rev; {desc}",
                        "iso_group": ISO_OF[group], "material_code": group, "cmc_no": "",
                        "material": f"VDI 3323 group {group}", "hardness": "", "hardness_hb": None,
                        "application": "PARTING AND GROOVING", "feed_type": "fn", "values_paired": True,
                        "dc_min_mm": None, "dc_max_mm": None,
                        "fn_min_mm_rev": None, "fn_mid_mm_rev": fn, "fn_max_mm_rev": None,
                        "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": vc, "vc_at_fn_max_m_min": None,
                        "ap_mm": None,
                        "modifiers": {"printed_material": desc, "cutting_width_mm": widths[wi][1],
                                      "speed_note": "nominal cutting speed at this feed, converted from SFM",
                                      "feed_note": "for TIMJ chipbreaker reduce feed by about 30 %",
                                      "group_note": "printed material description matched to VDI 3323 groups"},
                        "source": source, "page": page.number + 1})
    return out, warnings


# threading (pdf p. 1264, "CUTTING SPEED RANGE BY WORKPIECE MATERIAL AND CARBIDE GRADES"): rows in printed
# order, checked against the printed hardness
THREAD_ROWS = [
    ("150", "Carbon steel 0.2 % C, 150 HB", "1"), ("190", "Carbon steel 0.45 % C, 190 HB", "2"),
    ("250", "Carbon steel 0.83 % C, 250 HB", "4"), ("<200", "Alloy steel < 200 HB", "6"),
    ("200-250", "Alloy steel 200-250 HB", "7"), ("275-325", "Alloy steel 275-325 HB", "8"),
    ("325-375", "Alloy steel 325-375 HB", "9"), ("375-425", "Alloy steel 375-425 HB", None),
    ("175-225", "Martensitic stainless steel 175-225 HB", "12"), ("275-325", "Martensitic stainless steel 275-325 HB", "13"),
    ("135-175", "Austenitic stainless steel 135-175 HB", "14"), ("375-425", "Austenitic stainless steel 375-425 HB", None),
    ("<150", "Carbon cast steel < 150 HB", "1"), ("150-200", "Carbon cast steel 150-200 HB", "2"),
    ("200-250", "Alloy cast steel 200-250 HB", "6"), ("250-300", "Alloy cast steel 250-300 HB", "7"),
    ("110-145", "Malleable iron, short chip, 110-145 HB", "19"), ("200-250", "Malleable iron, long chip, 200-250 HB", "20"),
    ("180", "Gray cast iron, low tensile, 180 HB", "15"), ("250", "Gray cast iron, high tensile, 250 HB", "16"),
    ("160", "Nodular iron, ferritic, 160 HB", "17"), ("250", "Nodular iron, pearlitic, 250 HB", "18"),
    ("400", "Chilled cast iron, 400 HB", "40"), ("120-200", "Bronze alloy 120-200 HB", None),
    ("80-150", "Lead alloy 80-150 HB", "26"), ("60-110", "Brass & red brass 60-110 HB", "27"),
    ("85-110", "Phosphor bronze 85-110 HB", None), ("150-200", "Aluminum alloys 150-200 HB", "22"),
]


def parse_threading_speeds(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    words = [((w[0] + w[2]) / 2, w[1], w[4].replace("\u2007", "").strip()) for w in page.get_text("words")]
    words = [w for w in words if w[2]]
    hy = next((y for x, y, t in words if t == "Hardness"), None)
    if hy is None:
        return [], [f"{where}: threading speed table header not found; skipped"]
    grades = sorted((x, t) for x, y, t in words if GRADE_RE.match(t) and hy - 25 < y < hy)
    rows = {}
    for x, y, t in words:
        if 325 < x < 365 and y > hy + 5 and re.fullmatch(r"<?\d+|-", t):
            rows.setdefault(round(y), []).append((x, t))
    hbs = [(y, "".join(t for x, t in sorted(ws))) for y, ws in sorted(rows.items())]
    if [t for y, t in hbs] != [h for h, _, _ in THREAD_ROWS]:
        return [], [f"{where}: material rows {[t for y, t in hbs]} don't match the expected threading layout; skipped"]
    out = []
    for (y, hb), (_, desc, group) in zip(hbs, THREAD_ROWS):
        if not group:
            continue
        for x, yy, t in words:
            if abs(yy - y) > 2.5 or not t.isdigit() or x < 370:
                continue
            gx, grade = min(grades, key=lambda g: abs(g[0] - x))
            if abs(gx - x) > 14:
                continue
            vc = round(int(t) * SFM)
            out.append(_row(grade, "Threading inserts", desc, group, "THREAD TURNING", (vc, vc), None, None,
                            source, page.number + 1))
            out[-1].update({"vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": vc, "vc_at_fn_max_m_min": None})
            out[-1]["modifiers"]["speed_note"] = "printed cutting speed, converted from SFM"
    return out, []


def parse_ingersoll_turning(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "CUTTING DATA FOR ISO TURNING" in t:
                r, w = parse_iso_turning(page, source)
            elif "CUTTING SPEED RANGE BY WORKPIECE MATERIAL AND CARBIDE GRADES" in t:
                r, w = parse_threading_speeds(page, source)
            elif "Nominal Cutting Speed(SFM) for Cut off & Grooving" in t:
                r, w = parse_tclamp_grooving(page, source)
            elif "RECOMMENDED CUTTING CONDITIONS" in t and ("CERAMIC INSERTS" in t or "CBN INSERTS" in t):
                r, w = parse_superhard(page, source, "Ceramic" if "CERAMIC INSERTS" in t else "CBN")
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings


if __name__ == "__main__":
    import collections
    import sys
    rs, ws = parse_ingersoll_turning(sys.argv[1], "x")
    print("\n".join(ws))
    print(len(rs), collections.Counter((r["page"], r["tool_family"]) for r in rs))
    for r in rs[:: max(1, len(rs) // 12)]:
        print(r["page"], r["grade"], r["operation"], r["material_code"], r["vc_at_fn_min_m_min"], r["vc_at_fn_max_m_min"],
              r["fn_min_mm_rev"], r["fn_max_mm_rev"], r["ap_mm"])
