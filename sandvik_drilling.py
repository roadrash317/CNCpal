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
import collections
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
                    "modifiers": {"geometry": geom, "geometries": re.findall(r"-[A-Z0-9]+", geom),
                                  "grade_rank": rank,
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
            text = page.get_text()
            if is_drilling_block_page(text):
                r, w = parse_drilling_blocks(page, source)
                rows += r
                warnings += w
            elif "DRILLING" in text and "Cutting data" in text and _is_metric_units(text):
                head = " ".join(" ".join(w[4] for w in ws) for y, ws in _lines(page)[:4] if 25 <= y <= 45)
                if "Coromant U" in head:
                    r, w = parse_coromant_u(page, source)
                elif head.startswith("Trepanning"):
                    r, w = parse_trepanning(page, source)
                else:
                    continue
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
        hardness = ""
        hb = None
        grades: List[Tuple[str, List[float]]] = []
        desc_words: List[Tuple[float, str]] = []
        # A block can serve several MC codes, each on its own line with its CMC number under it
        # (CoroDrill 880: M3.1.Z.AQ / M3.2.Z.AQ; S2.0.Z.AN(20.21) / S2.0.Z.AG / S2.0.C.NS): rows for every one.
        codes: List[List] = []          # [mc, cmc, y]
        cmcs: List[str] = []
        for y, ws in block_lines:
            left = [w for w in ws if w[0] < diam_x - 3]
            for w in left:
                t = w[4]
                m = re.fullmatch(r"(.+?)\((\d{2}\.\d{1,2})\)", t)   # "S2.0.Z.AN(20.21)": code and CMC fused
                if m and MC_RE.match(m[1]):
                    codes.append([_normalize_mc(m[1]), m[2], y])
                elif MC_RE.match(t):
                    codes.append([_normalize_mc(t), "", y])
                elif re.fullmatch(r"\(?\d{2}\.\d{1,2}\)?", t) and w[0] < 100:
                    cmcs.append(t.strip("()"))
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
            rm = any(w[4] == "Rm" for w in left) or hardness.startswith("Rm")
            for w in left:
                t = w[4]
                if (t in ISO_GROUPS and w[0] < 60) or MC_RE.match(t) or re.fullmatch(r"\(?\d{2}\.\d{1,2}\)?", t) \
                        or re.fullmatch(r".+?\(\d{2}\.\d{1,2}\)", t) and MC_RE.match(t.split("(")[0]):
                    continue
                if t in ("(Mpa)", "(MPa)") and rm:
                    continue
                if t == "Rm" and w[0] > 180:          # tensile strength in the hardness column (titanium)
                    hardness = hardness or "Rm"
                elif RANGE2_RE.match(t) and float(RANGE2_RE.match(t).group(2)) > 20:   # HB range "90-200"
                    hardness = f"Rm {t} MPa" if rm else f"{t} HB"
                elif NUM_RE.match(t) and 50 <= float(t) <= 700 and not hardness and w[0] > 120:
                    hb = float(t); hardness = f"{t} HB"
                else:
                    desc_words.append((y, t))
        if hardness == "Rm":
            hardness = ""
        if not codes:
            codes = [["", "", y0]]
        free = [c for c in cmcs if c not in {cc for _, cc, _ in codes}]
        for c in codes:                  # each code's CMC number is the next one printed under it
            if not c[1] and free:
                c[1] = free.pop(0)
        if not grades:
            warnings.append(f"{where}: block {codes[0][0] or b + 1} has no grades; skipped")
            continue
        # the description lines go with the nearest code when every code has its own (page 352's titanium:
        # "alpha ... annealed" / "alpha+beta aged, beta ..."); otherwise all codes share the block's text
        mine = collections.defaultdict(list)
        for y, t in desc_words:
            mine[min(range(len(codes)), key=lambda i: abs(codes[i][2] - y))].append(t)
        own = all(len(mine[i]) >= 5 for i in range(len(codes)))
        for i, (mc, cmc, _) in enumerate(codes):
            desc = " ".join(mine[i]) if own else " ".join(t for _, t in desc_words)
            try:
                out += _block_rows(block, mc, cmc, desc, group, hardness, hb, grades, where, warnings, family,
                                   operation, col_names, first_col_x, start_note, central_note, source, page)
            except _SkipPage as e:
                return [], [str(e)]
    return out, warnings


class _SkipPage(Exception):
    pass


def _block_rows(block, mc, cmc, desc, group, hardness, hb, grades, where, warnings, family, operation,
                col_names, first_col_x, start_note, central_note, source, page) -> List[Dict]:
        out: List[Dict] = []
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
                    raise _SkipPage(f"{where}: feed value {w[4]} at x={w[0]:.0f} is outside every column; page skipped")
                if w[4] == "-":
                    continue
                fmin, fmax = (float(v) for v in RANGE2_RE.match(w[4]).groups())
                notes = []
                if fmin > fmax:               # DS20 cast iron prints "0.08-0.07"
                    fmin, fmax = fmax, fmin
                    notes.append(f"feed printed as {w[4]} (high value first); stored low to high")
                for rank, (grade, vc0) in enumerate(grades, start=1):
                    vc, vnote = vc0, []
                    known = [v for v in vc0 if v is not None]
                    if known != sorted(known):   # DS20 malleable iron, GC4344: "180 150 140"
                        vc = [min(known), None, max(known)] if len(known) == 3 else vc0
                        vnote = [f"speeds printed as {' / '.join(f'{v:g}' for v in known)} (not in min / recommended "
                                 f"/ max order, likely a misprint); stored as the range {min(known):g}-{max(known):g}"]
                    note = notes + vnote
                    out.append({
                        "brand": BRAND, "grade": grade, "catalog_number": "",
                        "tool_family": family, "operation": f"{operation}; {name}" if operation else name,
                        "iso_group": group, "material_code": mc, "cmc_no": cmc,
                        "material": desc, "hardness": hardness, "hardness_hb": hb,
                        "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                        "dc_min_mm": dlo, "dc_max_mm": dhi,
                        "fn_min_mm_rev": fmin, "fn_max_mm_rev": fmax,
                        "fn_mid_mm_rev": round((fmin + fmax) / 2, 3) if start_note else None,
                        "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": vc[1], "vc_at_fn_max_m_min": vc[2],
                        "modifiers": {"grade_rank": rank, "geometries": [name.split(", ")[-1]],
                                      "note": "speeds and feeds are independent min / recommended / max values"}
                                     | ({"fn_mid_note": "middle of the feed range, the catalog's recommended start"}
                                        if start_note else {}) | central_note
                                     | ({"catalog_note": "; ".join(note)} if note else {}),
                        "source": source, "page": page.number + 1,
                    })
        return out


def is_drilling_block_page(text: str) -> bool:
    t = text.replace("\n", " ")
    return ("DRILLING" in t and "Metric values" in t and "Cutting data" in t
            and re.search(r"Drill length [\d-]+xD", t) is not None and "correlating with" not in t)


# ---------------------------------------------------------------------------
# Drill diameters for drill inserts
# ---------------------------------------------------------------------------
def family_key(family: str) -> str:
    """'CoroDrill 880 insert for drilling' and 'CoroDrill 880 indexable insert drill' -> 'CoroDrill 880';
    'Trepanning inserts' and 'Trepanning tool' -> 'Trepanning'."""
    words = family.replace("®", "").split()
    return " ".join(words[:2]) if words and words[0].startswith("Coro") else (words[0] if words else "")


def drill_body_sizes(path: str) -> Dict[Tuple[str, str], List[float]]:
    """Drill-body tables list each drill diameter DC with the insert sizes it takes, e.g.
    '12.00  01C  01P ... 880-D1200C4-03'. Returns {(family key, insert size): [DC, ...]}."""
    sizes: Dict[Tuple[str, str], List[float]] = {}
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "DRILLING" not in text or "Ordering" not in text:
                continue
            if not re.search(r"Dimensions,\s*mm", text):
                continue      # inch-only pages give DC in inches
            lines = _lines(page)
            family = next((" ".join(w[4] for w in ws) for y, ws in lines[:6] if 25 <= y <= 45), "")
            key = family_key(family)
            for i, (y, ws) in enumerate(lines):
                texts = [w[4] for w in ws]
                if "DC" not in texts or "Ordering" not in texts or "INSUC" in texts:
                    continue
                dc_x = next(_cx(w) for w in ws if w[4] == "DC")
                lu_x = next((w[0] for w in ws if w[4] in ("LU", "LU\"")), None)
                if lu_x is None:
                    continue
                for by, bw in lines[i + 1:]:
                    if any(w[4] == "Ordering" for w in bw):
                        break
                    dc = next((float(w[4]) for w in bw if abs(_cx(w) - dc_x) < 10 and re.fullmatch(r"\d+\.\d+", w[4])), None)
                    if dc is None:
                        continue
                    for w in bw:
                        if dc_x + 8 < w[0] < lu_x and re.fullmatch(r"\d{2}[CP]?", w[4]):
                            sizes.setdefault((key, w[4]), []).append(dc)
    return sizes


def apply_drill_diameters(inserts: List[Dict], path: str) -> int:
    """Give drill inserts the range of drill diameters whose bodies take their insert size.
    Returns how many insert rows got a range."""
    sizes = drill_body_sizes(path)
    n = 0
    for r in inserts:
        if r.get("application") != "DRILLING" or r.get("dc_min_mm") is not None or not r.get("insert_size"):
            continue
        dcs = sizes.get((family_key(r["product_family"]), r["insert_size"]))
        if dcs:
            r["dc_min_mm"], r["dc_max_mm"] = min(dcs), max(dcs)
            n += 1
    return n


# ---------------------------------------------------------------------------
# Coromant U and trepanning (CMC-numbered tables)
# ---------------------------------------------------------------------------
GEO_GRADE_RE = re.compile(r"^(T?-\d+)/([A-Z0-9]+)$")        # "-53/3040", "T-53/1020", "-53/H13A"
SPEED_RE = re.compile(r"^\((\d+)-(\d+)\)$")                 # "(230-380)"
DIAM1_RE = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$")


def group_from_cmc(cmc: str) -> str:
    """ISO group from Sandvik's CMC material number: 01-06 steel P (except 05 stainless, M),
    15 cast stainless M, 07-09 cast iron K, 20-23 heat-resistant/titanium S, 30-33 non-ferrous N,
    04 and 10 hardened/chilled H."""
    head = cmc.split(".")[0]
    return {"01": "P", "02": "P", "03": "P", "06": "P", "05": "M", "15": "M", "07": "K", "08": "K",
            "09": "K", "20": "S", "23": "S", "30": "N", "31": "N", "32": "N", "33": "N",
            "04": "H", "10": "H"}.get(head, "")


def _is_metric_units(text: str) -> bool:
    t = text.replace("\n", " ")
    return "m/min" in t and "mm/r" in t and "ft/min" not in t


def parse_coromant_u(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    where = f"page {page.number + 1} (Coromant U)"
    hdr = next(((y, ws) for y, ws in lines if {"Dc", "fn", "vc"} <= {w[4] for w in ws}), None)
    if not hdr:
        return [], [f"{where}: header not recognised; skipped"]
    hy, hws = hdr
    x = {w[4]: _cx(w) for w in hws if w[4] in ("HB", "Dc", "fn", "vc")}
    pc = [(_cx(w), w[4]) for w in hws if w[4] in ("P", "C") and _cx(w) > x["vc"]]
    if [t for _, t in pc] != ["P", "C", "P", "C"]:
        return [], [f"{where}: geometry/grade columns not recognised; skipped"]
    roles = [(cx, ("first choice" if k < 2 else "complementary"), ("peripheral" if t == "P" else "central"))
             for k, (cx, t) in enumerate(pc)]
    geo_start = pc[0][0] - 25
    body = [(y, ws) for y, ws in lines if hy < y < 790]
    diam = [(y, ws, next(w for w in ws if DIAM1_RE.match(w[4]) and abs(_cx(w) - x["Dc"]) < 14))
            for y, ws in body if any(DIAM1_RE.match(w[4]) and abs(_cx(w) - x["Dc"]) < 14 for w in ws)]
    if not diam:
        return [], [f"{where}: no diameter rows; skipped"]
    first_d = diam[0][2][4]
    blocks: List[List] = []
    for row in diam:
        if row[2][4] == first_d or not blocks:
            blocks.append([])
        blocks[-1].append(row)
    out: List[Dict] = []
    warnings: List[str] = []
    for b, block in enumerate(blocks):
        y0, y1 = block[0][0] - 1, (blocks[b + 1][0][0] - 1 if b + 1 < len(blocks) else 790)
        blines = [(y, ws) for y, ws in body if y0 <= y < y1]
        cmcs, hb_txt, desc, speed = [], "", [], None
        for y, ws in blines:
            for k, w in enumerate(ws):
                t = w[4]
                if w[0] < x["HB"] - 30 and re.fullmatch(r"\d{2}\.\d{1,2}", t):
                    cmcs.append(t)
                elif abs(_cx(w) - x["HB"]) < 22 and DIAM1_RE.match(t) and float(DIAM1_RE.match(t).group(2)) > 30:
                    hb_txt = t
                elif w[0] < x["HB"] - 15 and not (len(t) == 1 and t in ISO_GROUPS):
                    desc.append(t)
                elif re.fullmatch(r"\d{2,4}", t) and abs(_cx(w) - x["vc"]) < 14:
                    tail = "".join(v[4] for v in ws[k + 1:] if v[0] < geo_start)
                    m = SPEED_RE.match(tail)
                    if not m:
                        return [], [f"{where}: speed '{t} {tail}' not understood; page skipped"]
                    lo, hi = sorted((float(m.group(1)), float(m.group(2))))
                    speed = (lo, float(t), hi)
        if not cmcs or speed is None:
            warnings.append(f"{where}: block {b + 1} ({' '.join(desc)[:30]}) lacks a CMC number or speed; skipped")
            continue
        for y, ws, dw in block:
            dlo, dhi = (float(v) for v in DIAM1_RE.match(dw[4]).groups())
            fnw = [w for w in ws if abs(_cx(w) - x["fn"]) < 16 and DIAM1_RE.match(w[4])]
            if len(fnw) != 1:
                return [], [f"{where}: diameter row {dw[4]} has no single feed range; page skipped"]
            fmin, fmax = (float(v) for v in DIAM1_RE.match(fnw[0][4]).groups())
            for w in ws:
                m = GEO_GRADE_RE.match(w[4])
                if not m or w[0] < geo_start:
                    continue
                cx, choice, position = min(roles, key=lambda r: abs(r[0] - _cx(w)))
                if abs(cx - _cx(w)) > 22:
                    return [], [f"{where}: entry {w[4]} is outside the geometry/grade columns; page skipped"]
                geometry, grade = m.group(1), _normalize_grade(m.group(2))
                for cmc in cmcs:
                    out.append({
                        "brand": BRAND, "grade": grade, "catalog_number": "",
                        "tool_family": "Coromant U", "operation": f"{choice}, {position} insert, {geometry}",
                        "iso_group": group_from_cmc(cmc), "material_code": "", "cmc_no": cmc,
                        "material": " ".join(desc), "hardness": f"{hb_txt} HB" if hb_txt else "", "hardness_hb": None,
                        "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                        "dc_min_mm": dlo, "dc_max_mm": dhi,
                        "fn_min_mm_rev": fmin, "fn_mid_mm_rev": None, "fn_max_mm_rev": fmax,
                        "vc_at_fn_min_m_min": speed[0], "vc_at_fn_mid_m_min": speed[1], "vc_at_fn_max_m_min": speed[2],
                        "modifiers": {"geometry": geometry, "geometries": [geometry.lstrip("T")],
                                      "insert_position": position, "choice": choice,
                                      "note": "speed: recommended start with its min-max range; feed: min-max range"},
                        "source": source, "page": page.number + 1,
                    })
    return out, warnings


def parse_trepanning(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """CMC rows grouped in categories separated by drawn rules. A value on a CMC row belongs to that
    row; a value floating on a line without a CMC number fills the rows of its category that have
    none of their own (the catalog centres merged cells). Rows with no feed or speed are skipped."""
    lines = _lines(page)
    where = f"page {page.number + 1} (Trepanning)"
    hdr = next(((y, ws) for y, ws in lines if {"Dc", "fn", "vc"} <= {w[4] for w in ws}), None)
    if not hdr:
        return [], [f"{where}: header not recognised; skipped"]
    hy, hws = hdr
    x = {w[4]: _cx(w) for w in hws if w[4] in ("HB", "Dc", "fn", "vc", "Grade")}
    rules = sorted({round(dr["rect"].y0, 1) for dr in page.get_drawings()
                    if dr["rect"].height < 1.2 and dr["rect"].x0 <= x["fn"] <= dr["rect"].x1 and dr["rect"].y0 > hy})
    if len(rules) < 2:
        return [], [f"{where}: category borders not found; skipped"]

    def cell(ws, key, pattern, tol=18):
        return next((w[4] for w in ws if abs(_cx(w) - x[key]) < tol and re.fullmatch(pattern, w[4])), None)

    # Drill diameter is a merged cell; when the page gives only one value, it holds for every row.
    page_dc = {cell(ws, "Dc", r"\d+-\d+") for y, ws in lines if y > hy} - {None}
    single_dc = page_dc.pop() if len(page_dc) == 1 else None
    out: List[Dict] = []
    for top, bottom in zip(rules, rules[1:]):
        cat_lines = [(y, ws) for y, ws in lines if top < y < bottom]
        rows, floating, category = [], {}, []
        for y, ws in cat_lines:
            cmc = next((w[4] for w in ws if w[0] < 75 and re.fullmatch(r"\d{2}\.\d{1,2}", w[4])), None)
            vals = {"dc": cell(ws, "Dc", r"\d+-\d+"), "fn": cell(ws, "fn", r"\d*\.\d+-\d*\.\d+"),
                    "vc": cell(ws, "vc", r"\d+-\d+"), "gg": next((w[4] for w in ws if GEO_GRADE_RE.match(w[4])), None)}
            if cmc:
                desc = " ".join(w[4] for w in ws if 75 < w[0] < x["HB"] - 20)
                rows.append({"cmc": cmc, "desc": desc, "hb": cell(ws, "HB", r"\d+-\d+"), **vals})
            else:
                for k, v in vals.items():
                    if v:
                        floating.setdefault(k, []).append(v)
                if not any(vals.values()):
                    category.append(" ".join(w[4] for w in ws if 75 < w[0] < x["HB"] - 20 and not (len(w[4]) == 1 and w[4] in ISO_GROUPS)))
        for k, vs in floating.items():
            if len(set(vs)) != 1:
                return [], [f"{where}: category {' '.join(category)} has differing floating {k} values {vs}; page skipped"]
            for r in rows:
                if not r[k]:
                    r[k] = vs[0]
        for r in rows:
            r["dc"] = r["dc"] or single_dc
            if not (r["fn"] and r["vc"] and r["gg"] and r["dc"]):
                continue
            dlo, dhi = (float(v) for v in r["dc"].split("-"))
            fmin, fmax = (float(v) for v in r["fn"].split("-"))
            vmin, vmax = sorted(float(v) for v in r["vc"].split("-"))
            geometry, grade = GEO_GRADE_RE.match(r["gg"]).groups()
            out.append({
                "brand": BRAND, "grade": _normalize_grade(grade), "catalog_number": "",
                "tool_family": "Trepanning", "operation": geometry,
                "iso_group": group_from_cmc(r["cmc"]), "material_code": "", "cmc_no": r["cmc"],
                "material": f"{' '.join(c for c in category if c)}: {r['desc']}".strip(": "),
                "hardness": f"{r['hb']} HB" if r["hb"] else "", "hardness_hb": None,
                "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                "dc_min_mm": dlo, "dc_max_mm": dhi,
                "fn_min_mm_rev": fmin, "fn_mid_mm_rev": None, "fn_max_mm_rev": fmax,
                "vc_at_fn_min_m_min": vmin, "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": vmax,
                "modifiers": {"geometry": geometry, "geometries": [geometry], "note": "speed and feed are min-max ranges"},
                "source": source, "page": page.number + 1,
            })
    return out, []
