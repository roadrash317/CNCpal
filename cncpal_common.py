"""Shared config, data models and Supabase writes for CNCpal importers."""
import os
from typing import Any, Dict, List, Optional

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


def check_cutting_row(row: Dict[str, Any]) -> Optional[str]:
    """Return a reason if a cutting_data row is implausible, else None."""
    vcs = [row.get(c) for c in VC_COLS if row.get(c) is not None]
    fns = [row.get(c) for c in FN_COLS if row.get(c) is not None]
    if not vcs:
        return "no cutting speed"
    if any(not (0 < v <= MAX_VC_M_MIN) for v in vcs):
        return f"cutting speed outside 0-{MAX_VC_M_MIN} m/min: {vcs}"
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


def upsert_rows(supabase: Client, table: str, rows: List[Dict[str, Any]], key: List[str],
                batch_size: int = 500) -> int:
    """Insert or update rows in batches; returns the number of rows written.

    Postgres rejects an upsert that hits the same key twice in one statement, so duplicates
    (e.g. an insert printed on two catalog pages) are collapsed, keeping the first one.
    """
    if table == "cutting_data":
        rows = [CUTTING_DATA_DEFAULTS | row for row in rows]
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
