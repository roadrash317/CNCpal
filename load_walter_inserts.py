"""Load Walter's indexable inserts (the inserts table) and their feed / depth windows (insert_feed_ranges).

Usage: python load_walter_inserts.py "WALTER General Catalog.pdf" [product-innovations-2022-1-orderpages-en.pdf]
                                     [--dry-run]

Read from the General Catalogue 2017 insert ordering pages (walter_inserts.py): ISO turning, grooving
(Walter Cut), thread turning, counterboring / precision boring and indexable milling. Not the drill inserts: the
2017 catalogue's are for older drills (and partly printed as templates, P6001-D..), while Walter's drilling
speeds come from the 2024 compendium (Xtra·tec XT D3120 / D4120), which prints no insert codes.
Product Innovations 2022 (order pages): its ISO turning (header "A 1") and indexable milling inserts, many in the
Tiger·tec Gold grades (WPP10G ...); an insert in both files keeps the General Catalogue's rating. One row per insert, grade and ISO group the catalog marks: a = optimum ('recommended'),
b = good ('complementary'), c = average (no rating). 'R/L' designations are stored as the R and the L insert.

tool_families links the inserts to Walter's cutting data (insert_cutting_data):
* turning: the negative or positive basic shape table (2nd letter N = negative) and the PCD / CBN table;
* grooving: the Walter Cut table; thread turning: the one table (tool_family '') covers every insert;
* boring: the boring and precision boring tables;
* milling: every indexable milling table (Walter prints one speed table per grade and milling method, not per
  cutter, so an insert gets the speeds of its grade for each method).
The turning rows' f and ap columns go to insert_feed_ranges (one range per insert, with its grades).

This loader replaces all Walter inserts and insert_feed_ranges rows on each run.
"""
import collections
import re
import sys

import pymupdf

from cncpal_common import INSERTS_KEY, get_supabase, upsert_rows
from walter_inserts import hands, parse_page

BRAND = "Walter"
SOURCES = {"WALTER General Catalog.pdf": "Walter General Catalogue 2017",
           "product-innovations-2022-1-orderpages-en.pdf": "Walter Product Innovations 2022"}
SECTIONS = {   # page header -> application
    "ISO turning": "GENERAL TURNING",
    "A\u20091": "GENERAL TURNING",          # Product Innovations 2022: the turning chapter's page header
    "Grooving": "PARTING AND GROOVING",
    "Thread turning": "THREAD TURNING",
    "Counterboring and precision boring": "BORING",
    "Milling tools with indexable inserts": "MILLING",
}
MILLING_FAMILIES = [
    "Indexable milling – Face/shoulder milling",
    "Indexable milling – Copy milling",
    "Indexable milling – Circular interpolation milling",
    "Indexable milling – Shoulder milling with full effective porcupine milling cutters",
    "Indexable milling – Slot milling with half effective porcupine milling cutters",
    "Indexable milling – Slot milling with slotting cutters",
]
BORING_FAMILIES = ["Boring (indexable inserts)", "Precision boring – boring bars", "Precision boring – cartridges"]
ISO_CODE = re.compile(r"^([A-Z]{4})(\d{2}|\d[0-9T])(\d{2}|T\d|[0-9][0-9T])(\d{2}|M0)")
RANGES_KEY = ["brand", "application", "insert_style", "variant", "insert_code"]


def _header(page) -> str:
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s["bbox"][1] < 50 and s["text"].strip():
                    return s["text"].strip()
    return ""


def _title(page) -> str:
    """The page title: the large type at the top of the page (e.g. 'Negative rhombic 80° CNMG / CNGG ...')."""
    parts = []
    for b in page.get_text("dict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if s["size"] >= 11.5 and 50 < s["bbox"][1] < 130 and s["text"].strip():
                    parts.append(s["text"].strip())
    return " ".join(parts)[:200]


def _shape_radius(code: str):
    m = ISO_CODE.match(code)
    if not m:
        return "", None
    re_ = None if m.group(4) == "M0" else int(m.group(4)) / 10
    return m.group(1), (re_ if re_ else None)


def _chipbreaker(code: str, application: str) -> str:
    if application == "THREAD TURNING" or "-" not in code:
        return ""
    cb = code.rsplit("-", 1)[1]
    return cb if re.match(r"^[A-Z0-9]{1,6}$", cb) else ""


def _families(application: str, code: str, page_text: str) -> list:
    if application == "GENERAL TURNING":
        shape, _ = _shape_radius(code)
        basic = "Turning inserts – Negative basic shape" if shape[1:2] == "N" else "Turning inserts – Positive basic shape"
        return [basic, "Turning inserts – Negative and positive basic"]
    if application == "PARTING AND GROOVING":
        return ["Walter Cut"]
    if application == "BORING":
        return list(BORING_FAMILIES)
    if application == "MILLING":
        return list(MILLING_FAMILIES)
    return []


def parse(paths):
    rows, ranges, warnings = [], [], []
    per_page = collections.Counter()
    for path in ([paths] if isinstance(paths, str) else paths):
        _parse_file(path, rows, ranges, warnings, per_page)
    # an insert printed on several pages (milling inserts on every cutter that takes them): the first printing's
    # rating and page, every page's tool families
    fams = collections.defaultdict(list)
    for r in rows:
        k = tuple(r[k] for k in INSERTS_KEY)
        fams[k] += [f for f in r["tool_families"] if f not in fams[k]]
    for r in rows:
        r["tool_families"] = fams[tuple(r[k] for k in INSERTS_KEY)]
    return rows, ranges, warnings, per_page


def _parse_file(path, rows, ranges, warnings, per_page):
    doc = pymupdf.open(path)
    source = SOURCES.get(path.split("/")[-1], path.split("/")[-1])
    for i in range(doc.page_count):
        page = doc[i]
        application = SECTIONS.get(_header(page))
        if not application:
            continue
        found = parse_page(page)
        if not found:
            continue
        title, text = _title(page), page.get_text()
        per_page[application] += 1
        by_code = collections.defaultdict(list)
        for f in found:
            by_code[f["iso_code"]].append(f)
        for printed, marks in by_code.items():
            for code in hands(printed):
                shape, radius = _shape_radius(code)
                if application == "GENERAL TURNING" and marks[0]["first_num"] is not None and 0 < marks[0]["first_num"] <= 3.2:
                    radius = marks[0]["first_num"]      # the printed r column
                cb = _chipbreaker(code, application)
                fams = _families(application, code, text)
                for m in marks:
                    rows.append({"brand": BRAND, "iso_code": code, "insert_shape": shape, "chipbreaker": cb,
                                 "corner_radius_mm": radius, "grade": m["grade"], "iso_group": m["iso_group"],
                                 "recommendation": m["recommendation"], "product_family": title,
                                 "application": application, "source": source, "page": i + 1,
                                 "tool_families": fams})
                rng = marks[0]["ranges"]
                if application == "GENERAL TURNING" and len(rng) >= 2 and shape:
                    (fmin, fmax), (apmin, apmax) = rng[0], rng[1]
                    if 0 < fmin <= fmax < 2 and 0 < apmin <= apmax < 30:
                        ranges.append({"brand": BRAND, "application": application, "insert_style": shape,
                                       "geometry": cb, "variant": "", "insert_code": code, "description": title,
                                       "operation": "", "iso_groups": sorted({m["iso_group"] for m in marks}),
                                       "grades": sorted({m["grade"] for m in marks}),
                                       "fn_min_mm_rev": fmin, "fn_max_mm_rev": fmax, "fn_start_mm_rev": None,
                                       "ap_min_mm": apmin, "ap_max_mm": apmax, "ap_start_mm": None,
                                       "start_note": "", "source": source, "page": i + 1})
                    else:
                        warnings.append(f"page {i + 1}: {code} f {rng[0]} ap {rng[1]} out of range, not stored")



def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if not args:
        raise SystemExit(__doc__)
    rows, ranges, warnings, per_page = parse(args)
    for w in warnings:
        print(f"⚠️ {w}")
    keyed = {tuple(r[k] for k in INSERTS_KEY): r for r in reversed(rows)}   # first printing wins
    print(f"Pages read: {dict(per_page)}")
    print(f"Found {len(rows)} marks -> {len(keyed)} insert/grade/ISO-group rows "
          f"({len({r['iso_code'] for r in rows})} inserts), {len(ranges)} feed/depth windows")
    print("By application:", dict(collections.Counter(r["application"] for r in keyed.values())))
    print("By rating:", dict(collections.Counter(r["recommendation"] or "(average)" for r in keyed.values())))
    if "--dry-run" in sys.argv:
        return
    db = get_supabase()
    db.table("inserts").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "inserts", rows, INSERTS_KEY)
    db.table("insert_feed_ranges").delete().eq("brand", BRAND).execute()
    upsert_rows(db, "insert_feed_ranges", ranges, RANGES_KEY)


if __name__ == "__main__":
    main()
