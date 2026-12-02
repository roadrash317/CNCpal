"""Read Seco Tools insert / grade availability tables without an LLM.

Seco's insert pages ("Inserts") list one insert per row: the metric designation with its
dimensions, a line of availability marks (■, extracted as "[") under the grade columns, and the
ANSI / inch designation on the line below. Grade names are printed vertically along the top, on a
few staggered lines (TP0501 TP1501 ... CP500 ... HX KX 883 890 ...). Seco marks availability only
(no first choice / alternative) and doesn't split grades by ISO group, so rows get
recommendation '' and iso_group '' (which the insert_cutting_data view matches to every group).

Only page text is read.
"""
import re
from typing import Dict, Iterable, List, Tuple

import pymupdf

from sandvik_catalog import _lines

BRAND = "Seco Tools"
MARKS = {"[", "■"}
GRADE_RE = re.compile(r"^(?:[A-Z]{1,4}\d{2,4}[A-Z]?|\d{3,4}|[A-Z]{2})$")
NOT_GRADES = {"RE", "IC", "L", "S", "D1", "AN", "mm", "inch", "LE", "BS", "APMX", "W1", "IW", "CW", "AR", "AS"}
# running header (top right) -> cutting_data application
SECTIONS = [("Grooving", "PARTING AND GROOVING"), ("Parting", "PARTING AND GROOVING"),
            ("Threading", "THREAD TURNING"), ("Turning", "GENERAL TURNING"), ("Steadyline", "GENERAL TURNING"),
            ("Milling", "MILLING"), ("Drilling", "DRILLING"), ("Holemaking", "DRILLING"), ("Boring", "BORING")]
INCH_RE = re.compile(r"^\d*\.\d+$")
CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9.\-/]{5,}$")


def _section(page: pymupdf.Page) -> Tuple[str, str]:
    top = " ".join(w[4] for y, ws in _lines(page) if y < 60 for w in ws if w[0] > page.rect.width / 2)
    for key, app in SECTIONS:
        if key.lower() in top.lower():
            return top.strip(), app
    return top.strip(), ""


def parse_insert_page(page: pymupdf.Page, source: str, application_hint: str = "",
                      prev_title: str = "") -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    text = page.get_text()
    if not any(m in text for m in MARKS) or "Designation" not in text:
        return [], []
    edge = page.rect.width - 30          # chapter tabs sit right of this (x ≈ 572-580 on A4)
    L = [(y, [w for w in ws if 25 < w[0] < edge]) for y, ws in _lines(page)]
    L = [(y, ws) for y, ws in L if ws]
    # each Seco catalog prints one cutting-data table set (the Turning catalog files grooving and
    # parting grades with turning), so the catalog decides the application, not the page header
    application = application_hint or _section(page)[1]
    title = next((" ".join(w[4] for w in ws) for y, ws in L if 60 < y < 110 and ws[0][0] < 100), "")
    if not title or title.startswith("Designation"):
        title = prev_title          # continuation page: the family title is on the page before
    rows: List[Dict] = []
    warnings: List[str] = []
    heads = [k for k, (y, ws) in enumerate(L) if ws[0][4] == "Designation"]
    for h, k in enumerate(heads):
        y0 = L[k][0]
        end = L[heads[h + 1]][0] if h + 1 < len(heads) else 10_000
        body = [(y, ws) for y, ws in L if y0 < y < end]
        # grade columns: grade-like words in the header band (before the first designation row)
        first_row = next((y for y, ws in body if CODE_RE.match(ws[0][4]) and ws[0][0] < 80
                          and re.search(r"\d", ws[0][4])), None)
        if first_row is None:
            continue
        an_x = max((w[2] for y, ws in L if abs(y - y0) < 2 for w in ws if w[4] in ("AN°", "EPSR°", "D1", "S")), default=200)
        cols = sorted({(round(w[0], 1), w[4]) for y, ws in body if y < first_row - 3 for w in ws
                       if w[0] > an_x and GRADE_RE.match(w[4]) and w[4] not in NOT_GRADES})
        if not cols:
            if any(w[4] in MARKS for y, ws in body for w in ws):
                    warnings.append(f"{where}: insert table without grade columns; skipped")
            continue
        xs = [c[0] for c in cols]
        gap = min((b - a for a, b in zip(xs, xs[1:])), default=12)
        codes = [(y, ws) for y, ws in body if y >= first_row - 1 and ws[0][0] < 80 and CODE_RE.match(ws[0][4])]
        # the ANSI / inch designation under a row carries only inch dimensions (0.250); every other
        # code line is a row (metric dimensions 6,35, '-' placeholders, marks, or nothing)
        metric = [(y, ws) for y, ws in codes
                  if not (len(ws) > 1 and all(INCH_RE.match(w[4]) for w in ws[1:]))]
        for i, (cy, cws) in enumerate(metric):
            code = cws[0][4]
            nxt = metric[i + 1][0] if i + 1 < len(metric) else end
            ansi = next((ws[0][4] for y, ws in codes if cy < y < nxt and ws is not cws), "")
            marks = [w for y, ws in body if cy - 2 <= y < nxt - 2 for w in ws if w[4] in MARKS]
            re_mm = next((float(w[4].replace(",", ".")) for w in cws[1:2] if re.fullmatch(r"\d+(,\d+)?", w[4])), None)
            for m in marks:
                k2 = min(range(len(xs)), key=lambda j: abs(xs[j] - m[0]))
                if abs(xs[k2] - m[0]) > gap / 2 + 1:
                    warnings.append(f"{where}: {code}: mark at x={m[0]:.0f} under no grade column")
                    continue
                grade = cols[k2][1]
                iso_shape = re.match(r"^([A-Z]{4})\d", code)
                rows.append({
                    "brand": BRAND, "iso_code": code, "ansi_code": ansi,
                    "insert_shape": iso_shape.group(1) if iso_shape else "",
                    "chipbreaker": code.rsplit("-", 1)[1] if "-" in code else "",
                    "corner_radius_mm": re_mm if re_mm is not None and re_mm <= 25 else None,
                    "grade": grade, "iso_group": "", "recommendation": "",
                    "product_family": title, "application": application,
                    "insert_size": "", "dc_min_mm": None, "dc_max_mm": None,
                    "tool_families": [], "source": source, "page": page.number + 1,
                })
    return rows, warnings


def parse_seco_inserts(path: str, source: str, application_hint: str = "") -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    title = ""
    with pymupdf.open(path) as doc:
        for page in doc:
            r, w = parse_insert_page(page, source, application_hint, title)
            title = r[-1]["product_family"] if r else title
            rows += r
            warnings += w
    return rows, warnings


def link_cutters(rows: List[Dict], cutting: Iterable[Dict]) -> List[str]:
    """Fill tool_families for milling inserts from the cutting data.

    Seco's milling cutting data is printed per cutter family (R217/220.69-12) and names the insert
    it was set for (modifiers.recommended_insert, e.g. XOMX120408TR-MD13); the insert pages are per
    insert family (XO.X12). Every cutter whose cutting data names an insert of a family gets that
    whole family. Returns the cutter families no parsed insert could be linked to."""
    family_of = {r["iso_code"]: r["product_family"] for r in rows}
    cutters: Dict[str, set] = {}
    unlinked = set()
    for c in cutting:
        rec = (c.get("modifiers") or {}).get("recommended_insert")
        if not c.get("tool_family"):
            continue
        if rec in family_of:
            cutters.setdefault(family_of[rec], set()).add(c["tool_family"])
        else:
            unlinked.add(c["tool_family"])
    linked = {t for ts in cutters.values() for t in ts}
    # cutters whose cutting data names no insert: an insert family whose code is part of the cutter's
    # name (inserts "218.20" -> cutters R218.20-150, R218.20-250)
    # cutters whose cutting data names no insert, matched by name:
    #   insert family code in the cutter name: inserts "218.20" -> cutters R218.20-150, R218.20-250;
    #   cutter code at the start of the family: R335.14 -> "335.14 Insert: Corner rounding";
    #   cutter "SNHQ" -> families SNHQ11, SNHQ1203/1204 ...;
    #   round-insert cutters "335.25 Round 16" -> round families with size 16 (RP..16, RD..05/06/07 ...)
    families = {r["product_family"] for r in rows}
    for cutter in unlinked - linked:
        code = re.sub(r"^R", "", cutter)
        rnd = re.search(r"Round (\d+)$", cutter)
        for f in families:
            m = re.match(r"\d{3}\.\d{2}", f)
            sizes = re.findall(r"\d+", f.split("..", 1)[1]) if f.startswith("R") and ".." in f else []
            if (m and (re.search(rf"(?:^|[R/]){re.escape(m.group(0))}(?:\D|$)", cutter) or code.startswith(m.group(0))
                       and len(code) == 6)
                    or (re.fullmatch(r"[A-Z]{4}", cutter) and f.startswith(cutter))
                    or (re.fullmatch(r"R\d{3}\.\d{2}", cutter) and f.startswith(cutter + "-"))
                    or (rnd and any(int(x) == int(rnd.group(1)) for x in sizes))):
                cutters.setdefault(f, set()).add(cutter)
    linked = {t for ts in cutters.values() for t in ts}
    for r in rows:
        r["tool_families"] = sorted(cutters.get(r["product_family"], ()))
    return sorted(unlinked - linked)
