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
