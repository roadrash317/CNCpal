"""Ingersoll Cutting Tools operating guidelines, read from page text without an LLM.

Ingersoll (an IMC company, like ISCAR) prints its hole-making guidelines (Gold-Rush unified catalog:
center drills 45Z, Spot-In FAK / Y, DR solid carbide drills, QuadDrill Q / QA / QF, QuadBore 15S /
15C, gun drills) as tables keyed on a "Material Number": the VDI 3323 groups 1-41, the same numbers as
ISCAR's material groups, so materials link through ISCAR's group list (load_ingersoll.py).

    ISO | Material Number | Cutting Speed (SFM) | Feed (in/rev) ø.118 - ø.185 | ... | [Insert Grade*]

A table has one speed column and a feed column per drill-diameter band, or (gun drills) a speed
column per band and no feed. Two tables can sit side by side (Spot-In FAK and Y). Where an "Insert
Grade" column is printed (QuadBore), a grade label sits in the middle of the rows it covers; each row
takes the nearest label in its ISO block.

Rows: one per material group x diameter band, speeds and feeds as independent ranges, converted to
metric (SFM / 3.28084, in x 25.4). grade = the insert grade where printed, else the tool series
("Q / QA / QF"); tool_family = the table's title.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _cx

BRAND = "Ingersoll"
SFM_TO_M = 1 / 3.28084
ISO_BLOCKS = [("P", 1, 11), ("M", 12, 14), ("K", 15, 20), ("N", 21, 30), ("S", 31, 37), ("H", 38, 41)]
RANGE_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)$")
FEED_RE = re.compile(r"^(\.\d+)[\"”“]?\s*[-–]\s*(\.\d+)[\"”“]?$")
DIA_RE = re.compile(r"[øØE]\s?(\d*\.\d+)")
GRADE_RE = re.compile(r"^IN\s?\d{2,4}[A-Z]?$")


def iso_of(group: int) -> str:
    return next(letter for letter, lo, hi in ISO_BLOCKS if lo <= group <= hi)


def _words_lines(words, tol: float = 3.0):
    lines: List[List] = []
    for w in sorted(words, key=lambda w: ((w[1] + w[3]) / 2, w[0])):
        if lines and abs((lines[-1][0][1] + lines[-1][0][3]) / 2 - (w[1] + w[3]) / 2) < tol:
            lines[-1].append(w)
        else:
            lines.append([w])
    return [sorted(l, key=lambda w: w[0]) for l in lines]


def _diameters(text: str) -> Tuple[Optional[float], Optional[float]]:
    ds = [float(x) for x in DIA_RE.findall(text)]
    if not ds:
        return None, None
    return ds[0], ds[-1]


def family_name(title: str) -> str:
    """'SERIES 45Z - CENTER DRILL' -> 'Ingersoll 45Z - Center Drill'; 'SERIES Q, SERIES QA, SERIES QF' ->
    'Ingersoll Q, QA, QF'. Series codes (letters with digits, or up to 3 letters) keep their case."""
    t = re.sub(r"SERIES\s+", "", title).replace("GUN DRILL", "Gun Drill")
    words = [w if re.search(r"\d", w) else re.sub(r"[A-Z]{4,}", lambda m: m.group().capitalize(), w) for w in t.split()]
    return "Ingersoll " + " ".join(words)


def series_of(title: str) -> str:
    """'SERIES Q, SERIES QA, SERIES QF' -> 'Q / QA / QF'; '15S' -> '15S'; 'SERIES “FAK” DRILL' -> 'FAK'."""
    found = re.findall(r"SERIES\s+[“\"]?([A-Z0-9]+)[”\"]?", title)
    if found:
        return " / ".join(found)
    m = re.match(r"^([0-9]{1,2}[A-Z]|[A-Z]{1,3})\b", title)
    if m and m.group(1) not in ("GUN",):
        return m.group(1)
    return title.title()


def _title(lines, header_y: float, x0: float, x1: float) -> str:
    """The nearest title line above the table's header, within its x range: 'SERIES 45Z - CENTER DRILL'."""
    out: List[str] = []
    for ws in sorted(lines, key=lambda l: -l[0][1]):
        y = ws[0][1]
        if y >= header_y - 4:
            continue
        mine = [w for w in ws if x0 - 40 <= w[0] and w[2] <= x1 + 10 and w[4] != "(CONT.)"]
        text = " ".join(w[4] for w in mine).strip()
        if not text or text.upper() != text or len(text) > 70:
            if out:
                break
            continue
        if out and not text.endswith(","):
            break                     # the line above continues the title only if it ends with a comma
        if re.search(r"SERIES|GUIDELINES|DRILL", text):
            out.insert(0, text)
            if not text.endswith(",") and len(out) > 1:
                break
        elif out:
            break
    title = re.sub(r"\s*OPERATING GUIDELINES-?\s*", " ", " ".join(out)).strip(" -")
    return re.sub(r"\s+", " ", title)


def parse_group_tables(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            words = page.get_text("words")
            anchors = sorted((w for w in words if w[4] == "Number"), key=lambda w: w[0])
            if not anchors or "Material" not in {w[4] for w in words}:
                continue
            where = f"page {page.number + 1}"
            lines = _words_lines(words)
            for k, a in enumerate(anchors):
                x0, x1 = a[0] - 30, (anchors[k + 1][0] - 45 if k + 1 < len(anchors) else page.rect.width)
                num_x = _cx(a)
                # data rows: a group number 1-41 under the "Number" heading
                data = []
                for ws in lines:
                    if ws[0][1] <= a[3]:
                        continue
                    g = next((w for w in ws if abs(_cx(w) - num_x) < 12 and re.fullmatch(r"\d{1,2}", w[4])), None)
                    if g and 1 <= int(g[4]) <= 41:
                        data.append((int(g[4]), (g[1] + g[3]) / 2, [w for w in ws if g[2] < w[0] < x1 - 2]))
                if len(data) < 10:
                    continue
                first_y = min(y for _, y, _ in data)
                # columns: the cell groups of the fullest data row (words closer than 8 pt form one cell)
                def groups(ws):
                    out = []
                    for w in ws:
                        if out and w[0] - out[-1][-1][2] < 8:
                            out[-1].append(w)
                        else:
                            out.append([w])
                    return out
                widest = max((groups(ws) for _, _, ws in data), key=len)
                cols: List[Dict] = [{"x": (g[0][0] + g[-1][2]) / 2, "text": ""} for g in widest]
                if grade_col_x := next((_cx(w) for w in words if w[4] in ("Insert", "Grade*", "Grade")
                                        and a[1] - 14 <= w[1] < first_y), None):
                    if not any(abs(c["x"] - grade_col_x) < 20 for c in cols):
                        cols.append({"x": grade_col_x, "text": ""})
                # headings: the words between the heading lines and the first data row, to the nearest column
                for w in sorted((w for w in words if a[1] - 14 <= w[1] < first_y - 6 and num_x + 15 < _cx(w) < x1),
                                key=lambda w: (round(w[1]), w[0])):
                    c = min(cols, key=lambda c: abs(c["x"] - _cx(w)))
                    if abs(c["x"] - _cx(w)) < 40:
                        c["text"] += " " + w[4]
                for c in cols:
                    t = c["text"]
                    c["kind"] = "speed" if "Speed" in t else "feed" if "Feed" in t else "grade" if "Grade" in t or "Insert" in t else ""
                    c["dia"] = _diameters(t)
                speed_cols = [c for c in cols if c["kind"] == "speed"]
                feed_cols = [c for c in cols if c["kind"] == "feed"]
                grade_col = next((c for c in cols if c["kind"] == "grade"), None)
                if not speed_cols:
                    warnings.append(f"{where}: table at x={num_x:.0f} has no speed column; skipped")
                    continue
                def cell(ws, c):
                    """The words of a row whose nearest column is c."""
                    near = [w for w in ws if min(cols, key=lambda c2: abs(c2["x"] - _cx(w))) is c
                            and abs(c["x"] - _cx(w)) < 40]
                    return " ".join(w[4] for w in near)

                # merged cells (a speed or feed printed once for several groups, QwikTwist drills) can't be
                # told apart from the rows' own borders: a block with some filled and some blank cells in a
                # column is skipped. A wholly blank block is "not recommended" (gun drills in S / H).
                merged = False
                for c in speed_cols + feed_cols:
                    for letter, lo_g, hi_g in ISO_BLOCKS:
                        filled = [bool(cell(ws, c).strip()) for g, _, ws in data if lo_g <= g <= hi_g and g not in (29, 30)]
                        if any(filled) and not all(filled):
                            merged = True
                if merged:
                    warnings.append(f"{where}: table at x={num_x:.0f} has merged cells (one value for several "
                                    "material groups); not read")
                    continue
                title = _title(lines, a[1], x0, x1)
                series = series_of(title)

                labels = []          # (group, grade) where a grade label is printed
                if grade_col:
                    for g, y, ws in data:
                        t = cell(ws, grade_col).replace(" ", "")
                        if re.fullmatch(r"IN\d{2,4}[A-Z]?", t):
                            labels.append((g, t))
                for g, y, ws in data:
                    iso = iso_of(g)
                    grade = series
                    if grade_col:
                        same = [(abs(g2 - g), gr) for g2, gr in labels if iso_of(g2) == iso]
                        if not same:
                            continue
                        grade = min(same)[1]
                    # (speed column, feed column, diameter band) per printed band
                    bands = []
                    if feed_cols:
                        for fc in feed_cols:
                            bands.append((speed_cols[0], fc, fc["dia"]))
                    else:
                        for sc in speed_cols:
                            bands.append((sc, None, sc["dia"]))
                    for sc, fc, (d0, d1) in bands:
                        sm = RANGE_RE.match(cell(ws, sc).replace(" ", "").replace("-", " - ").strip()) or \
                            RANGE_RE.match(cell(ws, sc).strip())
                        if not sm:
                            continue          # blank: not recommended (gun drills in S / H)
                        lo, hi = float(sm.group(1)), float(sm.group(2))
                        f0 = f1 = None
                        if fc:
                            fm = FEED_RE.match(cell(ws, fc).replace(" ", "").replace("-", " - ").replace("–", " - ").strip())
                            if not fm:
                                fm = FEED_RE.match(cell(ws, fc).replace(" ", ""))
                            if not fm:
                                warnings.append(f"{where}: group {g} feed {cell(ws, fc)!r} not read")
                                continue
                            f0, f1 = float(fm.group(1)), float(fm.group(2))
                        rows.append({
                            "brand": BRAND, "grade": grade, "catalog_number": "",
                            "tool_family": family_name(title), "operation": "",
                            "iso_group": iso, "material_code": str(g), "cmc_no": "",
                            "material": f"VDI 3323 group {g}", "hardness_hb": None, "hardness": "",
                            "application": "DRILLING", "feed_type": "fn", "values_paired": False,
                            "dc_min_mm": round(d0 * 25.4, 3) if d0 else None,
                            "dc_max_mm": round(d1 * 25.4, 3) if d1 else None,
                            "fn_min_mm_rev": round(f0 * 25.4, 4) if f0 else None, "fn_mid_mm_rev": None,
                            "fn_max_mm_rev": round(f1 * 25.4, 4) if f1 else None,
                            "vc_at_fn_min_m_min": round(lo * SFM_TO_M, 1), "vc_at_fn_mid_m_min": None,
                            "vc_at_fn_max_m_min": round(hi * SFM_TO_M, 1),
                            "modifiers": {"printed_inch": {"sfm": [lo, hi], "ipr": [f0, f1] if fc else None,
                                                           "diameter_in": [d0, d1]},
                                          "series": series,
                                          "note": "speeds and feeds are independent ranges; start at the midpoint"}
                                         | ({"grade_note": "insert grade printed for a block of material groups"}
                                            if grade_col else {}),
                            "source": source, "page": page.number + 1,
                        })
    return rows, warnings
