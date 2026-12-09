"""Load the Hertel (MSC Industrial) technical-information tables into cutting_data.

Usage: python load_hertel_tech.py FILE.pdf [FILE.pdf ...] [--dry-run]

Reads HSS taps, solid carbide / high helix end mills, HID indexable drills, HMD modular drills,
HertelNotch inserts and carbide turning inserts (hertel_tech.py); each file's name is its source.
No LLM; values are converted from SFM / IPR / IPT to metric. Then run map_hertel_materials.py.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from hertel_tech import parse_hertel_tech


def main() -> None:
    paths = [a for a in sys.argv[1:] if a != "--dry-run"]
    if not paths:
        raise SystemExit("Usage: python load_hertel_tech.py FILE.pdf [FILE.pdf ...] [--dry-run]")
    rows = []
    for path in paths:
        r, warnings = parse_hertel_tech(path, path.split("/")[-1])
        for w in warnings:
            print(f"⚠️ {path.split('/')[-1]}: {w}")
        rows += r
    bad = [r for r in rows if check_cutting_row(r)]
    for r in bad:
        print(f"❌ p{r['page']} {r['material_code']} {r['grade']}: {check_cutting_row(r)}")
    rows = [r for r in rows if not check_cutting_row(r)]
    print(f"Found {len(rows)} rows; {len(bad)} fail the sanity limits")
    print("By tool family:", dict(collections.Counter(r["tool_family"] for r in rows)))
    if "--dry-run" in sys.argv:
        return
    upsert_rows(get_supabase(), "cutting_data", rows, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
