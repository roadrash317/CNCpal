"""Load WIDIA's thread-turning speeds (threading catalog speed chart) and link its threading inserts.

Usage: python load_widia_threading.py threading-catalog.pdf ["Catalog name"] [--dry-run]

* cutting_data: widia_threading.parse_widia_threading (TN6010 / TN6025 per VDI 3323 group, m/min).
* brand_material_groups: WIDIA's VDI groups, named from ISCAR's (the same VDI 3323 numbers); the
  sub-groups 13.1-13.2 / 14.1-14.4 take their group's name with the note that the catalog doesn't
  describe them.
* material_codes: widia_material_codes.copy_codes (Kennametal groups + VDI groups from ISCAR).
* inserts: WIDIA's threading inserts get this chart's tool family, so tool lookups find the speeds.
"""
import collections
import sys

from cncpal_common import CUTTING_DATA_KEY, INSERTS_KEY, check_cutting_row, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from widia_material_codes import VDI_SUBGROUPS, copy_codes
from widia_threading import BRAND, FAMILY, parse_widia_threading


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if not args:
        raise SystemExit(__doc__)
    path = args[0]
    source = args[1] if len(args) > 1 else "WIDIA Threading catalog E1-E91 (inch, 2010)"
    rows, warnings = parse_widia_threading(path, source)
    for w in warnings:
        print(f"⚠️ {w}")
    bad = [r for r in rows if check_cutting_row(r)]
    print(f"{len(rows)} threading speed rows; {len(bad)} fail the sanity limits;",
          dict(collections.Counter(r["grade"] for r in rows)))
    if bad or not rows:
        raise SystemExit("nothing loaded")
    if "--dry-run" in sys.argv:
        return
    db = get_supabase()
    iscar = {g["code"]: g for g in fetch_all(db, "brand_material_groups",
                                              "code,name,tensile_mpa,hardness_hb,hardness_hrc,source",
                                              brand="ISCAR", scheme="group")}
    groups, names = [], {}
    for code in sorted({r["material_code"] for r in rows}, key=float):
        base = iscar.get(code.split(".")[0])
        if not base:
            continue
        name = base["name"] + (" (WIDIA sub-group; not described in the catalog)" if "." in code else "")
        names[code] = name
        groups.append(base | {"brand": BRAND, "scheme": "group", "code": code, "name": name,
                              "source": "VDI 3323 group names (ISCAR's group list)"})
    for r in rows:
        r["material"] = f"VDI {r['material_code']} " + names.get(r["material_code"], "")
    upsert_rows(db, "cutting_data", rows, CUTTING_DATA_KEY)
    upsert_rows(db, "brand_material_groups", groups, ["brand", "scheme", "code"])
    copy_codes(db)
    ins = [{k: v for k, v in r.items() if k not in ("id", "created_at", "updated_at")} | {"tool_families": [FAMILY]}
           for r in fetch_all(db, "inserts", "*", brand=BRAND, application="THREAD TURNING")]
    upsert_rows(db, "inserts", ins, INSERTS_KEY)
    print(f"linked {len(ins)} WIDIA threading insert rows to '{FAMILY}'")


if __name__ == "__main__":
    main()
