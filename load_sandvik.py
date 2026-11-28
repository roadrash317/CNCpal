"""Load a Sandvik Coromant ordering catalog (PDF) into the inserts and cutting_data tables.

Usage: python load_sandvik.py path/to/catalog.pdf "Catalog name and edition" [--dry-run]

No LLM and no API cost: tables are read directly from the PDF text (see sandvik_catalog.py).
Download catalogs from https://www.sandvik.coromant.com/en-us/downloads (Ordering information).
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, INSERTS_KEY, check_cutting_row, get_supabase, upsert_rows
from sandvik_catalog import parse_catalog


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 2:
        raise SystemExit('Usage: python load_sandvik.py path/to/catalog.pdf "Catalog name" [--dry-run]')
    path, source = args
    print(f"Reading {path} ...")
    inserts, cutting, warnings = parse_catalog(path, source)
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [r for r in cutting if check_cutting_row(r)]
    print(f"Found {len(inserts)} insert/grade rows ({len({r['iso_code'] for r in inserts})} inserts) "
          f"on {len({r['page'] for r in inserts})} pages")
    print(f"Found {len(cutting)} cutting data rows on pages {sorted({r['page'] for r in cutting})}; "
          f"{len(bad)} fail the sanity limits")
    print("Cutting data by application:", dict(collections.Counter(r["application"] for r in cutting)))
    missing = sorted({r["grade"] for r in inserts} - {r["grade"] for r in cutting})
    if missing:
        print(f"Grades sold on inserts but with no cutting data in this catalog: {', '.join(missing)}")
    if "--dry-run" in sys.argv:
        return
    db = get_supabase()
    upsert_rows(db, "inserts", inserts, INSERTS_KEY)
    upsert_rows(db, "cutting_data", cutting, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
