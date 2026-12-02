"""One-off: store cutting data printed per tool diameter as diameter bands (see
cncpal_common.band_point_diameters), for rows loaded before the loaders did it themselves.

Rows are rewritten per brand and application: the banded rows are inserted, then the point rows deleted.
Usage: python band_diameters.py [--dry-run] [brand ...]
"""
import sys
import time

from cncpal_common import CUTTING_DATA_KEY, band_point_diameters, get_supabase, upsert_rows

APPS = ("DRILLING", "MILLING", "REAMING", "TAPPING")


def fetch(db, brand, app):
    rows, last = [], 0
    while True:
        for attempt in range(5):
            try:
                batch = (db.table("cutting_data").select("*").eq("brand", brand).eq("application", app)
                         .gt("id", last).order("id").limit(500).execute().data)
                break
            except Exception:
                time.sleep(3 * (attempt + 1))
        else:
            raise SystemExit(f"{brand} {app}: fetch kept failing")
        rows += batch
        if len(batch) < 500:
            return rows
        last = batch[-1]["id"]


def main() -> None:
    dry = "--dry-run" in sys.argv
    brands = [a for a in sys.argv[1:] if a != "--dry-run"] or \
        ["Sandvik Coromant", "Seco Tools", "Kennametal", "ISCAR", "Widia"]
    db = get_supabase()
    for brand in brands:
        for app in APPS:
            rows = fetch(db, brand, app)
            points = [r for r in rows if r["dc_min_mm"] is not None and r["dc_min_mm"] == r["dc_max_mm"]
                      and not (r.get("modifiers") or {}).get("printed_diameter_mm")]
            before = {r["id"]: (r["dc_min_mm"], r["dc_max_mm"]) for r in points}
            band_point_diameters(points)
            changed = [r for r in points if (r["dc_min_mm"], r["dc_max_mm"]) != before[r["id"]]]
            print(f"{brand} {app}: {len(rows)} rows, {len(points)} at one diameter, {len(changed)} banded")
            if dry or not changed:
                continue
            new = [{k: v for k, v in r.items() if k not in ("id", "created_at", "updated_at")} for r in changed]
            upsert_rows(db, "cutting_data", new, CUTTING_DATA_KEY)
            ids = [r["id"] for r in changed]
            for i in range(0, len(ids), 200):
                db.table("cutting_data").delete().in_("id", ids[i:i + 200]).execute()


if __name__ == "__main__":
    main()
