/* CNCpal web app: search -> material overview -> speeds & feeds or best picks per brand, and tool lookup.
 * Plain JavaScript, no build step. Data comes from the Supabase query functions (search_all,
 * search_materials, material_overview, material_recommendations, tool_speeds, tool_feed_window,
 * best_picks, best_inserts_for_code; each takes p_hrc for a hardened condition, ?hrc= in the URL)
 * through the REST endpoint /rest/v1/rpc/<function>, with the anon key from config.js.
 * All text from the database is set with textContent (never as markup).
 */
(function () {
  "use strict";
  const CFG = window.CNCPAL_CONFIG || {};
  const view = document.getElementById("view");

  // ---------- settings (per browser) ----------
  const settings = { std: "aisi", inch: false };
  try {
    const s = JSON.parse(localStorage.getItem("cncpal.settings") || "{}");
    if (s.std) settings.std = s.std;
    if (typeof s.inch === "boolean") settings.inch = s.inch;
    if (s.theme === "light") settings.theme = "light";
  } catch (e) { /* storage blocked: defaults */ }
  function saveSettings() {
    try { localStorage.setItem("cncpal.settings", JSON.stringify(settings)); } catch (e) { /* ignore */ }
  }

  // ---------- helpers ----------
  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v == null || v === false) continue;
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else if (k.startsWith("on")) el.addEventListener(k.slice(2).toLowerCase(), v);
      else if (k === "style") el.setAttribute("style", v);
      else el.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) {
      if (kid == null || kid === false) continue;
      el.appendChild(typeof kid === "string" || typeof kid === "number" ? document.createTextNode(String(kid)) : kid);
    }
    return el;
  }
  const APPS = {
    "GENERAL TURNING": "General turning", "MILLING": "Milling", "DRILLING": "Drilling",
    "PARTING AND GROOVING": "Parting & grooving", "THREAD TURNING": "Thread turning",
    "REAMING": "Reaming", "BORING": "Boring", "TAPPING": "Tapping"
  };
  const BRAND_SHORT = { "Sandvik Coromant": "Sandvik", "Seco Tools": "Seco", "Widia": "WIDIA" };
  const brandShort = (b) => BRAND_SHORT[b] || b;
  // each brand's catalog download page, for "Click for source"
  const CATALOG_URL = {
    "Sandvik Coromant": "https://www.sandvik.coromant.com/en-us/downloads",
    "Seco Tools": "https://www.secotools.com/article/85178",
    "Kennametal": "https://www.kennametal.com/us/en/resources/catalogs-literature.html",
    "Widia": "https://www.widia.com/us/en/resources/catalogs-literature.html",
    "ISCAR": "https://www.iscar.com/en-hq/catalog",
    "Ingersoll": "https://www.ingersoll-imc.com/catalogs",
    "Walter": "https://www.walter-tools.com/en-us/search/downloads?r=%7B%22TibpContentSource%22:%5B%22Downloads%22%5D,%22TibpMetadataLanguage%22:%5B%22en-us%22%5D%7D",
    "Hertel": "https://www.mscdirect.com/products/hertel-products",
  };
  // the published name of each catalog stored under a file name (the database keeps the loader's file name)
  const CATALOG_TITLE = {
    "c-2900-27.pdf": "Turning tools catalogue C-2900-27", "c-2900-25.pdf": "Solid round tools catalogue C-2900-25",
    "c-2900-29.pdf": "Rotating tools catalogue C-2900-29", "kmt_vol1_turning.pdf": "Master Catalog 2018 Vol. 1 Turning Tools",
    "seco_turning_2026_2.pdf": "Turning catalog 2026.2", "GB-Turning-20262pdf.pdf": "Turning catalog 2026.2",
    "seco_milling_2026_sn2.pdf": "Milling catalog 2026.2", "GB-Milling-20262pdf.pdf": "Milling catalog 2026.2",
    "seco_holemaking_2026_sn2.pdf": "Holemaking catalog 2026.2", "GB-Holemaking-2026SN2.pdf": "Holemaking catalog 2026.2",
    "GB-SolidEndMills-20262pdf.pdf": "Solid End Mills catalog 2026.2", "GB-Threading-2026SN2.pdf": "Threading catalog 2026.2",
    "Navigator_-_Niagara_Cutter_Solid_Milling_Catalog_-_2023.pdf": "Niagara Cutter Navigator solid milling catalog 2023",
    "THREADING-CATALOG.pdf": "Threading catalog", "HOLE_MAKING_CATALOG.pdf": "Hole Making catalog",
    "MULTI_MASTER_INDEXABLE_SOLID.pdf": "Multi-Master catalog", "ALUMINUM_MACHINING.pdf": "Aluminum Machining catalog",
    "TURNING_CATALOG_part_1.pdf": "Turning catalog", "TURNING_CATALOG_part_2.pdf": "Turning catalog",
    "DEEP_DRILLING_CATALOG_mm.pdf": "Deep Drilling catalog", "MILLING_CATALOG.pdf": "Milling catalog",
    "BARREL_CATALOG.pdf": "Barrel catalog", "CBN_PCD_CERAMIC_catalog_71.pdf": "CBN, PCD & Ceramic catalog",
    "Miniature_Parts_Catalog_part_1.pdf": "Miniature Parts catalog", "Miniature_Parts_Catalog_part_2.pdf": "Miniature Parts catalog",
    "hertel-drills.pdf": "drills catalog", "hertel_tech_info taps.pdf": "taps technical information",
    "MSC044_Hertel_243_010213_1a_Solid-milling.pdf": "solid milling catalog", "HertelNotch and Turning Inserts.pdf": "Notch and Turning Inserts catalog",
  };
  function catalogTitle(brand, source) {
    if (!source) return "";
    if (CATALOG_TITLE[source]) return `${brandShort(brand)} ${CATALOG_TITLE[source]}`;
    if (!/\.pdf$/i.test(source)) return source;   // already the catalog's published name
    const t = source.replace(/\.pdf$/i, "").replace(/[-_ ]*(pdf)?_?\((en-[a-z]{2}|en_gb)\)/gi, "").replace(/-screen.*$/i, "").replace(/_/g, " ").trim();
    const bs = brandShort(brand);
    return t.toLowerCase().startsWith(bs.toLowerCase()) ? bs + t.slice(bs.length) : `${bs} ${t}`;
  }
  // "Information obtained from Sandvik's catalog. Click for source"; the catalog's name and page in the tooltip
  function srcNote(brand, source, page) {
    const url = CATALOG_URL[brand];
    const where = source ? `${catalogTitle(brand, source)}${page ? ", PDF page " + page : ""}` : "";
    return h("span", { class: "small muted src-note", title: where || null },
      `Information obtained from ${brandShort(brand)}'s catalog.`,
      url ? [" ", h("a", { href: url, target: "_blank", rel: "noopener", title: where ? `Brand catalog page. Look for ${where}` : null, text: "Click for source" })] : null);
  }
  // Every brand in the database, so each one can be chosen even for an operation it has no data for
  const ALL_BRANDS = ["Sandvik Coromant", "Seco Tools", "Kennametal", "ISCAR", "Widia", "Walter", "Ingersoll", "Hertel"];
  const NO_TOOLS = "No tools are available for this type of machining.";
  const allBrands = (have) => [...ALL_BRANDS, ...[...have].filter((b) => !ALL_BRANDS.includes(b)).sort()];

  // Low-carbon and Ti / Nb-stabilized stainless variants take their base grade's group
  // (SIBLINGS in infer_material_codes.py; stored with method "crosswalk").
  const BASE_GRADE = {
    "1.4306": ["304", "1.4301"], "1.4307": ["304", "1.4301"], "1.4541": ["304", "1.4301"], "1.4550": ["304", "1.4301"],
    "1.4878": ["321", "1.4541"], "1.4404": ["316", "1.4401"], "1.4571": ["316", "1.4401"], "1.4580": ["316", "1.4401"],
    "1.4432": ["316 (2.5–3 % Mo)", "1.4436"], "1.4435": ["316 (2.5–3 % Mo)", "1.4436"],
  };
  const estNote = (brand, mname, wnr, rows) => {
    const b = brandShort(brand), base = BASE_GRADE[wnr];
    const crosswalk = rows.filter((r) => r.code_inferred).every((r) => r.code_method === "crosswalk");
    if (base && crosswalk)
      return `${b}'s catalog doesn't list ${mname} by name; CNCpal uses the group of ${base[0]} (W.-Nr. ${base[1]}), ` +
        `which ${b} does list: low-carbon and stabilized variants cut alike. Treat these numbers as a starting point.`;
    if (crosswalk)
      return `${b}'s catalog doesn't list ${mname} by name; CNCpal matched it to one of the brand's groups from the brand's own ` +
        "group descriptions and related grades. Treat these numbers as a starting point.";
    return `${b}'s catalog doesn't list ${mname} by name; CNCpal placed it in one of the brand's groups from the other brands' groups. Treat these numbers as a starting point.`;
  };
  // Condition (?hrc=…): steels can be shown quenched and tempered (30, 35 HRC) or hardened (45-65 HRC), cast irons
  // hardened, titanium aged (?hrc=38 stands for "aged"). Each brand's speeds then come from its group for that
  // condition (material_links in the database); Seco's groups are by kind of steel.
  const STEELS = new Set(["unalloyed", "free_cutting", "low_alloy", "high_alloy", "cast_steel", "stainless_ferritic_martensitic"]);
  const IRONS = new Set(["gray_iron", "nodular_iron", "malleable_iron", "cgi_iron"]);
  const AGED = 38;
  const stepsFor = (fam) => STEELS.has(fam) ? [30, 35, 45, 50, 55, 60, 65] : IRONS.has(fam) ? [45, 50, 55, 60, 65]
    : fam === "titanium" ? [AGED] : [];
  const HARDENABLE = { has: (fam) => stepsFor(fam).length > 0 };
  const ALL_STEPS = [30, 35, AGED, 45, 50, 55, 60, 65];
  const hrcOf = (q) => { const v = +(q && q.get("hrc")); return ALL_STEPS.includes(v) ? v : null; };
  const condLabel = (hrc) => hrc === AGED ? "aged" : `${hrc} HRC`;
  const condTitle = (hrc) => hrc ? `, ${condLabel(hrc)}` : "";
  const withHrc = (url, hrc) => hrc ? url + (url.includes("?") ? "&" : "?") + "hrc=" + hrc : url;
  function conditionBar(m, hrc, pick) {
    if (!m || !HARDENABLE.has(m.family)) return null;
    // one dropdown instead of a row of buttons per hardness step
    const sel = h("select", { id: "cond" }, [null, ...stepsFor(m.family)].map((v) =>
      h("option", { value: v == null ? "" : String(v), text: v === AGED ? "Aged (STA)" : v ? `${v} HRC` : "As supplied" })));
    sel.value = hrc == null ? "" : String(hrc);
    sel.addEventListener("change", () => pick(sel.value === "" ? null : (isNaN(+sel.value) ? sel.value : +sel.value)));
    return h("div", { class: "field" }, h("label", { for: "cond", class: "label", text: "Condition" }), sel);
  }
  const hardNote = (hrc) => !hrc ? null : h("p", { class: "small muted", style: "margin:0;max-width:880px",
    text: hrc === AGED
      ? "Aged (solution treated and aged): each brand's speeds come from its group for aged titanium where it prints one (Sandvik, ISCAR, WIDIA, Ingersoll); other brands' titanium groups cover both conditions."
      : hrc < 40
      ? `Quenched and tempered to about ${hrc} HRC: each brand's speeds come from its group for hardened-and-tempered steel at that hardness (Seco: its group for this kind of steel, which runs to Rm 1200 MPa).`
      : `Hardened to ${hrc} HRC: each brand's speeds come from its group for hardened material at that hardness (Seco: its group for this kind of steel). Brands print hardened speeds mostly for CBN, ceramic and hard-milling grades, so fewer tools appear.` });
  const STD_LABEL = { aisi: "AISI / SAE", en: "EN / DIN", wnr: "W.-Nr.", uns: "UNS", jis: "JIS" };
  const vc = (m) => m == null ? null : (settings.inch ? Math.round(m * 3.28084) : Math.round(m));
  const vcUnit = () => settings.inch ? "SFM" : "m/min";
  const len = (mm, dp) => mm == null ? null : (settings.inch ? (mm / 25.4).toFixed(dp == null ? 3 : dp).replace(/^0\./, ".") : String(Math.round(mm * 100) / 100));
  const lenUnit = () => settings.inch ? "in" : "mm";
  // ANSI insert codes give the corner radius in 1/64 in (CNMG 431: 1 = 1/64 in = 0.4 mm), ISO codes in 1/10 mm (CNMG 120404)
  const ANSI_RADIUS = { 0.2: ["0.5", "1/128"], 0.4: ["1", "1/64"], 0.8: ["2", "1/32"], 1.2: ["3", "3/64"], 1.6: ["4", "1/16"],
    2.4: ["6", "3/32"], 3.2: ["8", "1/8"] };
  const radiusText = (mm) => {
    const a = ANSI_RADIUS[+mm];
    if (settings.inch) return a ? `${a[1]} in (${len(+mm, 3)}) · ANSI ${a[0]}` : `${len(+mm, 3)} in`;
    return a ? `${+mm} mm · ANSI ${a[0]}` : `${+mm} mm`;
  };
  function feed(x, type) {
    if (x == null) return null;
    if (settings.inch) return (x / 25.4).toFixed(4).replace(/^0\./, ".");
    return (+x).toFixed(type === "fn" && x >= 0.1 ? 2 : 3);
  }
  function feedUnit(type) {
    if (type === "fz") return settings.inch ? "in/tooth" : "mm/tooth";
    if (type === "hex") return settings.inch ? "in chip" : "mm chip";
    return settings.inch ? "in/rev" : "mm/rev";
  }
  const nf = (n) => Number(n).toLocaleString("en-US");
  function family(f) {
    return (f || "").replace(/_/g, " ").replace("stainless ferritic martensitic", "ferritic / martensitic stainless");
  }
  // materials without a W.-Nr. are keyed by their EN designation (ADI), UNS number (beta Ti, A390) or NM- name (non-metals)
  const wnrOf = (m) => (/^[0-3]\.\d{4}$/.test(m.wnr || "") ? m.wnr : "");
  function matName(m) {
    const by = { aisi: m.aisi_sae, en: m.din_en, wnr: wnrOf(m), uns: m.uns, jis: m.jis };
    if (by[settings.std]) return { name: by[settings.std], label: STD_LABEL[settings.std] };
    if (m.trade_name) return { name: m.trade_name, label: "trade name" };
    if (m.din_en) return { name: m.din_en, label: "EN / DIN" };
    return { name: m.wnr, label: wnrOf(m) ? "W.-Nr." : "designation" };
  }

  // machinability % against C45 / 1045: easier materials score above 100 (aluminium ~300 %); shown as "100%+"
  // with the true value in the note, while sorting and estimates keep using the real number
  const ofRef = (v) => v > 100 ? `machines like ${Math.round(v)}% compared to C45 / 1045` : "of C45 / 1045";
  const machPct = (v) => v == null ? "—" : v > 100 ? "100%+" : Math.round(v) + "%";

  // heavy calls (one per brand and page on the speeds view) run a few at a time: all at once they crowd the
  // database and some run past its statement timeout
  const slots = { free: 3, wait: [] };
  async function limited(job) {
    if (slots.free > 0) slots.free--; else await new Promise((res) => slots.wait.push(res));
    try { return await job(); } finally { const next = slots.wait.shift(); if (next) next(); else slots.free++; }
  }
  const isTimeout = (e) => /statement timeout|57014/.test(e.message);
  // a call cancelled by the statement timeout is tried twice more after a pause: it is usually load, not the query
  // summaries the database keeps once worked out (page_cache): same answer, one row read after the first ask
  const CACHED_FN = { material_overview: "material_overview_c", best_picks: "best_picks_c", brand_comparison: "brand_comparison_c" };
  // answers already fetched in this visit: going back to a page, or a page asking what the last one did, is instant
  const memo = new Map();
  function api(fn, params, offset) {
    const key = fn + "|" + JSON.stringify(params || {}) + "|" + (offset || 0);
    if (memo.has(key)) return memo.get(key);
    const p = apiRetry(CACHED_FN[fn] || fn, params, offset);
    memo.set(key, p);
    p.catch(() => memo.delete(key));        // a failed call is asked again next time
    if (memo.size > 300) memo.delete(memo.keys().next().value);
    return p;
  }
  async function apiRetry(fn, params, offset) {
    for (let tries = 0; ; tries++) {
      try { return await apiOnce(fn, params, offset); }
      catch (e) { if (!isTimeout(e) || tries >= 2) throw e; await new Promise((res) => setTimeout(res, 1500 * (tries + 1))); }
    }
  }
  async function apiOnce(fn, params, offset) {
    const r = await fetch(`${CFG.supabaseUrl}/rest/v1/rpc/${fn}` + (offset ? `?offset=${offset}` : ""), {
      method: "POST",
      // a legacy anon key is a JWT and also goes in Authorization; a publishable key (sb_publishable_...) only in apikey
      headers: Object.assign({ "Content-Type": "application/json", apikey: CFG.anonKey },
        /^eyJ/.test(CFG.anonKey) ? { Authorization: `Bearer ${CFG.anonKey}` } : {}),
      body: JSON.stringify(params || {})
    });
    if (!r.ok) {
      let msg = `${r.status}`;
      try { const j = await r.json(); msg = j.message || msg; } catch (e) { /* not json */ }
      throw new Error(msg);
    }
    return r.json();
  }
  // replaceChildren() would print a null or false argument as text: drop them
  function setView(...kids) { view.replaceChildren(...kids.flat().filter((k) => k != null && k !== false)); }
  function showError(where, err) {
    where.replaceChildren(h("div", { class: "error", role: "alert" }, isTimeout(err)
      ? "The CNCpal database is busy and took too long to answer. Wait a moment, then reload."
      : ["Couldn't reach the CNCpal database (", err.message, "). Check your connection and the key in config.js, then reload."]));
  }


  // ---------- milling engagement ----------
  // Catalogs print milling data for set engagements: ae (width of cut) and ap (depth of cut), both as a
  // fraction of the cutter diameter D. engOf() reads a row's engagement from how each catalog stores it.
  const num = (t) => parseFloat(String(t).replace(",", "."));
  function engOf(op, m) {
    m = m || {};
    const o = (op || "").toLowerCase();
    let ae = m.ae_x_dc != null ? +m.ae_x_dc : m.ae_side_xD != null ? +m.ae_side_xD : m.ae_pct != null ? m.ae_pct / 100 : null;
    let ap = m.ap_x_dc != null ? +m.ap_x_dc : m.ap_side_xD != null ? +m.ap_side_xD : null;
    let x;
    if (ae == null && (x = o.match(/\bae\s*=?\s*([\d.,]+)\s*x\s*d/))) ae = num(x[1]);
    if (ae == null && (x = o.match(/\bae\s*=?\s*([\d.]+)\s*%\s*-\s*([\d.]+)\s*%/))) ae = (num(x[1]) + num(x[2])) / 200;
    if (ae == null && (x = o.match(/\bae\s*=?\s*([\d.]+)\s*%/))) ae = num(x[1]) / 100;
    if (ap == null && (x = o.match(/\bap\s*=?\s*([\d.,]+)\s*x\s*d/))) ap = num(x[1]);
    if (ae == null && /slot/.test(o)) ae = 1;
    const slotRule = m.slotting && m.ap_slot_xD != null ? { ap: +m.ap_slot_xD, factor: /20\s*%/.test(m.slotting) ? 0.8 : 1, text: m.slotting } : null;
    return { ae: isFinite(ae) ? ae : null, ap: isFinite(ap) ? ap : null, slotRule };
  }
  // Chip thinning: at ae < D/2 the chip is thinner than fz; k(a) = 2 * sqrt(a * (1 - a)) (a = ae / D).
  const thin = (a) => a >= 0.5 ? 1 : 2 * Math.sqrt(a * (1 - a));
  const ENG_PRESETS = [
    { label: "Slot", ae: 1, ap: 1 }, { label: "Side roughing", ae: 0.4, ap: 1 },
    { label: "Side finishing", ae: 0.05, ap: 1.5 }, { label: "High-speed / trochoidal", ae: 0.1, ap: 2 }
  ];
  const AE_STEPS = [0.02, 0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.75, 1];
  const AP_STEPS = [0.05, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5];
  const nearestIdx = (arr, v) => arr.reduce((bi, x, i) => Math.abs(Math.log(x / v)) < Math.abs(Math.log(arr[bi] / v)) ? i : bi, 0);

  /* For each group of rows that differ only by engagement (same brand, grade, table, material class and
   * diameter), keep the row printed nearest the chosen engagement. Each kept row gets:
   *   eng: the printed engagement, engNote: how it relates to the choice,
   *   feeds: the feeds to show, calc: a note when a feed is worked out (chip thinning, max chip
   *   thickness to fz, the catalog's slotting rule) rather than printed. */
  function applyEngagement(rows, R, target) {
    const groups = new Map(), loose = [];
    for (const r of rows) {
      const e = engOf(r.operation, r.modifiers);
      const isHex = R.feedType(r) === "hex";
      if (e.ae == null && e.ap == null && !isHex) { loose.push({ r, e }); continue; }
      const k = [r.brand, r.grade, r.tool_family, R.matCode(r), r.dc_min_mm, r.dc_max_mm].join("|");
      (groups.get(k) || groups.set(k, []).get(k)).push({ r, e });
    }
    const dist = (e) => (e.ae != null ? Math.abs(Math.log(e.ae / target.ae)) : 1.5) + 0.5 * (e.ap != null ? Math.abs(Math.log(e.ap / target.ap)) : 0.5);
    const out = [];
    for (const list of groups.values()) {
      // Kennametal / WIDIA print side milling and a slotting rule: offer the slotting variant as a candidate
      const cands = [];
      for (const c of list) {
        cands.push(c);
        if (c.e.slotRule) cands.push({ r: c.r, e: { ae: 1, ap: c.e.slotRule.ap, slot: c.e.slotRule } });
      }
      cands.sort((a, b) => dist(a.e) - dist(b.e));
      const best = cands[0], r = best.r, e = best.e;
      const fs = R.feeds(r);
      let feeds = fs, calc = "";
      if (R.feedType(r) === "hex") {
        feeds = fs.map((x) => x == null ? null : x / thin(target.ae));
        calc = `fz worked out from the printed max chip thickness at ae ${Math.round(target.ae * 100)} % (90° entering angle)`;
      } else if (e.slot) {
        feeds = fs.map((x) => x == null ? null : x * e.slot.factor);
        calc = `catalog rule for slotting: ${e.slot.text}`;
      } else if (e.ae != null && Math.abs(e.ae - target.ae) > 0.005 && (e.ae < 0.5 || target.ae < 0.5)) {
        const f = Math.min(thin(e.ae) / thin(target.ae), 4);
        feeds = fs.map((x) => x == null ? null : x * f);
        calc = `fz adjusted for chip thinning from the printed ae ${Math.round(e.ae * 100)} % to ${Math.round(target.ae * 100)} %${f >= 4 ? " (capped at 4×)" : ""}`;
      }
      const printed = [e.ae != null ? `ae ${+(e.ae * 100).toFixed(1)} %` : null, e.ap != null ? `ap ${e.ap} × D` : null].filter(Boolean).join(", ");
      const exact = e.ae != null && Math.abs(e.ae - target.ae) < 0.005 && (e.ap == null || Math.abs(e.ap - target.ap) < 0.01);
      out.push(Object.assign({}, r, { _feeds: feeds, _printedFeeds: fs, _calc: calc,
        _engNote: R.feedType(r) === "hex" ? "any engagement (max chip thickness table)" : (exact ? `printed for ${printed}` : `nearest printed: ${printed || "—"}`),
        _dist: dist(e) }));
    }
    for (const { r } of loose) out.push(Object.assign({}, r, { _feeds: R.feeds(r), _printedFeeds: R.feeds(r), _calc: "", _engNote: "no engagement given", _dist: 9 }));
    return out;
  }
  function engagementPanel(target, onChange) {
    const aeI = nearestIdx(AE_STEPS, target.ae), apI = nearestIdx(AP_STEPS, target.ap);
    const aeOut = h("output", { class: "mono", for: "ae", text: `${Math.round(AE_STEPS[aeI] * 100)} % of D` });
    const apOut = h("output", { class: "mono", for: "ap", text: `${AP_STEPS[apI]} × D` });
    const ae = h("input", { id: "ae", type: "range", min: "0", max: String(AE_STEPS.length - 1), step: "1", value: String(aeI) });
    const ap = h("input", { id: "ap", type: "range", min: "0", max: String(AP_STEPS.length - 1), step: "1", value: String(apI) });
    ae.addEventListener("input", () => { aeOut.textContent = `${Math.round(AE_STEPS[+ae.value] * 100)} % of D`; });
    ap.addEventListener("input", () => { apOut.textContent = `${AP_STEPS[+ap.value]} × D`; });
    const commit = () => onChange({ ae: AE_STEPS[+ae.value], ap: AP_STEPS[+ap.value] });
    ae.addEventListener("change", commit); ap.addEventListener("change", commit);
    return h("section", { class: "card engage", "aria-labelledby": "eng-h" },
      h("div", { class: "engage-head" }, h("h2", { id: "eng-h", text: "Engagement" }),
        (() => {      // presets in a dropdown; "Custom" when the sliders sit between them
          const cur = ENG_PRESETS.findIndex((p) => Math.abs(p.ae - target.ae) < 0.005 && Math.abs(p.ap - target.ap) < 0.01);
          const s = h("select", { id: "eng-preset", "aria-label": "Engagement preset" }, cur < 0 ? h("option", { value: "", text: "Custom" }) : null,
            ENG_PRESETS.map((p, i) => h("option", { value: String(i), text: p.label })));
          s.value = cur < 0 ? "" : String(cur);
          s.addEventListener("change", () => { const p = ENG_PRESETS[+s.value]; if (p) onChange({ ae: p.ae, ap: p.ap }); });
          return s;
        })()),
      h("div", { class: "sliders" },
        h("div", { class: "slider" }, h("label", { for: "ae", class: "label" }, "Width of cut ae ", aeOut), ae,
          h("div", { class: "scale small muted" }, h("span", { text: "2 %" }), h("span", { text: "50 %" }), h("span", { text: "100 % (slot)" }))),
        h("div", { class: "slider" }, h("label", { for: "ap", class: "label" }, "Depth of cut ap ", apOut), ap,
          h("div", { class: "scale small muted" }, h("span", { text: "0.05 × D" }), h("span", { text: "1 × D" }), h("span", { text: "5 × D" })))),
      h("p", { class: "small muted", style: "margin:0", text: "Each tool's row printed nearest this engagement is shown. Where the printed width of cut differs, the feed per tooth is adjusted for chip thinning (thinner cuts, higher fz) and marked as calculated; the speed stays as printed." }));
  }
  // row accessors for the two result shapes
  const R_REC = { feedType: (r) => r.feed_type, matCode: (r) => r.brand_material_code, feeds: (r) => [r.fn_min, r.fn_mid, r.fn_max] };
  const R_TOOL = { feedType: (r) => r.feed_type, matCode: (r) => r.material_code, feeds: (r) => [r.fn_min_mm_rev, r.fn_mid_mm_rev, r.fn_max_mm_rev] };
  function engTarget(q) {
    const ae = parseFloat(q.get("ae")), ap = parseFloat(q.get("ap"));
    return { ae: isFinite(ae) && ae > 0 && ae <= 1 ? ae : 0.4, ap: isFinite(ap) && ap > 0 ? ap : 1 };
  }
  function feedCell(r, R) {
    const ft = R.feedType(r) === "hex" ? "fz" : R.feedType(r);
    // min / mid / max feeds are listed with "·"; a min and max with no mid is a range, shown with "–"
    const list = (arr) => {
      const vals = arr.filter((x) => x != null).map((x) => feed(x, ft));
      return vals.join(arr.length === 3 && arr[0] != null && arr[1] == null && arr[2] != null ? " – " : " · ");
    };
    const raw = r._feeds || R.feeds(r);
    if (!raw.some((x) => x != null)) return h("td", { class: "mono nowrap c-feed", "data-label": "Feed", text: "—" });
    return h("td", { class: "nowrap c-feed", "data-label": "Feed" }, h("div", { class: "mono", text: `${ft} ${list(raw)} ${feedUnit(ft)}` }),
      r._calc ? h("div", { class: "calc", title: r._calc, text: "calculated" }) : null,
      r._calc && r._printedFeeds && R.feedType(r) !== "hex" ? h("div", { class: "small muted mono", text: `printed ${list(r._printedFeeds)}` }) : null,
      r._win ? h("div", { class: "small muted", title: r._win, text: "chipbreaker window" }) : null);
  }

  // ---------- routing ----------
  function parseHash() {
    const raw = location.hash.replace(/^#\/?/, "");
    const [path, query] = raw.split("?");
    const parts = path.split("/").filter(Boolean).map(decodeURIComponent);
    const q = new URLSearchParams(query || "");
    return { parts, q };
  }
  function go(parts, q) {
    const qs = q && [...q.entries()].length ? "?" + q.toString() : "";
    location.hash = "#/" + parts.map(encodeURIComponent).join("/") + qs;
  }
  let renderToken = 0;
  function route() {
    const token = ++renderToken;
    const { parts, q } = parseHash();
    const alive = () => token === renderToken;
    // a number per page, shown by the logo, so a problem can be reported as "on page 4"
    const page = parts[0] === "m" && parts[1] ? (parts[2] === "speeds" ? 4 : parts[2] === "best" ? 3 : 2)
      : parts[0] === "t" && parts[1] && parts[2] ? 5 : 1;
    document.getElementById("pageno").textContent = "Page " + page;
    if (parts[0] === "m" && parts[1] && parts[2] === "speeds") return speedsView(parts[1], q, alive);
    if (parts[0] === "m" && parts[1] && parts[2] === "best") return bestView(parts[1], q, alive);
    if (parts[0] === "m" && parts[1]) return materialView(parts[1], q, alive);
    if (parts[0] === "t" && parts[1] && parts[2]) return toolView(parts[1], parts.slice(2).join("/"), q, alive);
    return searchView(q, alive);
  }
  window.addEventListener("hashchange", route);

  // ---------- header controls ----------
  const stdSel = document.getElementById("std");
  const unitsBtn = document.getElementById("units");
  const themeBtn = document.getElementById("theme");
  const paintTheme = () => {               // dark shop-floor colors by default; light on request
    const light = settings.theme === "light";
    if (light) document.documentElement.dataset.theme = "light"; else delete document.documentElement.dataset.theme;
    themeBtn.querySelector("span").textContent = light ? "Dark" : "Light";
    themeBtn.setAttribute("aria-label", light ? "Switch to dark colors" : "Switch to light colors");
  };
  paintTheme();
  themeBtn.addEventListener("click", () => { settings.theme = settings.theme === "light" ? "dark" : "light"; saveSettings(); paintTheme(); });
  // the settings menu: its button reads the current choices; a tap outside closes it
  const settingsBox = document.getElementById("settings");
  const paintSettings = () => { document.getElementById("settings-sum").textContent =
    `${{ aisi: "AISI", en: "EN", wnr: "W.-Nr.", uns: "UNS", jis: "JIS" }[settings.std] || ""} · ${settings.inch ? "in" : "mm"}`; };
  document.addEventListener("click", (e) => { if (settingsBox.open && !settingsBox.contains(e.target)) settingsBox.open = false; });
  stdSel.value = settings.std;
  unitsBtn.setAttribute("aria-checked", String(settings.inch));
  stdSel.addEventListener("change", () => { settings.std = stdSel.value; saveSettings(); paintSettings(); rerender(); });
  unitsBtn.addEventListener("click", () => {
    settings.inch = !settings.inch; unitsBtn.setAttribute("aria-checked", String(settings.inch)); saveSettings(); paintSettings(); rerender();
  });
  let rerender = route;
  paintSettings();

  // ---------- suggest a change ----------
  // The note is saved with the page number, address and settings, so the request needs no screenshot.
  const sgBox = document.getElementById("suggest-box"), sgNote = document.getElementById("suggest-note"),
    sgMsg = document.getElementById("suggest-msg"), sgSend = document.getElementById("suggest-send");
  document.getElementById("suggest").addEventListener("click", () => {
    document.getElementById("suggest-where").textContent = `${document.getElementById("pageno").textContent}${document.querySelector("h1") ? " · " + document.querySelector("h1").textContent : ""}. The page and your settings are sent with the note.`;
    sgMsg.textContent = ""; sgSend.disabled = false;
    if (sgBox.showModal) sgBox.showModal(); else sgBox.setAttribute("open", "");
    sgNote.focus();
  });
  document.getElementById("suggest-cancel").addEventListener("click", () => sgBox.close());
  document.getElementById("suggest-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const note = sgNote.value.trim();
    if (!note) { sgMsg.textContent = "Type a note first."; return; }
    sgSend.disabled = true; sgMsg.textContent = "Sending…";
    const page = parseInt((document.getElementById("pageno").textContent.match(/\d+/) || [])[0], 10) || null;
    const context = { title: document.querySelector("h1") ? document.querySelector("h1").textContent : "", names: settings.std, inch: settings.inch,
      theme: settings.theme || "dark", material: lastMaterial, width: innerWidth, version: (document.querySelector('script[src^="app.js"]') || {}).getAttribute?.("src") || "" };
    try {
      const r = await fetch(`${CFG.supabaseUrl}/rest/v1/feedback`, { method: "POST",
        headers: Object.assign({ "Content-Type": "application/json", apikey: CFG.anonKey, Prefer: "return=minimal" },
          /^eyJ/.test(CFG.anonKey) ? { Authorization: `Bearer ${CFG.anonKey}` } : {}),
        body: JSON.stringify({ page, url: location.hash.slice(0, 2000), note: note.slice(0, 4000), context }) });
      if (!r.ok) throw new Error(String(r.status));
      sgNote.value = ""; sgMsg.textContent = "Sent. Thanks!";
      setTimeout(() => sgBox.close(), 1200);
    } catch (err) { sgMsg.textContent = `Couldn't send (${err.message}). Try again in a moment.`; sgSend.disabled = false; }
  });

  // ---------- search ----------
  let lastMaterial = null;   // the material last opened, for tool lookups
  try { lastMaterial = JSON.parse(sessionStorage.getItem("cncpal.material") || "null"); } catch (e) { /* ignore */ }
  function rememberMaterial(m) {
    lastMaterial = { wnr: m.wnr, label: matName(m).name };
    try { sessionStorage.setItem("cncpal.material", JSON.stringify(lastMaterial)); } catch (e) { /* ignore */ }
  }

  function searchView(q, alive) {
    let query = q.get("q") || "";
    const input = h("input", { id: "q", type: "search", value: query, autocomplete: "off", spellcheck: "false",
      placeholder: "4140, 316L, Inconel 718, CNMG120408-PM, SD205A …", "aria-label": "Material or tool code",
      role: "combobox", "aria-autocomplete": "list", "aria-expanded": "false", "aria-controls": "ac-list" });
    const acList = h("ul", { id: "ac-list", class: "ac-list", role: "listbox", "aria-label": "Suggestions", hidden: "" });
    const heading = h("h2", { class: "label", id: "res", style: "font-size:14px;letter-spacing:.06em;text-transform:uppercase" });
    const list = h("div", { class: "card results", "aria-labelledby": "res" });
    const tries = ["4140", "316L", "Inconel 718", "Ti-6Al-4V", "CNMG120408PM", "SD205A-0840", "04138236"];
    setView(
      h("div", { style: "display:flex;flex-direction:column;gap:12px;max-width:760px" },
        h("h1", { text: "What are you cutting?" }),
        h("p", { class: "lead", text: "Type a material name — AISI, EN / DIN, W.-Nr., UNS, JIS or a trade name — or a tool or insert code from any brand. CNCpal finds it and lines up the catalog speeds and feeds." })),
      h("form", { style: "display:flex;flex-direction:column;gap:8px", onsubmit: (e) => e.preventDefault() },
        h("label", { for: "q", class: "label", text: "Material or tool code" }),
        h("div", { class: "ac" },
          h("div", { class: "search" },
            h("svg", {}),
            input),
          acList),
        h("div", { class: "tries", hidden: query.trim() ? true : null }, h("span", { text: "Try" }),
          tries.map((t) => h("button", { type: "button", class: "pill", text: t, onclick: () => { input.value = t; run(); } })))),
      h("section", { style: "display:flex;flex-direction:column;gap:12px;max-width:980px" }, heading, list,
        h("p", { class: "small muted", style: "margin:0", text: "Best matches first, materials and tools together: exact name or code, whole word, starts with, contains, all words, then close spellings. Machinability: cutting speed relative to C45 / 1045 = 100 %, median across brands." })));
    // magnifier icon (built as SVG)
    const svg = view.querySelector(".search svg");
    svg.outerHTML = '<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-4-4"></path></svg>';
    let timer = null, seq = 0;
    async function run() {
      query = input.value;
      history.replaceState(null, "", "#/?" + new URLSearchParams({ q: query }).toString());
      const mine = ++seq;
      if (query.trim().length < 2) { heading.textContent = "Type at least 2 characters"; list.replaceChildren(); return; }
      setActive(-1);
      heading.textContent = "Searching…";
      try {
        const rows = await api("search_all", { q: query, max_results: 12 });
        if (mine !== seq || !alive()) return;
        heading.textContent = rows.length ? `Best ${rows.length} matches for “${query}”` : "No matches";
        if (!rows.length) {
          list.replaceChildren(h("p", { class: "empty", style: "margin:0", text: `Nothing matches “${query}”. Try a W.-Nr. (1.4404), an AISI number (316L), an EN name (X5CrNi18-10), a trade name (Inconel 718) or a tool code (CNMG120408-PM).` }));
          return;
        }
        // materials need their names for the chosen standard: one search_materials call per material row
        const mats = rows.filter((r) => r.kind === "material");
        const details = {};
        if (mats.length) {
          const all = await api("search_materials", { q: query, max_results: 30 });
          all.forEach((m) => { details[m.wnr] = m; });
        }
        if (mine !== seq || !alive()) return;
        list.replaceChildren(...rows.map((r, i) => resultRow(r, details[r.id], i)));
        suggest(rows.slice(0, 8), details);
      } catch (err) { if (mine === seq) showError(list, err); }
    }
    // autocomplete dropdown: the best matches under the box; arrows move, Enter opens, Esc closes
    let items = [], active = -1;
    function openList(open) {
      const show = open && items.length > 0 && document.activeElement === input;
      acList.hidden = !show;
      input.setAttribute("aria-expanded", String(show));
      if (!show) setActive(-1);
    }
    function setActive(i) {
      active = i;
      items.forEach((li, j) => li.setAttribute("aria-selected", String(j === i)));
      if (i >= 0) { input.setAttribute("aria-activedescendant", items[i].id); items[i].scrollIntoView({ block: "nearest" }); }
      else input.removeAttribute("aria-activedescendant");
    }
    function marked(text, q) {   // the typed text in bold where it occurs in the name
      const i = text.toLowerCase().indexOf(q.trim().toLowerCase());
      if (!q.trim() || i < 0) return [text];
      const n = q.trim().length;
      return [text.slice(0, i), h("mark", { text: text.slice(i, i + n) }), text.slice(i + n)].filter((x) => x !== "");
    }
    function suggest(rows, details) {
      items = rows.map((r, i) => {
        let href, tag, name, side, sub;
        if (r.kind === "material") {
          const m = details[r.id];
          const nm = m ? matName(m) : { name: r.label, label: "" };
          href = "#/m/" + encodeURIComponent(r.id);
          tag = h("span", { class: "tag tag-mat", text: "MAT" });
          name = nm.name;
          sub = [nm.label, m && wnrOf(m) && nm.label !== "W.-Nr." ? `W.-Nr. ${m.wnr}` : "", m ? family(m.family) : ""].filter(Boolean).join(" · ");
          side = r.matched_name && r.matched_name.toLowerCase() !== String(name).toLowerCase() ? `matched ${r.matched_name}` : "";
        } else {
          href = "#/t/" + encodeURIComponent(r.brand) + "/" + encodeURIComponent(r.label);
          tag = h("span", { class: "tag tag-tool", text: "TOOL" });
          name = r.label;
          sub = brandShort(r.brand);
          side = "";
        }
        const li = h("li", { id: `ac-${i}`, class: "ac-item", role: "option", "aria-selected": "false" },
          tag, h("span", { class: "ac-text" }, h("span", { class: "ac-name mono" }, marked(String(name), query)),
            h("span", { class: "ac-sub", text: sub })),
          side ? h("span", { class: "ac-side small muted", text: side }) : null);
        li.dataset.href = href;
        li.addEventListener("pointerdown", (e) => e.preventDefault());   // keep focus in the box
        li.addEventListener("click", () => { location.hash = href; });
        li.addEventListener("pointermove", () => { if (active !== i) setActive(i); });
        return li;
      });
      acList.replaceChildren(...items);
      openList(true);
    }
    input.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        if (acList.hidden) { openList(true); if (acList.hidden) return; }
        e.preventDefault();
        const n = items.length, d = e.key === "ArrowDown" ? 1 : -1;
        setActive(active < 0 ? (d > 0 ? 0 : n - 1) : (active + d + n) % n);
      } else if (e.key === "Enter" && !acList.hidden && active >= 0) {
        e.preventDefault();
        location.hash = items[active].dataset.href;
      } else if (e.key === "Escape" && !acList.hidden) {
        e.preventDefault();
        openList(false);
      }
    });
    input.addEventListener("focus", () => openList(true));
    input.addEventListener("blur", () => openList(false));
    input.addEventListener("input", () => {
      const tr = view.querySelector(".tries"); if (tr) tr.hidden = !!input.value.trim();     // examples only while the box is empty
      if (input.value.trim().length < 2) { items = []; acList.replaceChildren(); openList(false); }
      clearTimeout(timer); timer = setTimeout(run, 150);
    });
    rerender = () => run();
    input.focus();
    if (query) run(); else { input.value = ""; heading.textContent = "Type at least 2 characters"; }
  }

  function resultRow(r, m, i) {
    const best = i === 0 ? h("span", { class: "badge", text: "Best match" }) : null;
    if (r.kind === "material") {
      const nm = m ? matName(m) : { name: r.label, label: "" };
      const aka = m ? ["wnr", "aisi", "en", "uns", "jis"].map((k) => [k, { aisi: m.aisi_sae, en: m.din_en, wnr: wnrOf(m), uns: m.uns, jis: m.jis }[k]])
        .filter(([k, v]) => v && v !== nm.name).map(([k, v]) => `${STD_LABEL[k].split(" ")[0]} ${v}`) : [];
      if (m && m.trade_name && m.trade_name !== nm.name) aka.unshift(m.trade_name);
      if (m) aka.push(family(m.family));
      return h("a", { class: "res", href: "#/m/" + encodeURIComponent(r.id) },
        h("div", { class: "res-main" },
          h("div", { class: "res-title" }, h("span", { class: "tag tag-mat", text: "MATERIAL" }),
            h("span", { class: "res-name", text: nm.name }), h("span", { class: "mono small muted", text: nm.label }), best),
          h("div", { class: "res-sub", text: aka.join(" · ") || r.detail }),
          h("div", { class: "small muted" }, "Matched ", h("span", { class: "mono", style: "color:var(--ink);font-weight:600", text: r.matched_name }))),
        h("div", { class: "res-side" },
          h("div", { class: "stat" }, h("b", { text: machPct(m && m.machinability_pct) }), h("span", { text: "machinability" })),
          h("div", { class: "stat" }, h("b", { text: m && m.n_brands != null ? String(m.n_brands) : "—" }), h("span", { text: "brands rate it" }))));
    }
    const [brand, code] = [r.brand, r.label];
    return h("a", { class: "res", href: "#/t/" + encodeURIComponent(brand) + "/" + encodeURIComponent(code) },
      h("div", { class: "res-main" },
        h("div", { class: "res-title" }, h("span", { class: "tag tag-tool", text: "TOOL" }),
          h("span", { class: "res-name mono", text: code }), h("span", { class: "small muted", style: "font-weight:600", text: brandShort(brand) }), best),
        h("div", { class: "res-sub", style: "font-family:inherit", text: r.detail.replace(brand + " · ", "") })));
  }

  // ---------- material overview ----------
  async function loadMaterial(wnr) {
    const ms = await api("search_materials", { q: wnr, max_results: 5 });
    return ms.find((m) => m.wnr === wnr) || null;
  }
  function materialHeader(m, sub) {
    const nm = matName(m);
    const names = [["W.-Nr.", wnrOf(m)], ["AISI / SAE", m.aisi_sae], ["EN / DIN", m.din_en], ["UNS", m.uns], ["JIS", m.jis], ["Trade name", m.trade_name]]
      .filter(([, v]) => v && v !== nm.name);
    return h("section", { class: "card mat-head", "aria-labelledby": "mat" },
      h("div", {},
        h("div", { class: "eyebrow", text: [family(m.family), nm.label].filter(Boolean).join(" · ") }),
        h("h1", { id: "mat", text: sub ? `${sub} in ${nm.name}` : nm.name }),
        h("dl", { class: "names" }, names.map(([k, v]) => h("div", {}, h("dt", { text: k }), h("dd", { text: v }))))),
      h("div", { class: "mach" },
        h("span", { class: "label", text: "Machinability" }),
        h("b", { text: machPct(m.machinability_pct) }),
        h("span", { class: "small muted", text: m.machinability_pct == null ? "Not enough data to compare with C45 / 1045."
          : m.machinability_basis === "inferred groups"
          ? `${ofRef(m.machinability_pct)}, estimated: no brand lists this material by name, so this is the median of the ${m.n_brands} brand group${m.n_brands === 1 ? "" : "s"} CNCpal placed it in${m.family === "white_iron" ? " (white iron is hard as cast, so its hardened groups)" : ""}.`
          : `${ofRef(m.machinability_pct)}, annealed / soft condition, median of ${m.n_brands} brand${m.n_brands === 1 ? "" : "s"}.` })));
  }

  async function materialView(wnr, q, alive) {
    view.replaceChildren(h("p", { class: "loading", text: "Loading…" }));
    rerender = () => materialView(wnr, q, alive);
    const hrc = hrcOf(q);
    try {
      const [m, ov] = await Promise.all([loadMaterial(wnr), api("material_overview", { p_wnr: wnr, p_hrc: hrc })]);
      if (!alive()) return;
      if (!m) { view.replaceChildren(h("div", { class: "error", text: `No material ${wnr}.` })); return; }
      rememberMaterial(m);
      const byApp = {};
      ov.forEach((r) => { (byApp[r.application] = byApp[r.application] || []).push(r); });
      const apps = Object.keys(APPS).filter((a) => byApp[a]);
      const max = Math.max(150, ...ov.map((r) => +r.vc_high_m_min || 0));
      const scale = Math.ceil(max / 100) * 100;
      const anyEst = ov.some((r) => r.code_inferred);
      setView(
        h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, h("a", { href: "#/", text: "Search" })),
        materialHeader(m),
        HARDENABLE.has(m.family) ? h("section", { class: "card filters", "aria-label": "Condition" },
          conditionBar(m, hrc, (v) => go(["m", wnr], v ? new URLSearchParams({ hrc: String(v) }) : null)), hardNote(hrc)) : null,
        apps.length ? h("a", { class: "card best-link", href: withHrc(`#/m/${encodeURIComponent(wnr)}/best`, hrc) },
          h("span", {}, h("b", { text: "Best picks per brand" }),
            h("span", { class: "muted", text: " — each brand's top grade and inserts for this material, and one overall pick" })),
          h("span", { "aria-hidden": "true", text: "→" })) : null,
        h("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px" },
          h("h2", { text: "Starting speeds by operation" }),
          h("span", { class: "small muted", text: `bar = 10th–90th percentile of each brand's rows, mark = median · Vc in ${vcUnit()}` })),
        anyEst ? h("p", { class: "note-est", text: hrc
          ? "Dashed bars are estimates: Seco doesn't list this material hardened, so CNCpal uses Seco's hardened group for this kind of steel. Treat them as a starting point."
          : "Dashed bars are estimates: either the brand's catalog doesn't list this material, so CNCpal placed it in one of the brand's groups from the other brands' groups, or the brand prints nothing for this material and operation, so CNCpal scaled the brand's speeds on its other groups by machinability %. Treat them as a starting point." }) : null,
        apps.length ? h("div", { class: "grid-apps" }, apps.map((a) => appCard(wnr, a, byApp[a], scale, hrc)))
          : h("p", { class: "card empty", text: hrc ? `No brand prints speeds for this material ${hrc === AGED ? "aged" : `at ${hrc} HRC`}.` : "No brand prints cutting data for this material yet." }),
        compareSection(wnr, q, hrc, alive));
    } catch (err) { showError(view, err); }
  }

  // ---------- brand comparison ----------
  // Per operation, each brand's suggested cutter for the material (brand_comparison): its catalog values where the
  // brand lists the material, and beside them CNCpal's machinability estimate, worked out from the speeds the brand
  // prints for the same grade on its other material groups, scaled by machinability %. Brands that don't list the
  // material get the estimate only.
  const EST_NOTE = "Estimated as calculated by CNCpal's material machinability coefficient and not in the catalog.";
  const BASIS_CMP = { "catalog first choice": "Catalog first choice", "best grade fit": "Best grade fit",
    "fastest catalog grade": "Fastest catalog grade", "machinability estimate": "Machinability estimate" };
  function compareSection(wnr, q, hrc, alive) {
    const box = h("section", { class: "card cmp", "aria-labelledby": "cmph" },
      h("h2", { id: "cmph", text: "Compare brands" }),
      h("p", { class: "loading", text: "Loading…" }));
    api("brand_comparison", { p_wnr: wnr, p_hrc: hrc }).then((rows) => {
      if (!alive()) return;
      const byApp = {};
      rows.forEach((r) => { (byApp[r.application] = byApp[r.application] || []).push(r); });
      const apps = Object.keys(APPS).filter((a) => byApp[a]);
      if (!apps.length) { box.replaceChildren(box.firstChild, h("p", { class: "empty", style: "margin:0", text: "No brand prints speeds this material could be estimated from." })); return; }
      let cur = apps.includes(q.get("cmp")) ? q.get("cmp") : apps.includes("MILLING") ? "MILLING" : apps[0];
      const body = h("div", { class: "cmp-body" });
      const opSel = h("select", { id: "cmp-op" }, apps.map((a) => h("option", { value: a, text: APPS[a] })));
      opSel.value = cur;
      opSel.addEventListener("change", () => { cur = opSel.value; paint(); });
      const chips = h("div", { class: "field" }, h("label", { for: "cmp-op", class: "label", text: "Operation" }), opSel);
      const paint = () => { body.replaceChildren(...cmpRows(byApp[cur], wnr, hrc)); };
      paint();
      box.replaceChildren(box.firstChild,
        h("p", { class: "muted", style: "margin:0;max-width:880px", text: "One suggested cutter per brand: the brand's catalog pick for this material where it lists it, else the grade best supported by the estimate. Catalog speeds sit beside CNCpal's estimate for the same grade." }),
        chips, body,
        h("p", { class: "note-est", text: EST_NOTE + ` Each estimate scales the speeds the brand prints for that grade on its other material groups by the ratio of this material's machinability % to each group's (C45 / 1045 = 100 %); feeds are the printed ones of those groups. Groups more than 4× apart in machinability are never used. Where the brand lists this material, its estimates are calibrated to its catalog speeds for its other grades here, and an estimate shown beside a catalog value is held within ${settings.inch ? "98 SFM" : "30 m/min"} of it. Treat estimates as a starting point and confirm in a test cut.` }));
    }).catch((err) => { if (alive()) showError(box, err); });
    return box;
  }
  function cmpRows(rows, wnr, hrc) {
    rows.sort((a, b) => (b.catalog_listed - a.catalog_listed) || ((+b.cat_vc_median || +b.est_vc_median || 0) - (+a.cat_vc_median || +a.est_vc_median || 0)));
    const range = (lo, med, hi) => med == null ? "—" : lo != null && hi != null && lo !== hi ? `${vc(med)} (${vc(lo)}–${vc(hi)})` : String(vc(med));
    return rows.map((r) => {
      const ft = r.feed_type === "hex" ? "fz" : r.feed_type;
      const catFeed = fnRange(r.cat_fn_low, r.cat_fn_high, ft), estFeed = fnRange(r.est_fn_low, r.est_fn_high, ft);
      const srcs = (r.est_source_codes || []);
      return h("div", { class: "cmp-row" + (r.catalog_listed ? "" : " estimate") },
        h("div", { class: "cmp-who" },
          h("b", { text: brandShort(r.brand) }),
          h("span", { class: "mono cmp-grade", title: r.grade, text: r.grade }),
          h("span", { class: "small muted", text: [r.tool_family, BASIS_CMP[r.basis] || r.basis].filter(Boolean).join(" · ") })),
        h("div", { class: "cmp-val" },
          h("span", { class: "label", text: `Catalog Vc · ${vcUnit()}` }),
          r.catalog_listed
            ? [h("b", { class: "mono", text: range(r.cat_vc_low, r.cat_vc_median, r.cat_vc_high) }),
               catFeed ? h("span", { class: "small mono", text: catFeed }) : null,
               r.code_inferred ? h("span", { class: "small", style: "color:var(--est-ink)", text: "group placed by CNCpal" }) : null,
               h("a", { class: "small", href: withHrc(`#/m/${encodeURIComponent(wnr)}/speeds?app=${encodeURIComponent(r.application)}&brand=${encodeURIComponent(r.brand)}`, hrc), text: "Catalog rows →" })]
            : h("span", { class: "muted", text: "Not in this brand's catalog" })),
        h("div", { class: "cmp-val cmp-est" },
          h("span", { class: "label" }, `Estimated Vc · ${vcUnit()} `, h("span", { class: "est", text: "ESTIMATE" })),
          r.est_vc_median != null
            ? [h("b", { class: "mono", text: range(r.est_vc_low, r.est_vc_median, r.est_vc_high) }),
               estFeed ? h("span", { class: "small mono", text: estFeed }) : null,
               h("span", { class: "small muted", text: `from ${brandShort(r.brand)} group${srcs.length === 1 ? "" : "s"} ${srcs.slice(0, 4).join(", ")}${srcs.length > 4 ? ` +${srcs.length - 4}` : ""}` +
                 (r.material_pct != null ? ` · material ${machPct(r.material_pct)}` : "") }),
               r.est_calibration != null && Math.abs(r.est_calibration - 1) >= 0.01 ? h("span", { class: "small muted", text: `calibrated ×${(+r.est_calibration).toFixed(2)} to ${brandShort(r.brand)}'s catalog speeds for its other grades on this material` }) : null,
               r.est_held ? h("span", { class: "small", style: "color:var(--est-ink)", text: `held within ${settings.inch ? "98 SFM" : "30 m/min"} of the catalog value` }) : null,
               r.est_same_class === false ? h("span", { class: "small", style: "color:var(--est-ink)", text: "from a neighbouring ISO class: the brand prints this grade for none of its groups in this material's class" }) : null]
            : h("span", { class: "muted", text: "No comparable groups to estimate from" })));
    });
  }
  function appCard(wnr, app, rows, scale, hrc) {
    rows.sort((a, b) => (b.vc_median_m_min || 0) - (a.vc_median_m_min || 0));
    const total = rows.reduce((s, r) => s + r.rows_n, 0);
    const pct = (x) => Math.max(0, Math.min(100, (x / scale) * 100));
    return h("section", { class: "card app-card" },
      h("header", {}, h("h3", { text: APPS[app] }),
        h("a", { href: withHrc(`#/m/${encodeURIComponent(wnr)}/speeds?app=${encodeURIComponent(app)}`, hrc), style: "font-weight:600;text-decoration:none", text: `${nf(total)} rows →` })),
      h("div", { class: "brow small muted mono" }, h("span"),
        h("div", { style: "display:flex;justify-content:space-between" }, ["0", vc(scale / 4), vc(scale / 2), vc(scale * 3 / 4), vc(scale)].map((t) => h("span", { text: String(t) }))),
        h("span", { style: "text-align:right", text: "best grade" })),
      rows.map((r) => h("div", { class: "brow" },
        h("div", { class: "who" }, h("b", { text: brandShort(r.brand) }), h("span", { text: `${vc(r.vc_low_m_min)}–${vc(r.vc_high_m_min)}` })),
        h("div", { class: "lane", role: "img", "aria-label": `${brandShort(r.brand)}: ${vc(r.vc_low_m_min)} to ${vc(r.vc_high_m_min)} ${vcUnit()}, median ${vc(r.vc_median_m_min)}${r.code_inferred ? ", estimate" : ""}` },
          h("div", { class: "rng" + (r.code_inferred ? " estimate" : ""), style: `left:${pct(r.vc_low_m_min)}%;width:${Math.max(1.5, pct(r.vc_high_m_min) - pct(r.vc_low_m_min))}%` }),
          h("div", { class: "med", style: `left:calc(${pct(r.vc_median_m_min)}% - 1px)` })),
        h("span", { class: "g", title: r.best_grade || "", text: r.best_grade || "—" }))));
  }

  // ---------- best picks ----------
  // Each brand's best grades for a material and operation (best_picks), or each brand's inserts for a shape and
  // size (best_inserts_for_code), and one overall pick. "Best" within a brand: the brand's own catalog pick, then
  // the fastest grade. Across brands there is no common scale, so the overall pick is labelled for what it is.
  const BASIS_TEXT = {
    "catalog recommended": "Catalog recommended", "catalog first choice": "Catalog first choice",
    "fastest grade": "Fastest grade", "no speeds for this material": "No speeds for this material",
    "machinability estimate": "Machinability estimate"
  };
  const CUTS = ["finishing", "medium", "roughing"];
  const cap = (t) => t ? t[0].toUpperCase() + t.slice(1) : t;
  const fnRange = (lo, hi, ft) => lo == null && hi == null ? null
    : `${ft || "fn"} ${[...new Set([lo, hi].filter((x) => x != null).map((x) => feed(x, ft || "fn")))].join(" – ")} ${feedUnit(ft || "fn")}`;
  function topPick(picks) {      // listed material before estimate, catalog pick before fastest grade, then speed
    const score = (p) => [p.code_inferred ? 0 : 1, p.basis.startsWith("catalog") ? 1 : 0, +p.vc_median_m_min || 0];
    return picks.filter((p) => p.vc_median_m_min != null).sort((a, b) => {
      const x = score(a), y = score(b);
      return (y[0] - x[0]) || (y[1] - x[1]) || (y[2] - x[2]);
    })[0] || null;
  }
  function basisTag(p) {
    return h("span", { class: "basis" + (p.basis.startsWith("catalog") ? " basis-cat" : ""), text: BASIS_TEXT[p.basis] || p.basis });
  }

  async function bestView(wnr, q, alive) {
    view.replaceChildren(h("p", { class: "loading", text: "Loading…" }));
    rerender = () => bestView(wnr, q, alive);
    const code = (q.get("code") || "").trim();
    const cut = CUTS.includes(q.get("cut")) ? q.get("cut") : "";
    const hrc = hrcOf(q);
    const setQ = (k, v) => { const n = new URLSearchParams(q); if (v === null || v === "") n.delete(k); else n.set(k, v); go(["m", wnr, "best"], n); };
    try {
      const [m, ov] = await Promise.all([loadMaterial(wnr), api("material_overview", { p_wnr: wnr, p_hrc: hrc })]);
      if (!alive()) return;
      if (!m) { view.replaceChildren(h("div", { class: "error", text: `No material ${wnr}.` })); return; }
      rememberMaterial(m);
      const mname = matName(m).name;
      const apps = Object.keys(APPS).filter((a) => ov.some((r) => r.application === a));
      const app = apps.includes(q.get("app")) ? q.get("app") : (apps.includes("GENERAL TURNING") ? "GENERAL TURNING" : apps[0]);
      const [picks, ins] = await Promise.all([
        app ? api("best_picks", { p_wnr: wnr, p_application: app, p_hrc: hrc }) : [],
        code ? api("best_inserts_for_code", { p_wnr: wnr, p_code: code, p_hrc: hrc }) : null]);
      if (!alive()) return;
      // turning cards: example inserts (full code) and a feed where the catalog prints speeds only
      let examples = [];
      if (TURN_APPS.has(app) && picks.length) {
        examples = await api("pick_inserts", { p_application: app, p_picks: picks.map((p) => ({ brand: p.brand, grade: p.grade, iso: p.iso_group })) }).catch(() => []);
        if (!alive()) return;
      }
      fillPickFeeds(picks, examples, app, cut);

      const codeInput = h("input", { id: "code", type: "search", autocomplete: "off", placeholder: "CNMG 12 04 08, SEKN 1203 …", value: code });
      const filters = h("section", { class: "card filters f-grid", "aria-label": "Filters" },
        conditionBar(m, hrc, (v) => setQ("hrc", v ? String(v) : null)),
        code ? null : h("div", { class: "field" }, h("label", { for: "app", class: "label", text: "Operation" }),
          (() => { const s = h("select", { id: "app" }, apps.map((a) => h("option", { value: a, text: APPS[a] }))); s.value = app || "";
            s.addEventListener("change", () => setQ("app", s.value)); return s; })()),
        h("form", { class: "field", onsubmit: (e) => { e.preventDefault(); setQ("code", codeInput.value.trim()); } },
          h("label", { for: "code", class: "label", text: "Insert shape and size (optional)" }),
          h("div", { class: "code-row" }, codeInput,
            h("button", { type: "submit", class: "chip", text: "Find inserts" }),
            code ? h("button", { type: "button", class: "chip", text: "Clear", onclick: () => setQ("code", null) }) : null)),
        h("div", { class: "field" }, h("label", { for: "cut", class: "label", text: "Cut (chipbreaker)" }),
          (() => { const s = h("select", { id: "cut" }, ["", ...CUTS].map((c) => h("option", { value: c, text: c ? cap(c) : "Any cut" })));
            s.value = cut; s.addEventListener("change", () => setQ("cut", s.value || null)); return s; })()));

      const head = [
        h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, h("a", { href: "#/", text: "Search" }), h("span", { "aria-hidden": "true", text: "/" }),
          h("a", { href: withHrc("#/m/" + encodeURIComponent(wnr), hrc), text: mname }), h("span", { "aria-hidden": "true", text: "/" }),
          h("span", { style: "color:var(--ink);font-weight:600", text: "Best picks" })),
        h("div", {}, h("h1", { style: "font-size:clamp(26px,4vw,34px)", text: (code ? `${code.toUpperCase()} inserts for ${mname}` : `Best picks for ${mname}`) + condTitle(hrc) }),
          h("p", { class: "muted", style: "margin:6px 0 0;max-width:880px", text: "Within each brand, the brand's own catalog pick comes first (the grade its insert list recommends for this material group, or its table's first choice), then the fastest grade." })),
        filters, hardNote(hrc)];

      if (code) { setView(head, insertResults(ins, wnr, mname, code, cut, hrc)); return; }
      const byBrand = new Map();
      picks.forEach((p) => (byBrand.get(p.brand) || byBrand.set(p.brand, []).get(p.brand)).push(p));
      const firsts = [...byBrand.values()].map((l) => l[0]);
      const top = topPick(firsts);
      setView(head,
        !picks.length ? h("p", { class: "card empty", text: `No brand prints ${APPS[app] ? APPS[app].toLowerCase() : ""} data for ${mname}.` }) : null,
        top ? h("a", { class: "card top-pick bp-link", href: speedsHref(wnr, app, top.brand, hrc),
            "aria-label": `Overall pick, ${brandShort(top.brand)} ${top.grade}: open speeds and feeds` },
          h("div", { class: "eyebrow", id: "tp", text: "Overall pick" }),
          h("div", { class: "tp-main" },
            h("div", {}, h("div", { class: "small muted", text: brandShort(top.brand) }), h("div", { class: "tp-grade mono", text: top.grade }),
              (top._examples || []).length ? h("div", { class: "mono", style: "margin-top:4px", text: top._examples.map((e) => e.label).join("  ·  ") }) : null),
            h("div", { class: "tp-vc" }, h("span", { class: "label", text: `Start Vc · ${vcUnit()}` }), h("b", { class: "mono", text: String(vc(top.vc_median_m_min)) }))),
          h("p", { class: "small muted", style: "margin:0", text: "The highest catalog starting speed among the brands' first picks, from brands that list this material themselves (estimates only if none do) and preferring catalog picks. Brands rate speeds on their own scales, so this is the fastest-rated start, not a measured best: check the brand cards below." }),
          h("span", { class: "small bp-more", "aria-hidden": "true", text: `Open ${brandShort(top.brand)} speeds and feeds${app === "MILLING" ? " (adjust ae / ap)" : ""} →` })) : null,
        h("div", { class: "bp-grid" }, allBrands(byBrand.keys()).map((b) => byBrand.has(b) ? brandCard(b, byBrand.get(b), wnr, app, cut, hrc)
          : h("section", { class: "card bp-card bp-none", "aria-label": brandShort(b) },
              h("div", { class: "bp-head" }, h("b", { text: brandShort(b) })),
              h("p", { class: "muted", style: "margin:0", text: NO_TOOLS })))),
        h("p", { class: "small muted", style: "margin:0;max-width:880px", text: "Speeds are the median of the brand's catalog rows for that grade in this material (range: 10th–90th percentile). Chipbreakers are classed by the middle of their feed window: finishing under 0.2, medium under 0.4, roughing above (mm/rev); shown where the brand prints feed windows, mostly turning. Enter a shape and size to see each brand's exact inserts." }));
    } catch (err) { showError(view, err); }
  }
  const TURN_APPS = new Set(["GENERAL TURNING", "PARTING AND GROOVING", "THREAD TURNING", "BORING"]);
  const ISO_FEED = { P: 1, K: 1, N: 1, M: 0.85, S: 0.7, H: 0.5 };
  const median = (xs) => { const v = xs.filter((x) => x != null).sort((a, b) => a - b); return v.length ? (v.length % 2 ? v[(v.length - 1) / 2] : (v[v.length / 2 - 1] + v[v.length / 2]) / 2) : null; };
  const r3 = (x) => x == null ? null : Math.round(x * 1000) / 1000;
  /* Feed for each pick (p._fnLo / _fnHi / _fnBasis) and its example inserts (p._examples), in this order:
   *   1. the brand's catalog feeds for this material (best_picks fn_low / fn_high): no note;
   *   2. the catalog feed windows of the grade's example inserts' chipbreakers (for the chosen cut);
   *   3. thread turning: the feed is the thread pitch;
   *   4. calculated: the median of the other brands' catalog feeds for this material and operation;
   *   5. calculated: 0.2-0.6 x the example insert's corner radius, scaled for the ISO group.
   * An example insert without a window of its own gets the card's feed, marked calculated. */
  function fillPickFeeds(picks, examples, app, cut) {
    const ex = new Map(examples.map((e) => [e.brand + "|" + e.grade, e.examples || []]));
    const printed = picks.filter((p) => p.pick_rank === 1 && p.fn_low != null && p.fn_high != null && !p.estimated);
    for (const p of picks) {
      const all = ex.get(p.brand + "|" + p.grade) || [];
      const shown = cut && all.some((e) => e.class === cut) ? all.filter((e) => e.class === cut) : all;
      p._noCut = !!(cut && all.length && !all.some((e) => e.class === cut));
      const win = shown.filter((e) => e.fn_min != null);
      let lo = p.fn_low, hi = p.fn_high, basis = "";
      if (lo == null && hi == null) {
        if (win.length) {
          lo = Math.min(...win.map((e) => e.fn_min)); hi = Math.max(...win.map((e) => e.fn_max));
          basis = "catalog chipbreaker feed window";
        } else if (app === "THREAD TURNING") {
          basis = "pitch";
        } else {
          const others = printed.filter((x) => x.brand !== p.brand);
          if (others.length >= 2) {
            lo = r3(median(others.map((x) => x.fn_low))); hi = r3(median(others.map((x) => x.fn_high)));
            basis = `calculated: median of ${others.length} other brands' catalog feeds for this material`;
          } else {
            const re = median(shown.map((e) => e.corner_radius_mm)) || 0.8, f = ISO_FEED[p.iso_group] || 1;
            lo = r3(0.2 * re * f); hi = r3(0.6 * re * f);
            basis = `calculated: 0.2–0.6 × corner radius ${len(re)} ${lenUnit()}${f !== 1 ? `, × ${f} for ISO ${p.iso_group}` : ""}`;
          }
        }
      }
      p._fnLo = lo; p._fnHi = hi; p._fnBasis = basis;
      p._examples = shown.map((e) => Object.assign({}, e, e.fn_min != null ? { _calc: false }
        : { fn_min: app === "THREAD TURNING" ? null : lo, fn_max: app === "THREAD TURNING" ? null : hi, _calc: basis.startsWith("calculated") }));
    }
  }
  function feedNote(p) {
    if (!p._fnBasis) return null;
    if (p._fnBasis === "pitch") return null;
    return h("div", { class: p._fnBasis.startsWith("calculated") ? "calc" : "small muted", title: p._fnBasis,
      text: p._fnBasis.startsWith("calculated") ? "calculated" : "chipbreaker window" });
  }
  function exampleList(p, app) {
    const ex = p._examples || [];
    if (!ex.length) return null;
    return h("div", { class: "bp-cbs" }, h("span", { class: "label", text: ex.length > 1 ? "Example inserts" : "Example insert" }),
      p._noCut ? h("p", { class: "small muted", style: "margin:0", text: `No ${new URLSearchParams(location.hash.split("?")[1] || "").get("cut")} chipbreaker in ${p.grade}; its other chipbreakers:` }) : null,
      h("ul", {}, ex.map((e) => h("li", {}, h("b", { class: "mono", text: e.label }),
        h("span", { class: "muted", text: " " + [e.class || "",
          app === "THREAD TURNING" ? "feed = thread pitch"
            : e.fn_min != null ? `${fnRange(e.fn_min, e.fn_max, "fn")}${e._calc ? " (calculated)" : ""}` : "",
          e.ap_min != null ? `ap ${len(e.ap_min, 2)}–${len(e.ap_max, 2)} ${lenUnit()}` : ""].filter(Boolean).join(" · ") })))));
  }
  function brandCard(brand, list, wnr, app, cut, hrc) {
    const p = list[0];
    const cbs = (p.chipbreakers || []).filter((c) => !cut || c.class === cut);
    const ft = p.feed_type === "hex" ? "fz" : p.feed_type;
    // the whole card opens the brand's speeds page for this operation (engagement sliders for milling)
    return h("a", { class: "card bp-card bp-link" + (p.code_inferred ? " estimate" : ""), href: speedsHref(wnr, app, brand, hrc),
      "aria-label": `${brandShort(brand)}, ${p.grade}: open speeds and feeds` },
      h("div", { class: "bp-head" }, h("b", { text: brandShort(brand) }), basisTag(p),
        p.code_inferred ? h("span", { class: "est", text: "ESTIMATE" }) : null),
      h("div", { class: "bp-main" },
        h("div", { class: "tp-grade mono", text: p.grade }),
        h("div", { class: "tp-vc" }, h("span", { class: "label", text: `Start Vc · ${vcUnit()}` }),
          h("b", { class: "mono", text: p.vc_median_m_min != null ? String(vc(p.vc_median_m_min)) : "—" }))),
      h("dl", { class: "bp-facts" },
        p.vc_low_m_min != null && p.vc_high_m_min != null && p.vc_low_m_min !== p.vc_high_m_min
          ? h("div", {}, h("dt", { text: "Vc range" }), h("dd", { class: "mono", text: `${vc(p.vc_low_m_min)} – ${vc(p.vc_high_m_min)}` })) : null,
        p._fnBasis === "pitch" ? h("div", {}, h("dt", { text: "Feed" }), h("dd", { class: "mono", text: "= thread pitch" }))
          : fnRange(p._fnLo, p._fnHi, ft) ? h("div", {}, h("dt", { text: "Feed" }), h("dd", { class: "mono", text: fnRange(p._fnLo, p._fnHi, ft) }), feedNote(p)) : null,
        p.grade_fit_pct != null ? h("div", {}, h("dt", { text: "Grade fit" }), h("dd", { class: "mono", text: Math.round(p.grade_fit_pct) + "%" })) : null,
        p.inserts_n ? h("div", {}, h("dt", { text: "Sold in" }), h("dd", { text: `${nf(p.inserts_n)} ${p.inserts_n === 1 ? "insert" : "inserts"}` })) : null),
      (p._examples || []).length ? exampleList(p, app) : cbs.length ? h("div", { class: "bp-cbs" }, h("span", { class: "label", text: "Chipbreakers in this grade" }),
        h("ul", {}, cbs.map((c) => h("li", {}, h("b", { class: "mono", text: c.geometry }),
          h("span", { class: "muted", text: ` ${c.class} · ${fnRange(c.fn_min, c.fn_max, "fn")}${c.ap_min != null ? ` · ap ${len(c.ap_min, 2)}–${len(c.ap_max, 2)} ${lenUnit()}` : ""}` }))))) 
        : (cut && (p.chipbreakers || []).length ? h("p", { class: "small muted", style: "margin:0", text: `No ${cut} chipbreaker with feed windows in ${p.grade}.` }) : null),
      p._fnBasis && p._fnBasis.startsWith("calculated") ? h("p", { class: "small muted", style: "margin:0", text: `Feed ${p._fnBasis.replace("calculated: ", "calculated from the ")}: ${brandShort(brand)} prints speeds for this grade without feeds.` }) : null,
      list.length > 1 ? h("p", { class: "small", style: "margin:0" }, h("span", { class: "muted", text: "Also: " }),
        list.slice(1).map((x, i) => [i ? ", " : "", h("b", { class: "mono", text: x.grade }),
          h("span", { class: "muted", text: ` (${x.vc_median_m_min != null ? vc(x.vc_median_m_min) : "—"}${x.basis.startsWith("catalog") ? ", catalog" : ""})` })]).flat()) : null,
      p.estimated ? h("p", { class: "note-est", style: "margin:0", text: `${brandShort(brand)} prints no ${APPS[app] ? APPS[app].toLowerCase() : ""} data for this material: these speeds are its catalog speeds on its other material groups, scaled by machinability %; feeds as printed. ` + EST_NOTE }) : null,
      h("span", { class: "small bp-more", "aria-hidden": "true", text: `Open speeds and feeds${app === "MILLING" ? " (adjust ae / ap)" : ""} →` }));
  }
  const speedsHref = (wnr, app, brand, hrc) =>
    withHrc(`#/m/${encodeURIComponent(wnr)}/speeds?app=${encodeURIComponent(app)}&brand=${encodeURIComponent(brand)}`, hrc);
  function insertResults(rows, wnr, mname, code, cut, hrc) {
    if (!rows || !rows.length) return h("p", { class: "card empty", text: `No inserts starting with ${code.toUpperCase()}. Try the shape and size only, e.g. CNMG 12 04 08 or CNMG120408.` });
    const shown = rows.filter((r) => !cut || r.cut_class === cut);
    const byBrand = new Map();
    shown.forEach((r) => (byBrand.get(r.brand) || byBrand.set(r.brand, []).get(r.brand)).push(r));
    const firsts = [...byBrand.values()].map((l) => l[0]);
    const top = topPick(firsts);
    const unclassed = cut ? [...new Set(rows.map((r) => r.brand))].filter((b) => !byBrand.has(b)) : [];
    return [
      top ? h("section", { class: "card top-pick", "aria-labelledby": "tp" },
        h("div", { class: "eyebrow", id: "tp", text: "Overall pick" }),
        h("div", { class: "tp-main" },
          h("div", {}, h("div", { class: "small muted", text: `${brandShort(top.brand)} · ${top.grade}` }),
            h("a", { class: "tp-grade mono", href: withHrc(`#/t/${encodeURIComponent(top.brand)}/${encodeURIComponent(top.insert_code)}?m=${encodeURIComponent(wnr)}&g=${encodeURIComponent(top.grade)}`, hrc), text: top.insert_code })),
          h("div", { class: "tp-vc" }, h("span", { class: "label", text: `Start Vc · ${vcUnit()}` }), h("b", { class: "mono", text: String(vc(top.vc_median_m_min)) }))),
        h("p", { class: "small muted", style: "margin:0", text: "The highest catalog starting speed among each brand's first insert, preferring brands that list this material themselves and catalog picks. Brands rate speeds on their own scales: compare within a brand first." })) : null,
      byBrand.size ? h("div", { class: "bp-grid" }, [...byBrand.entries()].map(([b, l]) =>
        h("section", { class: "card bp-card", "aria-label": brandShort(b) },
          h("div", { class: "bp-head" }, h("b", { text: brandShort(b) }), l[0].code_inferred ? h("span", { class: "est", text: "ESTIMATE" }) : null),
          h("ol", { class: "bp-ins" }, l.slice(0, 3).map((r) => h("li", {},
            h("div", { class: "bp-ins-row" },
              h("a", { class: "mono", style: "font-weight:600", href: withHrc(`#/t/${encodeURIComponent(r.brand)}/${encodeURIComponent(r.insert_code)}?m=${encodeURIComponent(wnr)}&g=${encodeURIComponent(r.grade)}`, hrc), text: r.insert_code }),
              h("b", { class: "mono", text: r.vc_median_m_min != null ? `${vc(r.vc_median_m_min)} ${vcUnit()}` : "—" })),
            h("div", { class: "small" }, h("span", { class: "mono", text: r.grade }), " ", basisTag(r)),
            h("div", { class: "small muted", text: [r.cut_class ? `${r.cut_class} chipbreaker ${r.chipbreaker}` : (r.chipbreaker ? `chipbreaker ${r.chipbreaker}` : ""),
              fnRange(r.cb_fn_min, r.cb_fn_max, "fn"), APPS[r.application]].filter(Boolean).join(" · ") }))))))) 
        : h("p", { class: "card empty", text: `No ${cut} inserts with a classed chipbreaker. Choose "Any cut" to see every insert.` }),
      unclassed.length ? h("p", { class: "small muted", style: "margin:0", text: `${unclassed.map(brandShort).join(", ")}: no chipbreaker feed windows, so not shown for "${cut}". Choose "Any cut" to see them.` }) : null,
      h("p", { class: "small muted", style: "margin:0;max-width:880px", text: `Each insert takes the grade it is sold in that suits ${mname} best: grades with catalog speeds for this material first, then the brand's catalog recommendation, then the fastest. Up to 3 inserts per brand; open one for its full speeds and feed window.` })];
  }

  // ---------- speeds & feeds ----------
  const PAGE = 20;              // rows per page; "Show next 20" adds the next
  const fnTop = (r) => Math.max(...[r.fn_max, r.fn_mid, r.fn_min].filter((x) => x != null), -1);
  const byFit = (a, b) => ((b.grade_fit_pct ?? -1) - (a.grade_fit_pct ?? -1)) || (a.code_inferred - b.code_inferred) || ((b.vc_typical_m_min || 0) - (a.vc_typical_m_min || 0));
  const SORTS = {
    // best fit takes turns between brands: each brand's best row, then each brand's second, so one brand's many
    // 100% rows don't fill the first page
    fit: { label: "Best fit (100% first)", prep: (l) => { const per = new Map(); l.slice().sort(byFit).forEach((r) => { const n = per.get(r.brand) || 0; r._rk = n; per.set(r.brand, n + 1); }); },
      cmp: (a, b) => (a._rk - b._rk) || byFit(a, b) || (a.brand < b.brand ? -1 : 1) },
    speed: { label: "Fastest start speed", cmp: (a, b) => ((b.vc_typical_m_min || 0) - (a.vc_typical_m_min || 0)) || byFit(a, b) },
    feed: { label: "Highest feed", cmp: (a, b) => (fnTop(b) - fnTop(a)) || byFit(a, b) },
    brand: { label: "Brand A–Z", cmp: (a, b) => (a.brand < b.brand ? -1 : a.brand > b.brand ? 1 : 0) || byFit(a, b) },
    catalog: { label: "Catalog first, estimates last", cmp: (a, b) => (a.code_inferred - b.code_inferred) || byFit(a, b) }
  };
  // ISO 1832 insert shape letters
  const SHAPES = { C: "80° rhombic", D: "55° rhombic", E: "75° rhombic", K: "55° parallelogram", L: "rectangle", M: "86° rhombic",
    R: "round", S: "square", T: "triangle", V: "35° rhombic", W: "80° trigon" };
  const SHAPE_ORDER = ["C", "D", "W", "T", "S", "V", "R"];
  const STD_RADII = [0.1, 0.2, 0.4, 0.8, 1.2, 1.6, 2.4, 3.2];     // ISO corner radii offered in the menu
  const FILTER_KEYS = ["shape", "re", "cut"];
  const FILTER_LABEL = { shape: "Insert shape", re: "Corner radius", cut: "Cut" };
  const FILTER_ANY = { shape: "Any shape", re: "Any radius", cut: "Any cut" };
  async function speedsView(wnr, q, alive) {
    view.replaceChildren(h("p", { class: "loading", text: "Loading…" }));
    const app = q.get("app") || "GENERAL TURNING";
    const brand = q.get("brand") || "";
    const est = q.get("est") !== "0";
    const dia = q.get("dia") ? +q.get("dia") : null;           // stored in mm
    const hrc = hrcOf(q);
    const setQ = (k, v) => { const n = new URLSearchParams(q); if (v === null || v === "") n.delete(k); else n.set(k, v); go(["m", wnr, "speeds"], n); };
    rerender = () => speedsView(wnr, q, alive);
    try {
      // the material, its overview and every row for the operation in one go (one call returns all rows as one value)
      // (turning: the best picks too, for the rows' example inserts; asked at the same time, not after)
      const [m, ov, all, bpAll] = await Promise.all([loadMaterial(wnr), api("material_overview", { p_wnr: wnr, p_hrc: hrc }),
        api("material_recommendations_all", { p_wnr: wnr, p_application: app, p_diameter_mm: dia, p_brand: brand || null, p_include_inferred: est, p_hrc: hrc }),
        TURN_APPS.has(app) ? api("best_picks", { p_wnr: wnr, p_application: app, p_hrc: hrc }).catch(() => []) : []]);
      const appBrands = ov.filter((r) => r.application === app);
      const brandEmpty = !!brand && !appBrands.some((r) => r.brand === brand);
      const rows = brandEmpty ? [] : all;
      if (!alive()) return;
      if (!m) { view.replaceChildren(h("div", { class: "error", text: `No material ${wnr}.` })); return; }
      rememberMaterial(m);
      const apps = Object.keys(APPS).filter((a) => ov.some((r) => r.application === a));
      const have = new Set(appBrands.map((r) => r.brand));
      const brands = allBrands(have);
      const diaInput = h("input", { id: "dia", type: "text", inputmode: "decimal", placeholder: "drills, mills, reamers", value: dia != null ? len(dia) : "" });
      diaInput.addEventListener("change", () => {
        const v = parseFloat(diaInput.value.replace(",", "."));
        setQ("dia", isFinite(v) && v > 0 ? String(settings.inch ? +(v * 25.4).toFixed(3) : v) : null);
      });
      const milling = app === "MILLING";
      const target = engTarget(q);
      let list = milling ? applyEngagement(rows, R_REC, target) : rows;
      const turning = TURN_APPS.has(app);
      // turning: the inserts each grade is sold in as [shape, corner radius, cut], for the menus
      const keyOf = (r) => r.brand + "|" + r.grade;
      const allKeys = [...new Map(list.map((r) => [keyOf(r), { brand: r.brand, grade: r.grade }])).values()];
      const facets = new Map();
      if (turning && allKeys.length) {
        (await api("grade_facets", { p_application: app, p_picks: allKeys }).catch(() => [])).forEach((x) => facets.set(x.brand + "|" + x.grade, x));
        if (!alive()) return;
      }
      const combos = [...facets.values()].flatMap((x) => x.combos || []);
      const uniq = (xs) => [...new Set(xs.filter((x) => x != null && x !== ""))];
      const opts = {
        shape: uniq(combos.map((c) => c[0])).sort((a, b) => (SHAPE_ORDER.indexOf(a) + 1 || 99) - (SHAPE_ORDER.indexOf(b) + 1 || 99) || a.localeCompare(b)),
        re: uniq(combos.map((c) => c[1] != null && STD_RADII.includes(+c[1]) ? String(+c[1]) : null)).sort((a, b) => a - b),
        cut: CUTS.filter((c) => combos.some((x) => x[2] === c))
      };
      const bp = turning && list.length ? bpAll : [];
      const iso = new Map(bp.map((p) => [p.brand, p.iso_group]));
      // sort, filters and how many rows are shown change on the page itself (no reload); the address keeps them
      let sort = SORTS[q.get("sort")] ? q.get("sort") : "fit";
      const F = {};
      for (const k of FILTER_KEYS) F[k] = opts[k].includes(q.get(k)) ? q.get(k) : "";
      let shown = PAGE;
      const exCache = new Map();          // shape|radius|brand|grade -> example inserts
      const keepQ = () => { const n = new URLSearchParams(q); sort === "fit" ? n.delete("sort") : n.set("sort", sort);
        for (const k of FILTER_KEYS) F[k] ? n.set(k, F[k]) : n.delete(k);
        q = n; history.replaceState(null, "", "#/" + ["m", wnr, "speeds"].map(encodeURIComponent).join("/") + "?" + n.toString()); };
      const passes = (r) => {
        const fx = facets.get(keyOf(r));
        if (F.shape || F.re || F.cut) return !!fx && (fx.combos || []).some((c) =>
          (!F.shape || c[0] === F.shape) && (!F.re || (c[1] != null && String(+c[1]) === F.re)) && (!F.cut || c[2] === F.cut));
        return true;
      };
      const tableBox = h("div", { class: "card tablebox" });
      const more = h("div", { class: "more-row" });
      const countEl = h("span", { class: "mono muted" });
      async function paint() {
        const mine = ++paintSeq;
        const l = list.filter(passes);
        if (SORTS[sort].prep) SORTS[sort].prep(l);
        l.sort(SORTS[sort].cmp);
        const page = l.slice(0, shown);
        if (turning && page.length) {
          const ck = (r) => F.shape + "|" + F.re + "|" + keyOf(r);
          const need = [...new Map(page.filter((r) => !exCache.has(ck(r))).map((r) => [keyOf(r), { brand: r.brand, grade: r.grade, iso: iso.get(r.brand) || null }])).values()];
          if (need.length) {
            const ex = await api("pick_inserts", Object.assign({ p_application: app, p_picks: need },
              F.shape ? { p_shape: F.shape } : {}, F.re ? { p_radius: +F.re } : {})).catch(() => []);
            if (mine !== paintSeq || !alive()) return;
            need.forEach((k) => exCache.set(F.shape + "|" + F.re + "|" + k.brand + "|" + k.grade, []));
            ex.forEach((e) => exCache.set(F.shape + "|" + F.re + "|" + e.brand + "|" + e.grade, e.examples || []));
          }
          // a chosen cut keeps that class's example insert where the grade has one
          const exOf = (r) => { const e = exCache.get(ck(r)) || []; const c = F.cut ? e.filter((x) => x.class === F.cut) : e; return c.length ? c : e; };
          fillRowFeeds(page, page.map((r) => ({ brand: r.brand, grade: r.grade, examples: exOf(r) })), app, iso, list);
          page.forEach((r) => { r._wnr = wnr; r._hrc = hrc; });
        }
        countEl.textContent = `${nf(page.length)} of ${nf(l.length)} rows`;
        const any = FILTER_KEYS.some((k) => F[k]);
        tableBox.replaceChildren(page.length ? speedsTable(page, milling)
          : h("p", { class: "empty", style: "margin:0;padding:16px" }, any ? "No rows match these filters. " : "No rows for this filter.",
              any ? h("button", { type: "button", class: "chip", text: "Clear filters", onclick: () => { FILTER_KEYS.forEach((k) => { F[k] = ""; if (sels[k]) sels[k].value = ""; }); shown = PAGE; keepQ(); paint(); } }) : null));
        const left = l.length - page.length;
        more.replaceChildren(left > 0 ? h("button", { type: "button", class: "chip more-btn", text: `Show next ${Math.min(PAGE, left)}`,
          onclick: () => { shown += PAGE; paint(); } }) : null);
      }
      let paintSeq = 0;
      const sortSel = h("select", { id: "sort" }, Object.entries(SORTS).map(([k, v]) => h("option", { value: k, text: v.label })));
      sortSel.value = sort;
      sortSel.addEventListener("change", () => { sort = sortSel.value; shown = PAGE; keepQ(); paint(); });
      // one dropdown per filter that has something to choose from
      const optText = {
        shape: (x) => SHAPES[x] ? `${x} · ${SHAPES[x]}` : x,
        re: (x) => radiusText(x),
        cut: (x) => cap(x)
      };
      const sels = {};
      for (const k of FILTER_KEYS) {
        if (!opts[k].length) continue;
        const sel = h("select", { id: "f-" + k }, h("option", { value: "", text: FILTER_ANY[k] }), opts[k].map((x) => h("option", { value: x, text: optText[k](x) })));
        sel.value = F[k];
        sel.addEventListener("change", () => { F[k] = sel.value; shown = PAGE; keepQ(); paint(); });
        sels[k] = sel;
      }
      const filterFields = FILTER_KEYS.filter((k) => sels[k]).map((k) => h("div", { class: "field" }, h("label", { for: "f-" + k, class: "label", text: FILTER_LABEL[k] }), sels[k]));
      const brandSel = h("select", { id: "brand" }, h("option", { value: "", text: "All brands" }),
        brands.map((b) => h("option", { value: b, text: brandShort(b) + (have.has(b) ? "" : " (no data)") })));
      brandSel.value = brand;
      brandSel.addEventListener("change", () => setQ("brand", brandSel.value || null));
      const setEng = (t) => { const n = new URLSearchParams(q); n.set("ae", String(t.ae)); n.set("ap", String(t.ap)); go(["m", wnr, "speeds"], n); };
      setView(
        h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, h("a", { href: "#/", text: "Search" }), h("span", { "aria-hidden": "true", text: "/" }),
          h("a", { href: withHrc("#/m/" + encodeURIComponent(wnr), hrc), text: matName(m).name }), h("span", { "aria-hidden": "true", text: "/" }),
          h("span", { style: "color:var(--ink);font-weight:600", text: APPS[app] })),
        h("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-end;gap:12px" },
          h("div", {}, h("h1", { style: "font-size:clamp(26px,4vw,34px)", text: `${APPS[app]} in ${matName(m).name}` + condTitle(hrc) }),
            h("p", { class: "muted", style: "margin:6px 0 0", text: "Catalog starting values. Tap a row with an insert code to open that insert." })),
          countEl),
        h("section", { class: "card filters f-grid", "aria-label": "Filters" },
          conditionBar(m, hrc, (v) => setQ("hrc", v ? String(v) : null)),
          h("div", { class: "field" }, h("label", { for: "app", class: "label", text: "Operation" }),
            (() => { const s = h("select", { id: "app" }, apps.map((a) => h("option", { value: a, text: APPS[a] }))); s.value = app; s.addEventListener("change", () => { const n = new URLSearchParams(q); n.set("app", s.value); n.delete("brand"); FILTER_KEYS.forEach((k) => n.delete(k)); go(["m", wnr, "speeds"], n); }); return s; })()),
          h("div", { class: "field" }, h("label", { for: "brand", class: "label", text: "Brand" }), brandSel),
          h("div", { class: "field" }, h("label", { for: "sort", class: "label", text: "Sort by" }), sortSel),
          filterFields,
          ["GENERAL TURNING", "PARTING AND GROOVING", "THREAD TURNING"].includes(app) ? null : h("div", { class: "field" }, h("label", { for: "dia", class: "label", text: `Tool diameter (${lenUnit()})` }), diaInput),
          h("label", { class: "check" }, (() => { const c = h("input", { type: "checkbox" }); c.checked = est; c.addEventListener("change", () => setQ("est", c.checked ? null : "0")); return c; })(), "Include estimates")),
        hardNote(hrc),
        milling ? engagementPanel(target, setEng) : null,
        app === "GENERAL TURNING" ? turningDepthNote() : null,
        rows.length ? [tableBox, more]
          : h("p", { class: "card empty", text: brandEmpty ? NO_TOOLS : dia != null ? "No rows for this diameter. Clear the diameter to see every row."
            : hrc ? `No ${APPS[app] ? APPS[app].toLowerCase() : ""} speeds for this material ${hrc === AGED ? "aged" : `at ${hrc} HRC`}. Choose another condition or operation.` : "No rows for this filter." }),
        h("p", { class: "small muted", style: "margin:0;max-width:880px", text: "Where a catalog pairs each speed with a feed, the range reads speed at light · start · heavy feed. Where it gives only a speed window, the start is the middle of the window. Grade fit: the grade's speed relative to the brand's fastest grade for this material group (100% = fastest). Tables printed per tool diameter apply to the nearest printed size. A brand that prints nothing for this material and operation gets estimated rows (source: CNCpal machinability estimate): its printed rows for the same grade on its other material groups, speed scaled by machinability %, feeds as printed." }));
      if (rows.length) await paint();
    } catch (err) { showError(view, err); }
  }
  /* Speeds-table rows of turning operations: each grade's example inserts (r._examples, full code with grade,
   * linked to the insert's page for that grade) and, where the catalog prints no feed, the feed filled in the
   * order of the Best picks cards: the examples' chipbreaker windows, thread pitch, the median of the other
   * brands' printed feeds in this table, else 0.2-0.6 x corner radius. */
  function fillRowFeeds(rows, examples, app, iso, all = rows) {
    const ex = new Map(examples.map((e) => [e.brand + "|" + e.grade, e.examples || []]));
    const per = new Map();     // brand -> printed [lo, hi] medians, from every row of the table, not just the page
    for (const r of all) if (!r.code_inferred && r.feed_type === "fn" && r.fn_min != null && r.fn_max != null)
      (per.get(r.brand) || per.set(r.brand, []).get(r.brand)).push([r.fn_min, r.fn_max]);
    for (const r of rows) {
      const all = ex.get(r.brand + "|" + r.grade) || [];
      r._examples = all;
      if (r.fn_min != null || r.fn_mid != null || r.fn_max != null || r.feed_type !== "fn") continue;
      const win = all.filter((e) => e.fn_min != null);
      if (win.length) {
        r._feeds = [Math.min(...win.map((e) => e.fn_min)), null, Math.max(...win.map((e) => e.fn_max))];
        r._win = `catalog feed window of ${win.map((e) => e.chipbreaker).filter(Boolean).join(", ")}`;
      } else if (app === "THREAD TURNING") {
        r._pitch = true;
      } else {
        const others = [...per.entries()].filter(([b]) => b !== r.brand).map(([, l]) => [median(l.map((x) => x[0])), median(l.map((x) => x[1]))]);
        if (others.length >= 2) {
          r._feeds = [r3(median(others.map((x) => x[0]))), null, r3(median(others.map((x) => x[1])))];
          r._calc = `calculated: median of ${others.length} other brands' catalog feeds for this material`;
        } else {
          const g = iso.get(r.brand), re = median(all.map((e) => e.corner_radius_mm)) || 0.8, f = ISO_FEED[g] || 1;
          r._feeds = [r3(0.2 * re * f), null, r3(0.6 * re * f)];
          r._calc = `calculated: 0.2–0.6 × corner radius ${len(re)} ${lenUnit()}${f !== 1 ? `, × ${f} for ISO ${g}` : ""}`;
        }
      }
    }
  }
  const insertHref = (r, e) => withHrc(`#/t/${encodeURIComponent(r.brand)}/${encodeURIComponent(e.code)}?m=${encodeURIComponent(r._wnr || "")}&g=${encodeURIComponent(r.grade)}`, r._hrc);
  function speedsTable(rows, milling) {
    return h("table", { class: "rtable" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col", text: "Brand · grade" }), h("th", { scope: "col", text: "Grade fit" }),
        h("th", { scope: "col", text: "Material class" }), h("th", { scope: "col", text: "Tool · operation" }),
        h("th", { scope: "col", class: "num", text: `Start Vc · ${vcUnit()}` }), h("th", { scope: "col", text: "Vc range" }),
        h("th", { scope: "col", text: "Feed" }), h("th", { scope: "col", text: "Source" }))),
      h("tbody", {}, rows.map((r) => {
        const paired = r.vc_mid_m_min != null && r.fn_mid != null && r.vc_min_m_min != null;
        const range = r.vc_min_m_min != null && r.vc_max_m_min != null
          ? (paired ? `${vc(r.vc_min_m_min)} · ${vc(r.vc_mid_m_min)} · ${vc(r.vc_max_m_min)}` : `${vc(r.vc_min_m_min)} – ${vc(r.vc_max_m_min)}`) : r.vc_max_m_min != null ? `≤ ${vc(r.vc_max_m_min)}` : "—";
        const dia = r.dc_min_mm != null ? ` · Ø ${len(r.dc_min_mm)}${r.dc_max_mm != null && r.dc_max_mm !== r.dc_min_mm ? "–" + len(r.dc_max_mm) : ""} ${lenUnit()}` : "";
        const ex = r._examples || [];
        const href = ex.length ? insertHref(r, ex[0]) : null;
        const tr = h("tr", { class: [r.code_inferred ? "estimate" : "", href ? "row-link" : ""].filter(Boolean).join(" ") || null },
          h("th", { scope: "row", class: "c-who", style: "font-weight:400" }, h("div", { class: "small muted", text: brandShort(r.brand) }),
            ex.length ? h("a", { class: "mono", style: "font-weight:600;font-size:15px", href, text: ex[0].label }) : h("div", { class: "mono", style: "font-weight:600;font-size:15px", text: r.grade }),
            ex.length > 1 ? h("div", { class: "small muted" }, "also ", ex.slice(1, 3).map((e, i) => [i ? ", " : "", h("a", { class: "mono", href: insertHref(r, e), text: e.label })]).flat()) : null),
          h("td", { class: "c-fit", "data-label": "Grade fit" }, r.grade_fit_pct != null ? h("div", { class: "fit" }, h("i", {}, h("b", { style: `width:${Math.round(r.grade_fit_pct)}%` })), h("span", { class: "mono small", text: Math.round(r.grade_fit_pct) + "%" })) : "—"),
          h("td", { class: "c-mat" }, h("div", { class: "mono small", text: `${brandShort(r.brand)} material group ${r.brand_material_code}` }), r.code_inferred ? h("span", { class: "est", text: "ESTIMATE" }) : null,
            h("div", { class: "small muted", text: (r.brand_material || "").replace(new RegExp("^" + String(r.brand_material_code).replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "\\s+"), "").slice(0, 60) })),
          h("td", { class: "c-tool" }, h("div", { text: r.tool_family ? `Catalog table: ${r.tool_family}` : APPS[r.application] }), h("div", { class: "small muted", text: (r.operation || "") + dia }),
            milling && r._engNote ? h("div", { class: "engnote", text: r._engNote }) : null,
            r.modifiers && r.modifiers.catalog_note ? h("div", { class: "small muted", text: "⚠ " + r.modifiers.catalog_note }) : null,
            r.modifiers && r.modifiers.machinability_estimate ? h("div", { class: "engnote", text: EST_NOTE }) : null),
          h("td", { class: "num big c-vc", "data-label": `Start Vc · ${vcUnit()}`, text: r.vc_typical_m_min != null ? String(vc(r.vc_typical_m_min)) : "—" }),
          h("td", { class: "mono nowrap c-range", "data-label": `Vc range · ${vcUnit()}`, text: range }),
          r._pitch ? h("td", { class: "mono nowrap c-feed", "data-label": "Feed", text: "= thread pitch" }) : feedCell(r, R_REC),
          h("td", { class: "small muted c-src" }, r.code_inferred || (r.modifiers && r.modifiers.machinability_estimate)
            ? `${r.source || ""}${r.page ? " p. " + r.page : ""}` : srcNote(r.brand, r.source, r.page)));
        // the whole row opens the first example insert's page for this grade (links inside keep their own target)
        if (href) tr.addEventListener("click", (e) => { if (!e.target.closest("a")) location.hash = href; });
        return tr;
      })));
  }


  // ---------- turning: static depth-of-cut view ----------
  // Turning catalogs pair speed with feed, not with depth of cut, so turning gets no slider: the insert's
  // catalog window is shown as a static gauge (range, start mark) on the tool page.
  function gauge(label, lo, start, hi, fmt, unit, printed) {
    const top = hi * 1.2;
    const pct = (x) => Math.max(0, Math.min(100, (x / top) * 100));
    return h("div", { class: "gauge" },
      h("div", { class: "gauge-head" }, h("span", { class: "label", text: label }),
        h("span", {}, h("strong", { text: `${fmt(lo)} – ${fmt(hi)}` }), ` ${unit}`)),
      h("div", { class: "gauge-track", role: "img", "aria-label": `${label}: ${fmt(lo)} to ${fmt(hi)} ${unit}, start ${fmt(start)}` },
        h("div", { class: "gauge-fill", style: `left:${pct(lo)}%;width:${pct(hi) - pct(lo)}%` }),
        h("div", { class: "gauge-start", style: `left:${pct(start)}%` })),
      h("div", { class: "gauge-scale small muted mono" }, h("span", { text: "0" }), h("span", { text: `start ${fmt(start)}${printed ? "" : " (middle)"}` }), h("span", { text: fmt(top) })));
  }
  function windowGauge(w) {
    return h("div", { style: "display:flex;flex-direction:column;gap:14px" },
      gauge("Depth of cut ap", w.ap_min_mm, w.ap_start_mm, w.ap_max_mm, (x) => len(x, 3), lenUnit(), w.start_printed),
      gauge("Feed fn", w.fn_min_mm_rev, w.fn_start_mm_rev, w.fn_max_mm_rev, (x) => feed(x, "fn"), feedUnit("fn"), w.start_printed),
      srcNote(w.brand, w.source, w.page));
  }
  function turningDepthNote() {         // one line; tap to read the rest
    return h("details", { class: "card note-fold" },
      h("summary", {}, h("b", { text: "Depth of cut: " }), h("span", { class: "muted", text: "the speeds hold across the insert's depth range" })),
      h("p", { style: "margin:8px 0 0", class: "muted", text: "Turning catalogs pair each speed with a feed, not with a depth of cut, so the speeds below hold across the insert's depth range. That range depends on the insert's chipbreaker: open an insert (search its code) to see its catalog depth and feed window." }));
  }


  // ---------- tool lookup ----------
  async function toolView(brand, code, q, alive) {
    const wnr = q.get("m") || (lastMaterial && lastMaterial.wnr) || "1.7225";
    const hrc = hrcOf(q);
    rerender = () => toolView(brand, code, q, alive);
    view.replaceChildren(h("p", { class: "loading", text: "Loading…" }));
    try {
      const [tools, m, sp0, win] = await Promise.all([
        api("search_tools", { q: code, max_results: 5 }), loadMaterial(wnr),
        api("tool_speeds", { p_code: code, p_wnr: wnr, p_brand: brand, max_rows: 400, p_hrc: hrc }),
        api("tool_feed_window", { p_code: code, p_brand: brand })]);
      if (!alive()) return;
      const t = tools.find((x) => x.brand === brand && x.code === code) || tools[0];
      if (!t) { view.replaceChildren(h("div", { class: "error", text: `No tool ${code}.` })); return; }
      const mname = m ? matName(m).name : wnr;
      const w = win[0];
      // every grade is its own tool (its own speed, feed and depth of cut): with more than one, ask which first
      const grades = [...new Set([...(t.grades || []), ...sp0.map((r) => r.grade)])].filter(Boolean);
      const grade = q.get("g") || (grades.length === 1 ? grades[0] : null);
      const choosing = !grade && grades.length > 1;
      const sp = grade ? sp0.filter((r) => r.grade === grade) : sp0;
      const withGrade = (g) => { const n = new URLSearchParams(q); if (g) n.set("g", g); else n.delete("g"); return n; };
      const est = sp.some((r) => r.code_inferred);
      const estimateNote = h("p", { class: "note-est", hidden: true });
      const milling = sp.some((r) => r.application === "MILLING");
      const target = engTarget(q);
      const rowsShown = milling ? applyEngagement(sp, R_TOOL, target).sort((a, b) =>
        ((a.recommendation === "recommended" ? 0 : 1) - (b.recommendation === "recommended" ? 0 : 1)) || ((b.vc_start_m_min || 0) - (a.vc_start_m_min || 0))) : sp;
      const setEng = (tg) => { const n = new URLSearchParams(q); n.set("ae", String(tg.ae)); n.set("ap", String(tg.ap)); go(["t", brand, code], n); };
      // material picker
      const matInput = h("input", { id: "mat", type: "search", autocomplete: "off", placeholder: "4140, 316L, Inconel 718 …", value: "" });
      const matList = h("div", { class: "card dropdown", hidden: true });
      let mt = null, mseq = 0;
      matInput.addEventListener("input", () => {
        clearTimeout(mt);
        mt = setTimeout(async () => {
          const mine = ++mseq, v = matInput.value;
          if (v.trim().length < 2) { matList.hidden = true; return; }
          const ms = await api("search_materials", { q: v, max_results: 6 }).catch(() => []);
          if (mine !== mseq) return;
          matList.replaceChildren(...ms.map((x) => h("button", { type: "button", onclick: () => { const n = new URLSearchParams(q); n.set("m", x.wnr); n.delete("hrc"); go(["t", brand, code], n); } },
            h("span", { class: "mono", style: "font-weight:600", text: matName(x).name }), h("span", { class: "small muted", text: [wnrOf(x) && `W.-Nr. ${x.wnr}`, family(x.family)].filter(Boolean).join(" · ") }))));
          matList.hidden = !ms.length;
        }, 180);
      });
      setView(
        h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, h("a", { href: "#/", text: "Search" }), h("span", { "aria-hidden": "true", text: "/" }), h("span", { style: "color:var(--ink);font-weight:600", text: "Tool" })),
        h("section", { class: "card tool-head", "aria-labelledby": "tool" },
          h("div", {},
            h("div", { class: "eyebrow", text: `${brandShort(t.brand)} · ${(t.applications || []).map((a) => APPS[a] || a).join(", ")}` }),
            h("h1", { id: "tool", text: grade && !t.code.includes(grade) ? `${t.code} ${grade}` : t.code }),
            h("p", { class: "muted", style: "margin:0", text: t.product_family || "" }),
            h("dl", { class: "names" },
              // every grade the tool is sold in, in a dropdown: switch grade here instead of going back to the grade cards
              grade ? h("div", { class: "grade-row" }, h("dt", {}, h("label", { for: "grade-sel", text: grades.length > 1 ? `Grade · ${grades.length} sold` : "Grade" })),
                  h("dd", {}, grades.length > 1 ? (() => {
                    const sel = h("select", { id: "grade-sel", class: "grade-sel mono" }, grades.map((g) => h("option", { value: g, text: g })));
                    sel.value = grade;
                    sel.addEventListener("change", () => go(["t", brand, code], withGrade(sel.value)));
                    return sel;
                  })() : h("span", { class: "mono", text: grade })))
                : h("div", {}, h("dt", { text: "Sold in" }), h("dd", { style: "font-size:15px", text: grades.join(", ") || "—" })),
              h("div", {}, h("dt", { text: "Diameter" }), h("dd", { text: t.dc_min_mm != null ? `${len(t.dc_min_mm)} ${lenUnit()}` : "—" })))),
          h("div", { class: "window" },
            h("span", { class: "label", text: "Catalog working window" }),
            w ? windowGauge(w)
              : h("span", { class: "small muted", text: "The catalog prints no separate feed window for this tool; the feeds are in the table below." }))),
        h("section", { style: "display:flex;flex-direction:column;gap:10px;max-width:760px" },
          h("label", { for: "mat", class: "label", text: `Material: ${mname} (W.-Nr. ${wnr}) — change it` }), matInput, matList,
          conditionBar(m, hrc, (v) => { const n = new URLSearchParams(q); if (v) n.set("hrc", String(v)); else n.delete("hrc"); go(["t", brand, code], n); })),
        choosing ? gradeChooser(brand, code, grades, sp0, mname, withGrade, w) : [h("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:8px" },
          h("h2", { text: `Speeds and feeds in ${mname}` + condTitle(hrc) }), h("span", { class: "mono muted", text: `${rowsShown.length} rows` })),
        milling ? engagementPanel(target, setEng) : null,
        est ? h("p", { class: "note-est", text: estNote(t.brand, mname, wnr, sp) }) : null,
        sp.length ? h("div", { class: "card tablebox" }, toolTable(rowsShown, milling))
          : h("p", { class: "card empty", text: hrc
            ? (hrc >= 40 ? `No catalog speeds for this tool in ${mname} hardened to ${hrc} HRC: brands print hardened speeds mostly for CBN, ceramic and hard-milling grades.` : `No catalog speeds for this tool in ${mname}, ${condLabel(hrc)}.`)
            : `No catalog speeds for this tool in ${mname}: the brand prints none for this tool family and material, or the tool isn't sold in a grade for it.` }),
        !sp.length && grade ? estimateNote : null]);
      // a grade with no catalog speeds for this material: the material page's figure for it is an estimate
      if (!sp.length && grade && !choosing) {
        const app = (t.applications || [])[0];
        const mr = app ? await api("material_recommendations", { p_wnr: wnr, p_application: app, p_brand: brand, p_include_inferred: true, max_rows: 2000, p_hrc: hrc }).catch(() => []) : [];
        const mine = mr.filter((r) => r.grade === grade);
        if (alive() && mine.length && mine.every((r) => r.modifiers && r.modifiers.machinability_estimate)) {
          const v = median(mine.map((r) => r.vc_typical_m_min));
          estimateNote.replaceChildren(h("span", { text: `${brandShort(brand)} prints no ${(APPS[app] || app).toLowerCase()} speeds for ${grade} in ${mname}. The ${v != null ? vc(v) + " " + vcUnit() + " " : ""}figure on the material's speeds table is CNCpal's machinability estimate: the speeds ${brandShort(brand)} prints for ${grade} on its other material groups, scaled by machinability %. ` }),
            h("a", { href: withHrc(`#/m/${encodeURIComponent(wnr)}/speeds?app=${encodeURIComponent(app)}&brand=${encodeURIComponent(brand)}`, hrc), text: "See the estimate" }));
          estimateNote.hidden = false;
        }
      }
    } catch (err) { showError(view, err); }
  }
  // "Which grade?": one card per grade with its start speed and feed in the chosen material
  function gradeChooser(brand, code, grades, rows, mname, withGrade, w) {
    const info = grades.map((g) => {
      const rs = rows.filter((r) => r.grade === g);
      const vcs = rs.map((r) => r.vc_start_m_min).filter((x) => x != null).sort((a, b) => a - b);
      const lo = Math.min(...rs.map((r) => r.fn_min_mm_rev ?? r.fn_mid_mm_rev).filter((x) => x != null));
      const hi = Math.max(...rs.map((r) => r.fn_max_mm_rev ?? r.fn_mid_mm_rev).filter((x) => x != null));
      return { g, n: rs.length, rec: rs.some((r) => r.recommendation === "recommended"), est: rs.length > 0 && rs.every((r) => r.code_inferred),
        vc: vcs.length ? vcs[Math.floor(vcs.length / 2)] : null, lo: isFinite(lo) ? lo : null, hi: isFinite(hi) ? hi : null,
        ft: (rs.find((r) => r.feed_type) || {}).feed_type || "fn" };
    }).sort((a, b) => (b.n > 0) - (a.n > 0) || (a.est - b.est) || (b.rec - a.rec) || ((b.vc || 0) - (a.vc || 0)) || a.g.localeCompare(b.g));
    return h("section", { "aria-labelledby": "pick-grade", style: "display:flex;flex-direction:column;gap:10px" },
      h("h2", { id: "pick-grade", text: "Which grade?" }),
      h("p", { class: "muted", style: "margin:0;max-width:880px", text: `${code} is sold in ${grades.length} grades. Each grade is its own insert with its own speed, feed and depth of cut: choose one to see them in ${mname}.` }),
      h("div", { class: "bp-grid" }, info.map((x) => h("a", { class: "card bp-card bp-link" + (x.est ? " estimate" : ""), href: "#/t/" + encodeURIComponent(brand) + "/" + encodeURIComponent(code) + "?" + withGrade(x.g) },
        h("div", { class: "bp-head" }, h("b", { class: "mono", text: code.includes(x.g) ? code : `${code} ${x.g}` }),
          x.rec ? h("span", { class: "basis basis-cat", text: "Catalog first choice" }) : null, x.est ? h("span", { class: "est", text: "ESTIMATE" }) : null),
        x.n ? h("dl", { class: "bp-facts" },
            h("div", {}, h("dt", { text: `Start Vc · ${vcUnit()}` }), h("dd", { class: "mono", text: x.vc != null ? String(vc(x.vc)) : "—" })),
            // the insert's catalog window where printed (the same for every grade), else the speed table's feeds
            w ? h("div", {}, h("dt", { text: "Feed" }), h("dd", { class: "mono", text: fnRange(w.fn_min_mm_rev, w.fn_max_mm_rev, "fn") }))
              : h("div", {}, h("dt", { text: "Feed" }), h("dd", { class: "mono", text: x.lo != null ? fnRange(x.lo, x.hi, x.ft) : "—" })),
            w && w.ap_min_mm != null ? h("div", {}, h("dt", { text: `Depth of cut ap · ${lenUnit()}` }), h("dd", { class: "mono", text: `${len(w.ap_min_mm, 3)} – ${len(w.ap_max_mm, 3)}` })) : null)
          : h("p", { class: "small muted", style: "margin:0", text: `No catalog speeds for this grade in ${mname}.` }),
        h("span", { class: "bp-more", text: "Open speeds and feeds →" })))));
  }
  function toolTable(rows, milling) {
    return h("table", { class: "rtable rtable-tool" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col", text: "Grade" }), h("th", { scope: "col", text: "Material class" }), h("th", { scope: "col", text: "Table · operation" }),
        h("th", { scope: "col", class: "num", text: `Start Vc · ${vcUnit()}` }), h("th", { scope: "col", text: "Vc range" }), h("th", { scope: "col", text: "Feed" }))),
      h("tbody", {}, rows.map((r) => {
        const paired = r.vc_at_fn_mid_m_min != null && r.fn_mid_mm_rev != null && r.vc_at_fn_min_m_min != null;
        const range = r.vc_at_fn_min_m_min != null && r.vc_at_fn_max_m_min != null
          ? (paired ? `${vc(r.vc_at_fn_min_m_min)} · ${vc(r.vc_at_fn_mid_m_min)} · ${vc(r.vc_at_fn_max_m_min)}` : `${vc(r.vc_at_fn_min_m_min)} – ${vc(r.vc_at_fn_max_m_min)}`) : r.vc_at_fn_max_m_min != null ? `≤ ${vc(r.vc_at_fn_max_m_min)}` : "—";
        const band = r.printed_diameter_mm != null ? `printed for Ø ${len(r.printed_diameter_mm)} ${lenUnit()}`
          : (r.dc_min_mm != null ? `Ø ${len(r.dc_min_mm)}${r.dc_max_mm != null && r.dc_max_mm !== r.dc_min_mm ? "–" + len(r.dc_max_mm) : ""} ${lenUnit()}` : "");
        return h("tr", { class: r.code_inferred ? "estimate" : null },
          h("th", { scope: "row", class: "c-who" }, h("div", { class: "mono", style: "font-weight:600;font-size:15px", text: r.grade }), r.recommendation === "recommended" ? h("div", { class: "first", text: "first choice" }) : null),
          h("td", { class: "c-mat" }, h("div", { class: "mono small", text: r.material_code }), h("div", { class: "small muted", text: [(r.material || "").slice(0, 50), r.hardness].filter(Boolean).join(" · ") })),
          h("td", { class: "c-tool" }, h("div", { text: r.tool_family }), h("div", { class: "small muted", text: [r.operation, band].filter(Boolean).join(" · ") }),
            milling && r._engNote ? h("div", { class: "engnote", text: r._engNote }) : null,
            r.modifiers && r.modifiers.catalog_note ? h("div", { class: "small muted", text: "⚠ " + r.modifiers.catalog_note }) : null,
            r.modifiers && r.modifiers.grade_level ? h("div", { class: "small muted", text: r.modifiers.data_application
              ? `Speeds the catalog prints for grade ${r.grade} under ${(APPS[r.modifiers.data_application] || r.modifiers.data_application).toLowerCase()}: it lists no ${(APPS[r.application] || r.application).toLowerCase()} speeds for this grade.`
              : `Speeds the catalog prints for grade ${r.grade}; its table doesn't name this insert's family.` }) : null),
          h("td", { class: "num big c-vc", "data-label": `Start Vc · ${vcUnit()}`, text: r.vc_start_m_min != null ? String(vc(r.vc_start_m_min)) : "—" }),
          h("td", { class: "mono nowrap c-range", "data-label": `Vc range · ${vcUnit()}`, text: range }),
          feedCell(r, R_TOOL));
      })));
  }

  route();
})();
