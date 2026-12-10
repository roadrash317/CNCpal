"""Layer 2: a cross-brand machinability % per material and a grade fit % per material and grade.

Machinability % (reference: C45 / 1045, W.-Nr. 1.0503 = 100)
  Each brand prints cutting speeds for its own material groups. Within one brand, wherever the same
  tool context (grade, tool, operation, diameter range and, where possible, the same feeds) lists
  both a group and the reference material's group, speed(group) / speed(reference) is one comparison.
  A group's index is the median of its comparisons. A material's value for a brand is the
  comparison-weighted mean of its catalog codes there (codes with fewer than 10 comparisons are only
  used when nothing better exists), and its machinability % is the median across brands.
  Hardened groups (ISO H) describe a different condition of the same steel, so they produce a
  separate 'hardened' value instead of being averaged with the soft one.

Grade fit % (best grade = 100)
  Within one brand, tool context and material group, each grade's speed is divided by the fastest
  grade's speed in that context. A grade's fit for a group and application is the median over the
  contexts, rescaled so the best grade for that group and application (turning, milling, ...) is 100. It ranks grades by the
  speed the brand recommends them at; it says nothing about toughness or price.

Only catalog-listed codes are used (no inferred ones), so every number traces back to printed speeds;
WIDIA's codes, copied from Kennametal's identical group system, are the one exception. Ingersoll and Hertel
print no material lists, so their groups are indexed against the group C45 was inferred into, and those
indices are used only for estimates (they never feed a material's machinability %).

Materials no brand lists by name get their % from the groups CNCpal placed them in (inferred codes), stored
with basis 'inferred groups'; one with no soft group at all (white iron, hard as cast) takes its soft value
from its hardened groups.

Afterwards the cutting_speed_summary view behind machinability_estimates / brand_comparison is refreshed, which
also empties the site's saved answers (page_cache); run warm_cache.py next to refill them.

Usage: python machinability.py [--dry-run]
"""
import collections
import statistics
import sys
from typing import Dict, Iterable, List, Optional, Tuple

from cncpal_common import get_supabase, upsert_rows
from infer_material_codes import fetch_all

REFERENCE_WNR = "1.0503"
MIN_COMPARISONS = 10
SCHEMES = {"Kennametal": "group", "Seco Tools": "SMG", "Widia": "group", "ISCAR": "group",
           "Ingersoll": "group", "Hertel": "group", "Walter": "group"}
INFERRED_REFERENCE = ("Ingersoll", "Hertel")   # no material list: reference group inferred

Code = Tuple[str, str, str]   # (brand, scheme, code)


def row_code(r: Dict) -> Code:
    if r["brand"] == "Sandvik Coromant":
        return (r["brand"], "MC", r["material_code"]) if r["material_code"] else (r["brand"], "CMC", r["cmc_no"])
    return r["brand"], SCHEMES.get(r["brand"], ""), r["material_code"]


def speed(r: Dict) -> Optional[float]:
    if r.get("vc_at_fn_mid_m_min"):
        return r["vc_at_fn_mid_m_min"]
    v = [r[k] for k in ("vc_at_fn_min_m_min", "vc_at_fn_max_m_min") if r.get(k)]
    return sum(v) / len(v) if v else None


ISCAR_HARDENED = {"38", "39", "40", "41"}     # ISCAR's ISO H groups (hardened steel, chilled cast iron)


def is_hardened(code: Code) -> bool:
    if code[0] in ("ISCAR", "Ingersoll"):     # Ingersoll numbers its groups as ISCAR's, plus named classes
        return code[2] in ISCAR_HARDENED or code[2].lower().startswith("hardened")
    if code[0] == "Hertel":
        return False
    return code[2].startswith("H")


TOOL = ("brand", "catalog_number", "tool_family", "operation", "application", "feed_type", "dc_min_mm", "dc_max_mm")
FEEDS = ("fn_min_mm_rev", "fn_mid_mm_rev", "fn_max_mm_rev")


def _contexts(cutting: Iterable[Dict], fields: Tuple[str, ...]):
    ctx = collections.defaultdict(lambda: collections.defaultdict(list))
    for r in cutting:
        s = speed(r)
        if s and r["brand"] in ("Sandvik Coromant",) + tuple(SCHEMES):
            ctx[tuple(r.get(f) for f in fields)][row_code(r)].append(s)
    return ctx


def code_index(cutting: List[Dict], ref_codes: Dict[str, set]) -> Dict[Code, Dict]:
    """(brand, scheme, code) -> {pct, comparisons, method}. Same feeds first; brands whose feeds change
    with the material (e.g. Kennametal's fz per group) fall back to the same tool, any feed."""
    out = {}
    for method, fields in (("same tool and feeds", ("grade",) + TOOL + FEEDS), ("same tool", ("grade",) + TOOL)):
        ratios = collections.defaultdict(list)
        for k, by_code in _contexts(cutting, fields).items():
            brand = k[1]
            refs = [statistics.median(v) for c, v in by_code.items() if c in ref_codes.get(brand, ())]
            if not refs:
                continue
            ref = statistics.median(refs)
            for c, v in by_code.items():
                ratios[c].append(statistics.median(v) / ref)
        for c, v in ratios.items():
            if c not in out or (out[c]["comparisons"] < MIN_COMPARISONS and len(v) > out[c]["comparisons"]):
                out[c] = {"pct": 100 * statistics.median(v), "comparisons": len(v), "method": method}
    return out


def material_machinability(codes_by_wnr: Dict[str, List[Code]], idx: Dict[Code, Dict],
                           basis: str = "catalog", any_condition: bool = False) -> List[Dict]:
    """any_condition: a material with no soft group anywhere (white iron is hard as cast) takes its soft value
    from its hardened groups"""
    rows = []
    for wnr, codes in codes_by_wnr.items():
        soft = (lambda c: not is_hardened(c))
        if any_condition and not any(soft(c) and c in idx for c in codes):
            soft = (lambda c: True)
        for cond, pick in (("soft", soft), ("hardened", is_hardened)):
            per_brand = {}
            for brand in sorted({c[0] for c in codes}):
                vals = [idx[c] for c in codes if c[0] == brand and pick(c) and c in idx]
                vals = [v for v in vals if v["comparisons"] >= MIN_COMPARISONS] or vals
                if vals:
                    n = sum(v["comparisons"] for v in vals)
                    per_brand[brand] = {"pct": round(sum(v["pct"] * v["comparisons"] for v in vals) / n, 1),
                                        "comparisons": n}
            if not per_brand:
                continue
            pcts = [v["pct"] for v in per_brand.values()]
            rows.append({"wnr": wnr, "condition": cond, "pct": round(statistics.median(pcts), 1),
                         "brand_pct": per_brand, "n_brands": len(per_brand),
                         "comparisons": sum(v["comparisons"] for v in per_brand.values()),
                         "spread_pct": round(max(pcts) - min(pcts), 1), "reference_wnr": REFERENCE_WNR,
                         "basis": basis})
    return rows


def grade_fit(cutting: List[Dict]) -> List[Dict]:
    fits = collections.defaultdict(list)
    for k, by_code_grade in _grade_contexts(cutting).items():
        application = k[4]
        for code, by_grade in by_code_grade.items():
            if len(by_grade) < 2:
                continue
            speeds = {g: statistics.median(v) for g, v in by_grade.items()}
            best = max(speeds.values())
            for g, s in speeds.items():
                fits[(code, application, g)].append(s / best)
    med = {k: (statistics.median(v), len(v)) for k, v in fits.items()}
    top = collections.defaultdict(float)
    for (code, tf, g), (f, n) in med.items():
        top[(code, tf)] = max(top[(code, tf)], f)
    return [{"brand": code[0], "scheme": code[1], "code": code[2], "application": tf, "grade": g,
             "fit_pct": round(100 * f / top[(code, tf)], 1), "comparisons": n}
            for (code, tf, g), (f, n) in sorted(med.items())]


def _grade_contexts(cutting: Iterable[Dict]):
    ctx = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(list)))
    for r in cutting:
        s = speed(r)
        if s and r["brand"] in ("Sandvik Coromant",) + tuple(SCHEMES):
            ctx[tuple(r.get(f) for f in TOOL + FEEDS)][row_code(r)][r["grade"]].append(s)
    return ctx


def compute(cutting: List[Dict], material_codes: List[Dict], extra_refs: Iterable[Dict] = (),
            inferred_codes: Iterable[Dict] = ()):
    ref_codes = collections.defaultdict(set)
    for c in extra_refs:
        ref_codes[c["brand"]].add((c["brand"], c["scheme"], c["code"]))
    codes_by_wnr = collections.defaultdict(list)
    for c in material_codes:
        code = (c["brand"], c["scheme"], c["code"])
        codes_by_wnr[c["wnr"]].append(code)
        if c["wnr"] == REFERENCE_WNR:
            ref_codes[c["brand"]].add(code)
    idx = code_index(cutting, ref_codes)
    code_rows = [{"brand": b, "scheme": s, "code": c, "pct": round(v["pct"], 1), "comparisons": v["comparisons"],
                  "method": v["method"]} for (b, s, c), v in sorted(idx.items())]
    mat_rows = material_machinability(codes_by_wnr, idx)
    # materials no brand lists by name: rated from the groups CNCpal placed them in
    rated = {(r["wnr"], r["condition"]) for r in mat_rows}
    inferred_by_wnr = collections.defaultdict(list)
    for c in inferred_codes:
        if (c["wnr"], "soft") not in rated:
            inferred_by_wnr[c["wnr"]].append((c["brand"], c["scheme"], c["code"]))
    mat_rows += [r for r in material_machinability(inferred_by_wnr, idx, "inferred groups", any_condition=True)
                 if (r["wnr"], r["condition"]) not in rated]
    return code_rows, mat_rows, grade_fit(cutting)


def main() -> None:
    dry = "--dry-run" in sys.argv
    db = get_supabase()
    fields = ",".join(("grade", "material_code", "cmc_no", "vc_at_fn_min_m_min", "vc_at_fn_mid_m_min",
                       "vc_at_fn_max_m_min") + TOOL + FEEDS)
    cutting = fetch_all(db, "cutting_data", fields)
    # parent-class links (derive_parent_codes.py) aren't the brand's placement of the material
    codes = [c for c in fetch_all(db, "material_codes", "brand,scheme,code,wnr,narrower_codes", inferred=False)
             if not c["narrower_codes"]]
    # WIDIA prints no material list but uses Kennametal's groups verbatim; its codes are copied from
    # Kennametal's list (see load_widia.py), so they count like catalog codes here
    codes += fetch_all(db, "material_codes", "brand,scheme,code,wnr", brand="Widia")
    extra_refs = [c for b in INFERRED_REFERENCE
                  for c in fetch_all(db, "material_codes", "brand,scheme,code", brand=b, wnr=REFERENCE_WNR)]
    inferred = [c for c in fetch_all(db, "material_codes", "brand,scheme,code,wnr,narrower_codes", inferred=True)
                if not c["narrower_codes"]]
    code_rows, mat_rows, fit_rows = compute(cutting, codes, extra_refs, inferred)
    print(f"{len(cutting)} cutting rows -> {len(code_rows)} group indices, {len(mat_rows)} material values "
          f"({sum(r['condition'] == 'hardened' for r in mat_rows)} hardened, "
          f"{sum(r['basis'] != 'catalog' for r in mat_rows)} from inferred groups), {len(fit_rows)} grade fits")
    if dry:
        return
    for table, rows, key in (("brand_code_machinability", code_rows, ["brand", "scheme", "code"]),
                             ("material_machinability", mat_rows, ["wnr", "condition"]),
                             ("grade_fit", fit_rows, ["brand", "scheme", "code", "application", "grade"])):
        db.table(table).delete().neq("brand" if table != "material_machinability" else "wnr", "").execute()
        upsert_rows(db, table, rows, key)
    db.rpc("refresh_cutting_speed_summary").execute()
    print("Summary refreshed; the site's saved answers were cleared. Run `python warm_cache.py` to refill them "
          "so first visits stay fast.")


if __name__ == "__main__":
    main()
