"""Load Kennametal solid drills, end mills and drill / milling inserts from the Master Catalog's index by
order number into the inserts table (kennametal_index.py, kennametal_tools.py).

Usage: python load_kennametal_tools.py vol2.pdf ["Kennametal Master Catalog 2018 Vol. 2 Rotating Tools (metric)"] [--dry-run]
"""
import collections
import sys

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from kennametal_index import parse_index
from kennametal_tools import BRAND, build_rows


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if not args:
        raise SystemExit(__doc__)
    source = args[1] if len(args) > 1 else "Kennametal Master Catalog 2018 Vol. 2 Rotating Tools (metric)"
    index = parse_index(args[0])
    db = get_supabase()
    families = collections.defaultdict(set)
    for c in fetch_all(db, "cutting_data", "application,tool_family,grade", brand=BRAND):
        if c["application"] in ("DRILLING", "MILLING"):
            families[(c["application"], c["tool_family"])].add(c["grade"])
    rows, stats = build_rows(index, families, source)
    used = {t for r in rows for t in r["tool_families"]}
    print(f"{len(index)} index entries; {stats}; {len(rows)} rows")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    print("Cutting tables with no product:", sorted(f for a, f in families if f not in used))
    if "--dry-run" in sys.argv:
        return
    db.table("inserts").delete().eq("brand", BRAND).eq("source", source).execute()
    upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
