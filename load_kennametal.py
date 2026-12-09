"""Load Kennametal cutting data (end mills, drills, reamers, boring heads, taps, thread mills, indexable-milling
starting speeds, turning and grooving / threading starting speeds) into cutting_data.

Usage: python load_kennametal.py catalog.pdf "Catalog name" [--dry-run]

Material labels use Kennametal's own group names from the catalog's Workpiece Materials listing
("P3 Alloy Steels and Tool Steels"); material_code holds the group (P3), which the material
cross-reference (material_codes, scheme 'group') links to real materials.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from kennametal_catalog import parse_kennametal
from kennametal_holefinish import parse_kennametal_holefinish
from kennametal_starting import parse_kennametal_starting
from material_xref import parse_kennametal_xref


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 2:
        raise SystemExit('Usage: python load_kennametal.py catalog.pdf "Catalog name" [--dry-run]')
    path, source = args
    rows, warnings = parse_kennametal(path, source)
    # starting-speed tables (Vol. 1 Turning: "Starting Conditions", grooving and threading speeds)
    r, w = parse_kennametal_starting(path, source)
    rows, warnings = rows + r, warnings + w
    # Vol. 2: reamers, boring heads, taps, thread mills and indexable-milling starting speeds
    r, w = parse_kennametal_holefinish(path, source)
    rows, warnings = rows + r, warnings + w
    _, _, groups, _ = parse_kennametal_xref(path, source)
    names = {g["code"]: g.get("name", "") for g in groups}
    for r in rows:
        if names.get(r["material_code"]):
            r["material"] = f"{r['material_code']} {names[r['material_code']]}"
    for r in rows:
        # Kennametal's C groups (composites) have no ISO 513 letter; the database files them under
        # 'O' (other materials, as Sandvik's O groups); the material code keeps the C ('C1' ...)
        if r["iso_group"] == "C":
            r["iso_group"] = "O"
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [r for r in rows if check_cutting_row(r)]
    print(f"Found {len(rows)} cutting data rows on {len({r['page'] for r in rows})} pages; {len(bad)} fail the sanity limits")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    print("Grades:", dict(collections.Counter(r["grade"] for r in rows).most_common(12)))
    if "--dry-run" in sys.argv:
        return
    upsert_rows(get_supabase(), "cutting_data", rows, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
