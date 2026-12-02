"""Load ISCAR drills, drill heads, reamers, boring heads, end mills and grooving / threading / milling
inserts into the inserts table (iscar_products.py reads the catalogs, iscar_tools.py matches them to the
cutting data already loaded by load_iscar.py).

Usage: python load_iscar_tools.py [--dry-run] HOLE_MAKING_CATALOG.pdf MILLING_CATALOG.pdf
           TURNING_CATALOG_part_1.pdf TURNING_CATALOG_part_2.pdf THREADING-CATALOG.pdf

The catalog file name is the source name, as in load_iscar.py.
"""
import collections
import os
import sys

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from iscar_products import parse_iscar_products
from iscar_tools import BRAND, build_rows

DEFAULT_APP = [("HOLE", "DRILLING"), ("DRILL", "DRILLING"), ("MILL", "MILLING"), ("THREAD", "THREAD TURNING"),
               ("TURN", "GENERAL TURNING")]


def main() -> None:
    paths = [a for a in sys.argv[1:] if a != "--dry-run"]
    if not paths:
        raise SystemExit(__doc__)
    products = []
    for path in paths:
        name = os.path.basename(path)
        app = next((a for k, a in DEFAULT_APP if k in name.upper()), "")
        ps = parse_iscar_products(path, app)
        for p in ps:
            p["source"] = name
        print(f"{name}: {len(ps)} product rows")
        products += ps
    db = get_supabase()
    tables = collections.defaultdict(set)
    for c in fetch_all(db, "cutting_data", "application,tool_family,grade", brand=BRAND):
        tables[(c["application"], c["tool_family"])].add(c["grade"])
    rows, stats = build_rows(products, tables, lambda p: p["source"])
    print(f"products matched to cutting data: {stats}; {len(rows)} rows ({len({r['iso_code'] for r in rows})} tools)")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    used = collections.Counter(t for r in rows for t in r["tool_families"])
    print("Cutting tables with no product:", sorted(t for (a, t) in tables if a != "GENERAL TURNING" and t not in used))
    if "--dry-run" in sys.argv:
        return
    for src in {r["source"] for r in rows}:
        # replace earlier runs' tools; the turning inserts from insert_feed_ranges (iscar_inserts.py)
        # carry application GENERAL TURNING and stay
        db.table("inserts").delete().eq("brand", BRAND).eq("source", src).neq("application", "GENERAL TURNING").execute()
    upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
