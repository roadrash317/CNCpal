# CNCpal web app

A small web app on the CNCpal database: plain HTML, CSS and JavaScript, no build step.

| Screen | URL | Database functions |
|---|---|---|
| Search (materials and tool codes together) | `#/?q=4140` | `search_all`, `search_materials` |
| Material overview (every brand's starting speeds per operation, and a brand comparison: each brand's suggested cutter per operation with catalog values beside CNCpal's machinability estimate) | `#/m/1.7225` | `search_materials`, `material_overview`, `brand_comparison` |
| Speeds & feeds (filter by operation, tool diameter, brand, estimates) | `#/m/1.7225/speeds?app=DRILLING&dia=10` | `material_recommendations` |
| Best picks (each brand's best grades and chipbreakers, one overall pick; or each brand's inserts for a shape and size) | `#/m/1.7225/best?app=MILLING`, `#/m/1.0503/best?code=CNMG 12 04 08&cut=medium` | `best_picks`, `best_inserts_for_code` |
| Any of the above for hardened material (Condition chips on steels and cast irons) | `#/m/1.7225?hrc=55`, `#/m/1.7225/best?app=MILLING&hrc=60` | the same functions with `p_hrc` |
| Tool lookup (any tool, any material, catalog feed window) | `#/t/Sandvik Coromant/CNMG 12 04 08-PM?m=1.7225` | `search_tools`, `tool_speeds`, `tool_feed_window` |

Header switches: material names in AISI / EN / W.-Nr. / UNS / JIS, and metric / imperial units (remembered per browser).

## Setup
1. Put the project's **anon public** key in `config.js` (Supabase dashboard > Project Settings > API > Project API keys > `anon` `public`). It is meant to be public: it can only call the read-only query functions above; the tables stay closed.
2. Publish: in the GitHub repository, Settings > Pages > Build and deployment > Source: **GitHub Actions**. The `Publish app` workflow then publishes `app/` on every push to `main` that changes it, at `https://<owner>.github.io/<repo>/`.

To try it locally: `python3 -m http.server --directory app 8000`, then open http://localhost:8000.

## Notes
- Machinability estimates (`brand_comparison`, `machinability_estimates`) are never catalog values. They scale the speeds a brand prints for a grade on its other material groups by machinability % (C45 / 1045 = 100), and the app labels them "Estimated as calculated by CNCpal's material machinability coefficient and not in the catalog." Where the brand lists the material, `brand_comparison` calibrates them to the brand's catalog speeds for its other grades on it and holds an estimate shown beside a catalog value within 30 m/min of it.
- All text from the database is set as text, never as HTML.
- Colors are CSS variables at the top of `style.css`, so a dark shop-floor scheme can be dropped in later.
