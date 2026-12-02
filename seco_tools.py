"""Seco Tools solid tools, reamer heads, blades and drill inserts -> the inserts table.

Products come from the Holemaking and Threading catalogs' product tables (seco_products.py) and are
matched to the cutting data already loaded (load_seco.py --holemaking / --threading):

* drills (Universal & Feedmax, Crownloc and Crownloc Plus bodies, X-Tip bodies): the cutting data uses
  the drill series as the grade (SD203A, SD205A-MS, SD2016A-SD2030A, SD410X) and names the series in
  catalog_number; a drill matches the series its code starts with (the -MS / -M / -C1 variants by
  their suffix). One row per drill, with its diameter (DC, or the range in the code: SD103-10.00/10.49).
* reamer heads and Bifix blades: the page marks each grade ■ stock / □ non-stock standard (blades:
  the order number under the grade); every marked grade is a row. The cutting data's catalog_number
  names the reamer family and geometry (PM Plus... -EB45, Nanojet -EB845, Pxx-EN1/EN2-06), matched
  from the page section and the code's geometry.
* Perfomax inserts: the order number under each grade (T250D, DP2000, DP2501); linked to the drill
  bodies the page title lists (SD522, SD523 ...).
* taps and thread mills: the cutting data's grade is the tap type (T30-R40UC, T35-PSB-H, MTH-S011),
  read from the code (T30-R40U02C05-12X1.25-63R -> T30-R40UC, MTH-M10X1.00ISO6HX-BC-S011 -> MTH-S011).

tool_families holds the cutting data's catalog_number and tool_family, which the insert_cutting_data
view matches (migration 20261209000000).
"""
import re
from typing import Dict, Iterable, List, Optional, Set, Tuple

BRAND = "Seco Tools"
DRILL_SUFFIXES = ("MS", "M", "C1", "T", "N")


def _range_pattern(series: str) -> Optional[re.Pattern]:
    """'SD2016A-SD2030A' / 'SD2040-2060A' -> a pattern for SD2016A ... SD2030A; 'SD410X' -> SD410\\d."""
    m = re.fullmatch(r"SD(\d+)([A-Z]?)-(?:SD)?(\d+)([A-Z]?)", series)
    if m:
        lo, hi, suf = int(m.group(1)), int(m.group(3)), m.group(2) or m.group(4)
        nums = "|".join(str(n) for n in range(lo, hi + 1))
        return re.compile(rf"SD(?:{nums}){suf}")
    if series.endswith("X"):
        return re.compile(re.escape(series[:-1]) + r"\d")
    return None


def drill_name(code: str) -> str:
    """'SD203A-1150-033-12R1-MS' -> 'SD203A-MS'; 'SD205A-0840-049-10R1-P' -> 'SD205A'."""
    parts = code.split("-")
    if parts[-1] in DRILL_SUFFIXES:
        return f"{parts[0]}-{parts[-1]}"
    return parts[0]


def tap_grade(code: str) -> Optional[str]:
    """Tap / thread mill code -> the tap type the cutting data uses as grade."""
    if code.startswith("R335.14-"):
        return "R335.14"
    m = re.match(r"^(D?TM)-.*?(?:-(H|900|MINI))?$", code)
    if m and code.startswith(("TM-", "DTM-")):
        return m.group(1) + (f"-{m.group(2)}" if m.group(2) else "")
    m = re.match(r"^(MT[HPS])-.*-([A-Z]\d{3})(-A)?$", code)
    if m:
        return f"{m.group(1)}-{m.group(2)}{m.group(3) or ''}"
    m = re.match(r"^(T3\d[AB]?)-((?:R\d\d)?)([A-Z]+?)(\d\d)([A-Z])(\d\d)-", code)
    if m:
        series, helix, kind, _, flute, _ = m.groups()
        grade = f"{series}-{helix}{kind}{flute}"
        last = code.rsplit("-", 1)[1]
        if series.startswith("T35") and last in ("H", "P", "K", "N"):
            grade += f"-{last}"
        return grade
    return None


def thread_diameter(code: str) -> Optional[float]:
    """Nominal thread diameter from a tap / thread mill code: M10X1.5 / 10X1.5 -> 10, 1/2-14 -> 12.7,
    1-8 -> 25.4; numbered sizes (8-32) and pipe threads (NPT, nominal pipe size) -> None."""
    if "NPT" in code or "BSPT" in code or "G1/" in code:
        return None
    m = re.search(r"(?:^|-)M?(\d+(?:\.\d+)?)X\d", code)
    if m:
        return float(m.group(1))
    m = re.search(r"-(\d+)/(\d+)-\d+", code)
    if m:
        return round(int(m.group(1)) / int(m.group(2)) * 25.4, 3)
    m = re.search(r"-(1|2)-\d+(?:UN|NPT|-)", code)
    if m:
        return float(m.group(1)) * 25.4
    return None


def diameter(p: Dict) -> Tuple[Optional[float], Optional[float]]:
    if re.match(r"^(T3\d|MT[HPS]-|D?TM-)", p["code"]):
        d = thread_diameter(p["code"])
        return d, d
    m = re.search(r"-(\d+(?:\.\d+)?)/(\d+(?:\.\d+)?)-", p["code"])
    if m:
        a, b = m.groups()
        f = (lambda t: int(t) / 100) if "." not in a and len(a) == 4 else float
        return f(a), f(b)
    return p["dc_mm"], p["dc_mm"]


REAMER_FAMILIES = [("Precimaster", ("PM Plus", "Plus...")), ("Nanojet", ("Nanojet",)),
                   ("S-Ream", ("S-Ream",)), ("Bifix", ("Pxx",)), ("Xfix", ("LNEG", "RNAX"))]


def reamer_catalogs(p: Dict, catalogs: Iterable[str]) -> List[str]:
    keys = next((k for name, k in REAMER_FAMILIES if name in p["section"]), ())
    code = p["code"]
    geo = re.search(r"-(EB\d+|EN\d)(?:-(\d+))?$", code)
    out = []
    for c in catalogs:
        if not any(c.startswith(k) for k in keys):
            continue
        if geo:
            g, angle = geo.groups()
            if g not in re.split(r"[\s/\-.]+", c.replace("EN1/EN2", "EN1/EN2").replace("EN", " EN")) \
                    and not (g.startswith("EN") and g[2:] in re.findall(r"EN?(\d)", c.replace("/", " EN"))):
                continue
            if angle is not None and not c.endswith(f"-{angle.zfill(2)}"):
                continue
        out.append(c)
    return out


def build_rows(products: List[Dict], cutting: List[Dict], source_of: Dict[str, str]) -> Tuple[List[Dict], Dict]:
    """products: seco_products rows (with 'catalog' = 'holemaking' / 'threading');
    cutting: cutting_data rows (application, tool_family, grade, catalog_number)."""
    keys = {(c["application"], c["tool_family"], c["grade"], c["catalog_number"]) for c in cutting}
    drill = [k for k in keys if k[0] == "DRILLING" and k[2].startswith("SD")]
    perfomax = [k for k in keys if k[0] == "DRILLING" and not k[2].startswith("SD")]
    ream = [k for k in keys if k[0] == "REAMING"]
    taps = {k[2]: k for k in keys if k[0] in ("TAPPING", "MILLING")
            and re.match(r"^(T3|MT[HPS]-|D?TM|R335\.14)", k[2])}
    threading = {(k[0], k[2]): k for k in keys if k[0] in ("THREAD TURNING", "MILLING") and k[1] == k[2]}
    rows, stats = [], {"drills": 0, "reamers": 0, "perfomax": 0, "taps": 0, "unmatched": 0}

    def row(p, app, grade, fams, rec=""):
        lo, hi = diameter(p)
        return {"brand": BRAND, "iso_code": p["code"], "ansi_code": "", "insert_shape": "", "chipbreaker": "",
                "corner_radius_mm": None, "grade": grade, "iso_group": "", "recommendation": "",
                "product_family": p["title"][:200], "application": app, "insert_size": "",
                "dc_min_mm": lo, "dc_max_mm": hi, "tool_families": sorted(set(fams) - {""}),
                "source": source_of[p["catalog"]], "page": p["page"]}

    for p in products:
        code, done = p["code"], False
        if code.startswith("SD") and not p["marks"]:
            name = drill_name(code)
            series = name.split("-")[0]
            hits = []
            for k in drill:
                g, cat = k[2], k[3]
                pats = {g} | {t.strip() for t in re.split(r"[,&]", cat)}
                if any(name == t or (series == t and "-" not in name) or
                       ((rp := _range_pattern(t)) is not None and rp.fullmatch(series)) for t in pats):
                    hits.append(k)
            # the most specific series: SD203A-MS rather than SD203A
            exact = [k for k in hits if k[2] == name]
            for k in exact or hits:
                if p["dc_mm"] is None and diameter(p)[0] is None:
                    pass
                rows.append(row(p, "DRILLING", k[2], [k[1], k[3]]))
                done = True
            stats["drills"] += done
        elif p["marks"] and p["section"].startswith("Reaming"):
            cats = {k[3] for k in ream}
            fams = reamer_catalogs(p, cats)
            for g, mark in p["marks"].items():
                if not mark:
                    continue
                gcats = [c for c in fams if ("REAMING", "Reaming", g, c) in keys]
                if gcats:
                    rows.append(row(p, "REAMING", g, gcats + ["Reaming"]))
                    done = True
            stats["reamers"] += done
        elif p["marks"] and p["catalog"] == "threading":
            # thread turning / MDT / Mini-Shaft inserts and 396 thread milling inserts: ■ per grade
            app = "MILLING" if "milling" in p["section"] else "THREAD TURNING"
            for g, mark in p["marks"].items():
                k = threading.get((app, g))
                if mark and k:
                    rows.append(row(p, app, g, [k[1]]))
                    done = True
            stats["threading inserts"] = stats.get("threading inserts", 0) + done
        elif p["marks"] and "Perfomax" in p["section"]:
            bodies = set(re.findall(r"SD\d{3,4}", p["title"]))
            for g, mark in p["marks"].items():
                cats = [k[3] for k in perfomax if k[2] == g and bodies & set(re.findall(r"SD\d{3,4}", k[3]))]
                if mark and cats:
                    rows.append(row(p, "DRILLING", g, cats + ["Perfomax®"]))
                    done = True
            stats["perfomax"] += done
        else:
            g = tap_grade(code)
            # variants named only in the page title: Threadmaster TM-Mini, micro taps
            if g and g.startswith("TM") and "TM-Mini" in p["title"]:
                g = "TM-MINI"
            elif g and "micro" in p["title"].lower() and f"{g}-micro" in taps:
                g = f"{g}-micro"
            if g and g in taps:
                k = taps[g]
                rows.append(row(p, k[0], g, [k[1]]))
                done = True
                stats["taps"] += 1
        if not done:
            stats["unmatched"] += 1
    return rows, stats


def build_endmill_rows(products: List[Dict], cutting: List[Dict], source: str) -> Tuple[List[Dict], Dict]:
    """Solid End Mills catalog: the cutting data's grade is the end mill (JS554, ST5551, JS754-3C ...);
    a product matches the longest grade its code starts with (followed by the diameter or '-'), and the
    -2C / -3C variants by the number of teeth in the code (.0Z3)."""
    fams: Dict[str, Set[str]] = {}
    for c in cutting:
        if c["application"] == "MILLING" and c["source"] == source:
            fams.setdefault(c["grade"], set()).add(c["tool_family"])
    grades = sorted(fams, key=len, reverse=True)
    rows, stats = [], {"matched": 0, "unmatched": 0}
    for p in products:
        code = p["code"]
        # followed by the diameter or '-' (JS554030..., C5121-060...), or by the shank code (XSE550E10...)
        g = next((g for g in grades if code.startswith(g) and re.match(r"[\d\-]" if len(g) < 6 else r".",
                                                                       code[len(g):len(g) + 1] or "-")), None)
        if g is None:
            stats["unmatched"] += 1
            continue
        teeth = re.search(r"\.0Z(\d)", code)
        for v in (f"{g}-{teeth.group(1)}C", f"{g}_{teeth.group(1)}C") if teeth else ():
            if v in fams:
                g = v
        stats["matched"] += 1
        rows.append({"brand": BRAND, "iso_code": code, "ansi_code": "", "insert_shape": "", "chipbreaker": "",
                     "corner_radius_mm": None, "grade": g, "iso_group": "", "recommendation": "",
                     "product_family": p["title"][:200], "application": "MILLING", "insert_size": "",
                     "dc_min_mm": p["dc_mm"], "dc_max_mm": p["dc_mm"], "tool_families": sorted(fams[g]),
                     "source": source, "page": p["page"]})
    return rows, stats
