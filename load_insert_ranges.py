"""Load feed and depth-of-cut ranges per insert / insert geometry into insert_feed_ranges.

Usage: python load_insert_ranges.py [--kennametal vol1_turning.pdf] [--iscar turning_1.pdf ...]
                                   [--seco turning.pdf] [--sandvik c-2900-27.pdf] [--dry-run]

- Kennametal: the "Chip Control Geometries" pages (kennametal_geometry.py): one range per geometry.
- ISCAR: the insert tables' "Recommended Machining Data" columns (iscar_insert_ranges.py): one range per insert.
- Seco Tools: the Turning catalog's chipbreaker pages (seco_geometry.py): one range per chipbreaker, for the
  negative and the positive basic shapes.
- Sandvik Coromant: the Turning tools catalog's "Recommended depth of cut and cutting feed, metric" pages
  (sandvik_insert_ranges.py): one range per insert, with the catalog's recommended starting values.

Each brand given on the command line has all its rows replaced, so a corrected parser leaves nothing behind.
"""
import collections
import sys
from typing import Dict, List

from cncpal_common import get_supabase, upsert_rows
from iscar_insert_ranges import parse_iscar_insert_ranges
from kennametal_geometry import parse_kennametal_geometry
from sandvik_insert_ranges import parse_sandvik_insert_ranges
from seco_geometry import parse_seco_geometry

KEY = ["brand", "application", "insert_style", "variant", "insert_code"]
DEFAULTS = {"variant": "", "insert_code": "", "description": "", "operation": "", "iso_groups": [], "grades": [],
            "fn_start_mm_rev": None, "ap_start_mm": None, "start_note": ""}


def _args(flag: str) -> List[str]:
    out, on = [], False
    for a in sys.argv[1:]:
        if a.startswith("--"):
            on = a == flag
        elif on:
            out.append(a)
    return out


def main() -> None:
    parsers = {"Kennametal": (_args("--kennametal"), parse_kennametal_geometry),
               "ISCAR": (_args("--iscar"), parse_iscar_insert_ranges),
               "Seco Tools": (_args("--seco"), parse_seco_geometry),
               "Sandvik Coromant": (_args("--sandvik"), parse_sandvik_insert_ranges)}
    if not any(paths for paths, _ in parsers.values()):
        raise SystemExit(__doc__)
    by_brand: Dict[str, List[Dict]] = {}
    for brand, (paths, parse) in parsers.items():
        for path in paths:
            source = path.split("/")[-1]
            rows, warnings = parse(path, source)
            for w in warnings:
                print(f"⚠️ {source}: {w}")
            print(f"{source}: {len(rows)} ranges")
            by_brand.setdefault(brand, []).extend({**DEFAULTS, **r} for r in rows)
    for brand, rows in by_brand.items():
        print(f"{brand}: {len(rows)} rows; by insert style:",
              dict(collections.Counter(r["insert_style"] for r in rows).most_common(8)))
    if "--dry-run" in sys.argv:
        return
    db = get_supabase()
    for brand, rows in by_brand.items():
        db.table("insert_feed_ranges").delete().eq("brand", brand).execute()
        upsert_rows(db, "insert_feed_ranges", rows, KEY)


if __name__ == "__main__":
    main()
