"""Load WIDIA insert / grade availability (the inserts table) from the WIDIA Master Catalog 2022 (metric).

Usage: python load_widia_inserts.py catalog.pdf ["WIDIA Master Catalog 2022 (metric)"] [--dry-run]

tool_families links inserts to the cutting data (migration 20261208000000):
* milling cutting data is per cutter series and insert size ("M660 • SN1205..", "M200 RN.J1204.."),
  the insert pages per series, geometry and size ("M660 • SNKT-20 • SN1205.."): an insert gets every
  series whose words all appear in its page title;
* turning cutting data is one grade table ("Victory Turning Grades and New Geometries"), which covers
  every turning insert of its grades.
"""
import collections
import re
import sys

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from widia_inserts import BRAND, parse_widia_inserts


def _tokens(s: str) -> set:
    return {t.strip(".…").replace("™", "") for t in re.split(r"[\s•]+", s) if t.strip(".…")}


def _covers(series: str, title: str) -> bool:
    """Every word of the cutter series is in the insert page title, exactly or as the start of a word
    (M100 • RD12 -> M100 • RDMT-TX • RD1204..; M680 -> M680-16), or a two-digit size in an insert code
    (M370 • 08 -> M370 • WOEJ-MM • WO0804..)."""
    words = _tokens(title)
    for t in _tokens(series):
        series_name = re.fullmatch(r"(?:M|VSM|VXF)[\d\-]+\+?(?:HD)?", t)      # M16 must not match M1600
        if not any(w == t or (w.startswith(t + "-") if series_name else w.startswith(t))
                   or (re.fullmatch(r"\d\d", t) and re.match(rf"^[A-Z.]+{t}", w))
                   for w in words):
            return False
    return True


def link_tool_families(rows, cutting) -> None:
    families = collections.defaultdict(set)
    for c in cutting:
        if "Application Data" not in c["tool_family"]:          # solid end mills: per tool, not inserts
            families[c["application"]].add(c["tool_family"])
    for r in rows:
        if r["application"] == "MILLING":
            r["tool_families"] = sorted(t for t in families["MILLING"] if _covers(t, r["product_family"]))
        elif r["application"] == "GENERAL TURNING":
            r["tool_families"] = sorted(families["GENERAL TURNING"])
        elif r["application"] == "PARTING AND GROOVING" and "WGC" in r["product_family"]:
            # the catalog's one grooving speed table is for the WGC cut-off inserts
            r["tool_families"] = sorted(families["PARTING AND GROOVING"])
        elif r["application"] == "THREAD TURNING":
            # the threading catalog's speed chart (load_widia_threading.py) covers its TN grades
            r["tool_families"] = sorted(families["THREAD TURNING"])
        else:      # other grooving: the catalog prints no speeds for them
            r["tool_families"] = []


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if not args:
        raise SystemExit(__doc__)
    path, source = args[0], (args[1] if len(args) > 1 else "WIDIA Master Catalog 2022 (metric)")
    rows, warnings = parse_widia_inserts(path, source)
    db = get_supabase()
    link_tool_families(rows, fetch_all(db, "cutting_data", "application,tool_family", brand=BRAND))
    for w in warnings:
        print(f"⚠️ {w}")
    print(f"Found {len(rows)} insert/grade/ISO-group rows ({len({r['iso_code'] for r in rows})} inserts) "
          f"on {len({r['page'] for r in rows})} pages")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    mill = [r for r in rows if r["application"] == "MILLING"]
    print(f"Milling rows linked to a cutter series: {sum(1 for r in mill if r['tool_families'])} of {len(mill)}")
    if "--dry-run" in sys.argv:
        return
    try:
        db.table("inserts").select("tool_families").limit(1).execute()
    except Exception:      # migration 20261208000000 not applied yet
        print("⚠️ inserts.tool_families doesn't exist yet; loading without it "
              "(run python link_insert_tool_families.py once migration 20261208000000 is live)")
        rows = [{k: v for k, v in r.items() if k != "tool_families"} for r in rows]
    upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
