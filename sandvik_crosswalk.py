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
Materials keyed by designation (add_materials.py): austempered ductile iron -> K5.1.C.UT (Sandvik's
"Nodular cast iron: ADI"; derive_parent_codes.py adds K5.1.C.NS), beta titanium -> S4.3.Z.AN
(annealed, 330 HB; derive_parent_codes.py adds S4.3.Z.AG where a table prints no AN row), cobalt-based alloys
-> S3.0.C.NS when cast (G-, Stellite), else S3.0.Z.AN.
Castings and compacted graphite iron (no other brand's group splits them) come from the material's own
names: a cast designation printed first (GX5CrNi19-10, G-X 6 CrNi 18 9; Kennametal's shifted cells put
back together) decoded for C, Cr, Ni, Mo, Nb / Ti and Cu (cast_code); EN-GJV / GGV names by tensile
strength (cgi_code). derive_parent_codes.py adds each cast code's wrought group for the tables that print
no cast row.
Used by infer_material_codes.py (method 'crosswalk'); a code from Sandvik's own list always wins.
"""
import json
import re
from typing import Dict, Optional, Set, Tuple

from material_family import decode_en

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
STAINLESS = {"stainless_austenitic", "stainless_ferritic_martensitic", "stainless_duplex"}
FAMILY_OK = {"S3": {"cobalt_base"}, "N1": {"aluminium"}, "N3": {"copper"}, "S1": {"iron_base_heat_resistant"},
             "S4": {"titanium"}, "H2": {"white_iron"}, "K4": {"cgi_iron"}, "K5": {"nodular_iron"},
             "M1": STAINLESS, "M2": STAINLESS, "M3": STAINLESS, "P5": STAINLESS | {"iron_base_heat_resistant"},
             "P3": STAINLESS | {"high_alloy", "iron_base_heat_resistant"}}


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


def cast_name(m: Dict) -> Optional[str]:
    """The material's cast designation (GX5CrNiMo19-11-2, G-X 6 CrNi 18 9), if a brand prints one first.

    Only a brand's first name counts: ISCAR lists GX12Cr13 after X12Cr13 for wrought 410. Kennametal's
    columns are shifted (1.4404's UNS cell reads "S31603 GX 3 CrNiMo"), so a Kennametal cell counts
    only when it holds nothing but the cast name, often without its numbers ("- GX 2 CrNiMoN" for
    GX2CrNiMoN25-6-3, the numbers in the next cell)."""
    names = m.get("names") or {}
    first = [m.get("din_en") or ""] + [str(names.get(b, {}).get(k) or "") for b in ("sandvik", "seco", "iscar")
                                         for k in ("din_en", "en", "din")]
    for c in (x.split(";")[0].strip() for x in first):
        if re.match(r"G-?\s?X\s?\d", c):
            return c
    return kennametal_cast_name(names.get("kennametal") or {})


def kennametal_cast_name(k: Dict) -> Optional[str]:
    """Kennametal's cross-reference cells are shifted: GX5CrNiCu16-4 reads en "CrNiCu 16-4 GX", uns "- GX 5";
    GX2CrNiMoN25-6-3 reads en "25-6-3 GX 2", din "- GX 2 CrNiMoN". A cell that starts with GX marks the
    casting (one with GX inside, such as 1.4404's "S31603 GX 3 CrNiMo", doesn't); the carbon, elements and
    numbers are put back together from it and the en / din / uni cells."""
    vals = [str(k.get(f) or "").strip() for f in ("en", "din", "uni", "uns", "aisi", "afnor")]
    gx = [re.sub(r"^-\s*", "", v) for v in vals if re.match(r"^(?:-\s*)?G-?\s?X(?:\s?\d|\s|$)", v)]
    if not gx:
        return None
    c = el = nums = None
    for g in gx:
        m = re.match(r"G-?\s?X\s?(\d{1,3})?\s?((?:[A-Z][a-z]?)*)\s?((?:\d{1,2}[\s-]?)*)$", g)
        if m:
            c, el = c or m[1], el or m[2]
            nums = nums or (re.findall(r"\d{1,2}", m[3]) if m[3].strip() else None)
    for v in vals[:3]:
        if not v or v.startswith("-"):
            continue
        m = re.match(r"^(?:(\d{1,3})\s)?((?:[A-Z][a-z]?){1,6})\s(\d{1,2}(?:[\s-]\d{1,2})*)\b", v)
        if m and not re.match(r"^G-?\s?X", v):
            c, el = c or m[1], el or m[2]
            nums = nums or re.findall(r"\d{1,2}", m[3])
            continue
        m = re.match(r"^(\d{1,2}(?:[\s-]\d{1,2})+)\b", v)       # "25-6-3 GX 2", "24 6 2 3"
        if m:
            nums = nums or re.split(r"[\s-]", m[1])
    if not (c and el):
        return None
    if nums and len(nums) > len([e for e in re.findall(r"[A-Z][a-z]?", el) if e != "N"]):
        nums = None                       # a split number ("17 1 3 4" for 17-13-4): keep the elements only
    return f"GX{c}{el}{'-'.join(nums or [])}"


def cast_code(m: Dict, family: str) -> Optional[Tuple[str, str]]:
    """Sandvik's cast stainless and high-alloy cast steel groups, by the cast name's chemistry:
    M1.0.C.UT austenitic castings   M1.3.C.AQ Ti / Nb-stabilized, cast   M2.0.C.AQ super-austenitic (Ni >= 20 %), cast
    M3.1.C.AQ / M3.2.C.AQ cast duplex, C >= / < 0.05 %   P5.0.C.UT / PH cast ferritic / martensitic, non-hardened / PH
    P3.0.C.UT high-alloy castings (alloying elements > 5 %)."""
    if family not in STAINLESS | {"high_alloy", "iron_base_heat_resistant"}:
        return None
    name = cast_name(m)
    if not name:
        return None
    r = decode_en(name)
    if not r or not r.get("cast") or not r.get("cr"):
        # no numbers to decode: the material's own family; C from the name, Ni >= 20 % if Ni comes first
        m2 = re.match(r"G-?\s?X\s?(\d{1,3})\s?([A-Z][A-Za-z]*)", name)
        if not m2 or family not in STAINLESS:
            return None
        r = {"family": family, "carbon": int(m2[1]) / 100, "ni": 25.0 if m2[2].startswith("Ni") else 0.0, "cast": True}
    elems = set(re.findall(r"[A-Z][a-z]?", re.sub(r"^G-?\s?X\s?\d+", "", name)))
    kind, why = r["family"], f"cast ({name})"
    if kind == "stainless_austenitic" and family in STAINLESS:
        if r["ni"] >= 20:
            return "M2.0.C.AQ", why + ", super-austenitic, Ni 20 % or more"
        if elems & {"Ti", "Nb"}:
            return "M1.3.C.AQ", why + ", austenitic, Ti / Nb-stabilized"
        return "M1.0.C.UT", why + ", austenitic"
    if kind == "stainless_duplex" and family in STAINLESS:
        return ("M3.2.C.AQ", why + ", duplex, C < 0.05 %") if r["carbon"] < 0.05 \
            else ("M3.1.C.AQ", why + ", duplex, C 0.05 % or more")
    if kind == "stainless_ferritic_martensitic" and family in STAINLESS | {"iron_base_heat_resistant"}:
        if "Cu" in elems and r["ni"] >= 3:                  # GX5CrNiCu16-4, 17-4 PH castings
            return "P5.0.C.PH", why + ", precipitation-hardening ferritic / martensitic"
        return "P5.0.C.UT", why + ", ferritic / martensitic"
    if kind == "high_alloy" and family in STAINLESS | {"high_alloy", "iron_base_heat_resistant"}:
        return "P3.0.C.UT", why + ", high-alloy steel casting"
    return None


def cgi_code(m: Dict) -> Optional[Tuple[str, str]]:
    """K4.1.C.UT compacted graphite iron (160 HB); K4.2.C.UT high tensile strength, pearlite > 90 % (230 HB).
    EN-GJV-300 is mostly ferritic; GJV-400 and up are pearlitic."""
    t = text(m)
    rm = [int(x) for x in re.findall(r"GJV-?(\d{3})", t)] + [int(x) * 10 for x in re.findall(r"GGV-?(\d{2})\b", t)]
    if not rm:
        return "K4.1.C.UT", "compacted graphite iron"
    return ("K4.2.C.UT", f"compacted graphite iron, Rm {max(rm)} MPa (pearlitic)") if max(rm) >= 400 \
        else ("K4.1.C.UT", f"compacted graphite iron, Rm {max(rm)} MPa")


def sandvik_code(m: Dict, family: str, groups: Dict[str, Set[str]]) -> Optional[Tuple[str, str]]:
    """(Sandvik MC code, why) for a material, or None. groups: brand -> its catalog codes (not inferred)."""
    t = text(m)
    std = json.dumps((m.get("names") or {}).get("standard") or {})   # add_materials.py (Kennametal prints "(Beta)" for Ti-6Al-4V)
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
    elif not iscar and family == "nodular_iron" and re.search(r"\bADI\b|austempered|ausferritic", std, re.I):
        code, why = "K5.1.C.UT", "austempered ductile iron (ADI)"
    elif not iscar and family == "titanium" and re.search(r"\bbeta\b", std, re.I):
        code, why = "S4.3.Z.AN", "beta titanium alloy, annealed (Sandvik S4.3, 330 HB; S4.3.Z.AG where a table prints no AN row)"
    elif not iscar and family == "cobalt_base":
        code, why = ("S3.0.C.NS", "cast cobalt-based alloy (Sandvik: cobalt base, cast or cast and aged)") \
            if re.search(r"\bG-|Stellite|\bcast\b", t, re.I) \
            else ("S3.0.Z.AN", "wrought cobalt-based alloy (Sandvik: cobalt base, annealed or solution treated)")
    elif not iscar and family == "cgi_iron":
        code, why = cgi_code(m)
    elif not iscar and cast_code(m, family):
        code, why = cast_code(m, family)
    if code is None:
        return None
    if family not in FAMILY_OK.get(code[:2], {family}):
        return None
    if code.startswith("N1.2") and pure_al(t):            # ISCAR's 21 also holds pure aluminium
        code, why = "N1.1.Z.UT", why + "; commercially pure aluminium"
    return code, why
