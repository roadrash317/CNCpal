"""Read Sandvik Coromant ordering catalogs (text PDFs) without an LLM.

Two kinds of page are parsed, both by word position on the page:

* Insert pages: grade names across the top, grouped under ISO material letters
  (P M K N S H), one ISO insert code per row, and a star under each grade the
  insert is sold in (★ = recommended, ✩ = complementary).
* Cutting data pages: "Cutting speed recommendations, metric values" tables with
  one row per material (MC/CMC code, hardness) and a "start-mid-max" cutting
  speed for each grade at the "start-mid-max" feed printed under the grade.

Images are never read; only the page text is used.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

BRAND = "Sandvik Coromant"

ISO_GROUPS = set("PMKNSH")
# Insert grade as printed in insert-table headers, e.g. 4325, H13A, S05F, CB7015, CD10, GC1125
GRADE_RE = re.compile(r"^(?:GC|CT|CB|CC|CD)?\d{2,4}[A-Z]?$|^H1\dA$|^S05F$|^H10F?$|^[A-Z]{1,2}\d{2,4}[A-Z]?$")
# ISO turning insert code: CNMG 12 04 08-WM, DCMT 11 T3 04-PF, VBMT 16 04 04-MM, RCMX 32 09 M0
ISO_CODE_RE = re.compile(r"^([A-Z]{4}) (\d{2}) ([0-9T]\d|\d[0-9T]) (\w{2}(?:[-\w]*)?)$")
TRIPLE_RE = re.compile(r"^\d*\.?\d+-\d*\.?\d+-\d*\.?\d+$")
MC_RE = re.compile(r"^[PMKNSH]\d+\.\d+\.[A-Z]\.[A-Z]{2}$")
CMC_RE = re.compile(r"^\d{2}\.\d{1,3}$")
STARS = {"★": "recommended", "✩": "complementary"}

Word = Tuple[float, float, float, float, str]  # x0, y0, x1, y1, text


def _lines(page: pymupdf.Page, tol: float = 2.5) -> List[Tuple[float, List[Word]]]:
    """Group words into visual lines (by y), each sorted left to right."""
    width = page.rect.width
    # Drop the A-H chapter tabs printed in the page margins; they land on random table rows.
    words = sorted((w[:5] for w in page.get_text("words")
                    if not (len(w[4]) == 1 and w[4] in "ABCDEFGH" and (w[0] < 25 or w[0] > width - 30))),
                   key=lambda w: (w[1], w[0]))
    lines: List[Tuple[float, List[Word]]] = []
    for w in words:
        if lines and abs(w[1] - lines[-1][0]) <= tol:
            lines[-1][1].append(w)
        else:
            lines.append((w[1], [w]))
    return [(y, sorted(ws, key=lambda w: w[0])) for y, ws in lines]


def _cx(w: Word) -> float:
    return (w[0] + w[2]) / 2


def _nearest(x: float, columns: List[Tuple[float, str]], tol: float) -> Optional[str]:
    best = min(columns, key=lambda c: abs(c[0] - x), default=None)
    return best[1] if best and abs(best[0] - x) <= tol else None


def _page_title(lines) -> str:
    """Section name printed at the top of the page, e.g. 'GENERAL TURNING'."""
    for y, ws in lines[:4]:
        text = " ".join(w[4] for w in ws if len(w[4]) > 1 and w[4] not in ("Inserts", "Cutting", "data", "Tools", "tools", "Holders"))
        if text.isupper() and len(text) > 3:
            return text
    return ""


# ---------------------------------------------------------------------------
# Insert pages
# ---------------------------------------------------------------------------
def _split_stars(ws: List[Word]) -> List[Word]:
    """Some stars are glued to the next word ('★CNGA433S0630B'); split them off."""
    out: List[Word] = []
    for w in ws:
        t = w[4]
        if len(t) > 1 and t[0] in STARS:
            out.append((w[0], w[1], w[0] + 5, w[3], t[0]))
            out.append((w[0] + 5, w[1], w[2], w[3], t[1:]))
        else:
            out.append(w)
    return out


def _is_code_header(ws: List[Word]) -> Optional[float]:
    """x of the code column if this line is an insert table header ('ISO CODE' or 'Ordering code')."""
    texts = [w[4] for w in ws]
    for k in range(len(texts) - 1):
        if texts[k] in ("ISO", "Ordering") and texts[k + 1].upper() == "CODE":
            return ws[k][0]
    return None


def parse_insert_page(page: pymupdf.Page, source: str) -> List[Dict]:
    lines = [(y, _split_stars(ws)) for y, ws in _lines(page)]
    rows: List[Dict] = []
    application = _page_title(lines)
    family = ""
    for y, ws in lines[:8]:
        t = " ".join(w[4] for w in ws).replace("®", "")
        if (" insert" in t or " tool for " in t) and len(t) < 90 and not t.startswith(("Inserts", "Cutting")):
            family = t.strip()
            break

    headers = [(idx, x) for idx, (y, ws) in enumerate(lines) if (x := _is_code_header(ws)) is not None]
    for h, (idx, code_x) in enumerate(headers):
        y, ws = lines[idx]
        ansi_x = next((w[0] for w in ws if w[4] == "ANSI"), 10_000)
        prev_y = lines[headers[h - 1][0]][0] if h else -1
        band = [l for l in lines if max(prev_y + 1, y - 50) <= l[0] <= y + 1]
        grade_cols = sorted((_cx(w), w[4]) for _, bw in band for w in bw
                            if code_x < w[0] < ansi_x and GRADE_RE.match(w[4]) and not w[4].isalpha())
        group_labels = sorted((_cx(w), w[4]) for _, bw in band for w in bw
                              if w[4] in ISO_GROUPS and code_x < w[0] < ansi_x)
        if len(grade_cols) < 1:
            continue
        col_group = _assign_groups(grade_cols, group_labels)
        first_grade_x = grade_cols[0][0] - 6

        end = headers[h + 1][0] if h + 1 < len(headers) else len(lines)
        body = lines[idx + 1:end]
        codes = []  # (y, code, ansi)
        for by, bw in body:
            parts = [w for w in bw if code_x - 6 <= w[0] < first_grade_x and w[4] not in STARS]
            if not parts or abs(parts[0][0] - code_x) > 6:
                continue
            code = " ".join(w[4] for w in parts)
            if not (re.search(r"[A-Z]", code) and re.search(r"\d", code) and len(code.replace(" ", "")) >= 6):
                continue
            if " " in code and not ISO_CODE_RE.match(code):
                continue
            ansi = " ".join(w[4] for w in bw if w[0] >= ansi_x - 6 and w[4] not in STARS)
            codes.append((by, code, ansi))
        if not codes:
            continue
        for by, bw in body:
            stars = [w for w in bw if w[4] in STARS]
            if not stars:
                continue
            code = min(codes, key=lambda c: abs(c[0] - by))
            if abs(code[0] - by) > 8:
                continue
            for s_ in stars:
                col = min(range(len(grade_cols)), key=lambda c: abs(grade_cols[c][0] - _cx(s_)))
                if abs(grade_cols[col][0] - _cx(s_)) > 5:
                    continue
                iso_code = code[1]
                rows.append({
                    "brand": BRAND,
                    "iso_code": iso_code,
                    "ansi_code": code[2],
                    "insert_shape": iso_code[:4] if ISO_CODE_RE.match(iso_code) else "",
                    "chipbreaker": iso_code.rsplit("-", 1)[1] if "-" in iso_code else "",
                    "corner_radius_mm": _corner_radius(iso_code),
                    "grade": _normalize_grade(grade_cols[col][1]),
                    "iso_group": col_group[col],
                    "recommendation": STARS[s_[4]],
                    "product_family": family,
                    "application": application,
                    "source": source,
                    "page": page.number + 1,
                })
    return rows


def _assign_groups(grade_cols, group_labels) -> List[str]:
    """Each ISO letter is centred over its run of grade columns; walk left to right."""
    groups = [""] * len(grade_cols)
    if not group_labels:
        return groups
    start = 0
    for label_x, letter in group_labels:
        if start >= len(grade_cols):
            break
        # The run is centred on the label: it ends at 2*label_x - first column x.
        end_x = 2 * label_x - grade_cols[start][0] + 2
        k = start
        while k < len(grade_cols) and grade_cols[k][0] <= end_x:
            groups[k] = letter
            k += 1
        start = k
    return groups


def _corner_radius(iso_code: str) -> Optional[float]:
    m = re.match(r"^[A-Z]{4} \w{2} \w{2} (\d{2})", iso_code)
    return int(m.group(1)) / 10 if m else None


def _normalize_grade(g: str) -> str:
    """Insert tables print bare numbers ('4325', '6190', '650'); cutting-data tables print the
    full name ('GC4325', 'CC6190', 'CC650'). Store the full name so the two tables join."""
    if re.fullmatch(r"[1-4]\d{3}", g):
        return f"GC{g}"          # coated carbide
    if re.fullmatch(r"5\d{3}|5\d{2}", g):
        return f"CT{g}"          # cermet (CT5015, CT525)
    if re.fullmatch(r"6\d{3}|6\d{2}", g):
        return f"CC{g}"          # ceramic (CC6190, CC650)
    if re.fullmatch(r"7\d{3}", g):
        return f"CB{g}"          # CBN
    return g


# ---------------------------------------------------------------------------
# Cutting data pages
# ---------------------------------------------------------------------------
RANGE_RE = re.compile(r"^\d*\.?\d+(?:-\d*\.?\d+){1,2}$")   # 0.1-0.4-0.8 or 0.05-0.5
FULL_GRADE_RE = re.compile(r"^(?:GC\d{4}|CT\d{3,4}|CC\d{3,4}|CB\d{2,4}|CD\d{2,4}|H1\dA|H10F?|S05F|N\d{2}\w?|GC\d{3}[A-Z]?)$")


def _range(text: str) -> List[float]:
    return [float(v) for v in text.split("-")]


NOMINAL_RANGE_RE = re.compile(r"^\((\d+)-(\d+)\)\d?\)?$")   # "(2500-250)1)" after a nominal speed


def _join_split_ranges(ws: List[Word]) -> List[Word]:
    """Some pages split '(1900-190)' into '(1900', '-', '190)'; join them back into one word."""
    out: List[Word] = []
    k = 0
    while k < len(ws):
        if (k + 2 < len(ws) and re.fullmatch(r"\(\d+", ws[k][4]) and ws[k + 1][4] == "-"
                and re.fullmatch(r"\d+\)\d?\)?", ws[k + 2][4])):
            a, c = ws[k], ws[k + 2]
            out.append((a[0], a[1], c[2], c[3], f"{a[4]}-{c[4]}"))
            k += 3
        else:
            out.append(ws[k])
            k += 1
    return out


def _value_cells(ws: List[Word], min_x: float) -> List[Tuple[float, str, object]]:
    """Speed cells on a row, left to right: (x centre, kind, value).

    kind 'range'   -> [v1, v2(, v3)] speeds at the min(/mid)/max feed, e.g. 650-540-440
    kind 'nominal' -> (speed, lo, hi) e.g. '2 000 (2500-250)1)': start at 2000 m/min, valid
                      250-2500 m/min for all feeds in the range (used for aluminium / non-ferrous)
    kind 'dash'    -> no recommendation for that grade
    """
    cells: List[Tuple[float, str, object]] = []
    pending: List[Word] = []          # number words before a "(hi-lo)" token, e.g. "2", "000"
    ws = _join_split_ranges([w for w in ws if w[0] >= min_x])
    for w in ws:
        t = w[4]
        m = NOMINAL_RANGE_RE.match(t)
        if m and pending:
            nominal = float("".join(p[4] for p in pending))
            a, b = float(m.group(1)), float(m.group(2))
            cells.append(((pending[0][0] + w[2]) / 2, "nominal", (nominal, min(a, b), max(a, b))))
            pending = []
        elif re.fullmatch(r"\d{1,4}", t) and (not pending or (len(t) == 3 and w[0] - pending[-1][2] < 6)):
            pending.append(w)
        elif RANGE_RE.match(t):
            cells.append((_cx(w), "range", _range(t)))
            pending = []
        elif t == "-":
            cells.append((_cx(w), "dash", None))
            pending = []
        else:
            pending = []
    return cells


def _parse_cutting_sections(page: pymupdf.Page) -> List[Dict]:
    """Split a metric cutting-speed page into sections (one per ISO group table)."""
    lines = _lines(page)
    sections: List[Dict] = []
    sec: Optional[Dict] = None
    category = ""
    last_was_category = False
    for y, ws in lines:
        texts = [w[4] for w in ws]
        starts_iso = len(texts) >= 2 and texts[0] == "ISO" and texts[1] in ISO_GROUPS
        has_grades = any(FULL_GRADE_RE.match(t) for t in texts)
        # A continuation page (right-hand half of a spread) has no "ISO X" line; a new table starts at
        # its TOUGHNESS/WEAR banner or, if there is none, at its row of grade names.
        starts_cont = (("TOUGHNESS" in texts or "WEAR" in texts or has_grades)
                       and not starts_iso and (sec is None or sec["rows"]))
        if starts_iso or starts_cont:
            sec = {"group": texts[1] if starts_iso else "", "grades": [], "feeds": {}, "rows": [],
                   "kc_x": None, "hb_x": None, "vc_x": None}
            sections.append(sec)
            category = ""
            if starts_iso:
                continue
        if sec is None:
            continue
        for w in ws:
            if FULL_GRADE_RE.match(w[4]):
                sec["grades"].append((_cx(w), w[4]))
        if "N/mm2" in texts:
            sec["kc_x"] = next(_cx(w) for w in ws if w[4] == "N/mm2")
            sec["hb_x"] = next((_cx(w) for w in ws if w[4] == "HB"), None)
            if "Cutting" in texts:
                sec["vc_x"] = next(w[0] for w in ws if w[4] == "Cutting")
            continue
        first = ws[0][4]
        has_code = bool(MC_RE.match(first) or (CMC_RE.match(first) and ws[0][0] < 90))
        if has_code and not sec["grades"] and len(sections) > 1 and sec["group"]:
            # Some tables (e.g. threading ISO N) print no header of their own and reuse the
            # grade/speed columns of the table above them on the same page.
            above = sections[-2]
            for k in ("grades", "kc_x", "hb_x", "vc_x"):
                sec[k] = above[k]
            sec["feeds"] = dict(above["feeds"])
        min_x = (sec["vc_x"] - 15) if sec["vc_x"] else 0
        ranges = [w for w in ws if RANGE_RE.match(w[4]) and w[0] >= min_x]
        cells = _value_cells(ws, min_x)
        if ranges and sec["grades"] and not sec["feeds"] and not has_code:
            for w in ranges:
                g = _nearest(_cx(w), sec["grades"], 25)
                if g:
                    sec["feeds"][g] = _range(w[4])
            continue
        # Material category headings ("Aluminum alloys" / "Wrought/wrought and") sit in the material
        # column with no code and no speeds; they can wrap over two lines.
        if not has_code and not cells and 90 < ws[0][0] < 200 and not has_grades and "N/mm2" not in texts:
            category = f"{category} {' '.join(texts)}" if last_was_category else " ".join(texts)
            last_was_category = True
            continue
        # Threading tables give a single cutting speed per grade and no feed (feed = thread pitch).
        single_vc = not sec["feeds"] and bool(sec["vc_x"]) and bool(sec["grades"])
        if not sec["feeds"] and not single_vc:
            continue
        if has_code:
            last_was_category = False
            mc = first if MC_RE.match(first) else ""
            cmc = next((w[4] for w in ws if CMC_RE.match(w[4]) and 60 < w[0] < 95), "")
            desc = " ".join(w[4] for w in ws if 90 < w[0] < ((sec["kc_x"] or 260) - 25))
            hb, hardness_note = _hardness(ws, sec["hb_x"])
            # A heading like "Titanium alloys2) Rm3)" says the hardness column holds tensile strength.
            if hb is not None and re.search(r"\bRm\d?\)?", category):
                hb, hardness_note = None, f"{hb:g} Rm (tensile strength, MPa)"
            clean_cat = re.sub(r"\s*\bRm\d?\)|(?<=[a-z])\d\)", "", category).strip()
            material = f"{clean_cat}: {desc.strip()}" if clean_cat else desc.strip()
            row = {"mc": mc, "cmc": cmc, "material": material.strip(": "),
                   "kc1": _num_near(ws, sec["kc_x"]), "hb": hb, "hardness_note": hardness_note, "values": {}}
        elif cells and not any(re.search(r"[A-Za-z]{3}", t) for t in texts):
            row = {"mc": None, "values": {}}  # continuation-page row: values only
        else:
            continue
        if single_vc:
            for w in ws:
                if w[0] >= min_x and re.fullmatch(r"\d{2,4}", w[4]):
                    g = _nearest(_cx(w), sec["grades"], 25)
                    if g:
                        row["values"][g] = [float(w[4])]
        else:
            for cx, kind, val in cells:
                g = _nearest(cx, sec["grades"], 25)
                if not g or g not in sec["feeds"] or kind == "dash":
                    continue
                row["values"][g] = val if kind == "range" else {"nominal": val}
        sec["rows"].append(row)
    return [s for s in sections if s["rows"]]


def _emit(sections: List[Dict], meta: Dict) -> List[Dict]:
    out = []
    for sec in sections:
        for r in sec["rows"]:
            if not r.get("mc") and not r.get("cmc"):
                continue
            for grade, vc in r["values"].items():
                fn = sec["feeds"].get(grade)
                if isinstance(vc, dict):         # nominal speed valid across the whole feed range
                    nominal, lo_vc, hi_vc = vc["nominal"]
                    out.append(_base_row(sec, r, meta, grade) | {
                        "fn_min_mm_rev": fn[0], "fn_mid_mm_rev": fn[1] if len(fn) == 3 else None,
                        "fn_max_mm_rev": fn[-1],
                        "vc_at_fn_min_m_min": nominal, "vc_at_fn_mid_m_min": nominal, "vc_at_fn_max_m_min": nominal,
                        "modifiers": _mods(r, {"vc_range_m_min": [lo_vc, hi_vc],
                                               "speed_note": "start value; valid for all feeds in the feed range"}),
                    })
                    continue
                if fn is None and len(vc) == 1:
                    fn = [None]          # threading: feed is the thread pitch
                if fn is None or len(fn) != len(vc):
                    continue
                lo, hi = 0, len(fn) - 1
                out.append({
                    "brand": BRAND, "grade": grade, "catalog_number": "",
                    "iso_group": sec["group"] or (r["mc"][:1] if r["mc"] else ""),
                    "material_code": r["mc"], "cmc_no": r["cmc"], "material": r["material"],
                    "hardness_hb": r["hb"], "kc1_n_mm2": r["kc1"],
                    "application": meta["application"],
                    "fn_min_mm_rev": fn[lo] if len(fn) > 1 else None,
                    "fn_mid_mm_rev": fn[1] if len(fn) == 3 else None,
                    "fn_max_mm_rev": fn[hi] if len(fn) > 1 else None,
                    "vc_at_fn_min_m_min": vc[lo] if len(vc) > 1 else None,
                    "vc_at_fn_mid_m_min": vc[1] if len(vc) == 3 else (vc[0] if len(vc) == 1 else None),
                    "vc_at_fn_max_m_min": vc[hi] if len(vc) > 1 else None,
                    "modifiers": ({"feed_note": "feed = thread pitch"} if len(vc) == 1 else
                                  {"feed_note": "hex (max chip thickness) ≈ fn"}) | {"coolant": "with cutting fluid"}
                                 | ({"hardness": r["hardness_note"]} if r.get("hardness_note") else {}),
                    "source": meta["source"], "page": meta["page"],
                })
    return out


def _base_row(sec: Dict, r: Dict, meta: Dict, grade: str) -> Dict:
    return {
        "brand": BRAND, "grade": grade, "catalog_number": "",
        "iso_group": sec["group"] or (r["mc"][:1] if r["mc"] else ""),
        "material_code": r["mc"], "cmc_no": r["cmc"], "material": r["material"],
        "hardness_hb": r["hb"], "kc1_n_mm2": r["kc1"], "application": meta["application"],
        "source": meta["source"], "page": meta["page"],
    }


def _mods(r: Dict, extra: Dict) -> Dict:
    return {"feed_note": "hex (max chip thickness) ≈ fn", "coolant": "with cutting fluid"} | extra | (
        {"hardness": r["hardness_note"]} if r.get("hardness_note") else {})


def is_metric_cutting_page(text: str) -> bool:
    return "Cutting speed recommendations, metric values" in text.replace("\n", " ")


def _hardness(ws: List[Word], x: Optional[float]) -> Tuple[Optional[float], str]:
    """Hardness column is Brinell (HB) unless the number is followed by a unit such as
    'HRC' (hardened steel) or 'Rm' (tensile strength, MPa, used for titanium)."""
    if x is None:
        return None, ""
    for k, w in enumerate(ws):
        if abs(_cx(w) - x) > 15:
            continue
        glued = re.fullmatch(r"(\d+)(HRC|HV)", w[4])          # e.g. "45HRC"
        if glued:
            return None, f"{glued.group(1)} {glued.group(2)}"
        if re.fullmatch(r"\d+(\.\d+)?", w[4]):
            unit = ws[k + 1][4] if k + 1 < len(ws) and ws[k + 1][0] - w[2] < 8 else ""
            if unit in ("HRC", "Rm", "HV"):
                return None, f"{w[4]} {unit}" + (" (tensile strength, MPa)" if unit == "Rm" else "")
            return float(w[4]), ""
    return None, ""


def _num_near(ws: List[Word], x: Optional[float], tol: float = 15) -> Optional[float]:
    if x is None:
        return None
    for w in ws:
        if abs(_cx(w) - x) <= tol and re.fullmatch(r"\d+(\.\d+)?", w[4]):
            return float(w[4])
    return None


# ---------------------------------------------------------------------------
def parse_catalog(path: str, source: str) -> Tuple[List[Dict], List[Dict], List[str]]:
    """Returns (insert rows, cutting data rows, warnings)."""
    inserts: List[Dict] = []
    cutting: List[Dict] = []
    warnings: List[str] = []
    prev: Optional[Tuple[List[Dict], Dict]] = None   # sections + meta of the last metric page
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "★" in text or "✩" in text:
                inserts += parse_insert_page(page, source)
            # Right-hand pages of a spread repeat only "Cutting data <APPLICATION>" in the header,
            # not "metric values"; treat them as metric when they follow a metric page directly.
            continues_metric = (prev is not None and prev[1]["page"] == page.number and "Cutting data" in text
                                and "inch values" not in text and "metric values" not in text)
            if not (is_metric_cutting_page(text) or continues_metric):
                continue
            meta = {"application": _page_title(_lines(page)), "source": source, "page": page.number + 1}
            sections = _parse_cutting_sections(page)
            has_codes = any(r["mc"] or r.get("cmc") for s_ in sections for r in s_["rows"])
            if has_codes:
                if prev:
                    cutting += _emit(*prev)
                prev = (sections, meta)
                continue
            # Continuation page: more grade columns for the facing page's material rows.
            if not prev or not sections:
                warnings.append(f"page {page.number + 1}: cutting-speed table in an unrecognised layout; skipped")
                continue
            psecs = prev[0]
            # Tables pair up in order; the continuation page may stop early (e.g. no H columns),
            # but every paired table must have exactly the same number of material rows.
            if len(sections) > len(psecs) or any(len(a["rows"]) != len(b["rows"]) for a, b in zip(sections, psecs)):
                warnings.append(f"page {page.number + 1}: rows don't line up with page {prev[1]['page']}; skipped")
                continue
            for a, b in zip(sections, psecs):
                b["feeds"].update(a["feeds"])
                for ra, rb in zip(a["rows"], b["rows"]):
                    rb["values"].update(ra["values"])
        if prev:
            cutting += _emit(*prev)
    return inserts, cutting, warnings
