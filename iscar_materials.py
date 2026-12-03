"""ISCAR material groups and their link to real materials, read from page text without an LLM.

ISCAR's cutting data is keyed on its material group number (1-38, "Material Group No.", based on
ISO 513 and VDI 3323). Two tables in the catalogs' Materials and Grades user guide describe them:

- "Material Groups": per group its ISO letter, material and condition, tensile strength and hardness.
- "Material Designation in Accordance with Selected Standards": about ten materials per page as
  columns, headed by their group number, with one band per standard (NF/AFNOR, AISI/ASTM/UNS, BS,
  DIN, Werkstoff = W.-Nr., EN, GOST, JIS, SS, UNE, UNI, ...). Bands are separated by horizontal
  rules; a cell can hold several designations separated by ";".

The W.-Nr. is the common key with the other brands (material_codes: ISCAR, scheme 'group').
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from material_xref import WNR_RE
from sandvik_catalog import _cx, _lines

BRAND = "ISCAR"
SCHEME = "group"
# band label (first word) -> our field; the AISI band also holds UNS numbers
STANDARDS = {"NF/AFNOR": "afnor", "AISI/ASM/": "aisi", "BS": "bs", "DIN": "din", "Werkstoff": "wnr", "EN": "en",
             "GOST": "gost", "JIS": "jis", "SS": "ss", "UNE": "une", "UNI": "uni", "IS": "is", "KS": "ks",
             "GB/YB/JB/": "gb"}
UNS_RE = re.compile(r"^[A-Z]\d{5}$")


def _bands(page: pymupdf.Page, top: float) -> List[float]:
    """y of the horizontal rules below the header (each table cell draws its own segment)."""
    ys = sorted({round(d["rect"].y0) for d in page.get_drawings()
                 if d["rect"].height < 1 and d["rect"].width > 30 and d["rect"].y0 > top})
    out: List[float] = []
    for y in ys:
        if not out or y - out[-1] > 4:
            out.append(y)
    return out


def _cells(text: str) -> List[str]:
    return [c.strip() for c in text.split(";") if c.strip()]


def parse_iscar_xref(path: str, source: str) -> Tuple[List[Dict], List[Dict], List[str]]:
    """Returns (materials, material_codes, warnings)."""
    materials: Dict[str, Dict] = {}
    codes: Dict[Tuple[str, str], Dict] = {}
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            if "Material Designation in Accordance" not in page.get_text():
                continue
            where = f"page {page.number + 1}"
            lines = _lines(page)
            hdr = next(((y, ws) for y, ws in lines if ws[0][4] == "Standards"), None)
            if not hdr or not all(re.fullmatch(r"\d{1,2}", w[4]) for w in hdr[1][1:]) or len(hdr[1]) < 2:
                warnings.append(f"{where}: group number header not found; skipped")
                continue
            cols = [(_cx(w), w[4]) for w in hdr[1][1:]]
            rules = _bands(page, hdr[0] + 2)
            if len(rules) < 5:
                warnings.append(f"{where}: only {len(rules)} band rules; skipped")
                continue
            words = [w for y, ws in lines if y > rules[0] for w in ws if w[0] > 60 and w[0] < 560]
            cells = [dict() for _ in cols]           # column -> field -> text
            for top, bottom in zip(rules, rules[1:]):
                inside = [w for w in words if top < (w[1] + w[3]) / 2 < bottom]
                label = next((w for w in sorted(inside, key=lambda w: (w[1], w[0])) if w[0] < 112), None)
                field = STANDARDS.get(label[4]) if label else None
                if not field:
                    continue
                label_x = max(w[2] for w in inside if w[0] < 112 and abs(w[0] - label[0]) < 15)
                for w in sorted(inside, key=lambda w: (round(w[1]), w[0])):
                    if w[0] <= label_x + 1:
                        continue                      # the label itself ("DIN", "(GERMANY)")
                    k = min(range(len(cols)), key=lambda c: abs(cols[c][0] - _cx(w)))
                    cells[k][field] = (cells[k].get(field, "") + " " + w[4]).strip()
            for (x, group), cell in zip(cols, cells):
                wnrs = [c for c in _cells(cell.get("wnr", "")) if WNR_RE.match(c)]
                aisi = _cells(cell.get("aisi", ""))
                names = {"din": "; ".join(_cells(cell.get("din", ""))),
                         "aisi": "; ".join(a for a in aisi if not UNS_RE.match(a)),
                         "uns": "; ".join(a for a in aisi if UNS_RE.match(a))}
                names |= {f: "; ".join(_cells(cell.get(f, ""))) for f in ("afnor", "bs", "en", "jis", "ss", "une", "uni")}
                for wnr in wnrs:
                    m = materials.setdefault(wnr, {"wnr": wnr})
                    for k, v in names.items():
                        if v and not m.get(k):
                            m[k] = v
                    prev = codes.get((group, wnr))
                    if prev is None:
                        codes[(group, wnr)] = {"brand": BRAND, "scheme": SCHEME, "code": group, "wnr": wnr, "note": "",
                                               "source": source, "page": page.number + 1}
            if not any(c.get("wnr") for c in cells) and any(cells):
                pass                                  # pages of non-German materials have no Werkstoff entries
    by_wnr: Dict[str, set] = {}
    for g, w in codes:
        by_wnr.setdefault(w, set()).add(g)
    multi = {w: sorted(gs, key=int) for w, gs in by_wnr.items() if len(gs) > 1}
    if multi:
        warnings.append(f"{len(multi)} W.-Nr. listed under more than one group (kept under each), e.g. "
                        f"{dict(list(multi.items())[:4])}")
    return list(materials.values()), list(codes.values()), warnings


ROW_HEADERS = {"AISI/SAE/": "aisi", "Werkstoff": "wnr", "DIN": "din", "BS": "bs", "AFNOR": "afnor", "SS": "ss",
               "UNI": "uni", "UNE": "une", "JIS": "jis", "GOST": "gost", "EN": "en"}


def parse_iscar_rows(path: str, source: str) -> Tuple[List[Dict], List[Dict], List[str]]:
    """The newer layout of the designation table (the threading catalog's user guide): one material per
    row, the group number in the first column, then one column per country's standard (AISI/SAE/UNS,
    Werkstoff, DIN, BS, AFNOR, SS, UNI, UNE, JIS, GOST, EN). Rows are separated by horizontal rules.
    It lists materials the column-layout table doesn't (304 as 1.4301, 17-4PH, Inconel 718).
    Returns (materials, material_codes, warnings) like parse_iscar_xref."""
    materials: Dict[str, Dict] = {}
    codes: Dict[Tuple[str, str], Dict] = {}
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "Material Group No." not in text or "Werkstoff" not in text or "Euronorm" not in text:
                continue
            where = f"page {page.number + 1}"
            words = page.get_text("words")
            wk = next(w for w in words if w[4] == "Werkstoff")
            heads = [(_cx(w), ROW_HEADERS[w[4]]) for w in words
                     if w[4] in ROW_HEADERS and (abs(w[1] - wk[1]) < 3 or w[4] == "AISI/SAE/")]
            if len(heads) < 6:
                warnings.append(f"{where}: column headers not found; skipped")
                continue
            group_right = min(w[0] for w in words if w[4] == "AISI/SAE/") - 2
            rules = _bands(page, wk[3] + 1)
            for top, bottom in zip(rules, rules[1:]):
                inside = sorted((w for w in words if top < (w[1] + w[3]) / 2 < bottom), key=lambda w: (round(w[1]), w[0]))
                group = next((w[4] for w in inside if w[2] <= group_right + 4 and re.fullmatch(r"\d{1,2}", w[4])), None)
                if not group:
                    continue
                cell: Dict[str, str] = {}
                for w in inside:
                    if w[2] <= group_right + 4:
                        continue
                    field = min(heads, key=lambda h: abs(h[0] - _cx(w)))[1]
                    cell[field] = (cell.get(field, "") + " " + w[4]).strip()
                wnrs = [c for c in _cells(cell.get("wnr", "")) if WNR_RE.match(c)]
                aisi = _cells(cell.get("aisi", ""))
                names = {"din": "; ".join(_cells(cell.get("din", ""))),
                         "aisi": "; ".join(a for a in aisi if not UNS_RE.match(a)),
                         "uns": "; ".join(a for a in aisi if UNS_RE.match(a))}
                names |= {f: "; ".join(_cells(cell.get(f, ""))) for f in ("afnor", "bs", "en", "jis", "ss", "une", "uni")}
                for wnr in wnrs:
                    m = materials.setdefault(wnr, {"wnr": wnr})
                    for k, v in names.items():
                        if v and not m.get(k):
                            m[k] = v
                    codes.setdefault((group, wnr), {"brand": BRAND, "scheme": SCHEME, "code": group, "wnr": wnr,
                                                    "note": "", "source": source, "page": page.number + 1})
    return list(materials.values()), list(codes.values()), warnings


# ---------------------------------------------------------------------------
# "Material Groups" (based on ISO 513 and VDI 3323)
# ---------------------------------------------------------------------------
def parse_iscar_groups(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    """One row per group number: ISO letter, material, condition, tensile strength, hardness.
    The material text spans several group rows; it is the text inside the horizontal rules that
    enclose the row."""
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "MATERIAL GROUPS" not in t or "VDI 3323" not in t:
                continue
            groups, warnings = _groups_page(page, source)
            if len(groups) >= 30:
                return groups, warnings
    return [], ["Material Groups table not found"]


def _groups_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """Columns: ISO | material | detail (<0.25% C) | condition | tensile | Kc1 | mc | HB | group No.
    Each column draws its own horizontal rules, starting at the column's left edge, so a cell is the
    space between two rules of its column. The ISO letter is centred in its block of material cells."""
    where = f"page {page.number + 1}"
    lines = _lines(page)
    hdr = next(((y, ws) for y, ws in lines if "Condition" in [w[4] for w in ws] and "No." in [w[4] for w in ws]), None)
    if not hdr:
        return [], [f"{where}: Material Groups header not found"]
    segs = [(round(d["rect"].x0), d["rect"].y0) for d in page.get_drawings()
            if d["rect"].height < 1 and d["rect"].width > 15 and d["rect"].y0 > hdr[0]]
    starts = sorted({x for x, y in segs if sum(1 for x2, _ in segs if abs(x2 - x) <= 1) >= 10})
    edges = []
    for x in starts:
        if not edges or x - edges[-1] > 3:
            edges.append(x)
    if len(edges) != 8:
        return [], [f"{where}: expected 8 ruled columns, found {edges}; skipped"]
    names = ["material", "detail", "condition", "tensile", "kc1", "mc", "hb", "no"]
    bounds = dict(zip(names, zip(edges, edges[1:] + [560])))
    rules = {n: sorted({y for x, y in segs if abs(x - bounds[n][0]) <= 3}) for n in names}
    words = [w for y, ws in lines if y > hdr[0] + 2 for w in ws if 40 < w[0] < 560]

    def cell(name: str, y: float) -> str:
        lo, hi = bounds[name]
        rs = rules[name]
        top = max((r for r in rs if r < y), default=hdr[0] + 2)
        bottom = min((r for r in rs if r > y), default=y + 8)
        ws = [w for w in words if lo - 2 <= w[0] < hi - 2 and top < (w[1] + w[3]) / 2 < bottom]
        return " ".join(w[4] for w in sorted(ws, key=lambda w: (round(w[1]), w[0])))

    rows = sorted((w for w in words if bounds["no"][0] <= w[0] and re.fullmatch(r"\d{1,2}", w[4])), key=lambda w: w[1])
    # ISO blocks: consecutive material cells; each letter is centred in its block
    letters = sorted(((w[1] + w[3]) / 2, w[4]) for w in words if w[4] in "PMKNSH" and len(w[4]) == 1 and w[0] < 55)
    mrules = [hdr[0] + 2] + sorted({y for rs in rules.values() for y in rs})   # any rule can end an ISO block
    iso_blocks, start = [], mrules[0]
    for k, (y, letter) in enumerate(letters):
        limit = letters[k + 1][0] if k + 1 < len(letters) else 1e9      # a block ends before the next letter
        end = min((r for r in mrules if y < r < limit), key=lambda r: abs((start + r) / 2 - y), default=None)
        if end is None:
            break
        iso_blocks.append((start, end, letter))
        start = end
    out, warnings = [], []
    for r in rows:
        y = (r[1] + r[3]) / 2
        iso = next((g for a, b, g in iso_blocks if a < y < b), "")
        if not iso:
            warnings.append(f"{where}: group {r[4]} has no ISO letter; skipped")
            continue
        name = " ".join(p for p in (cell("material", y), cell("detail", y), cell("condition", y)) if p)
        hard, hb, hrc = cell("hb", y), "", ""
        if hard.endswith("HRC"):
            hrc = hard.replace("HRC", "").strip()
        elif re.fullmatch(r"\d{2,3}", hard):
            hb = hard
        elif hard:
            name += f" ({hard})"              # e.g. "70 Shore D" for plastics
        out.append({"brand": BRAND, "scheme": SCHEME, "code": r[4], "name": f"{iso} {name}",
                    "tensile_mpa": cell("tensile", y), "hardness_hb": hb, "hardness_hrc": hrc, "source": source})
    return out, warnings
