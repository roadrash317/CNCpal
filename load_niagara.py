"""Load Niagara Cutter products (US catalog) and the cutting data only that catalog prints.

Usage: python load_niagara.py us-catalog.pdf navigator-2023.pdf [--dry-run]

* cutting_data: the US catalog's own START VALUES tables (niagara_catalog.parse_niagara) that name a
  series the newer 2023 Navigator catalog doesn't print (load_seco.py --niagara loads that one). A
  product links to the 2023 tables for its series where they exist, else to the US catalog's.
* inserts: every product row (EDP number + code) whose series has a cutting table, in either catalog
  (niagara_products). Run tool_codes.py afterwards so search finds them.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, INSERTS_KEY, check_cutting_row, get_supabase, upsert_rows
from niagara_catalog import parse_niagara
from niagara_products import link_products, parse_products, series_names

US_SOURCE = "Niagara Cutter Solid Round Tooling Catalog & Technical Guide (US, 2017)"


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 2:
        raise SystemExit(__doc__)
    us_path, nav_path = args
    us_rows, us_warn = parse_niagara(us_path, US_SOURCE)
    nav_rows, _ = parse_niagara(nav_path, nav_path.split("/")[-1])
    nav_series = set().union(*(series_names(r["grade"]) for r in nav_rows))
    # a US table is loaded when it names a series the 2023 catalog doesn't print (S738 / S938: for S938);
    # products of series the 2023 catalog prints still link to its tables only (link_products)
    only_us = {r["grade"] for r in us_rows if series_names(r["grade"]) - nav_series}
    cutting = [r for r in us_rows if r["grade"] in only_us and not check_cutting_row(r)]
    print(f"US catalog: {len(us_rows)} cutting rows, {len(only_us)} series tables not in the 2023 catalog "
          f"-> {len(cutting)} rows to load; {sum(1 for w in us_warn if any(g in w for g in only_us))} warnings on them")

    products = parse_products(us_path)
    rows, unlinked = link_products(products, [{r["grade"]: r["tool_family"] for r in nav_rows},
                                              {r["grade"]: r["tool_family"] for r in cutting}], US_SOURCE)
    print(f"{len(products)} products; {len({r['iso_code'] for r in rows})} linked to cutting data "
          f"({len(rows)} rows); {len(unlinked)} without a cutting table")
    print("  most common series without one:",
          collections.Counter(p["series"] for p in unlinked).most_common(15))
    if "--dry-run" in sys.argv:
        return
    db = get_supabase()
    upsert_rows(db, "cutting_data", cutting, CUTTING_DATA_KEY)
    upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
