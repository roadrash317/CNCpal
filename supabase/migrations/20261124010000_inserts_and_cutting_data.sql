-- Replace the single cutting_tools table with two tables that match how catalogs publish data:
--   inserts       which insert (ISO/ordering code) is sold in which grade, for which ISO material group
--   cutting_data  recommended cutting speed per grade and workpiece material, at a feed range
-- Look up speeds/feeds for an insert by joining on (brand, grade, iso_group) - see insert_cutting_data.

-- 1. Keep the old, unreliable rows out of the way (not deleted).
alter table if exists public.cutting_tools rename to cutting_tools_legacy_20261124;
comment on table public.cutting_tools_legacy_20261124 is
    'Old GPT-extracted rows (Nov 2026). Many values are wrong; do not use for machining. Kept for reference.';

-- 2. Inserts
create table public.inserts (
    id                bigint generated always as identity primary key,
    brand             text not null,
    iso_code          text not null,            -- e.g. CNMG 12 04 08-PM, L123G2-0300-0501-CF
    ansi_code         text not null default '',  -- e.g. CNMG 432-PM
    insert_shape      text not null default '',  -- e.g. CNMG
    chipbreaker       text not null default '',  -- e.g. PM
    corner_radius_mm  numeric check (corner_radius_mm is null or corner_radius_mm between 0 and 25),
    grade             text not null,            -- e.g. GC4325
    iso_group         text not null default ''  check (iso_group in ('', 'P', 'M', 'K', 'N', 'S', 'H')),
    recommendation    text not null default ''  check (recommendation in ('', 'recommended', 'complementary')),
    product_family    text not null default '',  -- e.g. T-Max P insert for turning
    application       text not null default '',  -- e.g. GENERAL TURNING; matches cutting_data.application
    source            text not null default '',  -- catalog name/edition
    page              integer,
    created_at        timestamptz not null default now(),
    updated_at        timestamptz not null default now(),
    constraint inserts_key unique (brand, iso_code, grade, iso_group)
);
create index inserts_grade_idx on public.inserts (brand, grade, iso_group);
create index inserts_code_idx on public.inserts (iso_code);

-- 3. Cutting data
create table public.cutting_data (
    id                   bigint generated always as identity primary key,
    brand                text not null,
    grade                text not null,
    catalog_number       text not null default '',  -- set when data is for one specific insert (e.g. Widia CSV)
    iso_group            text not null default ''  check (iso_group in ('', 'P', 'M', 'K', 'N', 'S', 'H')),
    material_code        text not null default '',  -- MC code, e.g. P1.1.Z.AN
    cmc_no               text not null default '',  -- CMC number, e.g. 01.1
    material             text not null default '',  -- e.g. Unalloyed steel: C = 0.1-0.25%
    hardness_hb          numeric check (hardness_hb is null or hardness_hb between 0 and 1000),
    kc1_n_mm2            numeric check (kc1_n_mm2 is null or kc1_n_mm2 between 0 and 10000),
    application          text not null default '',  -- e.g. GENERAL TURNING, PARTING AND GROOVING
    fn_min_mm_rev        numeric check (fn_min_mm_rev is null or fn_min_mm_rev > 0 and fn_min_mm_rev <= 3),
    fn_mid_mm_rev        numeric check (fn_mid_mm_rev is null or fn_mid_mm_rev > 0 and fn_mid_mm_rev <= 3),
    fn_max_mm_rev        numeric check (fn_max_mm_rev is null or fn_max_mm_rev > 0 and fn_max_mm_rev <= 3),
    vc_at_fn_min_m_min   numeric check (vc_at_fn_min_m_min is null or vc_at_fn_min_m_min > 0 and vc_at_fn_min_m_min <= 3500),
    vc_at_fn_mid_m_min   numeric check (vc_at_fn_mid_m_min is null or vc_at_fn_mid_m_min > 0 and vc_at_fn_mid_m_min <= 3500),
    vc_at_fn_max_m_min   numeric check (vc_at_fn_max_m_min is null or vc_at_fn_max_m_min > 0 and vc_at_fn_max_m_min <= 3500),
    ap_mm                numeric check (ap_mm is null or ap_mm > 0 and ap_mm <= 50),
    modifiers            jsonb not null default '{}'::jsonb,
    source               text not null default '',
    page                 integer,
    created_at           timestamptz not null default now(),
    updated_at           timestamptz not null default now(),
    constraint cutting_data_has_speed check (
        coalesce(vc_at_fn_min_m_min, vc_at_fn_mid_m_min, vc_at_fn_max_m_min) is not null),
    constraint cutting_data_key unique (brand, grade, catalog_number, material_code, cmc_no, application)
);
create index cutting_data_grade_idx on public.cutting_data (brand, grade, iso_group);

-- 4. updated_at triggers (function created in the first migration; recreate in case it is missing)
create or replace function public.set_updated_at()
returns trigger language plpgsql as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

create trigger inserts_set_updated_at before update on public.inserts
    for each row execute function public.set_updated_at();
create trigger cutting_data_set_updated_at before update on public.cutting_data
    for each row execute function public.set_updated_at();

-- 5. Speeds/feeds for each insert: rows are insert x material
create view public.insert_cutting_data with (security_invoker = true) as
select i.brand, i.iso_code, i.ansi_code, i.insert_shape, i.chipbreaker, i.corner_radius_mm,
       i.grade, i.iso_group, i.recommendation, i.product_family,
       i.application, c.material_code, c.cmc_no, c.material, c.hardness_hb,
       c.fn_min_mm_rev, c.fn_mid_mm_rev, c.fn_max_mm_rev,
       c.vc_at_fn_min_m_min, c.vc_at_fn_mid_m_min, c.vc_at_fn_max_m_min, c.ap_mm, c.modifiers
from public.inserts i
join public.cutting_data c
  on c.brand = i.brand and c.grade = i.grade
 and (c.iso_group = i.iso_group or c.iso_group = '' or i.iso_group = '')
 and (c.application = i.application or c.application = '' or i.application = '')
 and (c.catalog_number = '' or c.catalog_number = i.iso_code);

-- 6. Row level security: only the service (secret) key used by the import scripts can read/write for now.
alter table public.inserts enable row level security;
alter table public.cutting_data enable row level security;
