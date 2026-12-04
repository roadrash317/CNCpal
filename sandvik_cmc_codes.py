"""Link materials to Sandvik's older CMC numbers through their MC codes.

Some Sandvik tables (C-2900-29 pp. 360-364, C-2900-27 pp. 352-354: CoroDrill U, trepanning, turning
starting values) print rows by CMC number (01.2, 30.21 ...) instead of MC code. The app reads those rows
through CMC links (material_codes, scheme 'CMC'), but only the ~140 materials in Sandvik's own material
list carry a CMC number, so most materials never reached them.

Each MC code is matched to the CMC number Sandvik prints beside it on rows that carry both (about 20,000
rows), checked against the two printed descriptions (01.2 "Non-hardened 0.25-0.55 % C" = P1.2.Z.AN
"C 0.25-0.55 %"). Where one large table pairs codes against their descriptions (K2.1 grey iron, low tensile,
printed beside 08.2 high tensile; P2.2 non-hardened beside 02.2 hardened), the description wins. Wrought
stainless takes only the 05.xx numbers, as the tables print it, not the 15.xx castings numbers that
Sandvik's material list also gives it.
These links are used only for rows printed with a CMC number and no MC code (tool_speeds: migration
20261224000000), so they never change which MC-coded rows a material reaches.
Materials Sandvik lists with a CMC number keep theirs. Links are estimates (inferred, method 'crosswalk'),
and only CMC numbers some table prints are linked.

Run after infer_material_codes.py and derive_parent_codes.py.
Usage: python sandvik_cmc_codes.py [--dry-run]
"""
import collections
import sys

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND = "Sandvik Coromant"
SOURCE = "MC -> CMC crosswalk (Sandvik group descriptions)"
MC_TO_CMC = {
    # unalloyed and low-alloy steel, steel castings
    "P1.1.Z.AN": ["01.1"], "P1.2.Z.AN": ["01.2"], "P1.3.Z.AN": ["01.3"], "P1.4.Z.AN": ["01.1"],
    "P1.5.C.UT": ["06.1"], "P2.1.Z.AN": ["02.1"], "P2.2.Z.AN": ["02.1"], "P2.3.Z.AN": ["02.1"],
    "P2.4.Z.AN": ["02.1"], "P2.6.C.UT": ["06.2"],
    # high-alloy steel
    "P3.0.Z.AN": ["03.11"], "P3.1.Z.AN": ["03.13"], "P3.0.C.UT": ["06.3"], "P3.2.C.AQ": ["06.33"],
    # stainless: wrought grades 05.xx (and the bare 05.1 / 05.2 of the trepanning table), castings 15.xx
    "P5.0.Z.AN": ["05.11", "05.1"], "P5.1.Z.AN": ["05.11", "05.1"], "P5.0.Z.PH": ["05.12", "05.1"],
    "P5.0.C.UT": ["15.11"], "P5.0.C.PH": ["15.12"],
    "M1.0.Z.AQ": ["05.21", "05.2"], "M1.1.Z.AQ": ["05.21", "05.2"], "M1.2.Z.AQ": ["05.21", "05.2"],
    "M1.3.Z.AQ": ["05.21", "05.2"], "M1.0.Z.PH": ["05.22", "05.2"], "M2.0.Z.AQ": ["05.23", "05.2"],
    "M3.1.Z.AQ": ["05.51"], "M3.2.Z.AQ": ["05.52"],
    "M1.0.C.UT": ["15.21"], "M1.0.C.PH": ["15.22"], "M2.0.C.AQ": ["15.23"], "M3.1.C.AQ": ["15.51"],
    "M3.2.C.AQ": ["15.52"],
    # cast irons
    "K1.1.C.NS": ["07.2"], "K2.1.C.UT": ["08.1"], "K2.2.C.UT": ["08.2"], "K2.3.C.UT": ["08.3"],
    "K3.1.C.UT": ["09.1"], "K3.2.C.UT": ["09.2"], "K3.3.C.UT": ["09.2"], "K3.4.C.UT": ["09.3"],
    "H2.0.C.UT": ["10.1"],
    # aluminium and copper alloys
    "N1.1.Z.UT": ["30.3"], "N1.2.Z.UT": ["30.11"], "N1.2.Z.AG": ["30.12"], "N1.3.C.UT": ["30.21"],
    "N1.3.C.AG": ["30.22"], "N1.4.C.NS": ["30.41"],
    "N3.1.U.UT": ["33.3"], "N3.2.C.UT": ["33.2"], "N3.3.U.UT": ["33.1"],
    # heat-resistant alloys and titanium
    "S1.0.U.AN": ["20.11"], "S1.0.U.AG": ["20.12"],
    "S2.0.Z.AN": ["20.21"], "S2.0.Z.AG": ["20.22"], "S2.0.C.UT": ["20.24"], "S2.0.C.NS": ["20.24"],
    "S3.0.Z.AN": ["20.31"], "S3.0.Z.AG": ["20.32"], "S3.0.C.NS": ["20.33"],
    "S4.1.Z.UT": ["23.1"], "S4.2.Z.AN": ["23.22"], "S4.3.Z.AN": ["23.21"],
}


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    links = fetch_all(db, "material_codes", "wnr,scheme,code,inferred,method,confidence,accuracy,narrower_codes,source",
                      brand=BRAND)
    printed = {r["cmc_no"] for r in fetch_all(db, "cutting_data", "cmc_no", brand=BRAND) if r["cmc_no"]}
    mc, cmc_listed = collections.defaultdict(list), collections.defaultdict(set)
    for r in links:
        if r["scheme"] == "MC" and not r["narrower_codes"]:
            mc[r["wnr"]].append(r)
        elif r["scheme"] == "CMC" and r["source"] != SOURCE:
            cmc_listed[r["wnr"]].add(r["code"])
    # agreement with Sandvik's own pairs: listed materials whose catalog MC code maps to a CMC number it lists
    hit = n = 0
    for w, cs in cmc_listed.items():
        for r in mc.get(w, []):
            if not r["inferred"] and r["code"] in MC_TO_CMC:
                n += 1
                hit += bool(set(MC_TO_CMC[r["code"]]) & cs)
    acc = round(hit / n, 3) if n else None
    print(f"agreement with Sandvik's own MC / CMC pairs: {hit} of {n}")
    rows, unprinted = {}, collections.Counter()
    for w, rs in mc.items():
        if cmc_listed.get(w):
            continue
        for r in sorted(rs, key=lambda r: r["inferred"]):          # a catalog MC code first
            for c in MC_TO_CMC.get(r["code"], []):
                if c not in printed:
                    unprinted[c] += 1
                    continue
                rows.setdefault((w, c), {
                    "brand": BRAND, "scheme": "CMC", "code": c, "wnr": w, "note": f"CMC {c} via MC {r['code']}",
                    "source": SOURCE, "page": None, "inferred": True, "method": "crosswalk",
                    "confidence": r["confidence"] or "medium", "accuracy": acc,
                    "evidence": {"via": r["code"], "via_inferred": r["inferred"]}})
    rows = list(rows.values())
    print(f"{len(rows)} CMC links for {len({r['wnr'] for r in rows})} materials: "
          f"{dict(sorted(collections.Counter(r['code'] for r in rows).items()))}")
    if unprinted:
        print(f"not printed by any table (skipped): {dict(unprinted)}")
    if dry:
        return
    db.table("material_codes").delete().eq("brand", BRAND).eq("scheme", "CMC").eq("source", SOURCE).execute()
    upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])


if __name__ == "__main__":
    main()
