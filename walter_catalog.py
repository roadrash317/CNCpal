"""Read Walter's cutting-data tables (WALTER General Catalog, Perform line catalog, technical compendium).

Walter prints its tables over a two-page spread: the left page lists the material groups (P1-P15, M1-M3,
K1-K7, N1-N10, S1-S10, H1-H4, O1-O6, its "machining groups", with Brinell hardness and tensile strength)
and the first grade columns; the right page continues the grade columns on the same row heights. This
module finds the machining-group rows, the header tokens above them and the cells on both pages; the
section readers below turn headers and cells into cutting-data rows.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

BRAND = "Walter"
GROUP_RE = re.compile(r"^(P1[0-5]|P[1-9]|M[1-3]|K[1-7]|N10|N[1-9]|S10|S[1-9]|H[1-4]|O[1-6])$")
ISO_OF = lambda g: g[0]


class Word:
    __slots__ = ("x0", "y0", "x1", "y1", "text", "font")

    def __init__(self, x0, y0, x1, y1, text, font):
        self.x0, self.y0, self.x1, self.y1, self.text, self.font = x0, y0, x1, y1, text, font

    @property
    def xc(self):
        return (self.x0 + self.x1) / 2

    def __repr__(self):
        return f"{self.text}@{self.x0:.0f},{self.y0:.0f}"


def words(page) -> List[Word]:
    """Words with their font; icon glyphs (MontanPi) are dropped."""
    out = []
    for b in page.get_text("rawdict")["blocks"]:
        for l in b.get("lines", []):
            for s in l["spans"]:
                if "Montan" in s["font"]:
                    continue
                cur = []
                for ch in s["chars"] + [None]:
                    if ch is None or ch["c"].isspace():
                        if cur:
                            out.append(Word(cur[0]["bbox"][0], cur[0]["bbox"][1], cur[-1]["bbox"][2], cur[-1]["bbox"][3],
                                            "".join(c["c"] for c in cur), s["font"]))
                        cur = []
                    else:
                        cur.append(ch)
    return out


def num(t: str) -> Optional[float]:
    t = t.replace(",", ".").replace("–", "-").strip()
    try:
        return float(t)
    except ValueError:
        return None


class Spread:
    """A table over a left page (with the machining groups) and, when it continues there, the right page."""

    def __init__(self, doc, left_index: int):
        self.left_index = left_index
        self.L = words(doc[left_index])
        lab = [w for w in self.L if GROUP_RE.match(w.text)]
        # the group column: the x where most group labels sit
        xs = {}
        for w in lab:
            xs.setdefault(round(w.x0 / 6), []).append(w)
        col = max(xs.values(), key=len) if xs else []
        self.label_x = min(w.x0 for w in col) if col else None
        self.rows: List[Tuple[str, float]] = [(w.text, w.y0) for w in sorted(col, key=lambda w: w.y0)] if len(col) >= 5 else []
        self.R: List[Word] = []
        if self.rows and left_index + 1 < len(doc):
            R = words(doc[left_index + 1])
            if not any(GROUP_RE.match(w.text) and abs(w.x0 - (self.label_x or 0)) < 8 for w in R):
                ys = [y for _, y in self.rows]
                hits = sum(1 for w in R if num(w.text) is not None and any(abs(w.y0 - y) < 3 for y in ys))
                if hits >= 5:
                    self.R = R
        self.top = min(y for _, y in self.rows) if self.rows else None

    def row_cells(self, y: float, page: str) -> List[Word]:
        ws = self.L if page == "L" else self.R
        xmin = (self.label_x + 15) if page == "L" else 0
        return sorted([w for w in ws if abs(w.y0 - y) < 3.2 and w.x0 > xmin], key=lambda w: w.x0)

    def header(self, page: str, y_from: float = 100) -> List[Word]:
        ws = self.L if page == "L" else self.R
        xmin = (self.label_x + 15) if page == "L" else 0
        return [w for w in ws if y_from <= w.y0 < self.top - 2 and w.x0 > xmin]

    def group_info(self) -> Dict[str, Dict]:
        """Each machining group's description, Brinell hardness and tensile strength from the left page."""
        info = {}
        for g, y in self.rows:
            ws = sorted([w for w in self.L if abs(w.y0 - y) < 3.2 and w.x0 < self.label_x - 2], key=lambda w: w.x0)
            nums = [w for w in ws if re.match(r"^\d+$", w.text) and w.x0 > self.label_x - 60]
            desc = " ".join(w.text for w in ws if w not in nums)
            info[g] = {"desc": desc, "hb": nums[0].text if nums else "", "rm": nums[1].text if len(nums) > 1 else ""}
        return info


NOT_GRADE = {"HC", "HW", "HT", "CA", "CM", "CN", "CR", "DP", "BH", "BL", "HB", "HRC", "VRR", "DIN", "ISO", "TPI", "MQL", "CBN", "PCD", "HSS", "PM"}
GRADE_TOKEN = re.compile(r"^[A-Z][A-Z0-9]{2,}$")
FEED_TOKEN = re.compile(r"^\d,\d{1,3}$")


def grade_columns(head: List[Word]) -> List[Tuple[List[str], float, float, str]]:
    """Grade names in a header: [(grades, x0, x1, material type)], ordered by x. "WSM10 / WSM10S" is one column
    for both grades. The material type (HC coated carbide, HW uncoated, CA ceramic, BH / BL CBN, DP PCD, HT
    cermet) is the token printed above the grade."""
    rows = {}
    for w in head:
        if GRADE_TOKEN.match(w.text) and w.text not in NOT_GRADE and not FEED_TOKEN.match(w.text):
            rows.setdefault(round(w.y0 / 4), []).append(w)
    if not rows:
        return []
    gy = max(rows, key=lambda k: len(rows[k]))
    line = sorted([w for w in head if abs(w.y0 / 4 - gy) <= 1], key=lambda w: w.x0)
    cols, cur = [], []
    for w in line:
        if w.text == "/":
            continue
        slash = any(p.text == "/" and cur[-1].x1 <= p.x0 <= w.x0 for p in line) if cur else False
        both_grades = cur and GRADE_TOKEN.match(w.text) and GRADE_TOKEN.match(cur[-1].text)
        if cur and not slash and ((w.x0 - cur[-1].x1 > 14) or both_grades):
            cols.append(cur); cur = []
        cur.append(w)
    if cur:
        cols.append(cur)
    out = []
    types = [w for w in head if w.text in ("HC", "HW", "HT", "CA", "CM", "CN", "CR", "DP", "BH", "BL")]
    for c in cols:
        names = [w.text for w in c if GRADE_TOKEN.match(w.text) and w.text not in NOT_GRADE]
        if not names:
            continue
        gw = [w for w in c if GRADE_TOKEN.match(w.text) and w.text not in NOT_GRADE]
        x0, x1 = gw[0].x0, gw[-1].x1
        xc = (x0 + x1) / 2
        above = [t for t in types if t.y0 < c[0].y0]
        mt = min(above, key=lambda t: (abs(t.xc - xc) > 60, c[0].y0 - t.y0, abs(t.xc - xc))).text if above else ""
        out.append((names, x0, x1, mt))
    return out


def feed_columns(head: List[Word]) -> List[Word]:
    rows = {}
    for w in head:
        if FEED_TOKEN.match(w.text):
            rows.setdefault(round(w.y0 / 4), []).append(w)
    if not rows:
        return []
    fy = max(rows, key=lambda k: len(rows[k]))
    return sorted(rows[fy], key=lambda w: w.x0)


def nearest(cols: List[Word], x: float, tol: float = 14) -> Optional[int]:
    best = min(range(len(cols)), key=lambda i: abs(cols[i].xc - x), default=None)
    return best if best is not None and abs(cols[best].xc - x) <= tol else None


def paired_rows(sp: Spread, page: str, allow_star: bool = False) -> List[Dict]:
    """Rows of a page of the spread whose grades each have feed sub-columns (vc at f1 / f2 / f3), or a single
    speed column per grade when no feeds are printed. Returns dicts: grade(s), group, feeds, speeds, type."""
    head = sp.header(page)
    grades = grade_columns(head)
    if not grades:
        return []
    feeds = feed_columns(head)
    out = []
    # each feed column belongs to the grade column whose span (widened halfway to its neighbours) holds it
    centers = [(g[1] + g[2]) / 2 for g in grades]

    def owner(x):
        return min(range(len(grades)), key=lambda i: abs(centers[i] - x))

    fcols = {}
    for i, f in enumerate(feeds):
        fcols.setdefault(owner(f.xc), []).append(i)
    for g, y in sp.rows:
        pat = r"^\d{1,4}\*?$" if allow_star else r"^\d{1,4}$"
        cells = [w for w in sp.row_cells(y, page) if re.match(pat, w.text)]
        starred = any(w.text.endswith("*") for w in cells)
        for gi, (names, x0, x1, mt) in enumerate(grades):
            if feeds and gi in fcols:
                idx = fcols[gi]
                vals = {}
                for w in cells:
                    k = nearest(feeds, w.xc)
                    if k in idx:
                        vals[k] = float(w.text.rstrip("*"))
                if not vals:
                    continue
                fs = [num(feeds[k].text) for k in idx]
                vs = [vals.get(k) for k in idx]
                out.append({"grades": names, "group": g, "feeds": fs, "speeds": vs, "type": mt, "starred": starred})
            elif not feeds:
                vs = [float(w.text) for w in cells if abs(w.xc - centers[gi]) <= max(16, (x1 - x0) / 2 + 6)
                      and owner(w.xc) == gi]
                if vs:
                    out.append({"grades": names, "group": g, "feeds": [], "speeds": vs[:1], "type": mt})
    return out


def title(sp: Spread) -> Tuple[str, str]:
    """The table's title and subtitle from the left page (y 60-95)."""
    t = sorted([w for w in sp.L if 60 <= w.y0 < 78 and w.x0 < 400], key=lambda w: w.x0)
    s = sorted([w for w in sp.L if 80 <= w.y0 < 98 and w.x0 < 400], key=lambda w: w.x0)
    return " ".join(w.text for w in t), " ".join(w.text for w in s)


def spreads(doc, first: int = 0, last: Optional[int] = None) -> List[Spread]:
    out, i = [], first
    last = len(doc) if last is None else last
    while i < last:
        t = doc[i].get_text()
        if re.search(r"[Mm]achining\s+group", t):
            sp = Spread(doc, i)
            if sp.rows:
                out.append(sp)
                i += 2 if sp.R else 1
                continue
        i += 1
    return out


WNR_RE = re.compile(r"^[0-3]\.\d{4}$")


def material_table(doc, first: int, last: int) -> List[Dict]:
    """Material comparison table (left pages): W.-Nr. -> machining group(s). "P7 / H2" is the soft group and
    the hardened one; "P14 / P15" a material Walter places in either group (both are kept)."""
    out = []
    for i in range(first, last):
        ws = words(doc[i])
        if not any(w.text == "Germany" for w in ws):
            continue
        for w in ws:
            if not WNR_RE.match(w.text):
                continue
            line = sorted([v for v in ws if abs((v.y0 + v.y1) / 2 - (w.y0 + w.y1) / 2) < 4 and v.x0 < w.x0 - 5], key=lambda v: v.x0)
            groups = [v.text for v in line if GROUP_RE.match(v.text)]
            if not groups:
                continue
            names = sorted([v for v in ws if abs((v.y0 + v.y1) / 2 - (w.y0 + w.y1) / 2) < 4 and v.x0 > w.x1 + 5], key=lambda v: v.x0)
            out.append({"wnr": w.text, "groups": groups, "names": " ".join(v.text for v in names), "page": i + 1})
    return out


# ---- generic grid reader -------------------------------------------------------------------------------------

class Phrase:
    """Header words on one line that touch (gap < 4.5 pt) joined: "3 × Dc", "v c", "0,5–1,25"."""
    __slots__ = ("x0", "x1", "y0", "text")

    def __init__(self, ws: List[Word]):
        self.x0, self.x1, self.y0 = ws[0].x0, ws[-1].x1, min(w.y0 for w in ws)
        self.text = " ".join(w.text for w in ws)

    @property
    def xc(self):
        return (self.x0 + self.x1) / 2

    def __repr__(self):
        return f"{self.text}@{self.x0:.0f},{self.y0:.0f}"


def phrases(ws: List[Word], gap: float = 4.5) -> List[Phrase]:
    out = []
    lines: List[List[Word]] = []
    for w in sorted(ws, key=lambda w: w.y0):
        for ln in lines:
            if abs(ln[0].y0 - w.y0) < 3.5:
                ln.append(w)
                break
        else:
            lines.append([w])
    for ln in lines:
        ln.sort(key=lambda w: w.x0)
        cur = [ln[0]]
        for w in ln[1:]:
            packed = any(c.text == "×" for c in cur) and cur[-1].text[-1:].isalpha() and w.text[:1].isdigit()
            if w.x0 - cur[-1].x1 < gap and not packed:
                cur.append(w)
            else:
                out.append(Phrase(cur)); cur = [w]
        out.append(Phrase(cur))
    return out


def best_line(ps: List[Phrase], pat: re.Pattern, spread: float = 10, any_token: bool = False) -> List[Phrase]:
    """The header phrases matching `pat` on the line with most matches, plus matches within `spread` pt of it
    (`any_token`: a phrase matches when one of its words does)."""
    hits = [p for p in ps if (any(pat.match(t) for t in p.text.split()) if any_token else pat.match(p.text))]
    if not hits:
        return []
    y = max(hits, key=lambda p: sum(1 for q in hits if abs(q.y0 - p.y0) < 3.5)).y0
    return sorted([p for p in hits if abs(p.y0 - y) <= spread], key=lambda p: p.x0)


def columns(ps: List[Phrase], tol: float = 6) -> List[Tuple[float, str]]:
    """Merge phrases stacked at the same x (e.g. "1/1" over "1/2") into columns: [(x centre, "1/1|1/2")]."""
    cols: List[List[Phrase]] = []
    for p in sorted(ps, key=lambda p: p.xc):
        if cols and abs(cols[-1][-1].xc - p.xc) < tol:
            cols[-1].append(p)
        else:
            cols.append([p])
    return [(sum(p.xc for p in c) / len(c), "|".join(p.text for p in sorted(c, key=lambda p: p.y0))) for c in cols]


def assign(cells: List[Word], cols: List[float], tol: float = 13) -> Dict[int, List[Word]]:
    out: Dict[int, List[Word]] = {}
    for w in cells:
        i = min(range(len(cols)), key=lambda i: abs(cols[i] - w.xc), default=None)
        if i is not None and abs(cols[i] - w.xc) <= tol:
            out.setdefault(i, []).append(w)
    return out


def grid(sp: Spread, page: str, sub_pat: re.Pattern, owner_pat: re.Pattern, tol: float = 13):
    """Rows of one page of the spread read against its sub-column header (`sub_pat`, e.g. vc / VRR, 1/2 1/4,
    3 × Dc) and owner columns (`owner_pat`: grades or tool designations; "A / B" joined).
    Returns (owners [(x centre, names)], subs [(x centre, text, owner index)], rows [(group, {sub index: text})])."""
    ps = phrases(sp.header(page))
    subs = columns(best_line(ps, sub_pat))
    if not subs:
        return [], [], []
    own = best_line([p for p in ps if p.y0 < min(s.y0 for s in ps if sub_pat.match(s.text)) - 1], owner_pat, 9, any_token=True)
    owners = []
    for x, t in columns(own, 14):
        names = [n for n in re.split(r"[\s/|]+", t) if owner_pat.match(n)]
        owners.append((x, names, 0))
    owners2 = [(x, n) for x, n, _ in owners]
    sub3 = []
    for x, t in subs:
        oi = min(range(len(owners2)), key=lambda i: abs(owners2[i][0] - x)) if owners2 else -1
        sub3.append((x, t, oi))
    rows = []
    for g, y in sp.rows:
        a = assign(sp.row_cells(y, page), [x for x, _, _ in sub3], tol)
        rows.append((g, {i: " ".join(w.text for w in ws) for i, ws in a.items()}))
    return owners2, sub3, rows


def label_lines(sp: Spread) -> Dict[str, float]:
    """Row labels of a tool header on the left page (Designation, Coating, Dia. range, Page ...) -> y."""
    out = {}
    for p in phrases([w for w in sp.L if w.y0 < (sp.top or 0) - 2 and w.x0 > 300]):
        t = p.text.split()[0].rstrip(".:/") if p.text else ""
        if t in ("Designation", "Coating", "Coating/grade", "Dia", "Diameter", "Page", "Standard", "Drilling", "Cutting",
                 "Countersink", "Form", "Type", "Product", "Grade"):
            out.setdefault(p.text, p.y0)
    return out


def attrs_at(sp: Spread, page: str, y: float, x: float, half: float, dy: float = 2.5) -> str:
    ws = sp.L if page == "L" else sp.R
    xmin = (sp.label_x + 15) if page == "L" else 0
    return " ".join(w.text for w in sorted([w for w in ws if abs(w.y0 - y) < dy and abs(w.xc - x) <= half and w.x0 > xmin],
                                           key=lambda w: w.x0))


def vrr_charts(doc, page_index: int) -> List[Tuple[List[float], Dict[float, List[Optional[float]]]]]:
    """A VRR feed rating chart page: [(diameters, {VRR: [feed per diameter]})] for each chart block."""
    ws = words(doc[page_index])
    heads = [w for w in ws if w.text == "VRR" and w.x0 < 80]
    out = []
    for k, h in enumerate(heads):
        yend = heads[k + 1].y0 if k + 1 < len(heads) else 800
        dia = sorted([w for w in ws if abs(w.y0 - h.y0) < 3 and w.x0 > h.x1 + 5], key=lambda w: w.x0)
        dcs = [num(w.text) for w in dia]
        table = {}
        for r in [w for w in ws if h.y0 + 5 < w.y0 < yend - 5 and 40 < w.x0 < 80 and re.match(r"^\d+$", w.text)]:
            cells = [w for w in ws if abs(w.y0 - r.y0) < 7 and w.x0 > r.x1 + 5 and FEED_TOKEN.match(w.text + ("0" if w.text.count(",") and len(w.text.split(",")[1]) == 0 else ""))
                     or (abs(w.y0 - r.y0) < 7 and w.x0 > r.x1 + 5 and re.match(r"^\d+,\d+$", w.text))]
            # a row's feeds may sit a few points below its VRR number (the "5" rows)
            cells = sorted({id(c): c for c in cells}.values(), key=lambda w: w.x0)
            row = [None] * len(dcs)
            for c in cells:
                i = min(range(len(dia)), key=lambda i: abs(dia[i].x1 - c.x1))
                if abs(dia[i].x1 - c.x1) < 12:
                    row[i] = num(c.text)
            table[float(r.text)] = row
        if dcs and table:
            out.append((dcs, table))
    return out


def vrr_feed(charts, vrr: float, dc: float) -> Optional[float]:
    """Feed (mm/rev) for a VRR at a printed chart diameter; VRR values between chart rows are interpolated
    (the charts are linear in VRR)."""
    for dcs, table in charts:
        if dc in dcs:
            i = dcs.index(dc)
            ks = sorted(k for k in table if table[k][i] is not None)
            if not ks:
                return None
            if vrr in ks:
                return table[vrr][i]
            lo = max([k for k in ks if k < vrr], default=None)
            hi = min([k for k in ks if k > vrr], default=None)
            if lo is None or hi is None:
                k = lo if hi is None else hi
                return round(table[k][i] * vrr / k, 4)
            return round(table[lo][i] + (table[hi][i] - table[lo][i]) * (vrr - lo) / (hi - lo), 4)
    return None


def fz_tables(doc, first: int, last: int) -> Dict[str, List[Tuple[float, Dict[float, float]]]]:
    """Solid carbide / HSS milling feed tables ("Feed determination", letters A, B, C ...): for each letter, rows
    [(ae mm, {cutter Ø: fz})]. Blocks keyed on ae/Dc instead of ae in mm are skipped."""
    out: Dict[str, List[Tuple[float, Dict[float, float]]]] = {}
    for i in range(first, last):
        ws = words(doc[i])
        heads = [w for w in ws if w.text in ("ae", "a") and w.x0 < 80 and any(v.text.startswith("[mm]") and abs(v.y0 - w.y0) < 3 and v.x0 - w.x1 < 12 for v in ws)]
        for k, h in enumerate(heads):
            letters = [w for w in ws if re.match(r"^[A-Z]$", w.text) and w.x0 < 90 and h.y0 - 60 < w.y0 < h.y0]
            if not letters:
                continue
            letter = max(letters, key=lambda w: w.y0).text
            line = sorted([w for w in ws if abs(w.y0 - h.y0) < 3 and w.x0 > h.x1 + 10], key=lambda w: w.x0)
            dia = []
            for j, w in enumerate(line):
                if w.text == "Ø" and j + 1 < len(line) and num(line[j + 1].text) is not None:
                    dia.append((num(line[j + 1].text), (w.x0 + line[j + 2].x1 if j + 2 < len(line) else line[j + 1].x1) / 2))
            yend = heads[k + 1].y0 - 40 if k + 1 < len(heads) else 800
            rows = []
            for r in sorted([w for w in ws if 40 < w.x0 < 80 and h.y0 + 5 < w.y0 < yend and num(w.text) is not None], key=lambda w: w.y0):
                cells = [w for w in ws if (abs(w.y0 - r.y0) < 3 or (0 < w.y0 - r.y0 < 7 and not any(abs(q.y0 - w.y0) < 3 and 40 < q.x0 < 80 for q in ws)))
                         and w.x0 > 90 and FEED_TOKEN.match(w.text)]
                vals = {}
                for c in cells:
                    d = min(dia, key=lambda d: abs(d[1] - c.xc))
                    if abs(d[1] - c.xc) < 22:
                        vals[d[0]] = num(c.text)
                if vals:
                    rows.append((num(r.text), vals))
            if rows:
                out.setdefault(letter, []).extend(rows)
    return out


def fz_for(tables, letter: str, ae: float, dc: float) -> Optional[float]:
    """fz for a radial depth `ae` (mm) on a cutter of Ø `dc`: the table row with the largest ae not above it."""
    rows = [(a, v[dc]) for a, v in tables.get(letter, []) if dc in v]
    if not rows:
        return None
    below = [r for r in rows if r[0] <= ae * 1.0001]
    return (max(below) if below else min(rows))[1]
