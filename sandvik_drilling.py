"""Read drilling cutting data from Sandvik Coromant ordering catalogs (text PDFs), without an LLM.

Drilling tables come as two-page spreads, one per drill family and length, e.g. "CoroDrill 870,
< 6 x DC":

* left page:  material rows (MC/CMC code, hardness), "Grade 4334 and 3334" lines that apply to the
              rows below them, and cutting speed vc min / rec / max for a few drill-diameter ranges
* right page: feed fn min / rec / max for (narrower) drill-diameter ranges on the same rows, with
              "Geometry -PM and -GP" lines that apply to the rows below them

Speeds and feeds are independent min / recommended / max values (values_paired = false).
Each output row is one material x grade x feed diameter range; its speeds come from the speed
range that contains that diameter range. Anything that cannot be placed exactly (a row with no
partner on the facing page, a number outside every column) skips the spread with a warning.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import BRAND, CMC_RE, ISO_GROUPS, MC_RE, Word, _cx, _lines, _normalize_grade, _normalize_mc

DIAM_RE = re.compile(r"^(\d+\.\d+)-(\d+\.\d+)(?:mm)?$")
NUM_RE = re.compile(r"^\d+(?:\.\d+)?$")


def _family_and_operation(lines) -> Tuple[str, str]:
    family = operation = ""
    for y, ws in lines[:8]:
        t = " ".join(w[4] for w in ws).replace("®", "").strip()
        if 25 <= y <= 40 and t.startswith(("Coro", "Coromant")):
            family = t
        elif 45 <= y <= 58 and re.search(r"x\s*D", t):
            operation = re.sub(r"\s+", " ", t)
    return family, operation


def _column_triples(ws: List[Word]) -> List[List[float]]:
    """x centres of the Min. / Rec. / Max sub-columns, grouped in threes."""
    xs = [_cx(w) for w in ws if w[4] in ("Min.", "Rec.", "Max", "Max.")]
    if len(xs) % 3:
        return []
    return [xs[k:k + 3] for k in range(0, len(xs), 3)]


def _diameter_ranges(ws: List[Word]) -> List[Tuple[float, float]]:
    out = []
    for w in ws:
        m = DIAM_RE.match(w[4])
        if m:
            out.append((float(m.group(1)), float(m.group(2))))
    return out


def _header(lines, want_hb: bool):
    """Find the diameter-range line and the Min/Rec/Max line; return (ranges, triples, hb_x, y)."""
    ranges: List[Tuple[float, float]] = []
    for y, ws in lines:
        r = _diameter_ranges(ws)
        if len(r) >= 1 and not any(MC_RE.match(w[4]) for w in ws):
            ranges = r
        trip = _column_triples(ws)
        if trip and ranges:
            hb_x = next((_cx(w) for w in ws if w[4] in ("(HB)", "HB")), None) if want_hb else None
            return ranges, trip, hb_x, y
    return [], [], None, None


def _numbers_in_columns(ws: List[Word], triples: List[List[float]], tol: float = 11):
    """Place each number in its Min/Rec/Max sub-column. Returns per-range [min, rec, max] (None for
    '-'), and the count of numbers that fell outside every column."""
    flat = [(x, i, j) for i, t in enumerate(triples) for j, x in enumerate(t)]
    first_x = min(x for x, _, _ in flat) - tol
    vals: List[List[Optional[float]]] = [[None, None, None] for _ in triples]
    stray = 0
    for w in ws:
        if w[0] < first_x - 5 or not (NUM_RE.match(w[4]) or w[4] == "-"):
            continue
        x, i, j = min(flat, key=lambda c: abs(c[0] - _cx(w)))
        if abs(x - _cx(w)) > tol:
            stray += 1
            continue
        if w[4] != "-":
            vals[i][j] = float(w[4])
    return vals, stray


def parse_drilling_spread(left: pymupdf.Page, right: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    warnings: List[str] = []
    L, R = _lines(left), _lines(right)
    family, operation = _family_and_operation(L)
    s_ranges, s_trip, hb_x, s_y = _header(L, want_hb=True)
    f_ranges, f_trip, _, f_y = _header(R, want_hb=False)
    where = f"pages {left.number + 1}-{right.number + 1} ({family} {operation})"
    if not (family and s_ranges and f_ranges) or len(s_ranges) != len(s_trip) or len(f_ranges) != len(f_trip):
        return [], [f"{where}: drilling table header not recognised; skipped"]

    # Left page: material rows with grades and speeds
    rows = []
    group, grades, category = "", [], ""
    for y, ws in L:
        if y <= s_y:
            continue
        texts = [w[4] for w in ws]
        if "Grade" in texts:
            k = texts.index("Grade")
            grades = [_normalize_grade(t) for t in texts[k + 1:] if t != "and"]
            category = " ".join(t for t in texts[:k] if t not in ISO_GROUPS)
            if texts[0] in ISO_GROUPS and ws[0][0] < 45:
                group = texts[0]
            continue
        if texts[0] in ISO_GROUPS and ws[0][0] < 45:
            group = texts[0]
            category = " ".join(texts[1:])
            continue
        code_w = next((w for w in ws if w[0] < 100 and (MC_RE.match(w[4]) or CMC_RE.match(w[4]))), None)
        if not code_w:
            if ws[0][0] > 140 and not any(NUM_RE.match(t) for t in texts):
                category = " ".join(texts)
            continue
        mc = next((_normalize_mc(w[4]) for w in ws if w[0] < 80 and MC_RE.match(w[4])), "")
        cmc = next((w[4] for w in ws if 80 <= w[0] < 120 and CMC_RE.match(w[4])), "")
        hb = next((float(w[4]) for w in ws if hb_x and abs(_cx(w) - hb_x) < 14 and NUM_RE.match(w[4])), None)
        desc = " ".join(w[4] for w in ws if 140 < w[0] < (hb_x - 20 if hb_x else 360))
        speeds, stray = _numbers_in_columns([w for w in ws if not hb_x or _cx(w) > hb_x + 14], s_trip)
        if stray:
            return [], [f"{where}: row {cmc or mc} has speed values outside the columns; spread skipped"]
        rows.append({"y": y, "group": group, "grades": list(grades), "mc": mc, "cmc": cmc, "hb": hb,
                     "material": f"{category}: {desc}" if category and desc else (desc or category),
                     "speeds": speeds})

    # Right page: feed rows at the same heights, with geometry headings
    feed_rows, geometry = {}, ""
    for y, ws in R:
        if y <= f_y:
            continue
        texts = [w[4] for w in ws]
        if texts and texts[0].startswith("Geometry"):
            geometry = " ".join(t for t in texts[1:])
            continue
        if sum(1 for t in texts if NUM_RE.match(t)) >= 3:
            feeds, stray = _numbers_in_columns(ws, f_trip)
            if stray:
                return [], [f"{where}: feed row at y={y:.0f} has values outside the columns; spread skipped"]
            feed_rows[round(y)] = (feeds, geometry)

    out: List[Dict] = []
    for r in rows:
        match = [v for k, v in feed_rows.items() if abs(k - r["y"]) <= 2]
        if len(match) != 1:
            return [], [f"{where}: material row {r['cmc'] or r['mc']} has no single matching feed row; spread skipped"]
        feeds, geom = match[0]
        if not r["grades"]:
            warnings.append(f"{where}: row {r['cmc'] or r['mc']} has no grade line above it; row skipped")
            continue
        for (dlo, dhi), fn in zip(f_ranges, feeds):
            if None in fn:
                continue
            s_idx = [i for i, (slo, shi) in enumerate(s_ranges) if slo - 0.01 <= dlo and dhi <= shi + 0.01]
            if len(s_idx) != 1:
                return [], [f"{where}: feed range {dlo}-{dhi} mm is not inside one speed range; spread skipped"]
            vc = r["speeds"][s_idx[0]]
            if None in vc:
                continue
            for rank, grade in enumerate(r["grades"], start=1):
                out.append({
                    "brand": BRAND, "grade": grade, "catalog_number": "",
                    "tool_family": family, "operation": operation,
                    "iso_group": r["group"], "material_code": r["mc"], "cmc_no": r["cmc"],
                    "material": r["material"], "hardness": f"{r['hb']:g} HB" if r["hb"] is not None else "",
                    "hardness_hb": r["hb"], "application": "DRILLING",
                    "feed_type": "fn", "values_paired": False, "dc_min_mm": dlo, "dc_max_mm": dhi,
                    "fn_min_mm_rev": fn[0], "fn_mid_mm_rev": fn[1], "fn_max_mm_rev": fn[2],
                    "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": vc[1], "vc_at_fn_max_m_min": vc[2],
                    "modifiers": {"geometry": geom, "grade_rank": rank,
                                  "note": "speeds and feeds are independent min / recommended / max values"},
                    "source": source, "page": left.number + 1,
                })
    return out, warnings


def is_drilling_speed_page(text: str) -> bool:
    t = text.replace("\n", " ")
    return "DRILLING" in t and "Metric values" in t and "correlating with" in t and "Cutting speed" in t


def parse_drilling(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            if not is_drilling_speed_page(page.get_text()) or page.number + 1 >= doc.page_count:
                continue
            right = doc[page.number + 1]
            if "Feed" not in right.get_text() or "Metric values" not in right.get_text():
                warnings.append(f"page {page.number + 1}: drilling speed page without a facing feed page; skipped")
                continue
            r, w = parse_drilling_spread(page, right, source)
            rows += r
            warnings += w
        for page in doc:
            if is_drilling_block_page(page.get_text()):
                r, w = parse_drilling_blocks(page, source)
                rows += r
                warnings += w
    # "Central insert grade is always 1044" is printed on some CoroDrill 880 pages but holds for the
    # drill family; copy it to that family's rows from pages that don't repeat it.
    central = {r["tool_family"]: {k: v for k, v in r["modifiers"].items() if k in ("central_insert_grade", "grade_note")}
               for r in rows if r["modifiers"].get("central_insert_grade")}
    for r in rows:
        if r["tool_family"] in central and "central_insert_grade" not in r["modifiers"]:
            r["modifiers"] |= central[r["tool_family"]]
    return rows, warnings


# ---------------------------------------------------------------------------
# Single-page block layout: CoroDrill DS20 and CoroDrill 880
# ---------------------------------------------------------------------------
RANGE2_RE = re.compile(r"^(\d*\.?\d+)-(\d*\.?\d+)$")


def _variant_columns(lines) -> Tuple[List[Tuple[float, str]], List[Tuple[float, str]], Optional[float]]:
    """Feed columns: insert variants / geometries ('-L5W', '-GM', '-MS1)') and drill-length labels
    ('Drill length 4xD'). Returns (columns, length labels, y of the column line)."""
    cols: List[Tuple[float, str]] = []
    col_y = None
    lengths: List[Tuple[float, str]] = []
    for y, ws in lines[:20]:
        v = [(_cx(w), re.sub(r"\d\)$", "", w[4])) for w in ws if re.fullmatch(r"-[A-Z][A-Z0-9]{1,3}\d?\)?", w[4])]
        if len(v) >= 2 and len(v) > len(cols):
            cols, col_y = v, y
        texts = [w[4] for w in ws]
        for k in range(len(texts) - 2):
            if texts[k] == "Drill" and texts[k + 1] == "length" and re.fullmatch(r"[\d-]+xD", texts[k + 2]):
                lengths.append(((ws[k][0] + ws[k + 2][2]) / 2, texts[k + 2]))
    return cols, sorted(lengths), col_y


def parse_drilling_blocks(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    family, operation = _family_and_operation(lines)
    where = f"page {page.number + 1} ({family} {operation})"
    cols, lengths, col_y = _variant_columns(lines)
    if not (family and cols and lengths):
        return [], [f"{where}: drilling block header not recognised; skipped"]

    def length_of(x: float) -> str:
        if len(lengths) == 1:
            return lengths[0][1]
        bounds = [(a[0] + b[0]) / 2 for a, b in zip(lengths, lengths[1:])]
        return lengths[sum(1 for b in bounds if x > b)][1]

    col_names = [(x, f"{length_of(x)}, {name}") for x, name in cols]
    first_col_x = min(x for x, _ in cols) - 14
    page_text = page.get_text().replace("\n", " ")
    start_note = "Recommended starting value at middle of feed range" in page_text
    central = re.search(r"Central insert grade is always (\d{4})", page_text)
    central_note = {"central_insert_grade": _normalize_grade(central.group(1)),
                    "grade_note": "grade is the peripheral insert; the central insert is always "
                                  + _normalize_grade(central.group(1))} if central else {}

    # Split body lines into blocks: a block starts at the smallest-diameter row.
    body = [(y, ws) for y, ws in lines if y > col_y + 15 and any(DIAM_RE.match(w[4]) for w in ws)
            or (y > col_y + 15 and any(MC_RE.match(w[4]) for w in ws))]
    body_all = [(y, ws) for y, ws in lines if y > col_y + 15 and y < 790]
    diam_rows = [(y, ws, next(w for w in ws if DIAM_RE.match(w[4]))) for y, ws in body_all
                 if any(DIAM_RE.match(w[4]) for w in ws)]
    if not diam_rows:
        return [], [f"{where}: no drill-diameter rows found; skipped"]
    smallest = min(float(DIAM_RE.match(d[4]).group(1)) for _, _, d in diam_rows)
    blocks: List[List] = []
    for y, ws, d in diam_rows:
        if float(DIAM_RE.match(d[4]).group(1)) == smallest or not blocks:
            blocks.append([])
        blocks[-1].append((y, ws, d))

    out: List[Dict] = []
    warnings: List[str] = []
    # ISO group letters sit in the far-left column, sometimes on the header row above the first block.
    letters = [(y, w[4]) for y, ws in lines for w in ws if len(w[4]) == 1 and w[4] in ISO_GROUPS and w[0] < 60]
    for b, block in enumerate(blocks):
        y0 = block[0][0] - 1
        y1 = blocks[b + 1][0][0] - 1 if b + 1 < len(blocks) else 790
        block_lines = [(y, ws) for y, ws in body_all if y0 <= y < y1]
        diam_x = block[0][2][0]
        group = next((g for y, g in reversed(letters) if y < y1), "")
        mc = cmc = hardness = ""
        hb = None
        grades: List[Tuple[str, List[float]]] = []
        desc_words: List[str] = []
        for y, ws in block_lines:
            left = [w for w in ws if w[0] < diam_x - 3]
            for w in left:
                t = w[4]
                if MC_RE.match(t):
                    mc = _normalize_mc(t)
                elif re.fullmatch(r"\(?\d{2}\.\d{1,2}\)?", t) and w[0] < 100:
                    cmc = t.strip("()")
            # grade + its speeds: "4324 230 320 370" (DS20) or "4324 230-370" (880)
            gi = next((k for k, w in enumerate(left) if re.fullmatch(r"\d{4}|H13A|N1\d4", w[4])
                       and k + 1 < len(left) and (NUM_RE.match(left[k + 1][4]) or RANGE2_RE.match(left[k + 1][4]))), None)
            if gi is not None:
                nums = left[gi + 1:]
                if len(nums) == 3 and all(NUM_RE.match(w[4]) for w in nums):
                    vc = [float(w[4]) for w in nums]
                elif len(nums) == 1 and RANGE2_RE.match(nums[0][4]):
                    a, c = RANGE2_RE.match(nums[0][4]).groups()
                    vc = [float(a), None, float(c)]
                else:
                    return [], [f"{where}: grade {left[gi][4]} has an unrecognised speed entry; page skipped"]
                grades.append((_normalize_grade(left[gi][4]), vc))
                left = left[:gi]
            for w in left:
                t = w[4]
                if (t in ISO_GROUPS and w[0] < 60) or MC_RE.match(t) or re.fullmatch(r"\(?\d{2}\.\d{1,2}\)?", t):
                    continue
                if RANGE2_RE.match(t) and float(RANGE2_RE.match(t).group(2)) > 20:   # HB range "90-200"
                    hardness = f"{t} HB"
                elif NUM_RE.match(t) and 50 <= float(t) <= 700 and not hardness and w[0] > 120:
                    hb = float(t); hardness = f"{t} HB"
                else:
                    desc_words.append(t)
        if not grades:
            warnings.append(f"{where}: block {mc or b + 1} has no grades; skipped")
            continue
        if mc:
            # Some pages centre one ISO letter in a tall cell for several blocks. Sandvik's MC code
            # starts with the ISO group, except P5 (ferritic/martensitic stainless), which is ISO M.
            from_code = "M" if mc.startswith("P5") else mc[0]
            if group and group != from_code:
                warnings.append(f"{where}: block {mc} printed under ISO {group}, code says {from_code}; using {from_code}")
            group = from_code
        for y, ws, d in block:
            dlo, dhi = (float(v) for v in DIAM_RE.match(d[4]).groups())
            for w in ws:
                if w[0] < first_col_x or not (RANGE2_RE.match(w[4]) or w[4] == "-"):
                    continue
                x, name = min(col_names, key=lambda c: abs(c[0] - _cx(w)))
                if abs(x - _cx(w)) > 14:
                    return [], [f"{where}: feed value {w[4]} at x={w[0]:.0f} is outside every column; page skipped"]
                if w[4] == "-":
                    continue
                fmin, fmax = (float(v) for v in RANGE2_RE.match(w[4]).groups())
                for rank, (grade, vc) in enumerate(grades, start=1):
                    out.append({
                        "brand": BRAND, "grade": grade, "catalog_number": "",
                        "tool_family": family, "operation": f"{operation}; {name}" if operation else name,
                        "iso_group": group, "material_code": mc, "cmc_no": cmc,
                        "material": " ".join(desc_words), "hardness": hardness, "hardness_hb": hb,
                        "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                        "dc_min_mm": dlo, "dc_max_mm": dhi,
                        "fn_min_mm_rev": fmin, "fn_max_mm_rev": fmax,
                        "fn_mid_mm_rev": round((fmin + fmax) / 2, 3) if start_note else None,
                        "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": vc[1], "vc_at_fn_max_m_min": vc[2],
                        "modifiers": {"grade_rank": rank,
                                      "note": "speeds and feeds are independent min / recommended / max values"}
                                     | ({"fn_mid_note": "middle of the feed range, the catalog's recommended start"}
                                        if start_note else {}) | central_note,
                        "source": source, "page": page.number + 1,
                    })
    return out, warnings


def is_drilling_block_page(text: str) -> bool:
    t = text.replace("\n", " ")
    return ("DRILLING" in t and "Metric values" in t and "Cutting data" in t
            and re.search(r"Drill length [\d-]+xD", t) is not None and "correlating with" not in t)
