"""Read the Seco Turning catalog tables that seco_catalog.parse_turning_tables does not cover.

Two layouts, both printed per SMG with a metric line above the SMG label and an inch line below it:

* Secomax PCBN / PCD / ceramic tables (catalog pp. 140-149): per grade a cutting-speed range
  ("110 — 300" m/min over "370 — 980" sf/min) and a feed range ("0,050 — 0,30" mm/rev). The title above
  each table names the operation ("PCBN, Finishing ap < 0,5 mm", "Ceramic, Grooving").
* Cutting-width tables (MDT, Mini-Shaft, grooving, parting-off 150.10, X4): per cutting width (CW) one
  feed and one cutting speed, for the chipbreaker and grade named beside the SMG ("-FT CP500").

Each metric speed is checked against its sf/min partner on the line below; a row that disagrees is
skipped with a warning, as in seco_catalog.py. Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

BRAND = "Seco Tools"
LABEL_RE = re.compile(r"^[A-Z]{1,2}\d{1,2}$")
GRADE_RE = re.compile(r"^(?:[A-Z]{1,4}\d{2,4}[A-Z]?|\d{3,4})$")
RANGE_RE = re.compile(r"^(\d[\d,.]*)\s*[—–-]\s*(\d[\d,.]*)$")
DASHES = ("—", "–", "-")
SFM_TOL = 0.10
TITLE_RE = re.compile(r"^(PCBN|PCD|Ceramic)\b")

# chapter running head -> application
CHAPTERS = {"MDT – Multi Directional Turning": "PARTING AND GROOVING", "Grooving": "PARTING AND GROOVING",
            "Parting-off": "PARTING AND GROOVING", "X4": "PARTING AND GROOVING", "X2": "PARTING AND GROOVING",
            "Mini-Shaft": "BORING"}


# SMG prefix -> ISO group where the first letter isn't one: PM powder metal (P, as the milling rows have it),
# HF hardfacing alloys and CC sintered carbide (H, hard materials), TS / TP thermosets / thermoplastics and GR graphite (O)
ISO_OF = {"PM": "P", "HF": "H", "CC": "H", "TS": "O", "TP": "O", "GR": "O"}


def iso(smg: str) -> str:
    return ISO_OF.get(smg[:2], smg[0])


def num(t: str) -> float:
    return float(t.replace(",", "."))


def _lines(page: pymupdf.Page) -> List[Tuple[float, float, float, str]]:
    """(x centre, y top, x0, text) for every text line, top to bottom."""
    out = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            t = "".join(s["text"] for s in l["spans"]).strip()
            if t:
                x0, y0, x1, _ = l["bbox"]
                out.append(((x0 + x1) / 2, y0, x0, t))
    return sorted(out, key=lambda r: (round(r[1]), r[0]))


def _sfm_ok(m: float, s: float) -> bool:
    return abs(m * 3.28084 - s) <= max(SFM_TOL * s, 20)


def _chapter(lines) -> str:
    head = " ".join(t for x, y, x0, t in lines if y < 45 and x0 > 300)
    return next((app for k, app in CHAPTERS.items() if head.startswith(k) or k in head), "")


def _header_cols(lines, smg_y: float, names=("vc", "f")) -> List[Tuple[float, str]]:
    return sorted((x, t) for x, y, x0, t in lines if t in names and smg_y + 4 < y < smg_y + 18)


def _rows(lines, smg_y: float, end_y: float):
    """Yield (label, label_y, metric lines, inch lines, other lines on the label's own height)."""
    labels = [(y, t, x0) for x, y, x0, t in lines if x0 < 70 and LABEL_RE.match(t) and smg_y + 10 < y < end_y]
    for ly, lab, lx in labels:
        metric = [(x, t) for x, y, x0, t in lines if ly - 10 <= y <= ly - 1.5 and x > 65]
        inch = [(x, t) for x, y, x0, t in lines if ly + 1.5 <= y <= ly + 10 and x > 65]
        same = [(x, t) for x, y, x0, t in lines if abs(y - ly) < 1.5 and x0 > lx + 10]
        yield lab, ly, metric, inch, same


def _cell(vals, cx: float, tol: float = 30) -> Optional[str]:
    near = [(abs(x - cx), t) for x, t in vals if abs(x - cx) < tol]
    return min(near)[1] if near else None


def parse_range_tables(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    where = f"page {page.number + 1}"
    heads = [y for x, y, x0, t in lines if t == "SMG" and x0 < 70]
    out, warnings = [], []
    for i, sy in enumerate(heads):
        title = next((t for x, y, x0, t in reversed(lines) if sy - 45 < y < sy - 5 and TITLE_RE.match(t)), None)
        if not title:
            continue
        end = heads[i + 1] - 30 if i + 1 < len(heads) else 1e9
        grades = sorted((x, t) for x, y, x0, t in lines if sy - 10 < y < sy + 2 and x0 > 70 and GRADE_RE.match(t))
        cols = _header_cols(lines, sy)
        vcs = [x for x, t in cols if t == "vc"]
        fs = [x for x, t in cols if t == "f"]
        if not grades or len(vcs) != len(grades) or len(fs) != len(grades):
            warnings.append(f"{where}: {title}: {len(grades)} grades for {len(vcs)} vc / {len(fs)} f columns; skipped")
            continue
        low = title.lower()
        app = "PARTING AND GROOVING" if "grooving" in low else "GENERAL TURNING"
        ap = re.search(r"ap\s*([<>]?)\s*([\d,]+)\s*(?:[–-]\s*([\d,]+))?\s*mm", title)
        op = title.split(" / ")[0].replace(" – Cutting data and application area", "")
        for lab, ly, metric, inch, _ in _rows(lines, sy, end):
            for (gx, grade), vx, fx in zip(grades, vcs, fs):
                mv, mf, iv = _cell(metric, vx), _cell(metric, fx), _cell(inch, vx)
                if mv is None or mf is None or mv in DASHES or mf in DASHES:
                    continue
                v, f, s = RANGE_RE.match(mv), RANGE_RE.match(mf), RANGE_RE.match(iv or "")
                if not v or not f or "," not in mf:
                    warnings.append(f"{where}: {op} {lab} {grade}: unreadable cell {mv!r} / {mf!r}; skipped")
                    continue
                if not s or not (_sfm_ok(num(v[1]), num(s[1])) and _sfm_ok(num(v[2]), num(s[2]))):
                    warnings.append(f"{where}: {op} {lab} {grade}: m/min {mv} and sf/min {iv} disagree; skipped")
                    continue
                vmin, vmax, fmin, fmax = num(v[1]), num(v[2]), num(f[1]), num(f[2])
                if vmax > 3500:
                    warnings.append(f"{where}: {op} {lab} {grade}: vc {mv} above the table limit; capped at 3500")
                    vmax = 3500
                out.append({
                    "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": "Secomax " + title.split(",")[0],
                    "operation": op, "iso_group": iso(lab), "material_code": lab, "cmc_no": "", "material": f"SMG {lab}",
                    "hardness": "", "hardness_hb": None, "application": app,
                    "feed_type": "fn", "values_paired": False, "dc_min_mm": None, "dc_max_mm": None,
                    "fn_min_mm_rev": fmin, "fn_mid_mm_rev": None, "fn_max_mm_rev": fmax,
                    "vc_at_fn_min_m_min": vmin, "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": vmax,
                    "ap_mm": num(ap[3] or ap[2]) if ap else None,
                    "modifiers": {"speed_note": "recommended cutting speed range (min-max) and feed range",
                                  "ap_note": op},
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_cw_tables(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    where = f"page {page.number + 1}"
    app = _chapter(lines)
    heads = [y for x, y, x0, t in lines if t == "SMG" and x0 < 70]
    out, warnings = [], []
    family = next((t for x, y, x0, t in lines if y < 45 and x0 > 300), "").replace("–", "-")
    for i, sy in enumerate(heads):
        end = heads[i + 1] - 30 if i + 1 < len(heads) else 1e9
        cw = [(x, y, t) for x, y, x0, t in lines if t.startswith("CW") and sy - 16 < y < sy + 2]
        if not cw:
            continue
        ytop = min(y for x, y, t in cw)
        cws = sorted((x, t) for x, y, t in cw if y - ytop < 3)       # metric widths: the upper line
        title = next((t for x, y, x0, t in reversed(lines) if sy - 45 < y < sy - 5 and t.startswith("Grade ")), "")
        cols = _header_cols(lines, sy)
        fs = [x for x, t in cols if t == "f"]
        vcs = [x for x, t in cols if t == "vc"]
        if not (len(fs) == len(vcs) == len(cws)):
            warnings.append(f"{where}: {title}: {len(cws)} widths for {len(fs)} f / {len(vcs)} vc columns; skipped")
            continue
        for lab, ly, metric, inch, same in _rows(lines, sy, end):
            tag = " ".join(t for x, t in same if x < min(fs) - 10)
            toks = tag.split()
            grade = next((t for t in toks if GRADE_RE.match(t)), title.replace("Grade ", "").strip())
            chip = " ".join(t for t in toks if t.startswith("-"))
            for (cx, cwt), fx, vx in zip(cws, fs, vcs):
                mf, mv, iv = _cell(metric, fx, 22), _cell(metric, vx, 22), _cell(inch, vx, 22)
                if mf is None or mv is None or mf in DASHES or mv in DASHES:
                    continue
                if not re.match(r"^\d+,\d+$", mf) or not re.match(r"^\d+$", mv):
                    warnings.append(f"{where}: {family} {lab} {cwt}: unreadable cell {mf!r} / {mv!r}; skipped")
                    continue
                if not iv or not re.match(r"^\d+$", iv) or not _sfm_ok(num(mv), num(iv)):
                    warnings.append(f"{where}: {family} {lab} {cwt}: m/min {mv} and sf/min {iv} disagree; skipped")
                    continue
                width = cwt.replace("CW =", "").replace("CW=", "").strip()
                out.append({
                    "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": family,
                    "operation": f"cutting width {width} mm" + (f", chipbreaker {chip}" if chip else ""),
                    "iso_group": iso(lab), "material_code": lab, "cmc_no": "", "material": f"SMG {lab}",
                    "hardness": "", "hardness_hb": None, "application": app,
                    "feed_type": "fn", "values_paired": True, "dc_min_mm": None, "dc_max_mm": None,
                    "fn_min_mm_rev": None, "fn_mid_mm_rev": num(mf), "fn_max_mm_rev": None,
                    "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": num(mv), "vc_at_fn_max_m_min": None,
                    "ap_mm": None,
                    "modifiers": {"cutting_width_mm": width, "chipbreaker": chip or None, "tool_life_min": 15,
                                  "speed_note": "Seco start value for the SMG at full cutting width, 15 min tool life"},
                    "source": source, "page": page.number + 1})
    return out, warnings


def parse_seco_turning_extra(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "SMG" not in t or "Cutting data" not in t:
                continue
            if "Secomax" in t:
                r, w = parse_range_tables(page, source)
            elif "CW =" in t or "CW=" in t:
                r, w = parse_cw_tables(page, source)
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings


if __name__ == "__main__":
    import collections
    import sys
    rows, warns = parse_seco_turning_extra(sys.argv[1], "x")
    print("\n".join(warns[:60]))
    print(len(rows), len(warns), collections.Counter((r["page"], r["application"]) for r in rows))
