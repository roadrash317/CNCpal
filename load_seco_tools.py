"""Load Seco Tools drills, taps, thread mills, reamer heads, Bifix blades and Perfomax inserts into
the inserts table (see seco_tools.py), matched to the Seco cutting data already loaded.

Usage: python load_seco_tools.py --holemaking holemaking.pdf --threading threading.pdf
                                --endmills solid_end_mills.pdf [--dry-run]

Run after load_seco.py --holemaking / --threading. Rows are stored under the source names the cutting
data was loaded with (seco_holemaking_2026_sn2.pdf, GB-Threading-2026SN2.pdf).
"""
import argparse
import collections

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from seco_products import parse_seco_products
from seco_tools import BRAND, build_endmill_rows, build_rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--holemaking"), ap.add_argument("--threading"), ap.add_argument("--endmills")
    ap.add_argument("--endmills-source", default="GB-SolidEndMills-20262pdf.pdf")
    ap.add_argument("--holemaking-source", default="seco_holemaking_2026_sn2.pdf")
    ap.add_argument("--threading-source", default="GB-Threading-2026SN2.pdf")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    products = []
    for cat, path in (("holemaking", a.holemaking), ("threading", a.threading)):
        if path:
            ps = parse_seco_products(path)
            for p in ps:
                p["catalog"] = cat
            products += ps
    db = get_supabase()
    cutting = fetch_all(db, "cutting_data", "application,tool_family,grade,catalog_number,source", brand=BRAND)
    rows, stats = build_rows(products, cutting, {"holemaking": a.holemaking_source,
                                                 "threading": a.threading_source})
    if a.endmills:
        r, st = build_endmill_rows(parse_seco_products(a.endmills), cutting, a.endmills_source)
        print(f"end mills: {st}")
        rows += r
    print(f"{len(products)} product rows read; matched: {stats}")
    print(f"{len(rows)} tool/grade rows ({len({r['iso_code'] for r in rows})} tools)")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    used = {(r["application"], r["grade"]) for r in rows}
    missing = sorted({(c["application"], c["grade"]) for c in cutting
                      if c["application"] in ("DRILLING", "REAMING", "TAPPING")} - used)
    print(f"Cutting-data grades with no tool: {missing}")
    if a.dry_run:
        return
    # replace what earlier runs stored from these catalogs (a tool's matched grade can change)
    for src in {r["source"] for r in rows}:
        db.table("inserts").delete().eq("brand", BRAND).eq("source", src).execute()
    upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
