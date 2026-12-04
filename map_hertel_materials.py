"""Link Hertel's material classes to real materials (W.-Nr.).

Hertel (MSC Industrial) prints no material codes: its drill table lists material classes with a
treatment and a Brinell hardness ("Non-Alloyed Steel, Annealed, 125 HB", "Gray Cast Iron,
Pearlitic/Martensitic, 260 HB"). Those follow the VDI 3323 classification, as ISCAR's groups 1-41
do, with the same hardness steps, so each class maps to ISCAR groups and takes the materials ISCAR
lists for them. Where Hertel names alloys (Inconel 600 / 700 series, Hastelloy, Monel) or a class
ISCAR doesn't separate (bronze, lead-free copper), the materials are matched directly.

Rows: brand Hertel, scheme 'group', code = Hertel's material description (the cutting data's
material_code), inferred = true, method 'crosswalk', so the app shows them as estimates.

Run after load_hertel.py. Usage: python map_hertel_materials.py [--dry-run]
"""
import collections
import re
import sys

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all
from add_materials import STANDARD_SOURCE

BRAND = "Hertel"
SOURCE = "Hertel class -> VDI 3323 / ISCAR group crosswalk"
# Hertel material code -> ISCAR groups (VDI 3323), or a direct material match
MAP = {
    "Non-Alloyed Steel, Annealed": {"iscar": ["1", "2", "4"]},
    "Non-Alloyed Steel, Tempered": {"iscar": ["3", "5"]},
    "Low-Alloyed Steel, Annealed": {"iscar": ["6"]},
    "Low-Alloyed Steel, Tempered": {"iscar": ["7", "8", "9"]},
    "High-Alloyed Steel, Annealed": {"iscar": ["10"]},
    "High-Alloyed Steel, Tempered": {"iscar": ["11"]},
    "Corrosion-Resistant Steel, Ferritic": {"iscar": ["12"]},
    "Corrosion-Resistant Steel, Martensitic": {"iscar": ["13"]},
    "Stainless Steel, Ferritic/Martensitic": {"iscar": ["12", "13"]},
    "Stainless Steel, Austenitic": {"iscar": ["14"]},
    "Stainless Steel, Duplex": {"iscar": ["14"]},
    "Stainless Steel, PH/400 Series": {"iscar": ["12", "13"]},
    "Gray Cast Iron, Pearlitic/Ferritic": {"iscar": ["15"]},
    "Gray Cast Iron, Pearlitic/Martensitic": {"iscar": ["16"]},
    "Nodular Cast Iron, Ferritic": {"iscar": ["17"]},
    "Nodular Cast Iron, Pearlitic": {"iscar": ["18"]},
    "Malleable Cast Iron, Ferritic": {"iscar": ["19"]},
    "Malleable Cast Iron, Pearlitic": {"iscar": ["20"]},
    "Aluminum Wrought Alloys, Non-Hardened": {"iscar": ["21", "22"]},
    # brass, and the leaded (free-cutting) brasses ISCAR files under group 26 with some bronzes
    "Copper & Copper Alloys (Bronze, Brass), Brass": {"iscar": ["27"], "iscar_names": (["26"], r"\bg?-?cuzn")},
    # tin and aluminium bronzes (CuSn, CuAl); ISCAR spreads them over groups 26 and 28
    "Copper & Copper Alloys (Bronze, Brass), Bronze": {"names": r"\b(?:g-?)?cu(?:sn|al)"},
    # unalloyed coppers (W.-Nr. 2.00xx); ISCAR's group 28 also holds bronzes
    "Copper & Copper Alloys (Bronze, Brass), Lead-Free Copper": {"wnr": r"^2\.00\d\d$"},
    "Nonmetallic Materials": {"iscar": ["29", "30"]},
    "Heat-Resistant Alloys, Inconel 600 Series": {"wnrs": ["2.4816", "2.4851", "2.4856"]},
    "Heat-Resistant Alloys, Inconel 700 Series": {"wnrs": ["2.4668", "2.4669", "2.4694"]},
    "Heat-Resistant Alloys, Hastelloy": {"names": r"hastelloy"},
    "Heat-Resistant Alloys, Monel": {"names": r"monel"},
    "Titanium Alloys, Pure Titanium Alpha, Beta Alloys": {"iscar": ["36", "37"]},
}


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    used = sorted({r["material_code"] for r in fetch_all(db, "cutting_data", "material_code", brand=BRAND)})
    iscar = collections.defaultdict(set)
    # ISCAR's catalog list, plus the few grades infer_material_codes.HAND places in ISCAR's groups
    for c in fetch_all(db, "material_codes", "code,wnr", brand="ISCAR"):
        iscar[c["code"]].add(c["wnr"])
    materials = fetch_all(db, "materials", "wnr,search_text")
    rows, missing = [], [c for c in used if c not in MAP]
    for code in used:
        rule = MAP.get(code)
        if rule is None:
            continue
        if "iscar" in rule:
            found = {w: f"ISCAR group {g}" for g in rule["iscar"] for w in iscar.get(g, ())}
            if "iscar_names" in rule:
                groups, pattern = rule["iscar_names"]
                text = {m["wnr"]: m["search_text"] for m in materials}
                found |= {w: f"ISCAR group {g}, name match" for g in groups for w in iscar.get(g, ())
                          if re.search(pattern, text.get(w, ""))}
        elif "wnrs" in rule:
            known = {m["wnr"] for m in materials}
            found = {w: "named alloy" for w in rule["wnrs"] if w in known}
        elif "wnr" in rule:
            found = {m["wnr"]: "W.-Nr. range" for m in materials if re.match(rule["wnr"], m["wnr"])}
        else:
            found = {m["wnr"]: "name match" for m in materials if re.search(rule["names"], m["search_text"])}
        for wnr, via in sorted(found.items()):
            rows.append({"brand": BRAND, "scheme": "group", "code": code, "wnr": wnr,
                         "note": f"via {via}", "source": SOURCE, "page": None,
                         "inferred": True, "method": "crosswalk", "confidence": "medium", "accuracy": None,
                         "evidence": {"via": via, "rule": rule}})
    print(f"{len(used)} Hertel material codes; {len(rows)} material links")
    for code in used:
        print(f"  {sum(1 for r in rows if r['code'] == code):4d}  {code}")
    if missing:
        print(f"⚠️ no mapping for {missing}")
    if dry:
        return
    db.table("material_codes").delete().eq("brand", BRAND).eq("method", "crosswalk") \
        .neq("source", STANDARD_SOURCE).execute()     # add_materials.py's rows (non-metals ...) stay
    upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])


if __name__ == "__main__":
    main()
