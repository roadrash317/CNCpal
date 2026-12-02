"""Kennametal solid tools and drill / milling inserts -> the inserts table.

The Master Catalog's "Index by Order Number" (kennametal_index.py) lists every item with its catalogue
number and grade. Kennametal's drilling and milling cutting data is printed per product series, and the
cutting data's tool_family names the series ("HARVI II UCDV Unequal Flute Spacing",
"GOdrill B04_CPG Series", "F2AL...AWM30E Extended Neck Long", "Drill Fix DFT Metric"). A catalogue
number belongs to a series when it matches one of the series codes in the name ("UCDV", "B04_CPG" ->
B04?...CPG, "F2AL...AWM30E" -> F2AL...AWM30E). Each match gives one row: catalogue number, its grade,
tool_families = the matching series' tables. Drill Fix inserts (DFT05..., DFR03...) also match the
cutting data's insert size (catalog_number DFT05).

Diameters are read from the catalogue number: end mills UCDV3200... -> 32.00 (hundredths after the
four-character series), drills B041A09700CPG -> 9.700 (thousandths), KSEM3050 -> 30.50.
"""
import re
from typing import Dict, Iterable, List, Optional, Tuple

BRAND = "Kennametal"
STOP = {"HARVI", "DUO-LOCK", "Metric", "Series", "Drills", "Drill", "Fix", "Flute", "Spacing", "Unequal",
        "Neck", "Long", "Short", "Ball", "Nose", "Application", "Data", "Roughing", "Finishing", "With",
        "Extended", "Regular", "GOmill", "GOdrill", "HP", "SE", "TX", "Kenna", "Universal", "KenTIP",
        "Modular", "Carbide", "Insert", "Blades", "Deep-Hole", "Deep", "Hole", "Asymmetrical", "KenCut",
        "Y-TECH", "Spot", "Non-Coolant", "Step", "III", "II", "I", "FS", "Taper", "Ballnose", "RSM",
        "Corner", "Machining", "Solid", "End", "Mills", "Lengths", "Cut", "of", "and", "x", "D", "Mill",
        "High-Performance", "Side", "Milling/Slotting", "TE", "HTS", "Extra", "Flutes", "Toroidal"}


def series_patterns(tool_family: str) -> List[re.Pattern]:
    """'GOdrill B04_CPG Series' -> [B04.*CPG]; 'F2AL...AWM30E Extended Neck Long' -> [F2AL.*AWM30E];
    'HARVI II UCDV Unequal Flute Spacing' -> [UCDV]."""
    out = []
    for tok in re.split(r"[\s,•/()]+", tool_family):
        tok = re.sub(r"_Series$", "", tok.strip("."))
        if not tok or tok in STOP or len(tok) < 3 or not re.search(r"[A-Z]", tok):
            continue
        if not re.fullmatch(r"[A-Z0-9_.\-]+", tok) or tok.isdigit():
            continue
        if not re.search(r"\d", tok) and len(tok) < 4:
            continue
        m = re.fullmatch(r"([A-Z]\d{2,3})([A-Z]{2,4})", tok)          # B343HPG -> B343...HPG
        pieces = [m.group(1), m.group(2)] if m else [p for p in re.split(r"_|\.{2,}", tok) if p]
        # "WL-WM-WX", "F4AJ-F5AJ": alternatives
        parts = ["(?:" + "|".join(re.escape(a) for a in p.split("-")) + ")" if re.fullmatch(r"[A-Z0-9]+(-[A-Z0-9]+)+", p)
                 else re.escape(p) for p in pieces]
        out.append(re.compile("^" + ".*".join(parts)))
    return out


def endmill_diameter(code: str, series: str) -> Optional[float]:
    m = re.match(rf"^{re.escape(series)}(\d{{4}})[A-Z]", code)
    return int(m.group(1)) / 100 if m else None


def build_rows(index: List[Dict], families: Dict[Tuple[str, str], set], source: str) -> Tuple[List[Dict], Dict]:
    """families: (application, tool_family) -> grades of that cutting table (DRILLING / MILLING)."""
    pats = {k: series_patterns(k[1]) for k in families}
    rows, stats = [], {"matched": 0, "unmatched": 0}
    for e in index:
        code, grade = e["code"], e["grade"]
        if not grade:
            continue
        hits, apps, dia = set(), set(), None
        for (app, fam), ps in pats.items():
            if grade not in families[(app, fam)]:
                continue
            for p in ps:
                if p.match(code):
                    hits.add(fam)
                    apps.add(app)
                    m4 = re.match(r"^[A-Z0-9]{4}(\d{4})[A-Z]", code)
                    dia = dia or (int(m4.group(1)) / 100 if m4 and app == "MILLING" else None)
                    md = re.match(r"^B\d{3}[A-Z](\d{5})", code) or re.match(r"^(?:KSEM|KTIP)(\d{4})", code)
                    if md and app == "DRILLING":
                        dia = dia or int(md.group(1)) / (1000 if code.startswith("B") else 100)
        m = re.match(r"^(DF[TR]\d\d)", code)
        if m:
            for (app, fam) in families:
                if fam.startswith(("Drill Fix", "HTS")) and grade in families[(app, fam)]:
                    hits.add(fam)
                    apps.add(app)
            hits.add(m.group(1))
        if not apps:
            stats["unmatched"] += 1
            continue
        stats["matched"] += 1
        for app in apps:
            rows.append({"brand": BRAND, "iso_code": code, "ansi_code": "", "insert_shape": "", "chipbreaker": "",
                         "corner_radius_mm": None, "grade": grade, "iso_group": "", "recommendation": "",
                         "product_family": "", "application": app, "insert_size": "",
                         "dc_min_mm": dia, "dc_max_mm": dia, "tool_families": sorted(hits),
                         "source": source, "page": e["page"]})
    return rows, stats
