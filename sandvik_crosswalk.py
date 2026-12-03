"""Sandvik material codes (MC) for whole material groups its own material list leaves out.

Sandvik's list names no wrought aluminium, no copper alloy, no commercially pure titanium, no iron-based
superalloy and no chilled cast iron, though its cutting-data tables print rows for all of them
(N1.2.Z.AG, N3.2.C.UT, S4.1.Z.UT, S1.0.U.AG, H2.0.C.UT ...). The cross-brand votes in
infer_material_codes.py can only pick codes Sandvik uses for listed materials of the same family, so
6061 got N1.3.C.AG (cast Al-Si) and copper alloys got nothing.

Each Sandvik code below is matched to another brand's group by the two catalogs' group descriptions:
  ISCAR's VDI 3323 groups (Materials and Grades user guide) give the condition directly
  (wrought / cast, aged or not, Si above 12 %, leaded copper, annealed or aged superalloy);
  otherwise, for aluminium and copper only, Kennametal's groups (N1 wrought Al, N2 low-Si cast Al, N3
  high-Si cast Al) and the alloy's own designation: Al99.x / 1xxx pure; 2xxx, 6xxx, 7xxx heat-treatable;
  brass (CuZn) apart from bronze and copper; Pb of 1 % or more free-cutting (a DIN name's element without
  a number, CuZn33Pb, is about 1 %). Kennametal's S1 also holds Invar-type Fe-Ni alloys, so iron-based
  superalloys come from ISCAR's groups only.
Sandvik's descriptions, as printed in its tables:
  N1.1.Z.UT commercially pure Al (> 99 %)     N1.2.Z.UT wrought, non-aging      N1.2.Z.AG wrought and aged
  N1.3.C.UT cast Al-Si 1-13 %, non-aging       N1.3.C.AG cast Al-Si, aged       N1.4.C.NS cast, Si >= 13 %
  N3.1.U.UT bronze and non-leaded copper, electrolytic copper    N3.2.C.UT brass, leaded alloys Pb < 1 %
  N3.3.U.UT free-cutting copper alloys, Pb >= 1 %
  S1.0.U.AN / AG iron-based superalloys, annealed / aged    S4.1.Z.UT commercially pure Ti
  H2.0.C.UT chilled cast iron
Used by infer_material_codes.py (method 'crosswalk'); a code from Sandvik's own list always wins.
"""
import json
import re
from typing import Dict, Optional, Set, Tuple

SOURCE = "crosswalk (Sandvik and ISCAR / Kennametal group descriptions)"

FROM_ISCAR = {
    "21": "N1.2.Z.UT", "22": "N1.2.Z.AG", "23": "N1.3.C.UT", "24": "N1.3.C.AG", "25": "N1.4.C.NS",
    "26": "N3.3.U.UT", "27": "N3.2.C.UT", "28": "N3.1.U.UT",
    "31": "S1.0.U.AN", "32": "S1.0.U.AG", "36": "S4.1.Z.UT", "40": "H2.0.C.UT",
}
ISCAR_TEXT = {
    "21": "ISCAR 21 (wrought aluminium, not hardenable)", "22": "ISCAR 22 (wrought aluminium, hardened)",
    "23": "ISCAR 23 (cast aluminium, Si <= 12 %, not hardenable)", "24": "ISCAR 24 (cast aluminium, Si <= 12 %, hardened)",
    "25": "ISCAR 25 (cast aluminium, Si > 12 %)", "26": "ISCAR 26 (copper alloys, Pb > 1 %)",
    "27": "ISCAR 27 (brass, bronze)", "28": "ISCAR 28 (copper, low-alloyed, electrolytic)",
    "31": "ISCAR 31 (iron-based heat-resistant, annealed)", "32": "ISCAR 32 (iron-based heat-resistant, aged)",
    "36": "ISCAR 36 (pure titanium)", "40": "ISCAR 40 (chilled cast iron)",
}
FAMILY_OK = {"N1": {"aluminium"}, "N3": {"copper"}, "S1": {"iron_base_heat_resistant"},
             "S4": {"titanium"}, "H2": {"white_iron"}}


def text(m: Dict) -> str:
    return " ".join([m.get("din_en") or "", m.get("aisi_sae") or "", m.get("uns") or "",
                     json.dumps(m.get("names") or {})])


def pure_al(t: str) -> bool:
    return bool(re.search(r"Al\s?99|\b99[.,][5-9]|\bE-?Al\b|\bAA?1\d{3}\b|\b1[01]\d0\b|\bA91\d{3}\b|AW-1\d{3}", t))


def heat_treatable_al(t: str) -> bool:
    return bool(re.search(r"\bAA?[267]\d{3}\b|\bA9[267]\d{3}\b|AW-[267]\d{3}|\b[267]0\d{2}\b|AlCu|AlZn|AlMgSi|AlSiMg(?!\d)", t))


def leaded_cu(t: str) -> bool:
    """Pb of 1 % or more; a DIN name's element without a number (CuZn33Pb) is about 1 %."""
    m = re.findall(r"Pb\s?(\d+(?:[.,]\d+)?)?", t)
    return any(not x or float(x.replace(",", ".")) >= 1 for x in m)


def brass(t: str) -> bool:
    return bool(re.search(r"CuZn|\bC\s?(2\d|3[0-8]|4[0-6]|8[4-7])\d{3}\b", t))


def cast_al(t: str) -> bool:
    return bool(re.search(r"\bG[DK]?-Al|\bAC-\d|EN AC|\bA0\d{4}|\bA[12]\d{4}\b|\b[2-5]\d{2}\.\d\b", t))


def sandvik_code(m: Dict, family: str, groups: Dict[str, Set[str]]) -> Optional[Tuple[str, str]]:
    """(Sandvik MC code, why) for a material, or None. groups: brand -> its catalog codes (not inferred)."""
    t = text(m)
    iscar = {FROM_ISCAR[g] for g in groups.get("ISCAR", ()) if g in FROM_ISCAR}
    iscar_g = sorted(g for g in groups.get("ISCAR", ()) if g in FROM_ISCAR)
    code = why = None
    if len(iscar) == 1:
        code, why = iscar.pop(), ISCAR_TEXT[iscar_g[0]]
    elif not iscar and groups and family == "aluminium":
        kmt = groups.get("Kennametal", set())
        wire = "SG-Al" in t and "Si" not in t           # filler wire: wrought, though Kennametal lists it in N2
        if kmt == {"N3"}:
            code, why = "N1.4.C.NS", "Kennametal N3 (high-silicon aluminium alloys)"
        elif kmt == {"N2"} and not wire:
            code, why = "N1.3.C.UT", "Kennametal N2 (low-silicon aluminium alloys)"
        elif kmt <= {"N1", "N2"} and not cast_al(t):
            code, why = ("N1.2.Z.AG", "wrought aluminium, heat-treatable alloy") if heat_treatable_al(t) \
                else ("N1.2.Z.UT", "wrought aluminium, non-aging alloy")
    elif not iscar and groups and family == "copper":
        if leaded_cu(t):
            code, why = "N3.3.U.UT", "copper alloy with Pb 1 % or more (free-cutting)"
        elif brass(t):
            code, why = "N3.2.C.UT", "brass (CuZn)"
        else:
            code, why = "N3.1.U.UT", "copper or bronze, non-leaded"
    if code is None:
        return None
    if family not in FAMILY_OK.get(code[:2], {family}):
        return None
    if code.startswith("N1.2") and pure_al(t):            # ISCAR's 21 also holds pure aluminium
        code, why = "N1.1.Z.UT", why + "; commercially pure aluminium"
    return code, why
