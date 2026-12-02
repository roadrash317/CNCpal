-- Inserts that fit several cutter families. Seco's milling cutting data is printed per cutter
-- (tool_family 'R217/220.69-12'), while its insert pages are per insert family ('XO.X12'), and one
-- insert family fits several cutters. tool_families lists the cutter families an insert is used in,
-- so insert_cutting_data can match on it as well as on the product_family prefix.
alter table public.inserts add column if not exists tool_families text[] not null default '{}';

create or replace view public.insert_cutting_data with (security_invoker = true) as
select i.brand, i.iso_code, i.ansi_code, i.insert_shape, i.chipbreaker, i.corner_radius_mm,
       i.grade, i.iso_group, i.recommendation, i.product_family, i.application,
       i.insert_size, i.dc_min_mm as insert_dc_min_mm, i.dc_max_mm as insert_dc_max_mm,
       c.tool_family, c.operation, c.material_code, c.cmc_no, c.material, c.hardness, c.hardness_hb,
       c.feed_type, c.values_paired, c.dc_min_mm, c.dc_max_mm,
       c.fn_min_mm_rev, c.fn_mid_mm_rev, c.fn_max_mm_rev,
       c.vc_at_fn_min_m_min, c.vc_at_fn_mid_m_min, c.vc_at_fn_max_m_min, c.ap_mm, c.modifiers,
       -- imperial
       round(c.vc_at_fn_min_m_min * 3.28084, 0) as vc_min_sfm,
       round(c.vc_at_fn_mid_m_min * 3.28084, 0) as vc_mid_sfm,
       round(c.vc_at_fn_max_m_min * 3.28084, 0) as vc_max_sfm,
       round(c.fn_min_mm_rev / 25.4, 4) as feed_min_in,
       round(c.fn_mid_mm_rev / 25.4, 4) as feed_mid_in,
       round(c.fn_max_mm_rev / 25.4, 4) as feed_max_in,
       round(c.ap_mm / 25.4, 3) as ap_in,
       round(i.corner_radius_mm / 25.4, 4) as corner_radius_in,
       round(i.dc_min_mm / 25.4, 3) as insert_dc_min_in,
       round(i.dc_max_mm / 25.4, 3) as insert_dc_max_in,
       round(c.dc_min_mm / 25.4, 3) as dc_min_in,
       round(c.dc_max_mm / 25.4, 3) as dc_max_in
from public.inserts i
join public.cutting_data c
  on c.brand = i.brand and c.grade = i.grade
 and (c.iso_group = i.iso_group or c.iso_group = '' or i.iso_group = '')
 and (c.application = i.application or c.application = '' or i.application = '')
 and (c.catalog_number = '' or c.catalog_number = i.iso_code)
 and (c.tool_family = '' or i.product_family like c.tool_family || '%' or c.tool_family = any(i.tool_families))
 -- drill rows that name insert geometries/variants (e.g. ["-PM","-GP"], ["-L5W"]) only match
 -- inserts with that chipbreaker (870-1200-10-PM -> PM, DS20-0104-P-L5W -> L5W)
 and (not (c.modifiers ? 'geometries') or jsonb_array_length(c.modifiers->'geometries') = 0
      or (c.modifiers->'geometries') ? ('-' || i.chipbreaker))
 -- tap rows that name tap lines / tool codes only match taps whose code starts with one of them
 and (not (c.modifiers ? 'tap_lines')
      or exists (select 1 from jsonb_array_elements_text(c.modifiers->'tap_lines') t(line)
                 where i.iso_code like t.line || '%'))
 -- diameter ranges must overlap; catalog ranges meet exactly (..-11.99, 12.00-..), so no tolerance
 and (i.dc_min_mm is null or c.dc_min_mm is null
      or (c.dc_min_mm <= i.dc_max_mm and c.dc_max_mm >= i.dc_min_mm));

comment on view public.insert_cutting_data is
    'Speeds and feeds per insert. Metric columns are stored data; *_sfm and *_in columns are calculated. '
    'feed_*_in means in/rev for feed_type fn, inches of chip thickness for hex (milling), in/tooth for fz.';
