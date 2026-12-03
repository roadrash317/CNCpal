"""Load Ingersoll Cutting Tools speeds and feeds.

Usage: python load_ingersoll.py Gold-Rush_Unified_Catalog.pdf [--dry-run]

* cutting_data: the hole-making operating guidelines keyed on VDI 3323 material groups
  (ingersoll_catalog.parse_group_tables: center drills 45Z, Spot-In FAK / Y, DR solid carbide drills,
  QuadDrill Q / QA / QF, QuadBore 15S / 15C, gun drills), SFM / in/rev converted to metric. This
  loader replaces all Ingersoll cutting rows on each run.
* material_codes / brand_material_groups: ingersoll_material_codes.copy_codes (ISCAR's VDI groups).

The catalog: https://www.ingersoll-imc.com/catalogs ("Gold-Rush Unified Catalog"). Then run
machinability.py.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from ingersoll_catalog import BRAND, parse_group_tables
from ingersoll_material_codes import copy_codes

SOURCE = "Ingersoll Gold-Rush Unified Catalog"


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        raise SystemExit(__doc__)
    dry = "--dry-run" in sys.argv
    rows, warnings = parse_group_tables(args[0], SOURCE)
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [(r, check_cutting_row(r)) for r in rows if check_cutting_row(r)]
    for r, why in bad:
        print(f"  rejected page {r['page']} {r['grade']} / group {r['material_code']}: {why}")
    rows = [r for r in rows if not check_cutting_row(r)]
    print(f"{len(rows)} cutting rows; by table:",
          dict(collections.Counter(f"{r['tool_family']} ({r['grade']})" for r in rows)))
    db = get_supabase()
    copy_codes(db, dry)
    if dry:
        return
    db.table("cutting_data").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "cutting_data", rows, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
