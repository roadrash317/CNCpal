"""Load a Sandvik Coromant ordering catalog (PDF) into the inserts and cutting_data tables.

Reads insert availability, turning/milling cutting-speed tables (sandvik_catalog.py) and drilling
tables for CoroDrill 870, 880 and DS20 (sandvik_drilling.py).

Also reads solid round tool cutting data (CoroMill Plura / 316, CoroDrill 86x / 400 / 430, CoroTap,
CoroReamer; sandvik_solid.py) from the Solid round tools catalog.

Usage: python load_sandvik.py path/to/catalog.pdf "Catalog name and edition" [--dry-run] [--skip-inserts]

--skip-inserts loads cutting data only; use it for an older catalog whose insert/grade lists a newer
catalog already loaded (otherwise the older recommendations overwrite the newer ones).

No LLM and no API cost: tables are read directly from the PDF text (see sandvik_catalog.py).
Download catalogs from https://www.sandvik.coromant.com/en-us/downloads (Ordering information).
"""
import collections
import re
import sys

from cncpal_common import CUTTING_DATA_KEY, INSERTS_KEY, check_cutting_row, get_supabase, upsert_rows
from sandvik_catalog import parse_catalog
from sandvik_drilling import apply_drill_diameters, parse_drilling
from sandvik_solid import expand_tap_grades, parse_solid


def sold_taps(db) -> list:
    """(ordering code, grade) for every Sandvik tap in the inserts table."""
    out, start = [], 0
    while True:
        page = (db.table("inserts").select("iso_code,grade").eq("brand", "Sandvik Coromant")
                .eq("application", "TAPPING").range(start, start + 999).execute().data)
        out += [(r["iso_code"], r["grade"]) for r in page]
        if len(page) < 1000:
            return out
        start += 1000


def main() -> None:
    args = [a for a in sys.argv[1:] if a not in ("--dry-run", "--skip-inserts")]
    if len(args) != 2:
        raise SystemExit('Usage: python load_sandvik.py path/to/catalog.pdf "Catalog name" [--dry-run] [--skip-inserts]')
    path, source = args
    print(f"Reading {path} ...")
    inserts, cutting, warnings = parse_catalog(path, source)
    sized = apply_drill_diameters(inserts, path)
    if sized:
        print(f"Gave {sized} drill insert rows a drill-diameter range from the drill-body tables")
    drilling, drill_warnings = parse_drilling(path, source)
    cutting += drilling
    warnings += drill_warnings
    solid, solid_warnings = parse_solid(path, source)
    if any(r.get("modifiers", {}).get("tap_lines") and r["grade"] == r["tool_family"] for r in solid):
        sold = sold_taps(get_supabase())
        solid, expanded = expand_tap_grades(solid, sold)
        print(f"Gave {expanded} tap rows without a grade the grades their tap line is sold in "
              f"({len(sold)} taps in the inserts table)")
    cutting += solid
    warnings += solid_warnings
    # the general reader flags pages it can't lay out; drop that where the drilling / solid-tool readers
    # took the page, or the left page of its spread (C-2900-25 p276/277, CoroDrill 860)
    covered = {r["page"] for r in drilling + solid}
    warnings = [w for w in warnings if not ((m := re.match(r"page (\d+): cutting-speed table in an unrecognised layout", w))
                                            and {int(m[1]), int(m[1]) - 1} & covered)]
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [r for r in cutting if check_cutting_row(r)]
    print(f"Found {len(inserts)} insert/grade rows ({len({r['iso_code'] for r in inserts})} inserts) "
          f"on {len({r['page'] for r in inserts})} pages")
    print(f"Found {len(cutting)} cutting data rows on pages {sorted({r['page'] for r in cutting})}; "
          f"{len(bad)} fail the sanity limits")
    print("Cutting data by application:", dict(collections.Counter(r["application"] for r in cutting)))
    tools = collections.Counter(r.get("tool_family") for r in cutting if r.get("tool_family"))
    if tools:
        print("Rows by tool family:", dict(tools))
    missing = sorted({r["grade"] for r in inserts} - {r["grade"] for r in cutting})
    if missing:
        print(f"Grades sold on inserts but with no cutting data in this catalog: {', '.join(missing)}")
    if "--dry-run" in sys.argv:
        return
    db = get_supabase()
    if "--skip-inserts" in sys.argv:
        print(f"Skipping {len(inserts)} insert/grade rows (--skip-inserts)")
    else:
        upsert_rows(db, "inserts", inserts, INSERTS_KEY)
    upsert_rows(db, "cutting_data", cutting, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
