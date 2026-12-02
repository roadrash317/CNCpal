"""Read Hertel (MSC Industrial's house brand) drill speeds and feeds, without an LLM.

Source: the Hertel "High Speed Steel & Cobalt Drills" sell sheet (MSC 1900/1213), page 2,
"Hertel Drill Speeds and Feeds":

* speeds: SFPM ranges per workpiece material (ISO group, material, treatment, Brinell hardness)
  for HSS 118° point drills (uncoated, TiN, TiCN, TiAlN) and cobalt 135° point drills (uncoated,
  TiN, TiCN, TiAlN/AlTiN). A blank cell means not recommended for that drill.
* feeds: one inch-per-revolution range per drill diameter band (#60 to 7/64" ... over 1-1/2"),
  the same for every material.

Rows: material x drill type x diameter band, speeds and feeds as independent min / max ranges,
converted to metric (sfm / 3.28084, in x 25.4). Hertel prints no material codes; the material
description (class, treatment) is the material code. The drill type (e.g. "Cobalt 135° TiAlN") is
the grade.

Only page text is read.
"""
import re
from fractions import Fraction
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _cx, _lines

BRAND = "Hertel"
RANGE_RE = re.compile(r"^(\d+)-(\d+)$|^(\d+)$")
ISO = set("PMKNSH")
# column headings (left to right) under "HSS 118º Point" and "Cobalt 135º Point"
COLUMNS = [("HSS 118°", "uncoated"), ("HSS 118°", "TiN"), ("HSS 118°", "TiCN"), ("HSS 118°", "TiAlN"),
           ("Cobalt 135°", "uncoated"), ("Cobalt 135°", "TiN"), ("Cobalt 135°", "TiCN"),
           ("Cobalt 135°", "TiAlN/AlTiN")]
WIRE_GAUGE_IN = {"#60": 0.040}
CAT_X1 = 178          # material class labels left of this x, treatments right of it


def _inch(t: str) -> float:
    """'7/64"', '1-1/8"', '#60' -> inches."""
    t = t.strip('"')
    if t in WIRE_GAUGE_IN:
        return WIRE_GAUGE_IN[t]
    whole, _, frac = t.partition("-") if "-" in t and "/" in t else ("0", "", t)
    return float(int(whole) + Fraction(frac))


def parse_hertel_drills(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        page = next((p for p in doc if "Hertel Drill Speeds and Feeds" in p.get_text()), None)
        if page is None:
            return [], ["no 'Hertel Drill Speeds and Feeds' table"]
        where = f"page {page.number + 1}"
        L = _lines(page)
        hdr = next(((y, ws) for y, ws in L if sum(w[4] == "SFPM" for w in ws) == 8), None)
        if hdr is None:
            return [], [f"{where}: SFPM column header not found"]
        col_x = [_cx(w) for w in hdr[1] if w[4] == "SFPM"]
        hb_x = next(_cx(w) for y, ws in L for w in ws if w[4] == "Hardness")
        feed_title = next(y for y, ws in L if " ".join(w[4] for w in ws).startswith("Feed per Revolution"))
        # feed bands: '#60 to 7/64"' ... 'Over 1-1/2"', and the IPR ranges under them
        band_line = next(ws for y, ws in L if y > feed_title and any(w[4] == "#60" for w in ws))
        text = " ".join(w[4] for w in band_line if w[0] < 440)
        bands = [(_inch(a), _inch(b)) for a, b in re.findall(r'(#?\d[\d/-]*"?)\s+to\s+(\d[\d/-]*")', text)]
        over = re.search(r'Over\s+(\d[\d/-]*")', text)
        if over:
            bands.append((_inch(over.group(1)), None))
        feed_line = next(ws for y, ws in L if y > feed_title and any(re.fullmatch(r"0\.\d{3}-0\.\d{3}", w[4]) for w in ws))
        feeds = [tuple(float(v) for v in w[4].split("-")) for w in feed_line if re.fullmatch(r"0\.\d{3}-0\.\d{3}", w[4])]
        if re.search(r"(0\.\d{3})\s+and\s+up", " ".join(w[4] for w in feed_line)):
            feeds.append((float(re.search(r"(0\.\d{3})\s+and\s+up", " ".join(w[4] for w in feed_line)).group(1)), None))
        if len(feeds) != len(bands):
            return [], [f"{where}: {len(bands)} diameter bands but {len(feeds)} feed ranges"]

        body = [(y, ws) for y, ws in L if hdr[0] + 5 < y < feed_title - 5]
        # ISO groups: letters at the left edge; each covers the rows up to the next ruled boundary
        iso_rules = sorted({round(d["rect"].y0, 1) for d in page.get_drawings() if d["rect"].height < 1.5
                            and d["rect"].x0 < 70 and d["rect"].x1 > 150 and hdr[0] < d["rect"].y0 < feed_title})
        bounds = [hdr[0]] + iso_rules + [feed_title]
        iso_of_band = {}
        for y, ws in body:
            for w in ws:
                if w[4] in ISO and w[0] < 60:
                    iso_of_band[next(k for k in range(len(bounds) - 1) if bounds[k] <= y < bounds[k + 1])] = w[4]
        # material class labels (x 70-190) and value rows (a number in an SFPM column)
        labels = [(y, " ".join(w[4] for w in ws if 70 < w[0] < CAT_X1)) for y, ws in body
                  if any(70 < w[0] < CAT_X1 for w in ws)]
        value_rows = [(y, ws) for y, ws in body
                      if any(RANGE_RE.match(w[4]) and min(abs(_cx(w) - x) for x in col_x) < 15 for w in ws)]
        note_rows = {y: (" ".join(w[4] for w in ws if w[0] > 300), " ".join(w[4] for w in ws if CAT_X1 <= w[0] < hb_x - 12))
                     for y, ws in body if "Parabolic" in " ".join(w[4] for w in ws)}
        # material classes are separated by ruled lines from the ISO column to the right edge
        class_rules = sorted({round(d["rect"].y0, 1) for d in page.get_drawings() if d["rect"].height < 1.5
                              and d["rect"].x0 < 80 and d["rect"].x1 > 400 and hdr[0] < d["rect"].y0 < feed_title})
        cbounds = [hdr[0]] + class_rules + [feed_title]
        for vy, ws in value_rows:
            cb = next(k for k in range(len(cbounds) - 1) if cbounds[k] <= vy < cbounds[k + 1])
            names = [t for ly, t in labels if cbounds[cb] <= ly < cbounds[cb + 1]]
            if len(names) != 1:
                warnings.append(f"{where}: row at y={vy:.0f}: {len(names)} material class labels in its band; skipped")
                continue
            category = names[0]
            band = next(k for k in range(len(bounds) - 1) if bounds[k] <= vy < bounds[k + 1])
            iso = iso_of_band.get(band, "")
            if not iso:
                warnings.append(f"{where}: row at y={vy:.0f} has no ISO group; skipped")
                continue
            treatment = " ".join(w[4] for w in ws if CAT_X1 <= w[0] < hb_x - 12)
            hb = " ".join(w[4] for w in ws if abs(_cx(w) - hb_x) < 18 and re.fullmatch(r"\d+(-\d+)?", w[4]))
            note = ""
            for ny, (ntext, ntreat) in note_rows.items():
                if 0 < vy - ny < 12:
                    # aluminium: "Non-Hardened" and the parabolic-drill note sit on the line above
                    note, treatment = ntext, treatment or ntreat
            code = re.sub(r"\s+", " ", f"{category}, {treatment}".strip(", "))
            for k, x in enumerate(col_x):
                cell = next((w[4] for w in ws if abs(_cx(w) - x) < 15 and RANGE_RE.match(w[4])), None)
                if cell is None:
                    continue
                m = RANGE_RE.match(cell)
                lo, hi = (float(m.group(1)), float(m.group(2))) if m.group(1) else (float(m.group(3)),) * 2
                kind, coating = COLUMNS[k]
                for (d0, d1), (f0, f1) in zip(bands, feeds):
                    rows.append({
                        "brand": BRAND, "grade": f"{kind} {coating}", "catalog_number": "",
                        "tool_family": f"Hertel {kind} point drills", "operation": "",
                        "iso_group": iso, "material_code": code, "cmc_no": "", "material": code,
                        "hardness_hb": float(hb) if hb.isdigit() else None,
                        "hardness": f"{hb} HB" if hb else "", "kc1_n_mm2": None,
                        "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                        "dc_min_mm": round(d0 * 25.4, 3), "dc_max_mm": round(d1 * 25.4, 3) if d1 else None,
                        "fn_min_mm_rev": round(f0 * 25.4, 4), "fn_mid_mm_rev": None,
                        "fn_max_mm_rev": round(f1 * 25.4, 4) if f1 else None,
                        "vc_at_fn_min_m_min": round(lo / 3.28084, 1), "vc_at_fn_mid_m_min": None,
                        "vc_at_fn_max_m_min": round(hi / 3.28084, 1),
                        "modifiers": {"grade_note": "drill material, point and coating as the catalog's column",
                                      "printed_inch": {"sfm": [lo, hi], "ipr": [f0, f1],
                                                       "diameter_in": [d0, d1]},
                                      "note": "conservative start values; speeds and feeds are independent ranges"}
                                     | ({"application_note": note} if note else {}),
                        "source": source, "page": page.number + 1,
                    })
    # identical rows printed more than once (e.g. three "Nonmetallic Materials" lines) collapse to one
    from cncpal_common import CUTTING_DATA_DEFAULTS, CUTTING_DATA_KEY
    seen, out = {}, []
    for r in rows:
        k = tuple((CUTTING_DATA_DEFAULTS | r).get(c) for c in CUTTING_DATA_KEY)
        v = (r["fn_min_mm_rev"], r["fn_max_mm_rev"], r["vc_at_fn_min_m_min"], r["vc_at_fn_max_m_min"])
        if k in seen:
            if seen[k] != v:
                warnings.append(f"{r['material_code']} {r['grade']}: printed twice with different values")
            continue
        seen[k] = v
        out.append(r)
    return out, warnings
