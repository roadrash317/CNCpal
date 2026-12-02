"""Load the Hertel jobber drills (MSC EDP numbers) from the Hertel sell sheet into the inserts table.

Page 2 lists jobber drills 1/16" - 1/2" with the EDP number for each drill type: HSS bright, HSS 118°
oxide, HSS 135° oxide, cobalt 135° and cobalt 135° TiAlN. They are matched to the speed table's drill
columns (hertel_catalog.py): HSS bright and 118° oxide -> "HSS 118° uncoated" (oxide is a surface
treatment, not one of the table's coatings), cobalt -> "Cobalt 135° uncoated", TiAlN -> "Cobalt 135°
TiAlN/AlTiN". The speed table has no column for HSS 135° drills, so those are left out.

Usage: python load_hertel_tools.py hertel-drills.pdf ["source name"] [--dry-run]
"""
import re
import sys

import pymupdf

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from hertel_catalog import BRAND, _inch
from sandvik_catalog import _cx, _lines

COLUMNS = {"Bright": ("HSS 118° uncoated", "Hertel HSS 118° point drills", "HSS jobber drill, bright"),
           "118º": ("HSS 118° uncoated", "Hertel HSS 118° point drills", "HSS jobber drill, 118° oxide"),
           "Cobalt": ("Cobalt 135° uncoated", "Hertel Cobalt 135° point drills", "Cobalt 135° jobber drill"),
           "TiAIN": ("Cobalt 135° TiAlN/AlTiN", "Hertel Cobalt 135° point drills", "Cobalt 135° jobber drill, TiAlN")}


def parse(path: str, source: str):
    rows = []
    with pymupdf.open(path) as doc:
        page = next(p for p in doc if "Jobber Drills" in p.get_text() and "Bright" in p.get_text())
        L = _lines(page)
        hdr = next(ws for y, ws in L if any(w[4] == "Bright" for w in ws))
        cols = [(_cx(w), COLUMNS[w[4]]) for w in hdr if w[4] in COLUMNS]
        for y, ws in L:
            size = next((w[4] for w in ws if 185 < w[0] < 215 and re.fullmatch(r"\d+/\d+", w[4])), None)
            if not size:
                continue
            d = round(_inch(size + '"') * 25.4, 3)
            for w in ws:
                if not re.fullmatch(r"\d{8}", w[4]):
                    continue
                x, (grade, family, desc) = min(cols, key=lambda c: abs(c[0] - _cx(w)))
                if abs(x - _cx(w)) > 20:
                    continue          # the HSS 135° oxide column
                rows.append({"brand": BRAND, "iso_code": w[4], "ansi_code": "", "insert_shape": "", "chipbreaker": "",
                             "corner_radius_mm": None, "grade": grade, "iso_group": "", "recommendation": "",
                             "product_family": f"{desc}, {size}\"", "application": "DRILLING", "insert_size": "",
                             "dc_min_mm": d, "dc_max_mm": d, "tool_families": [family],
                             "source": source, "page": page.number + 1})
    return rows


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    source = args[1] if len(args) > 1 else "hertel-drills.pdf"      # as load_hertel.py
    rows = parse(args[0], source)
    print(f"{len(rows)} drills; by grade: {sorted({r['grade'] for r in rows})}")
    if "--dry-run" not in sys.argv:
        upsert_rows(get_supabase(), "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
