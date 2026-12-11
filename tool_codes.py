"""Searchable tool and insert codes: one row per brand and code in the inserts table.

The inserts table has one row per code, grade and ISO group (and Sandvik's family rows), so a code can
appear dozens of times. tool_codes keeps one row per brand and code, with what a search result shows:
the application(s), product family, grades sold, diameter, and norm (lower-case letters and digits,
so "CNMG120408PM" finds "CNMG 12 04 08-PM") for search_tools / search_all to compare.

Run after loading inserts (any brand). Usage: python tool_codes.py [--dry-run] [--json out.json]
"""
import collections
import json
import re
import sys
import time

from cncpal_common import get_supabase, upsert_rows

BRANDS = ["Sandvik Coromant", "Seco Tools", "Kennametal", "ISCAR", "Widia", "Walter", "Ingersoll", "Hertel"]
APPS = ["GENERAL TURNING", "PARTING AND GROOVING", "THREAD TURNING", "MILLING", "DRILLING", "REAMING",
        "BORING", "TAPPING"]


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def fetch(db, brand, app):
    rows, last = [], 0
    while True:
        for attempt in range(5):
            try:
                b = (db.table("inserts").select("id,iso_code,grade,application,product_family,dc_min_mm,dc_max_mm,"
                                                "iso_group,recommendation")
                     .eq("brand", brand).eq("application", app).gt("id", last).order("id").limit(1000).execute().data)
                break
            except Exception:
                time.sleep(3 * (attempt + 1))
        else:
            raise SystemExit(f"{brand} {app}: fetch kept failing")
        rows += b
        if len(b) < 1000:
            return rows
        last = b[-1]["id"]


def build(db):
    agg = {}
    for brand in BRANDS:
        for app in APPS:
            for r in fetch(db, brand, app):
                code = r["iso_code"].strip()
                n = norm(code)
                if len(n) < 3:
                    continue
                a = agg.setdefault((brand, n), {"brand": brand, "code": code, "norm": n, "apps": set(),
                                                "families": collections.Counter(), "grades": set(),
                                                "dc_min_mm": None, "dc_max_mm": None})
                a["apps"].add(app)
                if r["product_family"]:
                    a["families"][r["product_family"]] += 1
                # tool-family rows (Sandvik "CoroDrill 860-GM", ISCAR "SUMO-CHAM") are links, not grades sold
                if r["grade"] and not re.search(r"\s", r["grade"]):
                    a["grades"].add(r["grade"])
                if r["dc_min_mm"] is not None:
                    a["dc_min_mm"] = r["dc_min_mm"] if a["dc_min_mm"] is None else min(a["dc_min_mm"], r["dc_min_mm"])
                    a["dc_max_mm"] = r["dc_max_mm"] if a["dc_max_mm"] is None else max(a["dc_max_mm"], r["dc_max_mm"])
    out = []
    for a in agg.values():
        out.append({"brand": a["brand"], "code": a["code"], "norm": a["norm"],
                    "applications": sorted(a["apps"]),
                    "product_family": a["families"].most_common(1)[0][0][:200] if a["families"] else "",
                    "grades": sorted(a["grades"]), "dc_min_mm": a["dc_min_mm"], "dc_max_mm": a["dc_max_mm"]})
    return out


def main() -> None:
    db = get_supabase()
    rows = build(db)
    print(f"{len(rows)} tool codes; by brand:", dict(collections.Counter(r["brand"] for r in rows)))
    if "--json" in sys.argv:
        json.dump(rows, open(sys.argv[sys.argv.index("--json") + 1], "w"))
    if "--dry-run" in sys.argv:
        return
    db.table("tool_codes").delete().neq("brand", "").execute()
    upsert_rows(db, "tool_codes", rows, ["brand", "norm"])


if __name__ == "__main__":
    main()
