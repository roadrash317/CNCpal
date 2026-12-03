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

Cast stainless works the same way, sideways: Sandvik prints its cast groups (M1.0.C.UT austenitic castings,
M3.2.C.AQ cast duplex, P5.0.C.UT cast ferritic / martensitic ...) only in tables that also print the
wrought group, and leaves them out of most milling and drilling tables. A material with a cast code
gets the wrought group too (CAST_FALLBACK), with the cast code in narrower_codes, so a table's
wrought row is used only where it prints no cast row.
Likewise a group printed with condition not specified (S2.0.Z.NS, "heat resistant super alloys Ni
based") stands in for the material's condition (S2.0.Z.AG), and a bare group (N1.2, in a drilling
table that prints no process or condition) for its full code.

Run after material_xref.py and infer_material_codes.py (they set the narrower codes).
Usage: python derive_parent_codes.py [--dry-run]
"""
import collections
import re
import sys
from typing import Dict, List, Tuple

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND, SCHEME = "Sandvik Coromant", "MC"
SUB = re.compile(r"^([A-Z]\d)\.([1-9])\.([A-Z])\.([A-Z]{2})$")   # suffixed codes (P2.5.Z.HT.1) aren't sub-groups
FULL = re.compile(r"^([A-Z]\d)\.(\d)\.([A-Z])\.([A-Z]{2})$")


# cast group -> wrought groups to fall back on, in order (each used only where the earlier ones aren't printed)
CAST_FALLBACK = {
    "M1.0.C.UT": ["M1.0.Z.AQ"], "M1.0.C.PH": ["M1.0.Z.PH"], "M1.3.C.AQ": ["M1.0.C.UT", "M1.0.Z.AQ"],
    "M2.0.C.AQ": ["M2.0.Z.AQ"], "M3.1.C.AQ": ["M3.1.Z.AQ"], "M3.2.C.AQ": ["M3.2.Z.AQ"],
    "P5.0.C.UT": ["P5.0.Z.AN"], "P5.0.C.HT": ["P5.0.Z.HT"], "P5.0.C.PH": ["P5.0.Z.PH"], "P3.0.C.UT": ["P3.0.Z.AN"],
}
# condition -> nearest condition the newer tables print instead: beta titanium annealed (S4.3.Z.AN, older
# solid-tool tables) -> S4.3.Z.AG ("alpha+beta aged, beta annealed or aged", C-2900-29)
COND_FALLBACK = {"S4.3.Z.AN": ["S4.3.Z.AG"]}


def parent(code: str) -> str:
    m = SUB.match(code)
    return f"{m[1]}.0.{m[3]}.{m[4]}" if m else ""


def wider(code: str) -> List[Tuple[str, str]]:
    """The codes whose rows stand in for `code`'s, most specific first, each with its kind."""
    out = []
    p = parent(code)
    if p:
        out.append((p, "parent"))
    out += [(f, "cast") for f in CAST_FALLBACK.get(code, [])]
    out += [(f, "condition") for f in COND_FALLBACK.get(code, [])]
    for base in [code] + [p] * bool(p):
        m = FULL.match(base)
        if m and m[4] != "NS":
            out.append((f"{m[1]}.{m[2]}.{m[3]}.NS", "ns"))
    m = FULL.match(code)
    if m:
        out.append((f"{m[1]}.{m[2]}", "bare"))
    return out


WHY = {"parent": "parent class of {}", "cast": "nearest group the table prints, where it has no row for cast {}",
       "condition": "group covering this condition, where the table prints no row for {}",
       "ns": "condition not specified, where the table prints no row for {}",
       "bare": "group without process or condition, where the table prints no row for {}"}


def derive(links: List[Dict], printed: set) -> List[Dict]:
    own = collections.defaultdict(dict)                 # wnr -> code -> link
    for r in links:
        own[r["wnr"]][r["code"]] = r
    rows = []
    for wnr, codes in sorted(own.items()):
        wide = collections.defaultdict(lambda: {"from": [], "narrower": set(), "why": collections.defaultdict(set)})
        for code, r in codes.items():
            chain = wider(code)
            for i, (f, kind) in enumerate(chain):
                if f in printed and f not in codes:
                    w = wide[f]
                    w["from"].append(r)
                    w["narrower"].update([code] + [c for c, _ in chain[:i]])
                    w["why"][kind].add(code)
        for p, w in sorted(wide.items()):
            rs = sorted(w["from"], key=lambda r: (r["inferred"], r["code"]))
            first = rs[0]                                 # a catalog-listed code first
            narrower = sorted(w["narrower"] - {p})
            source = "; ".join(WHY[k].format(", ".join(sorted(w["why"][k]))) for k in WHY if w["why"].get(k))
            rows.append({"brand": BRAND, "scheme": SCHEME, "code": p, "wnr": wnr, "note": "",
                         "source": source, "page": None,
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
    print(f"{len(links)} {BRAND} {SCHEME} links -> {len(rows)} parent-class / cast-fallback links: {dict(sorted(by_code.items()))}")
    print(f"  inferred: {sum(r['inferred'] for r in rows)}")
    if dry:
        return
    db.table("material_codes").delete().eq("brand", BRAND).eq("scheme", SCHEME).neq("narrower_codes", "{}").execute()
    upsert_rows(db, "material_codes", rows, ["brand", "scheme", "code", "wnr"])


if __name__ == "__main__":
    main()
