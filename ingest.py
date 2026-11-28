"""Extract cutting tool speeds/feeds from a text-based PDF catalog into Supabase using GPT-4o.

For Sandvik Coromant catalogs use load_sandvik.py instead: it reads the tables directly,
without an LLM, so it is free and does not guess values.
"""
import os
from typing import List

import instructor
import pymupdf  # PyMuPDF (a.k.a. fitz) - free, local PDF text/table extraction
from openai import OpenAI

from cncpal_common import (CUTTING_DATA_KEY, ToolCatalogExtraction, get_supabase, require_env,
                           tool_to_cutting_row, upsert_rows)

# =====================================================================
# INGESTION ENGINE
# =====================================================================
class ToolIngestionPipeline:
    def __init__(self):
        self.openai_client = instructor.from_openai(OpenAI(api_key=require_env("OPENAI_API_KEY")))
        self.supabase = get_supabase()

    def extract_pages_from_pdf(self, file_path: str) -> List[str]:
        """Extract each page locally with PyMuPDF: tables as markdown, then the page text.

        Text only, by design: embedded images are never extracted, OCR'd or sent anywhere.
        Pages whose content is only images (e.g. a scanned or pictured speeds/feeds chart)
        are skipped and listed at the end.
        """
        print(f"\n[Stage 1] Extracting text from '{file_path}' with PyMuPDF (text only)...")
        pages: List[str] = []
        image_only_pages: List[int] = []
        with pymupdf.open(file_path) as doc:
            for page in doc:
                parts = [f"## Page {page.number + 1}"]
                try:
                    for table in page.find_tables().tables:
                        md = table.to_markdown()
                        if md.strip():
                            parts.append(md)
                except Exception as e:
                    print(f"   (table detection failed on page {page.number + 1}: {e})")
                # sort=True orders text blocks top-to-bottom, left-to-right
                text = page.get_text("text", sort=True)
                if text.strip():
                    parts.append(text)
                if len(parts) > 1:
                    pages.append("\n\n".join(parts))
                elif page.get_images():
                    image_only_pages.append(page.number + 1)
        print(f"   Extracted {len(pages)} page(s) with text.")
        if image_only_pages:
            print(f"   Skipped image-only page(s) (no text to extract): {image_only_pages}")
        return pages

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
        print(f"[Stage 3] Saving {len(extraction.tools)} tools to Supabase...")
        rows = [tool_to_cutting_row(t, source=self.source) for t in extraction.tools]
        upsert_rows(self.supabase, "cutting_data", rows, CUTTING_DATA_KEY)

    def run_pipeline(self, pdf_path: str, max_chunk_chars: int = 6000):
        self.source = os.path.basename(pdf_path)
        pages = self.extract_pages_from_pdf(pdf_path)
        if not pages:
            print("Aborted: No text extracted from the PDF (it may be scanned images and need OCR).")
            return

        # Group whole pages into chunks so a table is never split across LLM calls.
        print("[Stage 2] Grouping pages into chunks...")
        chunks: List[str] = []
        current = ""
        for page_text in pages:
            if current and len(current) + len(page_text) > max_chunk_chars:
                chunks.append(current)
                current = ""
            current = f"{current}\n\n{page_text}" if current else page_text
        if current:
            chunks.append(current)

        for idx, chunk in enumerate(chunks):
            print(f"--> Processing chunk {idx + 1} of {len(chunks)}...")
            try:
                structured_data = self.parse_with_llm(chunk)
                if structured_data.tools:
                    self.save_to_supabase(structured_data)
            except Exception as e:
                print(f"⚠️ Chunk {idx + 1} skipped: {str(e)}")

# =====================================================================
# EXECUTION
# =====================================================================
if __name__ == "__main__":
    import sys

    # Usage: python ingest.py [path/to/catalog.pdf]
    catalog_pdf = sys.argv[1] if len(sys.argv) > 1 else "sandvik_coromill_brochure.pdf"

    if os.path.exists(catalog_pdf):
        ToolIngestionPipeline().run_pipeline(catalog_pdf)
    else:
        print(f"Missing PDF: '{catalog_pdf}'. Usage: python ingest.py path/to/catalog.pdf")
