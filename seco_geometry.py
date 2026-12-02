"""Read Seco Tools chipbreaker feed / depth-of-cut ranges (Turning catalog, "Chipbreaker program" pages)
without an LLM.

Each chipbreaker (-FF1, -MF2, -M3 ...) has a paragraph ending in "Recommended machining range:
f = 0,08-0,30 mm/rev, ap = 0,2-3,0 mm. (f = 0.003-0.012 in/rev, ap = ...)". One insert_feed_ranges row
per chipbreaker and page section (negative / positive basic shape); the inch values are a check.

Only page text is read.
"""
import re
from typing import Dict, List, Tuple

import pymupdf

from sandvik_catalog import _lines

BRAND = "Seco Tools"
RANGE = r"(\d+(?:[,.]\d+)?)\s*[-–]\s*(\d+(?:[,.]\d+)?)"
RX = re.compile(rf"Recommended machining range:\s*f\s*=\s*{RANGE}\s*mm/rev,?\s*ap\s*=\s*{RANGE}\s*mm"
                rf"(?:.*?\(?\s*f\s*=\s*{RANGE}\s*in(?:ch)?/rev)?", re.S)


def _n(t: str) -> float:
    return float(t.replace(",", "."))


def parse_seco_geometry(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            if "Recommended machining range" not in page.get_text():
                continue
            L = _lines(page)
            heading = next((" ".join(w[4] for w in ws) for y, ws in L if "Chipbreaker program" in
                            " ".join(w[4] for w in ws)), "")
            style = "negative" if "negative" in heading.lower() else "positive" if "positive" in heading.lower() else ""
            # paragraphs: from each "-XX" label to the next
            labels = [(y, w[4][1:]) for y, ws in L for w in ws if w[0] < 70 and re.fullmatch(r"-[A-Z][A-Z0-9]{0,5}", w[4])]
            for i, (y0, geo) in enumerate(labels):
                y1 = labels[i + 1][0] if i + 1 < len(labels) else 10_000
                text = " ".join(w[4] for y, ws in L if y0 - 2 <= y < y1 - 2 for w in ws if w[0] > 150)
                m = RX.search(text)
                if not m:
                    warnings.append(f"page {page.number + 1}: -{geo}: no machining range")
                    continue
                f0, f1, a0, a1 = (_n(m.group(k)) for k in (1, 2, 3, 4))
                if m.group(5) and not (abs(_n(m.group(5)) * 25.4 - f0) <= max(0.1 * f0, 0.01)
                                       and abs(_n(m.group(6)) * 25.4 - f1) <= max(0.1 * f1, 0.01)):
                    warnings.append(f"page {page.number + 1}: -{geo}: mm and inch feeds disagree; skipped")
                    continue
                desc = re.sub(r"\s*Recommended machining range:.*", "", text, flags=re.S).strip()
                rows.append({"brand": BRAND, "application": "GENERAL TURNING", "insert_style": geo, "geometry": geo,
                             "variant": style, "insert_code": "", "description": desc[:300],
                             "fn_min_mm_rev": f0, "fn_max_mm_rev": f1, "ap_min_mm": a0, "ap_max_mm": a1,
                             "source": source, "page": page.number + 1})
    # a chipbreaker printed in both sections keeps one row per section; exact repeats collapse
    seen, out = set(), []
    for r in rows:
        k = (r["insert_style"], r["variant"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out, warnings
