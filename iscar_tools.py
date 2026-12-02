"""ISCAR drills, drill heads, reamers, boring heads, end mills and grooving / threading / milling inserts
-> the inserts table, matched to the ISCAR cutting data already loaded (load_iscar.py).

Products come from iscar_products.py (designation, diameter, grades sold, page title). Each rule below
ties a product family (by page title, designation or the page's chapter) to cutting-data tables
(cutting_data.tool_family):

* "family" tables use the tool family as the grade (SUMO-CHAM, TRI-DEEP, SCD Solid Carbide Drills): the
  product gets one row per table, grade = the table's grade;
* "grade" tables are per grade (IC908, IC830 ...): the product gets one row per grade it is sold in that
  the table lists.

tool_families holds the table names, which insert_cutting_data matches (migration 20261208000000).
Products no rule covers are left out.
"""
import re
from typing import Dict, List, Optional, Tuple

BRAND = "ISCAR"

# (application, tool_family of the cutting table, kind, test on (title, code, page application))
Rule = Tuple[str, str, str, callable]


def _t(pattern: str, flags=re.I):
    rx = re.compile(pattern, flags)
    return lambda title, code, app: bool(rx.search(title))


def _c(pattern: str):
    rx = re.compile(pattern)
    return lambda title, code, app: bool(rx.search(code))


def _app(a: str):
    return lambda title, code, app: app == a


def _all(*tests):
    return lambda title, code, app: all(t(title, code, app) for t in tests)


def _not(test):
    return lambda title, code, app: not test(title, code, app)


IQ = _all(_t(r"SUMO-CHAM"), lambda t, c, a: "IQ" in t or c.endswith("-IQ"))
SCD = _all(_c(r"^SCD "), _not(_c(r"[SI]XC\d\d")))
RULES: List[Rule] = [
    # drilling: tables named after the tool family
    ("DRILLING", "SUMO-CHAM-IQ Cutting Parameters", "family", IQ),
    ("DRILLING", "SUMO-CHAM Cutting Parameters", "family", _all(_t(r"SUMO-CHAM"), _not(IQ))),
    ("DRILLING", "Recommended Machining Conditions for TRI-DEEP Drills (12.00-32.00mm)", "family", _t(r"TRI-DEEP")),
    ("DRILLING", "TRI-DEEP Drills (7.00-9.99mm)", "family", _t(r"TRI-DEEP")),
    ("DRILLING", "SCD-SXC16 & SCD-SXC20 Solid Carbide Drills", "family", _c(r"^SCD .*[SI]XC(16|20)$")),
    ("DRILLING", "SCD-SXC30 Solid Carbide Drills", "family", _c(r"^SCD .*[SI]XC30$")),
    ("DRILLING", "SCD-SXC40 & SCD-SXC50 Solid Carbide Drills", "family", _c(r"^SCD .*[SI]XC(40|50)$")),
    ("DRILLING", "SCD Solid Carbide Drills", "family", SCD),
    ("DRILLING", "Solid Carbide Drills D=0.8-2.9mm", "family", SCD),
    ("DRILLING", "Solid Carbide Drills D=3.0-20.0mm", "family", SCD),
    ("DRILLING", "SCCD-ACP Solid Carbide Drills", "family", _c(r"^SCCD .*ACP")),
    ("DRILLING", "CHAM-DRILL Cutting Parameters", "family", _t(r"CHAM-DRILL")),
    ("DRILLING", "COMBI-CHAM Cutting Parameters", "family", _t(r"COMBI-CHAM")),
    ("DRILLING", "DR-TWIST Cutting Parameters", "family", _t(r"DR-TWIST|\bDR Drill")),
    ("DRILLING", "GD-DH (10.00-11.50mm)", "family", _t(r"GD-DH")),
    ("DRILLING", "DEEP DRILLING - BTA SYSTEM", "family", _t(r"\bBTA\b|Single Tube Drill|\bSTS\b")),
    ("DRILLING", "GD-DH (10.00-11.50)", "family", _t(r"GD-DH")),
    ("DRILLING", "ICN Inserts", "family", _c(r"^ICN ")),
    ("REAMING", "H-REAM Cutting Conditions", "family", _t(r"H-REAM")),
    ("DRILLING", "MNSNT", "family", _c(r"^MNSNT")),
    ("DRILLING", "Recommended Cutting Conditions for XCMT-MF Inserts", "grade", _c(r"^XCMT .*-MF")),
    # reaming
    ("REAMING", "BAYO T-REAM High Speed Reamer Heads", "grade", _t(r"BAYO|T-REAM|^RM-BN")),
    ("REAMING", "RM-MTR", "family", _t(r"\bMTR\b")),
    ("REAMING", "Machining Conditions for Solid Carbide Reamers", "family", _t(r"Solid Carbide Reamer")),
    # boring
    ("BORING", "BHR Rough Boring", "family", _t(r"\bBHR\b")),
    ("BORING", "ITS BORE boring heads (user guide)", "family", _t(r"ITS ?BORE")),
    # milling
    ("MILLING", "Machining Data for MULTI-MASTER Exchangeable Solid Carbide Heads", "grade",
     _all(_c(r"^MM "), _t(r"Interchangeable|Exchangeable|Heads?\b"), _not(_t(r"Shank")))),
    ("MILLING", "Table - Average Cutting Data for ECP-H7...", "family", _c(r"^ECP-H7")),
    ("MILLING", "Solid carbide endmills (cutting data by material)", "grade",
     _all(_t(r"Solid Carbide.*Endmill|Endmill.*Solid Carbide"), _not(_t(r"Thread")))),
    ("MILLING", "Solid Carbide Threading Endmills Machining Data for General-Use", "grade",
     _all(_t(r"Thread"), _t(r"Mill"), _not(_t(r"Indexable|Insert")))),
    ("MILLING", "Machining Data for Solid Carbide Threading Endmills (MTECK, MTECM, MTECBF)", "family", _c(r"^MTEC")),
    ("MILLING", "Recommended Machining Conditioning for Fast Feed Endmills FFQ4 Size 06 - Metric", "grade",
     _c(r"FFQ4.*06|^FF[ -]?\w*06")),
    ("MILLING", "Recommended Machining Conditioning for Fast Feed Endmills FFQ4 Size 09 - Metric", "grade",
     _c(r"FFQ4.*09|^FF[ -]?\w*09")),
    ("MILLING", "Average Cutting Data for FFQ4 Size 12 Fast Feed Cutters", "grade", _c(r"FFQ4.*12|^FF[ -]?\w*12")),
    ("MILLING", "Average Cutting Data for HM390 TDCR 1505... FW-P Inserts", "grade", _c(r"TDCR 1505")),
    ("MILLING", "Barrel shaped endmills", "grade", _t(r"Barrel")),
    ("MILLING", "Cutting Speed Recommendations for Indexable Milling Cutters", "grade",
     _all(_app("MILLING"), _t(r"Insert"))),
    ("MILLING", "MILLING INSERTS user guide", "grade", _all(_app("MILLING"), _t(r"Insert"))),
    ("MILLING", "PCD inserts (standard cutting conditions)", "grade", _all(_app("MILLING"), _t(r"Insert"))),
    ("MILLING", "CBN / PCD / ceramic inserts", "grade", _all(_app("MILLING"), _t(r"Insert"))),
    # grooving and parting
    ("PARTING AND GROOVING", "GROOVE-TURN user guide", "grade", _app("PARTING AND GROOVING")),
    ("PARTING AND GROOVING", "PARTING user guide", "grade", _app("PARTING AND GROOVING")),
    ("PARTING AND GROOVING", "GFQR", "grade", _t(r"GFQR")),
    ("PARTING AND GROOVING", "MIFR/MEFL 8", "grade", _c(r"^MI?[FE][RL][A-Z]* ?8\b")),
    ("PARTING AND GROOVING", "MIFR 10", "grade", _c(r"^MIFR ?10\b")),
    ("PARTING AND GROOVING", "MIFR 15", "grade", _c(r"^MIFR ?15\b")),
    ("PARTING AND GROOVING", "PICCO", "grade", _t(r"PICCO")),
    # thread turning inserts
    ("THREAD TURNING", "Machining Data for Threading", "grade",
     _all(_app("THREAD TURNING"), _t(r"Insert"), _not(_t(r"Mill")))),
    ("THREAD TURNING", "Machining Data for Indexable Threading Tools (Metric)", "grade",
     _all(_app("THREAD TURNING"), _t(r"Insert"), _not(_t(r"Mill")))),
]


def build_rows(products: List[Dict], tables: Dict[Tuple[str, str], set], source_of) -> Tuple[List[Dict], Dict]:
    """tables: (application, tool_family) -> grades in that cutting table."""
    rows, stats = [], {"matched": 0, "unmatched": 0}
    for p in products:
        hits: Dict[Tuple[str, str], set] = {}
        for app, table, kind, test in RULES:
            if (app, table) not in tables or not test(p["title"], p["code"], p["application"]):
                continue
            grades = tables[(app, table)]
            chosen = grades if kind == "family" else set(p["grades"]) & grades
            for g in chosen:
                hits.setdefault((app, g), set()).add(table)
        for (app, g), fams in hits.items():
            rows.append({"brand": BRAND, "iso_code": p["code"], "ansi_code": "", "insert_shape": "",
                         "chipbreaker": "", "corner_radius_mm": None, "grade": g, "iso_group": "",
                         "recommendation": "", "product_family": p["title"][:200], "application": app,
                         "insert_size": "", "dc_min_mm": p["dc_mm"], "dc_max_mm": p["dc_mm"],
                         "tool_families": sorted(fams), "source": source_of(p), "page": p["page"]})
        stats["matched" if hits else "unmatched"] += 1
    return rows, stats
