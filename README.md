# CNCpal

Cutting tool speeds and feeds, stored in Supabase.

## Tables (see `supabase/migrations/`)
- `inserts`: which insert (ISO / ordering code) is sold in which grade, per ISO material group (P M K N S H), marked recommended or complementary.
- `cutting_data`: recommended cutting speed (Vc, m/min) per grade and workpiece material, at a min/mid/max feed (fn, mm/rev).
- `insert_cutting_data` (view): speeds and feeds for each insert, joining the two on brand, grade, ISO group and application.
- `cutting_tools_legacy_20261124`: the old GPT-extracted rows. Many values are wrong; don't use them.

The database rejects cutting speeds outside 0–3500 m/min and feeds outside 0–3 mm/rev.

## Setup
```bash
cp .env.example .env   # fill in SUPABASE_KEY (and OPENAI_API_KEY for ingest.py)
pip install -r requirements.txt
```

## Loading data
| Source | Command | Cost |
|---|---|---|
| Sandvik Coromant ordering catalog PDF | `python load_sandvik.py catalog.pdf "Turning tools C-2900-27 (2023)"` | free, no LLM |
| Hand-entered CSV (e.g. Widia's online tool) | `python import_csv.py tools.csv` (template: `templates/cutting_tools_template.csv`) | free |
| Other text PDF catalogs | `python ingest.py catalog.pdf` | GPT-4o |

Add `--dry-run` to `load_sandvik.py` or `import_csv.py` to preview without writing.
Only page text is read; images are never extracted or sent anywhere. Catalog PDFs are large, so keep them out of git.
