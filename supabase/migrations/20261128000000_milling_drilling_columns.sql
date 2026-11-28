-- Extend cutting_data for milling and drilling, and fix the row identity.
--
-- * hardness: a catalog can list one material code twice at two hardnesses (e.g. P2.5.Z.HT
--   "Hardened and tempered" at 275 HB and 350 HB), so hardness is part of the unique key.
-- * tool_family / operation: drilling data is per drill family and length (e.g. "CoroDrill 870",
--   "< 6 x DC"); milling data per engagement ("large engagement").
-- * feed_type: what the fn_* columns hold
--     fn  = feed per revolution, mm/rev (turning, drilling)
--     hex = maximum chip thickness, mm (milling; convert to fz with the entering angle and ae)
--     fz  = feed per tooth, mm/tooth
-- * dc_min_mm / dc_max_mm: tool diameter range the values apply to (drilling).
-- * values_paired: true  = vc_at_fn_min/mid/max is the speed AT feed fn_min/mid/max (turning, milling)
--                  false = speeds and feeds are independent min / recommended / max values (drilling)
-- * ISO group O (plastics, composites, other) is allowed.

alter table public.cutting_data
    add column hardness      text    not null default '',
    add column tool_family   text    not null default '',
    add column operation     text    not null default '',
    add column feed_type     text    not null default 'fn' check (feed_type in ('fn', 'hex', 'fz')),
    add column dc_min_mm     numeric check (dc_min_mm is null or dc_min_mm > 0 and dc_min_mm <= 1000),
    add column dc_max_mm     numeric check (dc_max_mm is null or dc_max_mm > 0 and dc_max_mm <= 1000),
    add column values_paired boolean not null default true;

comment on column public.cutting_data.feed_type is
    'fn = mm/rev; hex = max chip thickness mm (milling); fz = mm/tooth';
comment on column public.cutting_data.values_paired is
    'true: vc_at_fn_x is the speed at feed fn_x. false: speeds and feeds are independent min/rec/max (drilling)';

-- Row identity now includes hardness, tool family, operation, feed type and diameter range.
alter table public.cutting_data drop constraint cutting_data_key;
alter table public.cutting_data add constraint cutting_data_key unique nulls not distinct
    (brand, grade, catalog_number, tool_family, operation, material_code, cmc_no, hardness,
     application, feed_type, dc_min_mm, dc_max_mm);

-- Allow ISO group O.
alter table public.inserts drop constraint inserts_iso_group_check;
alter table public.inserts add constraint inserts_iso_group_check
    check (iso_group in ('', 'P', 'M', 'K', 'N', 'S', 'H', 'O'));
alter table public.cutting_data drop constraint cutting_data_iso_group_check;
alter table public.cutting_data add constraint cutting_data_iso_group_check
    check (iso_group in ('', 'P', 'M', 'K', 'N', 'S', 'H', 'O'));

-- Rebuild the lookup view with the new columns. Data for a tool family (e.g. CoroDrill 870)
-- only joins inserts of that family.
drop view if exists public.insert_cutting_data;
create view public.insert_cutting_data with (security_invoker = true) as
select i.brand, i.iso_code, i.ansi_code, i.insert_shape, i.chipbreaker, i.corner_radius_mm,
       i.grade, i.iso_group, i.recommendation, i.product_family, i.application,
       c.tool_family, c.operation, c.material_code, c.cmc_no, c.material, c.hardness, c.hardness_hb,
       c.feed_type, c.values_paired, c.dc_min_mm, c.dc_max_mm,
       c.fn_min_mm_rev, c.fn_mid_mm_rev, c.fn_max_mm_rev,
       c.vc_at_fn_min_m_min, c.vc_at_fn_mid_m_min, c.vc_at_fn_max_m_min, c.ap_mm, c.modifiers
from public.inserts i
join public.cutting_data c
  on c.brand = i.brand and c.grade = i.grade
 and (c.iso_group = i.iso_group or c.iso_group = '' or i.iso_group = '')
 and (c.application = i.application or c.application = '' or i.application = '')
 and (c.catalog_number = '' or c.catalog_number = i.iso_code)
 and (c.tool_family = '' or i.product_family like c.tool_family || '%');
