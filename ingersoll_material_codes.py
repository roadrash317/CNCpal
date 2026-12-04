"""Link Ingersoll's material groups to materials (W.-Nr.).

Ingersoll's operating guidelines are keyed on a "Material Number", the VDI 3323 groups 1-41 that its
IMC sister brand ISCAR numbers the same way (Ingersoll's own group table, Gold-Rush catalog p. 670,
lists the same classes, conditions and hardness steps). Ingersoll prints no W.-Nr. list, so each
group takes the materials ISCAR lists for it: material_codes (brand Ingersoll, scheme 'group'),
inferred = true, method 'cross-brand', confidence 'high'; brand_material_groups named from ISCAR's.

The milling guidelines name material classes instead ("Steel / Low Carbon 1018-8620", "Stainless Steel /
400 Series 15-5 PH" ...): ingersoll_catalog.CLASSES (and CS_CLASSES, ICTC_CLASSES for the solid carbide tables). Each class is stored as a further code in the same
scheme ('group', code = the class name, e.g. 'Low carbon steel'), linked to the materials of the VDI groups
it covers (or to named W.-Nr.), method 'crosswalk', confidence 'medium'.

Run after load_iscar.py (and infer_material_codes.py, whose hand table adds a few ISCAR links), and
again whenever ISCAR's list changes. Usage: python ingersoll_material_codes.py [--dry-run]
"""
import sys

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all
from ingersoll_catalog import CLASSES, CS_CLASSES, ICTC_CLASSES
from add_materials import STANDARD_SOURCE

BRAND = "Ingersoll"
SOURCE = "VDI 3323 groups (ISCAR's group list; Ingersoll numbers them the same)"
CLASS_SOURCE = "Ingersoll Gold-Rush catalog milling guidelines (material classes)"   # incl. Chip Surfer
CLASS_BASIS = ("Ingersoll's milling guidelines name a material class with example grades; the class is "
               "matched to the VDI 3323 groups (ISCAR numbering) that hold those grades")
BASIS = ("Ingersoll's 'Material Number' is the VDI 3323 group, numbered 1-41 as ISCAR's (both IMC "
         "brands); the materials are ISCAR's list for that group")


def all_classes():
    """the milling classes, then the solid carbide ones (Chip Surfer, ICTC PrimoLine); a name in two maps the same"""
    out, keys = [], set()
    for c in CLASSES + CS_CLASSES + ICTC_CLASSES:
        if c[0] not in keys:
            keys.add(c[0])
            out.append(c)
    return out


def class_links(iscar):
    """material links for the milling-guideline classes: [(ISCAR group, wnr, inferred)] -> material_codes rows"""
    rows, seen = [], set()
    for key, _, target in all_classes():
        picks = [(w, f"VDI group {g} (ISCAR list)") for g, w, _ in iscar if g in target.get("groups", [])]
        picks += [(w, "named W.-Nr.") for w in target.get("wnrs", [])]
        for wnr, why in picks:
            if (key, wnr) in seen:
                continue
            seen.add((key, wnr))
            rows.append({"brand": BRAND, "scheme": "group", "code": key, "wnr": wnr, "note": "",
                         "source": CLASS_SOURCE, "page": None,
                         "inferred": True, "method": "crosswalk", "confidence": "medium", "accuracy": None,
                         "evidence": {"basis": CLASS_BASIS, "from": why,
                                      "groups": target.get("groups", []), "wnrs": target.get("wnrs", [])}})
    return rows


def copy_codes(db, dry: bool = False) -> int:
    iscar = fetch_all(db, "material_codes", "code,wnr,inferred", brand="ISCAR", scheme="group")
    rows = [{"brand": BRAND, "scheme": "group", "code": c["code"], "wnr": c["wnr"], "note": "",
             "source": SOURCE, "page": None, "inferred": True, "method": "cross-brand",
             "confidence": "medium" if c["inferred"] else "high", "accuracy": None,
             "evidence": {"basis": BASIS, "from": "ISCAR estimate" if c["inferred"] else "ISCAR catalog material list"}}
            for c in iscar]
    rows += class_links([(c["code"], c["wnr"], c["inferred"]) for c in iscar])
    groups = [{"brand": BRAND, "scheme": "group", "code": key, "name": f"{key} (milling guidelines class)",
               "tensile_mpa": "", "hardness_hb": "", "hardness_hrc": "", "source": CLASS_SOURCE}
              for key, _, _ in all_classes()]
    groups += [{k: g.get(k) for k in ("scheme", "code", "name", "tensile_mpa", "hardness_hb", "hardness_hrc")}
              | {"brand": BRAND, "source": SOURCE}
              for g in fetch_all(db, "brand_material_groups", "scheme,code,name,tensile_mpa,hardness_hb,hardness_hrc",
                                 brand="ISCAR")]
    print(f"{len(rows)} Ingersoll material links, {len(groups)} groups")
    if not dry:
        db.table("material_codes").delete().eq("brand", BRAND) \
            .neq("source", STANDARD_SOURCE).execute()     # add_materials.py's rows (non-metals ...) stay
        db.table("brand_material_groups").delete().eq("brand", BRAND).execute()
        upsert_rows(db, "brand_material_groups", groups, ["brand", "scheme", "code"])
        upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])
    return len(rows)


if __name__ == "__main__":
    copy_codes(get_supabase(), dry="--dry-run" in sys.argv)
