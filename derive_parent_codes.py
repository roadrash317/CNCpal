"""Link materials to the parent of their Sandvik material codes (MC), for the rows Sandvik prints only there.

Sandvik's tables print many rows for a whole group with sub-group 0 (M1.0.Z.AQ, austenitic stainless)
and only some for the sub-groups its material list uses (304 is M1.1.Z.AQ). Its turning, grooving,
threading and milling rows for austenitic stainless are all M1.0.Z.AQ, so 304 had none.

For each material with a code G.n.P.T (n = 1-9) whose parent G.0.P.T (same group, process and treatment)
has cutting data, a link to the parent is stored with the material's own codes under it in narrower_codes
(a non-empty narrower_codes marks a parent-class link). The readers (material_cutting_data,
material_overview, material_rows, tool_speeds) use a parent's row only where the same table (brand,
application, source, page) has no row for a narrower code, so a drill table that prints both M1.0 and
M1.1 rows gives 304 its M1.1 values once.
The link takes inferred, method, confidence and accuracy from the narrower code (a catalog-listed one
first), so the app explains an estimate the same way for both.

Run after material_xref.py and infer_material_codes.py (they set the narrower codes).
Usage: python derive_parent_codes.py [--dry-run]
"""
import collections
import re
import sys
from typing import Dict, List

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND, SCHEME = "Sandvik Coromant", "MC"
SUB = re.compile(r"^([A-Z]\d)\.([1-9])\.([A-Z])\.([A-Z]{2})$")   # suffixed codes (P2.5.Z.HT.1) aren't sub-groups


def parent(code: str) -> str:
    m = SUB.match(code)
    return f"{m[1]}.0.{m[3]}.{m[4]}" if m else ""


def derive(links: List[Dict], printed: set) -> List[Dict]:
    own = collections.defaultdict(dict)                 # wnr -> code -> link
    for r in links:
        own[r["wnr"]][r["code"]] = r
    rows = []
    for wnr, codes in sorted(own.items()):
        kids = collections.defaultdict(list)
        for code, r in codes.items():
            p = parent(code)
            if p and p in printed and p not in codes:
                kids[p].append(r)
        for p, rs in sorted(kids.items()):
            rs.sort(key=lambda r: (r["inferred"], r["code"]))
            first = rs[0]                                 # a catalog-listed code first
            narrower = sorted(r["code"] for r in rs)
            rows.append({"brand": BRAND, "scheme": SCHEME, "code": p, "wnr": wnr, "note": "",
                         "source": f"parent class of {', '.join(narrower)}", "page": None,
                         "inferred": first["inferred"], "method": first["method"],
                         "confidence": first["confidence"], "accuracy": first["accuracy"],
                         "evidence": {"narrower": narrower}, "narrower_codes": narrower})
    return rows


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    links = [r for r in fetch_all(db, "material_codes", "code,wnr,inferred,method,confidence,accuracy,narrower_codes",
                                  brand=BRAND, scheme=SCHEME) if not r["narrower_codes"]]
    printed = {r["material_code"] for r in fetch_all(db, "cutting_data", "material_code", brand=BRAND)}
    rows = derive(links, printed)
    by_code = collections.Counter(r["code"] for r in rows)
    print(f"{len(links)} {BRAND} {SCHEME} links -> {len(rows)} parent-class links: {dict(sorted(by_code.items()))}")
    print(f"  inferred: {sum(r['inferred'] for r in rows)}")
    if dry:
        return
    db.table("material_codes").delete().eq("brand", BRAND).eq("scheme", SCHEME).neq("narrower_codes", "{}").execute()
    upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])


if __name__ == "__main__":
    main()
