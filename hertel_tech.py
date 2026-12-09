"""Read the Hertel (MSC Industrial) technical-information tables, without an LLM.

Sources (all MSC sell sheets / catalog sections, inch units):

* "hertel_tech_info taps.pdf": "Suggested Feed & Speeds for High Speed Steel Taps": SFM per material
  for four thread-pitch bands (3 - 7-1/2, 8 - 15, 16 - 24, 25+ threads per inch). Text table.
* "MSC044_Hertel_..._Solid-milling.pdf": "Solid Carbide End Mills Speed & Feed Recommendations" and
  "High Helix End Mills": SFM range and feed per tooth for three diameter bands. The page is a scanned
  image with no text layer, so its 21 rows are transcribed below (END_MILLS) and checked by eye
  against a 220 dpi render.
* "Hertel Indexable Drills.pdf": "HID Suggested Speeds and Feeds": SFM and IPR for the HID 2xD / 3xD /
  4xD drills (insert grade HP130D, GP chipbreaker), two diameter bands. Text table.
* "Hertel Modular Drills.pdf": "Modular Drills (HMD) Speed and Feed Recommendations (Inch)": the
  VDI 3323 material table with tensile strength, HB / HRC, SFM and IPR for five diameter bands; the
  insert grades HC125MD (TiAlN) and HC225MD (TiCN) are ticked per ISO group. Ruled table.
* "HertelNotch and Turning Inserts.pdf": "HertelNotch Speeds and Feeds SFM" (grades HC120 / HC215 /
  HC225 / HC335, feed with and without chip breaker) and "Hertel Carbide Turning Grade Recommended
  SFM" (HC115T ... HC315T). Ruled tables with merged cells.

The ruled tables draw every cell, merged or not, as a filled rectangle, so a value belongs to the
rows its rectangle spans (_Grid). All rows are speeds and feeds as independent ranges
(values_paired false), converted to metric (sfm / 3.28084, in x 25.4); the printed inch values are
kept in modifiers.printed_inch. Hertel prints no material codes, so the material description
("Non-Alloyed Steel, Annealed") is the material code, spelled as in the drill sheet
(hertel_catalog.py) where the class is the same; map_hertel_materials.py links them to materials.
"""
import re
from fractions import Fraction
from typing import Dict, List, Optional, Tuple

import pymupdf

from cncpal_common import CUTTING_DATA_DEFAULTS, CUTTING_DATA_KEY
from hertel_catalog import BRAND

SFM = 3.28084
ISO = set("PMKNSH")
NUM = r"(\d*\.?\d+)"
RANGE_RE = re.compile(rf"^{NUM}\s*[-–]\s*{NUM}$")


def _num(t: str) -> float:
    return float(t.replace(",", ""))


def _range(t: str) -> Optional[Tuple[float, float]]:
    """'300-650', '.004-.010', '600 – 1,200', '.0020' -> (lo, hi); None if not a value."""
    t = t.replace(",", "").strip()
    m = RANGE_RE.match(t)
    if m:
        return _num(m.group(1)), _num(m.group(2))
    if re.fullmatch(NUM, t):
        return (_num(t),) * 2
    return None


def _inch(t: str) -> float:
    """'31/64', '1-3/32', '1' -> inches."""
    t = t.strip().strip('"”')
    if "-" in t and "/" in t:
        whole, frac = t.split("-", 1)
        return int(whole) + float(Fraction(frac))
    return float(Fraction(t))


# Class and treatment names normalised to the drill sheet's spelling (hertel_catalog.py), so the
# same material class gets the same material_code in every Hertel table.
CLASS_NAMES = {"Low Alloyed Steel": "Low-Alloyed Steel", "High Alloyed Steel": "High-Alloyed Steel",
               "Corrosion Resistant Steel": "Corrosion-Resistant Steel", "Stainless Steels": "Stainless Steel",
               "Copper and Copper Alloys (Bronze, Brass)": "Copper & Copper Alloys (Bronze, Brass)",
               "Non-Metallic Materials": "Nonmetallic Materials", "Heat Resistant Alloys": "Heat-Resistant Alloys"}
TREATMENTS = {"Lead Free Copper": "Lead-Free Copper"}


def _code(cls: str, treatment: str) -> str:
    cls = CLASS_NAMES.get(cls, cls)
    treatment = re.sub(r"\s*/\s*", "/", TREATMENTS.get(treatment, treatment))
    return f"{cls}, {treatment}" if treatment else cls


def _row(*, grade: str, family: str, application: str, iso: str, code: str, hardness: str,
         sfm: Tuple[float, float], feed: Optional[Tuple[float, float]], feed_type: str,
         dc_in: Tuple[Optional[float], Optional[float]], page: int, source: str, modifiers: Dict,
         operation: str = "", catalog_number: str = "") -> Dict:
    hb = re.fullmatch(r"(\d+) HB", hardness)
    d0, d1 = dc_in
    f0, f1 = feed if feed else (None, None)
    printed = {"sfm": list(sfm)} | ({"ipr" if feed_type == "fn" else "ipt": [f0, f1]} if feed else {}) \
        | ({"diameter_in": [d0, d1]} if d0 is not None or d1 is not None else {})
    return {
        "brand": BRAND, "grade": grade, "catalog_number": catalog_number, "tool_family": family,
        "operation": operation, "iso_group": iso, "material_code": code, "cmc_no": "", "material": code,
        "hardness_hb": float(hb.group(1)) if hb else None, "hardness": hardness, "kc1_n_mm2": None,
        "application": application, "feed_type": feed_type, "values_paired": False,
        "dc_min_mm": round(d0 * 25.4, 3) if d0 is not None else None,
        "dc_max_mm": round(d1 * 25.4, 3) if d1 is not None else None,
        "fn_min_mm_rev": round(f0 * 25.4, 4) if f0 else None, "fn_mid_mm_rev": None,
        "fn_max_mm_rev": round(f1 * 25.4, 4) if f1 else None,
        "vc_at_fn_min_m_min": round(sfm[0] / SFM, 1), "vc_at_fn_mid_m_min": None,
        "vc_at_fn_max_m_min": round(sfm[1] / SFM, 1),
        "modifiers": {"printed_inch": printed,
                      "note": "conservative start values; speeds and feeds are independent ranges"} | modifiers,
        "source": source, "page": page,
    }


def _hardness(t: str) -> str:
    t = t.strip()
    if not t or t in ("––", "--"):
        return ""
    m = re.fullmatch(r"(\d+(?:\s*[-–]\s*\d+)?)\s*(HRC)?", t)
    if not m:
        return t
    v = re.sub(r"\s*[-–]\s*", "-", m.group(1))
    return f"{v} HRC" if m.group(2) else f"{v} HB"


class _Grid:
    """The filled cell rectangles of a ruled table between y0 and y1, and the words in them."""

    def __init__(self, page: pymupdf.Page, y0: float, y1: float):
        self.rects = [it[1] for d in page.get_drawings() if d.get("fill") for it in d["items"]
                      if it[0] == "re" and it[1].width > 2 and it[1].height > 4
                      and it[1].y0 >= y0 - 1 and it[1].y1 <= y1 + 1]
        self.words = page.get_text("words")
        self.y0, self.y1 = y0, y1

    def _gaps(self, x: float) -> List[pymupdf.Rect]:
        """Unfilled (white) cells of the column through x: the gaps between its drawn cells."""
        col = sorted((r for r in self.rects if r.x0 <= x <= r.x1), key=lambda r: r.y0)
        out, y = [], self.y0
        for r in col:
            if r.y0 - y > 4:
                out.append(pymupdf.Rect(r.x0, y, r.x1, r.y0))
            y = max(y, r.y1)
        if col and self.y1 - y > 4:
            out.append(pymupdf.Rect(col[-1].x0, y, col[-1].x1, self.y1))
        return out

    def at(self, x: float, y: float) -> Optional[pymupdf.Rect]:
        hits = [r for r in self.rects + self._gaps(x) if r.x0 <= x <= r.x1 and r.y0 <= y <= r.y1]
        return min(hits, key=lambda r: r.width * r.height) if hits else None

    def lines(self, r: Optional[pymupdf.Rect]) -> List[str]:
        if r is None:
            return []
        ws = sorted((w for w in self.words if r.x0 <= (w[0] + w[2]) / 2 <= r.x1 and r.y0 <= (w[1] + w[3]) / 2 <= r.y1),
                    key=lambda w: ((w[1] + w[3]) / 2, w[0]))
        out: List[List] = []
        for w in ws:
            if out and abs((out[-1][0][1] + out[-1][0][3]) / 2 - (w[1] + w[3]) / 2) < 3:
                out[-1].append(w)
            else:
                out.append([w])
        return [" ".join(w[4] for w in sorted(line, key=lambda w: w[0])) for line in out]

    def text(self, x: float, y: float) -> str:
        return " ".join(self.lines(self.at(x, y)))

    def column(self, x: float) -> List[pymupdf.Rect]:
        """The cells a column's centre line crosses, top to bottom (the smallest at each place)."""
        cells = sorted({(r.y0, r.y1): r for r in self.rects + self._gaps(x) if r.x0 <= x <= r.x1}.values(),
                       key=lambda r: r.y0)
        return [r for r in cells if not any(o is not r and r.contains(o) for o in cells)]


def _word(page: pymupdf.Page, text: str, after_y: float = 0) -> Tuple[float, float, float, float]:
    w = next(w for w in page.get_text("words") if w[4] == text and w[1] > after_y)
    return w[0], w[1], w[2], w[3]


def _cx(w) -> float:
    return (w[0] + w[2]) / 2


# --- HertelNotch and turning inserts ---------------------------------------------------------

def parse_notch(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """HERTELNOTCH SPEEDS AND FEEDS SFM: grades HC120 ... HC335, feed with / without chip breaker."""
    where = f"page {page.number + 1}"
    grades = ["HC120", "HC215", "HC225", "HC335"]
    hdr = {g: _word(page, g) for g in grades}
    coat_y = hdr["HC120"][1] - 12
    coatings = {g: next(w[4] for w in page.get_text("words") if abs(w[1] - coat_y) < 6 and abs(_cx(w) - _cx(hdr[g])) < 20)
                for g in grades}
    coatings = {g: c.replace("TiAIN", "TiAlN") for g, c in coatings.items()}
    wo, wi = _word(page, "w/o"), _word(page, "w/", hdr["HC120"][1] - 10)
    treat_x = _cx(_word(page, "Treatment")) + 10
    iso_x, cls_x = _cx(_word(page, "Group")), _cx(_word(page, "Material", hdr["HC120"][1] - 10)) + 20
    hb_x = _cx(_word(page, "Hardness"))
    body_y0 = max(w[3] for w in page.get_text("words") if w[4] == "Breaker") + 2
    g = _Grid(page, body_y0, page.rect.y1 - 60)
    rows, warnings = [], []
    for cell in g.column(treat_x):
        y = (cell.y0 + cell.y1) / 2
        treatment, hb = " ".join(g.lines(cell)), g.text(hb_x, y)
        if not treatment and not hb:
            continue                      # an empty spacer row (heat-resistant alloys)
        iso, cls = g.text(iso_x, y), g.text(cls_x, y)
        if iso not in ISO or not cls:
            warnings.append(f"{where}: row '{treatment}' at y={y:.0f}: ISO group '{iso}', class '{cls}'; skipped")
            continue
        code, hardness = _code(cls, treatment), _hardness(hb)
        feeds = {"without chip breaker": _range(g.text(_cx(wo), y)), "with chip breaker": _range(g.text(_cx(wi), y))}
        for grade in grades:
            sfm = _range(g.text(_cx(hdr[grade]), y))
            if sfm is None:
                continue                  # blank: grade not recommended for this material
            for variant, feed in feeds.items():
                if feed is None:
                    continue
                rows.append(_row(grade=grade, family=f"HertelNotch inserts, {variant}",
                                 application="PARTING AND GROOVING", iso=iso, code=code, hardness=hardness,
                                 sfm=sfm, feed=feed, feed_type="fn", dc_in=(None, None),
                                 page=page.number + 1, source=source,
                                 modifiers={"coating": coatings[grade],
                                            "grade_note": "HertelNotch (top-notch) grooving, threading and profiling inserts"}))
    return rows, warnings


def parse_turning(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """HERTEL CARBIDE TURNING GRADE RECOMMENDED SFM: grades HC115T ... HC315T, speeds only."""
    where = f"page {page.number + 1}"
    title = _word(page, "TURNING")
    words = page.get_text("words")
    grades = [w for w in words if re.fullmatch(r"H[CP]\d{3,4}T", w[4]) and abs(w[1] - title[1]) < 40]
    end_y = next(w[1] for w in words if w[4] == "Chipbreakers" and w[1] > title[1])
    hb = next(w for w in words if w[4] == "HB" and abs(w[1] - title[1]) < 40)
    group = next(w for w in words if w[4] == "Group" and abs(w[1] - title[1]) < 40)
    treat_x = _cx(next(w for w in words if w[4] == "Treatment" and abs(w[1] - title[1]) < 40)) + 10
    g = _Grid(page, hb[3] + 2, end_y - 10)
    rows, warnings = [], []
    for cell in g.column(treat_x):
        y = (cell.y0 + cell.y1) / 2
        treatment = " ".join(g.lines(cell))
        iso, cls = g.text(_cx(group), y), g.text(_cx(group) + 50, y)
        if not treatment or iso not in ISO:
            continue
        code, hardness = _code(cls, treatment), _hardness(g.text(_cx(hb), y))
        for gw in grades:
            sfm = _range(g.text(_cx(gw), y))
            if sfm is None:
                continue
            rows.append(_row(grade=gw[4], family="Hertel carbide turning inserts", application="GENERAL TURNING",
                             iso=iso, code=code, hardness=hardness, sfm=sfm, feed=None, feed_type="fn",
                             dc_in=(None, None), page=page.number + 1, source=source,
                             modifiers={"feed_note": "the catalog gives speeds only"}))
    if not rows:
        warnings.append(f"{where}: no turning rows read")
    return rows, warnings


# --- HMD modular drills ----------------------------------------------------------------------

HMD_COATING = {"HC125MD": "TiAlN", "HC225MD": "TiCN"}


def parse_hmd(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    """Modular Drills (HMD) Speed and Feed Recommendations (Inch)."""
    where = f"page {page.number + 1}"
    words = page.get_text("words")
    vc = next(w for w in words if w[4] == "(SFM)" and any(v[4] == "Vc" and abs(v[1] - w[1]) < 3 for v in words))
    hb, hrc, mpa = _word(page, "HB"), _word(page, "HRc"), _word(page, "MPa")
    grades = {w[4]: _cx(w) for w in words if w[4] in HMD_COATING}
    iso_x = min(w[0] for w in words if w[4] in "PMKN" and w[1] > vc[3]) + 4
    cls_x = _cx(_word(page, "Material")) - 50
    ex_x = _cx(_word(page, "Material")) + 50
    # diameter bands: '31/64 - 37/64' ... '1-3/32 - 1-1/4' on the header line
    band_ws = sorted((w for w in words if abs(w[1] - vc[1]) < 4 and w[0] > vc[2]), key=lambda w: w[0])
    bands, i = [], 0
    while i + 2 < len(band_ws) + 0:
        if band_ws[i + 1][4] == "-":
            bands.append(((band_ws[i][0] + band_ws[i + 2][2]) / 2, (_inch(band_ws[i][4]), _inch(band_ws[i + 2][4]))))
            i += 3
        else:
            i += 1
    if len(bands) != 5:
        return [], [f"{where}: {len(bands)} diameter bands, expected 5"]
    g = _Grid(page, vc[3] + 2, page.rect.y1 - 40)
    # grade ticks (an unmapped check-mark glyph) stand in the middle of each ISO group's block
    ticks = {}
    for w in words:
        if w[4] in ("?", "✓", "✔") and w[1] > vc[3]:
            gname = min(grades, key=lambda k: abs(grades[k] - _cx(w)))
            iso = g.text(iso_x, (w[1] + w[3]) / 2)
            if abs(grades[gname] - _cx(w)) < 15 and iso in ISO:
                ticks.setdefault(iso, set()).add(gname)
    rows, warnings = [], []
    cells = [c for c in g.column(_cx(vc)) if g.lines(c)]
    by_class: Dict[Tuple[float, float], List] = {}
    for cell in cells:
        y = (cell.y0 + cell.y1) / 2
        cc = g.at(cls_x, y)
        by_class.setdefault((cc.y0, cc.y1) if cc else (y, y), []).append(cell)
    for cell in cells:
        y = (cell.y0 + cell.y1) / 2
        iso, cls = g.text(iso_x, y), g.text(cls_x, y)
        sfm = _range(" ".join(g.lines(cell)))
        if not iso or sfm is None:
            warnings.append(f"{where}: row at y={y:.0f}: ISO '{iso}', speed '{' '.join(g.lines(cell))}'; skipped")
            continue
        cc = g.at(cls_x, y)
        siblings = by_class[(cc.y0, cc.y1) if cc else (y, y)]
        sub = g.lines(g.at(ex_x, y))
        # non-steel classes name one sub-class per row ('Ferritic', 'Pearlitic'); steels list examples
        examples = ""
        sib_labels = [" ".join(g.lines(g.at(ex_x, (c.y0 + c.y1) / 2))) for c in siblings]
        if len(sub) == 2 and sub[0].endswith(" and"):
            label = f"{sub[0]} {sub[1].lower()}"      # 'Austenitic and / Austenitic/ferritic': one heading
        elif len(sib_labels) == 2 and sib_labels[0].endswith(" and"):
            label = f"{sib_labels[0]} {sib_labels[1].lower()}"    # the same heading, a line per row
        elif iso != "P" and len(sub) == len(siblings):
            label = sub[siblings.index(cell)]
        elif iso != "P" and len(sub) == 1 and len(siblings) > 1 and g.at(ex_x, y) and g.at(ex_x, y).height < cell.height * 1.5:
            label = sub[0]                # a sub-class in its own row cell ('Austenitic and')
        else:
            label, examples = "", " ".join(sub)
        label = re.sub(r"^[)^]", "≤", label)       # '≤' extracts as ')' or '^'
        cls = ""
        for line in g.lines(cc):                 # 'Low-alloyed steels,' / 'Cast steels (<5%)' / 'Carbon steels'
            cls = f"{cls}{'' if not cls else ' ' if cls.endswith(',') or line.startswith('(') else ', '}{line}"
        code = f"Modular drill class: {cls}" + (f", {label}" if label else "")
        hb_t, hrc_t, mpa_t = g.text(_cx(hb), y), g.text(_cx(hrc), y), g.text(_cx(mpa), y)
        mpa_t = re.sub(r"^-", "≤", mpa_t)       # '-500': up to 500 MPa
        hardness = _hardness(hb_t)
        mods = {"tensile_mpa": mpa_t, "hrc": hrc_t} | ({"examples": examples} if examples else {})
        for grade in sorted(ticks.get(iso, ())):
            for bx, (d0, d1) in bands:
                feed = _range(g.text(bx, y))
                if feed is None:
                    continue
                rows.append(_row(grade=grade, family="Hertel modular drills (HMD)", application="DRILLING",
                                 iso=iso, code=code, hardness=hardness, sfm=sfm, feed=feed, feed_type="fn",
                                 dc_in=(d0, d1), page=page.number + 1, source=source,
                                 operation=f"{mpa_t} MPa" if mpa_t else "",
                                 modifiers=mods | {"coating": HMD_COATING[grade]}))
    return rows, warnings


# --- HID indexable drills (text) -------------------------------------------------------------

HID_ISO = {"Steel": "P", "Stainless Steel": "M", "Exotic Material": "S"}


def parse_hid(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    text = page.get_text()
    lines = [re.sub(r"\s+", " ", ln) for ln in page.get_text("text", sort=True).splitlines()]
    rows, warnings = [], []
    hdr = next((ln for ln in lines if "2XD HID Drill" in ln), None)
    if hdr is None:
        return [], [f"page {page.number + 1}: HID header not found"]
    lengths = re.findall(r"(\d)XD HID Drill", hdr)
    band_line = next(ln for ln in lines if ln.count('"') >= 6)
    bands = [(_num(a), _num(b)) for a, b in re.findall(r'(\d*\.\d+)"\s*[–-]\s*(\d*\.\d+)"', band_line)]
    if len(bands) != 2 * len(lengths):
        return [], [f"page {page.number + 1}: {len(bands)} diameter bands for {len(lengths)} drill lengths"]
    for ln in lines:
        m = re.match(r"^\s*(Steel|Stainless Steel|Exotic Material) (\w+) (HP\w+) (\d+)[–-](\d+) (.*)$", ln)
        if not m:
            continue
        material, chipbreaker, grade = m.group(1), m.group(2), m.group(3)
        sfm = (_num(m.group(4)), _num(m.group(5)))
        feeds = [_range(t) for t in m.group(6).split()]
        if len(feeds) != len(bands) or None in feeds:
            warnings.append(f"page {page.number + 1}: {material}: {len(feeds)} feeds for {len(bands)} columns; skipped")
            continue
        for k, ((d0, d1), feed) in enumerate(zip(bands, feeds)):
            ld = lengths[k // 2]
            rows.append(_row(grade=grade, family=f"Hertel HID indexable drills {ld}xD", application="DRILLING",
                             iso=HID_ISO[material], code=material, hardness="", sfm=sfm, feed=feed,
                             feed_type="fn", dc_in=(d0, d1), page=page.number + 1, source=source,
                             catalog_number=chipbreaker,
                             modifiers={"chipbreaker": chipbreaker,
                                        "coating": "AlCrN / TiAlN" if "AlCrN" in text else ""}))
    return rows, warnings


# --- HSS taps (text) -------------------------------------------------------------------------

TPI_BANDS = ["3-7 1/2 TPI", "8-15 TPI", "16-24 TPI", "25+ TPI"]
# Hertel's tap list predates ISO groups; each line's ISO group by its material and hardness
TAP_ISO = {"Aluminum": "N", "Aluminum Bronze": "N", "Bakelite": "N", "Brass": "N", "Bronze, Common": "N",
           "Bronze, Phosphor, 1/2 hard": "N", "Bronze, Phosphor, soft": "N", "Cast Iron, soft": "K",
           "Cast Iron, medium soft": "K", "Cast Iron, hard": "K", "Cast Iron, chilled": "H", "Cast Steel": "P",
           "Celluloid": "N", "Copper": "N", "Drop Forgings (steel)": "P", "Duralumin": "N", "Everdur": "N",
           "Machinery Steel": "P", "Magnet Steel, soft": "P", "Magnet Steel, hard": "H",
           "Manganese Steel, 7-13%": "P", "Manganese Copper, 30%Mn.": "N", "Malleable Iron": "K",
           "Mild Steel, .20-.30C": "P", "Molybdenum Steel": "P", "Monel Metal": "S", "Nickel, Pure": "S",
           "Nickel Steel, 3 1/2%": "P", "Rubber, hard": "N", "Screw Stock, C.R.": "P", "Spring Steel": "H",
           "Stainless Steel": "M", "Stainless Steel, C.R.": "M", "Steel, .40 to .50C": "P",
           "Tool, S.A.E., and Forging Steel": "P", "Zinc Alloy": "N"}


def parse_taps(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    rows, warnings = [], []
    words = page.get_text("words")
    # one line per material: name words left of the Brinell column, then hardness and four SFM values
    brinell = next(w for w in words if w[4] == "Brinell")
    lines: Dict[float, List] = {}
    for w in words:
        if w[1] <= brinell[1] + 3:            # the header line
            continue
        key = next((k for k in lines if abs(k - w[1]) < 3), w[1])
        lines.setdefault(key, []).append(w)
    for y, ws in sorted(lines.items()):
        text = " ".join(w[4] for w in sorted(ws, key=lambda w: w[0]))
        text = text.replace("31⁄2", "3 1/2").replace("1⁄2", "1/2").replace("––", "--")
        # material, Brinell ('99 – 101', '126' or '--'), then the four SFM values
        m = re.match(r"^(.*?)\s+(\d+\s*–\s*\d+|\d+|--)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)$", text)
        if not m or text.startswith("•"):
            continue
        name = re.sub(r"\s*–\s*", "-", m.group(1))
        hard, vals = m.group(2).replace("–", "-").replace(" ", ""), list(m.groups()[2:])
        if name not in TAP_ISO:
            warnings.append(f"page {page.number + 1}: tap material '{name}' has no ISO group; skipped")
            continue
        if all(v == "--" for v in vals):
            continue                       # manganese copper: no values printed
        hardness = _hardness(hard) if hard != "--" else ""
        for band, v in zip(TPI_BANDS, vals):
            if not v.isdigit():
                warnings.append(f"page {page.number + 1}: {name} {band}: '{v}' is not a speed; skipped")
                continue
            rows.append(_row(grade="HSS", family="Hertel HSS taps", application="TAPPING", iso=TAP_ISO[name],
                             code=f"Tap list: {name}", hardness=hardness, sfm=(float(v), float(v)), feed=None,
                             feed_type="fn", dc_in=(None, None), page=page.number + 1, source=source,
                             operation=band,
                             modifiers={"feed_note": "feed = thread pitch",
                                        "speed_note": "spiral point taps 15-20% faster; thread forming taps "
                                                      "double the SFM; TiN +10-25%, TiCN +25-50%, TiAlN +50-75%"}))
    return rows, warnings


# --- Solid carbide end mills (transcribed; the page is a scanned image) ------------------------

# (table, material, ISO group, SFM, fz up to 1/4", up to 1/2", up to 1") as printed, inches
END_MILLS = [
    ("standard", "Aluminum/Aluminum Alloys", "N", "600-1200", ".0002-.0020", ".0020-.0040", ".0040-.0080"),
    ("standard", "Brass/Bronze", "N", "200-350", ".0005-.0020", ".0020-.0030", ".0030-.0050"),
    ("standard", "Copper/Copper Alloys", "N", "350-900", ".0005-.0020", ".0020", ".0020-.0060"),
    ("standard", "Iron-Cast, soft", "K", "200-500", ".0005-.0020", ".0020-.0030", ".0030-.0080"),
    ("standard", "Iron-Cast, hard", "K", "80-350", ".0003-.0008", ".0008-.0020", ".0020-.0040"),
    ("standard", "Iron-Ductile", "K", "80-400", ".0002-.0010", ".0010-.0020", ".0020-.0060"),
    ("standard", "Iron-Malleable", "K", "200-600", ".0002-.0010", ".0010-.0030", ".0030-.0070"),
    ("standard", "Magnesium/Magnesium Alloys", "N", "800-1400", ".0005-.0020", ".0020-.0040", ".0040-.0100"),
    ("standard", "Monel/High Nickel Steel", "S", "150-300", ".0002-.0010", ".0010-.0020", ".0020-.0040"),
    ("standard", "Plastics", "N", "600-1200", ".0006-.0030", ".0030-.0060", ".0060-.0150"),
    ("standard", "Plastic-Glass Filled", "N", "300-800", ".0006-.0030", ".0030-.0040", ".0040-.0120"),
    ("standard", "Refractory Alloys", "S", "80-400", ".0002-.0010", ".0010", ".0010-.0020"),
    ("standard", "Steel-Low Carbon", "P", "200-500", ".0002-.0010", ".0010-.0030", ".0030-.0070"),
    ("standard", "Steel-Medium Carbon", "P", "100-250", ".0004-.0015", ".0015-.0020", ".0020-.0050"),
    ("standard", "Steel-Hardened", "H", "25-120", ".0002-.0005", ".0005-.0010", ".0010-.0030"),
    ("standard", "Steel-Mold", "P", "200-350", ".0002-.0010", ".0010-.0020", ".0020-.0060"),
    ("standard", "Steel-Tool", "P", "100-300", ".0002-.0010", ".0010-.0020", ".0020-.0060"),
    ("high helix", "Stainless Steel, soft", "M", "400-500", ".0005-.0010", ".0010-.0020", ".0020-.0050"),
    ("high helix", "Stainless Steel, hard", "M", "300-450", ".0005-.0010", ".0010-.0020", ".0020-.0050"),
    ("high helix", "Titanium", "S", "100-200", ".0002-.0005", ".0005-.0010", ".0010-.0040"),
    ("high helix", "Nickel Based High-Temperature Alloys", "S", "50-100", ".0002-.0008", ".0008-.0010", ".0010-.0020"),
]
EM_BANDS = [(None, 0.25), (0.25, 0.5), (0.5, 1.0)]


def parse_end_mills(page: pymupdf.Page, source: str) -> Tuple[List[Dict], List[str]]:
    if page.get_text().strip() and "Solid Carbide End Mills" not in page.get_text():
        return [], [f"page {page.number + 1}: not the end mill sheet"]
    rows = []
    for table, material, iso, sfm_t, *feeds in END_MILLS:
        family = "Hertel solid carbide end mills" if table == "standard" else "Hertel high helix end mills"
        for (d0, d1), ft in zip(EM_BANDS, feeds):
            rows.append(_row(grade="Solid carbide", family=family, application="MILLING", iso=iso,
                             code=f"End mill list: {material}", hardness="", sfm=_range(sfm_t), feed=_range(ft),
                             feed_type="fz", dc_in=(d0, d1), page=page.number + 1, source=source,
                             modifiers={"transcribed": "scanned page, values transcribed by hand",
                                        "speed_note": "TiN +10-25%, TiCN +25-50%, TiAlN +50-75%; light radial "
                                                      "cuts the higher speeds, slotting 20% below the lowest; "
                                                      "axial depth up to 1.5 x D; long / extra-long: feed -50%"}))
    return rows, []


# --- dispatcher ------------------------------------------------------------------------------

def parse_hertel_tech(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            t = page.get_text()
            found = []
            if "HERTELNOTCH SPEEDS AND FEEDS" in t:
                found.append(parse_notch)
            if "TURNING GRADE RECOMMENDED SFM" in t:
                found.append(parse_turning)
            if "HC125MD" in t and "Tensile" in t:
                # the table is a two-page spread drawn on both pages; this (left) page's crop box
                # shows only its left half, so read the whole media box
                page.set_cropbox(page.mediabox)
                found.append(parse_hmd)
            if "HID SUGGESTED SPEEDS AND FEEDS" in t:
                found.append(parse_hid)
            if "Suggested Feed & Speeds for High Speed Steel Taps" in t:
                found.append(parse_taps)
            if "Solid Carbide End Mills Speed & Feed" in t:
                found.append(parse_end_mills)
            for fn in found:
                r, w = fn(page, source)
                rows += r
                warnings += w
    # one row per key; a value printed twice must agree
    seen, out = {}, []
    for r in rows:
        k = tuple((CUTTING_DATA_DEFAULTS | r).get(c) for c in CUTTING_DATA_KEY)
        v = (r["fn_min_mm_rev"], r["fn_max_mm_rev"], r["vc_at_fn_min_m_min"], r["vc_at_fn_max_m_min"])
        if k in seen:
            if seen[k] != v:
                warnings.append(f"p{r['page']} {r['material_code']} {r['hardness']} {r['grade']}: "
                                f"printed twice with different values")
            continue
        seen[k] = v
        out.append(r)
    return out, warnings
