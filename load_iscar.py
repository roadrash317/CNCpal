"""Load ISCAR materials and cutting data.

Usage: python load_iscar.py catalog.pdf [catalog.pdf ...] [--dry-run]

Pass the catalogs in order of preference: the same user-guide table is often printed in several
catalogs (e.g. the turning speeds in both the Turning and the Miniature Parts catalog), and a table
whose speeds another catalog already gave is kept only from the first one.

- Materials: ISCAR's material groups and its "Material Designation in Accordance with Selected
  Standards" table (read from the first catalog that has them) go to brand_material_groups and
  material_codes (brand ISCAR, scheme 'group'); their names are added to the existing materials rows
  without changing other brands' values (load_materials.merge_into_existing).
- Cutting data: iscar_catalog.parse_iscar. A catalog's default application comes from its file name
  (milling, holemaking, threading, otherwise turning); the page's chapter tab refines it.

After loading, run infer_material_codes.py and machinability.py.
"""
import collections
import re
import sys
from typing import Dict, List

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from infer_material_codes import fetch_all
from iscar_catalog import parse_iscar
from iscar_holemaking import parse_iscar_holemaking
from iscar_reaming import parse_iscar_reaming
from iscar_endmills import parse_iscar_endmills
from iscar_tapping import parse_iscar_tapping
from iscar_grooving import parse_iscar_grooving
from iscar_superhard import parse_iscar_superhard
from iscar_guides import parse_iscar_guides
from iscar_materials import BRAND, parse_iscar_groups, parse_iscar_xref
from load_materials import FIELDS, merge_into_existing


def default_application(name: str) -> str:
    n = name.upper()
    if any(k in n for k in ("MILL", "BARREL", "MULTI_MASTER", "MULTI-MASTER", "ENDMILL")):
        return "MILLING"
    if any(k in n for k in ("DRILL", "HOLE")):
        return "DRILLING"
    if "THREAD" in n or "TAPPING" in n:
        return "THREAD TURNING"
    return "GENERAL TURNING"


def main() -> None:
    dry = "--dry-run" in sys.argv
    paths = [a for a in sys.argv[1:] if a != "--dry-run"]
    if not paths:
        raise SystemExit("Usage: python load_iscar.py catalog.pdf [catalog.pdf ...] [--dry-run]")

    # materials and groups: from the first catalog that prints them
    groups, materials, codes = [], [], []
    for p in paths:
        g, gw = parse_iscar_groups(p, p.split("/")[-1])
        m, c, cw = parse_iscar_xref(p, p.split("/")[-1])
        if g and c:
            groups, materials, codes = g, m, c
            print(f"Materials from {p.split('/')[-1]}: {len(groups)} groups, {len(materials)} W.-Nr., {len(codes)} codes")
            for w in gw + cw:
                print(f"  ⚠️ {w}")
            break
    if not groups:
        raise SystemExit("No catalog has ISCAR's Material Groups and material designation tables")
    name = {g["code"]: g["name"] for g in groups}

    rows: List[Dict] = []
    seen = set()          # (grade, group, application, operation, speeds, feeds) already given by an earlier catalog
    for p in paths:
        source = p.split("/")[-1]
        r, warnings = parse_iscar(p, source, default_application(source))
        r2, w2 = parse_iscar_holemaking(p, source)          # drill tables: speed + feed per drill diameter
        r3, w3 = parse_iscar_reaming(p, source)             # reamers: H-REAM, RM-MTR, BAYO T-REAM
        r4, w4 = parse_iscar_endmills(p, source)            # solid carbide, barrel and thread mill end mills
        r5, w5 = parse_iscar_tapping(p, source)             # taps: speed per tap type
        r6, w6 = parse_iscar_grooving(p, source)            # face grooving: speed + feed per tool line
        r, warnings = r + r2 + r3 + r4 + r5 + r6, warnings + w2 + w3 + w4 + w5 + w6
        r8, w8 = parse_iscar_guides(p, source)              # boring + reamer guides: descriptions mapped to groups
        r, warnings = r + r8, warnings + w8
        if re.search(r"CBN|PCD|CERAMIC", source, re.I):      # categories mapped to groups (iscar_superhard)
            r7, w7 = parse_iscar_superhard(p, source)
            r, warnings = r + r7, warnings + w7
        for w in warnings:
            print(f"⚠️ {source}: {w}")
        kept = 0
        for row in r:
            g = row["material_code"]
            if g not in name:
                print(f"⚠️ {source} page {row['page']}: group {g} is not in the Material Groups table; row skipped")
                continue
            row["iso_group"] = name[g][0]
            row["material"] = f"{g} {name[g][2:]}"
            content = (row["grade"], g, row["application"], row["operation"], row["dc_min_mm"], row["dc_max_mm"],
                       row["vc_at_fn_min_m_min"], row["vc_at_fn_mid_m_min"], row["vc_at_fn_max_m_min"],
                       row["fn_min_mm_rev"], row["fn_mid_mm_rev"], row["fn_max_mm_rev"])
            if content in seen:
                continue
            seen.add(content)
            rows.append(row)
            kept += 1
        print(f"{source}: {len(r)} rows, {kept} not already given by an earlier catalog")
    bad = [(r, check_cutting_row(r)) for r in rows if check_cutting_row(r)]
    for r, why in bad:
        print(f"  rejected {r['source']} page {r['page']} {r['grade']} / group {r['material_code']}: {why}")
    rows = [r for r in rows if not check_cutting_row(r)]
    print(f"{len(rows)} cutting rows; by application: {dict(collections.Counter(r['application'] for r in rows))}")
    if dry:
        return

    db = get_supabase()
    stored = fetch_all(db, "materials", ",".join(["wnr"] + list(FIELDS) + ["names", "search_text"]))
    merged = merge_into_existing(stored, "iscar", materials)
    print(f"materials: {len(stored)} stored -> {len(merged)} after adding ISCAR")
    upsert_rows(db, "materials", merged, ["wnr"])
    upsert_rows(db, "brand_material_groups", groups, ["brand", "scheme", "code"])
    # replace ISCAR's catalog codes, so a corrected table doesn't leave old links behind
    db.table("material_codes").delete().eq("brand", BRAND).eq("inferred", False).execute()
    upsert_rows(db, "material_codes", codes, ["brand", "scheme", "code", "wnr"])
    # ISCAR's rows all come from this loader: replace them, so a table read differently drops its old rows
    db.table("cutting_data").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "cutting_data", rows, CUTTING_DATA_KEY)


if __name__ == "__main__":
    main()
