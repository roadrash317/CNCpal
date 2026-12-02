"""ISCAR insert / grade availability (the inserts table), taken from insert_feed_ranges.

ISCAR's turning insert pages print, per insert, its feed and depth-of-cut range and the grades it is
sold in; load_iscar.py already stores those in insert_feed_ranges (insert_code, grades). This turns
them into inserts rows: one per insert and grade, iso_group '' and recommendation '' (the pages mark
availability only). "R/L" codes (WNGP 040302R/L-F2P) are the right- and left-hand inserts, so they
become two inserts.

ISCAR's turning cutting data is printed per grade in the catalog's user-guide tables (tool_family
"TURNING INSERTS user guide", "CBN / PCD / ceramic inserts", ...); tool_families links each insert to
the tables of its application (migration 20261208000000).

Run after load_iscar.py. Usage: python iscar_inserts.py [--dry-run]
"""
import collections
import re
import sys

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND = "ISCAR"
TABLES = {"GENERAL TURNING": ["TURNING INSERTS user guide", "CBN / PCD / ceramic inserts",
                              "PCD inserts (standard cutting conditions)"],
          "PARTING AND GROOVING": ["GROOVE-TURN user guide", "PARTING user guide"],
          "THREAD TURNING": ["Machining Data for Threading", "Machining Data for Indexable Threading Tools (Metric)"],
          "MILLING": ["MILLING INSERTS user guide", "Cutting Speed Recommendations for Indexable Milling Cutters"]}


def hands(code: str):
    """'WNGP 040302R/L-F2P' -> the R and L inserts; other codes unchanged."""
    m = re.search(r"(\d)R/L", code)
    if not m:
        return [code]
    return [code.replace("R/L", "R", 1), code.replace("R/L", "L", 1)]


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    ranges = fetch_all(db, "insert_feed_ranges", "application,insert_style,geometry,insert_code,grades,description,"
                                                 "source,page", brand=BRAND)
    rows = []
    for r in ranges:
        for code in hands(r["insert_code"]):
            radius = re.search(r"\s\d{2}[\dT]\d(\d{2})", code)
            for grade in r["grades"]:
                rows.append({"brand": BRAND, "iso_code": code, "ansi_code": "", "insert_shape": r["insert_style"],
                             "chipbreaker": r["geometry"], "grade": grade, "iso_group": "", "recommendation": "",
                             "corner_radius_mm": int(radius.group(1)) / 10 if radius else None,
                             "product_family": r["description"], "application": r["application"],
                             "insert_size": "", "dc_min_mm": None, "dc_max_mm": None,
                             "tool_families": TABLES.get(r["application"], []),
                             "source": r["source"], "page": r["page"]})
    print(f"{len(ranges)} insert feed ranges -> {len(rows)} insert/grade rows "
          f"({len({r['iso_code'] for r in rows})} inserts)")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    print("Grades:", dict(collections.Counter(r["grade"] for r in rows).most_common()))
    if dry:
        return
    try:
        db.table("inserts").select("tool_families").limit(1).execute()
    except Exception:      # migration 20261208000000 not applied yet
        print("⚠️ inserts.tool_families doesn't exist yet; loading without it "
              "(re-run after migration 20261208000000 so the inserts join the user-guide tables)")
        rows = [{k: v for k, v in r.items() if k != "tool_families"} for r in rows]
    upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
