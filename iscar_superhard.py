"""Read ISCAR CBN, PCD and ceramic cutting recommendations (CBN/PCD/Ceramic catalog) without an LLM.

These tables are keyed by grade and a material category ("hardened steel", "heat resistant
alloy", "grey cast iron", ISO letter badge on the page), not by ISCAR group numbers. Each category
is mapped to ISCAR material groups with CATEGORY_GROUPS below (a mapping chosen for this project,
not printed by ISCAR); the category as printed is kept in modifiers.material_category.

Rows are read where a line holds a grade (IN.., IS.., IW.., BI.., IB.., ID..), a cutting speed
("120-300", or min-optimum-max "120-200-300") and a feed. Tables with continuous / light interrupted /
heavy interrupted speed columns give one row per cut type (in `operation`). A row's material is the
category named in its own text, else in a label (horizontal or vertical) spanning the row left of the
grade, else the page's ISO badge ("Hardened Materials", "Cast Iron", "Super Alloys").

Only page text is read; charts (speed bands drawn as bars) are not.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from iscar_holemaking import _cell, _columns
from iscar_reaming import _row
from sandvik_catalog import _cx, _lines

GRADE_RE = re.compile(r"^(?:IN|IS|IW|BI|IB|ID)\d{1,4}[A-Z]{0,3}\*?$")
VC_RE = re.compile(r"^(\d{2,4})-(\d{2,4})(?:-(\d{2,4}))?$")
FEED_RE = re.compile(r"^(\d*\.\d+)-(\d*\.\d+)(?:-(\d*\.\d+))?$")

# category keywords -> ISCAR groups (most specific first). Agreed for this project; ISCAR's tables
# give categories, not group numbers.
CATEGORY_GROUPS: List[Tuple[str, List[str]]] = [
    (r"chilled cast iron|hard cast iron|white cast iron", ["40"]),
    (r"hardened cast iron|cast iron.{0,20}hardened", ["41"]),
    (r"hardened steel|hard steel|hardened material|HRc|HRC\s*[45]\d|45-55|55-65|^hardened$", ["38", "39"]),
    (r"grey cast iron|gray cast iron|\(GG\)", ["15", "16"]),
    (r"ductile|nodular|\(GGG\)", ["17", "18"]),
    (r"malleable", ["19", "20"]),
    (r"cast iron", ["15", "16", "17", "18", "19", "20"]),
    (r"Fe based|Fe-based", ["31", "32"]),
    (r"Ni based|Ni-based|Co based|Ni or Co|inconel|nickel|cobalt", ["33", "34", "35"]),
    (r"titanium", ["36", "37"]),
    (r"heat.?resistant|super ?alloy|HRSA|high temp", ["31", "32", "33", "34", "35"]),
    (r"alumin(i?um).{0,30}(>|above)\s*12|>12%\s*Si", ["25"]),
    (r"alumin(i?um).{0,30}(<|≤|below)\s*12|<12%", ["21", "22", "23", "24"]),
    (r"alumin(i?um)", ["21", "22", "23", "24", "25"]),          # not "alumina" (a ceramic)
    (r"copper|brass|bronze", ["26", "27", "28"]),
    (r"plastic|ebonite|fiber|fibre|graphite|chipboard|composite|non.?metallic", ["29", "30"]),
]
BADGES = [("Hardened Materials", "hardened materials"), ("Cast Iron", "cast iron"),
          ("Super Alloys", "heat resistant super alloys"), ("Nonferrous Materials", "aluminium")]


NO_GROUP = r"carbide|wood|sintered|powder metal|mill roll"      # materials ISCAR's groups don't cover


def category_groups(text: str) -> Optional[List[str]]:
    if re.search(NO_GROUP, text, re.I):
        return None
    for pat, groups in CATEGORY_GROUPS:
        if re.search(pat, text, re.I):
            return groups
    return None


def _is_label(t: str) -> bool:
    """A table label, not prose: short, no grade names, no bullet."""
    return len(t) <= 45 and not t.startswith(("•", "*")) and not any(GRADE_RE.match(x) for x in t.split())


def _labels(page: pymupdf.Page) -> List[Tuple[Tuple[float, float, float, float], str]]:
    """Every table label line (any direction) that names a material category, with its box. A
    vertical label printed as two lines ("Hardened" / "Steel") is joined first."""
    out, vert = [], []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            t = " ".join(s["text"] for s in ln["spans"]).strip()
            if not t or not _is_label(t):
                continue
            if ln["dir"] != (1.0, 0.0):
                vert.append([list(ln["bbox"]), t])
            elif category_groups(t):
                out.append((tuple(ln["bbox"]), t))
    vert.sort(key=lambda v: (v[0][0], v[0][1]))
    joined: List[List] = []
    for bb, t in vert:
        prev = joined[-1] if joined else None
        if prev and abs(bb[0] - prev[0][2]) < 4 and bb[1] < prev[0][3] + 2 and bb[3] > prev[0][1] - 2:
            prev[0] = [prev[0][0], min(prev[0][1], bb[1]), bb[2], max(prev[0][3], bb[3])]
            prev[1] = f"{prev[1]} {t}"
        else:
            joined.append([bb, t])
    out += [(tuple(bb), t) for bb, t in joined if category_groups(t)]
    # neighbouring lines of one label ("heat-resistant" / "super alloys") are read as one
    return out


def parse_superhard_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    where = f"page {page.number + 1}"
    text = page.get_text()
    lines = [(y, [w for w in ws if 25 < w[0] < 570]) for y, ws in _lines(page)]
    lines = [(y, ws) for y, ws in lines if ws]
    words = [w for y, ws in lines for w in ws]
    # the ISO badges are images; the page heading names the material ("Grade Guide – Hardened Steel - Uncoated")
    m = re.search(r"Grade Guide\s*[–-]\s*([^\n]+)", text)
    badge = m.group(1).strip() if m and category_groups(m.group(1)) else None
    # "Workpiece Material" / "Work Material" columns: a row's material is that column's cell (merged cells
    # are bounded by the column's own rules)
    cols = _columns(page, 0)
    mat_heads = [w for w in words if w[4] == "Material" and any(x[4] in ("Workpiece", "Work") and abs(x[1] - w[1]) < 14
                                                               and abs(_cx(x) - _cx(w)) < 40 for x in words)]
    cols_all = _columns(page, 0)
    labels = []
    for bb, t in _labels(page):
        # a label reaches over its whole (merged) table cell, bounded by its column's rules
        c = next((c for c in cols_all if c[0] - 2 <= bb[0] and bb[2] <= c[1] + 2 and c[1] - c[0] < 160), None)
        cy0 = (bb[1] + bb[3]) / 2
        top = max((r for r in c[2] if r < bb[1] + 1), default=bb[1]) if c else bb[1]
        bottom = min((r for r in c[2] if r > bb[3] - 1), default=bb[3]) if c else bb[3]
        labels.append(((bb[0], min(top, bb[1]), bb[2], max(bottom, bb[3])), t))
    feed_heads = [w for w in words if w[4] == "Feed"]
    grade_heads = [w for w in words if w[4] == "Grade"]
    grades = [w for w in words if GRADE_RE.match(w[4])]
    # interrupted-cut speed columns ("Continuous Cut", "Light Interrupted", "Heavy Interrupted"), printed vertically
    modes = []
    for b in page.get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            t = " ".join(s["text"] for s in ln["spans"]).strip()
            if re.match(r"^(Continuous|Light|Heavy)", t):
                modes.append(((ln["bbox"][0] + ln["bbox"][2]) / 2, ln["bbox"][3], t.split()[0].lower()))
    out, warnings = [], []
    for y, ws in lines:
        vcs = [w for w in ws if VC_RE.match(w[4]) and float(VC_RE.match(w[4]).group(1)) >= 10]
        feeds = [w for w in ws if FEED_RE.match(w[4])]
        cy = (ws[0][1] + ws[0][3]) / 2
        if vcs and not feeds:
            # a feed printed once for several rows (merged cell): the Feed column's cell holding this row
            fh = max((h for h in feed_heads if h[1] < cy), key=lambda h: h[1], default=None)
            fc = next((c for c in cols_all if fh and c[0] - 2 <= _cx(fh) <= c[1] + 2 and c[1] - c[0] < 120), None)
            cell = _cell(words, fc, cy).replace(" ", "") if fc else ""
            if FEED_RE.match(cell):
                feeds = [(fc[0], cy, fc[1], cy, cell)]
        if not vcs or not feeds:
            continue
        same = [w for w in ws if GRADE_RE.match(w[4])]
        g = same[0] if same else None
        if g is None:
            # a grade printed once for several rows (merged cell): the Grade column's cell holding this row
            gh = max((h for h in grade_heads if h[1] < cy), key=lambda h: h[1], default=None)
            gc = next((c for c in cols_all if gh and c[0] - 2 <= _cx(gh) <= c[1] + 2 and c[1] - c[0] < 120), None)
            if gc:
                top = max((r for r in gc[2] if r < cy), default=None)
                bottom = min((r for r in gc[2] if r > cy), default=None)
                g = next((w for w in grades if top is not None and bottom is not None and top < (w[1] + w[3]) / 2 < bottom
                          and gc[0] - 2 <= _cx(w) <= gc[1] + 2), None)
        if g is None:
            g = min((w for w in grades if w[0] < vcs[0][0]), key=lambda w: abs((w[1] + w[3]) / 2 - cy), default=None)
        if g is None or abs((g[1] + g[3]) / 2 - cy) > 30:
            warnings.append(f"{where}: speed {vcs[0][4]} has no grade beside it; skipped")
            continue
        cat = None
        head = max((h for h in mat_heads if h[1] < cy), key=lambda h: h[1], default=None)
        if head is not None:
            col = next((c for c in cols if c[0] - 2 <= _cx(head) <= c[1] + 2 and c[1] - c[0] < 160), None)
            cell = _cell(words, col, cy) if col else ""
            cat = cell if cell and _is_label(cell) and category_groups(cell) else None
        if cat is None:
            span = [(t, (bb[3] - bb[1])) for bb, t in labels if bb[1] - 3 <= cy <= bb[3] + 3
                    and g[0] - 130 < bb[0] and bb[2] < g[0] + 2]
            cat = min(span, key=lambda s: s[1])[0] if span else badge
        groups = category_groups(cat or "")
        if not groups:
            warnings.append(f"{where}: {g[4]} {vcs[0][4]}: material category not recognised; skipped")
            continue
        f = FEED_RE.match(feeds[0][4]).groups()
        fmin, fmid, fmax = (float(f[0]), float(f[1]), float(f[2])) if f[2] else (float(f[0]), None, float(f[1]))
        dmode = re.search(r"\b(turning|milling|grooving|boring)\b", " ".join(w[4] for w in ws), re.I)
        app = "MILLING" if dmode and dmode.group(1).lower() == "milling" else "GENERAL TURNING"
        for v in vcs:
            if v[0] > feeds[0][0]:
                continue
            m = VC_RE.match(v[4]).groups()
            vc = (float(m[0]), float(m[1]), float(m[2])) if m[2] else (float(m[0]), None, float(m[1]))
            # under a Continuous / Light / Heavy Interrupted column (a row may fill only one of them)
            mode = min((md for md in modes if md[1] < cy), key=lambda md: abs(md[0] - _cx(v)), default=None)
            op = ", ".join(x for x in (f"{mode[2]} cut" if mode and abs(mode[0] - _cx(v)) < 25 else "", cat) if x)
            for grp in groups:
                out.append(_row(g[4].rstrip("*"), "CBN / PCD / ceramic inserts", op, grp, app, "fn",
                                (fmin, fmid, fmax), vc, (None, None),
                                {"material_category": cat, "speed_note": "min / optimum / max" if vc[1] else "min-max",
                                 "group_note": "ISCAR prints a material category, mapped to ISCAR groups (project mapping)"},
                                source, page.number + 1))
    return out, warnings


def parse_pcd_standard_page(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """PCD "Standard Cutting Conditions": per material (merged cell) and operation (semi-finish /
    finish / milling) vc, ap and f, then a mark under each PCD grade (ID4 / ID5 / ID8): ✓ first
    choice, — second choice, blank not recommended. One row per marked grade."""
    where = f"page {page.number + 1}"
    lines = [(y, [w for w in ws if 25 < w[0] < 570]) for y, ws in _lines(page)]
    words = [w for y, ws in lines for w in ws]
    hdr = next(((y, ws) for y, ws in lines if sum(1 for w in ws if GRADE_RE.match(w[4])) >= 2
                and "Material" in [w[4] for w in ws]), None)
    if hdr is None:
        return [], []
    gcols = [(_cx(w), w[4]) for w in hdr[1] if GRADE_RE.match(w[4])]
    mat_head = next(w for w in hdr[1] if w[4] == "Material")
    cols = _columns(page, hdr[0])
    mcol = next((c for c in cols if c[0] - 2 <= mat_head[0] and c[1] - c[0] < 200 and c[1] > mat_head[0]), None)
    out, warnings = [], []
    for y, ws in lines:
        if y <= hdr[0] + 4:
            continue
        v = next((w for w in ws if VC_RE.match(w[4])), None)
        op = next((w[4] for w in ws if w[4] in ("semi-finish", "finish", "milling", "roughing")), None)
        if v is None or op is None:
            continue
        cy = (ws[0][1] + ws[0][3]) / 2
        mat = _cell(words, mcol, cy) if mcol else ""
        groups = category_groups(mat)
        if not groups:
            warnings.append(f"{where}: material {mat[:30]!r} has no ISCAR group in the mapping; skipped")
            continue
        rngs = [w for w in ws if FEED_RE.match(w[4]) and w[0] > v[2]]
        ap, f = (rngs[0], rngs[1]) if len(rngs) >= 2 else (None, rngs[0] if rngs else None)
        if f is None:
            continue
        fm = FEED_RE.match(f[4]).groups()
        vm = VC_RE.match(v[4]).groups()
        for gx, grade in gcols:
            mark = next((w[4] for w in ws if w[4] in ("✓", "—") and abs(_cx(w) - gx) < 12), None)
            if not mark:
                continue
            for grp in groups:
                out.append(_row(grade, "PCD inserts (standard cutting conditions)", f"{op}, {mat}", grp,
                                "MILLING" if op == "milling" else "GENERAL TURNING", "fn",
                                (float(fm[0]), None, float(fm[1])), (float(vm[0]), None, float(vm[1])), (None, None),
                                {"material_category": mat, "choice": "first" if mark == "✓" else "second",
                                 "ap_mm_range": ap[4] if ap else None, "speed_note": "min-max",
                                 "group_note": "ISCAR prints a material category, mapped to ISCAR groups (project mapping)"},
                                source, page.number + 1))
    return out, warnings


def parse_iscar_superhard(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            if re.search(r"\bSFM\b|\(Imperial\)", t) and "m/min" not in t:
                continue
            if "Standard Cutting Conditions" in t and "ID5" in t:
                r, w = parse_pcd_standard_page(page, source)
                rows += r
                warnings += w
            elif re.search(r"Recommend\w*\s+Cutting Conditions|Cutting Speed \(m/min\)|Grade and Speed", t):
                r, w = parse_superhard_page(page, source)
                rows += r
                warnings += w
    return rows, warnings
