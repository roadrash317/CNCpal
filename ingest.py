import os
from pathlib import Path
from typing import Any, Dict, List, Optional
import instructor
from llama_cloud import LlamaCloud
from openai import OpenAI
from pydantic import BaseModel, Field
from supabase import create_client, Client

from dotenv import load_dotenv

# =====================================================================
# 1. CONFIGURATION (loaded from environment variables / a local .env file)
# =====================================================================
# Copy .env.example to .env and fill in your values. Never commit .env.
load_dotenv()


def require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(f"Missing required environment variable: {name} (see .env.example)")
    return value


OPENAI_KEY = require_env("OPENAI_API_KEY")
LLAMA_KEY = require_env("LLAMA_CLOUD_API_KEY")
SUPABASE_URL = require_env("SUPABASE_URL").rstrip("/")
SUPABASE_KEY = require_env("SUPABASE_KEY")

# Supabase project URLs look like https://<project-ref>.supabase.co
if not SUPABASE_URL.startswith("https://") or SUPABASE_URL in ("https://supabase.co", "https://www.supabase.co"):
    raise SystemExit(
        "SUPABASE_URL must be your project's URL, e.g. https://abcdefghijklmnop.supabase.co "
        "(Supabase dashboard -> Project Settings -> API)."
    )

# =====================================================================
# 2. DATA SCHEMAS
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
        description="Manufacturer-specific application limits, chipbreakers, or coolant notes"
    )

class ToolCatalogExtraction(BaseModel):
    tools: List[CuttingToolSpec]

# =====================================================================
# 3. INGESTION ENGINE
# =====================================================================
class ToolIngestionPipeline:
    def __init__(self):
        self.openai_client = instructor.from_openai(OpenAI(api_key=OPENAI_KEY))
        self.supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
        self.parser = LlamaCloud(api_key=LLAMA_KEY)

    def extract_layout_from_pdf(self, file_path: str) -> str:
        print(f"\n[Stage 1] Uploading '{file_path}' to LlamaCloud...")
        uploaded_file = self.parser.files.create(file=Path(file_path), purpose="parse")
        
        result = self.parser.parsing.parse(
            file_id=uploaded_file.id,
            tier="agentic",
            version="latest",
            expand=["markdown"]
        )
        
        parsed_pages = [
            page.markdown for page in result.markdown.pages 
            if hasattr(page, 'markdown') and page.markdown
        ]
        return "\n\n".join(parsed_pages)

    def parse_with_llm(self, structured_text: str) -> ToolCatalogExtraction:
        return self.openai_client.chat.completions.create(
            model="gpt-4o",
            response_model=ToolCatalogExtraction,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert production machining engineering system. "
                        "Extract all cutting tool specifications and speeds/feeds accurately. "
                        "Store any chipbreaker targets, machine constraints, or coolant notes in 'modifiers'."
                    ),
                },
                {"role": "user", "content": f"Extract all cutting tools from this catalog text:\n\n{structured_text}"},
            ],
        )

    def save_to_supabase(self, extraction: ToolCatalogExtraction):
        print(f"[Stage 3] Preparing {len(extraction.tools)} tools for Supabase...")
        payload = [
            {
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
            for tool in extraction.tools
        ]

        if not payload:
            print("No valid tool entries generated.")
            return

        try:
            response = self.supabase.table("cutting_tools").upsert(
                payload,
                on_conflict="brand,catalog_number,workpiece_material_group"
            ).execute()

            if isinstance(response.data, list):
                print(f"✅ Success! Confirmed rows written to database: {len(response.data)}")
            else:
                print(f"❌ Unexpected response format: {str(response.data)[:300]}")
        except Exception as e:
            print(f"❌ Database Error: {str(e)}")

    def run_pipeline(self, pdf_path: str):
        markdown_text = self.extract_layout_from_pdf(pdf_path)
        if not markdown_text.strip():
            print("Aborted: No text extracted from the PDF.")
            return

        print("[Stage 2] Splitting text into layout-safe chunks...")
        raw_chunks = markdown_text.split("\n\n")
        chunks = []
        current_chunk = ""

        for item in raw_chunks:
            if len(current_chunk) + len(item) < 5000:
                current_chunk += "\n\n" + item
            else:
                chunks.append(current_chunk.strip())
                current_chunk = item
        if current_chunk:
            chunks.append(current_chunk.strip())

        for idx, chunk in enumerate(chunks):
            if not chunk.strip():
                continue
            print(f"--> Processing chunk {idx + 1} of {len(chunks)}...")
            try:
                structured_data = self.parse_with_llm(chunk)
                if structured_data.tools:
                    self.save_to_supabase(structured_data)
            except Exception as e:
                print(f"⚠️ Chunk {idx + 1} skipped: {str(e)}")

# =====================================================================
# 4. EXECUTION
# =====================================================================
if __name__ == "__main__":
    pipeline = ToolIngestionPipeline()
    catalog_pdf = "widia_turning_catalog.pdf"

    if os.path.exists(catalog_pdf):
        pipeline.run_pipeline(catalog_pdf)
    else:
        print(f"Missing PDF: Drag and drop '{catalog_pdf}' into the root file panel on the left.")
