"""Read Kennametal cutting data from its catalogs (text PDFs), without an LLM.

Kennametal prints numbers with decimal commas ("0,061") and groups workpiece materials as
P0-P6, M1-M3, K1-K3, N1-N4, S1-S4, H1-H4. The ISO letter is printed once, centred on its block of
rows; the row numbers restart (0..6, then 1..3) where a new letter's block begins.

Layout handled so far:

* Solid end mill application data: per material group, the engagement (side milling ap/ae and
  slotting ap as multiples of D), a min-max cutting speed per tool variant (e.g. short / medium /
  long reach, each with its grade above it) and feed per tooth fz by cutter diameter.

Anything that cannot be placed exactly (a value outside every column, a row whose counts don't
match the header) skips the page with a warning. Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import Word, _cx, _lines

BRAND = "Kennametal"
NUM = r"\d+(?:,\d+)?"
GRADE_RE = re.compile(r"^(?:K[A-Z]{0,4}\d{1,4}[A-Z]{0,2}\d*|W[PUSKM]\d+\w*|THM\w*|SP\d{4})$")   # Kennametal K..; WIDIA WP/WU/WS/WK/WM..
# grades printed only inside a logo image above the speed column (read from the page): (page, first word of
# the product) -> grade. Vol. 2 p987: the CFRP routers' "beyond KCN05" badge
# misprinted material-group numbers: page -> ((previous row's number, printed number), the true number).
# p881 side milling (A): P rows 0-5 then "4", which is P6 (the slotting table above prints P6 with the
# same speed ratio)
ROW_MISPRINTS = {881: ((5, 4), 6)}
GRADE_IN_IMAGE = {(987, "Compression-Style"): "KCN05", (987, "Down-Cut"): "KCN05", (987, "Bur-Style"): "KCN05"}
COATINGS = ("Uncoated", "TiAlN", "AlTiN", "TiCN", "TiN", "ZrN", "AlCrN")


def _printable(t: str) -> str:
    return "".join(ch for ch in t if ch.isprintable()).strip()


def num(t: str) -> float:
    return float(t.replace(",", "."))


def _title(lines) -> Tuple[str, str]:
    """(series, product line), e.g. ('High-Performance DUO-LOCK Modular End Mills', 'HARVI UKDV ...')."""
    series = product = ""
    for y, ws in lines[:12]:
        t = _printable(" ".join(w[4] for w in ws).replace("®", "").replace("™", ""))
        if y < 20 and not series:
            series = t
        elif 50 < y < 90 and "•" in t and not product:
            product = " ".join(p.strip() for p in t.split("•") if p.strip())
    return series, product


def _is_endmill_header(ws) -> bool:
    return {"Group", "ap", "ae"} <= {w[4] for w in ws} and "mm" in [w[4] for w in ws]


def parse_endmill_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """A page can hold more than one table (e.g. HARVI II Trochoidal at ae 10 % and ae 5 % of D1); each
    starts at its own '... • ... ' product line above its header."""
    lines = _lines(page)
    heads = [i for i, (y, ws) in enumerate(lines) if _is_endmill_header(ws)]
    if len(heads) <= 1:
        return _parse_endmill_table(page, source, lines, None)
    split = _split_endmill_tables(page, source, lines, heads)
    if split[0]:
        return split          # tables read under their own header and product line (warnings for any that weren't)
    first = _parse_endmill_table(page, source, lines, None)
    if len(first[0]) and not split[1]:
        return first
    # tables with no product line of their own (WIDIA p504 ALUFLASH: 2- and 3-flute tables under one
    # page title): read each under the page title; a table printed twice with the same values is one table
    # A table takes the nearest "... • ..." title line above it (WIDIA p534: 7N01 x3, then 7N21) and the
    # cut named at the end of its feed heading ("Recommended feed per tooth ... (A) – chamfering")
    page_title = _title(lines)
    out, warnings, seen = [], [], {}
    for k, h in enumerate(heads):
        lo = min(i for i in range(heads[k - 1] + 1 if k else 0, h + 1) if lines[h][0] - lines[i][0] < 80)
        part = lines[lo:heads[k + 1]] if k + 1 < len(heads) else lines[lo:]
        t = max((i for i in range(h) if lines[i][0] > 50 and "•" in " ".join(w[4] for w in lines[i][1])), default=None)
        title = page_title
        if t is not None:
            title = (page_title[0], " ".join(p.strip() for p in _printable(" ".join(w[4] for w in lines[t][1])
                                                                           .replace("®", "").replace("™", "")).split("•") if p.strip()))
        cut = next((m.group(1).lower() for y, ws in lines[lo:h] if lines[h][0] - y < 60
                    for m in [re.search(r"(?:[–—-]|\(fz\))\s*((?:semi-)?finishing|roughing|chamfering)\s*$",
                                       " ".join(w[4] for w in ws).replace("ﬁ ", "fi").replace("ﬁ", "fi"), re.I)] if m), "")
        if out and any(w[4] == "SFM" for y, ws in part if y < lines[h][0] for w in ws):
            continue          # the inch reprint of the metric table above it (WIDIA p533: SFM and IPT)
        r, w = _parse_endmill_table(page, source, part, title)
        warnings += w
        for row in r:
            if cut and cut not in row["operation"]:
                row["operation"] = "; ".join(x for x in (cut, row["operation"]) if x)
            key = (row["grade"], row["tool_family"], row["material_code"], row["operation"], row["dc_min_mm"], row["feed_type"])
            vals = (row["fn_mid_mm_rev"], row["vc_at_fn_min_m_min"], row["vc_at_fn_max_m_min"])
            if key in seen:
                if seen[key] != vals:
                    warnings.append(f"page {page.number + 1} ({title[1]}): table {k + 1} differs from an earlier "
                                    f"table with no title of its own; left out")
                    break
                continue
            seen[key] = vals
            out.append(row)
    return (out, warnings) if out else split


def _split_endmill_tables(page: pymupdf.Page, source: str, lines, heads) -> Tuple[List[Dict], List[str]]:
    starts = []
    for h in heads:
        # a "... • ..." product line, or a bulleted series line ("■ F1AA...WS—WM", the bullet extracting
        # as a control character; vol. 2 p980/981)
        t = max((i for i in range(h) if 50 < lines[i][0] and lines[h][0] - lines[i][0] < 200
                 and ("•" in " ".join(w[4] for w in lines[i][1]) or lines[i][1][0][4] in ("\x03", "■"))),
                default=None)
        if t is None:
            return [], [f"page {page.number + 1}: {len(heads)} end mill tables but no product line above one; skipped"]
        starts.append(t)
    out, warnings = [], []
    series, _ = _title(lines)
    for k, t in enumerate(starts):
        part = lines[t:starts[k + 1]] if k + 1 < len(starts) else lines[t:]
        prod = " ".join(p.strip() for p in _printable(" ".join(w[4] for w in lines[t][1] if w[4] not in ("\x03", "■"))
                                                      .replace("®", "").replace("™", "")).split("•") if p.strip())
        r, w = _parse_endmill_table(page, source, part, (series, prod))
        out, warnings = out + r, warnings + w
    return out, warnings


def _parse_endmill_table(page: pymupdf.Page, source: str, lines, title) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    hdr = next(((i, y, ws) for i, (y, ws) in enumerate(lines) if _is_endmill_header(ws)), None)
    if not hdr:
        return [], []
    hi, hy, hws = hdr
    series, product = title or _title(lines)
    # vc column groups: each "min" ... "max" pair; diameters follow "mm"
    mins = [w for w in hws if w[4].lower() == "min"]
    maxs = [w for w in hws if w[4].lower() == "max"]
    starts = [w for w in hws if w[4].lower() == "start"]     # some WIDIA tables print min / Start / max
    if len(starts) != len(mins):
        starts = []
    mm_x = next(w[2] for w in hws if w[4] == "mm")
    # WIDIA p525 75N2 TiAlN-LT1: a "Metric" table printed in SFM and inch per tooth (IPT), the metric
    # diameters written with a point
    inch = any(w[4] == "SFM" for y, ws in lines[:hi] if hy - 80 < y < hy for w in ws)
    diam_re = r"\d+(?:[.,]\d+)?" if inch else NUM
    diams = [(_cx(w), num(w[4])) for w in hws if w[0] > mm_x and re.fullmatch(diam_re, w[4])]
    if not mins or len(mins) != len(maxs) or not diams:
        return [], [f"{where}: end mill table header not recognised; skipped"]
    vc_cols = [((a[0] + b[2]) / 2, a[0] - 8, b[2] + 8) for a, b in zip(mins, maxs)]
    # grade above each vc column, and an optional variant label (short / medium / long reach)
    above = [(y, ws) for y, ws in lines[:hi] if hy - 80 < y < hy]
    grades = [None] * len(vc_cols)
    variants = [""] * len(vc_cols)
    for y, ws in above:
        for w in ws:
            k = min(range(len(vc_cols)), key=lambda c: abs(vc_cols[c][0] - _cx(w)))
            if abs(vc_cols[k][0] - _cx(w)) > 40:
                continue
            if GRADE_RE.match(w[4]) or w[4] in COATINGS:     # general-purpose end mills are sold by coating
                grades[k] = w[4]
            elif w[4] == "UNCOATED":                          # WIDIA ALUFLASH p504
                grades[k] = "Uncoated"
            elif "/" in w[4] and GRADE_RE.match(w[4].split("/")[0]):     # "WP15PE/TiAIN": grade / coating
                grades[k] = w[4].split("/")[0]
            elif w[4] in ("short", "medium", "long", "extra-long", "standard", "stub"):
                variants[k] = w[4]
    if None in grades and (page.number + 1, product.split()[0]) in GRADE_IN_IMAGE:
        grades = [g or GRADE_IN_IMAGE[(page.number + 1, product.split()[0])] for g in grades]
    if None in grades:
        # general-purpose end mills are sold by coating, named in the title ("... Application Data • TiAlN • Metric")
        coat = next((c for c in COATINGS if re.search(rf"\b{c}\b", product)), None)
        if not coat:
            return [], [f"{where} ({product}): a speed column has no grade above it; skipped"]
        grades = [g or coat for g in grades]
    # "Finishing" / "Roughing" over side-by-side speed blocks
    stage_ws = sorted((w for _, ws in above for w in ws if w[4] in ("Finishing", "Roughing")), key=lambda w: w[0])
    stage = [w[4].lower() for w in stage_ws] if len(stage_ws) == len(vc_cols) else [""] * len(vc_cols)
    # Bur-Style Router CBDB (vol. 2 p987): "Feed per Revolution — fz information is for side milling"
    per_rev = "Feed per Revolution" in " ".join(" ".join(w[4] for w in ws) for _, ws in above)
    slot_note = "reduce fz by 20%" if re.search(r"slotting \(B\), reduce fz by 20%", " ".join(" ".join(w[4] for w in ws) for _, ws in lines)) else ""

    # rows: group number near the left, then engagement, vc min-max per column, "fz", fz per diameter
    rows = []
    letters = []   # (y, letter) of the centred ISO letters
    for y, ws in lines[hi + 1:]:
        texts = ["fz" if w[4] in ("Fz", "IPT") else w[4] for w in ws]
        if texts and texts[0] in ("NOTE:",) or y > 780:
            break
        for w in ws:
            if len(w[4]) == 1 and w[4] in "PMKNSHC" and 20 < w[0] < 66:
                letters.append((y, w[4]))
        # right-hand pages sit further right; a digit followed by "x" is the ap engagement ("1 x D")
        nw = next((w for i, w in enumerate(ws) if 60 < w[0] < 92 and re.fullmatch(r"\d", w[4])
                   and not (i + 1 < len(ws) and ws[i + 1][4] == "x")), None)
        if not nw and "fz" in texts:
            # the number extracted as a line of its own a few points off the row (WIDIA p526 75N5 P3)
            nw = next((l[0] for ly, l in lines if len(l) == 1 and abs(ly - y) < 5 and 60 < l[0][0] < 92
                       and re.fullmatch(r"\d", l[0][4])), None)
        if not nw or "fz" not in texts:
            continue
        n = int(nw[4])
        fix = ROW_MISPRINTS.get(page.number + 1)
        if fix and rows and (rows[-1][1], n) == fix[0]:
            n = fix[1]
        rows.append((y, n, ws))
    if not rows:
        return [], [f"{where} ({product}): no material rows found; skipped"]
    # split into letter blocks where the numbering restarts, then match each block to the letter in its span
    blocks, cur = [], []
    for r in rows:
        if cur and r[1] <= cur[-1][1]:
            blocks.append(cur)
            cur = []
        cur.append(r)
    blocks.append(cur)
    out: List[Dict] = []
    for bi, block in enumerate(blocks):
        top = block[0][0] - 4
        bottom = blocks[bi + 1][0][0] - 4 if bi + 1 < len(blocks) else block[-1][0] + 6
        ls = {g for y, g in letters if top <= y <= bottom}
        if len(ls) < 1:
            return [], [f"{where} ({product}): block of rows {block[0][1]}-{block[-1][1]} has letters {sorted(ls)}; skipped"]
        span = [(y, g) for y, g in letters if top <= y <= bottom]
        for y, n, ws in block:
            # WavCut p543 numbers M1 M2 S3 S4 straight on: a block can hold two letters, each centred on its rows
            letter = min(span, key=lambda t: abs(t[0] - y))[1]
            texts = ["fz" if w[4] in ("Fz", "IPT") else w[4] for w in ws]
            k = texts.index("fz")
            ap_max = bool(re.search(r"\bap1? max\b", " ".join(texts[:k]), re.I))     # "ap max, 0,4 x D": full flute length, only ae given
            # "0.,104" (WIDIA p526 75N5 P3): a doubled separator
            fz_words = [w[:4] + (w[4].replace(",,", ",").replace(".,", ","),) + tuple(w[5:]) for w in ws[k + 1:]]
            fz_words = [w for w in fz_words if re.fullmatch(r"\d*[.,]\d+" if inch else NUM, w[4])]
            if len(fz_words) != len(diams):
                return [], [f"{where} ({product}): row {letter}{n} has {len(fz_words)} fz values for {len(diams)} diameters; skipped"]
            # engagement: "<num> x D" occurrences, in order: side ap, side ae, slot ap
            eng, j = [], 0
            while j < k:
                # "0.4 x D" (p881 P6) is the same misprinted with a point
                if j + 2 < k and re.fullmatch(r"\d+(?:[.,]\d+)?", texts[j]) and texts[j + 1] == "x" \
                        and texts[j + 2].startswith("D"):
                    eng.append(num(texts[j].replace(".", ",")))
                    j += 3
                else:
                    j += 1
            # speeds: one number under each "min" and "max" heading (sometimes joined by a dash);
            # a lone dash under a column means the tool isn't recommended for this material
            speeds: List[object] = [None] * len(vc_cols)
            heads = ([(_cx(mw), c, 0) for c, mw in enumerate(mins)] + [(_cx(xw), c, 1) for c, xw in enumerate(maxs)]
                     + [(_cx(sw), c, 2) for c, sw in enumerate(starts)])
            got = [[None, None, None] for _ in vc_cols]
            dash = [False] * len(vc_cols)
            eng_nums = {id(ws[j]) for j in range(k - 1) if texts[j + 1] == "x"}     # "0,2 x D" between speed columns is engagement
            for w in ws[:k]:
                if w[0] < vc_cols[0][1] - 10 or id(w) in eng_nums:
                    continue
                hx, c, side_ = min(heads, key=lambda h: abs(h[0] - _cx(w)))
                if re.fullmatch(NUM, w[4]):
                    if abs(hx - _cx(w)) > 14 or got[c][side_] is not None:
                        return [], [f"{where} ({product}): row {letter}{n} has a speed outside the columns; skipped"]
                    got[c][side_] = num(w[4])
                elif w[4] in ("-", "–", "—") and vc_cols[c][1] <= _cx(w) <= vc_cols[c][2]:
                    dash[c] = True
            for c in range(len(vc_cols)):
                if got[c][0] is not None and got[c][1] is not None:
                    speeds[c] = (got[c][0], got[c][1], got[c][2])
                elif got[c] == [None, None, None] and dash[c]:
                    speeds[c] = "n/a"
            if None in speeds:
                return [], [f"{where} ({product}): row {letter}{n} is missing a speed; skipped"]
            if ap_max:
                eng = [None] + eng      # no ap value printed: the first "x D" is ae
            side = (f"side milling ap max ae {eng[1]:g}xD" if ap_max and len(eng) >= 2 else
                    f"side milling ap {eng[0]:g}xD ae {eng[1]:g}xD" if len(eng) >= 2 else "")
            # finishing / roughing blocks side by side: each speed column has its own engagement to its left
            col_side = [side] * len(vc_cols)
            if ap_max and len(vc_cols) > 1 and len(eng) == len(vc_cols) + 1:
                col_side = [f"side milling ap max ae {e:g}xD" for e in eng[1:]]
            for c, sp in enumerate(speeds):
                if sp == "n/a":
                    continue
                vmin, vmax, vstart = sp
                printed = {}
                if inch:
                    printed = {"sfm": [vmin, vstart, vmax]}
                    vmin, vmax, vstart = (round(v / 3.28084, 1) if v is not None else None for v in (vmin, vmax, vstart))
                for (dx, d), fw in zip(diams, fz_words):
                    out.append({
                        "brand": BRAND, "grade": grades[c], "catalog_number": "",
                        "tool_family": product or series, "operation": "; ".join(x for x in (stage[c], variants[c] and f"{variants[c]} reach", col_side[c]) if x),
                        "iso_group": letter, "material_code": f"{letter}{n}", "cmc_no": "", "material": f"Kennametal {letter}{n}",
                        "hardness": "", "hardness_hb": None, "application": "MILLING",
                        "feed_type": "fn" if per_rev else "fz", "values_paired": False, "dc_min_mm": d, "dc_max_mm": d,
                        "fn_min_mm_rev": None, "fn_max_mm_rev": None,
                        "fn_mid_mm_rev": round(num(fw[4]) * 25.4, 4) if inch else num(fw[4]),
                        "vc_at_fn_min_m_min": vmin, "vc_at_fn_mid_m_min": vstart, "vc_at_fn_max_m_min": vmax,
                        "modifiers": {"ap_side_xD": eng[0] if len(eng) > 0 else None, "ae_side_xD": eng[1] if len(eng) > 1 else None,
                                      "ap_slot_xD": eng[2] if len(eng) > 2 else None,
                                      "slotting": slot_note or None, "series": series,
                                      "note": "lower speed for roughing / harder material in the group, higher for finishing"}
                                     | ({"printed_inch": printed | {"ipt": num(fw[4])}} if inch else {}),
                        "source": source, "page": page.number + 1,
                    })
    return out, []


def parse_kennametal(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    product, product_page = "", -1
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            heading = _product_heading(page)
            if heading:
                product, product_page = heading, page.number
            # turning speed tables end a STEP 1 / 2 / 3 sequence whose STEP 2 page names the insert
            # family ("Negative Insert Geometry"); the last page heading may be a different product
            step = re.search(r"STEP 2\s*-\s*SELECT GRADE.*?\b([A-Z][\w-]*) Insert Geometry", t, re.S)
            if step:
                product, product_page = f"{step.group(1).upper()} INSERTS", page.number
            if "Group" not in t or "m/min" not in t:
                continue
            if "SFM" in t and ("SELECT CUTTING SPEED" in t or "MULTI-FUNCTION" in t) and "Grade" in t:
                # the product heading sits a few pages before its speed table; one further back
                # belongs to another product, so don't carry it that far
                fam = product if product and page.number - product_page <= MAX_PRODUCT_GAP else ""
                r, w = parse_turning_speed_page(page, source, fam)
                if not fam:
                    w = [f"page {page.number + 1}: no product heading within {MAX_PRODUCT_GAP} pages; "
                         f"rows have no tool family"] + w
            elif "Pocket" in t and "Condition" in t and "mm/r" in t:
                r, w = parse_indexable_drill_page(page, source)
            elif "fz" in t:
                r, w = parse_endmill_page(page, source)
            elif "Recommended Feed Rate" in t and "mm/r" in t:
                r, w = parse_solid_drill_page(page, source)
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings


# ---------------------------------------------------------------------------
# Turning: "SELECT CUTTING SPEED" / "DRILLING & TURNING MULTI-FUNCTION" pages. Blocks headed
# "<group description> m/min SFM", then "Material Group Grade MIN MAX MIN MAX", one row per grade
# (equivalent grades joined by "/"), the Kennametal group label (P0/P1, P2) on one of the block's rows.
# Multi-function pages give a Drilling and a Turning set side by side. SFM is checked against m/min.
# ---------------------------------------------------------------------------
KMT_GROUP_LABEL_RE = re.compile(r"^[PMKNSH]\d(?:/[PMKNSH]\d)*$")
MAX_PRODUCT_GAP = 6     # pages between a product heading and its turning speed table
MATERIAL_HEADINGS = {"STEEL", "STAINLESS STEEL", "CAST IRON", "NON-FERROUS MATERIALS", "HIGH-TEMP ALLOYS",
                     "HARDENED MATERIALS", "ALL MATERIALS"}


def _grades(t: str) -> Optional[List[str]]:
    gs = t.split("/")
    return gs if all(GRADE_RE.match(g) for g in gs) else None


def _join_slashes(ws: List[Word]) -> List[Word]:
    """'KBK45/' 'KB1340' -> 'KBK45/KB1340' (a grade list that wrapped at a slash)."""
    out: List[Word] = []
    for w in ws:
        if out and out[-1][4].endswith("/"):
            p = out.pop()
            w = (p[0], p[1], w[2], w[3], p[4] + w[4]) + tuple(w[5:])
        out.append(w)
    return out


def _sfm_ok(m: float, s: float) -> bool:
    return abs(m * 3.28084 - s) <= max(0.07 * s, 20)


def parse_turning_speed_page(page: pymupdf.Page, source: str, product: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if w[0] > 40]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    sets = None          # names of the m/min-SFM sets, left to right (Drilling / Turning)
    for y, ws in lines[:8]:
        t = [w[4] for w in ws]
        if t == ["Drilling", "Turning"]:
            sets = [("drilling", "DRILLING"), ("turning", "GENERAL TURNING")]
    out, warnings = [], []
    i = 0
    while i < len(lines):
        y, ws = lines[i]
        texts = [w[4] for w in ws]
        if "m/min" not in texts or "SFM" not in texts or i + 1 >= len(lines) or [w[4] for w in lines[i + 1][1]][:3] != ["Material", "Group", "Grade"]:
            i += 1
            continue
        desc = " ".join(t for t in texts if t not in ("m/min", "SFM"))
        mm_x = [_cx(w) for w in ws if w[4] == "m/min"]
        sfm_x = [_cx(w) for w in ws if w[4] == "SFM"]
        cols = [w for w in lines[i + 1][1] if w[4] in ("MIN", "MAX")]
        if len(cols) != 4 * len(mm_x) or len(sfm_x) != len(mm_x):
            warnings.append(f"{where}: {desc[:40]}: speed columns not recognised; block skipped")
            i += 1
            continue
        names = sets if sets and len(sets) == len(mm_x) else [("turning", "GENERAL TURNING")] * len(mm_x)
        body, j = [], i + 2
        while j < len(lines) and "m/min" not in [w[4] for w in lines[j][1]] \
                and any(_grades(w[4]) or KMT_GROUP_LABEL_RE.match(w[4]) for w in _join_slashes(lines[j][1])):
            body.append((lines[j][0], _join_slashes(lines[j][1])))
            j += 1
        labels = [w[4] for y2, ws2 in body for w in ws2 if KMT_GROUP_LABEL_RE.match(w[4])]
        if len(labels) != 1:
            warnings.append(f"{where}: {desc[:40]}: {len(labels)} group labels in block; skipped")
            i = j
            continue
        groups = labels[0].split("/")
        found = []        # (grade, operation, application, vc min, vc max, printed grade cell)
        for y2, ws2 in body:
            if all(KMT_GROUP_LABEL_RE.match(w[4]) for w in ws2):
                continue          # the group label on a line of its own
            gw = next((w for w in ws2 if _grades(w[4])), None)
            vals = [w for w in ws2 if re.match(r"^\d{1,4}$", w[4]) or w[4] == "*"]   # * = not for this set
            if gw is None or len(vals) != len(cols):
                warnings.append(f"{where}: {desc[:40]}: row {' '.join(w[4] for w in ws2)[:40]!r} doesn't fill the columns; skipped")
                continue
            if any(abs(_cx(v) - _cx(c)) > 15 for v, c in zip(vals, cols) if v[4] != "*"):
                warnings.append(f"{where}: {desc[:40]} {gw[4]}: value outside its column; skipped")
                continue
            for k, (op, app) in enumerate(names):
                if any(v[4] == "*" for v in vals[4 * k:4 * k + 4]):
                    continue
                lo, hi, slo, shi = (float(v[4]) for v in vals[4 * k:4 * k + 4])
                if not (_sfm_ok(lo, slo) and _sfm_ok(hi, shi)):
                    warnings.append(f"{where}: {desc[:40]} {gw[4]}: m/min {lo:g}-{hi:g} vs SFM {slo:g}-{shi:g} disagree; skipped")
                    continue
                for grade in _grades(gw[4]):
                    found.append((grade, op, app, lo, hi, gw[4]))
        # a grade can be listed on two rows of a block ('KCP10/KCP10B' and 'KCP10B'); keep it only if
        # both give the same speeds, since the rows would share one cutting_data key
        speeds: Dict[Tuple[str, str], set] = {}
        for grade, op, app, lo, hi, _ in found:
            speeds.setdefault((grade, op), set()).add((lo, hi))
        unclear = sorted(f"{g} ({op})" for (g, op), v in speeds.items() if len(v) > 1)
        if unclear:
            warnings.append(f"{where}: {desc[:40]}: {unclear} listed twice with different speeds; left out")
        for grade, op, app, lo, hi, row_text in found:
            if len(speeds[(grade, op)]) == 1:
                for g in groups:
                    out.append({
                        "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": product,
                        "operation": op, "iso_group": g[0], "material_code": g, "cmc_no": "",
                        "material": f"{g} {desc}", "hardness": "", "hardness_hb": None, "application": app,
                        "feed_type": "fn", "values_paired": False, "dc_min_mm": None, "dc_max_mm": None,
                        "fn_min_mm_rev": None, "fn_mid_mm_rev": None, "fn_max_mm_rev": None,
                        "vc_at_fn_min_m_min": lo, "vc_at_fn_mid_m_min": None, "vc_at_fn_max_m_min": hi,
                        "ap_mm": None,
                        "modifiers": {"same_row_as": row_text} if "/" in row_text else {},
                        "source": source, "page": page.number + 1})
        i = j
    return out, warnings


def _product_heading(page: pymupdf.Page) -> str:
    ls = _lines(page)
    t = " ".join(w[4] for w in ls[0][1]).strip() if ls else ""
    return "" if t.upper() in MATERIAL_HEADINGS or not t.isupper() and not t.startswith("TopSwiss") else t


# ---------------------------------------------------------------------------
# Indexable drills (Drill Fix DFR/DFSP/DFT, HTS): per material group and cutting condition
# (S stable / U unstable / I interrupted) a vc min / starting value / max, a feed range per drill-size
# column, and the outboard (O) and inboard (I) insert geometry + grade printed above and below it.
# ---------------------------------------------------------------------------
PMKNSH = "PMKNSH"
CONDITIONS = {"S": "stable", "U": "unstable", "I": "interrupted"}
DRANGE_RE = re.compile(r"^(\d+(?:,\d+)?)-(\d+(?:,\d+)?)mm$")


def parse_indexable_drill_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]    # drop the margin tab text
    lines = [(y, ws) for y, ws in lines if ws]
    where = f"page {page.number + 1}"
    series_, product = _title(lines)
    find = lambda word: next((w for y, ws in lines for w in ws if w[4] == word), None)
    cond_h, pocket_h, group_h, mat_h = find("Condition"), find("Pocket"), find("Group"), find("Material")
    dline = next(((y, ws) for y, ws in lines if any(DRANGE_RE.match(w[4]) for w in ws) and "min" in [w[4] for w in ws]), None)
    if not all((cond_h, pocket_h, group_h, mat_h, dline)):
        return [], [f"{where} ({product}): indexable drill header not recognised; skipped"]
    cx, px, gx, lx = cond_h[0], pocket_h[0], group_h[0], mat_h[0]
    diams = [(_cx(w), tuple(num(v) for v in DRANGE_RE.match(w[4]).groups())) for w in dline[1] if DRANGE_RE.match(w[4])]
    vc_heads = [_cx(w) for w in dline[1] if w[4] in ("min", "Value", "max")]
    # drill series above each diameter column ("DFR02...", "DFT03")
    above = [(y, ws) for y, ws in lines if dline[0] - 14 < y < dline[0]]
    series = []
    for dx, _ in diams:
        s_ = [w[4].rstrip(".") for y, ws in above for w in ws if re.match(r"^[A-Z]{2,4}\d{2}", w[4]) and abs(_cx(w) - dx) < 22]
        series.append(s_[0] if len(s_) == 1 else "")
    if len(vc_heads) != 3 or not diams:
        return [], [f"{where} ({product}): speed / diameter columns not recognised; skipped"]
    body = [(y, ws) for y, ws in lines if y > dline[0] + 4]
    pockets = [(y, ws[0][4], [w[4] for w in ws[1:]]) for y, ws in body
               if ws and ws[0][4] in ("O", "I") and abs(ws[0][0] - px) < 8 and len(ws) == 3]
    conds, letters, numbers = [], [], []
    for y, ws in body:
        for w in ws:
            if w[4] in PMKNSH and len(w[4]) == 1 and abs(w[0] - lx) < 8:
                letters.append((y, w[4]))
            elif re.fullmatch(r"\d", w[4]) and abs(w[0] - gx) < 8:
                numbers.append((y, int(w[4])))
        c = next((w for w in ws if w[4] in CONDITIONS and abs(w[0] - cx) < 8), None)
        if c and "mm/r" in [w[4] for w in ws]:
            conds.append((y, c[4], ws))
    # groups of conditions: a new group starts at S (or when a condition repeats)
    clusters: List[List] = []
    for c in conds:
        if not clusters or c[1] == "S" or c[1] in [x[1] for x in clusters[-1]]:
            clusters.append([])
        clusters[-1].append(c)
    rows = []
    for cl in clusters:
        top, bottom = cl[0][0] - 6, cl[-1][0] + 6
        ns = [n for y, n in numbers if top <= y <= bottom]
        if len(ns) != 1:
            return [], [f"{where} ({product}): a condition block has group numbers {ns}; skipped"]
        rows.append((cl[0][0], ns[0], cl))
    try:
        blocks = _letter_blocks(rows, letters, where, product)
    except ValueError as e:
        return [], [f"{e}; skipped"]
    out = []
    for letter, block in blocks:
        for _, n, cl in block:
            for y, cond, ws in cl:
                # not the condition, the group number (often on the U line) or the material column
                vals = [w for w in ws if re.fullmatch(r"\d{1,4}", w[4]) and abs(w[0] - cx) > 20
                        and abs(w[0] - gx) >= 8 and abs(w[0] - lx) >= 8]
                feeds = [w for w in ws if FEED_RANGE_RE.match(w[4])]
                if len(vals) != 3 or any(abs(_cx(v) - h) > 14 for v, h in zip(vals, vc_heads)) or len(feeds) != len(diams) \
                        or any(abs(_cx(f) - d[0]) > 25 for f, d in zip(feeds, diams)):
                    return [], [f"{where} ({product}): row {letter}{n} {cond} doesn't fit the columns; skipped"]
                near = {p: (g, gr) for py, p, (g, gr) in pockets if abs(py - y) < 9}
                if set(near) != {"O", "I"}:
                    return [], [f"{where} ({product}): row {letter}{n} {cond} has inserts {sorted(near)}; skipped"]
                vmin, vstart, vmax = (float(v[4]) for v in vals)
                for (dx, (d0, d1)), f, ser in zip(diams, feeds, series):
                    a, b = (num(x) for x in FEED_RANGE_RE.match(f[4]).groups())
                    out.append({
                        "brand": BRAND, "grade": near["O"][1], "catalog_number": ser, "tool_family": product or series_,
                        "operation": f"{CONDITIONS[cond]} cutting conditions; outboard {near['O'][0]} {near['O'][1]}, "
                                     f"inboard {near['I'][0]} {near['I'][1]}",
                        "iso_group": letter, "material_code": f"{letter}{n}", "cmc_no": "", "material": f"Kennametal {letter}{n}",
                        "hardness": "", "hardness_hb": None, "application": "DRILLING",
                        "feed_type": "fn", "values_paired": False, "dc_min_mm": d0, "dc_max_mm": d1,
                        "fn_min_mm_rev": a, "fn_mid_mm_rev": None, "fn_max_mm_rev": b,
                        "vc_at_fn_min_m_min": vmin, "vc_at_fn_mid_m_min": vstart, "vc_at_fn_max_m_min": vmax,
                        "modifiers": {"condition": CONDITIONS[cond],
                                      "outboard_insert": {"geometry": near["O"][0], "grade": near["O"][1]},
                                      "inboard_insert": {"geometry": near["I"][0], "grade": near["I"][1]},
                                      "speed_note": "min / starting value / max"},
                        "source": source, "page": page.number + 1})
    return out, []


# ---------------------------------------------------------------------------
# Solid carbide drills: "GOdrill • B04_CPG Series • Grade KC7325 • Flood Coolant • ... • Metric"
# ---------------------------------------------------------------------------
FEED_RANGE_RE = re.compile(r"^(\d+,\d+)-(\d+,\d+)$")


def _letter_blocks(rows, letters, where, product):
    """Split rows (y, number, ws) where numbering restarts; each block takes the one ISO letter
    printed within its span. Returns [(letter, block)] or raises ValueError with a reason."""
    blocks, cur = [], []
    for r in rows:
        if cur and r[1] <= cur[-1][1]:
            blocks.append(cur)
            cur = []
        cur.append(r)
    if cur:
        blocks.append(cur)
    out = []
    for bi, block in enumerate(blocks):
        top = block[0][0] - 4
        bottom = blocks[bi + 1][0][0] - 4 if bi + 1 < len(blocks) else block[-1][0] + 8
        span = [(y, g) for y, g in letters if top <= y <= bottom]
        if not span:
            raise ValueError(f"{where} ({product}): block of rows {block[0][1]}-{block[-1][1]} has letters []")
        # a block numbered straight on across two letters (1-3 under P, 4-6 under N): each row takes
        # the letter printed nearest it, the letters being centred on their rows
        for r in block:
            letter = min(span, key=lambda t: abs(t[0] - r[0]))[1]
            if out and out[-1][0] == letter and out[-1][1][-1][0] < r[0] and out[-1][2] == bi:
                out[-1][1].append(r)
            else:
                out.append((letter, [r], bi))
    return [(letter, block) for letter, block, _ in out]


def parse_solid_drill_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """One or more tables, each under its own "Series • Grade ... • Metric" title (B707 p150: KC7315,
    KN15 and KCMS15 tables on one page)."""
    lines = _lines(page)
    starts = [i for i, (y, ws) in enumerate(lines) if "Grade" in [w[4] for w in ws] and "•" in " ".join(w[4] for w in ws)
              and y > 55]
    if not starts:
        return [], []
    out, warnings = [], []
    for k, i in enumerate(starts):
        end = starts[k + 1] if k + 1 < len(starts) else len(lines)
        r, w = _solid_drill_table(page, source, lines[i:end])
        out, warnings = out + r, warnings + w
    return out, warnings


def _solid_drill_table(page: pymupdf.Page, source: str, lines) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    title = _printable(" ".join(w[4] for w in lines[0][1]).replace("™", "").replace("®", ""))
    hdr = next(((i, y, ws) for i, (y, ws) in enumerate(lines)
                if {"Group", "min", "max"} <= {w[4] for w in ws} and "Value" in [w[4] for w in ws]), None)
    if not title or not hdr:
        return [], []
    hi, hy, hws = hdr
    parts = [p.strip() for p in title.split("•") if p.strip()]
    grade = next((p.split()[-1] for p in parts if p.startswith("Grade")), "")
    product = " ".join(p for p in parts[:2] if not p.startswith("Grade"))
    coolant = next((p for p in parts if "oolant" in p), "")
    if not GRADE_RE.match(grade):
        return [], [f"{where} ({product}): grade '{grade}' not recognised; skipped"]
    heads = {w[4]: _cx(w) for w in hws if w[4] in ("min", "Value", "max")}
    max_x = next(w[2] for w in hws if w[4] == "max")
    diams = [(_cx(w), num(w[4])) for w in hws if w[0] > max_x + 10 and re.fullmatch(NUM, w[4])]
    rows, letters = [], []
    for y, ws in lines[hi + 1:]:
        if y > 780:
            break
        for w in ws:
            if len(w[4]) == 1 and w[4] in "PMKNSHC" and 20 < w[0] < 66:
                letters.append((y, w[4]))
        nw = next((w for w in ws if 60 < w[0] < 85 and re.fullmatch(r"\d", w[4])), None)
        if nw and "mm/r" in [w[4] for w in ws]:
            rows.append((y, int(nw[4]), ws))
    if not rows or not diams:
        return [], [f"{where} ({product}): no drill rows found; skipped"]
    try:
        blocks = _letter_blocks(rows, letters, where, product)
    except ValueError as e:
        return [], [f"{e}; skipped"]
    out: List[Dict] = []
    for letter, block in blocks:
        for y, n, ws in block:
            texts = [w[4] for w in ws]
            k = texts.index("mm/r")
            vc = {}
            for w in ws[:k]:
                if re.fullmatch(NUM, w[4]) and w[0] > heads["min"] - 20:
                    h = min(heads, key=lambda h: abs(heads[h] - _cx(w)))
                    if abs(heads[h] - _cx(w)) > 16 or h in vc:
                        return [], [f"{where} ({product}): row {letter}{n} speed outside the columns; skipped"]
                    vc[h] = num(w[4])
            tail: List = []
            for w in ws[k + 1:]:
                # "0,15" "–0,25" (p229 P5) or "0,29–" "0,38" (p243 K1) extracted as two words: one range
                if tail and w[0] - tail[-1][2] < 8 and (
                        re.fullmatch(r"[–-]\d+[.,]\d+", w[4]) and re.fullmatch(r"\d+[.,]\d+", tail[-1][4])
                        or re.fullmatch(r"\d+[.,]\d+", w[4]) and re.fullmatch(r"\d+[.,]\d+[–-]", tail[-1][4])):
                    tail[-1] = (tail[-1][0], tail[-1][1], w[2], w[3],
                                tail[-1][4].rstrip("–-") + "-" + w[4].lstrip("–-"))
                else:
                    tail.append(w)
            feeds = [w for w in tail if FEED_RANGE_RE.match(w[4]) or w[4] in ("-", "–")]
            if len(vc) != 3 or len(feeds) != len(diams):
                return [], [f"{where} ({product}): row {letter}{n} has {len(vc)} speeds / {len(feeds)} feeds "
                                    f"for {len(diams)} diameters; skipped"]
            for (dx, d), fw in zip(diams, feeds):
                if not FEED_RANGE_RE.match(fw[4]):
                    continue
                fmin, fmax = (num(v) for v in FEED_RANGE_RE.match(fw[4]).groups())
                out.append({
                    "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": product,
                    "operation": coolant, "iso_group": letter, "material_code": f"{letter}{n}", "cmc_no": "",
                    "material": f"Kennametal {letter}{n}", "hardness": "", "hardness_hb": None,
                    "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                    "dc_min_mm": d, "dc_max_mm": d,
                    "fn_min_mm_rev": fmin, "fn_mid_mm_rev": None, "fn_max_mm_rev": fmax,
                    "vc_at_fn_min_m_min": vc["min"], "vc_at_fn_mid_m_min": vc["Value"], "vc_at_fn_max_m_min": vc["max"],
                    "modifiers": {"note": "speed min / starting value / max; feed range at this drill diameter",
                                  "title": title},
                    "source": source, "page": page.number + 1,
                })
    return out, []
