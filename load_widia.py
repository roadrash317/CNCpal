"""Load WIDIA cutting data into cutting_data, and link WIDIA's material groups to real materials.

Usage: python load_widia.py catalog.pdf "Catalog name" [--dry-run]

WIDIA's catalog uses Kennametal's material groups (same codes, same names: P0-P6, M1-M3, K1-K3,
N1-N4, S1-S4, H1-H4) but prints no W.-Nr. list of its own. Its material_codes rows are therefore
copied from Kennametal's for the same group code (widia_material_codes.py) and stored as inferred
(method 'cross-brand'), so the app can show them as derived rather than printed by WIDIA.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from widia_catalog import BRAND, parse_widia
from widia_holemaking import parse_widia_holemaking
from widia_turning import parse_widia_turning
from widia_material_codes import copy_codes

def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 2:
        raise SystemExit('Usage: python load_widia.py catalog.pdf "Catalog name" [--dry-run]')
    path, source = args
    rows, warnings = parse_widia(path, source)
    r, w = parse_widia_holemaking(path, source)      # section C / D: drills, reamers, Top Cut 4, VariTap
    rows, warnings = rows + r, warnings + w
    # section E min / Start / max charts (ceramic / CBN / PCD, WMT, TopGroove, TopThread), on pages the
    # Kennametal-layout parsers left unread
    r, w = parse_widia_turning(path, source, skip_pages={x["page"] for x in rows})
    rows, warnings = rows + r, warnings + w
    for r in rows:
        # Kennametal's C groups (composites) have no ISO 513 letter; the database files them under
        # 'O' (other materials, as Sandvik's O groups); the material code keeps the C ('C1' ...)
        if r["iso_group"] == "C":
            r["iso_group"] = "O"
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [r for r in rows if check_cutting_row(r)]
    print(f"Found {len(rows)} rows on {len({r['page'] for r in rows})} pages; {len(bad)} fail the sanity limits")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    if "--dry-run" in sys.argv:
        return
    db = get_supabase()
    upsert_rows(db, "cutting_data", rows, CUTTING_DATA_KEY)
    copy_codes(db, source)
    groups = fetch_all(db, "brand_material_groups", "code,name,tensile_mpa,hardness_hb,hardness_hrc,source",
                       brand="Kennametal", scheme="group")
    upsert_rows(db, "brand_material_groups", [g | {"brand": BRAND, "scheme": "group"} for g in groups],
                ["brand", "scheme", "code"])


if __name__ == "__main__":
    main()
