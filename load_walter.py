"""Load Walter cutting data, machining groups and the material list.

Usage: python load_walter.py "WALTER General Catalog.pdf" technical-compendium-holemaking-2024-en.pdf
                             catalog_performline_en_low.pdf [--dry-run]

Walter keys every table on its "machining groups" (P1-P15, M1-M3, K1-K7, N1-N10, S1-S10, H1-H4, O1-O6) and prints
a material comparison table that places about 200 materials (W.-Nr.) into them.

* General Catalogue 2017 (walter-tools.com, "General Catalogue"): turning (A 2), Walter Cut grooving and parting
  off (A 3), thread turning (A 4), tapping / thread forming (B 7), solid carbide / HSS / PCD milling (C 2, with the
  fz feed tables A-M) and indexable milling (C 5). Its hole-making tables are superseded by the compendium.
* Technical Compendium Holemaking 2024: solid carbide and HSS drills, NC spot / centre drills, countersinks and
  reamers (vc and a feed rating number VRR; the feed comes from the VRR chart that follows each table, one row per
  chart diameter in the tool's range), Xtra·tec indexable drills (vc at three feeds per grade) and precision
  boring / boring (vc per grade by overhang L/D, or at three feeds).
* Perform line catalogue 2021: the Perform tools (drills, HSS drills, taps, solid carbide end mills).
* material_codes (brand Walter, scheme 'group'): the material comparison table, method 'catalog'.
  brand_material_groups: each group's description, Brinell hardness and tensile strength from the table rows.

This loader replaces all Walter rows on each run. Then run machinability.py.
"""
import collections
import re
import sys

import pymupdf

from cncpal_common import CUTTING_DATA_KEY, check_cutting_row, get_supabase, upsert_rows
from walter_catalog import BRAND, GROUP_RE, Spread, fz_tables, material_table, spreads, title, vrr_charts
import walter_sections as S

GENERAL = "WALTER General Catalog.pdf"
COMPENDIUM = "technical-compendium-holemaking-2024-en.pdf"
PERFORM = "catalog_performline_en_low.pdf"

# grades whose counterboring / boring data the 2024 compendium prints; its values win over the 2017 catalogue's
COMPENDIUM_BORING_GRADES = {"WSM10S", "WSM20S", "WSM30S", "WKK10S", "WKK20S", "WMP20S"}

# hand-checked misprints: (page, group, grade) -> {column: (printed, corrected)}. B 623 P1 / WSM30 prints 220 / 20
# at f 0.1 / 0.2: the trailing 0 of 200 is missing (vc falls 220 -> 200 like the WSM10 / WSM20 neighbours)
MISPRINTS = {(1137, "P1", "WSM30"): {"vc_at_fn_max_m_min": (20.0, 200.0)}}

LD = re.compile(r"^\d+ × D ?c$")
AE = re.compile(r"^1/\d+$")


def chart_after(doc, page_index: int):
    """The VRR feed chart printed after a hole-making table (the next chart page)."""
    for i in range(page_index + 1, min(len(doc), page_index + 30)):
        t = doc[i].get_text()
        if re.search(r"VRR\s*:\s*Feed", t):
            return vrr_charts(doc, i), i
    return [], None


def general_rows(doc, source):
    rows = []
    tables = fz_tables(doc, 1966, 1990)
    for sp in spreads(doc):
        p = sp.left_index + 1
        t, sub = title(sp)
        if t.startswith("Cutting data for turning inserts"):
            rows += S.turning(sp, source)
        elif t.startswith("Cutting data for Walter Cut"):
            rows += S.walter_cut(sp, source)
        elif t.startswith("Cutting data for thread turning"):
            rows += S.thread_turning(sp, source)
        elif t.startswith("Cutting data for counterboring"):
            for r in S.turning(sp, source, allow_star=True):
                if r["grade"] in COMPENDIUM_BORING_GRADES:
                    continue
                for col, (printed, fixed) in MISPRINTS.get((r["page"], r["material_code"], r["grade"]), {}).items():
                    if r[col] == printed:
                        r[col] = fixed
                        r["modifiers"]["misprint"] = {"column": col, "printed": printed, "corrected": fixed}
                # B 625 prints HW (uncoated carbide) over WK1 only; the other grades are HC
                r.update(application="BORING", tool_family="Counterboring (indexable inserts)",
                         modifiers=dict(r["modifiers"], grade_type="HW" if r["grade"] == "WK1" else "HC",
                                        speed_note="starting value for vc at the feeds printed"))
                rows.append(r)
        elif t.startswith("Cutting data for thread milling"):
            rows += S.thread_milling(sp, source)
        elif t.startswith("Tapping and thread forming"):
            rows += S.tapping(sp, source)
        elif re.match(r"Cutting data for (solid carbide|HSS|end milling)", t) and 1900 < p < 1970:
            rows += S.solid_milling(sp, source, tables)
        elif re.match(r"Cutting data for (roughing|semi-finishing)", t):
            op = sub.strip() or "milling"
            stage = "roughing" if "roughing" in t else "semi-finishing and finishing"
            rows += S.grade_grid(sp, source, AE, "MILLING", f"Indexable milling – {op}",
                                 lambda st, op=op, stage=stage: f"{op}, {stage}; ae/Dc {st.replace('|', ' – ')}",
                                 feed_type="fz",
                                 extra=lambda st: {"feed_note": "fz from the cutter's product page (insert geometry)"})
    return rows


def compendium_rows(doc, source):
    rows = []
    prev = ("", "")
    for sp in spreads(doc):
        p = sp.left_index + 1
        t, sub = title(sp)
        if sub.startswith("("):
            t, sub = prev[0], prev[1] if prev[1] and not prev[1].startswith("(") else ""
        else:
            prev = (t, sub)
        if "precision boring" in t:
            fam = "Precision boring – " + ("boring bars" if "bars" in t else "cartridges")
            rows += S.grade_grid(sp, source, LD, "BORING", fam,
                                 lambda st: f"overhang L/D {st.replace(' ', '').replace('Dc', ' × Dc').replace('×', '', 1).strip()}")
        elif t.startswith("Cutting data for boring"):
            for r in S.turning(sp, source):
                r.update(application="BORING", tool_family="Boring (indexable inserts)",
                         modifiers=dict(r["modifiers"], speed_note="vc at the feeds printed for this grade"))
                rows.append(r)
        elif re.match(r"Cutting data for (D4120|D3120|B321)", t):
            fam = {"D4120": "Xtra·tec XT D4120", "D3120": "Xtra·tec XT D3120", "B321": "B321x Stardrill"}[
                re.search(r"(D4120|D3120|B321)", t).group(1)]
            for r in S.turning(sp, source):
                r.update(application="DRILLING", tool_family=fam, catalog_number=fam.split()[-1])
                rows.append(r)
        elif t.startswith("Cutting data for"):
            charts, cp = chart_after(doc, sp.left_index)
            app = "REAMING" if "reaming tools" in t and "drilling" not in t else "DRILLING"
            rows += S.holemaking(sp, source, charts, app, family_hint=sub or re.sub(r"^Cutting data for\s*", "", t))
    return rows


def perform_rows(doc, source):
    rows = []
    tables = fz_tables(doc, 69, 72)
    for sp in spreads(doc):
        t, sub = title(sp)
        if "drilling and reaming" in t:
            charts, _ = chart_after(doc, sp.left_index)
            rows += S.holemaking(sp, source, charts, "DRILLING", family_hint=sub)
        elif "tapping" in t.lower():
            rows += S.tapping(sp, source)
        else:
            rows += S.solid_milling(sp, source, tables)
    return rows


# Walter's machining groups (General Catalogue 2017, A 468 / any cutting-data table): name, Brinell HB, Rm N/mm², HRC
GROUPS = {
    "P1": ("Non-alloyed steel, C ≤ 0.25 %, annealed", "125", "430", ""),
    "P2": ("Non-alloyed steel, C > 0.25 to ≤ 0.55 %, annealed", "190", "640", ""),
    "P3": ("Non-alloyed steel, C > 0.25 to ≤ 0.55 %, heat-treated", "210", "710", ""),
    "P4": ("Non-alloyed steel, C > 0.55 %, annealed", "190", "640", ""),
    "P5": ("Non-alloyed steel, C > 0.55 %, heat-treated", "300", "1010", ""),
    "P6": ("Free cutting steel (short-chipping), annealed", "220", "750", ""),
    "P7": ("Low-alloyed steel, annealed", "175", "590", ""),
    "P8": ("Low-alloyed steel, heat-treated", "285", "960", ""),
    "P9": ("Low-alloyed steel, heat-treated", "380", "1280", ""),
    "P10": ("Low-alloyed steel, heat-treated", "430", "1480", ""),
    "P11": ("High-alloyed steel and high-alloyed tool steel, annealed", "200", "680", ""),
    "P12": ("High-alloyed steel and high-alloyed tool steel, hardened and tempered", "300", "1010", ""),
    "P13": ("High-alloyed steel and high-alloyed tool steel, hardened and tempered", "380", "1280", ""),
    "P14": ("Stainless steel, ferritic / martensitic, annealed", "200", "680", ""),
    "P15": ("Stainless steel, martensitic, heat-treated", "330", "1110", ""),
    "M1": ("Stainless steel, austenitic, quench hardened", "200", "680", ""),
    "M2": ("Stainless steel, austenitic, precipitation hardened (PH)", "300", "1010", ""),
    "M3": ("Stainless steel, austenitic / ferritic, duplex", "230", "780", ""),
    "K1": ("Malleable cast iron, ferritic", "200", "400", ""),
    "K2": ("Malleable cast iron, pearlitic", "260", "700", ""),
    "K3": ("Grey cast iron, low tensile strength", "180", "200", ""),
    "K4": ("Grey cast iron, high tensile strength / austenitic", "245", "350", ""),
    "K5": ("Cast iron with spheroidal graphite, ferritic", "155", "400", ""),
    "K6": ("Cast iron with spheroidal graphite, pearlitic", "265", "700", ""),
    "K7": ("GGV (CGI)", "230", "400", ""),
    "N1": ("Wrought aluminium alloys, not hardenable", "30", "", ""),
    "N2": ("Wrought aluminium alloys, hardenable, hardened", "100", "340", ""),
    "N3": ("Cast aluminium alloys, ≤ 12 % Si, not hardenable", "75", "260", ""),
    "N4": ("Cast aluminium alloys, ≤ 12 % Si, hardenable, hardened", "90", "310", ""),
    "N5": ("Cast aluminium alloys, > 12 % Si, not hardenable", "130", "450", ""),
    "N6": ("Magnesium-based alloys", "70", "250", ""),
    "N7": ("Copper and copper alloys: non-alloyed, electrolytic copper", "100", "340", ""),
    "N8": ("Copper and copper alloys: brass, bronze, red brass", "90", "310", ""),
    "N9": ("Copper and copper alloys: Cu-alloys, short-chipping", "110", "380", ""),
    "N10": ("Copper and copper alloys: high-tensile, Ampco", "300", "1010", ""),
    "S1": ("Heat-resistant alloys, Fe-based, annealed", "200", "680", ""),
    "S2": ("Heat-resistant alloys, Fe-based, hardened", "280", "940", ""),
    "S3": ("Heat-resistant alloys, Ni or Co base, annealed", "250", "840", ""),
    "S4": ("Heat-resistant alloys, Ni or Co base, hardened", "350", "1180", ""),
    "S5": ("Heat-resistant alloys, Ni or Co base, cast", "320", "1080", ""),
    "S6": ("Pure titanium", "200", "680", ""),
    "S7": ("Titanium alloys, α and β alloys, hardened", "375", "1260", ""),
    "S8": ("Titanium alloys, β alloys", "410", "1400", ""),
    "S9": ("Tungsten alloys", "300", "1010", ""),
    "S10": ("Molybdenum alloys", "300", "1010", ""),
    "H1": ("Hardened steel, hardened and tempered", "", "", "50"),
    "H2": ("Hardened steel, hardened and tempered", "", "", "55"),
    "H3": ("Hardened steel, hardened and tempered", "", "", "60"),
    "H4": ("Hardened cast iron, hardened and tempered", "", "", "55"),
    "O1": ("Thermoplastics without abrasive fillers", "", "", ""),
    "O2": ("Thermosetting plastics without abrasive fillers", "", "", ""),
    "O3": ("Plastic, glass-fibre reinforced (GFRP)", "", "", ""),
    "O4": ("Plastic, carbon-fibre reinforced (CFRP)", "", "", ""),
    "O5": ("Plastic, aramid-fibre reinforced (AFRP)", "", "", ""),
    "O6": ("Graphite (technical), 80 Shore", "", "", ""),
}


def groups_rows(source):
    return [{"brand": BRAND, "scheme": "group", "code": c, "name": n, "tensile_mpa": rm, "hardness_hb": hb,
             "hardness_hrc": hrc, "source": source} for c, (n, hb, rm, hrc) in GROUPS.items()]


def codes_rows(doc, source, known):
    out, seen = [], set()
    for m in material_table(doc, 483, 505):
        for g in m["groups"]:
            if (g, m["wnr"]) in seen or m["wnr"] not in known:
                continue
            seen.add((g, m["wnr"]))
            note = "hardened condition" if len(m["groups"]) > 1 and g.startswith("H") else ""
            out.append({"brand": BRAND, "scheme": "group", "code": g, "wnr": m["wnr"], "note": note,
                        "source": source, "page": m["page"], "inferred": False, "method": "catalog",
                        "confidence": "high", "accuracy": None,
                        "evidence": {"basis": "Walter material comparison table", "names": m["names"],
                                     "groups": m["groups"]}})
    return out


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 3:
        raise SystemExit(__doc__)
    dry = "--dry-run" in sys.argv
    gen, comp, perf = (pymupdf.open(a) for a in args)
    rows = general_rows(gen, "Walter General Catalogue 2017")
    rows += compendium_rows(comp, "Walter Technical Compendium Holemaking 2024")
    rows += perform_rows(perf, "Walter Perform line catalogue 2021")
    rows = [r for r in rows if GROUP_RE.match(r["material_code"])]
    for r in rows:
        r["material"] = GROUPS[r["material_code"]][0]
    bad = [(r, check_cutting_row(r)) for r in rows if check_cutting_row(r)]
    for r, why in bad:
        print(f"  rejected {r['source'][7:20]} p{r['page']} {r['grade']} {r['catalog_number']} / {r['material_code']}: {why}")
    rows = [r for r in rows if not check_cutting_row(r)]
    # the same key twice (a tool printed in two tables): keep the first
    seen, uniq = set(), []
    for r in rows:
        k = tuple(r.get(c) for c in CUTTING_DATA_KEY)
        if k not in seen:
            seen.add(k)
            uniq.append(r)
    print(f"{len(uniq)} cutting rows ({len(rows) - len(uniq)} duplicate keys dropped); by application:",
          dict(collections.Counter(r["application"] for r in uniq)))
    print("  by source:", dict(collections.Counter(r["source"] for r in uniq)))
    db = get_supabase()
    from infer_material_codes import fetch_all
    known = {m["wnr"] for m in fetch_all(db, "materials", "wnr")}
    groups = groups_rows("Walter General Catalogue 2017")
    codes = codes_rows(gen, "Walter General Catalogue 2017", known)
    assert len(groups) == 55
    print(f"{len(groups)} machining groups; {len(codes)} material links for "
          f"{len({c['wnr'] for c in codes})} materials")
    if dry:
        return uniq, groups, codes
    db.table("cutting_data").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "cutting_data", uniq, CUTTING_DATA_KEY)
    db.table("material_codes").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "material_codes", codes, ["brand", "scheme", "code", "wnr"])
    db.table("brand_material_groups").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "brand_material_groups", groups, ["brand", "scheme", "code"])


if __name__ == "__main__":
    main()
