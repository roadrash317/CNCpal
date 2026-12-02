"""Link WIDIA's material groups to real materials by copying Kennametal's.

WIDIA (a Kennametal brand) uses Kennametal's material groups (same codes and names) but prints no
W.-Nr. list of its own. Every Kennametal group link is copied to WIDIA as inferred, method
'cross-brand':
* links from Kennametal's catalog list: confidence 'high';
* links Kennametal itself only has as estimates (infer_material_codes.py: 42CrMo4 / 4140 -> P3, ...):
  copied with Kennametal's confidence and the estimate's basis in `evidence`, so WIDIA covers the same
  materials Kennametal does.

* WIDIA's threading speed chart uses VDI 3323 groups (1-37) instead: those come from ISCAR's group
  links (ISCAR numbers its groups by VDI 3323, names and hardness matching), confidence 'high'. The chart
  splits groups 13 and 14 into sub-groups it doesn't describe (13.1-13.2, 14.1-14.4): a material in group
  13 or 14 is linked to each of them, confidence 'medium', so every sub-group row shows for it.

Run after infer_material_codes.py (it reads Kennametal's estimates) and before machinability.py.
load_widia.py runs it too. Usage: python widia_material_codes.py [--dry-run]
"""
import collections
import sys

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND = "Widia"
VDI_SUBGROUPS = {"13": ["13.1", "13.2"], "14": ["14.1", "14.2", "14.3", "14.4"]}
VDI_BASIS = ("WIDIA's threading speed chart is by VDI 3323 group; ISCAR's material groups follow VDI 3323 "
             "(same numbers, names and hardness)")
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
    for c in fetch_all(db, "material_codes", "code,wnr,inferred", brand="ISCAR", scheme="group"):
        if c["inferred"] or not c["code"].isdigit() or int(c["code"]) > 37:
            continue
        sub = VDI_SUBGROUPS.get(c["code"])
        for code in sub or [c["code"]]:
            rows.append({"brand": BRAND, "scheme": "group", "code": code, "wnr": c["wnr"], "note": "",
                         "source": "VDI 3323 groups (ISCAR's group list)", "page": None, "inferred": True,
                         "method": "cross-brand", "confidence": "medium" if sub else "high", "accuracy": None,
                         "evidence": {"basis": VDI_BASIS, "from": "ISCAR catalog material list (VDI 3323 group "
                                      + c["code"] + ")" + ("; WIDIA's sub-groups aren't described, so every one "
                                                           "is linked" if sub else "")}})
    print(f"{len(rows)} WIDIA material links; by origin:",
          dict(collections.Counter(r["evidence"]["from"].split(" (")[0] for r in rows)))
    if not dry:
        # replace the whole copy, so links Kennametal has since dropped or corrected don't linger
        db.table("material_codes").delete().eq("brand", BRAND).eq("method", "cross-brand").execute()
        upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])
    return len(rows)


if __name__ == "__main__":
    copy_codes(get_supabase(), dry="--dry-run" in sys.argv)
