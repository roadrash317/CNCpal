"""Link Seco's older numeric material groups (SMG 1-22) to real materials.

The Niagara Cutter (a Seco company) catalog's cutting data uses the old groups ("SMG1" ... "SMG22",
sub-groups such as "SMG7a"). Seco's current catalogs use P1, M2 ... and those are already linked to
materials (material_codes, scheme 'SMG': catalog-listed and inferred). Seco prints no conversion
table, so the old -> new crosswalk below is read from the two classification charts (description,
representative material, hardness): the Niagara 2023 chart for the old groups and the Seco 2026
"Workpiece materials - Classification" annex for the new ones. An old group covers every material
of the new groups it maps to.

Rows are stored for brand Seco Tools, scheme 'group' (scheme 'SMG' holds the current codes, which
the inference layer works on), inferred = true, method 'crosswalk', so they show as estimates.
The groups' descriptions go to brand_material_groups.

Run after infer_material_codes.py (it uses inferred current codes too) and before machinability.py.
Usage: python map_old_smg.py [--dry-run]
"""
import collections
import sys

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND = "Seco Tools"
SOURCE = "old-SMG crosswalk (Niagara 2023 chart vs Seco 2026 SMG)"
# old group: (current SMG codes, description from the Niagara chart)
OLD_TO_NEW = {
    1: (["P2"], "1010, very soft carbon steels, purely ferritic steels (< 135 HB)"),
    2: (["P1"], "1140, free-cutting steels (120-210 HB)"),
    3: (["P3", "P4"], "1045, structural / ordinary carbon steels, C < 0.5 % (135-165 HB)"),
    4: (["P4", "P5", "P6", "P11"], "4140, high-carbon steels, medium hard steels for toughening, low-alloy "
                                   "steels, ferritic and martensitic stainless (165-210 HB)"),
    5: (["P5", "P7", "P8", "P11"], "4340, harder steels for toughening, normal tool steels, martensitic "
                                   "stainless (210-270 HB)"),
    6: (["P8", "P11", "P12"], "D2, difficult tool steels, high-alloy steels with high hardness, martensitic "
                              "stainless (270-360 HB)"),
    7: (["H3", "H5", "H7", "H8", "H11", "H12"], "A128 Grade A, hardened steels (> 360 HB, 42-56 HRc and up); "
                                               "sub-groups 7a, 7b ... by hardness"),
    8: (["M1", "M2"], "304, easy- and free-cutting stainless steels"),
    9: (["M3"], "316, austenitic and duplex stainless steels, moderately difficult"),
    10: (["M4"], "310, austenitic and duplex stainless steels, difficult"),
    11: (["M5"], "330, austenitic and duplex stainless steels, very difficult"),
    12: (["K1"], "60-40-18, grey and low-alloy cast irons"),
    13: (["K2", "K3", "K4"], "A536 80-55-06, malleable and nodular cast irons"),
    14: (["K4", "K6", "K7"], "A536 100-70-03, moderately difficult malleable / nodular, high-alloy cast irons"),
    15: (["K4", "K5"], "A536 120-90-02, difficult malleable and nodular cast irons"),
    16: (["N1"], "A380, aluminium alloys, low Si"),
    17: (["N2", "N3"], "B390.0, aluminium alloys, high Si"),
    18: (["N11"], "CA937, copper alloys"),
    19: (["S1"], "Discalloy, Fe-based superalloys"),
    20: (["S2"], "Stellite 21, Co-based superalloys"),
    21: (["S3"], "Inconel 718, Ni-based superalloys"),
    22: (["S11", "S12", "S13"], "titanium alloys"),
}


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    current = fetch_all(db, "material_codes", "scheme,code,wnr,inferred", brand=BRAND)
    by_code = collections.defaultdict(dict)        # new SMG -> {wnr: inferred}
    for c in current:
        if c["scheme"] == "SMG":
            by_code[c["code"]][c["wnr"]] = by_code[c["code"]].get(c["wnr"], True) and c["inferred"]
    # codes the cutting data uses, including sub-groups such as SMG7a
    used = sorted({r["material_code"] for r in fetch_all(db, "cutting_data", "material_code", brand=BRAND)
                   if r["material_code"].startswith("SMG")})
    rows, groups, missing = [], [], []
    for code in used:
        n = int("".join(ch for ch in code[3:] if ch.isdigit()))
        if n not in OLD_TO_NEW:
            missing.append(code)
            continue
        new_codes, desc = OLD_TO_NEW[n]
        groups.append({"brand": BRAND, "scheme": "group", "code": code, "name": f"old SMG {code[3:]}: {desc}",
                       "source": "Niagara Cutter Solid Milling Catalog 2023"})
        seen = {}
        for nc in new_codes:
            for wnr, inferred in by_code.get(nc, {}).items():
                if wnr not in seen or not inferred:
                    seen[wnr] = (nc, inferred)
        for wnr, (nc, via_inferred) in seen.items():
            rows.append({"brand": BRAND, "scheme": "group", "code": code, "wnr": wnr,
                         "note": f"old SMG {code[3:]} via current SMG {nc}", "source": SOURCE, "page": None,
                         "inferred": True, "method": "crosswalk", "confidence": "medium",
                         "accuracy": None, "evidence": {"via": nc, "via_inferred": via_inferred,
                                                        "current_codes": new_codes}})
    print(f"{len(used)} old codes in the cutting data; {len(rows)} material links; "
          f"per code: {dict(collections.Counter(r['code'] for r in rows))}")
    if missing:
        print(f"⚠️ no crosswalk for {missing}")
    if dry:
        return
    db.table("material_codes").delete().eq("brand", BRAND).eq("scheme", "group").eq("method", "crosswalk") \
        .like("code", "SMG%").execute()      # Niagara's word groups (GRAPHITE ...) come from add_materials.py
    upsert_rows(db, "brand_material_groups", groups, ["brand", "scheme", "code"])
    upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])


if __name__ == "__main__":
    main()
