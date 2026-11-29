"""Load Seco Tools cutting data (turning, milling, holemaking) into cutting_data.

Usage: python load_seco.py --turning turning.pdf --milling milling.pdf --holemaking holemaking.pdf [--dry-run]

Seco gives a nominal speed per SMG (Seco Material Group); material_code holds the SMG (P5), which
the material cross-reference (material_codes, scheme 'SMG') links to real materials.
"""
import argparse
import collections

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from seco_catalog import parse_seco_milling, parse_seco_turning
from seco_holemaking import parse_seco_holemaking


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--turning"), ap.add_argument("--milling"), ap.add_argument("--holemaking")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    rows, warnings = [], []
    if a.turning:
        r, w = parse_seco_turning(a.turning, a.turning.split("/")[-1])
        rows, warnings = rows + r, warnings + w
    if a.milling:
        r, w = parse_seco_milling(a.milling, a.milling.split("/")[-1])
        rows, warnings = rows + r, warnings + w
    if a.holemaking:
        r, w = parse_seco_holemaking(a.holemaking, a.holemaking.split("/")[-1])
        rows, warnings = rows + r, warnings + w
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [r for r in rows if check_cutting_row(r)]
    print(f"Found {len(rows)} rows; {len(bad)} fail the sanity limits; {len(warnings)} warnings")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    keys = [tuple(r.get(k) if r.get(k) is not None else "" for k in CUTTING_DATA_KEY) for r in rows]
    print(f"Distinct rows: {len(set(keys))}")
    if a.dry_run:
        return
    upsert_rows(get_supabase(), "cutting_data", rows, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
