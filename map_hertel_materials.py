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
    # HertelNotch and turning-insert tables (hertel_tech.py): the same VDI 3323 classes, a few more rows
    "Stainless Steel, Martensitic/Austenitic": {"iscar": ["13", "14"]},
    "Aluminum Wrought Alloys, Hardened": {"iscar": ["22"]},
    "Aluminum Cast Alloys, Non-Hardened, < 12% Si": {"iscar": ["23"]},
    "Aluminum Cast Alloys, Hardened, < 12% Si": {"iscar": ["24"]},
    "Aluminum Cast Alloys, Non-Hardened, > 12% Si": {"iscar": ["25"]},
    "Copper & Copper Alloys (Bronze, Brass), Alloy Stock": {"iscar": ["26", "27"]},
    "Copper & Copper Alloys (Bronze, Brass), Brass, Red Bronze": {"iscar": ["27"], "iscar_names": (["26"], r"\bg?-?cuzn")},
    "Nonmetallic Materials, Thermosetting Plastics": {"iscar": ["29"]},
    "Nonmetallic Materials, Fiber-Reinforced Plastics": {"iscar": ["29"]},
    "Nonmetallic Materials, Hard Rubber": {"iscar": ["30"]},
    "Heat-Resistant Alloys, Annealed": {"iscar": ["31", "33"]},
    "Heat-Resistant Alloys, Hardened": {"iscar": ["32", "34"]},
    "Titanium Alloys, Pure Titanium": {"iscar": ["36"]},
    "Titanium Alloys, Alpha, Beta Alloys": {"iscar": ["37"]},
    "Tempered Steel, Hardened & Tempered": {"iscar": ["38", "39"]},
    "Chilled Castings, Cast": {"iscar": ["40"]},
    "Tempered Cast Iron, Hardened & Tempered": {"iscar": ["41"]},
    # HMD modular drills: the VDI 3323 table by tensile strength
    "Modular drill class: Non-alloyed steels, Cast steels, Free-machining steels": {"iscar": ["1", "2", "3", "4", "5"]},
    "Modular drill class: Low-alloyed steels, Cast steels (<5%), Carbon steels":
        {"iscar": ["1", "2", "3", "4", "5", "6", "7", "8", "9"]},
    "Modular drill class: Alloyed steels": {"iscar": ["6", "7", "8", "9"]},
    "Modular drill class: High-alloyed steels": {"iscar": ["10", "11"]},
    "Modular drill class: Structural steels": {"iscar": ["1", "2", "3"]},
    "Modular drill class: Tool steels": {"iscar": ["10", "11"]},
    "Modular drill class: Stainless steels, Austenitic and austenitic/ferritic": {"iscar": ["14"]},
    "Modular drill class: Grey cast iron, Pearlitic, Ferritic": {"iscar": ["15"]},
    "Modular drill class: Grey cast iron, Pearlitic": {"iscar": ["16"]},
    "Modular drill class: Cast iron nodular, Ferritic": {"iscar": ["17"]},
    "Modular drill class: Cast iron nodular, Pearlitic": {"iscar": ["18"]},
    "Modular drill class: Malleable cast iron, Ferritic": {"iscar": ["19"]},
    "Modular drill class: Malleable cast iron, Pearlitic": {"iscar": ["20"]},
    "Modular drill class: Aluminum alloys (Wrought), not heat treatable": {"iscar": ["21"]},
    "Modular drill class: Aluminum alloys (Wrought), hardened": {"iscar": ["22"]},
    "Modular drill class: Aluminum alloys (Cast), ≤12% Si, not heat treatable": {"iscar": ["23"]},
    "Modular drill class: Aluminum alloys (Cast), ≤12% Si, hardened": {"iscar": ["24"]},
    "Modular drill class: Aluminum alloys (Cast), >12% Si, not heat treatable": {"iscar": ["25"]},
    "Modular drill class: Copper alloys, Free machining(Pb>1%)": {"iscar": ["26"]},
    "Modular drill class: Copper alloys, Brass": {"iscar": ["27"]},
    "Modular drill class: Copper alloys, Electrolitic copper": {"wnr": r"^2\.00\d\d$"},
    # HID indexable drills: three broad classes
    "Steel": {"iscar": [str(g) for g in range(1, 12)]},
    "Stainless Steel": {"iscar": ["12", "13", "14"]},
    "Exotic Material": {"iscar": [str(g) for g in range(31, 38)]},
    # HSS tap list (an old US list by material name and Brinell hardness)
    "Tap list: Aluminum": {"iscar": ["21", "22", "23", "24"]},
    "Tap list: Aluminum Bronze": {"names": r"\b(?:g-?)?cual"},
    "Tap list: Bakelite": {"iscar": ["29"]},
    "Tap list: Brass": {"iscar": ["27"], "iscar_names": (["26"], r"\bg?-?cuzn")},
    "Tap list: Bronze, Common": {"names": r"\b(?:g-?)?cusn"},
    "Tap list: Bronze, Phosphor, 1/2 hard": {"names": r"\b(?:g-?)?cusn"},
    "Tap list: Bronze, Phosphor, soft": {"names": r"\b(?:g-?)?cusn"},
    "Tap list: Cast Iron, soft": {"iscar": ["15"]},
    "Tap list: Cast Iron, medium soft": {"iscar": ["15"]},
    "Tap list: Cast Iron, hard": {"iscar": ["16"]},
    "Tap list: Cast Iron, chilled": {"iscar": ["40"]},
    "Tap list: Cast Steel": {"iscar": ["2", "3"]},
    "Tap list: Celluloid": {"iscar": ["29"]},
    "Tap list: Copper": {"wnr": r"^2\.00\d\d$"},
    "Tap list: Drop Forgings (steel)": {"iscar": ["2", "6"]},
    "Tap list: Duralumin": {"iscar": ["22"]},
    "Tap list: Everdur": {"names": r"\b(?:g-?)?cusi"},
    "Tap list: Machinery Steel": {"iscar": ["1", "2"]},
    "Tap list: Manganese Steel, 7-13%": {"wnrs": ["1.3401"]},
    "Tap list: Malleable Iron": {"iscar": ["19", "20"]},
    "Tap list: Mild Steel, .20-.30C": {"iscar": ["1", "2"]},
    "Tap list: Molybdenum Steel": {"iscar": ["6", "7"]},
    "Tap list: Monel Metal": {"names": r"monel"},
    "Tap list: Nickel, Pure": {"wnr": r"^2\.406[0-8]$"},
    "Tap list: Nickel Steel, 3 1/2%": {"iscar": ["6", "7"]},
    "Tap list: Rubber, hard": {"iscar": ["30"]},
    "Tap list: Screw Stock, C.R.": {"iscar": ["1", "2"]},
    "Tap list: Spring Steel": {"iscar": ["38"]},
    "Tap list: Stainless Steel": {"iscar": ["12", "13", "14"]},
    "Tap list: Stainless Steel, C.R.": {"iscar": ["14"]},
    "Tap list: Steel, .40 to .50C": {"iscar": ["2", "3"]},
    "Tap list: Tool, S.A.E., and Forging Steel": {"iscar": ["10", "11"]},
    # magnet steels and zinc alloys have no matching class; they stay unlinked
    # solid carbide / high helix end mill list
    "End mill list: Aluminum/Aluminum Alloys": {"iscar": ["21", "22", "23", "24", "25"]},
    "End mill list: Brass/Bronze": {"iscar": ["26", "27"]},
    "End mill list: Copper/Copper Alloys": {"iscar": ["26", "27", "28"]},
    "End mill list: Iron-Cast, soft": {"iscar": ["15"]},
    "End mill list: Iron-Cast, hard": {"iscar": ["16"]},
    "End mill list: Iron-Ductile": {"iscar": ["17", "18"]},
    "End mill list: Iron-Malleable": {"iscar": ["19", "20"]},
    "End mill list: Magnesium/Magnesium Alloys": {"names": r"magnesium|\bmg ?al|\baz\d\d"},
    "End mill list: Monel/High Nickel Steel": {"names": r"monel"},
    "End mill list: Plastics": {"iscar": ["29"]},
    "End mill list: Plastic-Glass Filled": {"iscar": ["29"]},
    "End mill list: Refractory Alloys": {"iscar": ["33", "34", "35"]},
    "End mill list: Steel-Low Carbon": {"iscar": ["1"]},
    "End mill list: Steel-Medium Carbon": {"iscar": ["2", "3"]},
    "End mill list: Steel-Hardened": {"iscar": ["38", "39"]},
    "End mill list: Steel-Mold": {"iscar": ["9", "11"]},
    "End mill list: Steel-Tool": {"iscar": ["10", "11"]},
    "End mill list: Stainless Steel, soft": {"iscar": ["12", "14"]},
    "End mill list: Stainless Steel, hard": {"iscar": ["13"]},
    "End mill list: Titanium": {"iscar": ["36", "37"]},
    "End mill list: Nickel Based High-Temperature Alloys": {"iscar": ["33", "34", "35"]},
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
