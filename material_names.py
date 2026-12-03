"""Clean, searchable material names: one row per name a material is known by.

The materials table keeps each brand's cross-reference (materials.names: Sandvik, Seco, ISCAR,
Kennametal) plus one value per standard column. Some of those are mis-split (a Kennametal table read
across column boundaries puts "17 12 2 KD Z" in the EN column of 316L), so names are taken per
standard only when they look like that standard's designations, and Sandvik / Seco / ISCAR are preferred
over Kennametal and the merged columns.

Outputs (build_rows):
* material_names: (wnr, name, norm, kind, source) for every valid name, plus common trade names
  (TRADE_NAMES: Inconel 718, Hastelloy C-276, 17-4 PH, Ti-6Al-4V ...) for materials in the table;
  norm = lower case, letters and digits only, the form search_materials compares.
* material_display: (wnr, aisi, en, uns, jis) the cleanest name per standard, for showing results.

Usage: python material_names.py [--dry-run] [--json out.json]
"""
import collections
import json
import re
import sys
from typing import Dict, List, Optional, Tuple

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

SOURCE_ORDER = ["sandvik", "seco", "iscar", "column", "kennametal"]
KEYS = {  # standard -> keys used in materials.names and the materials column
    "aisi": (("aisi_sae_astm", "aisi"), "aisi_sae"),
    "en": (("din_en", "en", "din"), "din_en"),
    "uns": (("uns",), "uns"),
    "jis": (("jis",), "jis"),
}
OTHER_KEYS = ("bs", "ss", "afnor", "uni", "une", "en_uk", "gost", "gb")
VALID = {
    "aisi": re.compile(r"^(?:\d{2}L\d{2}|[A-Z]{0,2}\d{1,5}(?:[- ]?\d{1,2})?\s?[A-Z]{0,3}\d?|[A-Z]\d{1,2}|\d{2}-\d{1,2}\s?PH)$"),
    "en": re.compile(r"^(?:EN[- ]?(?:AW|AC|GJ[LSMV]?)[- ][A-Za-z0-9.\-]+|[A-Z][A-Za-z]*\d[A-Za-z0-9.\-/]*(?:\s?[A-Z]{1,2})?|"
                     r"[A-Z]{1,2}\d{2,3}[A-Z]?|GG[G]?-?\d{2,3}|[A-Z][a-z]?[A-Z][A-Za-z0-9.\-]*|"
                     r"\d{1,3}[A-Z][a-z]?(?:[A-Z][a-z]?)*\d[A-Za-z0-9.\-]*)$"),     # 42CrMo4, 100Cr6, 11SMnPb30
    "uns": re.compile(r"^[A-Z]\d{5}$"),
    "jis": re.compile(r"^[A-Z]{1,5}\s?\d{1,4}[A-Z]{0,3}(?:\s?\([A-Z]\))?$"),
}
PREFIXES = re.compile(r"^(?:aisi|sae|astm|ss|sus|type|grade|gr|w\.?-?nr\.?|werkstoff|din|en|uns|jis|alloy)\s*", re.I)

# Common trade names -> W.-Nr. (only added for materials in the table)
TRADE_NAMES = {
    "Inconel 600": "2.4816", "Inconel 601": "2.4851", "Inconel 625": "2.4856", "Inconel 718": "2.4668",
    "Inconel X-750": "2.4669", "Incoloy 800": "1.4876", "Incoloy 800H": "1.4958", "Incoloy 800HT": "1.4959",
    "Incoloy 825": "2.4858", "Hastelloy C-276": "2.4819", "Hastelloy C-22": "2.4602", "Hastelloy X": "2.4665",
    "Hastelloy B-2": "2.4617", "Hastelloy C-4": "2.4610", "Monel 400": "2.4360", "Monel K-500": "2.4375",
    "Waspaloy": "2.4654", "Nimonic 75": "2.4951", "Nimonic 80A": "2.4952", "Nimonic 90": "2.4632",
    "Nimonic 263": "2.4650", "Alloy 718": "2.4668", "Alloy 625": "2.4856", "Alloy 600": "2.4816",
    "Ti-6Al-4V": "3.7165", "Ti 6Al4V": "3.7165", "Titanium grade 5": "3.7165", "Titanium grade 2": "3.7035",
    "Titanium grade 1": "3.7025", "Titanium grade 4": "3.7065",
    "17-4 PH": "1.4542", "15-5 PH": "1.4545", "Duplex 2205": "1.4462", "Super duplex 2507": "1.4410",
    "Invar 36": "1.3912", "Nitronic 50": "1.3964",
    "Stainless 303": "1.4305", "Stainless 304": "1.4301", "Stainless 304L": "1.4307", "Stainless 316": "1.4401",
    "Stainless 316L": "1.4404", "Stainless 316Ti": "1.4571", "Stainless 321": "1.4541", "Stainless 410": "1.4006",
    "Stainless 420": "1.4021", "Stainless 430": "1.4016", "Stainless 440C": "1.4125",
    "Tool steel D2": "1.2379", "Tool steel H13": "1.2344", "Tool steel O1": "1.2510", "Tool steel A2": "1.2363",
    "Tool steel P20": "1.2311", "Tool steel M2": "1.3343", "Tool steel S7": "1.2357",
    "Bearing steel 52100": "1.3505", "Aluminium 6061": "3.3211", "Aluminium 7075": "3.4365",
    "Aluminium 2024": "3.1355", "Aluminium 6082": "3.2315", "Aluminium 5083": "3.3547", "Aluminium 6063": "3.3206",
    "Gray iron GG25": "0.6025", "Ductile iron GGG40": "0.7040", "Ductile iron 65-45-12": "0.7040",
    "Brass CW614N": "2.0401", "Free-machining brass C36000": "2.0401",
    "ADI 800-10": "EN-GJS-800-10", "ADI 900-8": "EN-GJS-900-8", "ADI 1050-6": "EN-GJS-1050-6",
    "ADI 1200-3": "EN-GJS-1200-3", "ADI 1400-1": "EN-GJS-1400-1",
    "Ti-10V-2Fe-3Al": "UNS R56410", "Ti-10-2-3": "UNS R56410", "Ti-15V-3Cr-3Sn-3Al": "UNS R58153",
    "Ti-15-3": "UNS R58153", "Ti-15-3-3-3": "UNS R58153", "Beta C": "UNS R58640", "Ti-3Al-8V-6Cr-4Zr-4Mo": "UNS R58640",
    "Beta 21S": "UNS R58210", "Ti-15Mo-3Nb-3Al-0.2Si": "UNS R58210",
}


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _candidates(m: Dict, std: str) -> List[Tuple[str, str]]:
    keys, column = KEYS[std]
    out = []
    names = m.get("names") or {}
    for src in SOURCE_ORDER:
        if src == "column":
            vals = [m.get(column) or ""]
        else:
            d = names.get(src) or {}
            vals = [d.get(k) or "" for k in keys]
        for v in vals:
            for part in str(v).split(";"):
                part = " ".join(part.split())
                if part and part not in ("-", "—") and VALID[std].match(part):
                    out.append((part, src))
    return out


NO_AISI = {"nickel_base", "cobalt_base", "titanium", "iron_base_heat_resistant"}


def best_of(cands: List[Tuple[str, str]]) -> Optional[str]:
    if not cands:
        return None
    votes = collections.Counter(norm(c) for c, _ in cands)
    # most sources agree, then the preferred source's spelling
    top = max(votes.values())
    for c, src in cands:
        if votes[norm(c)] == top:
            return c
    return cands[0][0]


def build_rows(materials: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    names, display = {}, []
    known = {m["wnr"] for m in materials}

    def add(wnr, name, kind, source):
        n = norm(name)
        if len(n) >= 2:
            names.setdefault((wnr, n, kind), {"wnr": wnr, "name": name, "norm": n, "kind": kind, "source": source})

    for m in materials:
        w = m["wnr"]
        if re.fullmatch(r"[0-3]\.\d{4}", w):
            add(w, w, "wnr", "w.-nr.")
        elif w.startswith(("UNS ", "NM-", "MMC-")):                     # beta Ti: the app looks a material up by its key
            add(w, w, "key", "key")
        d = {"wnr": w}
        for std in KEYS:
            cands = _candidates(m, std)
            if std == "aisi" and m.get("family") in NO_AISI:
                # nickel / cobalt / titanium alloys have no AISI number; the 4-digit values there are AMS specs
                cands = [(c, src) for c, src in cands if not re.fullmatch(r"\d{4}[A-Z]?", c)]
            d[std] = best_of(cands)
            for c, src in cands:
                add(w, c, std, src)
        display.append(d)
        std = (m.get("names") or {}).get("standard") or {}
        for part in [std.get("alloy") or ""] + str(std.get("trade") or "").split(";"):
            if part.strip():                       # non-metals and A390: their own names and trade names
                add(w, part.strip(), "trade name", "standard")
        for src, dd in (m.get("names") or {}).items():
            if src == "kennametal":
                continue          # mis-split cells; only standard-valid names above
            for k in OTHER_KEYS:
                for part in str(dd.get(k) or "").split(";"):
                    part = " ".join(part.split())
                    if part and part not in ("-", "—"):
                        add(w, part, k, src)
    for name, w in TRADE_NAMES.items():
        if w in known:
            add(w, name, "trade name", "common trade name")
            short = PREFIXES.sub("", re.sub(r"^(?:Stainless|Tool steel|Bearing steel|Aluminium|Titanium|"
                                            r"Gray iron|Ductile iron|Brass|Free-machining brass)\s+", "", name))
            if short != name:
                add(w, short, "trade name", "common trade name")
    return list(names.values()), display


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    materials = fetch_all(db, "materials", "wnr,din_en,aisi_sae,uns,jis,family,names")
    rows, display = build_rows(materials)
    print(f"{len(materials)} materials -> {len(rows)} names; by kind:",
          dict(collections.Counter(r["kind"] for r in rows).most_common()))
    if "--json" in sys.argv:
        out = sys.argv[sys.argv.index("--json") + 1]
        json.dump({"names": rows, "display": display}, open(out, "w"))
        print(f"wrote {out}")
    if dry:
        return
    db.table("material_names").delete().neq("wnr", "").execute()
    upsert_rows(db, "material_names", rows, ["wnr", "norm", "kind"])
    upsert_rows(db, "material_display", display, ["wnr"])


if __name__ == "__main__":
    main()
