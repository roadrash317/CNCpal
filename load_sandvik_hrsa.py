"""Load the Sandvik Coromant HRSA application guide (2025) cutting data into cutting_data.

The values are hand transcribed in sandvik_hrsa.py (the guide is case studies and recommendation tables,
not a catalog layout a parser can read).

Usage: python load_sandvik_hrsa.py [--dry-run]
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_DEFAULTS, CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from sandvik_hrsa import all_rows


def main() -> None:
    rows = all_rows()
    keys = collections.Counter(tuple((CUTTING_DATA_DEFAULTS | r).get(k) for k in CUTTING_DATA_KEY) for r in rows)
    dupes = [k for k, n in keys.items() if n > 1]
    for k in dupes:
        print(f"⚠️ duplicate key: {k}")
    bad = [(r, why) for r in rows if (why := check_cutting_row(r))]
    for r, why in bad:
        print(f"⚠️ p{r['page']} {r['grade']} {r['catalog_number']}: {why}")
    print(f"{len(rows)} rows; {len(dupes)} duplicate keys; {len(bad)} fail the sanity limits")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    print("By material:", dict(collections.Counter(r["material_code"] for r in rows)))
    if "--dry-run" in sys.argv:
        return
    upsert_rows(get_supabase(), "cutting_data", rows, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
