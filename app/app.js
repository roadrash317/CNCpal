/* CNCpal web app: search -> material overview -> speeds & feeds, and tool lookup.
 * Plain JavaScript, no build step. Data comes from the Supabase query functions (search_all,
 * search_materials, material_overview, material_recommendations, tool_speeds, tool_feed_window)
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
  const STD_LABEL = { aisi: "AISI / SAE", en: "EN / DIN", wnr: "W.-Nr.", uns: "UNS", jis: "JIS" };
  const vc = (m) => m == null ? null : (settings.inch ? Math.round(m * 3.28084) : Math.round(m));
  const vcUnit = () => settings.inch ? "SFM" : "m/min";
  const len = (mm, dp) => mm == null ? null : (settings.inch ? (mm / 25.4).toFixed(dp == null ? 3 : dp).replace(/^0\./, ".") : String(Math.round(mm * 100) / 100));
  const lenUnit = () => settings.inch ? "in" : "mm";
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
  function matName(m) {
    const by = { aisi: m.aisi_sae, en: m.din_en, wnr: m.wnr, uns: m.uns, jis: m.jis };
    if (by[settings.std]) return { name: by[settings.std], label: STD_LABEL[settings.std] };
    if (m.trade_name) return { name: m.trade_name, label: "trade name" };
    if (m.din_en) return { name: m.din_en, label: "EN / DIN" };
    return { name: m.wnr, label: "W.-Nr." };
  }

  async function api(fn, params) {
    const r = await fetch(`${CFG.supabaseUrl}/rest/v1/rpc/${fn}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", apikey: CFG.anonKey, Authorization: `Bearer ${CFG.anonKey}` },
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
    where.replaceChildren(h("div", { class: "error", role: "alert" },
      "Couldn't reach the CNCpal database (", err.message, "). Check your connection and the key in config.js, then reload."));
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
    if (parts[0] === "m" && parts[1] && parts[2] === "speeds") return speedsView(parts[1], q, alive);
    if (parts[0] === "m" && parts[1]) return materialView(parts[1], alive);
    if (parts[0] === "t" && parts[1] && parts[2]) return toolView(parts[1], parts.slice(2).join("/"), q, alive);
    return searchView(q, alive);
  }
  window.addEventListener("hashchange", route);

  // ---------- header controls ----------
  const stdSel = document.getElementById("std");
  const unitsBtn = document.getElementById("units");
  stdSel.value = settings.std;
  unitsBtn.setAttribute("aria-checked", String(settings.inch));
  stdSel.addEventListener("change", () => { settings.std = stdSel.value; saveSettings(); rerender(); });
  unitsBtn.addEventListener("click", () => {
    settings.inch = !settings.inch; unitsBtn.setAttribute("aria-checked", String(settings.inch)); saveSettings(); rerender();
  });
  let rerender = route;

  // ---------- search ----------
  let lastMaterial = null;   // the material last opened, for tool lookups
  try { lastMaterial = JSON.parse(sessionStorage.getItem("cncpal.material") || "null"); } catch (e) { /* ignore */ }
  function rememberMaterial(m) {
    lastMaterial = { wnr: m.wnr, label: matName(m).name };
    try { sessionStorage.setItem("cncpal.material", JSON.stringify(lastMaterial)); } catch (e) { /* ignore */ }
  }

  function searchView(q, alive) {
    let query = q.get("q") || "";
    const input = h("input", { id: "q", type: "search", value: query, autocomplete: "off",
      placeholder: "4140, 316L, Inconel 718, CNMG120408-PM, SD205A …", "aria-label": "Material or tool code" });
    const heading = h("h2", { class: "label", id: "res", style: "font-size:14px;letter-spacing:.06em;text-transform:uppercase" });
    const list = h("div", { class: "card results", "aria-labelledby": "res" });
    const tries = ["4140", "316L", "Inconel 718", "Ti-6Al-4V", "CNMG120408PM", "SD205A-0840", "04138236"];
    setView(
      h("div", { style: "display:flex;flex-direction:column;gap:12px;max-width:760px" },
        h("h1", { text: "What are you cutting?" }),
        h("p", { class: "lead", text: "Type a material name — AISI, EN / DIN, W.-Nr., UNS, JIS or a trade name — or a tool or insert code from any brand. CNCpal finds it and lines up the catalog speeds and feeds." })),
      h("form", { style: "display:flex;flex-direction:column;gap:8px", onsubmit: (e) => e.preventDefault() },
        h("label", { for: "q", class: "label", text: "Material or tool code" }),
        h("div", { class: "search" },
          h("svg", {}),
          input),
        h("div", { class: "tries" }, h("span", { text: "Try" }),
          tries.map((t) => h("button", { type: "button", class: "pill", text: t, onclick: () => { input.value = t; run(); } })))),
      h("section", { style: "display:flex;flex-direction:column;gap:12px;max-width:980px" }, heading, list,
        h("p", { class: "small muted", style: "margin:0", text: "Best matches first, materials and tools together: exact name or code, whole word, starts with, contains, all words, then close spellings. Machinability: cutting speed relative to C45 / 1045 = 100 %, median across brands." })));
    // magnifier icon (built as SVG)
    const svg = view.querySelector(".search svg");
    svg.outerHTML = '<svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#4E545B" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"></circle><path d="M20 20l-4-4"></path></svg>';
    let timer = null, seq = 0;
    async function run() {
      query = input.value;
      history.replaceState(null, "", "#/?" + new URLSearchParams({ q: query }).toString());
      const mine = ++seq;
      if (query.trim().length < 2) { heading.textContent = "Type at least 2 characters"; list.replaceChildren(); return; }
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
      } catch (err) { if (mine === seq) showError(list, err); }
    }
    input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 180); });
    rerender = () => run();
    input.focus();
    if (query) run(); else { input.value = ""; heading.textContent = "Type at least 2 characters"; }
  }

  function resultRow(r, m, i) {
    const best = i === 0 ? h("span", { class: "badge", text: "Best match" }) : null;
    if (r.kind === "material") {
      const nm = m ? matName(m) : { name: r.label, label: "" };
      const aka = m ? ["wnr", "aisi", "en", "uns", "jis"].map((k) => [k, { aisi: m.aisi_sae, en: m.din_en, wnr: m.wnr, uns: m.uns, jis: m.jis }[k]])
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
          h("div", { class: "stat" }, h("b", { text: m && m.machinability_pct != null ? Math.round(m.machinability_pct) + "%" : "—" }), h("span", { text: "machinability" })),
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
    const names = [["W.-Nr.", m.wnr], ["AISI / SAE", m.aisi_sae], ["EN / DIN", m.din_en], ["UNS", m.uns], ["JIS", m.jis], ["Trade name", m.trade_name]]
      .filter(([, v]) => v && v !== nm.name);
    return h("section", { class: "card mat-head", "aria-labelledby": "mat" },
      h("div", {},
        h("div", { class: "eyebrow", text: [family(m.family), nm.label].filter(Boolean).join(" · ") }),
        h("h1", { id: "mat", text: sub ? `${sub} in ${nm.name}` : nm.name }),
        h("dl", { class: "names" }, names.map(([k, v]) => h("div", {}, h("dt", { text: k }), h("dd", { text: v }))))),
      h("div", { class: "mach" },
        h("span", { class: "label", text: "Machinability" }),
        h("b", { text: m.machinability_pct != null ? Math.round(m.machinability_pct) + "%" : "—" }),
        h("span", { class: "small muted", text: m.machinability_pct != null ? `of C45 / 1045, annealed / soft condition, median of ${m.n_brands} brand${m.n_brands === 1 ? "" : "s"}.` : "Not enough data to compare with C45 / 1045." })));
  }

  async function materialView(wnr, alive) {
    view.replaceChildren(h("p", { class: "loading", text: "Loading…" }));
    rerender = () => materialView(wnr, alive);
    try {
      const [m, ov] = await Promise.all([loadMaterial(wnr), api("material_overview", { p_wnr: wnr })]);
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
        h("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px" },
          h("h2", { text: "Starting speeds by operation" }),
          h("span", { class: "small muted", text: `bar = 10th–90th percentile of each brand's rows, mark = median · Vc in ${vcUnit()}` })),
        anyEst ? h("p", { class: "note-est", text: "Dashed bars are estimates: that brand's catalog doesn't list this material, so CNCpal placed it in one of the brand's groups from the other brands' groups. Treat them as a starting point." }) : null,
        apps.length ? h("div", { class: "grid-apps" }, apps.map((a) => appCard(wnr, a, byApp[a], scale)))
          : h("p", { class: "card empty", text: "No brand prints cutting data for this material yet." }));
    } catch (err) { showError(view, err); }
  }
  function appCard(wnr, app, rows, scale) {
    rows.sort((a, b) => (b.vc_median_m_min || 0) - (a.vc_median_m_min || 0));
    const total = rows.reduce((s, r) => s + r.rows_n, 0);
    const pct = (x) => Math.max(0, Math.min(100, (x / scale) * 100));
    return h("section", { class: "card app-card" },
      h("header", {}, h("h3", { text: APPS[app] }),
        h("a", { href: `#/m/${encodeURIComponent(wnr)}/speeds?app=${encodeURIComponent(app)}`, style: "font-weight:600;text-decoration:none", text: `${nf(total)} rows →` })),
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

  // ---------- speeds & feeds ----------
  async function speedsView(wnr, q, alive) {
    view.replaceChildren(h("p", { class: "loading", text: "Loading…" }));
    const app = q.get("app") || "GENERAL TURNING";
    const brand = q.get("brand") || "";
    const est = q.get("est") !== "0";
    const dia = q.get("dia") ? +q.get("dia") : null;           // stored in mm
    const setQ = (k, v) => { const n = new URLSearchParams(q); if (v === null || v === "") n.delete(k); else n.set(k, v); go(["m", wnr, "speeds"], n); };
    rerender = () => speedsView(wnr, q, alive);
    try {
      const [m, ov, rows] = await Promise.all([loadMaterial(wnr), api("material_overview", { p_wnr: wnr }),
        api("material_recommendations", { p_wnr: wnr, p_application: app, p_diameter_mm: dia, p_brand: brand || null, p_include_inferred: est, max_rows: 3000 })]);
      if (!alive()) return;
      if (!m) { view.replaceChildren(h("div", { class: "error", text: `No material ${wnr}.` })); return; }
      rememberMaterial(m);
      const apps = Object.keys(APPS).filter((a) => ov.some((r) => r.application === a));
      const brands = [...new Set(ov.filter((r) => r.application === app).map((r) => r.brand))];
      const diaInput = h("input", { id: "dia", type: "text", inputmode: "decimal", placeholder: "drills, mills, reamers", value: dia != null ? len(dia) : "" });
      diaInput.addEventListener("change", () => {
        const v = parseFloat(diaInput.value.replace(",", "."));
        setQ("dia", isFinite(v) && v > 0 ? String(settings.inch ? +(v * 25.4).toFixed(3) : v) : null);
      });
      const shown = rows.slice(0, 400);
      setView(
        h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, h("a", { href: "#/", text: "Search" }), h("span", { "aria-hidden": "true", text: "/" }),
          h("a", { href: "#/m/" + encodeURIComponent(wnr), text: matName(m).name }), h("span", { "aria-hidden": "true", text: "/" }),
          h("span", { style: "color:var(--ink);font-weight:600", text: APPS[app] })),
        h("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-end;gap:12px" },
          h("div", {}, h("h1", { style: "font-size:clamp(26px,4vw,34px)", text: `${APPS[app]} in ${matName(m).name}` }),
            h("p", { class: "muted", style: "margin:6px 0 0", text: "Catalog starting values, best grade fit first within each brand." })),
          h("span", { class: "mono muted", text: rows.length > shown.length ? `first ${shown.length} of ${nf(rows.length)} rows` : `${nf(rows.length)} rows` })),
        h("section", { class: "card filters", "aria-label": "Filters" },
          h("div", { class: "field" }, h("label", { for: "app", class: "label", text: "Operation" }),
            (() => { const s = h("select", { id: "app" }, apps.map((a) => h("option", { value: a, text: APPS[a] }))); s.value = app; s.addEventListener("change", () => { const n = new URLSearchParams(q); n.set("app", s.value); n.delete("brand"); go(["m", wnr, "speeds"], n); }); return s; })()),
          h("div", { class: "field" }, h("label", { for: "dia", class: "label", text: `Tool diameter (${lenUnit()})` }), diaInput),
          h("div", { class: "field" }, h("span", { class: "label", id: "bl", text: "Brand" }),
            h("div", { class: "chips", role: "group", "aria-labelledby": "bl" },
              ["", ...brands].map((b) => h("button", { type: "button", class: "chip", "aria-pressed": String(brand === b), text: b ? brandShort(b) : "All", onclick: () => setQ("brand", b || null) })))),
          h("label", { class: "check" }, (() => { const c = h("input", { type: "checkbox" }); c.checked = est; c.addEventListener("change", () => setQ("est", c.checked ? null : "0")); return c; })(), "Include estimates")),
        rows.length ? h("div", { class: "card tablebox" }, speedsTable(shown))
          : h("p", { class: "card empty", text: dia != null ? "No rows for this diameter. Clear the diameter to see every row." : "No rows for this filter." }),
        h("p", { class: "small muted", style: "margin:0;max-width:880px", text: "Where a catalog pairs each speed with a feed, the range reads speed at light · start · heavy feed. Where it gives only a speed window, the start is the middle of the window. Grade fit: the grade's speed relative to the brand's fastest grade for this material group (100% = fastest). Tables printed per tool diameter apply to the nearest printed size." }));
    } catch (err) { showError(view, err); }
  }
  function speedsTable(rows) {
    return h("table", { style: "min-width:1000px" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col", text: "Brand · grade" }), h("th", { scope: "col", text: "Grade fit" }),
        h("th", { scope: "col", text: "Material class" }), h("th", { scope: "col", text: "Tool · operation" }),
        h("th", { scope: "col", class: "num", text: `Start Vc · ${vcUnit()}` }), h("th", { scope: "col", text: "Vc range" }),
        h("th", { scope: "col", text: "Feed" }), h("th", { scope: "col", text: "Source" }))),
      h("tbody", {}, rows.map((r) => {
        const paired = r.vc_mid_m_min != null && r.fn_mid != null && r.vc_min_m_min != null;
        const range = r.vc_min_m_min != null && r.vc_max_m_min != null
          ? (paired ? `${vc(r.vc_min_m_min)} · ${vc(r.vc_mid_m_min)} · ${vc(r.vc_max_m_min)}` : `${vc(r.vc_min_m_min)} – ${vc(r.vc_max_m_min)}`) : "—";
        const fs = [r.fn_min, r.fn_mid, r.fn_max].filter((x) => x != null).map((x) => feed(x, r.feed_type));
        const dia = r.dc_min_mm != null ? ` · Ø ${len(r.dc_min_mm)}${r.dc_max_mm != null && r.dc_max_mm !== r.dc_min_mm ? "–" + len(r.dc_max_mm) : ""} ${lenUnit()}` : "";
        return h("tr", { class: r.code_inferred ? "estimate" : null },
          h("th", { scope: "row", style: "font-weight:400" }, h("div", { class: "small muted", text: brandShort(r.brand) }), h("div", { class: "mono", style: "font-weight:600;font-size:15px", text: r.grade })),
          h("td", {}, r.grade_fit_pct != null ? h("div", { class: "fit" }, h("i", {}, h("b", { style: `width:${Math.round(r.grade_fit_pct)}%` })), h("span", { class: "mono small", text: Math.round(r.grade_fit_pct) + "%" })) : "—"),
          h("td", {}, h("div", { class: "mono small", text: r.brand_material_code }), r.code_inferred ? h("span", { class: "est", text: "ESTIMATE" }) : null,
            h("div", { class: "small muted", text: (r.brand_material || "").slice(0, 60) })),
          h("td", {}, h("div", { text: r.tool_family || APPS[r.application] }), h("div", { class: "small muted", text: (r.operation || "") + dia })),
          h("td", { class: "num big", text: r.vc_typical_m_min != null ? String(vc(r.vc_typical_m_min)) : "—" }),
          h("td", { class: "mono nowrap", text: range }),
          h("td", { class: "mono nowrap", text: fs.length ? `${r.feed_type} ${fs.join(" · ")} ${feedUnit(r.feed_type)}` : "—" }),
          h("td", { class: "small muted", text: `${r.source || ""}${r.page ? " p. " + r.page : ""}` }));
      })));
  }

  // ---------- tool lookup ----------
  async function toolView(brand, code, q, alive) {
    const wnr = q.get("m") || (lastMaterial && lastMaterial.wnr) || "1.7225";
    rerender = () => toolView(brand, code, q, alive);
    view.replaceChildren(h("p", { class: "loading", text: "Loading…" }));
    try {
      const [tools, m, sp, win] = await Promise.all([
        api("search_tools", { q: code, max_results: 5 }), loadMaterial(wnr),
        api("tool_speeds", { p_code: code, p_wnr: wnr, p_brand: brand, max_rows: 400 }),
        api("tool_feed_window", { p_code: code, p_brand: brand })]);
      if (!alive()) return;
      const t = tools.find((x) => x.brand === brand && x.code === code) || tools[0];
      if (!t) { view.replaceChildren(h("div", { class: "error", text: `No tool ${code}.` })); return; }
      const mname = m ? matName(m).name : wnr;
      const w = win[0];
      const est = sp.some((r) => r.code_inferred);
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
          matList.replaceChildren(...ms.map((x) => h("button", { type: "button", onclick: () => { const n = new URLSearchParams(q); n.set("m", x.wnr); go(["t", brand, code], n); } },
            h("span", { class: "mono", style: "font-weight:600", text: matName(x).name }), h("span", { class: "small muted", text: `W.-Nr. ${x.wnr} · ${family(x.family)}` }))));
          matList.hidden = !ms.length;
        }, 180);
      });
      setView(
        h("nav", { class: "crumbs", "aria-label": "Breadcrumb" }, h("a", { href: "#/", text: "Search" }), h("span", { "aria-hidden": "true", text: "/" }), h("span", { style: "color:var(--ink);font-weight:600", text: "Tool" })),
        h("section", { class: "card tool-head", "aria-labelledby": "tool" },
          h("div", {},
            h("div", { class: "eyebrow", text: `${brandShort(t.brand)} · ${(t.applications || []).map((a) => APPS[a] || a).join(", ")}` }),
            h("h1", { id: "tool", text: t.code }),
            h("p", { class: "muted", style: "margin:0", text: t.product_family || "" }),
            h("dl", { class: "names" },
              h("div", {}, h("dt", { text: "Sold in" }), h("dd", { style: "font-size:15px", text: (t.grades || []).join(", ") || "—" })),
              h("div", {}, h("dt", { text: "Diameter" }), h("dd", { text: t.dc_min_mm != null ? `${len(t.dc_min_mm)} ${lenUnit()}` : "—" })))),
          h("div", { class: "window" },
            h("span", { class: "label", text: "Catalog working window" }),
            w ? h("div", { style: "display:flex;flex-direction:column;gap:6px" },
              h("span", {}, "feed ", h("strong", { text: `${feed(w.fn_min_mm_rev, "fn")} – ${feed(w.fn_max_mm_rev, "fn")}` }), ` ${feedUnit("fn")}`),
              h("span", { class: "small muted", text: `start ${feed(w.fn_start_mm_rev, "fn")}${w.start_printed ? " (printed)" : " (middle of the range)"}` }),
              h("span", {}, "depth ", h("strong", { text: `${len(w.ap_min_mm, 3)} – ${len(w.ap_max_mm, 3)}` }), ` ${lenUnit()}`),
              h("span", { class: "small muted", text: `start ${len(w.ap_start_mm, 3)} · ${w.basis} · ${w.source}${w.page ? " p. " + w.page : ""}` }))
              : h("span", { class: "small muted", text: "The catalog prints no separate feed window for this tool; the feeds are in the table below." }))),
        h("section", { style: "display:flex;flex-direction:column;gap:10px;max-width:760px" },
          h("label", { for: "mat", class: "label", text: `Material: ${mname} (W.-Nr. ${wnr}) — change it` }), matInput, matList),
        h("div", { style: "display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:8px" },
          h("h2", { text: `Speeds and feeds in ${mname}` }), h("span", { class: "mono muted", text: `${sp.length} rows` })),
        est ? h("p", { class: "note-est", text: `${brandShort(t.brand)}'s catalog doesn't list ${mname} by name; CNCpal placed it in one of the brand's groups from the other brands' groups. Treat these numbers as a starting point.` }) : null,
        sp.length ? h("div", { class: "card tablebox" }, toolTable(sp))
          : h("p", { class: "card empty", text: `No catalog speeds for this tool in ${mname}: the brand prints none for this tool family and material, or the tool isn't sold in a grade for it.` }));
    } catch (err) { showError(view, err); }
  }
  function toolTable(rows) {
    return h("table", { style: "min-width:900px" },
      h("thead", {}, h("tr", {},
        h("th", { scope: "col", text: "Grade" }), h("th", { scope: "col", text: "Material class" }), h("th", { scope: "col", text: "Table · operation" }),
        h("th", { scope: "col", class: "num", text: `Start Vc · ${vcUnit()}` }), h("th", { scope: "col", text: "Vc range" }), h("th", { scope: "col", text: "Feed" }))),
      h("tbody", {}, rows.map((r) => {
        const paired = r.vc_at_fn_mid_m_min != null && r.fn_mid_mm_rev != null && r.vc_at_fn_min_m_min != null;
        const range = r.vc_at_fn_min_m_min != null && r.vc_at_fn_max_m_min != null
          ? (paired ? `${vc(r.vc_at_fn_min_m_min)} · ${vc(r.vc_at_fn_mid_m_min)} · ${vc(r.vc_at_fn_max_m_min)}` : `${vc(r.vc_at_fn_min_m_min)} – ${vc(r.vc_at_fn_max_m_min)}`) : "—";
        const fs = [r.fn_min_mm_rev, r.fn_mid_mm_rev, r.fn_max_mm_rev].filter((x) => x != null).map((x) => feed(x, r.feed_type));
        const band = r.printed_diameter_mm != null ? `printed for Ø ${len(r.printed_diameter_mm)} ${lenUnit()}`
          : (r.dc_min_mm != null ? `Ø ${len(r.dc_min_mm)}${r.dc_max_mm != null && r.dc_max_mm !== r.dc_min_mm ? "–" + len(r.dc_max_mm) : ""} ${lenUnit()}` : "");
        return h("tr", { class: r.code_inferred ? "estimate" : null },
          h("th", { scope: "row" }, h("div", { class: "mono", style: "font-weight:600;font-size:15px", text: r.grade }), r.recommendation === "recommended" ? h("div", { class: "first", text: "first choice" }) : null),
          h("td", {}, h("div", { class: "mono small", text: r.material_code }), h("div", { class: "small muted", text: [(r.material || "").slice(0, 50), r.hardness].filter(Boolean).join(" · ") })),
          h("td", {}, h("div", { text: r.tool_family }), h("div", { class: "small muted", text: [r.operation, band].filter(Boolean).join(" · ") })),
          h("td", { class: "num big", text: r.vc_start_m_min != null ? String(vc(r.vc_start_m_min)) : "—" }),
          h("td", { class: "mono nowrap", text: range }),
          h("td", { class: "mono nowrap", text: fs.length ? `${r.feed_type} ${fs.join(" · ")} ${feedUnit(r.feed_type)}` : "—" }));
      })));
  }

  route();
})();
