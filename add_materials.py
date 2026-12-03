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
N5 / N6, Seco TS1 / TP1, ISCAR / WIDIA / Ingersoll VDI 29 / 30, Ingersoll "Plastics", Hertel "Nonmetallic
Materials", Sandvik O7.0.S.UT graphite) and no brand's material list names one. They are keyed "NM-" + the
ISO 1043 abbreviation (NM-PA6, NM-POM) or a short name (NM-CFRP, NM-GRAPHITE). High-silicon cast aluminium
(A390, Si 16-18 %) is added for ISCAR / WIDIA / Ingersoll 25 and Seco N3, keyed by UNS number.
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
    ("NM-GRAPHITE", "Graphite (electrode / EDM grade)", "graphite", ["Graphite", "EDM graphite"]),
    ("NM-EBONITE", "Hard rubber (ebonite)", "hard_rubber", ["Ebonite", "Hard rubber", "Vulcanite"]),
]
HIGH_SI_AL = [("A13900", "A390.0", "AlSi17Cu4Mg", "hypereutectic cast aluminium, Si 16-18 %"),
              ("A03900", "390.0", "AlSi17Cu4Mg", "hypereutectic cast aluminium (die casting), Si 16-18 %")]
MMC = [("MMC-A359-SIC-20P", "A359 / SiC / 20p, cast aluminium matrix composite", ["Duralcan F3S.20S", "AlSiC"]),
       ("MMC-6061-AL2O3-20P", "6061 / Al2O3 / 20p, wrought aluminium matrix composite", ["Duralcan W6A.20A"]),
       ("MMC-2124-SIC-25P", "2124 / SiC / 25p, wrought aluminium matrix composite", ["2124/SiC/25p"])]
BABBITT = [("L13910", "1", "Sn 91, Sb 4.5, Cu 4.5"), ("L13890", "2", "Sn 89, Sb 7.5, Cu 3.5"),
           ("L13840", "3", "Sn 84, Sb 8, Cu 8"), ("L13870", "11", "Sn 87, Sb 6.75, Cu 5.75")]

# brand groups by kind of material, from each brand's printed group description
_VDI = lambda code: [("ISCAR", "group", code), ("Widia", "group", code), ("Ingersoll", "group", code)]
_ALL_NM = [("Hertel", "group", "Nonmetallic Materials")]
GROUPS = {
    "thermoplastic": [("Kennametal", "group", "N5"), ("Widia", "group", "N5"), ("Seco Tools", "SMG", "TP1"),
                      ("Ingersoll", "group", "Plastics")] + _ALL_NM,
    "thermoset": [("Kennametal", "group", "N5"), ("Widia", "group", "N5"), ("Seco Tools", "SMG", "TS1"),
                  ("Ingersoll", "group", "Plastics")] + _VDI("29") + _ALL_NM,
    "fibre_composite": [("Kennametal", "group", "N5"), ("Widia", "group", "N5"), ("Seco Tools", "SMG", "TS1")]
                       + _VDI("29") + _ALL_NM,
    "carbon_composite": [("Kennametal", "group", "N6"), ("Widia", "group", "N6")] + _VDI("29") + _ALL_NM,
    "graphite": [("Kennametal", "group", "N6"), ("Widia", "group", "N6"), ("Sandvik Coromant", "MC", "O7.0.S.UT")]
                + _ALL_NM,
    "hard_rubber": [("Kennametal", "group", "N5"), ("Widia", "group", "N5")] + _VDI("30") + _ALL_NM,
    "aluminium_mmc": [("Kennametal", "group", "N7"), ("Widia", "group", "N7")],
    "tin_babbitt": [("Kennametal", "group", "N8"), ("Widia", "group", "N8")],
    "high_si_aluminium": [("Kennametal", "group", "N3"), ("Widia", "group", "N3"), ("Seco Tools", "SMG", "N3"),
                          ("Sandvik Coromant", "MC", "N1.4.C.NS")] + _VDI("25"),
}
WHY = {
    "thermoplastic": "thermoplastic: Kennametal / WIDIA N5 (nylon, plastics), Seco TP1 (thermoplastic polymers)",
    "thermoset": "thermoset: Kennametal / WIDIA N5 (phenolics, resins), Seco TS1 (thermosetting polymers), "
                 "VDI 29 (duroplastics)",
    "fibre_composite": "glass-fibre plastic: Kennametal / WIDIA N5 (fibreglass), Seco TS1, VDI 29 (fibre plastics)",
    "carbon_composite": "CFRP: Kennametal / WIDIA N6 (carbon, graphite composites, CFRP), VDI 29 (fibre plastics)",
    "graphite": "graphite: Kennametal / WIDIA N6, Sandvik O7.0.S.UT (graphite)",
    "hard_rubber": "hard rubber: Kennametal / WIDIA N5 (rubbers), VDI 30 (hard rubber)",
    "aluminium_mmc": "aluminium-based metal matrix composite: Kennametal / WIDIA N7 (MMCs)",
    "tin_babbitt": "tin-base babbitt, ASTM B23: Kennametal / WIDIA N8 (tin alloys, cast: ASTM B23 alloys 1, 2, 3, 11)",
    "high_si_aluminium": "cast aluminium, Si > 16 %: Kennametal / WIDIA N3 (high-silicon), Seco N3 (Si > 16 %), "
                         "Sandvik N1.4.C.NS (Si >= 13 %), VDI 25 (Si > 12 %)",
}
STANDARD_SOURCE = "crosswalk (brand group descriptions, materials no brand lists)"


def standard_codes(materials: List[Dict], listed) -> List[Dict]:
    """material_codes rows for the materials above, from GROUPS (skipping brands that list the material)."""
    out = []
    for m in materials:
        kind = ((m.get("names") or {}).get("standard") or {}).get("kind")
        for brand, scheme, code in GROUPS.get(kind, ()):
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
    upsert_rows(get_supabase(), "materials", rows, ["wnr"])


if __name__ == "__main__":
    main()
