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

ISO_GROUPS = set("PMKNSHO")
# Insert grade as printed in insert-table headers, e.g. 4325, H13A, S05F, CB7015, CD10, GC1125
# 2026 solid carbide grades: X2BM, M2BM, P2BM, N1PR, T2CH, X1AH (letter, digit, two letters)
GRADE_RE = re.compile(r"^(?:GC|CT|CB|CC|CD)?\d{2,4}[A-Z]?$|^H1\dA$|^S05F$|^H10F?$|^[A-Z]{1,2}\d{2,4}[A-Z]?$"
                      r"|^[A-Z]\d[A-Z]{2}$")
# ISO turning insert code: CNMG 12 04 08-WM, DCMT 11 T3 04-PF, VBMT 16 04 04-MM, RCMX 32 09 M0
ISO_CODE_RE = re.compile(r"^([A-Z]{4}) (\d{2}) ([0-9T]\d|\d[0-9T]) (\w{2}(?:[-\w]*)?)$")
TRIPLE_RE = re.compile(r"^\d*\.?\d+-\d*\.?\d+-\d*\.?\d+$")
# MC material code, e.g. P1.1.Z.AN. Some tables misprint it without the third dot ("M1.0C.PH").
MC_RE = re.compile(r"^[PMKNSHO]\d+\.\d+\.?[A-Z]\.[A-Z]{2}$")


def _normalize_mc(code: str) -> str:
    return re.sub(r"^([A-Z]\d+\.\d+)([A-Z]\.)", r"\1.\2", code)
CMC_RE = re.compile(r"^\d{2}\.\d{1,3}$")
# 2023 catalogs: ★ = recommended, ✩ = complementary. 2026 catalogs: ● = first choice, ○ = good choice,
# stored the same way. The 2023 catalogs print no ●/○, so the two never mix.
STARS = {"★": "recommended", "✩": "complementary", "●": "recommended", "○": "complementary"}
STAR_CHARS = set(STARS)

Word = Tuple[float, float, float, float, str]  # x0, y0, x1, y1, text


DASHES = {"\uf02d": "-", "\u2013": "-", "\u2212": "-", "\u2010": "-", "\u2011": "-",
          # Symbol-font private-use characters used in some tables
          "\uf061": "α", "\uf062": "β", "\uf067": "γ", "\uf064": "δ", "\uf06d": "μ", "\uf02b": "+",
          "\uf0b0": "°", "\uf0b1": "±", "\uf0a3": "≤", "\uf0b3": "≥", "\uf03c": "<", "\uf03e": ">"}


def _words(page: pymupdf.Page) -> List[Word]:
    """Words built from character boxes.

    PyMuPDF's own word list silently drops the Symbol-font minus (U+F02D) used in some tables,
    turning "375-340-280" into "375340280". Building words from the characters keeps it; en
    dashes and minus signs become "-", and ranges spaced out as "0.1 - 0.15 - 0.2" are rejoined.
    """
    words: List[Word] = []
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            cur: List = []
            def flush():
                if cur:
                    t = "".join(c for c, _ in cur).strip()
                    if t:
                        x0 = cur[0][1][0]; x1 = cur[-1][1][2]
                        y0 = min(bb[1] for _, bb in cur); y1 = max(bb[3] for _, bb in cur)
                        words.append((x0, y0, x1, y1, t))
                cur.clear()
            for sp in l["spans"]:
                for ch in sp["chars"]:
                    c = DASHES.get(ch["c"], ch["c"])
                    if c.isspace() or c == "\u200b":
                        flush(); continue
                    if c in STAR_CHARS:      # each availability mark is its own word, even when they touch
                        flush(); cur.append((c, ch["bbox"])); flush(); continue
                    if cur and ch["bbox"][0] - cur[-1][1][2] > 1.2:
                        flush()
                    cur.append((c, ch["bbox"]))
            flush()
    return _join_spaced_ranges(sorted(words, key=lambda w: (round(w[1]), w[0])))


_PARTIAL_RANGE = re.compile(r"^\d*\.?\d+(?:-(?:\d*\.?\d+)?)*$|^-$|^-\d*\.?\d+(?:-\d*\.?\d+)*$")


def _join_spaced_ranges(words: List[Word]) -> List[Word]:
    """Merge '0.1', '-', '0.15', '-', '0.2' (or '0.1-', '0.2-0.3') on one line into '0.1-0.15-0.2'."""
    out: List[Word] = []
    for w in words:
        if out:
            prev = out[-1]
            joined = prev[4] + w[4]
            same_line = abs(prev[1] - w[1]) < 2.5 and 0 <= w[0] - prev[2] < 4.5
            dash_involved = prev[4].endswith("-") or w[4].startswith("-")
            if same_line and dash_involved and _PARTIAL_RANGE.match(prev[4]) and _PARTIAL_RANGE.match(w[4]) \
                    and re.fullmatch(r"\d*\.?\d+(?:-\d*\.?\d+)*-?", joined):
                out[-1] = (prev[0], min(prev[1], w[1]), w[2], max(prev[3], w[3]), joined)
                continue
        out.append(w)
    return out


def _lines(page: pymupdf.Page, tol: float = 2.5) -> List[Tuple[float, List[Word]]]:
    """Group words into visual lines (by y), each sorted left to right."""
    width = page.rect.width
    # Drop the chapter tabs (single letters A-Z) printed in the page margins; they land on random
    # table rows.
    words = sorted((w for w in _words(page)
                    if not (len(w[4]) == 1 and w[4].isupper() and w[4].isalpha()
                            and (w[0] < 25 or w[0] > width - 30))),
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
    """Section name printed in the running header at the top of the page, e.g. 'GENERAL TURNING',
    'PARTING AND GROOVING', 'MILLING'. Only the capitalised words of the header line are used,
    so 'Face milling tools MILLING' gives 'MILLING'."""
    for y, ws in lines[:3]:
        if y > 25:
            break
        caps = [w[4] for w in ws if len(w[4]) > 1 and w[4].isupper() and w[4].isalpha()]
        if caps and len(" ".join(caps)) > 3:
            return " ".join(caps)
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


# 2026 catalogs head each page with a mixed-case section name instead of a capitalised one,
# e.g. "Groove milling tools | CoroMill 331", "Parting and grooving tools | CoroCut 2",
# "Tapping tools | CoroTap 300". First match wins, so "Groove milling" is MILLING, not grooving.
HEADER_APPLICATIONS = [
    ("milling", "MILLING"),
    ("parting", "PARTING AND GROOVING"), ("grooving", "PARTING AND GROOVING"), ("corocut", "PARTING AND GROOVING"),
    ("drilling", "DRILLING"), ("tapping", "TAPPING"), ("reaming", "REAMING"), ("boring", "BORING"),
    ("threading", "THREAD TURNING"), ("thread turning", "THREAD TURNING"), ("turning", "GENERAL TURNING"),
]


def _application_from_header(lines) -> str:
    header = " ".join(w[4] for y, ws in lines[:4] if y < 45 for w in ws).lower()
    return next((app for key, app in HEADER_APPLICATIONS if key in header), "")


def parse_insert_page(page: pymupdf.Page, source: str) -> List[Dict]:
    lines = [(y, _split_stars(ws)) for y, ws in _lines(page)]
    rows: List[Dict] = []
    application = _page_title(lines) or _application_from_header(lines)
    family = ""
    if not _page_title(lines):
        # 2026 catalogs: the running header is a section name ("Tapping tools | CoroTap 200"); the
        # product is the page title under it, sometimes on two lines
        # ("CoroMill Plura, solid carbide end mill for heavy duty" / "milling").
        title = [w[4] for y, ws in lines if 55 <= y <= 100 for w in ws]
        if title and title[0].startswith(("Coro", "T-Max", "Silent", "Prime", "M670")):
            family = re.sub(r"\s+", " ", " ".join(title).replace("®", "").replace("™", "")).strip()
    for y, ws in ([] if family else lines[:8]):
        t = " ".join(w[4] for w in ws).replace("®", "")
        if (" insert" in t or " tool for " in t) and len(t) < 90 and not t.startswith(("Inserts", "Cutting")):
            family = t.strip()
            break
    if not family:
        # Otherwise the product name is the line just under the running header,
        # e.g. "CoroDrill 870 drill tip", "CoroMill 327 solid-carbide head for grooving".
        for y, ws in lines[:6]:
            t = " ".join(w[4] for w in ws).replace("®", "").strip()
            if 25 <= y <= 45 and len(ws) >= 2 and len(t) < 90:
                family = t
                break

    headers = [(idx, x) for idx, (y, ws) in enumerate(lines) if (x := _is_code_header(ws)) is not None]
    for h, (idx, code_x) in enumerate(headers):
        y, ws = lines[idx]
        ansi_x = next((w[0] for w in ws if w[4] == "ANSI"), 10_000)
        # Drill inserts: insert size (INSUC, e.g. "01C") and, for drill tips, the drill diameter DC
        insuc_x = next((_cx(w) for w in ws if w[4] == "INSUC" and w[0] < code_x), None)
        dc_x = next((_cx(w) for w in ws if w[4] == "DC" and w[0] < code_x), None)
        prev_y = lines[headers[h - 1][0]][0] if h else -1
        band = [l for l in lines if max(prev_y + 1, y - 50) <= l[0] <= y + 1]
        grade_cols = sorted((_cx(w), w[4]) for _, bw in band for w in bw
                            if code_x < w[0] < ansi_x and GRADE_RE.match(w[4]) and not w[4].isalpha())
        # ISO letters come from the one line that holds most of them; a lone "S" elsewhere in the
        # header is a dimension (insert thickness), not ISO group S.
        letter_lines = [[w for w in bw if w[4] in ISO_GROUPS and code_x < w[0] < ansi_x] for _, bw in band]
        best = max(letter_lines, key=len, default=[])
        if len(best) < 2:
            # a table for one group has a header line holding just that letter
            alone = [bw for _, bw in band if len(bw) == 1 and bw[0][4] in ISO_GROUPS and code_x < bw[0][0] < ansi_x]
            best = alone[-1] if alone else []
        label_words = sorted(best, key=_cx)
        group_labels = [(_cx(w), w[4]) for w in label_words]
        if len(grade_cols) < 1:
            continue
        col_group = (_groups_from_cells(page, grade_cols, label_words)
                     or _groups_from_rules(page, grade_cols, label_words)
                     or _groups_from_cells(page, grade_cols, label_words, tall=True))
        if col_group is None and label_words:
            # No coloured cells or group rules to go by. Estimating from label positions has put
            # grades in the wrong group before, so leave the table out rather than guess.
            GROUP_FALLBACKS.append((page.number + 1, family))
            continue
        if col_group is None:
            col_group = [""] * len(grade_cols)     # table has no ISO letters at all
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
            # Multi-word codes: ISO turning codes ("CNMG 12 04 08-PM") and milling ordering codes
            # ("R245-12 T3 E-AL", "328R13-130 00-GM"); every part must look like a code fragment.
            if " " in code and not ISO_CODE_RE.match(code) and not all(
                    re.fullmatch(r"[A-Z0-9][A-Z0-9./-]*", part) for part in code.split()):
                continue
            ansi = " ".join(w[4] for w in bw if w[0] >= ansi_x - 6 and w[4] not in STARS)
            # INSUC heading sits over the size code and the C/P position letter next to it
            size = next((w[4] for w in bw if insuc_x is not None and abs(_cx(w) - insuc_x) < 32
                         and w[0] < code_x and re.fullmatch(r"\d{2}[CP]?", w[4])), "")
            dc = next((float(w[4]) for w in bw if dc_x is not None and abs(_cx(w) - dc_x) < 10
                       and re.fullmatch(r"\d+\.\d+", w[4])), None)
            codes.append((by, code, ansi, size, dc))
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
                    "insert_size": code[3],
                    "dc_min_mm": code[4], "dc_max_mm": code[4],
                    "source": source,
                    "page": page.number + 1,
                })
    return rows


def _groups_from_cells(page: pymupdf.Page, grade_cols, label_words: List[Word],
                       tall: bool = False) -> Optional[List[str]]:
    """Each ISO letter sits in a coloured header cell spanning exactly its grade columns
    (P cyan, M yellow, K red, N green, S orange, H grey). Use those cells as the boundaries.

    tall=True: the 2026 catalogs colour the whole grade column block of each group, from the ISO
    letter down through the table, instead of a short header cell. Grey fills (table backgrounds)
    are left out in that case; ISO H's grey is darker and still counts."""
    if not label_words:
        return None
    cells = []
    for dr in _drawings(page):
        r, fill = dr["rect"], dr.get("fill")
        if not fill or r.width < 5 or fill in ((1.0, 1.0, 1.0), (0.0, 0.0, 0.0)):
            continue
        if not tall and r.height > 30:
            continue
        if tall and max(fill) - min(fill) < 0.1 and min(fill) > 0.85:
            continue
        cells.append(r)
    spans = []
    for w in label_words:
        x, y = _cx(w), (w[1] + w[3]) / 2
        hits = [r for r in cells if r.x0 - 0.5 <= x <= r.x1 + 0.5 and r.y0 - 0.5 <= y <= r.y1 + 0.5]
        if len(hits) != 1:
            return None
        spans.append((hits[0].x0, hits[0].x1, w[4]))
    groups = []
    for cx, _ in grade_cols:
        g = [letter for x0, x1, letter in spans if x0 - 0.5 <= cx <= x1 + 0.5]
        groups.append(g[0] if len(g) == 1 else "")
    # Only trust the cells if they account for (nearly) every column.
    return groups if sum(1 for g in groups if g) >= len(groups) - 1 else None


GROUP_FALLBACKS: List[Tuple[int, str]] = []   # tables where ISO groups had to be estimated


def _groups_from_rules(page: pymupdf.Page, grade_cols, label_words: List[Word]) -> Optional[List[str]]:
    """Without coloured cells, groups are separated by thicker vertical rules (~0.8 pt, against
    ~0.2 pt between single columns) that run from the ISO-letter row down through the table."""
    if not label_words:
        return None
    label_y = sum((w[1] + w[3]) / 2 for w in label_words) / len(label_words)
    xs = sorted({round((dr["rect"].x0 + dr["rect"].x1) / 2, 1) for dr in _drawings(page)
                 if 0.5 <= dr["rect"].width <= 1.2 and dr["rect"].height > 12
                 and dr["rect"].y0 <= label_y + 2 and dr["rect"].y1 > label_y + 10})
    if not xs:
        return None
    # The table's outer edges sometimes have no thick rule: open-ended spans cover those.
    edges = [float("-inf")] + xs + [float("inf")]
    spans = list(zip(edges, edges[1:]))
    label_span = {}
    for w in label_words:
        hit = [k for k, (a, b) in enumerate(spans) if a < _cx(w) < b]
        if len(hit) != 1 or hit[0] in label_span:
            return None
        label_span[hit[0]] = w[4]
    groups = []
    for cx, _ in grade_cols:
        hit = [k for k, (a, b) in enumerate(spans) if a < cx < b]
        groups.append(label_span.get(hit[0], "") if len(hit) == 1 else "")
    return groups if sum(1 for g in groups if g) >= len(groups) - 1 else None


_DRAWINGS_CACHE: Dict[tuple, list] = {}


def _drawings(page: pymupdf.Page) -> list:
    # Keyed by file and page number (not id(page): ids are reused once a page object is freed,
    # which handed one page another page's drawings).
    key = (page.parent.name, page.number)
    if key not in _DRAWINGS_CACHE:
        _DRAWINGS_CACHE.clear()
        _DRAWINGS_CACHE[key] = page.get_drawings()
    return _DRAWINGS_CACHE[key]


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
    if re.fullmatch(r"[1-4]\d{3}|[1-4]\d{2}", g):
        return f"GC{g}"          # coated carbide (GC4325, GC235)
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


# Grade names as printed in cutting-data headers: GC4325, CT530, CB7015, CD10, H13A, H10F, S05F,
# S30T, K20W, M30B, and bare numbers for GC grades ('1040').
ANY_GRADE_RE = re.compile(r"^(?:(?:GC|CT|CB|CC|CD)\d{2,4}[A-Z]?|\d{3,4}|[A-Z]\d{2}[A-Z]{1,2}|H1\dA|H10F?|S05F)$")
HEADER_FILLER = {"<<<<", ">>>>", "WEAR", "RESISTANCE", "TOUGHNESS", "Grades", "Grade", "and"}


def _grade_header_words(ws: List[Word]) -> List[Word]:
    """Grade names on a line, but only if the line is a grade header: every word is a grade
    name (or banner filler) and at least one has a letter prefix or the line has several.
    This keeps hardness/kc1 numbers on material rows from being read as grades."""
    words = [w for w in ws if w[4] not in HEADER_FILLER]
    if not words or MC_RE.match(words[0][4]) or CMC_RE.match(words[0][4]):
        return []
    if all(ANY_GRADE_RE.match(w[4]) for w in words):
        if not any(re.search(r"[A-Z]", w[4]) for w in words) and len(words) < 3:
            return []
        return words
    # Column labels ("cutting force Brinell") may sit to the left of the first grade name;
    # from the first grade name rightwards every word must be a grade name.
    first = next((k for k, w in enumerate(words) if ANY_GRADE_RE.match(w[4]) and re.search(r"[A-Z]", w[4])), None)
    if first is None:
        first = next((k for k, w in enumerate(words) if ANY_GRADE_RE.match(w[4])), None)
    if first is None:
        return []
    # Left part must be column labels ("CMC", "force", "kc1"), not numbers or grade names.
    if any(ANY_GRADE_RE.match(w[4]) or re.fullmatch(r"[\d.,]+", w[4]) for w in words[:first]):
        return []
    words = words[first:]
    if not all(ANY_GRADE_RE.match(w[4]) for w in words):
        return []
    if not any(re.search(r"[A-Z]", w[4]) for w in words) and len(words) < 3:
        return []
    return words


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
        has_grades = bool(_grade_header_words(ws))
        # A continuation page (right-hand half of a spread) has no "ISO X" line; a new table starts at
        # its TOUGHNESS/WEAR banner or, if there is none, at its row of grade names.
        starts_cont = (("TOUGHNESS" in texts or "WEAR" in texts or has_grades)
                       and not starts_iso and (sec is None or sec["rows"]))
        if starts_iso or starts_cont:
            sec = {"group": texts[1] if starts_iso else "", "grades": [], "feeds": {}, "rows": [],
                   "kc_x": None, "hb_x": None, "vc_x": None, "unmatched": 0}
            sections.append(sec)
            category = ""
            if starts_iso:
                continue
        if sec is None:
            continue
        for w in _grade_header_words(ws):
            sec["grades"].append((_cx(w), _normalize_grade(w[4])))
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
            mc = _normalize_mc(first) if MC_RE.match(first) else ""
            cmc = next((w[4] for w in ws if CMC_RE.match(w[4]) and 60 < w[0] < 95), "")
            desc = " ".join(w[4] for w in ws if 90 < w[0] < ((sec["kc_x"] or 260) - 25))
            hb, hardness_note = _hardness(ws, sec["hb_x"])
            # A heading like "Titanium alloys2) Rm3)" says the hardness column holds tensile strength
            # for the rest of the table (titanium is last in the S table).
            if re.search(r"\bRm\d?\)?", category):
                sec["rm_unit"] = True
            if hb is not None and sec.get("rm_unit"):
                hb, hardness_note = None, f"{hb:g} Rm (tensile strength, MPa)"
            elif hb is not None and hb > 700:
                # No unit given, and real Brinell values stop well below this; don't store it as HB.
                hb, hardness_note = None, f"{hb:g} (unit not stated; above the Brinell range)"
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
                if not g:
                    sec["unmatched"] += 1      # a value with no grade column above it
                    continue
                if g not in sec["feeds"] or kind == "dash":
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
                                               "speed_note": "start value; valid for all feeds in the feed range"}, meta),
                    })
                    continue
                if fn is None and len(vc) == 1:
                    fn = [None]          # threading: feed is the thread pitch
                if fn is None or len(fn) != len(vc):
                    continue
                lo, hi = 0, len(fn) - 1
                out.append({
                    "brand": BRAND, "grade": grade, "catalog_number": "", "hardness": _hardness_text(r),
                    "iso_group": sec["group"] or (r["mc"][:1] if r["mc"] else ""),
                    "material_code": r["mc"], "cmc_no": r["cmc"], "material": r["material"],
                    "hardness_hb": r["hb"], "kc1_n_mm2": r["kc1"],
                    "application": meta["application"],
                    "operation": meta.get("operation", ""), "feed_type": meta.get("feed_type", "fn"),
                    "fn_min_mm_rev": fn[lo] if len(fn) > 1 else None,
                    "fn_mid_mm_rev": fn[1] if len(fn) == 3 else None,
                    "fn_max_mm_rev": fn[hi] if len(fn) > 1 else None,
                    "vc_at_fn_min_m_min": vc[lo] if len(vc) > 1 else None,
                    "vc_at_fn_mid_m_min": vc[1] if len(vc) == 3 else (vc[0] if len(vc) == 1 else None),
                    "vc_at_fn_max_m_min": vc[hi] if len(vc) > 1 else None,
                    "modifiers": ({"feed_note": "feed = thread pitch"} if len(vc) == 1 else
                                  {"feed_note": HEX_MILLING_NOTE} if meta.get("feed_type") == "hex" else
                                  {"feed_note": "hex (max chip thickness) ≈ fn"}) | {"coolant": "with cutting fluid"}
                                 | ({"hardness": r["hardness_note"]} if r.get("hardness_note") else {}),
                    "source": meta["source"], "page": sec.get("grade_page", {}).get(grade, meta["page"]),
                })
    return out


def _hardness_text(r: Dict) -> str:
    """'275 HB', '50 HRC', '950 Rm (tensile strength, MPa)' - part of the row's identity, because
    a catalog lists e.g. 'Hardened and tempered' twice under one material code at two hardnesses."""
    if r.get("hb") is not None:
        return f"{r['hb']:g} HB"
    return r.get("hardness_note") or ""


def _base_row(sec: Dict, r: Dict, meta: Dict, grade: str) -> Dict:
    return {
        "brand": BRAND, "grade": grade, "catalog_number": "", "hardness": _hardness_text(r),
        "iso_group": sec["group"] or (r["mc"][:1] if r["mc"] else ""),
        "material_code": r["mc"], "cmc_no": r["cmc"], "material": r["material"],
        "hardness_hb": r["hb"], "kc1_n_mm2": r["kc1"], "application": meta["application"],
        "operation": meta.get("operation", ""), "feed_type": meta.get("feed_type", "fn"),
        "source": meta["source"], "page": sec.get("grade_page", {}).get(grade, meta["page"]),
    }


HEX_MILLING_NOTE = ("fn_* columns hold max chip thickness hex in mm, not mm/rev; "
                    "convert to feed per tooth fz using the cutter's entering angle and radial engagement")


def _mods(r: Dict, extra: Dict, meta: Optional[Dict] = None) -> Dict:
    note = HEX_MILLING_NOTE if meta and meta.get("feed_type") == "hex" else "hex (max chip thickness) ≈ fn"
    return {"feed_note": note, "coolant": "with cutting fluid"} | extra | (
        {"hardness": r["hardness_note"]} if r.get("hardness_note") else {})


def is_metric_cutting_page(text: str) -> bool:
    """Turning: 'Cutting speed recommendations, metric values'; milling: 'Milling with large
    engagement, metric values'. Drilling pages ('Metric values') have their own parser."""
    t = text.replace("\n", " ")
    return "metric values" in t and "Cutting data" in t


MILLING_OPERATION_RE = re.compile(r"Milling with (\w+) engagement")


def page_meta(page: pymupdf.Page, source: str) -> Dict:
    lines = _lines(page)
    text = page.get_text().replace("\n", " ")
    meta = {"application": _page_title(lines), "source": source, "page": page.number + 1,
            "operation": "", "feed_type": "fn"}
    m = MILLING_OPERATION_RE.search(text)
    if m:
        meta["operation"] = f"{m.group(1)} engagement"
    if "MILLING" in meta["application"]:
        meta["feed_type"] = "hex"     # tables give max chip thickness, hex mm
    return meta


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
    GROUP_FALLBACKS.clear()
    prev: Optional[Tuple[List[Dict], Dict]] = None   # sections + meta of the last metric page
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if any(c in text for c in STARS):
                inserts += parse_insert_page(page, source)
            # Right-hand pages of a spread repeat only "Cutting data <APPLICATION>" in the header,
            # not "metric values"; treat them as metric when they follow a metric page directly.
            continues_metric = (prev is not None and prev[1]["page"] == page.number and "Cutting data" in text
                                and "inch values" not in text and "metric values" not in text)
            if not (is_metric_cutting_page(text) or continues_metric):
                continue
            meta = page_meta(page, source)
            sections = []
            for s_ in _parse_cutting_sections(page):
                if s_["unmatched"]:
                    warnings.append(f"page {page.number + 1}: {s_['unmatched']} speed value(s) in a "
                                    f"{s_['group'] or 'continuation'} table have no grade column; table skipped")
                    s_ = dict(s_, rows=[{**r, "values": {}} for r in s_["rows"]])   # keep rows for pairing
                sections.append(s_)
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
                # these grades are printed on the facing page: their rows cite it, not the material page
                b.setdefault("grade_page", {}).update({g: page.number + 1 for g in a["feeds"]})
                for ra, rb in zip(a["rows"], b["rows"]):
                    rb["values"].update(ra["values"])
        if prev:
            cutting += _emit(*prev)
    for pg, fam in sorted(set(GROUP_FALLBACKS)):
        warnings.append(f"page {pg}: insert table ({fam or 'unnamed'}) has no ISO group boundaries "
                        f"(coloured cells or rules); left out rather than guessed")
    return inserts, cutting, warnings
