"""Layer 1: infer a brand's material group for materials its own list doesn't include.

For material m and target brand T (with no catalog code for m):
  1. family(m) is decoded from its W.-Nr. / standard name (material_family.py).
  2. cross-brand: for each other brand's catalog code of m, take the materials that share that code
     and do have a T code; their T codes are votes. Only T codes that T itself uses for materials of
     the same family count.
  0. sibling: a low-carbon (L) or Ti / Nb-stabilized variant of a stainless grade (SIBLINGS: 316L,
     316Ti -> 316; 304L, 321, 347 -> 304) takes the T code its base grade has in T's own list. Its
     accuracy is pooled over the brands: how often a brand that lists both puts them in one group.
     Nitrogen-alloyed variants (304LN, 316LN) are left out: Seco puts them a group harder (M3). Stored
     with method 'crosswalk'.
  3. family fallback: if there are no votes, the most common T code among materials of that family.
Confidence tiers are judged on the vote share and support; only 'high' and 'medium' are stored.
Each tier's accuracy is measured by leave-one-out on catalog-listed materials (hide the code,
predict it, compare) and stored with every inferred row.

Usage: python infer_material_codes.py [--dry-run]
"""
import collections
import re
import sys
from typing import Dict, List, Optional, Set, Tuple

from cncpal_common import get_supabase, upsert_rows
from material_family import decode
import sandvik_crosswalk
from add_materials import STANDARD_SOURCE, standard_codes
from family_codes import SECO_SOURCE, iscar_family_code, sandvik_family_code, seco_code, seco_family_code

# ISCAR's VDI 3323 groups split materials by condition and hardness like the other brands' groups do;
# Ingersoll and Hertel take their links from ISCAR's (ingersoll_material_codes.py, map_hertel_materials.py)
TARGETS = {"Sandvik Coromant": "MC", "Kennametal": "group", "Seco Tools": "SMG", "ISCAR": "group"}
# brands whose catalog groups are evidence (votes) but aren't inferred themselves
SOURCES: Dict[str, str] = {}


# A stable sort key per table: without ORDER BY, Postgres may return pages in a different order on
# each request, so paging can read some rows twice and skip others.
ORDER_BY = {"cutting_data": ["id"], "material_codes": ["id"], "materials": ["wnr"],
            "brand_material_groups": ["brand", "scheme", "code"],
            "brand_code_machinability": ["brand", "scheme", "code"],
            "material_machinability": ["wnr", "condition"],
            "grade_fit": ["brand", "scheme", "code", "application", "grade"],
            "inserts": ["id"]}   # each table's primary key


def fetch_all(db, table: str, select: str, **eq) -> List[Dict]:
    if ORDER_BY.get(table) == ["id"]:
        return _fetch_keyset(db, table, select, **eq)
    rows, start = [], 0
    while True:
        q = db.table(table).select(select)
        for k, v in eq.items():
            q = q.eq(k, v)
        for col in ORDER_BY.get(table, []):
            q = q.order(col)
        batch = q.range(start, start + 999).execute().data
        rows += batch
        if len(batch) < 1000:
            return rows
        start += 1000


def _fetch_keyset(db, table: str, select: str, **eq) -> List[Dict]:
    """page on id > last id: deep OFFSET pages on large tables run into the statement timeout"""
    cols = select if select == "*" or "id" in select.split(",") else select + ",id"
    rows, last = [], 0
    while True:
        q = db.table(table).select(cols).gt("id", last)
        for k, v in eq.items():
            q = q.eq(k, v)
        batch = q.order("id").limit(1000).execute().data
        rows += batch
        if len(batch) < 1000:
            break
        last = batch[-1]["id"]
    if cols != select:
        for r in rows:
            del r["id"]
    return rows


# stainless variant -> base grade (W.-Nr.): low-carbon (L) and Ti / Nb-stabilized versions machine like
# the base grade; every brand that lists both puts them in the same group (checked when this was written)
SIBLINGS = {
    "1.4306": "1.4301", "1.4307": "1.4301",      # 304L -> 304
    "1.4541": "1.4301", "1.4550": "1.4301",      # 321, 347 (Ti / Nb-stabilized 304) -> 304
    "1.4878": "1.4541",                          # 321H -> 321
    "1.4404": "1.4401", "1.4571": "1.4401",      # 316L, 316Ti -> 316
    "1.4580": "1.4401",                          # 316Cb -> 316
    "1.4432": "1.4436", "1.4435": "1.4436",      # 316L, 2.5-3 % Mo -> 316, 2.5-3 % Mo
}


# Common grades the votes can't place (the brand lists no near grade, or the votes split). Each code is
# chosen from the brand's own catalog: its group descriptions and reference materials, or the group it
# gives a near-identical grade. Stored as estimates (method 'crosswalk', source HAND_SOURCE), and only
# where the brand doesn't list the material itself.
HAND_SOURCE = "hand table (catalog group descriptions)"
HAND = [
    # tin babbitts (ASTM B23): no brand lists tin alloys; soft, free-cutting bearing metals machined like
    # free-cutting leaded brass, so they take the groups the brands list CuZn39Pb3 (2.0401) under
    *[(b, sc, code, w, f"tin babbitt ({name}): no brand lists tin alloys; machined like free-cutting brass, "
                       f"so it takes the group {b} lists CuZn39Pb3 (2.0401) under")
      for w, name in (("UNS L13840", "ASTM B23 alloy 3"), ("UNS L13870", "ASTM B23 alloy 11"),
                      ("UNS L13890", "ASTM B23 alloy 2"), ("UNS L13910", "ASTM B23 alloy 1"))
      for b, sc, code in (("Kennametal", "group", "N4"), ("Widia", "group", "N4"), ("Seco Tools", "SMG", "N11"),
                          ("Sandvik Coromant", "MC", "N3.3.U.UT"), ("ISCAR", "group", "26"))],
    # Seco: group descriptions, "Workpiece materials - Classification" (Seco turning catalog 2026)
    ("Seco Tools", "SMG", "P5", "1.2311", "P20 (40CrMnMo7): Seco lists low-alloy tool steels 1.2330, 1.2542, 1.2714 as P5 (quench & temper steels)"),
    ("Seco Tools", "SMG", "P5", "1.2738", "P20+Ni (40CrMnNiMo8-6-4): as P20; Seco lists low-alloy tool steels as P5"),
    ("Seco Tools", "SMG", "P11", "1.4057", "431 (X17CrNi16-2): martensitic stainless; Seco lists 410 and 420 (1.4006, 1.4021) as P11"),
    ("Seco Tools", "SMG", "P12", "1.4548", "17-4PH (X5CrNiCuNb17-4-4): Seco lists 17-4PH 1.4542 as P12, precipitation-hardening stainless"),
    ("Seco Tools", "SMG", "K1", "0.6025", "GG25 (EN-GJL-250): Seco's reference material for K1, grey cast irons"),
    ("Seco Tools", "SMG", "K1", "0.6020", "GG20 (EN-GJL-200): grey cast iron, K1 (reference EN-GJL-250)"),
    ("Seco Tools", "SMG", "K1", "0.6030", "GG30 (EN-GJL-300): grey cast iron, K1 (reference EN-GJL-250)"),
    ("Seco Tools", "SMG", "K1", "0.6015", "GG15 (EN-GJL-150): grey cast iron, K1 (reference EN-GJL-250)"),
    ("Seco Tools", "SMG", "S12", "3.7165", "Ti-6Al-4V: Seco's reference material for S12, medium-alloyed (alpha+beta) titanium"),
    # Sandvik: MC descriptions in the cutting-data tables (Sandvik turning tools C-2900-27)
    ("Sandvik Coromant", "MC", "P2.1.Z.AN", "1.6582", "4340 (34CrNiMo6): low-alloy steel, non-hardened; Sandvik lists 4140 (1.7225) as P2.1.Z.AN"),
    ("Sandvik Coromant", "MC", "P5.0.Z.AN", "1.4021", "420 (X20Cr13): ferritic/martensitic stainless, non-hardened (P5.0.Z.AN)"),
    ("Sandvik Coromant", "MC", "P5.0.Z.AN", "1.4057", "431 (X17CrNi16-2): ferritic/martensitic stainless, non-hardened (P5.0.Z.AN)"),
    ("Sandvik Coromant", "MC", "M3.2.Z.AQ", "1.4462", "2205 duplex: Sandvik's duplex group for weldable grades, C < 0.05% (M3.2.Z.AQ)"),
    ("Sandvik Coromant", "MC", "M3.2.Z.AQ", "1.4410", "2507 super duplex: duplex, weldable, C < 0.05% (M3.2.Z.AQ)"),
    ("Sandvik Coromant", "MC", "M3.2.Z.AQ", "1.4362", "2304 lean duplex: duplex, weldable, C < 0.05% (M3.2.Z.AQ)"),
    ("Sandvik Coromant", "MC", "M3.2.Z.AQ", "1.4460", "329 duplex (X3CrNiMoN27-5-2): duplex, C < 0.05% (M3.2.Z.AQ)"),
    ("Sandvik Coromant", "MC", "M3.2.Z.AQ", "1.4501", "Zeron 100 super duplex: duplex, weldable, C < 0.05% (M3.2.Z.AQ)"),
    # ISCAR: material group names (Materials and Grades user guide)
    ("ISCAR", "group", "26", "2.0401", "CuZn39Pb3 leaded brass: ISCAR group 26, copper alloys > 1% Pb, free cutting"),
    ("ISCAR", "group", "26", "2.0402", "CuZn40Pb2 leaded brass: ISCAR group 26, copper alloys > 1% Pb, free cutting"),
    ("ISCAR", "group", "14", "1.4548", "17-4PH (X5CrNiCuNb17-4-4): ISCAR lists 17-4PH 1.4542 in group 14"),
    # Kennametal's K3 group: "High-Strength Ductile Irons and Austempered Ductile Iron (ADI)"
    ("Kennametal", "group", "K3", "EN-GJS-800-10", "ADI (EN-GJS-800-10): Kennametal K3, high-strength ductile and austempered ductile iron (ADI)"),
    ("Kennametal", "group", "K3", "EN-GJS-900-8", "ADI (EN-GJS-900-8): Kennametal K3, high-strength ductile and austempered ductile iron (ADI)"),
    ("Kennametal", "group", "K3", "EN-GJS-1050-6", "ADI (EN-GJS-1050-6): Kennametal K3, high-strength ductile and austempered ductile iron (ADI)"),
    ("Kennametal", "group", "K3", "EN-GJS-1200-3", "ADI (EN-GJS-1200-3): Kennametal K3, high-strength ductile and austempered ductile iron (ADI)"),
    ("Kennametal", "group", "K3", "EN-GJS-1400-1", "ADI (EN-GJS-1400-1): Kennametal K3, high-strength ductile and austempered ductile iron (ADI)"),
]


class Inference:
    def __init__(self, codes: Dict[str, Dict[str, Set[str]]], family: Dict[str, str]):
        self.codes, self.family = codes, family
        # index: brand -> code -> set of wnr, for fast co-occurrence lookups
        self.by_code = collections.defaultdict(lambda: collections.defaultdict(set))
        for w, d in codes.items():
            for b, cs in d.items():
                for c in cs:
                    self.by_code[b][c].add(w)

    def predict(self, target: str, wnr: str, exclude: Optional[str] = None) -> Optional[Tuple[str, str, str, Dict]]:
        fam = self.family.get(wnr, "unknown")
        compat = collections.Counter(c for w2, d2 in self.codes.items()
                                     if w2 != exclude and self.family.get(w2) == fam for c in d2.get(target, ()))
        base = SIBLINGS.get(wnr)
        if base and base != exclude and self.codes.get(base, {}).get(target):
            return sorted(self.codes[base][target])[0], "high", "crosswalk", \
                {"family": fam, "base_grade": base, "base_codes": sorted(self.codes[base][target])}
        votes = collections.Counter()
        sources = []
        for src, src_codes in self.codes.get(wnr, {}).items():
            if src == target:
                continue
            for sc in src_codes:
                sources.append(f"{src} {sc}")
                for w2 in self.by_code[src][sc]:
                    if w2 == exclude or w2 == wnr:
                        continue
                    for t in self.codes[w2].get(target, ()):
                        if not compat or t in compat:
                            votes[t] += 1
        if votes:
            best, n = min(votes.items(), key=lambda kv: (-kv[1], kv[0]))     # ties: deterministic
            share = n / sum(votes.values())
            tier = "high" if share >= 0.7 and n >= 3 else "medium" if share >= 0.5 else "low"
            top = [c for c, k in votes.items() if k == n]
            if len({c[0] for c in top}) > 1:
                tier = "low"             # a tie between ISO classes (H12 vs M4) doesn't settle the group
            if not compat and fam != "unknown":
                # the target brand lists no material of this family: the votes come from other families'
                # materials (Sandvik lists no duplex grade, so Seco's M4 duplex votes give its super-austenitic M2)
                tier = "low"
            return best, tier, "cross-brand", {"family": fam, "from": sources, "votes": dict(votes.most_common(4))}
        if compat and fam != "unknown":
            best, n = min(compat.items(), key=lambda kv: (-kv[1], kv[0]))
            share = n / sum(compat.values())
            tier = "medium" if share >= 0.7 and n >= 5 else "low"
            return best, tier, "family", {"family": fam, "family_codes": dict(compat.most_common(4))}
        return None

    def sibling_accuracy(self) -> Tuple[float, int]:
        """Pooled over the target brands: a listed variant's code equals its listed base grade's."""
        hit = n = 0
        for v, base in SIBLINGS.items():
            for t in TARGETS:
                if self.codes.get(v, {}).get(t) and self.codes.get(base, {}).get(t):
                    n += 1
                    hit += bool(self.codes[v][t] & self.codes[base][t])
        return (hit / n if n else 0.0), n

    def accuracy(self, target: str) -> Dict[Tuple[str, str], float]:
        hits = collections.defaultdict(lambda: [0, 0])
        for w, d in self.codes.items():
            if target not in d:
                continue
            p = self.predict(target, w, exclude=w)
            if p and p[2] != "crosswalk":
                k = (p[2], p[1])
                hits[k][0] += p[0] in d[target]
                hits[k][1] += 1
        return {k: v[0] / v[1] for k, v in hits.items() if v[1] >= 5}


def _parent(code: str) -> str:
    m = re.match(r"^([A-Z]\d)\.[1-9]\.([A-Z])\.([A-Z]{2})$", code)
    return f"{m[1]}.0.{m[2]}.{m[3]}" if m else ""


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    materials = fetch_all(db, "materials", "wnr,din_en,aisi_sae,uns,names")
    try:
        # parent-class links (derive_parent_codes.py) aren't the brand's placement of the material
        catalog = [c for c in fetch_all(db, "material_codes", "brand,scheme,code,wnr,narrower_codes", inferred=False)
                   if not c["narrower_codes"]]
    except Exception:
        if not dry:
            raise
        catalog = fetch_all(db, "material_codes", "brand,scheme,code,wnr")   # before the migration: all are catalog rows
    family = {m["wnr"]: decode(m)["family"] for m in materials}
    codes: Dict[str, Dict[str, Set[str]]] = collections.defaultdict(lambda: collections.defaultdict(set))
    for c in catalog:
        if TARGETS.get(c["brand"], SOURCES.get(c["brand"])) == c["scheme"]:
            codes[c["wnr"]][c["brand"]].add(c["code"])
    inf = Inference(codes, family)
    sib_acc, sib_n = inf.sibling_accuracy()
    print(f"sibling grades: {sib_acc:.0%} of {sib_n} listed pairs agree")
    rows = []
    for brand, scheme in TARGETS.items():
        acc = inf.accuracy(brand)
        if sib_n >= 5:
            acc[("crosswalk", "high")] = sib_acc
        print(f"{brand}: measured accuracy " + ", ".join(f"{m}/{t} {a:.0%}" for (m, t), a in sorted(acc.items())))
        counts = collections.Counter()
        for m in materials:
            w = m["wnr"]
            if brand in codes.get(w, {}):
                continue
            p = inf.predict(brand, w)
            if not p or p[1] not in ("high", "medium") or (p[2], p[1]) not in acc:
                counts["not inferred"] += 1
                continue
            code, tier, method, evidence = p
            counts[tier] += 1
            rows.append({"brand": brand, "scheme": scheme, "code": code, "wnr": w, "note": "", "source": "inferred",
                         "page": None, "inferred": True, "method": method, "confidence": tier,
                         "accuracy": round(acc[(method, tier)], 3), "evidence": evidence})
        print(f"  inferred: {dict(counts)}")
    listed = {(c["brand"], c["wnr"]) for c in catalog}
    known = {m["wnr"] for m in materials}
    # Sandvik's codes for whole groups its own list leaves out (wrought Al, copper alloys, pure Ti, iron-based
    # superalloys, chilled iron), matched by group descriptions; they replace the votes, the hand table wins
    xwalk = {}
    for m in materials:
        w = m["wnr"]
        if ("Sandvik Coromant", w) in listed:
            continue
        p = sandvik_crosswalk.sandvik_code(m, family[w], codes.get(w, {}))
        if p:
            xwalk[("Sandvik Coromant", w)] = {
                "brand": "Sandvik Coromant", "scheme": "MC", "code": p[0], "wnr": w, "note": p[1],
                "source": sandvik_crosswalk.SOURCE, "page": None, "inferred": True, "method": "crosswalk",
                "confidence": "medium", "accuracy": None, "evidence": {"basis": p[1]}}
    rows = [r for r in rows if (r["brand"], r["wnr"]) not in xwalk] + list(xwalk.values())
    print(f"Sandvik group crosswalk: {len(xwalk)} codes "
          f"{dict(collections.Counter(r['code'] for r in xwalk.values()).most_common())}")
    hand = {}
    for brand, scheme, code, w, why in HAND:
        if (brand, w) in listed or w not in known:
            continue
        hand[(brand, w)] = {"brand": brand, "scheme": scheme, "code": code, "wnr": w, "note": why, "source": HAND_SOURCE,
                            "page": None, "inferred": True, "method": "crosswalk", "confidence": "medium",
                            "accuracy": None, "evidence": {"basis": why}}
    # Seco's groups its own list leaves empty (K2 CGI, K5 ADI, S1 Fe-based, S2 Co-based, S13 beta Ti)
    sx = {}
    for m in materials:
        w = m["wnr"]
        if ("Seco Tools", w) in listed:
            continue
        p = seco_code(m, family[w], codes.get(w, {}))
        if p:
            sx[("Seco Tools", w)] = {
                "brand": "Seco Tools", "scheme": "SMG", "code": p[0], "wnr": w, "note": p[1], "source": SECO_SOURCE,
                "page": None, "inferred": True, "method": "crosswalk", "confidence": "medium", "accuracy": None,
                "evidence": {"basis": p[1]}}
    rows = [r for r in rows if (r["brand"], r["wnr"]) not in sx] + list(sx.values())
    print(f"Seco group crosswalk: {len(sx)} codes {dict(collections.Counter(r['code'] for r in sx.values()))}")
    rows = [r for r in rows if (r["brand"], r["wnr"]) not in hand] + list(hand.values())
    print(f"hand table: {len(hand)} codes")
    # materials still without a Sandvik / Seco / ISCAR code: the group the brand's definition names for the family
    # and carbon content (family_codes.py), with its accuracy on the materials the brand lists
    dec = {m["wnr"]: decode(m) for m in materials}
    have = {(r["brand"], r["wnr"]) for r in rows} | listed
    for brand, scheme, rule in (("Sandvik Coromant", "MC", sandvik_family_code), ("Seco Tools", "SMG", seco_family_code),
                                ("ISCAR", "group", iscar_family_code)):
        hit = n = 0
        for m in materials:
            own = codes.get(m["wnr"], {}).get(brand)
            p = rule(m, dec[m["wnr"]]) if own else None
            if p:
                n += 1
                hit += any(p[0] == c or _parent(c) == p[0] for c in own)   # Sandvik: M1.0 holds M1.1
        acc = round(hit / n, 3) if n else None
        added = collections.Counter()
        for m in materials:
            w = m["wnr"]
            p = None if (brand, w) in have else rule(m, dec[w])
            if p:
                added[p[0]] += 1
                rows.append({"brand": brand, "scheme": scheme, "code": p[0], "wnr": w, "note": p[1],
                             "source": "family rule (brand group definitions)", "page": None, "inferred": True,
                             "method": "family", "confidence": "medium", "accuracy": acc,
                             "evidence": {"basis": p[1], "family": dec[w]["family"]}})
        print(f"{brand} family rule: {hit} of {n} listed materials right; {sum(added.values())} codes {dict(added)}")
    # materials no brand lists (non-metals, high-silicon cast aluminium): groups by printed description
    std = standard_codes(materials, listed)
    std_keys = {(r["brand"], r["wnr"]) for r in std}
    rows = [r for r in rows if (r["brand"], r["wnr"]) not in std_keys] + std
    print(f"standard materials: {len(std)} codes {dict(collections.Counter(r['brand'] for r in std))}")
    print(f"{len(rows)} inferred codes; families: {dict(collections.Counter(family.values()).most_common(6))} ...")
    if dry:
        return
    # only this script's own rows (each brand's target scheme): other inferred rows (WIDIA's from
    # load_widia.py, Seco's old-SMG crosswalk from map_old_smg.py) stay; inferred parent-class links go
    # too: run derive_parent_codes.py afterwards
    for brand, scheme in TARGETS.items():
        db.table("material_codes").delete().eq("inferred", True).eq("brand", brand).eq("scheme", scheme).execute()
    db.table("material_codes").delete().eq("inferred", True).eq("source", HAND_SOURCE).execute()
    db.table("material_codes").delete().eq("inferred", True).eq("source", sandvik_crosswalk.SOURCE).execute()
    db.table("material_codes").delete().eq("inferred", True).eq("source", STANDARD_SOURCE).execute()
    upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])
    upsert_rows(db, "materials", [m | {"family": family[m["wnr"]]} for m in
                                  fetch_all(db, "materials", "wnr,din_en,aisi_sae,uns,jis,bs,ss,afnor,uni,une,names,search_text")],
                ["wnr"])


if __name__ == "__main__":
    main()
