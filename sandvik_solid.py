"""Read Sandvik Coromant solid round tool cutting data (Solid round tools catalog C-2900-25)
without an LLM.

The catalog prints no insert grade in these tables: each table belongs to one or more tool
families ("CoroMill Plura solid carbide end mill for heavy roughing", "CoroDrill 860-PM",
"CoroTap 200", "CoroReamer 435 -XF"). As for ISCAR's and Seco's solid tools, the tool family is
stored as the grade, with a note.

Table layouts handled (only "Metric values" tables are read; the inch tables repeat them):

* Milling ("Cutting speed recommendations"): one row per material (MC code), and for each
  engagement column (e.g. "ae = 1.0 x DC / ap = 0.5 x DC") a feed code (A01...) and a speed. The
  "Feed recommendations" table below turns each feed code into a feed per tooth for each cutter
  diameter Dc. One row per family x engagement x material x diameter.

Several metric tables in this catalog label their columns with inch or ft units ("Feed (fn),
inch/rev" over 0.10-0.14-0.24); the values are metric, as the section heading and the inch table
that follows show, so the section heading decides the unit.

Only page text is read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import BRAND, _cx, _lines
from sandvik_drilling import is_drilling_block_page, is_drilling_speed_page

# MC codes, e.g. P1.2.Z.AN, P2.5.Z.HT.1, K5.1.C.NS. Misprinted codes ("P1..Z.AN", "P.1..Z.AN")
# don't match and their rows are left out rather than guessed.
MC_RE = re.compile(r"^[PMKNSHO]\d+\.\d+\.[A-Z]\.[A-Z]{2}(?:\.\d)?$")
# Material codes misprinted in a reamer table (C-2900-25 p490 / p495, CoroReamer 435 / 835): 'P.1..Z.AN' on the
# "Hardened and tempered" line with kc1 639 is P1.1.Z.HT, the code the catalog gives that material elsewhere
MC_FIXES = {"P.1..Z.AN": "P1.1.Z.HT"}
CMC_RE = re.compile(r"^\d{2}\.\d{1,3}(?:/\d{2}\.\d{1,3})?$")
FEED_CODE_RE = re.compile(r"^[A-Z]\d{2}$")
# Feed codes a speed table uses that the page's feed table doesn't print (Dura p4 F09 for aluminium and
# copper at ae 0.1 x DC; C-2900-25 p190 K08 for nickel superalloys), with the stand-in chosen with the user
MISSING_FEED_CODES = {
    "F09": ("F03", "the feed the same aluminium rows get for the ae 1.0 and 0.5 x DC cuts; at ae 0.1 x DC "
                   "the real feed is probably higher"),
    "K08": ("K07", "the lowest feeds in the table, used for titanium and hardened steel"),
}
NUM_RE = re.compile(r"^\d*\.?\d+$")
GRADE_NOTE = "the table prints no grade; the tool family is used as the grade"


def _num(t: str) -> Optional[float]:
    return float(t) if NUM_RE.match(t) else None


def _clean(t: str) -> str:
    return re.sub(r"\s+", " ", t.replace("®", "").replace("™", "")).strip()


def _material_row(ws, value_x: float) -> Optional[Dict]:
    """MC code, CMC code, material text (words left of the first value column)."""
    mc = next((w for w in ws if MC_RE.match(w[4])), None)
    if mc is None:
        return None
    cmc = next((w[4] for w in ws if CMC_RE.match(w[4]) and w[0] > mc[0]), "")
    text = [w[4] for w in ws if w[0] > mc[2] + 1 and w[0] < value_x and w[4] != cmc]
    return {"mc": mc[4], "cmc": cmc, "material": " ".join(text),
            "y": mc[1]}


# ---------------------------------------------------------------------------
# Milling
# ---------------------------------------------------------------------------
TITLE_RE = re.compile(r"^(?:(Versatile|Optimized)\s*[-–]\s*)?(CoroMill.*)$")


def _feed_tables(lines) -> Tuple[Dict[str, Dict[float, float]], List[str]]:
    """Feed code -> {Dc mm: fz mm/tooth}. Each code's label sits between its metric row (above,
    '0.020') and its inch row (below, '.0008')."""
    feeds: Dict[str, Dict[float, float]] = {}
    warnings: List[str] = []
    dcs: List[Tuple[float, float]] = []
    for k, (y, ws) in enumerate(lines):
        # "Dc 1.000 2.000 ..." or, in the CoroMill Dura catalog, "DC mm 2.000 3.000 ..."
        vals = ws[2:] if len(ws) > 2 and ws[1][4] == "mm" else ws[1:]
        if ws and ws[0][4] in ("Dc", "DC") and len(vals) >= 2 and all(_num(w[4]) for w in vals):
            dcs = [(_cx(w), float(w[4])) for w in vals]
            continue
        if not dcs or not ws or not FEED_CODE_RE.match(ws[0][4]):
            continue
        code = ws[0][4]
        same = ws[2:] if len(ws) > 2 and ws[1][4] == "mm/tooth" else ws[1:]
        if len(same) >= 2 and all(re.match(r"^\d\.\d+$|^-$", w[4]) for w in same):
            # Dura: "F01 0.008 0.012 ..." or "I01 mm/tooth 0.020 ...": metric values on the code's line
            metric = [(y, same)]
        elif len(ws) != 1 or ws[0][0] > 60:
            continue
        else:
            # "-" marks a diameter the tool isn't made in
            metric = [l for l in lines[max(0, k - 3):k] if 0 < y - l[0] <= 9
                      and l[1] and all(re.match(r"^\d\.\d+$|^-$", w[4]) for w in l[1])
                      and any(w[4] != "-" for w in l[1])]
        if not metric:
            warnings.append(f"feed code {code}: no metric feed row found")
            continue
        row = {}
        for w in metric[-1][1]:
            if w[4] == "-":
                continue
            dc = min(dcs, key=lambda d: abs(d[0] - _cx(w)))
            if abs(dc[0] - _cx(w)) < 9:
                row[dc[1]] = float(w[4])
        if code in feeds and feeds[code] != row:
            warnings.append(f"feed code {code} printed twice with different values")
        feeds[code] = row
    return feeds, warnings


def parse_milling_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = _lines(page)
    warnings: List[str] = []
    feeds, fw = _feed_tables(lines)
    warnings += [f"{where}: {w}" for w in fw]
    rows: List[Dict] = []
    last_families: List[Tuple[str, str]] = []
    last_notes: List[str] = []
    headers = [k for k, (y, ws) in enumerate(lines)
               if any(w[4] == "HB" for w in ws) and sum(w[4] == "fz" for w in ws) >= 1]
    for h, k in enumerate(headers):
        y, ws = lines[k]
        prev_end = lines[headers[h - 1]][0] if h else 0
        # Tool families: title lines between the previous table and this header.
        families = []
        for ty, tws in lines:
            if prev_end < ty < y:
                m = TITLE_RE.match(_clean(" ".join(w[4] for w in tws)))
                if m and "cutting data" not in m.group(2).lower():
                    families.append((m.group(2), m.group(1) or ""))
        # Adjustments printed under the title ("increase +20% fz for end mills with shorter length 1,5 x D")
        notes, cur = [], None
        for ty, tws in lines:
            if prev_end < ty < y:
                t = _clean(" ".join(w[4] for w in tws))
                if re.match(r"^(increase|reduce)\b", t, re.I):
                    cur = t
                    notes.append(cur)
                elif cur is not None and re.fullmatch(r"[\w/,\- ]{3,40}", t) and tws[0][0] < 60:
                    notes[-1] = f"{notes[-1]} {t}"
                else:
                    cur = None
        if not notes and h:
            notes = last_notes
        last_notes = notes
        if not families and h and last_families:
            # A second table on the page with no title of its own belongs to the page's tool
            families = last_families
        if not families:
            warnings.append(f"{where}: table without a tool family title; skipped")
            continue
        last_families = families
        fz_x = sorted(w[0] for w in ws if w[4] == "fz")
        # "vc m/min" on the header line, or "vc" printed over "m/min" (CoroMill Dura)
        near = [w for ly, lws in lines if abs(ly - y) < 8 for w in lws]
        vc_x = sorted(w[0] for w in near if w[4] in ("vc", "Vc", "vC") and
                      any(v[4] == "m/min" and (0 < v[0] - w[2] < 10 or abs(v[0] - w[0]) < 12) for v in near))
        if len(vc_x) != len(fz_x):
            warnings.append(f"{where}: {len(fz_x)} feed columns but {len(vc_x)} m/min columns; skipped")
            continue
        # Some groups start with an "ae" column holding a per-material radial engagement.
        eng = [next((w for w in ws if w[4] in ("ae", "ap") and 0 < x - w[0] < 50), None) for x in fz_x]
        ae_x = [w[0] if w else None for w in eng]
        starts = [a if a is not None else x for a, x in zip(ae_x, fz_x)]
        bounds = starts[1:] + [10_000]
        # Engagement labels above each column group ("ae = 1.0 x DC", "ap = 0.5 x DC").
        conds = []
        for g, x0 in enumerate(starts):
            parts = []
            for ly, lws in lines:
                if y - 40 < ly < y:
                    t = " ".join(w[4] for w in lws if x0 - 8 <= w[0] < bounds[g] - 8
                                 and w[4] not in ("vc", "Vc", "m/min", "feet/min"))
                    t = re.sub(r"^=\s*(.*?)\s+(ae|ap)$", r"\2 = \1", t)   # subscript printed after the text
                    if t:
                        parts.append(t)
            conds.append(", ".join(parts))
        # Number of flutes, where a material is split into rows by it (ceramic end mills)
        zefp_x = next((_cx(w) for w in ws if w[4] == "ZEFP"), None)
        first_value_x = min(starts + ([zefp_x - 10] if zefp_x else []))
        end = lines[headers[h + 1]][0] if h + 1 < len(headers) else 10_000
        band = [(ry, rws) for ry, rws in lines[k + 1:] if ry < end]
        mats = []
        for ry, rws in band:
            this = _material_row(rws, first_value_x - 30)
            if this is None:
                continue
            hb = next((float(w[4]) for w in rws if first_value_x - 40 < w[0] < first_value_x - 12
                       and re.fullmatch(r"\d{2,3}", w[4])), None)
            hrc = next((w[4] for w in rws if re.fullmatch(r"\d+HRC", w[4])), None)
            this["hb"] = hb
            this["hardness"] = f"{hb:g} HB" if hb is not None else (hrc.replace("HRC", " HRC") if hrc else "")
            mats.append((ry, this))
        for ry, rws in band:
            if not any(FEED_CODE_RE.match(w[4]) for w in rws):
                continue
            # A value row belongs to the material on its line; flute sub-rows (ZEFP) are printed
            # just above and below the material's line.
            own = [m for my, m in mats if abs(my - ry) < 2.5]
            near_ = sorted(((abs(my - ry), m) for my, m in mats if abs(my - ry) < 10), key=lambda t: t[0])
            mat = own[0] if own else (near_[0][1] if near_ and zefp_x is not None else None)
            if mat is None:
                continue
            hb, hardness = mat["hb"], mat["hardness"]
            zefp = next((w[4] for w in rws if zefp_x and abs(_cx(w) - zefp_x) < 6 and w[4].isdigit()), None)
            for g, x0 in enumerate(fz_x):
                op = conds[g] + (f", ZEFP {zefp}" if zefp else "")
                eng_note = {}
                if ae_x[g] is not None:
                    name = eng[g][4]
                    ae = " ".join(w[4] for w in rws if ae_x[g] - 20 <= w[0] < x0 - 6)
                    if ae:
                        op = re.sub(r"ae = according to material", "", op).strip(", ")
                        if name == "ap" and f"ap = " in op:
                            eng_note = {"engagement_note": "the catalog labels this per-material column ap although "
                                                           "the heading already gives ap; it is probably ae"}
                        op = f"{op}, {name} = {ae}" if op else f"{name} = {ae}"
                code = next((w[4] for w in rws if FEED_CODE_RE.match(w[4]) and abs(w[0] - x0) < 8), None)
                # some columns print the feed per tooth itself instead of a code (Dura finishing)
                fz_direct = None if code else next((float(w[4]) for w in rws if abs(_cx(w) - (x0 + 3)) < 10
                                                    and re.fullmatch(r"0\.\d+", w[4])), None)
                if fz_direct is not None:
                    code = "-"
                vc_word = next((w[4] for w in rws if abs(_cx(w) - (vc_x[g] + 8)) < 12
                                and re.fullmatch(r"\d+(?:-\d+)?", w[4])), None)
                if code is None or vc_word is None:
                    continue
                vc_lo, _, vc_hi = vc_word.partition("-")
                vc = None if vc_hi else float(vc_lo)
                vc_range = (float(vc_lo), float(vc_hi)) if vc_hi else (None, None)
                stand_in = {}
                if code != "-" and code not in feeds and code in MISSING_FEED_CODES and MISSING_FEED_CODES[code][0] in feeds:
                    # a code the speed table uses but the feed table never prints: a stand-in chosen with the
                    # user, kept as an estimate
                    sub, why = MISSING_FEED_CODES[code]
                    stand_in = {"feed_estimate": f"feed code {code} is not printed in the catalog's feed table; "
                                                 f"{sub} used as a stand-in ({why})"}
                    code = sub
                if code != "-" and code not in feeds:
                    warnings.append(f"{where}: feed code {code} has no feed table; {mat['mc']} skipped")
                    continue
                for family0, kind in families:
                    # The catalog has a Versatile and an Optimized tool with the same name
                    family = f"{family0} ({kind})" if kind else family0
                    by_dc = sorted(feeds[code].items()) if code != "-" else [(None, fz_direct)]
                    for dc, fz in by_dc:
                        rows.append({
                            "brand": BRAND, "grade": family, "catalog_number": "", "tool_family": family,
                            "operation": op, "iso_group": mat["mc"][0], "material_code": mat["mc"],
                            "cmc_no": mat["cmc"], "material": mat["material"], "hardness_hb": hb,
                            "hardness": hardness, "kc1_n_mm2": None,
                            "application": "MILLING", "feed_type": "fz", "values_paired": False,
                            "dc_min_mm": dc, "dc_max_mm": dc,
                            "fn_min_mm_rev": None, "fn_mid_mm_rev": fz, "fn_max_mm_rev": None,
                            "vc_at_fn_min_m_min": vc_range[0], "vc_at_fn_mid_m_min": vc,
                            "vc_at_fn_max_m_min": vc_range[1],
                            "modifiers": {"grade_note": GRADE_NOTE,
                                          "feed_note": "fz = feed per tooth (mm) for this cutter diameter"
                                          if dc is not None else "fz = feed per tooth (mm), all diameters"}
                                         | ({"feed_code": code} if code != "-" else {})
                                         | ({"tool_line": kind} if kind else {})
                                         | ({"adjustments": notes} if notes else {}) | eng_note | stand_in,
                            "source": source, "page": page.number + 1,
                        })
    return rows, warnings


def parse_thread_milling_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """'CoroMill Plura thread milling cutting data': per material, one row per thread size
    (M2...M20) with the cutter's DC and flute count, and speed + feed per tooth for two thread
    lengths (l_Th = 0.5 x ap and l_Th = ap)."""
    where = f"page {page.number + 1}"
    lines = _lines(page)
    hdr = next(((y, ws) for y, ws in lines if any(w[4] == "Thread" for w in ws)
                and any(w[4] == "ZEFP" for w in ws)), None)
    if hdr is None:
        return [], [f"{where}: thread milling table header not found"]
    y0, ws = hdr
    col = {}
    for name in ("Thread", "DC", "ZEFP", "HB", "HRC"):
        col[name] = next(_cx(w) for w in ws if w[4] == name)
    vc_x = [_cx(w) for w in ws if w[4] == "m/min"]
    fz_x = [_cx(w) for w in ws if w[4] == "mm"]
    if len(vc_x) != 2 or len(fz_x) != 2:
        return [], [f"{where}: expected two speed/feed column pairs"]
    conds = ["thread length l_Th = 0.5 x ap", "thread length l_Th = ap"]

    def near(rws, x, pattern, tol=8):
        return next((w for w in rws if abs(_cx(w) - x) < tol and re.fullmatch(pattern, w[4])), None)

    # Blocks of thread sizes, one per material; a block starts at its first size (M2).
    body = [(y, rws) for y, rws in lines if y > y0 + 2]
    blocks, cur = [], None
    for y, rws in body:
        t = near(rws, col["Thread"], r"M\d+")
        if t is None:
            continue
        if t[4] == "M2" or cur is None:
            cur = {"rows": []}
            blocks.append(cur)
        cur["rows"].append((y, rws))
    rows, warnings, last = [], [], None
    for b, blk in enumerate(blocks):
        top = blk["rows"][0][0] - 3
        bottom = blocks[b + 1]["rows"][0][0] - 3 if b + 1 < len(blocks) else 10_000
        block_words = [w for y, rws in body if top <= y < min(bottom, page.rect.height - 50) for w in rws]
        mc = next((w[4] for w in block_words if MC_RE.match(w[4])), None)
        hb = next((float(w[4]) for w in block_words if abs(_cx(w) - col["HB"]) < 10 and w[4].isdigit()), None)
        hrc = next((float(w[4]) for w in block_words if abs(_cx(w) - col["HRC"]) < 10 and w[4].isdigit()), None)
        name = " ".join(w[4] for w in block_words if w[0] < col["HB"] - 12 and not MC_RE.match(w[4])
                        and w[0] > 55)
        mods = {}
        if mc is None and last is not None:
            # A block with only a hardness printed continues the material above it
            mc, mods = last, {"material_note": "material code printed on the block above; this block "
                                                "gives another hardness"}
        if mc is None:
            warnings.append(f"{where}: thread milling block without a material code; skipped")
            continue
        last = mc
        hardness = f"{hb:g} HB" if hb is not None else (f"{hrc:g} HRC" if hrc is not None else "")
        for y, rws in blk["rows"]:
            thread = near(rws, col["Thread"], r"M\d+")[4]
            dc = near(rws, col["DC"] - 4, r"\d+(?:\.\d+)?", 12)
            zefp = near(rws, col["ZEFP"], r"\d")
            if dc is None:
                warnings.append(f"{where}: {mc} {thread}: no DC; skipped")
                continue
            for c in range(2):
                vc = near(rws, vc_x[c], r"\d+", 12)
                fz = near(rws, fz_x[c], r"\d\.\d+", 12)
                if vc is None or fz is None:
                    continue
                family = "CoroMill Plura thread mill"
                rows.append({
                    "brand": BRAND, "grade": family, "catalog_number": "", "tool_family": family,
                    "operation": f"{thread} thread, {conds[c]}" + (f", ZEFP {zefp[4]}" if zefp else ""),
                    "iso_group": mc[0], "material_code": mc, "cmc_no": "", "material": name,
                    "hardness_hb": hb, "hardness": hardness, "kc1_n_mm2": None,
                    "application": "MILLING", "feed_type": "fz", "values_paired": False,
                    "dc_min_mm": float(dc[4]), "dc_max_mm": float(dc[4]),
                    "fn_min_mm_rev": None, "fn_mid_mm_rev": float(fz[4]), "fn_max_mm_rev": None,
                    "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": float(vc[4]), "vc_at_fn_max_m_min": None,
                    "modifiers": {"grade_note": GRADE_NOTE, "thread": thread,
                                  "feed_note": "fz = feed per tooth (mm)"} | mods,
                    "source": source, "page": page.number + 1,
                })
    return rows, warnings


# ---------------------------------------------------------------------------
# Drilling (CoroDrill 860 / 861 / 862 / 400 / 430)
# ---------------------------------------------------------------------------
# Speeds per material, as "min-start-max" (860), Min./Max columns (861, 862) or "min - max" (400).
# Feeds per drill diameter (3, 4, 6 ... mm) or diameter range (3.00-3.99), on the facing page
# (860, 861: rows at the same height as the material rows) or on the same row (862, 400, 430).
SHORT_MC_RE = re.compile(r"^[PMKNSHO]\d+\.\d+$")          # CoroDrill 400/430 print "N1.1"
TRIPLE_RE = re.compile(r"^(\d*\.?\d+)-(\d*\.?\d+)-(\d*\.?\d+)$")
PAIR_RE = re.compile(r"^(\d*\.?\d+)-(\d*\.?\d+)$")
DRANGE_RE = re.compile(r"^(\d+\.\d+)-(\d+\.\d+)$")
LENGTH_RE = re.compile(r"^(\d+)\s*[-−–]\s*(\d+)\s*[x×]\s*D[Cc]$")


def _values(words) -> Optional[Tuple[Optional[float], Optional[float], Optional[float]]]:
    """(min, start, max) from the words in one cell: '140-200-250', '0.15-0.25', or separate
    numbers ('80' '156' = min and max; one number = start)."""
    words = [w for w in words if w[4] != "-"]
    if len(words) == 1:
        t = re.sub(r"(?<=\d)≥(?=\d)", "-", words[0][4])     # 860-SM misprints 15-25 as "15≥25"
        if (m := TRIPLE_RE.match(t)):
            return float(m.group(1)), float(m.group(2)), float(m.group(3))
        if (m := PAIR_RE.match(t)):
            return float(m.group(1)), None, float(m.group(2))
        if NUM_RE.match(t):
            return None, float(t), None
        return None
    if len(words) == 2 and all(NUM_RE.match(w[4]) for w in words):
        a, b = sorted(words, key=lambda w: w[0])
        return float(a[4]), None, float(b[4])
    return None


def _diameter_columns(lines, y_from: float, y_to: float) -> List[Tuple[float, float, float]]:
    """(x centre, dc_min, dc_max) for the drill diameter header between y_from and y_to."""
    for y, ws in lines:
        if not (y_from < y < y_to):
            continue
        ranges = [(w, DRANGE_RE.match(w[4])) for w in ws]
        ranges = [(_cx(w), float(m.group(1)), float(m.group(2))) for w, m in ranges if m]
        if len(ranges) >= 2:
            return ranges
        ints = [w for w in ws if re.fullmatch(r"\d{1,2}", w[4])]
        if len(ints) >= 3 and len(ints) == len(ws):
            return [(_cx(w), float(w[4]), float(w[4])) for w in ints]
    return []


def _assign(words, cols) -> List[list]:
    """Put each word in the nearest column (by centre); words beyond half a column gap are dropped."""
    out = [[] for _ in cols]
    if not cols:
        return out
    gap = min((b[0] - a[0] for a, b in zip(cols, cols[1:])), default=60)
    for w in words:
        k = min(range(len(cols)), key=lambda i: abs(cols[i][0] - _cx(w)))
        if abs(cols[k][0] - _cx(w)) <= gap / 2 + 2:
            out[k].append(w)
    return out


def _sections(lines):
    """Tables on a page: header line ('ISO MC No. ...' or 'Drill diameter'), unit (metric/inch),
    tool family and drill length printed above it."""
    units = [(y, "metric" if "metric" in t.lower() else "inch") for y, ws in lines
             for t in [" ".join(w[4] for w in ws)] if re.search(r"\b(metric|inch) values\b", t, re.I)]
    families = [(y, _clean(" ".join(w[4] for w in ws))) for y, ws in lines
                if ws and ws[0][4].startswith("CoroDrill") and ws[0][0] < 60]
    lengths = [(y, _clean(" ".join(w[4] for w in ws))) for y, ws in lines
               if LENGTH_RE.match(_clean(" ".join(w[4] for w in ws)))]
    heads = [y for y, ws in lines if ([w[4] for w in ws[:3]] == ["ISO", "MC", "No."])]
    out = []
    for k, hy in enumerate(heads):
        above = lambda items: [v for y, v in items if y < hy]
        fam_y = max((y for y, _ in families if y < hy), default=-1)
        prev_head = heads[k - 1] if k else 0
        out.append({
            "y": hy, "end": heads[k + 1] if k + 1 < len(heads) else 10_000, "prev": prev_head,
            "unit": (above(units) or [""])[-1], "family": (above(families) or [""])[-1],
            "length": next((v for y, v in reversed(lengths) if fam_y < y < hy), ""),
        })
    # A unit heading below the table header starts the next table (e.g. "Inch values")
    for s in out:
        s["end"] = min([s["end"]] + [y for y, _ in units if y > s["y"]] + [y for y, _ in families if y > s["y"]])
    return out


def parse_drilling_page(page: pymupdf.Page, source: str,
                        right: Optional[pymupdf.Page] = None) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    L = _lines(page)
    R = _lines(right) if right is not None else []
    rows: List[Dict] = []
    warnings: List[str] = []
    for sec in _sections(L):
        if sec["unit"] != "metric":
            continue
        family = sec["family"]
        if not family:
            warnings.append(f"{where}: drilling table without a CoroDrill title; skipped")
            continue
        header_band = [(y, ws) for y, ws in L if max(sec["prev"], sec["y"] - 45) < y <= sec["y"]]
        band_words = [w for _, ws in header_band for w in ws]
        hb_x = next((_cx(w) for w in band_words if w[4] == "HB"), None)
        grade_x = next((_cx(w) for w in band_words if w[4] == "Grade"), None)
        speed_x0 = next((w[0] for w in band_words if w[4] == "Cutting" and w[0] > 150), None)
        cols = _diameter_columns(L, sec["prev"], sec["y"] + 1)
        same_page = bool(cols)
        if not same_page:
            # Feed table on the facing page, rows at the same heights
            cols = _diameter_columns(R, sec["prev"], sec["y"] + 1) if R else []
        if not cols or speed_x0 is None:
            warnings.append(f"{where}: {family} {sec['length']}: no drill diameter columns or speed column; skipped")
            continue
        feed_x0 = cols[0][0] - (cols[1][0] - cols[0][0]) / 2 if same_page else None
        category = ""
        for y, ws in L:
            if not (sec["y"] < y < sec["end"]):
                continue
            mc_w = next((w for w in ws if w[0] < 70 and (MC_RE.match(w[4]) or SHORT_MC_RE.match(w[4]))), None)
            if mc_w is None:
                txt = " ".join(w[4] for w in ws if 80 < w[0] < (hb_x or speed_x0) - 20)
                if txt and not any(TRIPLE_RE.match(w[4]) or NUM_RE.match(w[4]) for w in ws if w[0] > 300):
                    category = txt
                continue
            mc = mc_w[4]
            cmc = next((w[4] for w in ws if 80 < w[0] < 130 and CMC_RE.match(w[4])), "")
            hb = next((float(w[4]) for w in ws if hb_x and abs(_cx(w) - hb_x) < 12 and w[4].isdigit()), None)
            grade = next((w[4] for w in ws if grade_x and abs(_cx(w) - grade_x) < 14
                          and re.fullmatch(r"(?:GC)?\d{4}|N1DU", w[4])), None)
            desc_end = min(x for x in (hb_x and hb_x - 15, speed_x0 - 5) if x)
            desc = " ".join(w[4] for w in ws if mc_w[2] + 2 < w[0] < desc_end and w[4] != cmc)
            material = f"{category}: {desc}" if category and desc and desc != category else (desc or category)
            hrc = re.search(r"(\d+(?:-\d+)?)\s*HRC", material)
            hardness = f"{hb:g} HB" if hb is not None else (f"{hrc.group(1)} HRC" if hrc else "")
            speed_lo = max(speed_x0 - 10, (hb_x or 0) + 12, (grade_x or 0) + 14)
            speed_words = [w for w in ws if w[0] >= speed_lo and (feed_x0 is None or _cx(w) < feed_x0)]
            vc = _values(speed_words)
            if vc is None:
                warnings.append(f"{where}: {family} {mc}: speed not read; row skipped")
                continue
            if same_page:
                feed_words = [w for w in ws if _cx(w) >= feed_x0]
            else:
                match = [fws for fy, fws in R if abs(fy - y) <= 3]
                if len(match) != 1:
                    warnings.append(f"{where}: {family} {mc}: no single feed row facing it; row skipped")
                    continue
                feed_words = match[0]
            for (cx, d0, d1), cell in zip(cols, _assign(feed_words, cols)):
                fn = _values(cell) if cell else None
                if fn is None:
                    continue
                g = f"GC{grade}" if grade and grade.isdigit() else (grade or family)
                rows.append({
                    "brand": BRAND, "grade": g, "catalog_number": "", "tool_family": family,
                    "operation": sec["length"], "iso_group": mc[0], "material_code": mc, "cmc_no": cmc,
                    "material": material, "hardness_hb": hb, "hardness": hardness,
                    "kc1_n_mm2": None, "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                    "dc_min_mm": d0, "dc_max_mm": d1,
                    "fn_min_mm_rev": fn[0], "fn_mid_mm_rev": fn[1], "fn_max_mm_rev": fn[2],
                    "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": vc[1], "vc_at_fn_max_m_min": vc[2],
                    "modifiers": ({} if grade else {"grade_note": GRADE_NOTE})
                                 | {"note": "speeds and feeds are independent min / start / max values",
                                    "unit_note": "metric table; some column labels print inch or ft units"},
                    "source": source, "page": page.number + 1,
                })
    return rows, warnings


# ---------------------------------------------------------------------------
# Tapping (CoroTap 100 / 200 / 300 / 400)
# ---------------------------------------------------------------------------
# One speed per material and thread depth (ULDR 1.5 / 2 / 3 x TD) for each column group. Groups are
# headed by tap types ("E616", stacked "E003 E013 ..."), grades ("Grade B110/C110") or tap lines
# ("T300-NM D150"); a single tap line over the whole table ("T200-XM") applies to every group.
# The feed is the thread pitch, so no feed is stored.
TAP_LINE_RE = re.compile(r"^T\d{3}-[A-Z]{2}$")
# Tap lines and tool codes named over a column (T200-XM, T400-NM, T300-XM100AL): the column's speeds
# are for taps whose ordering code starts with one of them (modifiers.tap_lines; the
# insert_cutting_data view matches on it).
TAP_CODE_RE = re.compile(r"^T\d{3}-[A-Z]{2}[A-Z0-9]*$")
# Tap grades are A-D and F codes (B110, C145, D150, F125); E codes (E616, E003) are tap types.
TAP_GRADE_RE = re.compile(r"^[A-DF]\d{3}\*?(?:/[A-DF]\d{3}\*?)*$")


def parse_tapping_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    L = _lines(page)
    rows: List[Dict] = []
    warnings: List[str] = []
    units = [(y, "metric" if "metric" in t.lower() else "inch") for y, ws in L
             for t in [" ".join(w[4] for w in ws)] if re.search(r"\b(metric|inch) (values|version)\b", t, re.I)]
    families = [(y, _clean(" ".join(w[4] for w in ws))) for y, ws in L
                if ws and re.fullmatch(r"CoroTap\S* \d{3}( KM)?", _clean(" ".join(w[4] for w in ws)))]
    kinds = [(y, m.group(1)) for y, ws in L
             if (m := re.match(r"^CoroTap - (\w+)", _clean(" ".join(w[4] for w in ws))))]
    heads = [k for k, (y, ws) in enumerate(L) if any(w[4] in ("MC", "MC-Code") for w in ws)
             and any(w[4] in ("vc", "Vc") for w in ws)]
    for h, k in enumerate(heads):
        y, ws = L[k]
        unit = ([u for uy, u in units if uy < y] or [""])[-1]
        if unit != "metric" or not any(w[4] == "m/min" for w in ws):
            continue
        family = ([f for fy, f in families if fy < y] or [""])[-1].replace("CoroTap™", "CoroTap")
        kind = ([v for ky, v in kinds if ky < y] or [""])[-1]
        if not family:
            warnings.append(f"{where}: tapping table without a CoroTap title; skipped")
            continue
        prev_y = L[heads[h - 1]][0] if h else 0
        prev_y = max([prev_y] + [uy for uy, _ in units if uy < y])
        uldr = next(((uy, uws) for uy, uws in reversed(L[:k]) if uy > prev_y and any("ULDR" in w[4] for w in uws)), None)
        if uldr is not None:
            # labels start below the previous table's last material row
            prev_y = max([prev_y] + [ry for ry, rws in L if ry < uldr[0] and any(MC_RE.match(w[4]) for w in rws)])
        if uldr is None:
            warnings.append(f"{where}: {family} table without thread depth (ULDR) columns; skipped")
            continue
        subs = [(_cx(w), w[4]) for w in uldr[1] if NUM_RE.match(w[4])]
        vc_x = sorted(w[0] for w in ws if w[4] in ("vc", "Vc"))
        # each "vc m/min" label is centred over its group of thread depth columns
        centres = [next((((v[0] + u[2]) / 2) for u in ws if u[4] in ("m/min", "ft/min") and 0 < u[0] - v[2] < 8), v[0] + 10)
                   for v in sorted((w for w in ws if w[4] in ("vc", "Vc")), key=lambda w: w[0])]
        groups: List[List[Tuple[float, str]]] = [[] for _ in vc_x]
        for sx, depth in subs:
            g = min(range(len(centres)), key=lambda i: abs(centres[i] - sx))
            groups[g].append((sx, depth))
        spans = [(min(x for x, _ in g) - 12, max(x for x, _ in g) + 12) if g else None for g in groups]
        labels: List[List[str]] = [[] for _ in vc_x]
        for ly, lws in L:
            if not (prev_y < ly < uldr[0]) or any(w[4].startswith(("Metric", "Inch", "CoroTap")) for w in lws):
                continue
            words = [w for w in lws if w[4] not in ("Grade", "ULDR") and not NUM_RE.match(w[4])
                     and not MC_RE.match(w[4])]
            if len(words) == 1 and TAP_LINE_RE.match(words[0][4]) and len(vc_x) > 1:
                for lab in labels:
                    lab.append(words[0][4])
                continue
            for w in words:
                g = next((i for i, sp in enumerate(spans) if sp and sp[0] <= _cx(w) <= sp[1]), None)
                if g is not None:
                    labels[g].append(w[4])
        end = L[heads[h + 1]][0] if h + 1 < len(heads) else 10_000
        end = min([end] + [uy for uy, _ in units if uy > y])
        hb_x = next((_cx(w) for w in ws if w[4] == "HB"), None)
        rm_x = next((_cx(w) for w in ws if w[4] == "N/mm2"), None)
        category = ""
        for ry, rws in L[k + 1:]:
            if ry >= end:
                break
            mc_w = next((w for w in rws if w[0] < 80 and MC_RE.match(w[4])), None)
            if mc_w is None:
                t = " ".join(w[4] for w in rws if 90 < w[0] < (rm_x or hb_x or 250) - 20)
                if t:
                    category = t
                continue
            mc = mc_w[4]
            hb = next((float(w[4]) for w in rws if hb_x and abs(_cx(w) - hb_x) < 10 and w[4].isdigit()), None)
            rm = next((float(w[4]) for w in rws if rm_x and abs(_cx(w) - rm_x) < 12 and w[4].isdigit()), None)
            desc = " ".join(w[4] for w in rws if mc_w[2] + 2 < w[0] < (rm_x or hb_x or 250) - 20)
            for g, subcols in enumerate(groups):
                grades = [x.rstrip("*") for lab in labels[g] if TAP_GRADE_RE.match(lab) for x in lab.split("/")]
                types = [lab for lab in labels[g] if not TAP_GRADE_RE.match(lab)]
                lines_ = sorted({lab for lab in types if TAP_CODE_RE.match(lab)})
                for sx, depth in subcols:
                    v = next((w[4] for w in rws if abs(_cx(w) - sx) < 9 and (NUM_RE.match(w[4]) or w[4] == "-")), None)
                    if v is None or v == "-":
                        continue
                    for grade in grades or [family]:
                        rows.append({
                            "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": family,
                            "operation": "; ".join(x for x in (", ".join(types), f"thread depth {depth} x TD") if x),
                            "iso_group": mc[0], "material_code": mc, "cmc_no": "",
                            "material": desc or category, "hardness_hb": hb,
                            "hardness": f"{hb:g} HB" if hb is not None else "", "kc1_n_mm2": None,
                            "application": "TAPPING", "feed_type": "fn", "values_paired": True,
                            "dc_min_mm": None, "dc_max_mm": None,
                            "fn_min_mm_rev": None, "fn_mid_mm_rev": None, "fn_max_mm_rev": None,
                            "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": float(v), "vc_at_fn_max_m_min": None,
                            "modifiers": ({} if grades else {"grade_note": GRADE_NOTE})
                                         | {"feed_note": "feed = thread pitch", "thread_depth_x_td": float(depth)}
                                         | ({"tap_types": types} if types else {})
                                         | ({"tap_lines": lines_} if lines_ else {})
                                         | ({"tensile_strength_n_mm2": rm} if rm else {})
                                         | ({"tool_line": kind} if kind else {}),
                            "source": source, "page": page.number + 1,
                        })
    return rows, warnings



# ---------------------------------------------------------------------------
# Reaming (CoroReamer 435 / 835)
# ---------------------------------------------------------------------------
# Three lines per material: "vc m/min" (one speed for all diameters) above the material line,
# "fn mm/rev" per diameter band on it and "Stock" (radial allowance, mm) below it.
def parse_reaming_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    L = _lines(page)
    text = page.get_text()
    if "Metric values" not in text:
        return [], []
    rows: List[Dict] = []
    warnings: List[str] = []
    heads = [k for k, (y, ws) in enumerate(L) if any(w[4] == "Application" for w in ws)
             and any(w[4] == "MC" for w in ws)]
    for h, k in enumerate(heads):
        y, ws = L[k]
        fam = next((_clean(" ".join(w[4] for w in fws)) for fy, fws in reversed(L[:k])
                    if fy > y - 20 and fws and fws[0][4].startswith("CoroReamer")), "")
        family = re.sub(r"\s*[ØO]\s*mm$", "", fam).replace("835- PF", "835 -PF").strip()
        if not family:
            warnings.append(f"{where}: reaming table without a CoroReamer title; skipped")
            continue
        cols = []
        for i, w in enumerate(ws):
            if (m := DRANGE_RE.match(w[4])):
                cols.append((_cx(w), float(m.group(1)), float(m.group(2))))
            elif w[4] == "<" and i + 1 < len(ws) and NUM_RE.match(ws[i + 1][4]):
                cols.append((_cx(ws[i + 1]), None, float(ws[i + 1][4])))
        rm_x = next((_cx(w) for w in ws if w[4] == "N/mm2"), None)
        label_x = next((w[0] for w in ws if w[4] == "Application"), None)
        end = L[heads[h + 1]][0] if h + 1 < len(heads) else 10_000
        body = [(ry, rws) for ry, rws in L[k + 1:] if ry < end]
        category = ""
        for i, (ry, rws) in enumerate(body):
            labels = [w[4] for w in rws if label_x and abs(w[0] - label_x) < 4]
            mc_w = next((w for w in rws if w[0] < 80 and re.match(r"^[PMKNSHO][\d.]", w[4])), None)
            if mc_w is None:
                if not labels:
                    t = " ".join(w[4] for w in rws if 90 < w[0] < (rm_x or 250) - 10)
                    if t:
                        category = t
                continue
            if mc_w[4] in MC_FIXES:
                mc_w = (*mc_w[:4], MC_FIXES[mc_w[4]], *mc_w[5:])
            if not MC_RE.match(mc_w[4]):
                warnings.append(f"{where}: {family}: material code {mc_w[4]!r} misprinted; row skipped")
                continue
            if labels[:1] != ["fn"]:
                warnings.append(f"{where}: {family} {mc_w[4]}: no feed on the material line; row skipped")
                continue
            above = [rws2 for ry2, rws2 in body[max(0, i - 2):i] if 0 < ry - ry2 < 13
                     and any(w[4] == "vc" for w in rws2)]
            below = [rws2 for ry2, rws2 in body[i + 1:i + 3] if 0 < ry2 - ry < 13
                     and any(w[4] == "Stock" for w in rws2)]
            vc = [float(w[4]) for w in (above[0] if above else []) if NUM_RE.match(w[4]) and w[0] > label_x + 30]
            if len(vc) != 1:
                warnings.append(f"{where}: {family} {mc_w[4]}: speed not read; row skipped")
                continue
            rm = next((float(w[4]) for w in rws if rm_x and abs(_cx(w) - rm_x) < 12 and w[4].isdigit()), None)
            desc = " ".join(w[4] for w in rws if mc_w[2] + 2 < w[0] < (rm_x or 250) - 10)
            fn_cells = _assign([w for w in rws if w[0] > label_x + 30], cols)
            st_cells = _assign([w for w in (below[0] if below else []) if w[0] > label_x + 30], cols)
            for (cx, d0, d1), fc, sc in zip(cols, fn_cells, st_cells):
                if len(fc) != 1 or not NUM_RE.match(fc[0][4]):
                    continue
                stock = float(sc[0][4]) if len(sc) == 1 and NUM_RE.match(sc[0][4]) else None
                rows.append({
                    "brand": BRAND, "grade": family, "catalog_number": "", "tool_family": family,
                    "operation": "", "iso_group": mc_w[4][0], "material_code": mc_w[4], "cmc_no": "",
                    "material": f"{category}: {desc}" if category and desc else (desc or category),
                    "hardness_hb": None, "hardness": f"{rm:g} N/mm2" if rm else "", "kc1_n_mm2": None,
                    "application": "REAMING", "feed_type": "fn", "values_paired": False,
                    "dc_min_mm": d0, "dc_max_mm": d1,
                    "fn_min_mm_rev": None, "fn_mid_mm_rev": float(fc[0][4]), "fn_max_mm_rev": None,
                    "vc_at_fn_min_m_min": None, "vc_at_fn_mid_m_min": vc[0], "vc_at_fn_max_m_min": None,
                    "modifiers": {"grade_note": GRADE_NOTE}
                                 | ({"stock_mm": stock} if stock is not None else {})
                                 | ({"tensile_strength_n_mm2": rm} if rm else {}),
                    "source": source, "page": page.number + 1,
                })
    return rows, warnings


# ---------------------------------------------------------------------------
# CoroDrill 860 product brochure (e.g. C-1040-342, 860-MM): one table, values as "55-68" with the
# inch value in brackets on the line below. The brochure's success case names the tool and grade
# ("860.1-0750-043A1-MM M2BM"); the table is for that tool, so its grade is used.
# ---------------------------------------------------------------------------
BROCHURE_TOOL_RE = re.compile(r"\b(8\d\d)\.\d-[\dA-Z]+-[\dA-Z]+-([A-Z]{2})\s+([A-Z]\d[A-Z]{2})\b")


def parse_drill_brochure_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    text = page.get_text()
    m = BROCHURE_TOOL_RE.search(text.replace("\n", " "))
    if m is None:
        return [], [f"{where}: brochure cutting data without a named tool and grade; skipped"]
    family, grade = f"CoroDrill {m.group(1)}-{m.group(2)}", m.group(3)
    L = _lines(page)
    hdr = next(((y, ws) for y, ws in L if sum(1 for w in ws if DRANGE_RE.match(w[4])) >= 3), None)
    if hdr is None:
        return [], [f"{where}: {family}: drill diameter header not found; skipped"]
    y0, ws = hdr
    cols = [(_cx(w), *map(float, DRANGE_RE.match(w[4]).groups())) for w in ws if DRANGE_RE.match(w[4])]
    notes = {}
    # Inch ranges printed under each metric range: '(0.237-0.393)'
    inch = next(([(_cx(w), *map(float, re.match(r"^\((\d*\.\d+)-(\d*\.\d+)\)$", w[4]).groups()))
                  for w in iws if re.match(r"^\(\d*\.\d+-\d*\.\d+\)$", w[4])]
                 for iy, iws in L if 0 < iy - y0 < 12
                 and any(re.match(r"^\(\d*\.\d+-\d*\.\d+\)$", w[4]) for w in iws)), [])
    for k in range(1, len(cols) - 1):
        cx, d0, d1 = cols[k]
        if (d0, d1) == cols[k - 1][1:] and len(inch) == len(cols):
            # A range printed twice ("3.00-6.00" over "(0.237-0.393)"): the inch heading gives
            # the real band, which meets its neighbours.
            lo, hi = inch[k][1] * 25.4, inch[k][2] * 25.4
            nd0, nd1 = round(cols[k - 1][2] + 0.01, 2), round(cols[k + 1][1] - 0.01, 2)
            if abs(lo - nd0) < 0.1 and abs(hi - nd1) < 0.1:
                cols[k] = (cx, nd0, nd1)
                notes[k] = (f"heading misprinted as {d0:.2f}-{d1:.2f} mm; the inch heading "
                            f"({inch[k][1]}-{inch[k][2]} in) gives {nd0:.2f}-{nd1:.2f} mm")
    hb_x = next((_cx(w) for y, lws in L if abs(y - y0) < 10 for w in lws if w[4] == "HB"), None)
    rows: List[Dict] = []
    warnings: List[str] = []
    for y, rws in L:
        mc_w = next((w for w in rws if w[0] < 80 and MC_RE.match(w[4])), None)
        if mc_w is None:
            continue
        vals = [vws for vy, vws in L if 0 < y - vy < 6 and any(PAIR_RE.match(w[4]) for w in vws)]
        if len(vals) != 1:
            warnings.append(f"{where}: {family} {mc_w[4]}: values line not found; row skipped")
            continue
        speed = [w for w in vals[0] if PAIR_RE.match(w[4]) and _cx(w) < cols[0][0] - 25]
        vc = _values(speed)
        hb = next((float(w[4]) for w in rws if hb_x and abs(_cx(w) - hb_x) < 12 and w[4].isdigit()), None)
        desc = " ".join(w[4] for w in rws if mc_w[2] + 2 < w[0] < (hb_x or 150) - 15)
        if vc is None:
            warnings.append(f"{where}: {family} {mc_w[4]}: speed not read; row skipped")
            continue
        cells = _assign([w for w in vals[0] if _cx(w) >= cols[0][0] - 25], cols)
        for k, ((cx, d0, d1), cell) in enumerate(zip(cols, cells)):
            fn = _values(cell)
            if fn is None:
                continue
            rows.append({
                "brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": family,
                "operation": "", "iso_group": mc_w[4][0], "material_code": mc_w[4], "cmc_no": "",
                "material": desc, "hardness_hb": hb, "hardness": f"{hb:g} HB" if hb is not None else "",
                "kc1_n_mm2": None, "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                "dc_min_mm": d0, "dc_max_mm": d1,
                "fn_min_mm_rev": fn[0], "fn_mid_mm_rev": fn[1], "fn_max_mm_rev": fn[2],
                "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": vc[1], "vc_at_fn_max_m_min": vc[2],
                "modifiers": {"note": "speeds and feeds are independent min / max ranges",
                              "grade_note": f"the table prints no grade; the brochure's tool is {grade}"}
                             | ({"diameter_note": notes[k]} if k in notes else {}),
                "source": source, "page": page.number + 1,
            })
    return rows, warnings


# ---------------------------------------------------------------------------
# CoroDrill 863 (composite stacks) and 452: no material codes, only ISO groups or material names.
# The ISO letter is stored as the material code (as for Kennametal's groups); the 863 tool code or
# resin type is the operation.
# ---------------------------------------------------------------------------
def _simple_row(family, operation, iso, material, vc, fn, page, source, mods, dc=(None, None)):
    return {
        "brand": BRAND, "grade": family, "catalog_number": "", "tool_family": family,
        "operation": operation, "iso_group": iso, "material_code": iso, "cmc_no": "",
        "material": material, "hardness_hb": None, "hardness": "", "kc1_n_mm2": None,
        "application": "DRILLING", "feed_type": "fn", "values_paired": False,
        "dc_min_mm": dc[0], "dc_max_mm": dc[1],
        "fn_min_mm_rev": fn[0], "fn_mid_mm_rev": fn[1], "fn_max_mm_rev": fn[2],
        "vc_at_fn_min_m_min": vc[0], "vc_at_fn_mid_m_min": vc[1], "vc_at_fn_max_m_min": vc[2],
        "modifiers": {"grade_note": GRADE_NOTE} | mods,
        "source": source, "page": page.number + 1,
    }


def parse_corodrill_863_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    L = _lines(page)
    rows: List[Dict] = []
    warnings: List[str] = []
    # 1) Per tool and ISO group: speed range, feed range, peck drilling yes/no
    groups = next(([(_cx(w), w[4]) for w in ws] for y, ws in L
                   if len(ws) >= 3 and all(w[4] in "PMKNSHO" and len(w[4]) == 1 for w in ws)), [])
    tools = [(k, ws[0][4]) for k, (y, ws) in enumerate(L) if ws and re.match(r"^863\.\d-", ws[0][4])]
    for k, tool in tools:
        block = L[k:k + 3]
        line = {lab: ws for _, ws in block for lab in ("vc", "fn", "Peck") if any(w[4] == lab for w in ws)}
        if set(line) != {"vc", "fn", "Peck"}:
            warnings.append(f"{where}: CoroDrill 863 {tool}: vc / fn / peck drilling lines not found; skipped")
            continue
        for gx, iso in groups:
            near = lambda ws: next((w[4] for w in ws if abs(_cx(w) - gx) < 30 and w[0] > 200), None)
            v, f, p = near(line["vc"]), near(line["fn"]), near(line["Peck"])
            if v is None or f is None:
                continue
            vc, fn = _values([(0, 0, 0, 0, v)]), _values([(0, 0, 0, 0, f)])
            if vc is None or fn is None:
                continue
            rows.append(_simple_row("CoroDrill 863", tool, iso, f"ISO {iso}", vc, fn, page, source,
                                    {"peck_drilling": p == "Yes", "note": "composite / metal stacks: use the "
                                     "slowest parameters through the whole stack"}))
    # 2) Solid carbide drill for resins: Min. / Rec. / Max speed and feed per drill diameter
    head = next(((y, ws) for y, ws in L if [w[4] for w in ws][:4] == ["3", "6", "8", "10"]), None)
    if head is not None:
        cols = [(_cx(w), float(w[4]), float(w[4])) for w in head[1]]
        material, sets = "", {}
        for y, ws in L:
            if y <= head[0]:
                continue
            lab = next((w[4] for w in ws if w[4] in ("Min.", "Rec.", "Max")), None)
            if lab is None:
                continue
            name = " ".join(w[4] for w in ws if 60 < w[0] < 240)
            if name:
                material = name
            nums = [w for w in ws if NUM_RE.match(w[4])]
            vc_w = [w for w in nums if 260 < w[0] < 310]
            feeds = _assign([w for w in nums if w[0] > 320], cols)
            sets.setdefault(material, {})[lab] = (float(vc_w[0][4]) if vc_w else None,
                                                  [float(c[0][4]) if len(c) == 1 else None for c in feeds])
        for material, s_ in sets.items():
            if set(s_) != {"Min.", "Rec.", "Max"}:
                warnings.append(f"{where}: CoroDrill 863 solid carbide drill, {material}: "
                                f"min / rec / max rows incomplete; skipped")
                continue
            vc = tuple(s_[k][0] for k in ("Min.", "Rec.", "Max"))
            for c, (cx, d, _) in enumerate(cols):
                fn = tuple(s_[k][1][c] for k in ("Min.", "Rec.", "Max"))
                rows.append(_simple_row("CoroDrill 863 solid carbide drill", material, "O", material, vc, fn,
                                        page, source, {"unit_note": "metric table; the feed label prints inch/rev"},
                                        dc=(d, d)))
    return rows, warnings


DRILL_452_ISO = {"CFRP": "O", "Aluminum": "N", "Titanium": "S", "Stainless": "M"}


def parse_corodrill_452(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    L = _lines(page)
    top = next((y for y, ws in L if _clean(" ".join(w[4] for w in ws)) == "CoroDrill 452"), None)
    if top is None:
        return [], []
    hdr = next(((y, ws) for y, ws in L if y > top and any(w[4] == "mm/rev" for w in ws)), None)
    if hdr is None:
        return [], [f"page {page.number + 1}: CoroDrill 452 table header not found; skipped"]
    vc_x = next(w[0] for w in hdr[1] if w[4] == "vc")
    fn_x = next(w[0] for w in hdr[1] if w[4] == "fn")
    rows = []
    for y, ws in L:
        if y <= hdr[0] or not ws or ws[0][4] not in DRILL_452_ISO:
            continue
        vc = next((float(w[4]) for w in ws if abs(w[0] - vc_x) < 20 and NUM_RE.match(w[4])), None)
        fn = next((float(w[4]) for w in ws if abs(w[0] - fn_x) < 20 and NUM_RE.match(w[4])), None)
        if vc is None or fn is None:
            continue
        name = " ".join(w[4] for w in ws if w[0] < 150)
        rows.append(_simple_row("CoroDrill 452", "", DRILL_452_ISO[ws[0][4]], name, (None, vc, None),
                                (None, fn, None), page, source, {}))
    return rows, []


# ---------------------------------------------------------------------------
# CoroMill Plura product folders (ball nose C-1040-337, lollipop -350, barrel -368): one table,
# "Semi-finishing (ae = 0.05 x DC)" with fz as a fraction of DC ("0.004 x DC") and "Finishing
# (ae = 0.01 x DC)" with one fz range printed rotated in a cell spanning all materials. The table
# prints no grade or diameters; the folder's own assortment tables give both (ball nose: T2CH;
# barrel and lollipop: R2AH and T2CH), so the semi-finishing fz is worked out per listed diameter.
# ---------------------------------------------------------------------------
PLURA_FOLDER_RE = re.compile(r"CoroMill®\s*Plura®?\s+(ball\s+nose|barrel|lollipop)")
# 2B284-0300-TA, 2A146-0600A012-RCMD, 2L444-0200-RA0600
ASSORT_CODE_RE = re.compile(r"^2[A-Z]\d{3}-[\dA-Z]{4,}-[A-Z][A-Z0-9]{1,7}$")


def _folder_assortment(doc) -> Tuple[List[str], List[float]]:
    """Grades and metric diameters from the ordering tables ('2B284-0300-TA T2CH (mm) 3 ...' or
    'Code Grade DC ...' rows)."""
    grades, dcs = set(), set()
    for page in doc:
        for y, ws in _lines(page):
            t = [w[4] for w in ws]
            if not t or not ASSORT_CODE_RE.match(t[0]) or "(inch)" in t:
                continue
            # the grade (sometimes printed in the code cell as well), then DC as the first number after it
            k = next((i for i, x in enumerate(t[1:6], 1) if re.fullmatch(r"[A-Z]\d[A-Z]{2}", x)), None)
            dc = next((float(x) for x in t[k + 1:k + 4] if NUM_RE.match(x)), None) if k else None
            if dc is not None:
                grades.add(t[k])
                dcs.add(dc)
    return sorted(grades), sorted(dcs)


def parse_plura_folder_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    m = PLURA_FOLDER_RE.search(page.get_text()) or PLURA_FOLDER_RE.search(
        " ".join(p.get_text() for p in page.parent))
    if m is None:
        return [], [f"{where}: Plura folder cutting data without a tool name; skipped"]
    family = f"CoroMill Plura {re.sub(r'\s+', ' ', m.group(1))}"
    grades, dcs = _folder_assortment(page.parent)
    if not grades or not dcs:
        return [], [f"{where}: {family}: no grade / diameters in the folder's assortment; skipped"]
    L = _lines(page)
    hdr = next(((y, ws) for y, ws in L if [w[4] for w in ws][:3] == ["ISO", "MC", "code"]), None)
    cond = next(((y, ws) for y, ws in L if any(w[4] == "Semi-finishing" for w in ws)), None)
    if hdr is None or cond is None:
        return [], [f"{where}: {family}: table header not found; skipped"]
    y0, ws = hdr
    vc_x = [w[0] for w in ws if w[4] == "vc" and any(v[4] == "m/min" and 0 < v[0] - w[2] < 10 for v in ws)]
    fz_x = [w[0] for k, w in enumerate(ws) if w[4] == "fz" and not (k + 1 < len(ws) and ws[k + 1][4] == "inch")]
    hb_x = next(_cx(w) for w in ws if w[4] == "HB")
    if len(vc_x) != 2 or len(fz_x) != 2:
        return [], [f"{where}: {family}: expected semi-finishing and finishing columns; skipped"]
    ops = ["semi-finishing, ae = 0.05 x DC", "finishing, ae = 0.01 x DC"]
    c = " ".join(w[4] for w in cond[1])
    found = re.findall(r"(Semi-finishing|Finishing) \(ae = (\d*\.\d+) × DC\)", c)
    if len(found) == 2:
        ops = [f"{n.lower()}, ae = {v} x DC" for n, v in found]
    # Finishing fz: numbers stacked in the rotated cell under the finishing "fz mm" heading
    fin = sorted(float(w[4]) for y, lws in L if y > y0 for w in lws
                 if -4 < w[0] - fz_x[1] < 18 and NUM_RE.match(w[4]))
    rows: List[Dict] = []
    warnings: List[str] = []
    if len(fin) != 3:
        warnings.append(f"{where}: {family}: finishing fz range not read; finishing rows left out")
    for y, rws in L:
        mc_w = next((w for w in rws if w[0] < 80 and MC_RE.match(w[4])), None)
        if mc_w is None or y <= y0:
            continue
        hbw = next((w[4] for w in rws if abs(_cx(w) - hb_x) < 14 and re.fullmatch(r"\d+(HRC)?", w[4])), None)
        hb = float(hbw) if hbw and hbw.isdigit() else None
        hardness = f"{hb:g} HB" if hb is not None else (hbw.replace("HRC", " HRC") if hbw else "")
        desc = " ".join(w[4] for w in rws if mc_w[2] + 2 < w[0] < hb_x - 20)
        vcs = [next((float(w[4]) for w in rws if abs(w[0] - x) < 6 and NUM_RE.match(w[4])), None) for x in vc_x]
        frac = next((float(w[4]) for w in rws if abs(w[0] - fz_x[0]) < 6 and NUM_RE.match(w[4])), None)
        has_dc = any(w[4] == "DC" and w[0] > fz_x[0] for w in rws)
        base = {"brand": BRAND, "catalog_number": "", "tool_family": family, "iso_group": mc_w[4][0],
                "material_code": mc_w[4], "cmc_no": "", "material": desc, "hardness_hb": hb,
                "hardness": hardness, "kc1_n_mm2": None, "application": "MILLING", "feed_type": "fz",
                "values_paired": False, "fn_min_mm_rev": None, "fn_max_mm_rev": None,
                "vc_at_fn_min_m_min": None, "vc_at_fn_max_m_min": None,
                "source": source, "page": page.number + 1}
        note = {"grade_note": f"the table prints no grade; the folder's {family} tools are made in "
                              f"{' and '.join(grades)}"}
        for grade in grades:
            if vcs[0] is not None and frac is not None and has_dc:
                for dc in dcs:
                    rows.append(base | {"grade": grade, "operation": ops[0], "dc_min_mm": dc, "dc_max_mm": dc,
                                        "fn_mid_mm_rev": round(frac * dc, 4), "vc_at_fn_mid_m_min": vcs[0],
                                        "modifiers": note | {"fz_x_dc": frac, "feed_note":
                                                             f"fz = {frac} x DC, worked out for this diameter"}})
            if vcs[1] is not None and len(fin) == 3:
                rows.append(base | {"grade": grade, "operation": ops[1], "dc_min_mm": None, "dc_max_mm": None,
                                    "fn_min_mm_rev": fin[0], "fn_mid_mm_rev": fin[1], "fn_max_mm_rev": fin[2],
                                    "vc_at_fn_mid_m_min": vcs[1],
                                    "modifiers": note | {"feed_note": "fz range (mm) printed once for all "
                                                                      "materials and diameters"}})
    return rows, warnings


# ---------------------------------------------------------------------------
# Whole catalog
# ---------------------------------------------------------------------------
def parse_solid(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    """All solid round tool cutting data in a catalog; pages are picked by their content, so other
    catalogs give no rows."""
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text().replace("\xa0", " ")
            head = " ".join(text.split("\n")[:6])
            if "Cutting data recommendations" in text and "Semi-finishing" in text and "MC code" in text:
                r, w = parse_plura_folder_page(page, source)
            elif "Cutting data recommendations" in text and "Drill diameter" in text and "MC code" in text:
                r, w = parse_drill_brochure_page(page, source)
            elif "CoroMill® Dura" in text and "MC No." in text and "m/min" in text and "fz" in text:
                r, w = parse_milling_page(page, source)
            elif "Cutting data" not in head:
                continue
            elif "CoroDrill® 863" in text and "Peck drilling" in text:
                r, w = parse_corodrill_863_page(page, source)
            elif "Cutting speed recommendations" in text and "Feed recommendations" in text and "CoroMill" in text:
                r, w = parse_milling_page(page, source)
            elif "thread milling cutting data" in text:
                r, w = parse_thread_milling_page(page, source)
            elif "CoroDrill" in text and "MC No." in text and re.search(r"[Mm]etric values", text) \
                    and not (is_drilling_speed_page(text) or is_drilling_block_page(text)):
                # (the 2023 ordering catalog's drilling pages are read by sandvik_drilling)
                nxt = doc[page.number + 1] if page.number + 1 < doc.page_count else None
                right = nxt if nxt is not None and "Drill diameter" in nxt.get_text() \
                    and "MC No." not in nxt.get_text() else None
                r, w = parse_drilling_page(page, source, right)
                r2, w2 = parse_corodrill_452(page, source)
                r, w = r + r2, w + w2
            elif "CoroTap" in text and "ULDR" in text:
                r, w = parse_tapping_page(page, source)
            elif "CoroReamer" in text and "Application" in text:
                r, w = parse_reaming_page(page, source)
            else:
                continue
            rows += r
            warnings += w
    return _dedupe(rows, warnings)


VALUE_COLS = ("fn_min_mm_rev", "fn_mid_mm_rev", "fn_max_mm_rev",
              "vc_at_fn_min_m_min", "vc_at_fn_mid_m_min", "vc_at_fn_max_m_min")


# Materials printed twice with different values where the upper line is the one to use (checked by hand)
KEEP_FIRST_PRINTED = {(274, "H1.3.Z.HA")}


def _dedupe(rows: List[Dict], warnings: List[str]) -> Tuple[List[Dict], List[str]]:
    """A material printed twice under one code and hardness (e.g. two 'H1.3.Z.HA 47-60 HRC' lines)
    gives two rows with the same key. Identical values collapse to one row; different values
    can't be told apart, so all of them are left out."""
    from cncpal_common import CUTTING_DATA_DEFAULTS, CUTTING_DATA_KEY
    groups: Dict[tuple, List[Dict]] = {}
    for r in rows:
        k = tuple((CUTTING_DATA_DEFAULTS | r).get(c) for c in CUTTING_DATA_KEY)
        groups.setdefault(k, []).append(r)
    out = []
    for k, rs in groups.items():
        if len({tuple(r[c] for c in VALUE_COLS) for r in rs}) == 1:
            out.append(rs[0])
        elif (rs[0]["page"], rs[0]["material_code"]) in KEEP_FIRST_PRINTED:
            out.append(rs[0] | {"modifiers": (rs[0].get("modifiers") or {}) |
                                {"duplicate_note": "printed twice; the first (upper) line is used (checked by hand)"}})
        else:
            r = rs[0]
            warnings.append(f"page {r['page']}: {r['tool_family']} {r['material_code']} {r['hardness']} "
                            f"{r['dc_min_mm']}-{r['dc_max_mm']} mm printed twice with different values; left out")
    return out, warnings



def expand_tap_grades(rows: List[Dict], sold: List[Tuple[str, str]]) -> Tuple[List[Dict], int]:
    """Tap columns headed by a tap line but no grade (CoroTap 100 / 400: "T400-NM") have the tool
    family as their grade, so they can't join a tap. Give them the grades the newer catalogs sell
    that line in (sold: (ordering code, grade) pairs from the inserts table), one row per grade.
    Returns (rows, number of rows expanded)."""
    out, n = [], 0
    for r in rows:
        lines_ = r.get("modifiers", {}).get("tap_lines")
        if r.get("application") != "TAPPING" or not lines_ or r["grade"] != r["tool_family"]:
            out.append(r)
            continue
        grades = sorted({g for code, g in sold if any(code.startswith(t) for t in lines_)})
        if not grades:
            out.append(r)
            continue
        n += 1
        for g in grades:
            out.append(r | {"grade": g, "modifiers": r["modifiers"] | {
                "grade_note": f"the table prints no grade; these are the grades the newer catalogs sell "
                              f"{', '.join(lines_)} taps in"}})
    return out, n
