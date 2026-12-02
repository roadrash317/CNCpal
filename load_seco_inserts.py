"""Load Seco Tools insert / grade availability (the inserts table) from the Turning and Milling catalogs.

Usage: python load_seco_inserts.py --turning turning.pdf --milling milling.pdf [--dry-run]

Rows are stored under the source names the cutting data was loaded with (seco_turning_2026_2.pdf,
seco_milling_2026_sn2.pdf; catalogs.csv lists the files), unless --turning-source / --milling-source
say otherwise.

Turning inserts get application GENERAL TURNING (the Turning catalog's single cutting-data table
covers its grooving and parting grades too) and join the turning cutting data by grade. Milling
inserts get application MILLING and tool_families: the cutter families whose cutting data names an
insert of the same family (seco_inserts.link_cutters), so they join by grade and cutter. Run it after
load_seco.py --milling, and after migration 20261208000000 (inserts.tool_families).
"""
import argparse
import collections

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from seco_inserts import BRAND, link_cutters, parse_seco_inserts


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--turning"), ap.add_argument("--milling")
    ap.add_argument("--turning-source", default="seco_turning_2026_2.pdf")
    ap.add_argument("--milling-source", default="seco_milling_2026_sn2.pdf")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    rows, warnings = [], []
    if a.turning:
        r, w = parse_seco_inserts(a.turning, a.turning_source, "GENERAL TURNING")
        rows, warnings = rows + r, warnings + w
    db = None
    if a.milling:
        r, w = parse_seco_inserts(a.milling, a.milling_source, "MILLING")
        db = get_supabase()
        # the indexable cutters' cutting data (not the solid end mills or Niagara tables)
        cutting = fetch_all(db, "cutting_data", "tool_family,modifiers", brand=BRAND, application="MILLING",
                            source=a.milling_source)
        unlinked = link_cutters(r, cutting)
        print(f"Milling: {sum(1 for x in r if x['tool_families'])} of {len(r)} insert/grade rows linked to cutters; "
              f"{len(unlinked)} cutter families with cutting data have no linked insert: {', '.join(unlinked)}")
        rows, warnings = rows + r, warnings + w
    for w in warnings:
        print(f"⚠️ {w}")
    print(f"Found {len(rows)} insert/grade rows ({len({r['iso_code'] for r in rows})} inserts) "
          f"on {len({(r['source'], r['page']) for r in rows})} pages")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    print("Grades:", dict(collections.Counter(r["grade"] for r in rows).most_common()))
    if a.dry_run:
        return
    db = db or get_supabase()
    try:
        db.table("inserts").select("tool_families").limit(1).execute()
    except Exception:      # migration 20261208000000 not applied yet: load without the cutter links
        print("⚠️ inserts.tool_families doesn't exist yet; loading without cutter links "
              "(re-run after migration 20261208000000 to link milling inserts to their cutters)")
        rows = [{k: v for k, v in r.items() if k != "tool_families"} for r in rows]
    upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
