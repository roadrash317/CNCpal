"""Load the cross-brand material cross-reference (materials, material_codes, brand_material_groups).

Usage:
  python load_materials.py --sandvik catalog.pdf --kennametal catalog.pdf --seco catalog.pdf [--dry-run]

Any of the three can be left out. Materials are keyed by W.-Nr.; names are merged field by field,
preferring Sandvik's list, then Kennametal's, then Seco's.
"""
import argparse
import collections
import re
from typing import Dict, List

from cncpal_common import get_supabase, upsert_rows
from material_xref import parse_kennametal_xref, parse_sandvik_xref, parse_seco_xref

# our column <- (brand, that brand's field), in order of preference
FIELDS = {
    "din_en": [("sandvik", "din_en"), ("kennametal", "en"), ("kennametal", "din"), ("seco", "din"), ("seco", "en")],
    "aisi_sae": [("sandvik", "aisi_sae_astm"), ("kennametal", "aisi"), ("kennametal", "sae")],
    "uns": [("kennametal", "uns"), ("seco", "uns")],
    "jis": [("sandvik", "jis"), ("kennametal", "jis"), ("seco", "jis")],
    "bs": [("sandvik", "bs"), ("kennametal", "bs"), ("seco", "bs")],
    "ss": [("sandvik", "ss"), ("kennametal", "ss"), ("seco", "ss")],
    "afnor": [("sandvik", "afnor"), ("kennametal", "afnor"), ("seco", "afnor")],
    "uni": [("sandvik", "uni"), ("kennametal", "uni"), ("seco", "uni")],
    "une": [("sandvik", "une")],
}


def merge_materials(by_brand: Dict[str, List[Dict]]) -> List[Dict]:
    index = {b: {m["wnr"]: m for m in ms} for b, ms in by_brand.items()}
    out = []
    for wnr in sorted(set().union(*[set(i) for i in index.values()])):
        row = {"wnr": wnr, "names": {}}
        for col, prefs in FIELDS.items():
            row[col] = next((index[b][wnr][f] for b, f in prefs if b in index and wnr in index[b] and index[b][wnr].get(f)), "")
        for b, i in index.items():
            if wnr in i:
                row["names"][b] = {k: v for k, v in i[wnr].items() if k not in ("wnr", "wnr_as_printed") and v}
        words = {wnr} | {v for col in FIELDS for v in [row[col]] if v} | \
                {v for names in row["names"].values() for v in names.values()}
        squashed = {re.sub(r"[\s\-]", "", w) for w in words}
        row["search_text"] = " ".join(sorted({w.lower() for w in words | squashed}))
        out.append(row)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sandvik"), ap.add_argument("--kennametal"), ap.add_argument("--seco")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    by_brand, codes, groups = {}, [], []
    if a.sandvik:
        m, c, w = parse_sandvik_xref(a.sandvik, a.sandvik.split("/")[-1])
        by_brand["sandvik"], codes = m, codes + c
        print(f"Sandvik: {len(m)} materials, {len(c)} codes", *[f"\n  ⚠️ {x}" for x in w])
    if a.kennametal:
        m, c, g, w = parse_kennametal_xref(a.kennametal, a.kennametal.split("/")[-1])
        by_brand["kennametal"], codes, groups = m, codes + [{k: v for k, v in x.items() if k != "trade_name"} | {"note": x.get("trade_name", "")} for x in c], groups + g
        print(f"Kennametal: {len(m)} materials, {len(c)} codes, {len(g)} groups", *[f"\n  ⚠️ {x}" for x in w])
    if a.seco:
        m, c, w = parse_seco_xref(a.seco, a.seco.split("/")[-1])
        by_brand["seco"], codes = m, codes + c
        print(f"Seco: {len(m)} materials, {len(c)} codes", *[f"\n  ⚠️ {x}" for x in w])
    # every row must carry the same fields (missing ones would be sent as null)
    codes = [{"note": ""} | {k: v for k, v in c.items() if k != "trade_name"} for c in codes]
    groups = [{"name": "", "tensile_mpa": "", "hardness_hb": "", "hardness_hrc": "", "source": a.kennametal or ""} | g
              for g in groups]
    materials = merge_materials(by_brand)
    in_brands = collections.Counter(len(m["names"]) for m in materials)
    print(f"Merged: {len(materials)} materials; listed by 3 brands: {in_brands[3]}, by 2: {in_brands[2]}, by 1: {in_brands[1]}")
    if a.dry_run:
        return
    db = get_supabase()
    upsert_rows(db, "materials", materials, ["wnr"])
    upsert_rows(db, "material_codes", codes, ["brand", "scheme", "code", "wnr"])
    if groups:
        upsert_rows(db, "brand_material_groups", groups, ["brand", "scheme", "code"])


if __name__ == "__main__":
    main()
