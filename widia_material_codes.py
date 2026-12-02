"""Link WIDIA's material groups to real materials by copying Kennametal's.

WIDIA (a Kennametal brand) uses Kennametal's material groups (same codes and names) but prints no
W.-Nr. list of its own. Every Kennametal group link is copied to WIDIA as inferred, method
'cross-brand':
* links from Kennametal's catalog list: confidence 'high';
* links Kennametal itself only has as estimates (infer_material_codes.py: 42CrMo4 / 4140 -> P3, ...):
  copied with Kennametal's confidence and the estimate's basis in `evidence`, so WIDIA covers the same
  materials Kennametal does.

Run after infer_material_codes.py (it reads Kennametal's estimates) and before machinability.py.
load_widia.py runs it too. Usage: python widia_material_codes.py [--dry-run]
"""
import collections
import sys

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND = "Widia"
BASIS = ("WIDIA (a Kennametal brand) uses Kennametal's material groups; the group names on the WIDIA Master "
         "Catalog material page match Kennametal's word for word")


def copy_codes(db, source: str = "Kennametal material groups (WIDIA uses the same)", dry: bool = False) -> int:
    kmt = fetch_all(db, "material_codes", "code,wnr,inferred,method,confidence", brand="Kennametal", scheme="group")
    rows = []
    for c in kmt:
        est = bool(c["inferred"])
        rows.append({"brand": BRAND, "scheme": "group", "code": c["code"], "wnr": c["wnr"], "note": "",
                     "source": source, "page": None, "inferred": True, "method": "cross-brand",
                     "confidence": (c["confidence"] or "medium") if est else "high", "accuracy": None,
                     "evidence": {"basis": BASIS,
                                  "from": f"Kennametal estimate ({c['method']})" if est
                                  else "Kennametal catalog material list"}})
    print(f"{len(rows)} WIDIA material links; by origin:",
          dict(collections.Counter(r["evidence"]["from"] for r in rows)))
    if not dry:
        # replace the whole copy, so links Kennametal has since dropped or corrected don't linger
        db.table("material_codes").delete().eq("brand", BRAND).eq("method", "cross-brand").execute()
        upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])
    return len(rows)


if __name__ == "__main__":
    copy_codes(get_supabase(), dry="--dry-run" in sys.argv)
