"""Fill the cutting diameter of Sandvik Coromant solid tools from their ordering codes.

The 2026 catalogs list solid drills, end mills and taps with their grades but print the diameter only
in the code, so those inserts rows have no dc_min_mm / dc_max_mm and insert_cutting_data matches them to
cutting data for every diameter. The codes carry it:

* CoroDrill 460 / 462 / 860 / 861 ...  862.1-0330-010A1-XM -> 3.30 (hundredths of a mm)
* CoroDrill DE10 heads                 DE10-0900-090-M5   -> 9.00
* CoroMill Plura / Dura                1K334-0600-050-XD  -> 6.00, 2P340-0200-PB -> 2.00
* CoroMill 316 heads                   316-10SM350-10005P -> 10
* CoroTap                              T200-XM100DA-M6    -> 6 (metric), ...-1/4 -> 6.35; numbered
                                       sizes (2-56) are left empty

Usage: python sandvik_diameters.py [--dry-run]
"""
import re
import sys
from fractions import Fraction
from typing import Optional

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND = "Sandvik Coromant"
COLUMNS = ("brand,iso_code,ansi_code,insert_shape,chipbreaker,corner_radius_mm,grade,iso_group,recommendation,"
           "product_family,application,insert_size,dc_min_mm,dc_max_mm,tool_families,source,page")


def diameter(code: str) -> Optional[float]:
    for rx, scale in ((r"^\d{3}\.\d-(\d{4})-", 100), (r"^DE\d\d-(\d{4})-", 100), (r"^\d[A-Z]\d{3}-(\d{4})", 100)):
        m = re.match(rx, code)
        if m:
            return int(m.group(1)) / scale
    m = re.match(r"^316-(\d{2})S", code)
    if m:
        return float(m.group(1))
    if re.match(r"^T\d00-", code):
        m = re.search(r"-M(\d+(?:\.\d+)?)(?:X[\d.]+)?$", code)
        if m:
            return float(m.group(1))
        m = re.search(r"-(?:(\d+)-)?(\d+)/(\d+)(?:-\d+)?$", code)
        if m:
            whole = int(m.group(1) or 0) if m.group(1) and int(m.group(1)) < 5 else 0
            return round(float(whole + Fraction(int(m.group(2)), int(m.group(3)))) * 25.4, 3)
    return None


def main() -> None:
    db = get_supabase()
    out = []
    for app in ("DRILLING", "MILLING", "REAMING", "TAPPING"):
        for r in fetch_all(db, "inserts", COLUMNS, brand=BRAND, application=app):
            if r["dc_min_mm"] is None:
                d = diameter(r["iso_code"])
                if d:
                    out.append(r | {"dc_min_mm": d, "dc_max_mm": d})
    print(f"{len(out)} rows get a diameter")
    if "--dry-run" not in sys.argv:
        upsert_rows(db, "inserts", out, INSERTS_KEY)


if __name__ == "__main__":
    main()
