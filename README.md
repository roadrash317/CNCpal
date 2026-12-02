# CNCpal

Cutting tool speeds and feeds, stored in Supabase.

## Tables (see `supabase/migrations/`)
- `inserts`: which insert (ISO / ordering code) is sold in which grade, per ISO material group (P M K N S H), marked recommended or complementary.
- `cutting_data`: recommended cutting speed (Vc, m/min) per grade and workpiece material, at a min/mid/max feed.
  - `feed_type` says what the feed columns hold: `fn` = mm/rev (turning, drilling), `hex` = max chip thickness in mm (milling), `fz` = mm/tooth.
  - `values_paired`: `true` means each speed belongs to its feed (turning, milling); `false` means independent min / recommended / max values (drilling).
  - `operation` (e.g. `large engagement`, `< 6 x DC`), `tool_family` (e.g. `CoroDrill 870`) and `dc_min_mm`/`dc_max_mm` (drill diameter range) qualify the row.
  - Aluminium/non-ferrous rows may give one start speed valid over a range; the range is in `modifiers.vc_range_m_min`.
  - Drilling rows: one row per material x grade x drill-diameter range (`dc_min_mm`-`dc_max_mm`); `operation` holds the drill length and insert variant/geometry (e.g. `4-5xD; 4xD, -L5W`). For CoroDrill 880 the grade is the peripheral insert; the central insert is always GC1044 (`modifiers.grade_note`). For DS20, `fn_mid_mm_rev` is the middle of the feed range, which the catalog gives as the recommended start. Coromant U rows say which insert position (peripheral/central) and choice (first choice/complementary) the grade is for. Trepanning tables print some values in merged cells; a value floating between rows is applied only to the rows of the same material category that have none of their own.
- `insert_cutting_data` (view): speeds and feeds for each insert, joining the two on brand, grade, ISO group and application. For drill inserts it also matches the drill diameter (`inserts.dc_min_mm`/`dc_max_mm`: the exact DC of a CoroDrill 870 tip, or the diameters whose drill bodies take that insert size) and the insert geometry/variant (`modifiers.geometries` vs the insert's chipbreaker).
- `insert_feed_ranges`: the feed (mm/rev) and depth-of-cut (mm) range each catalog prints for an insert geometry (Kennametal: one row per chipbreaker, e.g. MG-FW) or for each insert (ISCAR: e.g. CNMG 120408-M3P, with the grades it is sold in). `fn_start_mm_rev` / `ap_start_mm` are filled only where a catalog prints a starting value; Kennametal prints ranges only and advises the centre 60% of the feed range (`start_note`). The app reads it through `insert_ranges(brand, query)`, which returns the middle of the range as the start and `start_printed = false` when no start is printed.
- `cutting_tools_legacy_20261124`: the old GPT-extracted rows. Many values are wrong; don't use them.

Data is stored in metric. The `insert_cutting_data` view also has imperial columns calculated from it: `vc_*_sfm` (SFM), `feed_*_in` (in/rev for `fn`, inches of chip thickness for milling `hex`, in/tooth for `fz`), `ap_in`, `corner_radius_in` and drill diameters in inches.

The database rejects cutting speeds outside 0–3500 m/min and feeds outside 0–5 mm/rev. The loaders also reject speeds that don't fall smoothly with feed (catalog misprints such as `385-315-20`) and leave out any table they can't map to grade columns or ISO groups exactly, with a warning, rather than guess.

## Materials across brands
Each brand groups workpiece materials its own way (Sandvik MC/CMC codes, Kennametal P0–H4 groups, Seco SMG groups, ISCAR groups 1–41 based on VDI 3323), and they don't always agree on the ISO letter (e.g. ferritic stainless is M for Sandvik and P for Kennametal). Every brand's catalog lists materials by German Werkstoffnummer (W.-Nr.), which is the common key. ISCAR's list puts some materials in two groups, one per condition (C45 annealed = 2, quenched and tempered = 3):
- `materials`: one row per W.-Nr. with its names in other standards (DIN/EN, AISI/SAE, UNS, JIS, BS, SS, AFNOR, UNI, UNE); `search_text` finds it by any of them (`4140`, `42crmo4`, `scm440`).
- `material_codes`: each brand's code(s) for the material; `brand_material_groups`: brand group descriptions.
- `material_cutting_data` (view): every brand's speeds and feeds for a real material.

```bash
python load_materials.py --sandvik sandvik_turning.pdf --kennametal kennametal_vol2.pdf --seco seco_turning.pdf
```

Then compute the derived layers. Re-run both after loading new cutting data or materials:
```bash
python infer_material_codes.py   # layer 1: a brand's group for materials its own list leaves out (flagged inferred)
python map_old_smg.py            # Seco's older numeric groups (Niagara's SMG1-22) linked via today's SMG codes (crosswalk)
python map_hertel_materials.py   # Hertel's material classes linked via ISCAR's VDI 3323 groups / named alloys (crosswalk)
python machinability.py          # layer 2: machinability % and grade fit %
```
- **Machinability %** (`material_machinability`, view `material_machinability_chart`): cutting speed relative to C45 / 1045 (W.-Nr. 1.0503 = 100). It is the median across brands, and each brand's value comes from comparing its groups against the reference group in the same tool context. Soft and hardened (ISO H) conditions get separate values. `spread_pct` shows how far the brands disagree. WIDIA's material groups are copied from Kennametal's, so the two brands always put a material in the same group; their speeds are separate, but the median can lean toward Kennametal's grouping and `spread_pct` can understate disagreement.
- **Grade fit %** (`grade_fit`): for each brand, material group and application, each grade's recommended speed relative to the fastest grade (best = 100). It ranks grades by speed only, not by toughness or cost.
- Both appear in `material_cutting_data` as `machinability_pct` and `grade_fit_pct`.

## Setup
```bash
cp .env.example .env   # fill in SUPABASE_KEY (and OPENAI_API_KEY for ingest.py)
pip install -r requirements.txt
```

## Loading data
| Source | Command | Cost |
|---|---|---|
| Sandvik Coromant ordering catalog PDF (turning, milling, drilling: CoroDrill 870 / 880 / DS20, Coromant U, trepanning). The 2026 catalogs (Indexable milling 26.2, Solid round tools 26.1, Parting and grooving 26.1, Latest cutting tools 24.2–26.2) print no cutting speeds, only which grades each insert or tool is sold in (● first choice → `recommended`, ○ good choice → `complementary`); the application comes from the page header. Load older catalogs first so the newest recommendation wins. The Solid round tools catalog C-2900-25 (2020) adds speeds and feeds for solid tools (`sandvik_solid.py`): CoroMill Plura / 316 end mills (feed per tooth per cutter diameter, one row per engagement ae/ap), Plura thread mills, CoroDrill 860 / 861 / 862 / 400 / 430 (min-start-max speed and feed per drill diameter), CoroTap (speed per thread depth; feed = pitch) and CoroReamer 435 / 835 (speed, feed and stock per diameter band). Where a table prints no grade the tool family is the grade (`modifiers.grade_note`); CoroDrill 860-PM (GC4234) and the tap grades (B110, C145, ...) are real grades. Load it with `--skip-inserts` so its 2020 grade lists don't overwrite the 2026 ones. Also read: CoroDrill 863 (composite stacks; the ISO letter is the material code and the 863 tool code or resin type the operation), CoroDrill 452, and CoroDrill product brochures with a "Cutting data recommendations" table (e.g. 860-MM, C-1040-342), whose grade comes from the tool the brochure names (M2BM). The CoroMill Dura catalog (2024) uses the same milling layout (feed codes per engagement, fz per diameter); its fz adjustments ("+20 % fz for 1.5 x D end mills") are kept in `modifiers.adjustments`, and a finishing column that prints fz itself is stored without a diameter. CoroMill Plura product folders (ball nose C-1040-337, lollipop C-1040-350, barrel C-1040-368): semi-finishing fz is printed as a fraction of DC ("0.004 x DC") and stored per diameter the folder sells (`modifiers.fz_x_dc`); the finishing fz range applies to all diameters; the grades (R2AH, T2CH) come from the folder's assortment pages. Tap columns headed by a tap line or tool codes keep them in `modifiers.tap_lines` (the view matches only taps whose code starts with one); where such a column prints no grade (CoroTap 100 / 400, T200-SD/SM) the loader gives it the grades the inserts table sells that line in, so load the newer catalogs' inserts first | `python load_sandvik.py catalog.pdf "Turning tools C-2900-27 (2023)"` | free, no LLM |
| Kennametal catalogs (Vol. 2 rotating tools: end mills, solid and indexable drills; Vol. 1 turning: starting speeds for turning, grooving and threading; Innovations: turning speed tables, end mills) | `python load_kennametal.py catalog.pdf "Kennametal Master Catalog 2018 Vol. 1 Turning Tools (metric)"` | free, no LLM |
| Seco Tools catalogs (turning; milling; holemaking: solid and indexable drills, reamers, boring speed ranges; Solid End Mills: per-tool tables with fz per cutter diameter and vc target (min-max) per SMG, checked against the inch line, plus the Minimaster heads, which use the milling layout; Niagara Cutter solid milling catalog 2023 (US): inch data converted to metric, each rpm checked against speed and diameter, material groups are Seco's older numeric SMG 1-22 stored as SMG1 ... SMG22 (sub-groups such as SMG7a kept), diamond-tool tables keep the material name (GRAPHITE, CFRP ...); Threading 2026 SN2: tapping speeds per tap type, Threadmaster / 396 / 335 thread milling fz and vc, thread turning and MDT speeds per grade, every value checked against its inch partner). Catalogs: secotools.com > Seco Tools Interactive Catalogs (iPaper, "Download PDF file") | `python load_seco.py --turning t.pdf --milling m.pdf --holemaking h.pdf --endmills e.pdf --niagara n.pdf --threading th.pdf` | free, no LLM |
| WIDIA Master Catalog (indexable milling starting speeds, solid end mills, turning starting speeds) | `python load_widia.py catalog.pdf "WIDIA Master Catalog 2022 (metric)"` | free, no LLM |
| ISCAR catalogs (material groups and W.-Nr. list; speed-by-grade user-guide tables for turning, grooving, parting, threading, milling; drill tables with speed and feed per drill diameter, merged cells read from the table rules; reamers: H-REAM, RM-MTR, BAYO T-REAM heads; solid carbide, barrel and thread mill end mills; taps: speed per tap type, application TAPPING; face grooving: speed and feed per tool line; CBN / PCD / ceramic recommendations, whose material categories are mapped to ISCAR groups in `iscar_superhard.CATEGORY_GROUPS` — a project mapping, kept with each row as `modifiers.material_category`). `load_iscar.py` replaces all ISCAR cutting rows on each run. Pass the catalogs in order of preference: a table repeated in a later catalog is skipped | `python load_iscar.py turning_1.pdf turning_2.pdf milling.pdf ...` | free, no LLM |
| Feed and depth-of-cut range per insert geometry (Kennametal "Chip Control Geometries" pages) or per insert (ISCAR "Recommended Machining Data" columns) → `insert_feed_ranges` | `python load_insert_ranges.py --kennametal vol1_turning.pdf --iscar TURNING_CATALOG_part_1.pdf` | free, no LLM |
| Hertel (MSC Industrial) HSS & cobalt drill sell sheet: "Hertel Drill Speeds and Feeds" (SFPM per material for HSS 118° and cobalt 135° drills by coating; IPR by drill diameter), converted to metric. Hertel prints no material codes, so the material description is the code; `map_hertel_materials.py` links the classes to W.-Nr. materials | `python load_hertel.py hertel-drills.pdf` | free, no LLM |
| Hand-entered CSV (e.g. Widia's online tool) | `python import_csv.py tools.csv` (template: `templates/cutting_tools_template.csv`) | free |
| Other text PDF catalogs | `python ingest.py catalog.pdf` | GPT-4o |

Add `--dry-run` to `load_sandvik.py` or `import_csv.py` to preview without writing.
Only page text is read; images are never extracted or sent anywhere. Catalog PDFs are large, so keep them out of git. They are kept in Google Drive; `catalogs.csv` lists each one (brand, Drive ID, size, loader command) and `python fetch_catalogs.py OUT_DIR [brand ...]` downloads them.
