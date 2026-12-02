"""Load Hertel (MSC Industrial) drill speeds and feeds into cutting_data.

Usage: python load_hertel.py hertel-drills.pdf [--dry-run]

Reads the "Hertel Drill Speeds and Feeds" table of the HSS & Cobalt Drills sell sheet
(hertel_catalog.py). No LLM; values are converted from SFPM / IPR to metric.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from hertel_catalog import parse_hertel_drills


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 1:
        raise SystemExit("Usage: python load_hertel.py hertel-drills.pdf [--dry-run]")
    path = args[0]
    rows, warnings = parse_hertel_drills(path, path.split("/")[-1])
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [r for r in rows if check_cutting_row(r)]
    print(f"Found {len(rows)} rows; {len(bad)} fail the sanity limits")
    print("By drill type:", dict(collections.Counter(r["grade"] for r in rows)))
    if "--dry-run" in sys.argv:
        return
    upsert_rows(get_supabase(), "cutting_data", rows, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
