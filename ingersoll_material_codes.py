"""Link Ingersoll's material groups to materials (W.-Nr.).

Ingersoll's operating guidelines are keyed on a "Material Number", the VDI 3323 groups 1-41 that its
IMC sister brand ISCAR numbers the same way (Ingersoll's own group table, Gold-Rush catalog p. 670,
lists the same classes, conditions and hardness steps). Ingersoll prints no W.-Nr. list, so each
group takes the materials ISCAR lists for it: material_codes (brand Ingersoll, scheme 'group'),
inferred = true, method 'cross-brand', confidence 'high'; brand_material_groups named from ISCAR's.

Run after load_iscar.py (and infer_material_codes.py, whose hand table adds a few ISCAR links), and
again whenever ISCAR's list changes. Usage: python ingersoll_material_codes.py [--dry-run]
"""
import sys

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND = "Ingersoll"
SOURCE = "VDI 3323 groups (ISCAR's group list; Ingersoll numbers them the same)"
BASIS = ("Ingersoll's 'Material Number' is the VDI 3323 group, numbered 1-41 as ISCAR's (both IMC "
         "brands); the materials are ISCAR's list for that group")


def copy_codes(db, dry: bool = False) -> int:
    rows = []
    for c in fetch_all(db, "material_codes", "code,wnr,inferred", brand="ISCAR", scheme="group"):
        rows.append({"brand": BRAND, "scheme": "group", "code": c["code"], "wnr": c["wnr"], "note": "",
                     "source": SOURCE, "page": None, "inferred": True, "method": "cross-brand",
                     "confidence": "medium" if c["inferred"] else "high", "accuracy": None,
                     "evidence": {"basis": BASIS, "from": "ISCAR estimate" if c["inferred"]
                                  else "ISCAR catalog material list"}})
    groups = [{k: g.get(k) for k in ("scheme", "code", "name", "tensile_mpa", "hardness_hb", "hardness_hrc")}
              | {"brand": BRAND, "source": SOURCE}
              for g in fetch_all(db, "brand_material_groups", "scheme,code,name,tensile_mpa,hardness_hb,hardness_hrc",
                                 brand="ISCAR")]
    print(f"{len(rows)} Ingersoll material links, {len(groups)} groups")
    if not dry:
        db.table("material_codes").delete().eq("brand", BRAND).execute()
        upsert_rows(db, "brand_material_groups", groups, ["brand", "scheme", "code"])
        upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])
    return len(rows)


if __name__ == "__main__":
    copy_codes(get_supabase(), dry="--dry-run" in sys.argv)
