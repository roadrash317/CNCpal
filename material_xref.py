"""Material cross-reference: tie every brand's material codes to real materials.

All three catalogs list materials by the German Werkstoffnummer (W.-Nr., e.g. 1.0503 = C45 =
AISI 1045), so it is the common key:

    materials       one row per W.-Nr. with its names in other standards
    material_codes  (brand, scheme, code) -> W.-Nr., e.g. Sandvik MC P1.2.Z.AN, Sandvik CMC 01.2,
                    Kennametal P2, Seco SMG P2

Only page text is read; images are never used.
"""
import re
from typing import Dict, List, Optional, Tuple

import pymupdf

from sandvik_catalog import _lines, MC_RE, _normalize_mc

WNR_RE = re.compile(r"^[0-3]\.\d{4}$")     # 1.xxxx steel, 0.xxxx cast iron, 2.xxxx Ni/Co/Cu, 3.xxxx Al/Ti


def normalize_wnr(raw: str) -> str:
    """'1.0503' -> '1.0503'; 'LW2.4668' or 'LW2 4670' (aerospace) -> '2.4668' / '2.4670';
    '3.7165.1' (Ti-6Al-4V, sub-variant) -> '3.7165'. Anything else -> ''."""
    s = raw.replace("LW", "").replace(" ", "").rstrip("-")
    m = re.match(r"^([0-3])\.?(\d{4})(?:\.\d)?$", s)
    if m:
        return f"{m.group(1)}.{m.group(2)}"
    # a neighbouring column's text can run into the cell ("2.4668 INCONEL alloy"): take the number
    m = re.search(r"(?<![\d.])([0-3])\.(\d{4})(?![\d])", raw)
    return f"{m.group(1)}.{m.group(2)}" if m else ""

# Sandvik "Material cross reference list": header words -> our column names, in page order.
SANDVIK_COLUMNS = [("DIN", "din_en"), ("W.-nr.", "wnr"), ("BS", "bs"), ("EN", "en_uk"), ("SS", "ss"),
                   ("AISI/SAE/ASTM", "aisi_sae_astm"), ("AFNOR", "afnor"), ("UNI", "uni"), ("UNE", "une"),
                   ("JIS", "jis")]


def all_wnrs(raw: str) -> List[str]:
    """Every W.-Nr. in a cell: some list two equivalent numbers ('1.4542 1.4548' = 17-4PH)."""
    first = normalize_wnr(raw)
    found = [f"{a}.{b}" for a, b in re.findall(r"(?<![\d.])([0-3])\.(\d{4})(?![\d])", raw)]
    out = [first] if first else []
    return out + [w for w in found if w not in out]


def _clean(v: str) -> str:
    v = " ".join(v.split())
    return "" if v in ("-", "–", "") else v


def _column_starts(header_ws, names: List[Tuple[str, str]]) -> Optional[List[Tuple[float, str]]]:
    """x where each named column starts, matched in order along the header line."""
    starts, k = [], 0
    for w in header_ws:
        if k < len(names) and w[4] == names[k][0]:
            starts.append((w[0], names[k][1]))
            k += 1
    return starts if k == len(names) else None


def _split_columns(ws, starts: List[Tuple[float, str]], tol: float = 3) -> Dict[str, str]:
    out = {name: [] for _, name in starts}
    for w in ws:
        col = None
        for x, name in starts:
            if w[0] >= x - tol:
                col = name
        if col:
            out[col].append(w[4])
    return {k: _clean(" ".join(v)) for k, v in out.items()}


def parse_sandvik_xref(path: str, source: str) -> Tuple[List[Dict], List[Dict], List[str]]:
    """Returns (materials, material_codes, warnings) from Sandvik's material cross reference list."""
    materials: Dict[str, Dict] = {}
    codes: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            if "Material cross reference list" not in page.get_text():
                continue
            lines = _lines(page)
            hdr = next(((y, ws) for y, ws in lines if "W.-nr." in [w[4] for w in ws]), None)
            if not hdr:
                warnings.append(f"page {page.number + 1}: cross-reference header not found; skipped")
                continue
            starts = _column_starts(hdr[1], SANDVIK_COLUMNS)
            if not starts:
                warnings.append(f"page {page.number + 1}: cross-reference columns not recognised; skipped")
                continue
            mc_x = None
            for y, ws in lines:
                if y <= hdr[0]:
                    continue
                mcw = next((w for w in ws if MC_RE.match(w[4])), None)
                if not mcw:
                    continue
                mc = _normalize_mc(mcw[4])
                cmc = next((w[4] for w in ws if re.fullmatch(r"\d{2}\.\d{1,2}(?:/\d{2}\.\d{1,2})*", w[4]) and w[0] < starts[0][0]), "")
                cols = _split_columns([w for w in ws if w[0] >= starts[0][0] - 3], starts)
                wnrs = [w for w in all_wnrs(cols.get("wnr", "")) if WNR_RE.match(w)]
                if not wnrs:
                    continue        # rows without a W.-Nr. can't be linked across brands
                row_text = " ".join(v for v in cols.values() if v)
                if not cols.get("din_en") and re.search(r"\(.+\)", row_text):
                    # trade-name rows ("FORMAX (Uddeholm Tooling)", "SANMAC 304L (Sandvik Steel)") carry
                    # no standard designation and a doubtful W.-Nr.; don't link them
                    warnings.append(f"page {page.number + 1}: trade-name row '{row_text[:40]}' not linked")
                    continue
                for wnr in wnrs:
                    m = materials.setdefault(wnr, {"wnr": wnr})
                    m.setdefault("wnr_as_printed", cols.get("wnr", ""))
                    for k, v in cols.items():
                        if k != "wnr" and v and not m.get(k):
                            m[k] = v
                    codes.append({"brand": "Sandvik Coromant", "scheme": "MC", "code": mc, "wnr": wnr,
                                  "source": source, "page": page.number + 1})
                    for one in re.split(r"/", cmc) if cmc else []:     # "05.21/15.21" -> both
                        codes.append({"brand": "Sandvik Coromant", "scheme": "CMC", "code": one, "wnr": wnr,
                                      "source": source, "page": page.number + 1})
    return list(materials.values()), codes, warnings


# ---------------------------------------------------------------------------
# Kennametal "Workpiece Materials Overview Listing"
# ---------------------------------------------------------------------------
KMT_COLUMNS = [("AISI**", "aisi"), ("DIN", "din"), ("BTS", "bs"), ("JIS", "jis"), ("UNS", "uns"), ("EN", "en"),
               ("AFNOR", "afnor"), ("UNI", "uni"), ("SIS", "ss"), ("SAE", "sae"), ("ASTM", "astm"),
               ("Number", "wnr"), ("Reference", "trade_name")]
KMT_GROUP_RE = re.compile(r"^[PMKNSH]\d$")


def parse_kennametal_xref(path: str, source: str) -> Tuple[List[Dict], List[Dict], List[Dict], List[str]]:
    """Returns (materials, material_codes, groups, warnings). `groups` describes each Kennametal
    material group (name, tensile-strength and hardness ranges as printed)."""
    materials: Dict[str, Dict] = {}
    codes: List[Dict] = []
    groups: Dict[str, Dict] = {}
    warnings: List[str] = []
    group = ""      # a section can run over several pages without repeating its heading
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "Workpiece Materials" not in text or "Listing" not in text:
                continue
            lines = _lines(page)
            starts, hdr_y = None, None
            for y, ws in lines:
                texts = [w[4] for w in ws]
                # section heading: "P3 Alloy Steels and Tool Steels Content: ... Tensile Strength ... Hardness ..."
                # (some headings carry no ranges: "N1 Wrought Aluminium", "H1 Hardened Materials Hardness (HRC): 44-48";
                # a listing row can also start with an AISI name like "S7", but it always holds a W.-Nr.)
                if len(ws) >= 2 and KMT_GROUP_RE.match(texts[0]) and re.match(r"^\(?[A-Z][A-Za-z,()\-]*$", texts[1]) \
                        and not all_wnrs(" ".join(texts)):
                    group = texts[0]
                    line = " ".join(texts[1:])
                    g = groups.setdefault(group, {"brand": "Kennametal", "scheme": "group", "code": group})
                    if texts[1] == "(continued)":
                        continue
                    g["name"] = re.split(r"\s+(Content:|Tensile|Hardness)", line)[0]
                    m = re.search(r"RM \(MPa\)\*?:\s*([<>\d.\-–]+)", line)
                    g["tensile_mpa"] = m.group(1) if m else g.get("tensile_mpa", "")
                    m = re.search(r"\(HB\):\s*([<>\d.\-–]+)", line)
                    g["hardness_hb"] = m.group(1) if m else g.get("hardness_hb", "")
                    m = re.search(r"\(HRC\):\s*([<>\d.\-–]+)", line)
                    if m:
                        g["hardness_hrc"] = m.group(1)
                    continue
                if "Number" in texts and "AISI**" in texts:
                    starts, hdr_y = _column_starts(ws, KMT_COLUMNS), y
                    if not starts:
                        warnings.append(f"page {page.number + 1}: listing columns not recognised; skipped")
                    continue
                if not starts or not group or y <= hdr_y:
                    continue
                cols = _split_columns(ws, starts)
                for wnr in [w for w in all_wnrs(cols.get("wnr", "")) if WNR_RE.match(w)]:
                    m = materials.setdefault(wnr, {"wnr": wnr})
                    for k, v in cols.items():
                        if k not in ("wnr", "trade_name") and v and not m.get(k):
                            m[k] = v
                    codes.append({"brand": "Kennametal", "scheme": "group", "code": group, "wnr": wnr,
                                  "trade_name": cols.get("trade_name", ""), "source": source, "page": page.number + 1})
    return list(materials.values()), codes, list(groups.values()), warnings


# ---------------------------------------------------------------------------
# Seco "Workpiece materials - Classification" (SMG = Seco Material Group)
# ---------------------------------------------------------------------------
SECO_COLUMNS = [("EN", "en"), ("EN-Nr", "en_nr"), ("W.-Nr", "wnr"), ("DIN", "din"), ("AFNOR", "afnor"),
                ("BS", "bs"), ("UNI", "uni"), ("JIS", "jis"), ("SS", "ss"), ("UNS", "uns")]
SMG_RE = re.compile(r"^[PMKNSHO]\d{1,2}$")


def parse_seco_xref(path: str, source: str) -> Tuple[List[Dict], List[Dict], List[str]]:
    """Each SMG label is printed once, centred beside its block of rows; blocks are separated by
    horizontal rules. A row's SMG is the label inside its block; a block with no label continues the
    previous one (also across pages)."""
    materials: Dict[str, Dict] = {}
    codes: List[Dict] = []
    warnings: List[str] = []
    smg = ""
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "Workpiece materials" not in text or "Classification" not in text or "W.-Nr" not in text:
                continue
            lines = _lines(page)
            hdr = next(((y, ws) for y, ws in lines if "W.-Nr" in [w[4] for w in ws] and "SMG" in [w[4] for w in ws]), None)
            if not hdr:
                continue
            starts = _column_starts(hdr[1], SECO_COLUMNS)
            if not starts:
                warnings.append(f"page {page.number + 1}: classification columns not recognised; skipped")
                continue
            smg_x = next(w[0] for w in hdr[1] if w[4] == "SMG")
            rules = sorted({round(dr["rect"].y0, 1) for dr in page.get_drawings()
                            if dr["rect"].height < 1.5 and dr["rect"].width > 30 and dr["rect"].x0 < smg_x + 20
                            and dr["rect"].y0 > hdr[0] + 4})
            bounds = [hdr[0] + 4] + rules + [page.rect.height - 30]
            labels = [(y, w[4]) for y, ws in lines for w in ws
                      if SMG_RE.match(w[4]) and abs(w[0] - smg_x) < 12 and y > hdr[0]]
            segments = []
            for top, bottom in zip(bounds, bounds[1:]):
                inside = sorted((y, g) for y, g in labels if top < y < bottom)
                if len(inside) <= 1:
                    segments.append((top, bottom, inside[0][1] if inside else None))
                    continue
                # Several labels and no rule between them: each label is centred in its own sub-block,
                # so sub-block k ends at 2*label_k - start_k. Accept only if the last one closes on `bottom`.
                cuts, start = [], top
                for y, g in inside:
                    end = 2 * y - start
                    cuts.append((start, end, g))
                    start = end
                if abs(start - bottom) > 9:
                    warnings.append(f"page {page.number + 1}: block {top:.0f}-{bottom:.0f} has several SMG labels "
                                    f"that don't split evenly; skipped")
                    segments.append((top, bottom, "?"))
                    continue
                cuts[-1] = (cuts[-1][0], bottom, cuts[-1][2])
                segments += cuts
            for top, bottom, label in segments:
                if label == "?":
                    smg = ""          # don't let a skipped block's rows fall to the previous label
                    continue
                if label:
                    smg = label
                if not smg:
                    continue
                for y, ws in lines:
                    if not (top < y < bottom):
                        continue
                    cols = _split_columns([w for w in ws if w[0] >= starts[0][0] - 3], starts)
                    wnrs = [w for w in all_wnrs(cols.get("wnr", "")) if WNR_RE.match(w)] or \
                           [w for w in all_wnrs(cols.get("en_nr", "")) if WNR_RE.match(w)]
                    for wnr in wnrs:
                        m = materials.setdefault(wnr, {"wnr": wnr})
                        for k, v in cols.items():
                            if k not in ("wnr", "en_nr") and v and not m.get(k):
                                m[k] = v
                        codes.append({"brand": "Seco Tools", "scheme": "SMG", "code": smg, "wnr": wnr,
                                      "source": source, "page": page.number + 1})
    return list(materials.values()), codes, warnings
