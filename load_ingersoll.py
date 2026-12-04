"""Load Ingersoll Cutting Tools speeds and feeds.

Usage: python load_ingersoll.py Gold-Rush_Unified_Catalog.pdf [CAT-033-ICTC-Solid-Carbide-Milling-Catalog.pdf] [--dry-run]

* cutting_data: the hole-making operating guidelines keyed on VDI 3323 material groups
  (ingersoll_catalog.parse_group_tables: center drills 45Z, Spot-In FAK / Y, DR solid carbide drills,
  QuadDrill Q / QA / QF, QuadBore 15S / 15C, gun drills), SFM / in/rev converted to metric. This
  loader replaces all Ingersoll cutting rows on each run.
* cutting_data: the QwikTwist replaceable point drill table (ingersoll_catalog.parse_qwiktwist): VDI
  groups with speed / feed cells merged over several groups, read from the drawn cell borders.
* cutting_data: the milling operating guidelines (end, face, contour mills, slotters; pdf pages 344-380)
  keyed on named material classes (ingersoll_catalog.parse_named_tables): SFM and feed per insert (stored
  as fz) per series, one row per grade the table ranks for that material (rank in modifiers.grade_rank;
  rank 1 = first choice). Insert types with their own grade group or feed column go in `operation`.
* cutting_data: the solid carbide milling guidelines, pdf pages 462-470 (ingersoll_catalog.parse_chip_surfer):
  Chip Surfer round line ball nose / end mills (4 cuts, engagement from the next page), high feed end
  mills 47A / 48A and 45A, 47Y thread mills (per VDI group and cutting diameter), T-slotter 18T.
* cutting_data: the ICTC solid carbide milling catalog (CAT-033), when given (ingersoll_catalog.parse_ictc):
  PrimoLine end mills for aluminum (P3N2R roughing, P3N1F / P3N2F finishing; grade IN05S) and for stainless
  steel (PrimoSS-V P4M1V / P4M2V, PrimoSS-H P5M / P6M; grade IN2205), SFM and fz per cutting diameter for
  slotting, shoulder, finishing and HEM cuts. Leave it out and those rows are dropped (the loader replaces all
  Ingersoll rows).
* cutting_data: turning, threading and T-Clamp cut-off / grooving speeds (ingersoll_turning.py): TaeguTec-style
  tables keyed on material descriptions, each stored under the VDI 3323 groups it covers.
* inserts: part number x grade x ISO group from the coloured availability marks (ingersoll_inserts.py).
* material_codes / brand_material_groups: ingersoll_material_codes.copy_codes (ISCAR's VDI groups, plus
  the milling classes matched to those groups).

The catalogs: https://www.ingersoll-imc.com/catalogs ("Gold-Rush Unified Catalog", "ICTC Solid Carbide
Milling Catalog"). Then run
machinability.py.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, INSERTS_KEY, check_cutting_row, get_supabase, upsert_rows
from ingersoll_catalog import BRAND, parse_group_tables, parse_chip_surfer, parse_ictc, parse_named_tables, parse_qwiktwist
from ingersoll_material_codes import copy_codes
from ingersoll_turning import parse_ingersoll_turning
from ingersoll_inserts import parse_ingersoll_inserts

SOURCE = "Ingersoll Gold-Rush Unified Catalog"
ICTC_SOURCE = "Ingersoll ICTC Solid Carbide Milling Catalog (CAT-033)"


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) not in (1, 2):
        raise SystemExit(__doc__)
    dry = "--dry-run" in sys.argv
    rows, warnings = parse_group_tables(args[0], SOURCE)
    for parse in (parse_chip_surfer, parse_named_tables, parse_qwiktwist, parse_ingersoll_turning):
        more_rows, more = parse(args[0], SOURCE)
        rows += more_rows
        warnings += more
    if len(args) == 2:
        more_rows, more = parse_ictc(args[1], ICTC_SOURCE)
        rows += more_rows
        warnings += more
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [(r, check_cutting_row(r)) for r in rows if check_cutting_row(r)]
    for r, why in bad:
        print(f"  rejected page {r['page']} {r['grade']} / group {r['material_code']}: {why}")
    rows = [r for r in rows if not check_cutting_row(r)]
    print(f"{len(rows)} cutting rows; by family:",
          dict(collections.Counter(r["tool_family"].split(":")[0] for r in rows)))
    db = get_supabase()
    copy_codes(db, dry)
    if dry:
        return
    db.table("cutting_data").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "cutting_data", rows, CUTTING_DATA_KEY)
    inserts, _ = parse_ingersoll_inserts(args[0], SOURCE)
    print(f"{len(inserts)} insert / grade / ISO rows for {len({r['iso_code'] for r in inserts})} part numbers")
    db.table("inserts").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "inserts", inserts, INSERTS_KEY)


if __name__ == "__main__":
    main()
