"""Materials no brand's cross-reference lists, keyed by standard designation (they have no W.-Nr.).

Sandvik prints rows for austempered ductile iron (K5.1.C.NS / UT, "Nodular cast iron: ADI") and for beta
titanium alloys (S4.3.Z.AG, "alpha+beta alloys in aged cond., beta alloys, annealed or aged"), and
Kennametal's K3 holds ADI, but none of the brands' material lists name such a material, so nothing reached
those rows. Neither has a Werkstoffnummer in the 0-3 range: ADI is keyed by its EN 1564 designation
(EN-GJS-1050-6), a beta alloy by "UNS " + its UNS number (UNS R56410).
Their names go under materials.names["standard"]; their brand codes come from infer_material_codes.py
(sandvik_crosswalk.py for Sandvik, the HAND table for Kennametal) like any other material's.

Sources: EN 1564:2011 (five ausferritic grades by tensile strength and elongation);
UNS R56410 Ti-10V-2Fe-3Al, R58153 Ti-15V-3Cr-3Sn-3Al (AMS 4914), R58640 Ti-3Al-8V-6Cr-4Zr-4Mo (Beta C,
ASTM grade 19), R58210 Ti-15Mo-3Nb-3Al-0.2Si (Beta 21S, ASTM grade 21).

Non-metals (plastics, fibre composites, graphite, hard rubber): every brand prints rows for them (Kennametal
N5 / N6, Seco TS1-TS3 / TP1-TP3 (plain, carbon-fibre and glass-fibre thermosets / thermoplastics, Holemaking
2026 p. 680) and the Niagara 2023 groups (plastic soft / hard, CFRP, GRP, graphite), ISCAR / WIDIA / Ingersoll VDI 29 / 30, Ingersoll "Plastics", Hertel "Nonmetallic
Materials", Sandvik O7.0.S.UT graphite) and no brand's material list names one. They are keyed "NM-" + the
ISO 1043 abbreviation (NM-PA6, NM-POM) or a short name (NM-CFRP, NM-GRAPHITE). High-silicon cast aluminium
(A390, Si 16-18 %) is added for ISCAR / WIDIA / Ingersoll 25 and Seco N3, keyed by UNS number.
Ferritic malleable iron EN-GJMB-300-6 and ASTM A47 grade 35018 (Sandvik CMC 07.1, VDI 19): no brand lists one.
Cast cobalt alloys Stellite 6 and 21 (Seco's S2 reference material) are keyed by UNS number.
Kennametal / WIDIA N7 ("MMCs (Aluminium-Based Metal Matrix Composites)") and N8 ("Tin Alloys, Cast: ASTM B23,
Alloys 1, 2, 3, 11", Kennametal Master Catalog 2018 Vol. 1 pp. 365 and 41): particle-reinforced aluminium,
keyed "MMC-" + matrix / reinforcement / volume %, and the four tin-base babbitts of ASTM B23 by UNS number
(L13910 alloy 1, L13890 no. 2, L13840 no. 3, L13870 no. 11).
Their groups come from each brand's printed group description (GROUPS below), written by
infer_material_codes.py as estimates (method 'crosswalk', source STANDARD_SOURCE).

Run before infer_material_codes.py and material_names.py.
Usage: python add_materials.py [--dry-run]
"""
import sys
from typing import Dict, List

from cncpal_common import get_supabase, upsert_rows
from load_materials import merge_materials

ADI = [("EN-GJS-800-10", 800, 10), ("EN-GJS-900-8", 900, 8), ("EN-GJS-1050-6", 1050, 6),
       ("EN-GJS-1200-3", 1200, 3), ("EN-GJS-1400-1", 1400, 1)]
BETA_TI = [("R56410", "Ti-10V-2Fe-3Al", "Ti-10-2-3"), ("R58153", "Ti-15V-3Cr-3Sn-3Al", "Ti-15-3"),
           ("R58640", "Ti-3Al-8V-6Cr-4Zr-4Mo", "Beta C"), ("R58210", "Ti-15Mo-3Nb-3Al-0.2Si", "Beta 21S")]


# key, name, kind, trade names
NONMETALS = [
    ("NM-PA6", "Polyamide PA6 (nylon 6)", "thermoplastic", ["Nylon 6", "Nylon"]),
    ("NM-PA66", "Polyamide PA66 (nylon 6/6)", "thermoplastic", ["Nylon 66", "Nylon 6/6", "Zytel"]),
    ("NM-POM", "Polyoxymethylene POM (acetal)", "thermoplastic", ["Acetal", "Delrin", "Hostaform"]),
    ("NM-PC", "Polycarbonate PC", "thermoplastic", ["Polycarbonate", "Lexan", "Makrolon"]),
    ("NM-PMMA", "Polymethyl methacrylate PMMA (acrylic)", "thermoplastic", ["Acrylic", "Plexiglas", "Perspex"]),
    ("NM-PEEK", "Polyether ether ketone PEEK", "thermoplastic", ["PEEK"]),
    ("NM-PEI", "Polyetherimide PEI", "thermoplastic", ["Ultem"]),
    ("NM-PTFE", "Polytetrafluoroethylene PTFE", "thermoplastic", ["Teflon", "PTFE"]),
    ("NM-PE-UHMW", "Ultra-high-molecular-weight polyethylene PE-UHMW", "thermoplastic", ["UHMW", "UHMWPE"]),
    ("NM-PE-HD", "High-density polyethylene PE-HD", "thermoplastic", ["HDPE"]),
    ("NM-PP", "Polypropylene PP", "thermoplastic", ["Polypropylene"]),
    ("NM-PVC", "Polyvinyl chloride PVC", "thermoplastic", ["PVC"]),
    ("NM-ABS", "Acrylonitrile butadiene styrene ABS", "thermoplastic", ["ABS"]),
    ("NM-PET", "Polyethylene terephthalate PET", "thermoplastic", ["PET", "Ertalyte"]),
    ("NM-PF", "Phenolic resin PF (Bakelite)", "thermoset", ["Bakelite", "Phenolic"]),
    ("NM-PF-CP", "Phenolic laminate, paper or cotton (Micarta, Garolite CE / LE)", "thermoset",
     ["Micarta", "Garolite", "Paxolin", "Tufnol"]),
    ("NM-EP-GF", "Glass-epoxy laminate (G-10 / FR-4)", "fibre_composite", ["G10", "G-10", "FR4", "FR-4"]),
    ("NM-GFRP", "Glass-fibre reinforced plastic GFRP", "fibre_composite", ["Fiberglass", "Fibreglass", "GRP"]),
    ("NM-CFRP", "Carbon-fibre reinforced plastic CFRP", "carbon_composite", ["Carbon fiber", "Carbon fibre", "CFRP"]),
    ("NM-CFRP-TP", "Carbon-fibre reinforced thermoplastic (PEEK / PPS matrix)", "tp_carbon_composite",
     ["CF-PEEK", "PEEK CF", "CFRTP"]),
    ("NM-GFRP-TP", "Glass-fibre reinforced thermoplastic (PPS / PEEK / PA matrix)", "tp_glass_composite",
     ["GF-PPS", "PPS GF40", "PA66 GF30", "GFRTP"]),
    ("NM-GRAPHITE", "Graphite (electrode / EDM grade)", "graphite", ["Graphite", "EDM graphite"]),
    ("NM-EBONITE", "Hard rubber (ebonite)", "hard_rubber", ["Ebonite", "Hard rubber", "Vulcanite"]),
]
HIGH_SI_AL = [("A13900", "A390.0", "AlSi17Cu4Mg", "hypereutectic cast aluminium, Si 16-18 %"),
              ("A03900", "390.0", "AlSi17Cu4Mg", "hypereutectic cast aluminium (die casting), Si 16-18 %")]
MMC = [("MMC-A359-SIC-20P", "A359 / SiC / 20p, cast aluminium matrix composite", ["Duralcan F3S.20S", "AlSiC"]),
       ("MMC-6061-AL2O3-20P", "6061 / Al2O3 / 20p, wrought aluminium matrix composite", ["Duralcan W6A.20A"]),
       ("MMC-2124-SIC-25P", "2124 / SiC / 25p, wrought aluminium matrix composite", ["2124/SiC/25p"])]
# ferritic malleable iron (Sandvik CMC 07.1 "Malleable cast iron: Ferritic (short chipping)", ISCAR / WIDIA /
# Ingersoll VDI 19, Hertel "Malleable Cast Iron, Ferritic"): only EN-GJMB-350-10 was listed by any brand
MALLEABLE_F = [("EN-GJMB-300-6", "EN-GJMB-300-6", "", "ferritic blackheart malleable iron, EN 1562: Rm 300 MPa, A 6 %"),
               ("UNS F22400", "", "F22400", "ferritic malleable iron, ASTM A47 grade 35018: Rm 365 MPa, A 18 %")]
# cast cobalt-based alloys (Seco S2 reference material: Stellite 21)
COBALT = [("R30006", "Stellite 6", "Co-28Cr-4.5W-1.2C"), ("R30021", "Stellite 21", "Co-27Cr-5.5Mo-2.8Ni-0.25C")]
BABBITT = [("L13910", "1", "Sn 91, Sb 4.5, Cu 4.5"), ("L13890", "2", "Sn 89, Sb 7.5, Cu 3.5"),
           ("L13840", "3", "Sn 84, Sb 8, Cu 8"), ("L13870", "11", "Sn 87, Sb 6.75, Cu 5.75")]

# brand groups by kind of material, from each brand's printed group description
_VDI = lambda code: [("ISCAR", "group", code), ("Widia", "group", code), ("Ingersoll", "group", code)]
_ALL_NM = [("Hertel", "group", "Nonmetallic Materials")]
_NIAGARA = lambda *codes: [("Seco Tools", "group", c) for c in codes]   # Niagara Cutter 2023 word groups
GROUPS = {
    "thermoplastic": [("Kennametal", "group", "N5"), ("Widia", "group", "N5"), ("Seco Tools", "SMG", "TP1"),
                      ("Ingersoll", "group", "Plastics")] + _ALL_NM,
    "thermoset": [("Kennametal", "group", "N5"), ("Widia", "group", "N5"), ("Seco Tools", "SMG", "TS1"),
                  ("Ingersoll", "group", "Plastics")] + _VDI("29") + _ALL_NM,
    "fibre_composite": [("Kennametal", "group", "N5"), ("Widia", "group", "N5"), ("Seco Tools", "SMG", "TS3")]
                       + _VDI("29") + _ALL_NM + _NIAGARA("GRP"),
    "carbon_composite": [("Kennametal", "group", "N6"), ("Widia", "group", "N6"), ("Kennametal", "group", "C1"),
                         ("Widia", "group", "C1"), ("Seco Tools", "SMG", "TS2")]
                        + _VDI("29") + _ALL_NM + _NIAGARA("CFRP THERMOSET"),
    "tp_carbon_composite": [("Kennametal", "group", "N6"), ("Widia", "group", "N6"), ("Kennametal", "group", "C1"),
                            ("Widia", "group", "C1"), ("Seco Tools", "SMG", "TP2")]
                           + _VDI("29") + _ALL_NM + _NIAGARA("CFRP THERMOPLAST"),
    "tp_glass_composite": [("Kennametal", "group", "N5"), ("Widia", "group", "N5"), ("Seco Tools", "SMG", "TP3")]
                          + _VDI("29") + _ALL_NM,
    "graphite": [("Kennametal", "group", "N6"), ("Widia", "group", "N6"), ("Sandvik Coromant", "MC", "O7.0.S.UT")]
                + _ALL_NM + _NIAGARA("GRAPHITE", "GR GRAPHITE"),
    "cast_cobalt": [("Kennametal", "group", "S3"), ("Widia", "group", "S3"), ("Seco Tools", "SMG", "S2"),
                    ("Sandvik Coromant", "MC", "S3.0.C.NS")] + _VDI("35"),
    "hard_rubber": [("Kennametal", "group", "N5"), ("Widia", "group", "N5")] + _VDI("30") + _ALL_NM,
    "ferritic_malleable": [("Sandvik Coromant", "MC", "K1.1.C.NS"), ("Sandvik Coromant", "CMC", "07.1"),
                           ("Kennametal", "group", "K2"), ("Widia", "group", "K2"), ("Seco Tools", "SMG", "K3"),
                           ("Hertel", "group", "Malleable Cast Iron, Ferritic")] + _VDI("19"),
    "aluminium_mmc": [("Kennametal", "group", "N7"), ("Widia", "group", "N7")],
    "tin_babbitt": [("Kennametal", "group", "N8"), ("Widia", "group", "N8")],
    "high_si_aluminium": [("Kennametal", "group", "N3"), ("Widia", "group", "N3"), ("Seco Tools", "SMG", "N3"),
                          ("Sandvik Coromant", "MC", "N1.4.C.NS")] + _VDI("25"),
}
# Niagara's plastic groups, by hardness: "plastic (soft)" (printed beside TS) and "plastic (hard)" (beside TP)
SOFT = {"NM-PA6", "NM-PA66", "NM-PTFE", "NM-PE-UHMW", "NM-PE-HD", "NM-PP"}
HARD = {"NM-POM", "NM-PC", "NM-PMMA", "NM-PEEK", "NM-PEI", "NM-PVC", "NM-ABS", "NM-PET", "NM-PF", "NM-PF-CP"}
EXTRA = {k: _NIAGARA("PLASTIC (SOFT)", "TS PLASTIC (SOFT)") for k in SOFT} | \
        {k: _NIAGARA("PLASTIC (HARD)", "TP PLASTIC (HARD)") for k in HARD}
WHY = {
    "thermoplastic": "thermoplastic: Kennametal / WIDIA N5 (nylon, plastics), Seco TP1 (thermoplastic polymers)",
    "thermoset": "thermoset: Kennametal / WIDIA N5 (phenolics, resins), Seco TS1 (thermosetting polymers), "
                 "VDI 29 (duroplastics)",
    "fibre_composite": "glass-fibre plastic: Kennametal / WIDIA N5 (fibreglass), Seco TS3 (thermosetting glass-fibre), "
                       "VDI 29 (fibre plastics)",
    "carbon_composite": "CFRP: Kennametal / WIDIA N6 (carbon, graphite composites, CFRP) and C1 (CFRP), Seco TS2 (thermosetting "
                        "carbon-fibre), VDI 29 (fibre plastics)",
    "graphite": "graphite: Kennametal / WIDIA N6, Sandvik O7.0.S.UT (graphite), Niagara graphite",
    "hard_rubber": "hard rubber: Kennametal / WIDIA N5 (rubbers), VDI 30 (hard rubber)",
    "ferritic_malleable": "ferritic malleable iron: Sandvik K1.1.C.NS / CMC 07.1 (ferritic, short chipping), VDI 19 "
                          "(malleable ferritic), Hertel malleable ferritic; Kennametal / WIDIA K2, Seco K3 as for "
                          "EN-GJMB-350-10",
    "tp_carbon_composite": "carbon-fibre thermoplastic: Kennametal / WIDIA N6 (CFRP) and C1, Seco TP2 (thermoplastic "
                           "carbon-fibre), VDI 29 (fibre plastics), Niagara CFRP thermoplast",
    "tp_glass_composite": "glass-fibre thermoplastic: Kennametal / WIDIA N5 (fibreglass), Seco TP3 (thermoplastic "
                          "glass-fibre), VDI 29 (fibre plastics)",
    "cast_cobalt": "cast cobalt-based alloy: Kennametal / WIDIA S3, Seco S2 (Co-based, Stellite 21), Sandvik S3.0.C.NS "
                   "(cobalt base, cast), VDI 35 (Ni or Co based, cast)",
    "aluminium_mmc": "aluminium-based metal matrix composite: Kennametal / WIDIA N7 (MMCs)",
    "tin_babbitt": "tin-base babbitt, ASTM B23: Kennametal / WIDIA N8 (tin alloys, cast: ASTM B23 alloys 1, 2, 3, 11)",
    "high_si_aluminium": "cast aluminium, Si > 16 %: Kennametal / WIDIA N3 (high-silicon), Seco N3 (Si > 16 %), "
                         "Sandvik N1.4.C.NS (Si >= 13 %), VDI 25 (Si > 12 %)",
}
# Kennametal / WIDIA "C" groups (CFRP Materials), Kennametal Master Catalog 2018 Vol. 2 p. 1889 and WIDIA Master
# Catalog 2022 p. 1250: no strength or hardness printed. C1 is CFRP itself (and CFRP stacked on CFRP); C2-C5 are
# CFRP stacked on a metal, so no single material belongs to them and they carry no material codes.
C_GROUPS = [("C1", "CFRP, CFRP/CFRP"), ("C2", "CFRP/Non-Ferrous"), ("C3", "CFRP/High-Temp"),
            ("C4", "CFRP/Stainless Steel"), ("C5", "CFRP/Non-Ferrous/High-Temp")]
C_GROUP_SOURCES = {"Kennametal": "Kennametal Master Catalog 2018 Vol. 2 Rotating Tools (metric), p. 1889",
                   "Widia": "WIDIA Master Catalog 2022 (metric), p. 1250"}
STANDARD_SOURCE = "crosswalk (brand group descriptions, materials no brand lists)"


def standard_codes(materials: List[Dict], listed) -> List[Dict]:
    """material_codes rows for the materials above, from GROUPS (skipping brands that list the material)."""
    out = []
    for m in materials:
        kind = ((m.get("names") or {}).get("standard") or {}).get("kind")
        for brand, scheme, code in GROUPS.get(kind, []) + EXTRA.get(m["wnr"], []):
            if (brand, m["wnr"]) in listed:
                continue
            out.append({"brand": brand, "scheme": scheme, "code": code, "wnr": m["wnr"], "note": WHY[kind],
                        "source": STANDARD_SOURCE, "page": None, "inferred": True, "method": "crosswalk",
                        "confidence": "medium", "accuracy": None, "evidence": {"basis": WHY[kind]}})
    return out


def entries() -> List[Dict]:
    out = [{"wnr": en, "en": en,
            "note": f"ADI, austempered ductile iron (EN 1564 ausferritic spheroidal graphite cast iron): "
                    f"Rm {rm} MPa, A {a} % min."} for en, rm, a in ADI]
    out += [{"wnr": f"UNS {uns}", "uns": uns, "alloy": alloy, "trade": trade,
             "note": "beta titanium alloy"} for uns, alloy, trade in BETA_TI]
    out += [{"wnr": f"UNS {uns}", "uns": uns, "alloy": f"{aa} ({alloy})", "trade": aa, "kind": "high_si_aluminium",
             "note": note} for uns, aa, alloy, note in HIGH_SI_AL]
    out += [{"wnr": key, "alloy": name, "trade": "; ".join(trade), "kind": "aluminium_mmc", "family": "aluminium_mmc",
             "note": "particle-reinforced aluminium matrix composite"} for key, name, trade in MMC]
    out += [{"wnr": key, "en": en, "uns": uns, "alloy": "" if en else "ASTM A47 grade 35018",
             "trade": "" if en else "A47 35018; Grade 35018", "kind": "ferritic_malleable", "family": "malleable_iron",
             "note": note} for key, en, uns, note in MALLEABLE_F]
    out += [{"wnr": f"UNS {uns}", "uns": uns, "alloy": f"{trade} ({chem})", "trade": trade, "kind": "cast_cobalt",
             "family": "cobalt_base", "note": "cast cobalt-chromium alloy"} for uns, trade, chem in COBALT]
    out += [{"wnr": f"UNS {uns}", "uns": uns, "alloy": f"Tin babbitt, ASTM B23 alloy {no} ({chem})",
             "trade": f"Babbitt {no}; Tin babbitt {no}; ASTM B23 alloy {no}", "kind": "tin_babbitt", "family": "tin",
             "note": "tin-base white metal bearing alloy"} for uns, no, chem in BABBITT]
    out += [{"wnr": key, "alloy": name, "trade": "; ".join(trade), "kind": kind, "family": kind,
             "note": "non-metal"} for key, name, kind, trade in NONMETALS]
    return out


def main() -> None:
    dry = "--dry-run" in sys.argv
    rows = merge_materials({"standard": entries()})
    for r in rows:
        print(r["wnr"], "|", r["din_en"], "|", r["uns"], "|", r["search_text"][:90])
    if dry:
        return
    db = get_supabase()
    upsert_rows(db, "materials", rows, ["wnr"])
    upsert_rows(db, "brand_material_groups",
                [{"brand": brand, "scheme": "group", "code": code, "name": name, "tensile_mpa": "", "hardness_hb": "",
                  "hardness_hrc": "", "source": src} for brand, src in C_GROUP_SOURCES.items() for code, name in C_GROUPS],
                ["brand", "scheme", "code"])


if __name__ == "__main__":
    main()
