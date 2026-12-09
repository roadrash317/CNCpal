"""Kennametal Master Catalog Vol. 2 (Rotating Tools): reamer, boring-head, tap and thread-mill
application data, and the indexable-milling "Recommended Starting Speeds" charts (section X).

Hole-finishing / tapping tables share one layout: a "Group" header line with one or more speed
triples ("min  Starting Value  max", m/min), descriptor columns left of each triple (tap style,
grade, boring geometry) and feed columns right of it. A material group's number is printed once in
the middle of its sub-rows, so sub-rows are tied to their group by the table's drawn horizontal rules
at the group-label column. ISO letters come from blocks where the group numbering restarts.

  * Reamers RMS / RMR / RHR: grade per speed triple, feed per tooth min / max per diameter range.
  * RIR / RIQ reaming inserts, Romicron and ModBORE boring: a grade per sub-row, feed range (mm/r)
    per blade / insert geometry column (stored in `operation`).
  * Taps: through holes and blind holes, tap styles (catalog_number) and grades; feed = pitch.
  * Thread mills: feed per tooth below / above a diameter.

Section X charts give three speeds per grade, for thin to thick average chip thickness, the middle
(bold) value being the first-choice starting speed; dry and wet machining are separate charts.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from kennametal_catalog import _letter_blocks, _printable
from sandvik_catalog import _cx, _lines

BRAND = "Kennametal"
NUM_RE = re.compile(r"^\d+(?:,\d+)?$")
RANGE_RE = re.compile(r"^(\d+,\d+)[-–](\d+,\d+)$")
GRADE_RE = re.compile(r"^(?:K[A-Z]{0,4}\d{2,4}[A-Z]?|GH\d|SC\d{4}|SP\d{4}|MP\d{2}M|KY\w+|X\d{3})$")
STYLE_RE = re.compile(r"^(?:T\d{3}|TM\d{3})$")
DASH = {"-", "–", "—"}
SKIP_PAGES_BEFORE = 420
CONDITIONS = ["stable", "unstable", "interrupted"]          # drilling and earlier sections are parsed elsewhere


def num(t: str) -> float:
    return float(t.replace(",", "."))


def _row(*, grade, family, application, letter, grp, vs, source, page, catalog="", operation="",
         feed_type="fn", f=(None, None), dc=(None, None), mods=None) -> Dict:
    code = f"{letter}{grp}"
    return {
        "brand": BRAND, "grade": grade, "catalog_number": catalog, "tool_family": family,
        "operation": operation, "iso_group": letter, "material_code": code, "cmc_no": "",
        "material": f"Kennametal {code}", "hardness": "", "hardness_hb": None, "application": application,
        "feed_type": feed_type, "values_paired": False, "dc_min_mm": dc[0], "dc_max_mm": dc[1],
        "fn_min_mm_rev": f[0], "fn_mid_mm_rev": None, "fn_max_mm_rev": f[1],
        "vc_at_fn_min_m_min": vs[0], "vc_at_fn_mid_m_min": vs[1], "vc_at_fn_max_m_min": vs[2],
        "ap_mm": None, "modifiers": {"speed_note": "cutting speed min / starting value / max"} | (mods or {}),
        "source": source, "page": page}


def _rules(page: pymupdf.Page, x: float) -> List[float]:
    ys = sorted({round((d["rect"].y0 + d["rect"].y1) / 2, 1) for d in page.get_drawings()
                 if d["rect"].height < 1.5 and d["rect"].x0 - 1 < x < d["rect"].x1 + 1})
    return ys


def _band(rules: List[float], y: float) -> Tuple[float, float]:
    above = [r for r in rules if r <= y]
    below = [r for r in rules if r > y]
    return (above[-1] if above else -1e9, below[0] if below else 1e9)


def _title(lines, hy: float) -> str:
    best = ""
    for y, ws in lines:
        if y >= hy:
            break
        t = " ".join(w[4] for w in ws if w[4].strip())
        if "Metric" in t and "•" in t and not t.startswith("Application"):
            best = t
        elif "Cutting Data" in t and "•" in t:
            best = t
    best = _printable(best).replace("™", "")
    best = re.sub(r"\s*•\s*(?:Metric|Cutting Data)\b.*$", "", best).strip()
    return re.sub(r"^(?:Application Data\s*•\s*)", "", best)


def _cell(ws, x, tol=12):
    near = [w for w in ws if abs(_cx(w) - x) < tol]
    return min(near, key=lambda w: abs(_cx(w) - x))[4] if near else None


def _application(page_text: str, title: str) -> Tuple[str, Optional[str]]:
    if "Thread Mill" in page_text[:600] or title.startswith("TM") or "Thread Mill" in title:
        return "MILLING", "Thread mill"
    if "Taps" in page_text[:600]:
        return "TAPPING", None
    if re.search(r"Romicron|ModBORE|Boring", title + page_text[:200]):
        return "BORING", None
    return "REAMING", None


def parse_table_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    text = page.get_text()
    where = f"page {page.number + 1}"
    heads = [(i, y, ws) for i, (y, ws) in enumerate(lines)
             if "Group" in [w[4] for w in ws] and "Value" in [w[4] for w in ws]]
    out, warnings = [], []
    for hn, (hi, hy, hws) in enumerate(heads):
        end_y = heads[hn + 1][1] - 30 if hn + 1 < len(heads) else 1e9
        texts = [w[4] for w in hws]
        gx = _cx(next(w for w in hws if w[4] == "Group"))
        values = sorted(_cx(w) for w in hws if w[4] == "Value")
        triples = []
        for v in values:
            mn = max((_cx(w) for w in hws if w[4] == "min" and _cx(w) < v), default=None)
            mx = min((_cx(w) for w in hws if w[4] == "max" and _cx(w) > v), default=None)
            if mn is None or mx is None:
                return [], [f"{where}: speed columns don't pair up; skipped"]
            triples.append((mn, v, mx))
        title = _title(lines, hy)
        app, fam_override = _application(text, title)
        family = title
        # the table body: lines below the header down to the next table's title
        body = [(y, ws) for y, ws in lines[hi + 1:] if y < end_y]
        lab_x = [_cx(w) for y, ws in body for w in ws
                 if re.fullmatch(r"\d", w[4].strip()) and gx - 20 < _cx(w) < min(gx + 40, triples[0][0] - 12)]
        rules = _rules(page, sorted(lab_x)[len(lab_x) // 2] if lab_x else gx)
        labels = [(y, int(w[4])) for y, ws in body for w in ws
                  if re.fullmatch(r"\d", w[4].strip()) and gx - 20 < _cx(w) < min(gx + 40, triples[0][0] - 12)]
        letters = [(y, w[4]) for y, ws in body for w in ws if w[4] in tuple("PMKNSH") and _cx(w) < gx - 4]
        try:
            blocks = _letter_blocks([(y, n, None) for y, n in labels], letters, where, title)
        except ValueError as e:
            warnings.append(f"{e}; skipped")
            continue
        cond_x = next((_cx(w) for w in hws if w[4] == "Condition"), None)
        cond_rules = _rules(page, cond_x) if cond_x else []
        label_of = {}
        for letter, block in blocks:
            for y, n, _ in block:
                label_of[_band(rules, y)] = (letter, n)

        # feed column headers right of the last triple; reamer tables label min / max pairs by the
        # diameter-range line above the header
        last_max = triples[-1][2]
        feed_hdr = [(_cx(w), w[4]) for w in hws if _cx(w) > last_max + 8 and w[4] not in ("Feed/", "Tooth")]
        diam_line = next((ws for y, ws in reversed(lines[max(0, hi - 8):hi])
                          if any(re.fullmatch(r"\d+,\d+-\d+,\d+mm", w[4]) for w in ws)), None)
        for y, ws in body:
            if ws[0][4].startswith("*"):
                continue        # footnote ("*For taper reamers vc min 5 m/min ...")
            nums = [w for w in ws if NUM_RE.match(w[4]) or w[4] in DASH]
            if len([w for w in ws if any(abs(_cx(w) - t[1]) < 12 for t in triples)]) == 0:
                continue
            key = _band(rules, y)
            if key not in label_of:
                if any(NUM_RE.match(w[4]) for w in ws if _cx(w) > triples[0][0] - 12):
                    warnings.append(f"{where} ({title}): row at y={y:.0f} has no material group; skipped")
                continue
            letter, grp = label_of[key]
            cond = None
            if cond_x:
                k = len([r for r in cond_rules if key[0] + 0.8 < r < y])
                cond = CONDITIONS[k] if k < len(CONDITIONS) else None
            prev_max = gx + 12
            for ti, (mn, v, mx) in enumerate(triples):
                a, b, c = _cell(ws, mn), _cell(ws, v), _cell(ws, mx)
                if not (a and c and NUM_RE.match(a) and NUM_RE.match(c)):
                    prev_max = mx
                    continue
                vs = [num(a), num(b) if b and NUM_RE.match(b) else None, num(c)]
                if vs[2] < vs[0] or (vs[1] is not None and not vs[0] <= vs[1] <= vs[2]):
                    warnings.append(f"{where} ({title}) {letter}{grp}: speeds {a} / {b} / {c} out of order; max used")
                left = [w for w in ws if prev_max + 8 < _cx(w) < mn - 8]
                nxt = triples[ti + 1][0] if ti + 1 < len(triples) else 1e9
                right = [w for w in ws if mx + 8 < _cx(w) < nxt - 8]
                prev_max = mx
                grades = [w[4].rstrip(",") for w in left if GRADE_RE.match(w[4].rstrip(","))]
                styles = [w[4].rstrip(",") for w in left if STYLE_RE.match(w[4].rstrip(","))]
                common = dict(family=family, application=app, letter=letter, grp=grp, vs=vs,
                              source=source, page=page.number + 1)
                if app == "TAPPING":
                    op = "Through holes" if len(triples) > 1 and ti == 0 else ("Blind holes" if len(triples) > 1 else "")
                    for g in dict.fromkeys(grades):
                        r = _row(grade=g, catalog=", ".join(styles), operation=op, feed_type="fn",
                                 mods={"feed_note": "feed = thread pitch"}, **common)
                        out.append(r)
                    continue
                if fam_override:                                   # thread mills
                    in_row = " ".join(w[4] for w in left if re.fullmatch(r"TM\d{3}|[RL]", w[4]))
                    above = [w[4] for y2, ws2 in lines[max(0, hi - 7):hi] for w in ws2
                             if re.fullmatch(r"TM\d{3}", w[4]) and prev_mx_ok(w, triples, ti)]
                    name = in_row or (above[-1] if above else "")
                    g = grades[0] if grades else (name.split()[0] if name else "")
                    cols = [(x, t) for x, t in feed_hdr if mx < x < nxt]
                    groups = _mmr_groups(ws, mx, nxt)
                    feed_ws = groups[-1] if groups else []
                    for w in feed_ws:
                        lab = min(((abs(x - _cx(w)), t) for x, t in cols), default=(99, None))
                        if lab[0] > 12 or not NUM_RE.match(w[4]):
                            continue
                        dc = _dc(lab[1])
                        out.append(_row(grade=g, catalog=name, feed_type="fz", f=(num(w[4]), num(w[4])), dc=dc,
                                        mods={"diameter": lab[1], "feed_note": "feed per tooth by diameter (printed mm/r)"},
                                        **common | {"family": fam_override + (f" {name.split()[0]}" if name else "")}))
                    continue
                if diam_line and not grades:                       # reamers: grade above the triple
                    g = next((w[4] for y2, ws2 in lines[max(0, hi - 8):hi] for w in ws2
                              if GRADE_RE.match(w[4]) and abs(_cx(w) - v) < 14), "")
                    diams = sorted((_cx(w), w[4]) for w in diam_line if re.fullmatch(r"\d+,\d+-\d+,\d+mm", w[4]))
                    mins = sorted(x for x, t in feed_hdr if t == "min")
                    maxs = sorted(x for x, t in feed_hdr if t == "max")
                    above = [(y2, w) for y2, ws2 in lines[max(0, hi - 8):hi] for w in ws2]
                    flute = next((w[4] for y2, w in above if w[4] in ("straight", "helical") and abs(_cx(w) + 16 - v) < 30), "")
                    tipped = [w for y2, w in above if re.fullmatch(r"RM[A-Z]+(?:-E)?", w[4])]
                    cat = min(((abs(_cx(w) - v), w[4]) for w in tipped), default=(0, ""))[1]
                    common["family"] = family
                    for (dx, dl), fx0, fx1 in zip(diams, mins, maxs):
                        f0, f1 = _cell(ws, fx0), _cell(ws, fx1)
                        if not (f0 and f1 and NUM_RE.match(f0) and NUM_RE.match(f1)):
                            continue
                        lo, hi_ = (num(t) for t in dl[:-2].split("-"))
                        out.append(_row(grade=g, feed_type="fz", f=(num(f0), num(f1)), dc=(lo, hi_), catalog=cat,
                                        operation=f"{flute} flute" if flute else "", **common))
                    continue
                # inserts / boring: one row per geometry column with a feed range
                if not grades:
                    continue
                for w in right:
                    m = RANGE_RE.match(w[4])
                    if not m:
                        continue
                    lab = min(((abs(x - _cx(w)), t) for x, t in feed_hdr), default=(99, None))
                    if lab[0] > 12:
                        continue
                    out.append(_row(grade=grades[0], operation=lab[1] + (f" • {cond}" if cond else ""),
                                    f=(num(m[1]), num(m[2])),
                                    mods={"geometry": lab[1]} | ({"condition": cond, "condition_note":
                                          "condition read from the catalog's icon order (stable / unstable / interrupted)"}
                                          if cond else {}), **common))
    return out, warnings


def prev_mx_ok(w, triples, ti) -> bool:
    """A tool name printed above a table belongs to the triple below it."""
    lo = triples[ti - 1][2] if ti else 0
    hi = triples[ti + 1][0] if ti + 1 < len(triples) else 1e9
    return lo < _cx(w) < hi


def _mmr_groups(ws, lo, hi):
    groups, cur = [], None
    for w in sorted(ws, key=_cx):
        if not lo < _cx(w) < hi:
            continue
        if w[4] in ("mm/r", "mm/z"):
            cur = []
            groups.append(cur)
        elif cur is not None:
            cur.append(w)
    return groups


def _dc(label: str):
    m = re.fullmatch(r"<(\d+)mm", label)
    if m:
        return (None, float(m[1]))
    m = re.fullmatch(r">(\d+)mm", label)
    if m:
        return (float(m[1]), None)
    m = re.fullmatch(r"(\d+)-(\d+)mm", label)
    if m:
        return (float(m[1]), float(m[2]))
    return (None, None)


# ---------------------------------------------------------------------------
# Section X: indexable milling starting speeds
# ---------------------------------------------------------------------------
def parse_speed_chart(page: pymupdf.Page, source: str, heading: str) -> Tuple[List[Dict], List[str]]:
    lines = _lines(page)
    where = f"page {page.number + 1}"
    coolant = "wet" if "Wet Machining" in heading else "dry"
    if "Extra Fine Pitch" in heading:
        coolant += ", extra fine pitch cutters"
    if "High Speed Cutting" in heading:
        coolant += ", high speed cutting"
    sub = next((" ".join(w[4] for w in ws) for y, ws in lines if ws and ws[0][4] == "Metric" or
                any(w[4] == "Metric" for w in ws[:2])), "")
    sub = re.sub(r"^\s*Metric\s*•\s*", "", _printable(sub).strip()).replace("Proﬁ ling", "Profiling").replace("™", "")
    sub = re.sub(r"\s*•\s*(?:Dry|Wet) Machining", "", sub).replace(", and", " and")
    operation = f"{sub} • {coolant}" if sub else coolant
    heads = [(i, y, ws) for i, (y, ws) in enumerate(lines)
             if len([w for w in ws if GRADE_RE.match(w[4])]) >= 2 and y > 90]
    out, warnings = [], []
    for hn, (hi, hy, hws) in enumerate(heads):
        grades = sorted((_cx(w), w[4]) for w in hws if GRADE_RE.match(w[4]))
        gx = next((_cx(w) for y, ws in lines[hi:hi + 3] for w in ws if w[4] == "Group"), 81)
        wet_only = {g for (x, g) in grades
                    if any(w[4] == "*" and 0 < _cx(w) - x < 25 for w in hws)}
        end_y = heads[hn + 1][1] - 5 if hn + 1 < len(heads) else 1e9
        body = [(y, ws) for y, ws in lines[hi + 1:] if y < end_y]
        rows = []
        for y, ws in body:
            g = [w for w in ws if re.fullmatch(r"\d", w[4]) and abs(_cx(w) - (gx + 10)) < 8]
            if g:
                rows.append((y, int(g[0][4]), ws))
        letters = [(y, w[4]) for y, ws in body for w in ws if w[4] in tuple("PMKNSH") and _cx(w) < gx]
        try:
            blocks = _letter_blocks(rows, letters, where, "speed chart")
        except ValueError as e:
            warnings.append(f"{e}; skipped")
            continue
        for letter, block in blocks:
            for y, n, ws in block:
                cells = sorted((w for w in ws if gx + 20 < _cx(w) < 560 and (NUM_RE.match(w[4]) or w[4] in DASH)), key=_cx)
                if len(cells) != 3 * len(grades):
                    warnings.append(f"{where}: {letter}{n} has {len(cells)} cells for {len(grades)} grades; skipped")
                    continue
                for k, (_, g) in enumerate(grades):
                    t = [c[4] for c in cells[3 * k:3 * k + 3]]
                    if not all(NUM_RE.match(x) for x in t):
                        continue
                    a, st, b = (num(x) for x in t)
                    lo, hi_ = min(a, b), max(a, b)
                    if not lo <= st <= hi_:
                        warnings.append(f"{where}: {letter}{n} {g}: speeds {t} out of order; max used")
                    out.append(_row(grade=g, family="Indexable milling", application="MILLING", letter=letter,
                                    grp=n, vs=[lo, st, hi_], source=source, page=page.number + 1,
                                    operation=operation, feed_type="fz",
                                    mods={"speed_note": "starting speed: thickest / first-choice / thinnest average chip",
                                          "coolant": coolant.split(",")[0]}
                                    | ({"note": "recommended for wet machining only"} if g in wet_only else {})))
    return out, warnings


def parse_kennametal_holefinish(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    with pymupdf.open(path) as doc:
        heading = ""
        for page in doc:
            if page.number + 1 < SKIP_PAGES_BEFORE:
                continue
            t = page.get_text()
            m = re.search(r"Recommended Starting Speeds for [^\n]+", t)
            if m:
                heading = m[0]
            if "Indexable Milling" in t[:200] or (heading and re.search(r"^\s*kennametal\.com\s*\n\s*X\d+", t)):
                if re.search(r"\n\s*X\d+\s*\n", t[:60]) and "Material" in t and "Group" in t and heading:
                    r, w = parse_speed_chart(page, source, heading)
                    rows += r
                    warnings += w
                continue
            if 800 <= page.number + 1 <= 1100:
                continue                                  # solid end mills: parsed by kennametal_catalog
            if "Starting" in t and "Value" in t and re.search(r"\bmin\b", t) and "Group" in t:
                r, w = parse_table_page(page, source)
                rows += r
                warnings += w
    return rows, warnings


if __name__ == "__main__":
    import collections
    import sys
    rs, ws = parse_kennametal_holefinish(sys.argv[1], "x")
    print("\n".join(ws))
    print(len(rs), collections.Counter((r["page"], r["application"], r["tool_family"]) for r in rs))
