-- Material cross-reference across brands.
-- Each brand groups workpiece materials its own way (Sandvik MC/CMC codes, Kennametal P0-H4 groups,
-- Seco SMG groups). All three catalogs list materials by German Werkstoffnummer (W.-Nr.), which is
-- used as the common key.

create table public.materials (
    wnr         text primary key check (wnr ~ '^[0-3]\.[0-9]{4}$'),   -- e.g. 1.7225
    din_en      text not null default '',   -- e.g. 42CrMo4
    aisi_sae    text not null default '',   -- e.g. 4140
    uns         text not null default '',   -- e.g. G41400
    jis         text not null default '',
    bs          text not null default '',
    ss          text not null default '',
    afnor       text not null default '',
    uni         text not null default '',
    une         text not null default '',
    names       jsonb not null default '{}'::jsonb,   -- every brand's printed names, for reference
    search_text text not null default '',             -- lower-case names for searching
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now()
);
create index materials_search_idx on public.materials using gin (to_tsvector('simple', search_text));

-- A brand's code for a material. One material can have several codes per brand (e.g. Kennametal
-- lists 42CrMo4 under P3 annealed and P4 hardened).
create table public.material_codes (
    id         bigint generated always as identity primary key,
    brand      text not null,
    scheme     text not null check (scheme in ('MC', 'CMC', 'group', 'SMG')),
    code       text not null,      -- P1.2.Z.AN / 01.2 / P2 / P5
    wnr        text not null references public.materials (wnr) on delete cascade,
    note       text not null default '',   -- e.g. a trade name printed beside it
    source     text not null default '',
    page       integer,
    constraint material_codes_key unique (brand, scheme, code, wnr)
);
create index material_codes_lookup_idx on public.material_codes (brand, scheme, code);

-- Descriptions of brand material groups (Kennametal P0-H4, Seco SMG) as printed.
-- (named brand_material_groups: the database already has an unrelated, empty material_groups table)
create table public.brand_material_groups (
    brand        text not null,
    scheme       text not null,
    code         text not null,
    name         text not null default '',
    tensile_mpa  text not null default '',
    hardness_hb  text not null default '',
    hardness_hrc text not null default '',
    source       text not null default '',
    primary key (brand, scheme, code)
);

create trigger materials_set_updated_at before update on public.materials
    for each row execute function public.set_updated_at();

-- Cutting data for a real material, across brands.
--   Sandvik rows match on MC code; CMC-only rows (Coromant U, trepanning) match on CMC number.
--   Kennametal / Seco rows match on their group code (stored in cutting_data.material_code).
create view public.material_cutting_data with (security_invoker = true) as
select m.wnr, m.din_en, m.aisi_sae, m.uns, m.jis,
       mc.brand, mc.scheme as code_scheme, mc.code as brand_material_code,
       c.grade, c.application, c.tool_family, c.operation, c.iso_group, c.material as brand_material,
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
      or (mc.scheme in ('group', 'SMG') and c.material_code = mc.code));

alter table public.materials enable row level security;
alter table public.material_codes enable row level security;
alter table public.brand_material_groups enable row level security;
