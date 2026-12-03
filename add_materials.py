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


def entries() -> List[Dict]:
    out = [{"wnr": en, "en": en,
            "note": f"ADI, austempered ductile iron (EN 1564 ausferritic spheroidal graphite cast iron): "
                    f"Rm {rm} MPa, A {a} % min."} for en, rm, a in ADI]
    out += [{"wnr": f"UNS {uns}", "uns": uns, "alloy": alloy, "trade": trade,
             "note": "beta titanium alloy"} for uns, alloy, trade in BETA_TI]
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
