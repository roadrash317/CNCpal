"""Shared config, data models and Supabase writes for CNCpal importers."""
import os
from typing import Any, Dict, List, Optional, Tuple

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from supabase import Client, create_client

# Copy .env.example to .env and fill in your values. Never commit .env.
load_dotenv()

# Unique keys of each table (must match the constraints in supabase/migrations)
INSERTS_KEY = ["brand", "iso_code", "grade", "iso_group"]
CUTTING_DATA_KEY = ["brand", "grade", "catalog_number", "tool_family", "operation", "material_code", "cmc_no",
                    "hardness", "application", "feed_type", "dc_min_mm", "dc_max_mm"]
# Columns that default to '' / 'fn' / true in the database; filled in so every row has the same keys.
CUTTING_DATA_DEFAULTS = {"catalog_number": "", "tool_family": "", "operation": "", "material_code": "",
                         "cmc_no": "", "hardness": "", "application": "", "feed_type": "fn",
                         "dc_min_mm": None, "dc_max_mm": None, "values_paired": True}

# Sanity limits, mirrored by CHECK constraints in the database. Rows outside them are rejected.
MAX_VC_M_MIN = 3500
MAX_VC_N_M_MIN = 5000  # ISO N (aluminium, copper, non-metallics): high-speed milling reaches ~4600 m/min
                       # (Ingersoll IN15K, 2000-15000 SFM); migration 20261214000000
MAX_FN_MM_REV = 5      # mm/rev; mirrored by the CHECK constraints (migration 20261203000000)


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing required environment variable: {name} (see .env.example)")
    return value


def get_supabase() -> Client:
    url = require_env("SUPABASE_URL").rstrip("/")
    # Supabase project URLs look like https://<project-ref>.supabase.co
    if not url.startswith("https://") or url in ("https://supabase.co", "https://www.supabase.co"):
        raise SystemExit(
            "SUPABASE_URL must be your project's URL, e.g. https://abcdefghijklmnop.supabase.co "
            "(Supabase dashboard -> Project Settings -> API)."
        )
    return create_client(url, require_env("SUPABASE_KEY"))


# =====================================================================
# DATA MODELS
# =====================================================================
class CuttingParameters(BaseModel):
    vc_m_min: float = Field(description="Cutting speed (Vc) in meters per minute")
    fn_mm_rev: float = Field(description="Feed per revolution (fn) in mm/rev")
    ap_mm: Optional[float] = Field(default=None, description="Depth of cut (ap) in mm")


class CuttingToolSpec(BaseModel):
    brand: str = Field(description="Manufacturer brand, e.g., Widia, Iscar")
    catalog_number: str = Field(description="Exact catalog code, e.g., CNMG 432 RH WP35CT")
    insert_shape: str = Field(description="Insert shape geometry, e.g., CNMG")
    grade: str = Field(description="Insert grade designation, e.g., WP35CT, IC907")
    workpiece_material_group: str = Field(description="ISO material group or specific alloy name, e.g., 440C, M group")
    recommended_params: CuttingParameters
    modifiers: Dict[str, Any] = Field(
        default_factory=dict,
        description="Manufacturer-specific application limits, chipbreakers, or coolant notes",
    )


class ToolCatalogExtraction(BaseModel):
    tools: List[CuttingToolSpec]


# =====================================================================
# DATABASE WRITES
# =====================================================================
VC_COLS = ["vc_at_fn_min_m_min", "vc_at_fn_mid_m_min", "vc_at_fn_max_m_min"]
FN_COLS = ["fn_min_mm_rev", "fn_mid_mm_rev", "fn_max_mm_rev"]


# Misprints corrected by hand against the catalog page (the misprint review list): a row matching every
# field of `match` gets the values of `set`; the printed values are kept in modifiers.misprint.
HAND_FIXES: List[Tuple[Dict[str, Any], Dict[str, Any], str]] = [
    ({"brand": "Kennametal", "page": 568, "vc_at_fn_mid_m_min": 395, "vc_at_fn_max_m_min": 360},
     {"vc_at_fn_max_m_min": 460}, "ModBORE roughing P1: max printed 360, reads 460"),
    ({"brand": "Kennametal", "page": 406, "vc_at_fn_max_m_min": 1714},
     {"vc_at_fn_max_m_min": 171.4}, "HTS drill P2: max printed 1714, reads 171.4"),
    # Sandvik speed-per-feed rows with a dropped or mistyped digit (checked by hand, approved)
    ({"brand": "Sandvik Coromant", "page": 227, "grade": "S30T", "material_code": "M3.1.C.AQ", "vc_at_fn_mid_m_min": 15},
     {"vc_at_fn_mid_m_min": 150}, "C-2900-29 S30T cast duplex: printed 195-15-110, reads 195-150-110"),
    ({"brand": "Sandvik Coromant", "page": 231, "grade": "S40T", "material_code": "P5.0.Z.PH", "vc_at_fn_max_m_min": 275},
     {"vc_at_fn_max_m_min": 175}, "C-2900-29 S40T PH-hardened: printed 205-195-275, reads 205-195-175"),
    ({"brand": "Sandvik Coromant", "page": 231, "grade": "S40T", "material_code": "P5.0.C.UT", "vc_at_fn_min_m_min": 2},
     {"vc_at_fn_min_m_min": 265}, "C-2900-29 S40T cast ferritic: printed 2-250-235, reads 265-250-235"),
    ({"brand": "Sandvik Coromant", "page": 233, "grade": "GC1025", "material_code": "N1.3.C.AG", "vc_at_fn_min_m_min": 110},
     {"vc_at_fn_min_m_min": 1100}, "C-2900-29 GC1025 cast aluminium: printed 110-1100-1100, reads 1100-1100-1100"),
    ({"brand": "Sandvik Coromant", "page": 355, "grade": "CC670", "material_code": "S2.0.Z.AN", "vc_at_fn_max_m_min": 20},
     {"vc_at_fn_max_m_min": 260}, "C-2900-27 CC670 nickel base: printed 385-315-20, reads 385-315-260"),
    # Walter (checked by hand, approved)
    ({"brand": "Walter", "page": 109, "grade": "WSM30S", "material_code": "P1", "vc_at_fn_max_m_min": 20},
     {"vc_at_fn_max_m_min": 200}, "Technical Compendium Holemaking 2024 boring WSM30S P1: printed 220-20, reads 220-200"),
    ({"brand": "Walter", "page": 45, "grade": "WXP40", "material_code": "P6", "vc_at_fn_max_m_min": 130},
     {"vc_at_fn_min_m_min": 130, "vc_at_fn_mid_m_min": 120, "vc_at_fn_max_m_min": 110},
     "Technical Compendium Holemaking 2024 WXP40 P6: printed 120-110-130, aligned to fall with feed around the median 120"),
    ({"brand": "Walter", "page": 49, "grade": "WXP40", "material_code": "P6", "vc_at_fn_max_m_min": 130},
     {"vc_at_fn_min_m_min": 130, "vc_at_fn_mid_m_min": 120, "vc_at_fn_max_m_min": 110},
     "Technical Compendium Holemaking 2024 WXP40 P6: printed 120-110-130, aligned to fall with feed around the median 120"),
    ({"brand": "Walter", "page": 111, "grade": "WMP20S", "material_code": "P12", "vc_at_fn_max_m_min": 130},
     {"vc_at_fn_min_m_min": 130, "vc_at_fn_mid_m_min": 125, "vc_at_fn_max_m_min": 110},
     "Technical Compendium Holemaking 2024 WMP20S P12: printed 125-110-130, aligned to fall with feed around the median 125"),
]


def apply_hand_fixes(row: Dict[str, Any]) -> Dict[str, Any]:
    for match, new, note in HAND_FIXES:
        if all(row.get(k) == v for k, v in match.items()):
            printed = {k: row.get(k) for k in new}
            row = row | new
            row["modifiers"] = (row.get("modifiers") or {}) | {"misprint": {"printed": printed, "note": note}}
    return row


def fix_misprinted_order(row: Dict[str, Any]) -> Dict[str, Any]:
    """Repair an independent min / start / max range the catalog printed out of order.

    Hand-checked corrections (HAND_FIXES) are applied first. Otherwise the printed maximum is trusted:
    a start or minimum above it is lowered to the maximum, and a minimum above the (corrected) start is
    lowered to the start. Feeds get the same treatment. The printed values are kept in modifiers.misprint
    so the change is visible.
    """
    row = apply_hand_fixes(row)
    if row.get("values_paired", True):
        return row
    notes = {}
    for cols, what in ((VC_COLS, "speed"), (FN_COLS, "feed")):
        lo_c, mid_c, hi_c = cols
        lo, mid, hi = row.get(lo_c), row.get(mid_c), row.get(hi_c)
        vals = [v for v in (lo, mid, hi) if v is not None]
        if vals == sorted(vals):
            continue
        printed = [lo, mid, hi]
        if hi is not None:
            if mid is not None and mid > hi:
                mid = hi
            if lo is not None and lo > hi:
                lo = hi
        if mid is not None and lo is not None and lo > mid:
            lo = mid
        row = row | {lo_c: lo, mid_c: mid, hi_c: hi}
        notes[what] = {"printed": printed, "note": "printed out of order; the printed max was used"}
    if notes:
        row["modifiers"] = (row.get("modifiers") or {}) | {"misprint": notes}
    return row


def check_cutting_row(row: Dict[str, Any]) -> Optional[str]:
    """Return a reason if a cutting_data row is implausible, else None (misprinted order is repaired first)."""
    row = fix_misprinted_order(row)
    vcs = [row.get(c) for c in VC_COLS if row.get(c) is not None]
    fns = [row.get(c) for c in FN_COLS if row.get(c) is not None]
    if not vcs:
        return "no cutting speed"
    vmax = MAX_VC_N_M_MIN if row.get("iso_group") == "N" else MAX_VC_M_MIN
    if any(not (0 < v <= vmax) for v in vcs):
        return f"cutting speed outside 0-{vmax} m/min: {vcs}"
    if any(not (0 < f <= MAX_FN_MM_REV) for f in fns):
        return f"feed outside 0-{MAX_FN_MM_REV} mm/rev: {fns}"
    if row.get("values_paired", True):
        # Speeds at min -> mid -> max feed should fall gently; a sudden drop is usually a misprint
        # (e.g. "385-315-20" where the neighbouring rows read ~205).
        # Two-value ranges span the whole feed range (often 10x), so they may fall further.
        # Small rises happen in real tables (Seco cast iron: 455 / 470 / 460), so allow up to 15 %.
        min_step = 0.4 if len(vcs) == 3 else 0.25
        for a, b in zip(vcs, vcs[1:]):
            if b > a * 1.15 or b < a * min_step:
                return f"speeds don't fall smoothly with feed: {vcs}"
    else:
        # Independent min / recommended / max (drilling): must be in order and not absurdly wide.
        for vals, what in ((vcs, "speeds"), (fns, "feeds")):
            if vals != sorted(vals) or (len(vals) > 1 and vals[-1] > vals[0] * 20):
                return f"{what} not an ordered min/rec/max range: {vals}"
    if not row.get("grade"):
        return "no grade"
    return None


def tool_to_cutting_row(tool: CuttingToolSpec, source: str = "") -> Dict[str, Any]:
    """One speed/feed for one specific insert (PDF-via-GPT or CSV import) -> a cutting_data row."""
    group = tool.workpiece_material_group.strip()
    iso = group[:1].upper() if group[:1].upper() in "PMKNSH" and (len(group) == 1 or not group[1].isalpha()) else ""
    return {
        "brand": tool.brand,
        "grade": tool.grade,
        "catalog_number": tool.catalog_number,
        "iso_group": iso,
        "material_code": "",
        "cmc_no": "",
        "material": group,
        "application": "",
        "fn_mid_mm_rev": tool.recommended_params.fn_mm_rev,
        "vc_at_fn_mid_m_min": tool.recommended_params.vc_m_min,
        "ap_mm": tool.recommended_params.ap_mm,
        "modifiers": tool.modifiers | ({"insert_shape": tool.insert_shape} if tool.insert_shape else {}),
        "source": source,
    }


DIAMETER_NOTE = "applies to tools nearest this printed diameter: halfway to the neighbouring printed diameters"


def band_point_diameters(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Cutting data printed per tool diameter (9, 10, 11 mm) is stored as a band reaching halfway to the
    neighbouring printed diameters (9.5-10.5), so a tool between two printed sizes (a 9.7 mm drill) finds
    the nearest one in insert_cutting_data. Only rows printed for one diameter (dc_min = dc_max) in a
    table of several diameters are changed; the printed value is kept in modifiers.printed_diameter_mm."""
    groups: Dict[tuple, List[Dict[str, Any]]] = {}
    for r in rows:
        d0, d1 = r.get("dc_min_mm"), r.get("dc_max_mm")
        if d0 is not None and d0 == d1 and not (r.get("modifiers") or {}).get("printed_diameter_mm"):
            k = tuple((CUTTING_DATA_DEFAULTS | r).get(c) for c in CUTTING_DATA_KEY if c not in ("dc_min_mm", "dc_max_mm"))
            groups.setdefault(k, []).append(r)
    for rs in groups.values():
        pts = sorted({float(r["dc_min_mm"]) for r in rs})
        if len(pts) < 2:
            continue
        for r in rs:
            p = float(r["dc_min_mm"])
            i = pts.index(p)
            lo = (pts[i - 1] + p) / 2 if i else max(p - (pts[1] - p) / 2, 0.01)
            hi = (p + pts[i + 1]) / 2 if i + 1 < len(pts) else p + (p - pts[i - 1]) / 2
            r["dc_min_mm"], r["dc_max_mm"] = round(lo, 3), round(hi, 3)
            r["modifiers"] = (r.get("modifiers") or {}) | {"printed_diameter_mm": p, "diameter_note": DIAMETER_NOTE}
    return rows


def upsert_rows(supabase: Client, table: str, rows: List[Dict[str, Any]], key: List[str],
                batch_size: int = 500) -> int:
    """Insert or update rows in batches; returns the number of rows written.

    Postgres rejects an upsert that hits the same key twice in one statement, so duplicates
    (e.g. an insert printed on two catalog pages) are collapsed, keeping the first one.
    """
    if table == "cutting_data":
        rows = band_point_diameters([fix_misprinted_order(CUTTING_DATA_DEFAULTS | row) for row in rows])
    unique: Dict[tuple, Dict[str, Any]] = {}
    for row in rows:
        unique.setdefault(tuple(row.get(k) if row.get(k) is not None else "" for k in key), row)
    payload = list(unique.values())
    if table == "cutting_data":
        kept = []
        for row in payload:
            reason = check_cutting_row(row)
            if reason:
                print(f"  rejected {row.get('grade')} / {row.get('material') or row.get('catalog_number')}: {reason}")
            else:
                kept.append(row)
        payload = kept
    written = 0
    for i in range(0, len(payload), batch_size):
        batch = payload[i:i + batch_size]
        try:
            response = supabase.table(table).upsert(batch, on_conflict=",".join(key)).execute()
            written += len(response.data or [])
        except Exception as e:
            print(f"❌ Database error on {table} rows {i}-{i + len(batch) - 1}: {e}")
    print(f"✅ {table}: {written} of {len(payload)} rows written")
    return written
