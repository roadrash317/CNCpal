"""Load Kennametal insert / grade availability (the inserts table) from the Master Catalog 2018 Vol. 1
(Turning Tools) and the Innovations catalogs.

Usage: python load_kennametal_inserts.py [--dry-run] FILE "source name" [FILE "source name" ...]
  e.g. python load_kennametal_inserts.py "Master Catalog 2018 Vol. 1 Turning Tools English Metric.pdf" \\
           "Kennametal Master Catalog 2018 Vol. 1 Turning Tools (metric)"

Use the source names the cutting data was loaded under (catalogs.csv lists the files). Load older
catalogs first: a newer catalog's row for the same insert, grade and ISO group replaces the older one.

Kennametal's turning cutting data is printed per grade, in grade tables headed by the catalog section
("NEGATIVE INSERTS", "K-LOCK POSITIVE INSERTS", "Grooving and Cut-Off", "Threading"); those headers are
the cutting data's tool_family. Each insert gets the tables that apply to it in tool_families
(migration 20261208000000), so insert_cutting_data joins it by grade, ISO group and table.
"""
import collections
import sys
from typing import Dict, List

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from kennametal_inserts import parse_kennametal_inserts

# grade tables (cutting_data.tool_family) that cover every turning insert of their grades
ALL_TURNING = ["Kennametal Inserts", "Kennametal Inserts • Beyond Drive", "Kennametal Inserts • Beyond",
               "KCP25C STEEL TURNING GRADE", "STEEL, CAST IRON"]
TOPSWISS_GRADES = {"K1", "K2", "K3", "KCHS25S", "KCPM25S", "KCSM25S", "KCU25S"}
BY_APPLICATION = {"PARTING AND GROOVING": ["Grooving and Cut-Off", "Grooving and Cut-Off, catalog page C91"],
                  "THREAD TURNING": ["Threading"]}


def tool_families(row: Dict) -> List[str]:
    app = row["application"]
    if app in BY_APPLICATION:
        return BY_APPLICATION[app]
    if app != "GENERAL TURNING":
        return []
    shape = row["insert_shape"]
    out = list(ALL_TURNING)
    if len(shape) == 4:
        # ISO clearance letter: N = negative (0°), anything else positive
        out.append("NEGATIVE INSERTS" if shape[1] == "N" else "K-LOCK POSITIVE INSERTS")
    if row["grade"] in TOPSWISS_GRADES:
        out.append("TopSwiss MBS INSERTS")
    return out


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if not args or len(args) % 2:
        raise SystemExit(__doc__)
    rows, warnings = [], []
    for path, source in zip(args[::2], args[1::2]):
        r, w = parse_kennametal_inserts(path, source)
        print(f"{source}: {len(r)} insert/grade/ISO-group rows ({len({x['iso_code'] for x in r})} inserts)")
        rows, warnings = rows + r, warnings + w
    for r in rows:
        r["tool_families"] = tool_families(r)
    for w in warnings:
        print(f"⚠️ {w}")
    print("By application:", dict(collections.Counter(r["application"] for r in rows)))
    print("By ISO group / recommendation:",
          dict(collections.Counter((r["iso_group"], r["recommendation"]) for r in rows)))
    if "--dry-run" in sys.argv:
        return
    # later catalogs win: upsert_rows keeps the first row per key, so put them first
    rows = rows[::-1]
    db = get_supabase()
    try:
        db.table("inserts").select("tool_families").limit(1).execute()
    except Exception:      # migration 20261208000000 not applied yet
        print("⚠️ inserts.tool_families doesn't exist yet; loading without it "
              "(run python link_insert_tool_families.py once migration 20261208000000 is live)")
        rows = [{k: v for k, v in r.items() if k != "tool_families"} for r in rows]
    upsert_rows(db, "inserts", rows, INSERTS_KEY)


if __name__ == "__main__":
    main()
