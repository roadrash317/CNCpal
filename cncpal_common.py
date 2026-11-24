"""Shared config, data models and Supabase writes for CNCpal importers."""
import os
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field
from supabase import Client, create_client

# Copy .env.example to .env and fill in your values. Never commit .env.
load_dotenv()

TABLE = "cutting_tools"
CONFLICT_COLUMNS = "brand,catalog_number,workpiece_material_group"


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
def tool_to_row(tool: CuttingToolSpec) -> Dict[str, Any]:
    return {
        "brand": tool.brand,
        "catalog_number": tool.catalog_number,
        "insert_shape": tool.insert_shape,
        "grade": tool.grade,
        "workpiece_material_group": tool.workpiece_material_group,
        "vc_m_min": tool.recommended_params.vc_m_min,
        "fn_mm_rev": tool.recommended_params.fn_mm_rev,
        "ap_mm": tool.recommended_params.ap_mm,
        "modifiers": tool.modifiers,
    }


def upsert_tools(supabase: Client, tools: List[CuttingToolSpec]) -> int:
    """Insert or update tools; returns the number of rows written (0 on error)."""
    # Postgres rejects an upsert that hits the same key twice in one statement, so keep the last one.
    rows = {}
    for tool in tools:
        row = tool_to_row(tool)
        rows[(row["brand"], row["catalog_number"], row["workpiece_material_group"])] = row
    payload = list(rows.values())
    if not payload:
        print("No valid tool entries to save.")
        return 0
    try:
        response = supabase.table(TABLE).upsert(payload, on_conflict=CONFLICT_COLUMNS).execute()
    except Exception as e:
        print(f"❌ Database Error: {e}")
        return 0
    if isinstance(response.data, list):
        print(f"✅ Rows written to database: {len(response.data)}")
        return len(response.data)
    print(f"❌ Unexpected response format: {str(response.data)[:300]}")
    return 0
