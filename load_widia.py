"""Load WIDIA cutting data into cutting_data, and link WIDIA's material groups to real materials.

Usage: python load_widia.py catalog.pdf "Catalog name" [--dry-run]

WIDIA's catalog uses Kennametal's material groups (same codes, same names: P0-P6, M1-M3, K1-K3,
N1-N4, S1-S4, H1-H4) but prints no W.-Nr. list of its own. Its material_codes rows are therefore
taken from Kennametal's catalog list for the same group code and stored as inferred
(method 'cross-brand', confidence 'high'), with that reason in `evidence`, so the app can show them
as derived rather than printed by WIDIA.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from widia_catalog import BRAND, parse_widia

EVIDENCE = {"basis": "WIDIA (a Kennametal brand) uses Kennametal's material groups; the group names on the "
                     "WIDIA Master Catalog material page match Kennametal's word for word",
            "from": "Kennametal catalog material list"}


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 2:
        raise SystemExit('Usage: python load_widia.py catalog.pdf "Catalog name" [--dry-run]')
    path, source = args
    rows, warnings = parse_widia(path, source)
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [r for r in rows if check_cutting_row(r)]
    print(f"Found {len(rows)} rows on {len({r['page'] for r in rows})} pages; {len(bad)} fail the sanity limits")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    if "--dry-run" in sys.argv:
        return
    db = get_supabase()
    upsert_rows(db, "cutting_data", rows, CUTTING_DATA_KEY)
    kmt = fetch_all(db, "material_codes", "code,wnr", brand="Kennametal", scheme="group", inferred=False)
    codes = [{"brand": BRAND, "scheme": "group", "code": c["code"], "wnr": c["wnr"], "note": "", "source": source,
              "page": None, "inferred": True, "method": "cross-brand", "confidence": "high", "accuracy": None,
              "evidence": EVIDENCE} for c in kmt]
    # replace the whole copy, so links Kennametal's list has since dropped or corrected don't linger
    db.table("material_codes").delete().eq("brand", BRAND).eq("method", "cross-brand").execute()
    upsert_rows(db, "material_codes", codes, ["brand", "scheme", "code", "wnr"])
    groups = fetch_all(db, "brand_material_groups", "code,name,tensile_mpa,hardness_hb,hardness_hrc,source",
                       brand="Kennametal", scheme="group")
    upsert_rows(db, "brand_material_groups", [g | {"brand": BRAND, "scheme": "group"} for g in groups],
                ["brand", "scheme", "code"])


if __name__ == "__main__":
    main()
