"""Read the "Index by Order Number" at the back of a Kennametal Master Catalog without an LLM.

Each entry is order number, catalogue number, grade (when the item has one) and the page(s) it is on,
printed in four columns per page with dot leaders ("6072507 ......UDDV3200X5CQL KC643M ...... P36").
"""
import re
from typing import Dict, List

import pymupdf

GRADE_RE = re.compile(r"^(?:K[A-Z]{0,4}\d{1,4}[A-Z]?|KU25T|KY\d{4}|CD\d{4}|TN\d{4}|W[A-Z]{1,2}\d{2}[A-Z]{1,2}|THM)$")
ORDER_RE = re.compile(r"^\d{7}$")


def parse_index(path: str) -> List[Dict]:
    out: List[Dict] = []
    with pymupdf.open(path) as doc:
        for page in doc:
            text = page.get_text()
            if "Index by Order Number" not in text[:200] and "Index by Order Number" not in text[-300:]:
                continue
            words = sorted(page.get_text("words"), key=lambda w: (round((w[1] + w[3]) / 2), w[0]))
            lines: Dict[int, list] = {}
            for w in words:
                lines.setdefault(round((w[1] + w[3]) / 2 / 2), []).append(w)
            for ws in lines.values():
                ws.sort(key=lambda w: w[0])
                toks = []
                for w in ws:
                    toks += [t for t in re.split(r"\.{2,}", w[4]) if t]
                for i, t in enumerate(toks):
                    if not ORDER_RE.match(t) or i + 1 >= len(toks):
                        continue
                    code = toks[i + 1]
                    grade = toks[i + 2] if i + 2 < len(toks) and GRADE_RE.match(toks[i + 2]) else ""
                    if re.search(r"[A-Z]", code) and re.search(r"\d", code):
                        out.append({"order": t, "code": code, "grade": grade, "page": page.number + 1})
    return out
