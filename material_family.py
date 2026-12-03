"""Decode a material's family and main chemistry from its standard designations.

Used by the group-inference layer: a brand group is only assigned to a material if materials of the
same family already carry that group in the brand's own list.

Sources, in order: EN/DIN name (EN 10027-1 steel designations, EN cast iron names, alloy formula
names), then UNS number, then AISI/SAE number. Returns family 'unknown' when nothing decodes.

Families: unalloyed, free_cutting, low_alloy, high_alloy, stainless_ferritic_martensitic,
stainless_austenitic, stainless_duplex, cast_steel, gray_iron, nodular_iron, malleable_iron,
cgi_iron, aluminium, copper, nickel_base, cobalt_base, titanium, iron_base_heat_resistant.
"""
import collections
import re
from typing import Dict, Optional

# EN 10027-1 multipliers for low-alloy steel names like 42CrMo4 (element content = number / factor)
LOW_ALLOY_FACTOR = {"Cr": 4, "Co": 4, "Mn": 4, "Ni": 4, "Si": 4, "W": 4, "Al": 10, "Be": 10, "Cu": 10,
                    "Mo": 10, "Nb": 10, "Pb": 10, "Ta": 10, "Ti": 10, "V": 10, "Zr": 10,
                    "Ce": 100, "N": 100, "P": 100, "S": 100, "B": 1000}


def _elements(symbols: str):
    return re.findall(r"[A-Z][a-z]?", symbols)


def _stainless_kind(cr: float, ni: float, mo: float, n_present: bool, mn: float = 0.0) -> str:
    if cr <= 14:
        return "stainless_ferritic_martensitic"      # 13 % Cr: martensitic, also with Ni (13-4, 13-8 PH)
    if ni >= 3.5 and cr >= 21 and ni <= 8 and (n_present or mo >= 2.5):
        return "stainless_duplex"
    if ni >= 6 or mn >= 5:
        return "stainless_austenitic"                # Mn stands in for Ni: 201 (CrMnNi17-7-5), 21-9
    return "stainless_ferritic_martensitic"


def decode_en(name: str) -> Optional[Dict]:
    # spaced designations: "X 5 CrNiMo 17 12 2" -> X5CrNiMo17-12-2 (numbers kept apart)
    s = re.sub(r"(?<=\d)\s+(?=\d)", "-", name.strip()).replace(" ", "").replace("EN-", "EN").strip()
    if not s:
        return None
    u = s.upper()
    # cast irons
    if re.search(r"GJL|GGL|^GG\d|FC\d|GREY|GRAY", u):
        return {"family": "gray_iron"}
    if re.search(r"GJS|GGG|FCD|SNG|NODULAR|DUCTILE", u):
        return {"family": "nodular_iron"}
    if re.search(r"GJMB|GJMW|GTS|GTW|FCMB|FCMW|FCMP|MALLEABLE", u):
        return {"family": "malleable_iron"}
    if re.search(r"GJV|GGV|CGI", u):              # compacted graphite (vermicular) iron: EN-GJV-400, GGV-40
        return {"family": "cgi_iron"}
    # non-ferrous alloy formula names (major element first)
    if re.match(r"^(EN)?A[WC]?-?\d{4}|^G?-?AL|^ALMG|^ALSI|^ALCU|^ALZN|^AL\d", u) or u.startswith("ENAW") or u.startswith("ENAC"):
        return {"family": "aluminium"}
    if re.match(r"^G?-?CU|^CUZN|^CUSN|^CUAL|^CUNI", u):
        return {"family": "copper"}
    if re.match(r"^(S-)?NI(CR|CO|FE|MO|CU)?", u) and "CR" in u or re.match(r"^NI\d|^NICU", u):
        return {"family": "nickel_base"}
    if re.match(r"^G?-?CO(CR|NI)", u):
        return {"family": "cobalt_base"}
    if re.match(r"^TI", u):
        return {"family": "titanium"}
    m = re.match(r"^(G-?|GS-?|GX)?X(\d+)([A-Z][A-Za-z]*)([\d\-.]+)", s.replace("G-X", "GX"))
    if m:   # high-alloy: X5CrNi18-10 -> C 0.05 %, Cr 18 %, Ni 10 %
        cast = bool(m.group(1))
        elems = _elements(m.group(3))
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", m.group(4))]
        content = dict(zip(elems, nums))
        cr, ni, mo = content.get("Cr", 0.0), content.get("Ni", 0.0), content.get("Mo", 0.0)
        carbon = int(m.group(2)) / 100
        if cr >= 10.5:
            fam = _stainless_kind(cr, ni, mo, "N" in elems, content.get("Mn", 0.0))
        elif ni >= 25 or cr >= 15:
            fam = "iron_base_heat_resistant"
        else:
            fam = "high_alloy"
        return {"family": fam, "carbon": carbon, "cr": cr, "ni": ni, "mo": mo, "cast": cast}
    m = re.match(r"^(G-?|GS-?)?(\d{1,3})([A-Z][A-Za-z]*)(\d[\d\-]*)$", s)
    if m:   # low-alloy: 42CrMo4 -> C 0.42 %, Cr 4/4 = 1 %; free-cutting 11SMn30
        elems = _elements(m.group(3))
        carbon = int(m.group(2)) / 100
        if elems and elems[0] == "S" or "Pb" in elems and len(elems) <= 2 and carbon < 0.6 and elems[0] in ("S", "Pb", "Mn"):
            return {"family": "free_cutting", "carbon": carbon}
        total = 0.0
        nums = [int(x) for x in re.findall(r"\d+", m.group(4))]
        for e, n in zip(elems, nums):
            total += n / LOW_ALLOY_FACTOR.get(e, 10)
        fam = "low_alloy" if total <= 5 else "high_alloy"
        return {"family": "cast_steel" if m.group(1) else fam, "carbon": carbon, "alloy_pct": round(total, 2)}
    m = re.match(r"^(G-?|GS-?)?C(K|E|R|Q|G|S)?(\d{1,3})", s)
    if m and not re.match(r"^C[A-Z]{2}", s.upper().replace("CK", "C").replace("CQ", "C")):
        carbon = int(m.group(3)) / 100
        return {"family": "cast_steel" if m.group(1) else "unalloyed", "carbon": carbon}
    if re.match(r"^S\d{3}|^P\d{3}|^E\d{3}|^DC\d|^DD\d|^ST\d|^USt|^RSt", s, re.I):
        return {"family": "unalloyed"}      # structural steels by strength (S235, P265, E335, DC01 ...)
    return None


def decode_uns(uns: str) -> Optional[Dict]:
    u = uns.replace(" ", "").upper()
    m = re.match(r"^([A-Z])(\d{5})", u)
    if not m:
        return None
    letter, num = m.group(1), m.group(2)
    if letter == "S":
        n = int(num[:3])
        if n in (312, 318, 322, 323, 325, 327, 329, 320) and num[:3] in ("312", "318", "322", "323", "325", "327", "329"):
            return {"family": "stainless_duplex"}
        if 200 <= n < 400:
            return {"family": "stainless_austenitic"}
        if 400 <= n < 500:
            return {"family": "stainless_ferritic_martensitic"}
        if num.startswith("17") or num.startswith("15"):
            return {"family": "stainless_ferritic_martensitic"}     # 17-4PH S17400, 15-5PH S15500
    if letter == "G" or letter == "H":
        aisi = num[:4]
        if aisi[:2] == "10" or aisi[:2] == "15":
            return {"family": "unalloyed", "carbon": int(aisi[2:]) / 100}
        if aisi[:2] in ("11", "12"):
            return {"family": "free_cutting"}
        return {"family": "low_alloy", "carbon": int(aisi[2:]) / 100}
    if letter == "T":
        return {"family": "high_alloy"}       # tool steels
    if letter == "N":
        return {"family": "nickel_base"} if not num.startswith("08") else {"family": "iron_base_heat_resistant"}
    if letter == "R":
        if num.startswith("5"):
            return {"family": "titanium"}
        if num.startswith("3"):
            return {"family": "cobalt_base"}
    if letter == "A":
        return {"family": "aluminium"}
    if letter == "C":
        return {"family": "copper"}
    if letter == "F":
        n = int(num[:2])
        return {"family": "nodular_iron"} if n >= 30 else {"family": "gray_iron"}
    if letter == "J":
        return {"family": "cast_steel"}
    return None


def decode_aisi(aisi: str) -> Optional[Dict]:
    a = aisi.split(";")[0].replace(" ", "").upper()
    if re.fullmatch(r"10\d\d|15\d\d", a):
        return {"family": "unalloyed", "carbon": int(a[2:]) / 100}
    if re.fullmatch(r"1[12]\d\d[L]?", a):
        return {"family": "free_cutting"}
    if re.fullmatch(r"(13|4\d|5\d|6\d|8\d|9\d)\d\d[H]?", a):
        return {"family": "low_alloy", "carbon": int(a[2:4]) / 100}
    if re.fullmatch(r"[23]\d\d[A-Z]*|XM\d+", a):
        return {"family": "stainless_austenitic"}
    if re.fullmatch(r"4\d\d[A-Z]*|630|631|17-4PH|15-5PH|17-7PH", a):
        return {"family": "stainless_ferritic_martensitic"}
    if re.fullmatch(r"[ADHMOSTLPW]\d{1,2}", a):
        return {"family": "high_alloy"}           # tool steels D2, H13, A2, O1, M2 ...
    return None


def decode_wnr(wnr: str) -> Optional[Dict]:
    """Material family from the Werkstoffnummer itself (EN 10027-2 numbering groups)."""
    m = re.match(r"^([0-3])\.(\d{2})(\d{2})$", wnr)
    if not m:
        return None
    main, grp = m.group(1), int(m.group(2))
    if main == "0":
        return {"family": {6: "gray_iron", 7: "nodular_iron", 8: "malleable_iron"}.get(grp // 10, "white_iron")}
    if main == "1":
        if grp == 7:
            return {"family": "free_cutting"}
        if grp <= 19:
            return {"family": "unalloyed"}
        if 20 <= grp <= 29 or grp in (32, 33):
            return {"family": "high_alloy"}        # tool steels, high-speed steels
        if grp in (38, 39):
            return {"family": "iron_base_heat_resistant"}   # steels with special physical properties (Invar, ...)
        if 30 <= grp <= 37:
            return {"family": "low_alloy"}         # e.g. 1.35 bearing steel 100Cr6
        if 40 <= grp <= 42 or grp == 47:
            return {"family": "stainless_ferritic_martensitic"}
        if 43 <= grp <= 46 or grp == 48:
            return {"family": "stainless_austenitic"}
        if grp == 49:
            return {"family": "iron_base_heat_resistant"}
        if 50 <= grp <= 89:
            return {"family": "low_alloy"}
        return None
    if main == "2":
        if grp <= 19:
            return {"family": "copper"}
        if 40 <= grp <= 49:
            return {"family": "nickel_base"}       # 2.4xxx Ni (and some Co) alloys; refined by name
        return None
    if main == "3":
        if grp <= 49:
            return {"family": "aluminium"}
        if 70 <= grp <= 79:
            return {"family": "titanium"}
        return None
    return None


def decode(material: Dict) -> Dict:
    """material: a merged `materials` row (din_en, uns, aisi_sae, names{brand: {...}})."""
    names = material.get("names", {})
    std_family = (names.get("standard") or {}).get("family")
    if std_family:                  # non-metals (add_materials.py): no number or name to decode
        return {"family": std_family, "decoded_from": "standard"}
    base = decode_wnr(material.get("wnr", ""))
    if base:
        # refine within the number's family using the name's chemistry, never across families
        fam = base["family"]
        out = dict(base, decoded_from=f"W.-Nr. {material['wnr']}")
        if fam in ("stainless_austenitic", "stainless_ferritic_martensitic"):
            # the number group can't tell duplex from austenitic, nor all martensitic grades; the names
            # can, but single names are misprinted (Sandvik's 316: X5CrNiMo17-2-2; ISCAR's 1.4435:
            # 18-4-3), so every name the brands print votes and a tie keeps the number's family
            votes, first = collections.Counter(), {}
            for c in [material.get("din_en", "")] + [part for b in ("sandvik", "seco", "iscar", "kennametal")
                                                      for k in ("din_en", "en", "din")
                                                      for part in str(names.get(b, {}).get(k, "") or "").split(";")]:
                r = decode_en(c) if c.strip() else None
                if r and r["family"].startswith("stainless"):
                    votes[r["family"]] += 1
                    first.setdefault(r["family"], (r, c))
            if votes:
                top = votes.most_common()
                win = top[0][0] if len(top) == 1 or top[0][1] > top[1][1] else fam
                if win in first:
                    r, c = first[win]
                    out.update(r, decoded_from=f"W.-Nr. {material['wnr']} + names ({dict(votes)})")
            return out
        for c in [material.get("din_en", "")] + [names.get(b, {}).get(k, "") for b in ("sandvik", "seco", "kennametal")
                                                  for k in ("din_en", "en", "din")]:
            r = decode_en(c) if c else None
            if not r:
                continue
            if fam in ("stainless_austenitic", "stainless_ferritic_martensitic") and r["family"].startswith("stainless"):
                out.update(r, decoded_from=f"W.-Nr. {material['wnr']} + name {c}")
                break
            if fam == "white_iron" and r["family"] == "cgi_iron":   # 0.99xx: no number group for CGI
                out.update(r, decoded_from=f"W.-Nr. {material['wnr']} + name {c}")
                break
            if fam == "nickel_base" and r["family"] == "cobalt_base":
                out.update(r, decoded_from=f"W.-Nr. {material['wnr']} + name {c}")
                break
            if fam == r["family"] or (fam in ("unalloyed", "low_alloy") and r["family"] in ("cast_steel",)):
                out.update({k: v for k, v in r.items() if k != "family"}, decoded_from=f"W.-Nr. {material['wnr']} + name {c}")
                break
        return out
    candidates = [material.get("din_en", "")]
    for brand in ("sandvik", "seco", "kennametal"):
        n = names.get(brand, {})
        candidates += [n.get("din_en", ""), n.get("en", ""), n.get("din", "")]
    for c in candidates:
        if c:
            r = decode_en(c)
            if r:
                return r | {"decoded_from": f"name {c}"}
    for u in [material.get("uns", "")] + [names.get(b, {}).get("uns", "") for b in ("kennametal", "seco")]:
        if u:
            r = decode_uns(u)
            if r:
                return r | {"decoded_from": f"UNS {u}"}
    a = material.get("aisi_sae", "")
    if a:
        r = decode_aisi(a)
        if r:
            return r | {"decoded_from": f"AISI {a}"}
    return {"family": "unknown", "decoded_from": ""}
