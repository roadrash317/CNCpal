"""Niagara Cutter (a Seco Tools company) end mill products, linked to their cutting data.

Source: "Niagara Cutter Solid Round Tooling Catalog & Technical Guide" (US). Every product table row
starts with the EDP order number and the product code:

    N15410   SCS638-0.500-D3-S.0-Z6   1/2  1/2  1-5/8  4  6  ALTIN  -  CYLINDRICAL

The product code follows the catalog's code key: <series>-<diameter>-<shape+length>-<tip>.<shank>-Z<flutes>,
the diameter as an inch decimal (0.500 = 1/2 in) or a metric 3-digit code (050 = 5 mm; 4 digits =
xx.xx mm). The diameter and flute count are read from the code; the EDP number goes in ansi_code.

Cutting data is printed per series (niagara_catalog: grade = the table's series names, "S638 / S638R /
SB638 / SBN638"). A product is linked to every cutting table that names its series; products whose
series has no cutting table (reamers, thread mills, drills, some end mill lines) are reported, not
stored. Only page text is read.
"""
import re
from typing import Dict, Iterable, List, Optional, Set, Tuple

import pymupdf

BRAND = "Seco Tools"           # Niagara's cutting data is stored under Seco Tools (niagara_catalog.BRAND)
LINE_RE = re.compile(r"^\s*(N\d{5})\s+([A-Z][A-Z0-9.]*-[A-Z0-9.\-]+)\s")
SUFFIXES = re.compile(r"\s+(?:PLUNGE MILLING|E2 LENGTH|COARSE PITCH|FINE PITCH)$")


def series_names(grade: str) -> Set[str]:
    """The series a cutting table names: "S638 / S638R / SB638" -> {S638, S638R, SB638}."""
    return {SUFFIXES.sub("", p.strip()) for p in re.split(r"\s*[/,]\s*", grade) if p.strip()}


def diameter_mm(code: str) -> Optional[float]:
    parts = code.split("-")
    if len(parts) < 2:
        return None
    d = parts[1]
    if re.fullmatch(r"\d*\.\d+", d):
        return round(float(d) * 25.4, 3)
    if re.fullmatch(r"\d{3}", d):
        return int(d) / 10
    if re.fullmatch(r"\d{4}", d):
        return int(d) / 100
    return None


def parse_products(path: str) -> List[Dict]:
    """(edp, code, page) for every product table row."""
    out, seen = [], set()
    with pymupdf.open(path) as doc:
        for page in doc:
            # words on one line, left to right
            words = sorted(page.get_text("words"), key=lambda w: (round(w[1]), w[0]))
            lines: List[List] = []
            for w in words:
                if lines and abs(lines[-1][0][1] - w[1]) < 2.5:
                    lines[-1].append(w)
                else:
                    lines.append([w])
            for ws in lines:
                ws.sort(key=lambda w: w[0])
                m = LINE_RE.match(" ".join(w[4] for w in ws[:2]) + " ")
                if m and m.group(1) not in seen:
                    seen.add(m.group(1))
                    out.append({"edp": m.group(1), "code": m.group(2), "page": page.number + 1})
    return out


def link_products(products: Iterable[Dict], catalogs: List[Dict[str, str]], source: str
                  ) -> Tuple[List[Dict], List[Dict]]:
    """catalogs: grade -> tool_family per cutting-data catalog, newest first; a series takes the tables of
    the newest catalog that prints it. Products sharing a code (coating variants) become one row with
    all their EDP numbers. Returns (insert rows, products with no cutting table)."""
    by_series: Dict[str, List[Tuple[str, str]]] = {}
    for cat in catalogs:
        found: Dict[str, List[Tuple[str, str]]] = {}
        for grade, family in cat.items():
            for s in series_names(grade):
                found.setdefault(s, []).append((grade, family))
        for s, tables in found.items():
            by_series.setdefault(s, tables)
    edps: Dict[str, List[str]] = {}
    for p in products:
        edps.setdefault(p["code"], []).append(p["edp"])
    rows, unlinked, done = [], [], set()
    for p in products:
        if p["code"] in done:
            continue
        done.add(p["code"])
        series = p["code"].split("-")[0]
        tables = by_series.get(series)
        d = diameter_mm(p["code"])
        if not tables or d is None:
            unlinked.append(p | {"series": series})
            continue
        z = re.search(r"-Z(\d+)", p["code"])
        for grade, family in tables:
            rows.append({"brand": BRAND, "iso_code": p["code"], "ansi_code": " / ".join(edps[p["code"]]), "insert_shape": "",
                         "chipbreaker": "", "corner_radius_mm": None, "grade": grade, "iso_group": "",
                         "recommendation": "", "product_family": f"Niagara {series}" + (f" · Z{z.group(1)}" if z else ""),
                         "application": "MILLING", "source": source, "page": p["page"], "insert_size": "",
                         "dc_min_mm": d, "dc_max_mm": d, "tool_families": [family]})
    return rows, unlinked
