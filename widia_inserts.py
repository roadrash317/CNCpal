"""Read WIDIA insert / grade availability (Master Catalog 2022, metric) without an LLM.

WIDIA is a Kennametal brand and its catalog uses the Kennametal Master layout (kennametal_inserts.py):
a per-page grade grid (first / alternate choice per ISO group) and insert tables with a cell per grade.
The difference: a sold cell is blank and the order number is printed just above the row, under the
grade column; "-" marks a grade the insert isn't sold in.
"""
import re
from typing import Dict, List, Tuple

import pymupdf

from kennametal_inserts import parse_insert_page

BRAND = "Widia"
# Victory grades (WP25CT, WU10HT, WK15PM ...), and THM / TTR / TN.... / WS..., KCU / K.. carry-overs
GRADE_RE = re.compile(r"^(?:W[A-Z]{1,2}\d{2}[A-Z]{1,2}|THM(?:-U)?|THR|TTR|TTI\d{2}|TTM\d{2}|TN\d{4}|WDN\d{2}U|"
                      r"K[A-Z]{0,3}\d{1,4}[A-Z]?)$")


def parse_widia_inserts(path: str, source: str) -> Tuple[List[Dict], List[str]]:
    rows: List[Dict] = []
    warnings: List[str] = []
    title = ""
    with pymupdf.open(path) as doc:
        for page in doc:
            r, w = parse_insert_page(page, source, title, brand=BRAND, grade_re=GRADE_RE, order_numbers=True)
            title = r[-1]["product_family"] if r else title
            rows += r
            warnings += w
    return rows, warnings
