"""Load hand-entered speeds/feeds (e.g. from Widia's online tool) from a CSV into Supabase.

Each row becomes a cutting_data row tied to that specific insert (catalog_number).

Usage: python import_csv.py path/to/tools.csv [--dry-run]

Start from templates/cutting_tools_template.csv. Required columns:
    brand, catalog_number, insert_shape, grade, workpiece_material_group, vc, fn
Optional columns:
    vc_unit  m/min (default) or sfm
    fn_unit  mm/rev (default) or ipr
    ap, ap_unit  depth of cut; mm (default) or in
Any other non-empty column (chipbreaker, coolant, notes, ...) is stored in `modifiers`.
Values are converted to metric before saving, so every brand is stored in the same units.
"""
import csv
import sys
from typing import Any, Dict, List, Optional

from cncpal_common import (CUTTING_DATA_KEY, CuttingParameters, CuttingToolSpec, get_supabase,
                           tool_to_cutting_row, upsert_rows)

REQUIRED = ["brand", "catalog_number", "insert_shape", "grade", "workpiece_material_group", "vc", "fn"]
CORE = set(REQUIRED) | {"vc_unit", "fn_unit", "ap", "ap_unit"}

# multiply by these to get metric
VC_UNITS = {"m/min": 1.0, "sfm": 0.3048}
FN_UNITS = {"mm/rev": 1.0, "ipr": 25.4}
AP_UNITS = {"mm": 1.0, "in": 25.4}


def to_metric(value: str, unit: str, table: Dict[str, float], default: str, column: str) -> float:
    unit = (unit or default).strip().lower()
    if unit not in table:
        raise ValueError(f"{column}_unit '{unit}' not recognised; use one of {sorted(table)}")
    try:
        return round(float(value) * table[unit], 4)
    except ValueError:
        raise ValueError(f"{column} '{value}' is not a number")


def parse_row(row: Dict[str, str]) -> CuttingToolSpec:
    row = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
    missing = [c for c in REQUIRED if not row.get(c)]
    if missing:
        raise ValueError(f"missing {', '.join(missing)}")

    ap: Optional[float] = None
    if row.get("ap"):
        ap = to_metric(row["ap"], row.get("ap_unit", ""), AP_UNITS, "mm", "ap")

    modifiers: Dict[str, Any] = {k: v for k, v in row.items() if k not in CORE and v}
    source_units = {
        "vc": (row.get("vc_unit") or "m/min").lower(),
        "fn": (row.get("fn_unit") or "mm/rev").lower(),
    }
    if source_units != {"vc": "m/min", "fn": "mm/rev"}:
        modifiers["entered_as"] = {"vc": f"{row['vc']} {source_units['vc']}", "fn": f"{row['fn']} {source_units['fn']}"}

    return CuttingToolSpec(
        brand=row["brand"],
        catalog_number=row["catalog_number"],
        insert_shape=row["insert_shape"],
        grade=row["grade"],
        workpiece_material_group=row["workpiece_material_group"],
        recommended_params=CuttingParameters(
            vc_m_min=to_metric(row["vc"], row.get("vc_unit", ""), VC_UNITS, "m/min", "vc"),
            fn_mm_rev=to_metric(row["fn"], row.get("fn_unit", ""), FN_UNITS, "mm/rev", "fn"),
            ap_mm=ap,
        ),
        modifiers=modifiers,
    )


def load_csv(path: str) -> List[CuttingToolSpec]:
    tools: List[CuttingToolSpec] = []
    errors: List[str] = []
    with open(path, newline="", encoding="utf-8-sig") as f:  # utf-8-sig handles Excel's BOM
        for line_no, row in enumerate(csv.DictReader(f), start=2):
            if not any((v or "").strip() for v in row.values()):
                continue  # blank line
            try:
                tools.append(parse_row(row))
            except Exception as e:
                errors.append(f"  line {line_no}: {e}")
    if errors:
        print(f"⚠️ Skipped {len(errors)} row(s):\n" + "\n".join(errors))
    return tools


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--dry-run"]
    if len(args) != 1:
        raise SystemExit("Usage: python import_csv.py path/to/tools.csv [--dry-run]")
    tools = load_csv(args[0])
    print(f"Read {len(tools)} valid row(s) from {args[0]}.")
    if "--dry-run" in sys.argv:
        for t in tools:
            p = t.recommended_params
            print(f"  {t.brand} {t.catalog_number} | {t.workpiece_material_group} | "
                  f"Vc {p.vc_m_min} m/min, fn {p.fn_mm_rev} mm/rev, ap {p.ap_mm} mm | {t.modifiers}")
    elif tools:
        rows = [tool_to_cutting_row(t, source=f"CSV: {args[0]}") for t in tools]
        upsert_rows(get_supabase(), "cutting_data", rows, CUTTING_DATA_KEY)
