"""Group codes from a material's family and carbon content, for Sandvik and Seco materials the votes can't place.

infer_material_codes.py votes a brand's code from the codes it gives materials it lists (same grade in
other brands' groups). About 450 Sandvik and 550 Seco materials, mostly plain carbon and low-alloy
steels, get no vote of high or medium confidence and so had no code for the brand. Both brands define
their steel groups by family and carbon content, so those materials get the group their definition
names (method 'family'); the accuracy stored with them is measured on the materials each brand lists.

Sandvik (descriptions printed in its tables): P1.1.Z.AN unalloyed C 0.05-0.25 %, P1.2.Z.AN 0.25-0.55 %,
P1.3.Z.AN 0.55-0.80 %, P1.4.Z.AN free-cutting, P1.5.C.UT unalloyed castings; P2.1.Z.AN low-alloy annealed,
P2.6.C.UT low-alloy castings; P3.0.Z.AN high-alloy annealed; P5.0.Z.AN ferritic / martensitic stainless;
M1.0.Z.AQ austenitic; M3.2.Z.AQ duplex.
Seco ("Workpiece materials - Classification", Holemaking 2026 p. 678): P1 free-cutting; P2 low-alloy
ferritic, C < 0.25 % (S235); P3 ferritic / pearlitic and case-hardening, C < 0.25 % (16MnCr5); P4
general structural / quench and temper, 0.25-0.67 % C (C45E); P5 the same, alloyed (42CrMo4); P6 / P7
through-hardening, C > 0.67 % (C100S / 100Cr6); P8 tool steels; P11 ferritic and martensitic stainless;
M2 low-alloy austenitic; M4 high-alloy austenitic and duplex.
"""
import re
from typing import Dict, Optional, Tuple

STRUCTURAL = re.compile(r"^(?:S\d{3}|St\s?\d|R?St|P\d{3}|DC\d|DD\d|USt|RSt)", re.I)


def _carbon(m: Dict, dec: Dict) -> Optional[float]:
    if dec.get("carbon") is not None:
        return dec["carbon"]
    names = [m.get("din_en") or ""] + [str((m.get("names") or {}).get(b, {}).get(k) or "")
                                        for b in ("sandvik", "seco", "iscar") for k in ("din_en", "en", "din")]
    for n in names:
        n = n.split(";")[0].strip()
        if STRUCTURAL.match(n):
            return 0.17                     # structural steels by strength: S235, St 37, P265 ...
        hit = re.match(r"^C\s?(\d{2,3})", n)
        if hit:
            return int(hit[1]) / 100
    return None


def sandvik_family_code(m: Dict, dec: Dict) -> Optional[Tuple[str, str]]:
    fam, c = dec["family"], _carbon(m, dec)
    if fam == "free_cutting":
        return "P1.4.Z.AN", "free-cutting steel"
    if fam == "unalloyed" and c is not None:
        if c <= 0.25:
            return "P1.1.Z.AN", f"unalloyed steel, C {c:.2f} % (0.05-0.25 %)"
        if c <= 0.55:
            return "P1.2.Z.AN", f"unalloyed steel, C {c:.2f} % (0.25-0.55 %)"
        return "P1.3.Z.AN", f"unalloyed steel, C {c:.2f} % (0.55-0.80 %)"
    if fam == "cast_steel":
        return ("P1.5.C.UT", "unalloyed steel casting") if (dec.get("alloy_pct") or 0) < 1 \
            else ("P2.6.C.UT", "low-alloy steel casting")
    if fam == "low_alloy":
        return "P2.1.Z.AN", "low-alloy steel, annealed"
    if fam == "high_alloy":
        return "P3.0.Z.AN", "high-alloy steel, annealed"
    if fam == "stainless_ferritic_martensitic":
        return "P5.0.Z.AN", "ferritic / martensitic stainless steel"
    if fam == "stainless_austenitic":
        return "M1.0.Z.AQ", "austenitic stainless steel"
    if fam == "stainless_duplex":
        return "M3.2.Z.AQ", "duplex stainless steel"
    return None


def seco_family_code(m: Dict, dec: Dict) -> Optional[Tuple[str, str]]:
    fam, c = dec["family"], _carbon(m, dec)
    if fam == "free_cutting":
        return "P1", "free-cutting steel"
    if fam in ("unalloyed", "low_alloy") and c is not None:
        alloyed = fam == "low_alloy"
        if c < 0.25:
            return ("P3", f"low-alloy steel, C {c:.2f} % < 0.25 % (case-hardening)") if alloyed \
                else ("P2", f"unalloyed steel, C {c:.2f} % < 0.25 % (structural)")
        if c <= 0.67:
            return ("P5" if alloyed else "P4"), f"{'low-alloy' if alloyed else 'unalloyed'} steel, C {c:.2f} % (0.25-0.67 %)"
        return ("P7" if alloyed else "P6"), f"{'low-alloy' if alloyed else 'unalloyed'} steel, C {c:.2f} % > 0.67 %"
    if fam == "high_alloy":
        return "P8", "tool steel / high-alloy steel"
    if fam == "stainless_ferritic_martensitic":
        return "P11", "ferritic / martensitic stainless steel"
    if fam == "stainless_austenitic":
        return "M2", "austenitic stainless steel"
    if fam == "stainless_duplex":
        return "M4", "duplex stainless steel"
    return None


SECO_SOURCE = "crosswalk (Seco group descriptions, Holemaking 2026 p. 679)"


def seco_code(m: Dict, family: str, groups: Dict) -> Optional[Tuple[str, str]]:
    """Seco's groups that no material in its own list belongs to (so votes never pick them):
    K2 compacted graphite irons (EN-GJV-400), K5 austempered ductile irons (EN-GJS-1000-5), S1 iron-based
    superalloys (Discalloy), S2 cobalt-based superalloys (Stellite 21), S13 near-beta and beta titanium
    (Ti10V2Fe3Al)."""
    std = str((m.get("names") or {}).get("standard") or "")
    iscar = set(groups.get("ISCAR", ()))
    if family == "cgi_iron":
        return "K2", "compacted graphite iron (Seco K2)"
    if family == "nodular_iron" and re.search(r"\bADI\b|austempered", std):
        return "K5", "austempered ductile iron (Seco K5)"
    if family == "iron_base_heat_resistant" and iscar & {"31", "32"}:
        return "S1", "iron-based superalloy, ISCAR 31 / 32 (Seco S1)"
    if family == "cobalt_base":
        return "S2", "cobalt-based superalloy (Seco S2)"
    if family == "titanium" and re.search(r"\bbeta\b", std):
        return "S13", "beta titanium alloy (Seco S13, reference Ti10V2Fe3Al)"
    return None


# ISCAR's material groups are the VDI 3323 classes (ISCAR material group table): 1-5 unalloyed steel by
# carbon and treatment (1 C < 0.25 % annealed, 2 C < 0.55 % annealed, 4 C >= 0.55 % annealed), 6 low-alloy
# annealed, 10 high-alloy annealed, 12 ferritic / martensitic stainless, 14 austenitic (and duplex),
# 15 / 16 grey iron ferritic / pearlitic, 17 / 18 nodular, 19 / 20 malleable, 21 / 22 wrought aluminium,
# 23 / 24 cast aluminium Si <= 12 %, 25 Si > 12 %, 26 leaded copper alloys, 27 brass / bronze, 28 copper,
# 29 plastics, 30 hard rubber, 33 nickel / cobalt-based, 36 pure titanium,
# 37 titanium alloys, 40 chilled cast iron. The soft (annealed) group is used; hardened groups come from
# the condition selector (material_links).
def _num(pattern: str, text: str) -> Optional[int]:
    hit = re.search(pattern, text, re.I)
    return int(next(g for g in hit.groups() if g)) if hit else None


def iscar_family_code(m: Dict, dec: Dict) -> Optional[Tuple[str, str]]:
    fam, c = dec["family"], _carbon(m, dec)
    name = " ".join(str(x or "") for x in (m.get("din_en"), m.get("aisi_sae"), m.get("search_text")))
    w = m.get("wnr") or ""
    if fam in ("unalloyed", "free_cutting") and c is not None:
        if c < 0.25:
            return "1", f"unalloyed steel, C {c:.2f} % < 0.25 % (VDI 3323 group 1)"
        if c < 0.55:
            return "2", f"unalloyed steel, C {c:.2f} % < 0.55 %, annealed (VDI 3323 group 2)"
        return "4", f"unalloyed steel, C {c:.2f} % >= 0.55 %, annealed (VDI 3323 group 4)"
    if fam in ("unalloyed", "free_cutting"):
        return "2", "unalloyed steel, carbon content not given, annealed (VDI 3323 group 2)"
    if fam == "low_alloy":
        return "6", "low-alloy steel, annealed (VDI 3323 group 6)"
    if fam == "high_alloy":
        return "10", "high-alloy steel, annealed (VDI 3323 group 10)"
    if fam == "stainless_ferritic_martensitic":
        return "12", "ferritic / martensitic stainless, annealed (VDI 3323 group 12)"
    if fam in ("stainless_austenitic", "stainless_duplex"):
        return "14", "austenitic / duplex stainless (VDI 3323 group 14)"
    if fam == "gray_iron":
        t = _num(r"GJL-?(\d{3})|GG-?(\d{2})\b", name.replace("GG-", "GG"))
        rm = t if t and t >= 100 else (t * 10 if t else None)
        return ("16", f"grey iron, pearlitic (Rm {rm} MPa, VDI 3323 group 16)") if rm and rm >= 250 \
            else ("15", "grey iron, ferritic / pearlitic (VDI 3323 group 15)")
    if fam == "nodular_iron":
        rm = _num(r"GJS-?(\d{3})", name) or ((_num(r"GGG-?(\d{2})\b", name) or 0) * 10) or None
        return ("18", f"nodular iron, pearlitic (Rm {rm} MPa, VDI 3323 group 18)") if rm and rm >= 500 \
            else ("17", "nodular iron, ferritic (VDI 3323 group 17)")
    if fam == "malleable_iron":
        rm = _num(r"GJM[BW]-?(\d{3})", name) or ((_num(r"GT[SW]-?(\d{2})", name) or 0) * 10) or None
        return ("20", f"malleable iron, pearlitic (Rm {rm} MPa, VDI 3323 group 20)") if rm and rm >= 450 \
            else ("19", "malleable iron, ferritic (VDI 3323 group 19)")
    if fam == "white_iron":
        return "40", "white / chilled cast iron (VDI 3323 group 40)"
    if fam == "aluminium":
        cast = re.search(r"\bG-?AL|\bAC-|ENAC|GD-|GK-|-C\b|cast", name, re.I) or w.startswith("3.2")
        si = _num(r"Si\s?(\d{1,2})", name)
        if cast:
            return ("25", f"cast aluminium, Si {si} % > 12 % (VDI 3323 group 25)") if si and si > 12 \
                else ("23", "cast aluminium, Si <= 12 % (VDI 3323 group 23)")
        if re.search(r"AlCu|AlZn|AlMgSi|AlSiMg|AlCuMg|\b(?:20|22|60|61|62|70|71|72|73|74|75)\d\d\b|T6\b", name):
            return "22", "wrought aluminium, age-hardenable (2xxx / 6xxx / 7xxx; VDI 3323 group 22)"
        return "21", "wrought aluminium, non-hardenable (VDI 3323 group 21)"
    if fam == "copper":
        if re.search(r"Pb\s?\d|\bPb\b", name):
            return "26", "leaded copper alloy, free-cutting (VDI 3323 group 26)"
        if re.search(r"\bE-?Cu|\bSE-?Cu|\bOF-?Cu|Cu-?ETP|Cu-?OF|Cu-?DHP|\bSF-?Cu|\bCu\s?99", name):
            return "28", "copper (VDI 3323 group 28)"
        return "27", "brass / bronze (VDI 3323 group 27)"
    if fam in ("thermoplastic", "thermoset", "carbon_composite", "fibre_composite", "tp_carbon_composite",
               "tp_glass_composite"):
        return "29", "plastics / fibre-reinforced plastics (VDI 3323 group 29)"
    if fam == "hard_rubber":
        return "30", "hard rubber (VDI 3323 group 30)"
    # iron-based heat-resistant grades are left to the votes: ISCAR files most heat-resistant steels under
    # stainless groups 13 / 14 rather than 31, so the family says too little
    if fam in ("nickel_base", "cobalt_base"):
        return "33", "nickel / cobalt-based alloy, annealed (VDI 3323 group 33)"
    if fam == "titanium":
        pure = re.search(r"Ti\s?-?99|Grade\s?[1-4]\b|\bCP\b|commercially pure|R5025|R5040|R5055|R5070", name, re.I) \
            or w in ("3.7025", "3.7035", "3.7055", "3.7065")
        return ("36", "commercially pure titanium (VDI 3323 group 36)") if pure \
            else ("37", "titanium alloy (VDI 3323 group 37)")
    return None
