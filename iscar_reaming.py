"""Read ISCAR reamer cutting-data tables (Hole Making catalog) without an LLM.

- H-REAM: per group range ("1-5") and per lead type (Lead A / Lead B), a feed range, a rake angle
  and a cutting speed for each cutting material (Carbide, Coated Carbide, Cermet, PCD, CBN). The
  column headers are printed vertically; their positions give the columns. The cutting material
  is stored as the grade.
- RM-MTR: per ISCAR group list ("1-10", "12,13", "38,40-41") one speed range, and a separate table
  of feed per reamer diameter; each group gets one row per diameter band.
- BAYO T-REAM heads: per block of groups and per hole type / choice column, a grade and insert
  geometry ("IC908 LB"), "Vc = a - b" and a feed per tooth for each head size range
  ("BN4 - BN6 fz = 0.08 - 0.21").

Only page text and the table rules are read.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from iscar_materials import BRAND
from sandvik_catalog import _cx, _lines

RANGE_RE = re.compile(r"^(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$")
GROUPS_RE = re.compile(r"^\d{1,2}(?:-\d{1,2})?(?:,\s*\d{1,2}(?:-\d{1,2})?)*$")


def expand_groups(spec: str) -> List[str]:
    """'38,40-41' -> ['38', '40', '41']; '1-5' -> 1..5."""
    out = []
    for part in spec.replace(" ", "").split(","):
        a, _, b = part.partition("-")
        out += [str(n) for n in range(int(a), int(b or a) + 1)]
    return out


def _row(grade, family, operation, group, app, ftype, feeds, vcs, dc, modifiers, source, page) -> Dict:
    return {"brand": BRAND, "grade": grade, "catalog_number": "", "tool_family": family, "operation": operation,
            "iso_group": "", "material_code": group, "cmc_no": "", "material": f"ISCAR group {group}",
            "hardness": "", "hardness_hb": None, "application": app, "feed_type": ftype, "values_paired": False,
            "dc_min_mm": dc[0], "dc_max_mm": dc[1],
            "fn_min_mm_rev": feeds[0], "fn_mid_mm_rev": feeds[1], "fn_max_mm_rev": feeds[2],
            "vc_at_fn_min_m_min": vcs[0], "vc_at_fn_mid_m_min": vcs[1], "vc_at_fn_max_m_min": vcs[2],
            "ap_mm": None, "modifiers": modifiers, "source": source, "page": page}


def _rng(text: str) -> Optional[Tuple[float, float]]:
    m = RANGE_RE.match(text.replace(" ", ""))
    return (float(m.group(1)), float(m.group(2))) if m else None


# ---------------------------------------------------------------------------
# H-REAM
# ---------------------------------------------------------------------------
def parse_hream_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    heads = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            if ln["dir"] == (0.0, -1.0):
                t = "".join(s["text"] for s in ln["spans"]).strip()
                x0, y0, x1, y1 = ln["bbox"]
                if t and 40 < x0 < 555:
                    heads.append([x0, x1, y0, y1, t])
    if not any(h[4].startswith("Material No") for h in heads):
        return [], []
    lines = [(y, [w for w in ws if 40 < w[0] < 555]) for y, ws in _lines(page)]
    out, warnings = [], []
    # one table per "Material No." header
    starts = sorted((h for h in heads if h[4].startswith("Material No")), key=lambda h: h[2])   # top to bottom
    for k, mno in enumerate(starts):
        top = mno[3]
        bottom = starts[k + 1][2] - 40 if k + 1 < len(starts) else 1e9
        cols = [h for h in heads if abs(h[3] - mno[3]) < 20 and h is not mno]
        merged: List[List] = []                      # "Coated" + "Carbide" side by side -> one column
        for h in sorted(cols):
            if merged and h[0] - merged[-1][1] < 2 and merged[-1][4] == "Coated":
                merged[-1][1], merged[-1][4] = h[1], "Coated Carbide"
            else:
                merged.append(list(h))
        if not merged:
            warnings.append(f"{where}: H-REAM table without column headers; skipped")
            continue
        leads = []
        for y, ws in lines:
            if top - 95 < y < top - 30:
                for i, w in enumerate(ws):
                    if w[4] == "Lead":
                        leads.append((w[0], " ".join(x[4] for x in ws[i:i + 2])))
        leads.sort()
        title = next((" ".join(w[4] for w in ws) for y, ws in reversed(lines) if y < top - 60
                      and re.search(r"H-REAM|Cutting Conditions", " ".join(w[4] for w in ws))), "H-REAM")
        family = re.sub(r"\s*(Cutting Conditions.*|\((Metric|Imperial)\))$", "", title).strip() or "H-REAM"
        for y, ws in lines:
            if not (top < y < bottom):
                continue
            g = next((w for w in ws if w[0] < mno[1] + 6 and GROUPS_RE.match(w[4])), None)
            if g is None:
                continue
            groups = expand_groups(g[4])
            cells = {}
            for w in ws:
                if w is g:
                    continue
                c = min(range(len(merged)), key=lambda i: abs((merged[i][0] + merged[i][1]) / 2 - _cx(w)))
                if abs((merged[c][0] + merged[c][1]) / 2 - _cx(w)) < 16:
                    cells[c] = w[4]
            # each lead's block of columns starts with its Feed column; blocks and leads match left to right
            feed_cols = [i for i, h in enumerate(merged) if h[4].startswith("Feed")]
            if len(feed_cols) != len(leads):
                warnings.append(f"{where}: {len(leads)} lead labels for {len(feed_cols)} feed columns; row {g[4]} skipped")
                continue
            for li, (lx, lead) in enumerate(leads):
                end = feed_cols[li + 1] if li + 1 < len(feed_cols) else len(merged)
                lc = list(range(feed_cols[li], end))
                feed = next((_rng(cells[i]) for i in lc if merged[i][4].startswith("Feed") and i in cells), None)
                rake = next((cells[i] for i in lc if merged[i][4].startswith("Rake") and i in cells), "")
                for i in lc:
                    name = merged[i][4]
                    if name.startswith(("Feed", "Rake")) or i not in cells:
                        continue
                    v = _rng(cells[i])
                    if not v or not feed:
                        continue
                    for grp in groups:
                        out.append(_row(name, family, lead, grp, "REAMING", "fn", (feed[0], None, feed[1]),
                                        (v[0], None, v[1]), (None, None),
                                        {"rake_deg": rake, "grade_note": "cutting material, as printed",
                                         "speed_note": "min-max"}, source, page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# RM-MTR
# ---------------------------------------------------------------------------
def parse_rm_mtr_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 15 < w[0] < 555]) for y, ws in _lines(page)]
    words = [w for y, ws in lines for w in ws]
    gh = next((w for y, ws in lines for w in ws if w[4] == "ISCAR" and
               "Group" in [x[4] for x in ws]), None)
    vh = next((w for y, ws in lines for w in ws if w[4].startswith("V") and "(m/min)" in [x[4] for x in ws]), None)
    fh = next((y for y, ws in lines if "Feed" in [w[4] for w in ws] and "Recommendations" in [w[4] for w in ws]), None)
    if not gh or not vh or fh is None:
        return [], []
    title = next((" ".join(w[4] for w in ws) for y, ws in lines if "Speed Recommendations" in " ".join(w[4] for w in ws)), "")
    family = re.sub(r"\s*\((Metric|Imperial)\)", "", title.replace("Cutting Speed Recommendations", "")).strip() or "RM-MTR"
    gx = (gh[0] + 60)                                # header "ISCAR Material Group" starts at the column's left
    specs = [((w[1] + w[3]) / 2, w[4]) for w in words if gh[1] < w[1] < fh and abs(_cx(w) - gx) < 45
             and GROUPS_RE.match(w[4])]
    out, warnings = [], []
    vcs = []
    for y, ws in lines:
        if not (gh[1] < y < fh):
            continue
        v = next((w for w in ws if abs(_cx(w) - _cx(vh)) < 30 and _rng(w[4])), None)
        if v is None:
            continue
        cy = (v[1] + v[3]) / 2
        spec = min(specs, key=lambda s: abs(s[0] - cy), default=None)
        if spec is None or abs(spec[0] - cy) > 14:
            warnings.append(f"{where} ({family}): speed {v[4]} has no group beside it; skipped")
            continue
        mtype = " ".join(w[4] for w in ws if w[0] < gx - 45 and w[0] > 150)
        vcs.append((spec[1], mtype, _rng(v[4])))
    feeds = []
    for y, ws in lines:
        if y <= fh:
            continue
        rs = [_rng(w[4]) for w in ws if _rng(w[4])]
        if len(rs) == 2 and rs[0][0] >= 1:
            feeds.append((rs[0], rs[1]))
    for spec, mtype, (v0, v1) in vcs:
        for (d0, d1), (f0, f1) in feeds:
            for grp in expand_groups(spec):
                out.append(_row(family, family, mtype, grp, "REAMING", "fn", (f0, None, f1), (v0, None, v1), (d0, d1),
                                {"grade_note": "the table prints no grade; the reamer family is used as the grade",
                                 "speed_note": "min-max"}, source, page.number + 1))
    return out, warnings


# ---------------------------------------------------------------------------
# BAYO T-REAM heads
# ---------------------------------------------------------------------------
GRADE_WORD_RE = re.compile(r"^(?!BN)[A-Z]{2}\d{1,4}[A-Z]?$")      # IC908, IC30N, ID5, RN01 (BN4 is a head size)


def parse_bayo_page(page: pymupdf.Page, source: str, family: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 30 < w[0] < 560]) for y, ws in _lines(page)]
    words = [w for y, ws in lines for w in ws]
    no = next((w for w in words if w[4].startswith("No.")), None)
    choices = [w for w in words if w[4] == "Choice"]
    if no is None or not choices:
        return [], []
    hdr_y = max(w[1] for w in choices)
    # columns: "First Choice" / "Second Choice" labels, plus a fixed-grade column headed by a grade (IC08)
    cols = []
    for c in choices:
        first = next((w for w in words if abs(w[1] - c[1]) < 2 and w[2] < c[0] and c[0] - w[2] < 15), None)
        cols.append({"x": _cx(first) / 2 + _cx(c) / 2 if first else _cx(c), "choice": f"{first[4] if first else ''} choice".strip(),
                     "grade": None})
    fixed = [w for w in words if GRADE_WORD_RE.match(w[4]) and w[1] < hdr_y - 20]
    for f in fixed:
        note = " ".join(w[4] for y, ws in lines if f[3] < y < hdr_y + 6 for w in ws if abs(_cx(w) - _cx(f)) < 45)
        cols.append({"x": _cx(f), "choice": note, "grade": f[4]})
    cols.sort(key=lambda c: c["x"])
    # hole-type labels ("Through Hole", "Interrupted Blind Hole") above the choice columns
    labels = []
    for y, ws in lines:
        if y < hdr_y - 10 and any(w[4] == "Hole" for w in ws):
            cur = []
            for w in ws:
                if cur and w[0] - cur[-1][2] > 15:
                    labels.append(cur)
                    cur = []
                cur.append(w)
            labels.append(cur)
    labels = [(sum(_cx(w) for w in l) / len(l), " ".join(w[4] for w in l)) for l in labels if any(w[4] == "Hole" for w in l)]
    for c in cols:
        if c["grade"] is None and labels:
            c["hole"] = min(labels, key=lambda l: abs(l[0] - c["x"]))[1]
    bounds = [(cols[k - 1]["x"] + cols[k]["x"]) / 2 if k else 0 for k in range(len(cols))] + [1e9]
    groups = sorted(((w[1] + w[3]) / 2, w[4]) for w in words if w[1] > hdr_y and abs(_cx(w) - _cx(no)) < 12
                    and re.fullmatch(r"\d{1,2}", w[4]))
    out, warnings = [], []
    per_col = []
    for k, c in enumerate(cols):
        lo, hi = max(bounds[k], no[2] + 2), bounds[k + 1]          # right of the group number column
        entries = []          # (y, kind, value)
        for y, ws in lines:
            if y <= hdr_y:
                continue
            cw = [w for w in ws if lo <= _cx(w) < hi]
            t = [w[4] for w in cw]
            if len(t) >= 2 and GRADE_WORD_RE.match(t[0]) and c["grade"] is None:
                entries.append((y, "grade", (t[0], " ".join(t[1:]))))
            if "Vc" in t and t[-1] and _rng(t[-1]):
                entries.append((y, "vc", _rng(t[-1])))
            if "fz" in t and _rng(t[-1]) and t[0].startswith("BN"):
                entries.append((y, "fz", (" ".join(t[:t.index("fz")]), _rng(t[-1]))))
        per_col.append((c, entries, [e for e in entries if e[1] == ("vc" if c["grade"] else "grade")]))
    # blocks of groups line up across the columns: a block ends where the next one starts in any column
    # (from the grade lines; a fixed-grade column's own "Vc =" lines start a little lower)
    all_starts = sorted({round(st[0]) for c, _, sts in per_col if c["grade"] is None for st in sts})
    for c, entries, starts in per_col:
        own = [round(st[0]) for st in starts]
        for b, st in enumerate(starts):
            nxt = min(next((y for y in all_starts if y > st[0] + 8), 1e9), next((y for y in own if y > st[0] + 2), 1e9))
            block = [e for e in entries if st[0] - 1 <= e[0] < nxt - 1]
            grade, geo = (c["grade"], "") if c["grade"] else st[2]
            vc = next((e[2] for e in block if e[1] == "vc"), None)
            fzs = [e[2] for e in block if e[1] == "fz"]
            gs = [g for y, g in groups if st[0] - 4 <= y < nxt - 4]
            if not vc or not fzs or not gs:
                if gs and (vc or fzs):
                    warnings.append(f"{where} ({family}): groups {gs[0]}-{gs[-1]} {grade}: incomplete block; skipped")
                continue
            hole = c.get("hole", "")
            for heads, (f0, f1) in fzs:
                op = ", ".join(x for x in (hole, c["choice"], f"geometry {geo}" if geo else "", f"heads {heads}") if x)
                for g in gs:
                    out.append(_row(grade, family, op, g, "REAMING", "fz", (f0, None, f1), (vc[0], None, vc[1]),
                                    (None, None), {"speed_note": "min-max", "heads": heads}, source, page.number + 1))
    return out, warnings


def parse_iscar_reaming(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if "H-REAM" in t and "Cutting Speed" in t and "Material No" in t:
                r, w = parse_hream_page(page, source)
            elif "Cutting Speed Recommendations" in t and "ISCAR Material Group" in t and "Feed Recommendations" in t:
                r, w = parse_rm_mtr_page(page, source)
            elif "Choice" in t and "fz" in t and "BN" in t and "Vc" in t:
                r, w = parse_bayo_page(page, source, "BAYO T-REAM High Speed Reamer Heads")
            else:
                continue
            rows += r
            warnings += w
    return rows, warnings
