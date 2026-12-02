"""Layer 1: infer a brand's material group for materials its own list doesn't include.

For material m and target brand T (with no catalog code for m):
  1. family(m) is decoded from its W.-Nr. / standard name (material_family.py).
  2. cross-brand: for each other brand's catalog code of m, take the materials that share that code
     and do have a T code; their T codes are votes. Only T codes that T itself uses for materials of
     the same family count.
  3. family fallback: if there are no votes, the most common T code among materials of that family.
Confidence tiers are judged on the vote share and support; only 'high' and 'medium' are stored.
Each tier's accuracy is measured by leave-one-out on catalog-listed materials (hide the code,
predict it, compare) and stored with every inferred row.

Usage: python infer_material_codes.py [--dry-run]
"""
import collections
import sys
from typing import Dict, List, Optional, Set, Tuple

from cncpal_common import get_supabase, upsert_rows
from material_family import decode

TARGETS = {"Sandvik Coromant": "MC", "Kennametal": "group", "Seco Tools": "SMG"}


# A stable sort key per table: without ORDER BY, Postgres may return pages in a different order on
# each request, so paging can read some rows twice and skip others.
ORDER_BY = {"cutting_data": ["id"], "material_codes": ["id"], "materials": ["wnr"],
            "brand_material_groups": ["brand", "scheme", "code"],
            "brand_code_machinability": ["brand", "scheme", "code"],
            "material_machinability": ["wnr", "condition"],
            "grade_fit": ["brand", "scheme", "code", "application", "grade"],
            "inserts": ["id"]}   # each table's primary key


def fetch_all(db, table: str, select: str, **eq) -> List[Dict]:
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
            best, n = votes.most_common(1)[0]
            share = n / sum(votes.values())
            tier = "high" if share >= 0.7 and n >= 3 else "medium" if share >= 0.5 else "low"
            return best, tier, "cross-brand", {"family": fam, "from": sources, "votes": dict(votes.most_common(4))}
        if compat and fam != "unknown":
            best, n = compat.most_common(1)[0]
            share = n / sum(compat.values())
            tier = "medium" if share >= 0.7 and n >= 5 else "low"
            return best, tier, "family", {"family": fam, "family_codes": dict(compat.most_common(4))}
        return None

    def accuracy(self, target: str) -> Dict[Tuple[str, str], float]:
        hits = collections.defaultdict(lambda: [0, 0])
        for w, d in self.codes.items():
            if target not in d:
                continue
            p = self.predict(target, w, exclude=w)
            if p:
                k = (p[2], p[1])
                hits[k][0] += p[0] in d[target]
                hits[k][1] += 1
        return {k: v[0] / v[1] for k, v in hits.items() if v[1] >= 5}


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    materials = fetch_all(db, "materials", "wnr,din_en,aisi_sae,uns,names")
    try:
        catalog = fetch_all(db, "material_codes", "brand,scheme,code,wnr", inferred=False)
    except Exception:
        if not dry:
            raise
        catalog = fetch_all(db, "material_codes", "brand,scheme,code,wnr")   # before the migration: all are catalog rows
    family = {m["wnr"]: decode(m)["family"] for m in materials}
    codes: Dict[str, Dict[str, Set[str]]] = collections.defaultdict(lambda: collections.defaultdict(set))
    for c in catalog:
        if TARGETS.get(c["brand"]) == c["scheme"]:
            codes[c["wnr"]][c["brand"]].add(c["code"])
    inf = Inference(codes, family)
    rows = []
    for brand, scheme in TARGETS.items():
        acc = inf.accuracy(brand)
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
    print(f"{len(rows)} inferred codes; families: {dict(collections.Counter(family.values()).most_common(6))} ...")
    if dry:
        return
    # only this script's own rows: other inferred rows (e.g. WIDIA's, from load_widia.py) stay
    # only this script's own rows (each brand's target scheme): other inferred rows (WIDIA's from
    # load_widia.py, Seco's old-SMG crosswalk from map_old_smg.py) stay
    for brand, scheme in TARGETS.items():
        db.table("material_codes").delete().eq("inferred", True).eq("brand", brand).eq("scheme", scheme).execute()
    upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])
    upsert_rows(db, "materials", [m | {"family": family[m["wnr"]]} for m in
                                  fetch_all(db, "materials", "wnr,din_en,aisi_sae,uns,jis,bs,ss,afnor,uni,une,names,search_text")],
                ["wnr"])


if __name__ == "__main__":
    main()
