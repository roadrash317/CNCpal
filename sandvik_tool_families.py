"""Link Sandvik Coromant solid tools to cutting data printed without a grade.

The Solid round tools catalog C-2900-25 prints some cutting data per tool family with no grade
(CoroDrill 860-GM, CoroDrill 861 -GM, CoroTap ..., CoroMill Plura ...); load_sandvik.py stores the tool
family as the grade. The 2026 catalogs list the tools with their real grades (X1BM, GC1630 ...), so the
two never meet in insert_cutting_data. For each tool whose product family starts with such a grade-less
family name, this adds a row with grade = that family name (same ISO groups and recommendation), so the
tool reaches the family's cutting data. The rows keep the tool's real grades as well.

Usage: python sandvik_tool_families.py [--dry-run]
"""
import collections
import re
import sys
from difflib import SequenceMatcher

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from infer_material_codes import fetch_all

BRAND = "Sandvik Coromant"
APPS = ("DRILLING", "MILLING", "REAMING", "TAPPING")
COLUMNS = ("brand,iso_code,ansi_code,insert_shape,chipbreaker,corner_radius_mm,grade,iso_group,recommendation,"
           "product_family,application,insert_size,dc_min_mm,dc_max_mm,tool_families,source,page")


def _norm(s: str) -> str:
    """'CoroMill Plura solid carbide end mill for finishing (Optimized)' and 'CoroMill Plura, solid carbide
    end mill for finishing' -> the same letters and digits."""
    s = re.sub(r"\((?:Optimized|Versatile)\)", "", s, flags=re.I)
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def _matches(family: str, product_family: str, chipbreaker: str) -> bool:
    m = re.fullmatch(r"(.+?)\s+-([A-Z]{2})", family)            # "CoroReamer 835 -MF": geometry on the tool
    if m:
        return _norm(product_family).startswith(_norm(m.group(1))) and chipbreaker == m.group(2)
    f, p = _norm(family), _norm(product_family)
    series = _norm(" ".join(family.split()[:2]))           # CoroMill Plura must not match CoroMill Dura
    return p.startswith(f) or (p.startswith(series) and len(f) > 30
                               and SequenceMatcher(None, f, p[:len(f) + 3]).ratio() >= 0.95)


def main() -> None:
    db = get_supabase()
    families = collections.defaultdict(set)
    for c in fetch_all(db, "cutting_data", "application,tool_family,grade", brand=BRAND):
        if c["application"] in APPS and c["grade"] == c["tool_family"]:
            families[c["application"]].add(c["tool_family"])
    out = []
    for app in APPS:
        fams = sorted(families[app], key=len, reverse=True)
        for r in fetch_all(db, "inserts", COLUMNS, brand=BRAND, application=app):
            if r["grade"] in families[app]:
                continue
            fam = next((f for f in fams if _matches(f, r["product_family"], r["chipbreaker"])), None)
            if fam:
                out.append(r | {"grade": fam, "tool_families": sorted(set(r["tool_families"] or []) | {fam})})
    print(f"{len(out)} family rows ({len({r['iso_code'] for r in out})} tools); by family:",
          dict(collections.Counter(r["grade"] for r in out).most_common()))
    print("families with no tool:", sorted({f for fs in families.values() for f in fs} - {r["grade"] for r in out}))
    if "--dry-run" not in sys.argv:
        upsert_rows(db, "inserts", out, INSERTS_KEY)


if __name__ == "__main__":
    main()
