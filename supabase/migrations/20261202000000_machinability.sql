-- Layer 2 of the cross-brand machinability work (computed by machinability.py from cutting_data).
--   machinability %: speed relative to C45 / 1045 (W.-Nr. 1.0503 = 100), median across brands;
--                    soft and hardened (ISO H groups) conditions are kept apart.
--   grade fit %:     per brand, material group and application, each grade's recommended speed
--                    relative to the fastest grade in the same tool context (best grade = 100).

-- Each brand group's index, the building block for the per-material value.
create table public.brand_code_machinability (
    brand       text    not null,
    scheme      text    not null,
    code        text    not null,
    pct         numeric not null check (pct > 0),
    comparisons integer not null check (comparisons > 0),
    method      text    not null check (method in ('same tool and feeds', 'same tool')),
    computed_at timestamptz not null default now(),
    primary key (brand, scheme, code)
);

create table public.material_machinability (
    wnr           text    not null references public.materials (wnr) on delete cascade,
    condition     text    not null check (condition in ('soft', 'hardened')),
    pct           numeric not null check (pct > 0),
    brand_pct     jsonb   not null,          -- {"Seco Tools": {"pct": 95.7, "comparisons": 2177}, ...}
    n_brands      integer not null check (n_brands > 0),
    comparisons   integer not null,
    spread_pct    numeric not null,          -- highest minus lowest brand value: large = brands disagree
    reference_wnr text    not null default '1.0503',
    computed_at   timestamptz not null default now(),
    primary key (wnr, condition)
);

comment on table public.material_machinability is
    'Machinability % per material (C45 / 1045 = 100), from each brand''s printed speeds. Treat a large spread_pct '
    'or n_brands = 1 as lower confidence.';

create table public.grade_fit (
    brand       text    not null,
    scheme      text    not null,
    code        text    not null,
    application text    not null,
    grade       text    not null,
    fit_pct     numeric not null check (fit_pct > 0 and fit_pct <= 100),
    comparisons integer not null check (comparisons > 0),
    computed_at timestamptz not null default now(),
    primary key (brand, scheme, code, application, grade)
);

comment on table public.grade_fit is
    'Grade fit % (best grade = 100) per brand material group and application, ranked by the speed the brand '
    'recommends each grade at in the same tool context. It does not weigh toughness, reliability or price.';

alter table public.brand_code_machinability enable row level security;
alter table public.material_machinability enable row level security;
alter table public.grade_fit enable row level security;

-- One line per material: the chart of machinability numbers.
create view public.material_machinability_chart with (security_invoker = true) as
select m.wnr, m.din_en, m.aisi_sae, m.uns, m.family,
       mm.condition, mm.pct as machinability_pct, mm.n_brands, mm.spread_pct, mm.comparisons, mm.brand_pct
from public.materials m
join public.material_machinability mm on mm.wnr = m.wnr;

-- Cutting data per real material, now with both percentages.
drop view if exists public.material_cutting_data;
create view public.material_cutting_data with (security_invoker = true) as
select m.wnr, m.din_en, m.aisi_sae, m.uns, m.jis, m.family,
       mc.brand, mc.scheme as code_scheme, mc.code as brand_material_code,
       mc.inferred as code_inferred, mc.method as code_method, mc.confidence as code_confidence,
       mc.accuracy as code_accuracy,
       mm.pct as machinability_pct, mm.condition as machinability_condition,
       c.grade, gf.fit_pct as grade_fit_pct,
       c.application, c.tool_family, c.operation, c.iso_group, c.material as brand_material,
       c.hardness, c.feed_type, c.values_paired, c.dc_min_mm, c.dc_max_mm,
       c.fn_min_mm_rev, c.fn_mid_mm_rev, c.fn_max_mm_rev,
       c.vc_at_fn_min_m_min, c.vc_at_fn_mid_m_min, c.vc_at_fn_max_m_min,
       round(c.vc_at_fn_min_m_min * 3.28084, 0) as vc_min_sfm,
       round(c.vc_at_fn_mid_m_min * 3.28084, 0) as vc_mid_sfm,
       round(c.vc_at_fn_max_m_min * 3.28084, 0) as vc_max_sfm,
       round(c.fn_min_mm_rev / 25.4, 4) as feed_min_in,
       round(c.fn_mid_mm_rev / 25.4, 4) as feed_mid_in,
       round(c.fn_max_mm_rev / 25.4, 4) as feed_max_in,
       c.modifiers, c.source, c.page
from public.materials m
join public.material_codes mc on mc.wnr = m.wnr
join public.cutting_data c
  on c.brand = mc.brand
 and (   (mc.scheme = 'MC'  and c.material_code = mc.code)
      or (mc.scheme = 'CMC' and c.material_code = '' and c.cmc_no = mc.code)
      or (mc.scheme in ('group', 'SMG') and c.material_code = mc.code))
left join public.material_machinability mm
  on mm.wnr = m.wnr and mm.condition = case when mc.code like 'H%' then 'hardened' else 'soft' end
left join public.grade_fit gf
  on gf.brand = mc.brand and gf.scheme = mc.scheme and gf.code = mc.code
 and gf.application = c.application and gf.grade = c.grade;

comment on view public.material_cutting_data is
    'Every brand''s cutting data for a real material. code_inferred = true means the brand''s own list does not '
    'include the material and its group was inferred (see code_method, code_confidence, code_accuracy): show it as an estimate. '
    'machinability_pct: C45 = 100 (see material_machinability); grade_fit_pct: best grade for this group and application = 100.';
