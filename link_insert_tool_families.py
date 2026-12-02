"""Fill inserts.tool_families from what is already in the database (no catalog PDFs needed).

The insert loaders (load_seco_inserts.py, load_kennametal_inserts.py, iscar_inserts.py,
load_widia_inserts.py) set tool_families when the column exists, and leave it out when migration
20261208000000 hasn't been applied yet. Run this once the migration is live (and again after
reloading cutting data) to link the inserts to their cutting data:

* Seco milling: the cutter families whose cutting data names an insert of the same family;
* Kennametal: the grade tables that cover the insert (negative / positive turning, grooving, threading);
* ISCAR: the catalog's user-guide tables for the insert's application;
* WIDIA: milling cutter series whose words all appear in the insert's page title; the turning grade table.

Usage: python link_insert_tool_families.py [--dry-run] [brand ...]
"""
import collections
import sys

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all
import iscar_inserts
import load_kennametal_inserts
import load_widia_inserts
import seco_inserts

COLUMNS = ("brand,iso_code,ansi_code,insert_shape,chipbreaker,corner_radius_mm,grade,iso_group,recommendation,"
           "product_family,application,insert_size,dc_min_mm,dc_max_mm,tool_families,source,page")


def link(db, brand: str, rows):
    if brand == "Seco Tools":
        # milling insert pages only; solid tools keep the links load_seco_tools.py gave them
        mill = [r for r in rows if r["application"] == "MILLING" and r["source"] == "seco_milling_2026_sn2.pdf"]
        cutting = fetch_all(db, "cutting_data", "tool_family,modifiers", brand=brand, application="MILLING")
        unlinked = seco_inserts.link_cutters(mill, cutting)
        print(f"  Seco milling cutter families with no linked insert: {len(unlinked)}")
    elif brand == "Kennametal":
        # turning insert pages; the Vol. 2 tools (load_kennametal_tools.py) keep their own links
        for r in rows:
            if r["application"] in ("GENERAL TURNING", "PARTING AND GROOVING", "THREAD TURNING"):
                r["tool_families"] = load_kennametal_inserts.tool_families(r)
    elif brand == "ISCAR":
        # the turning inserts built from insert_feed_ranges; load_iscar_tools.py links the rest itself
        for r in rows:
            if r["application"] == "GENERAL TURNING":
                r["tool_families"] = iscar_inserts.TABLES["GENERAL TURNING"]
    elif brand == "Widia":
        load_widia_inserts.link_tool_families(rows, fetch_all(db, "cutting_data", "application,tool_family",
                                                              brand=brand))


def main() -> None:
    dry = "--dry-run" in sys.argv
    brands = [a for a in sys.argv[1:] if a != "--dry-run"] or ["Seco Tools", "Kennametal", "ISCAR", "Widia"]
    db = get_supabase()
    db.table("inserts").select("tool_families").limit(1).execute()      # fails until the migration is live
    for brand in brands:
        rows = fetch_all(db, "inserts", COLUMNS, brand=brand)
        link(db, brand, rows)
        linked = sum(1 for r in rows if r.get("tool_families"))
        print(f"{brand}: {linked} of {len(rows)} inserts rows linked; by application: "
              f"{dict(collections.Counter(r['application'] for r in rows if r.get('tool_families')))}")
        if not dry:
            upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
