"""Corner radius printed in the catalogs, for insert codes that do not state it.

For each insert without a radius from its code (insert_corner_radius()), opens the catalog page the loader
recorded, finds the code's row and reads the value under the nearest radius column above it (RE, Rε, r, R,
RR, REL / RER; an mm / inch pair takes the mm one). A page with only a corner chamfer column (CHW, BCH) gives
0: a flat end mill or a chamfered grooving corner. If the recorded page has no value (an index page), the
other pages that carry the code are tried.

    python catalog_corner_radii.py PDF_DIR missing.json > radii.sql

missing.json: [{"brand", "source", "page", "iso_code"}, ...] (inserts whose radius is null). The output is
the VALUES list for public.insert_corner_radii. Checked against inserts whose radius is known: 97% agree,
and most of the rest are the catalog being more exact (2.38 mm printed for a code's 2.4).
"""
import collections, json, os, re, sys

import pymupdf

PDF_DIR = "."
FILES = {
 "MILLING_CATALOG.pdf":"iscar/MILLING_CATALOG.pdf","TURNING_CATALOG_part_1.pdf":"iscar/TURNING_CATALOG_part_1.pdf",
 "THREADING-CATALOG.pdf":"iscar/THREADING-CATALOG.pdf","HOLE_MAKING_CATALOG.pdf":"iscar/HOLE_MAKING_CATALOG.pdf","ALUMINUM_MACHINING.pdf":"iscar/ALUMINUM_MACHINING.pdf",
 "Kennametal Master Catalog 2018 Vol. 2 Rotating Tools (metric)":"kmt/vol2.pdf",
 "Kennametal Master Catalog 2018 Vol. 1 Turning Tools (metric)":"kmt/Master Catalog 2018 Vol. 1 Turning Tools English Metric.pdf",
 "Kennametal Innovations Fall 2024 (metric)":"kmt/Fall 2024 Innovations Catalog Metric.pdf",
 "Kennametal Innovations Fall 2026 (metric)":"kmt/Fall 2026 Innovations Catalog Metric.pdf",
 "Sandvik Solid round tools 26.1 C-1040-400 (2026)":"sandvik/Solid round tools catalogue 26.1_C-1040-400 (en-gb).pdf",
 "Sandvik Turning tools C-2900-27 (2023)":"sandvik/c-2900-27.pdf",
 "Sandvik Indexable milling tools 26.2 C-1040-382 (2026)":"sandvik/Indexable milling tools catalogue 26.2 C-1040-382 (en-gb).pdf",
 "Sandvik Latest cutting tools 26.2 C-1040-407 (2026)":"sandvik/Latest-cutting-tools 26.2 C-1040-407 (en_gb).pdf",
 "Sandvik Parting and grooving tools 26.1 C-1040-371 (2026)":"sandvik/Parting and grooving tools catalogue 26.1_C-1040_371 (en-gb).pdf",
 "Sandvik Rotating tools C-2900-29 (2023)":"sandvik/c-2900-29.pdf",
 "Sandvik Latest cutting tools 25.2 C-1040-381 (2025)":"sandvik/C-1040-381 Latest cutting tools 25.2 (en-gb).pdf",
 "Sandvik Latest cutting tools 26.1 C-1040-399 (2026)":"sandvik/Latest-cutting-tools 26.1 C-1040-399 (en_gb).pdf",
 "Sandvik Latest cutting tools 24.2 C-1040-356 (2024)":"sandvik/C-1040-356-latest-cutting-tools-24-2-en-gb.pdf",
 "GB-SolidEndMills-20262pdf.pdf":"seco/GB-SolidEndMills-20262pdf.pdf","seco_turning_2026_2.pdf":"seco/GB-Turning-20262pdf.pdf",
 "seco_milling_2026_sn2.pdf":"seco/GB-Milling-20262pdf.pdf","GB-Threading-2026SN2.pdf":"seco/GB-Threading-2026SN2.pdf",
 "Niagara Cutter Solid Round Tooling Catalog & Technical Guide (US, 2017)":"new4/Niagara_Cutter_US_Catalog.pdf",
 "WIDIA Master Catalog 2022 (metric)":"widia/Cutting Tools Master 2022 English Metric.pdf",
 "Ingersoll Gold-Rush Unified Catalog":"ingersoll/Gold-Rush_Unified_Catalog.pdf",
 "Walter General Catalogue 2017":"walter/WALTER General Catalog.pdf",
}
HDR = re.compile(r"^(RE|Rε|rε|RE1|r|R|CR|Re|re|rε1|RR|REL|RER|BCH|CHW|CHWL|CHWR)$")
CHAMFER = ("BCH", "CHW", "CHWL", "CHWR")
NUM = re.compile(r"^(\d+([.,]\d+)?|[.,]\d+)$")
DEFAULT_UNIT = {"Ingersoll Gold-Rush Unified Catalog": "in", "Niagara Cutter Solid Round Tooling Catalog & Technical Guide (US, 2017)": "in"}
_docs = {}
def doc(src):
    if src not in _docs: _docs[src] = pymupdf.open(os.path.join(PDF_DIR, FILES[src]))
    return _docs[src]
_pc = {}
def page_words(src, pg):
    k = (src, pg)
    if k not in _pc:
        p = doc(src)[pg - 1]
        ws = [w for w in p.get_text("words")]
        _pc[k] = (p, ws, [w for w in ws if HDR.match(w[4])])
    return _pc[k]
_idx = {}
def pages_with(src, code):
    if src not in _idx:
        _idx[src] = [re.sub(r"\s+", "", pg.get_text()).upper() for pg in doc(src)]
    k = re.sub(r"\s+", "", code).upper()
    return [i + 1 for i, t in enumerate(_idx[src]) if k in t]
def radius_any(src, pg, code):
    v, why = radius(src, pg, code)
    if v is not None or src not in FILES: return v, why
    for other in pages_with(src, code):
        if other == pg: continue
        v2, why2 = radius(src, other, code)
        if v2 is not None: return v2, why2 + "@p" + str(other)
    return v, why
def radius(src, pg, code):
    """value printed under the nearest radius column header above the code's row, or None"""
    if src not in FILES or pg is None: return None, "nofile"
    d = doc(src)
    if pg < 1 or pg > len(d): return None, "nopage"
    p, ws, hdrs = page_words(src, pg)
    hits = p.search_for(code) or p.search_for(code.split()[0])
    if not hits: return None, "nocode"
    for h in hits:
        yc = (h.y0 + h.y1) / 2
        # headers above this row and not on it; keep the nearest header line (largest y) per column
        above = [w for w in hdrs if w[3] < h.y0 - 1 and h.y0 - w[3] < 700]
        if not above: continue
        # a header whose column has a number in the code's row
        best = None
        row = [v for v in ws if abs((v[1] + v[3]) / 2 - yc) < 3 and NUM.match(v[4]) and not (h.x0 - 1 <= v[0] <= h.x1 + 1)]
        for chamfer in (False, True):
            for w in sorted(above, key=lambda w: -w[3]):
                if (w[4] in CHAMFER) != chamfer: continue
                xc = (w[0] + w[2]) / 2
                vals = [v for v in row if v[0] - 4 <= xc <= v[2] + 4]
                if not vals:
                    # header centred over mm / inch sub-columns: take the mm one
                    subs = [u for u in ws if abs((u[0] + u[2]) / 2 - xc) < 40 and w[3] < u[1] < w[3] + 26 and u[4].lower() == "mm"]
                    for u in subs:
                        uc = (u[0] + u[2]) / 2
                        vals = [v for v in row if v[0] - 4 <= uc <= v[2] + 4]
                        if vals: break
                if vals:
                    best = (w, vals[0]); break
            if best: break
        if best:
            w = best[0]; xc = (w[0] + w[2]) / 2
            v = best[1]; vx = (v[0] + v[2]) / 2
            near = [u for u in ws if u[0] - 16 <= xc <= u[2] + 16 and w[1] - 14 <= u[1] <= w[3] + 26
                    and u[4].lower().strip("[]()") in ("inch", "in", "in.", "mm")]
            unit = "?"
            if near:
                u = min(near, key=lambda u: abs((u[0] + u[2]) / 2 - vx))
                unit = "mm" if u[4].lower().strip("[]()") == "mm" else "in"
            if unit == "?": unit = DEFAULT_UNIT.get(src, "mm")
            if w[4] in CHAMFER: return 0.0, "chamfer"
            return float(best[1][4].replace(',', '.')), unit
    return None, "novalue"


def main():
    global PDF_DIR
    PDF_DIR = sys.argv[1]
    vals = collections.defaultdict(collections.Counter); src_of = {}
    for r in json.load(open(sys.argv[2])):
        v, why = radius_any(r["source"], r["page"], r["iso_code"])
        if v is None: continue
        unit = why.split("@")[0]
        mm = round(0.0 if unit == "chamfer" else v * (25.4 if unit == "in" else 1), 2)
        if mm > 16: continue                      # another column (a length or an angle)
        k = (r["brand"], r["iso_code"]); vals[k][mm] += 1; src_of[k] = r["source"]
    q = lambda x: "'" + x.replace("'", "''") + "'"
    rows = [f"    ({q(b)}, {q(c)}, {cnt.most_common(1)[0][0]}, {q(src_of[(b, c)])})" for (b, c), cnt in sorted(vals.items())]
    print(",\n".join(rows))


if __name__ == "__main__":
    main()
