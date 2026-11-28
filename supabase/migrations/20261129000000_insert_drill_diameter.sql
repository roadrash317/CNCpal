-- Drill diameters on drill inserts, so a lookup only returns cutting data for diameters the
-- insert actually fits.
--   CoroDrill 870 tips: the exact drill diameter (DC) of the tip (dc_min_mm = dc_max_mm)
--   880 / DS20 / trepanning inserts: the range of drill diameters whose drill bodies take that
--   insert size (insert_size, e.g. '01C' = size 01, central position)
-- NULL means unknown (e.g. Coromant U, whose drill bodies are not in the catalog): no filtering.

alter table public.inserts
    add column insert_size text    not null default '',
    add column dc_min_mm   numeric check (dc_min_mm is null or dc_min_mm > 0 and dc_min_mm <= 1000),
    add column dc_max_mm   numeric check (dc_max_mm is null or dc_max_mm > 0 and dc_max_mm <= 1000),
    add constraint inserts_dc_order check (dc_min_mm is null or dc_max_mm is null or dc_min_mm <= dc_max_mm);

drop view if exists public.insert_cutting_data;
create view public.insert_cutting_data with (security_invoker = true) as
select i.brand, i.iso_code, i.ansi_code, i.insert_shape, i.chipbreaker, i.corner_radius_mm,
       i.grade, i.iso_group, i.recommendation, i.product_family, i.application,
       i.insert_size, i.dc_min_mm as insert_dc_min_mm, i.dc_max_mm as insert_dc_max_mm,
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
 and (c.tool_family = '' or i.product_family like c.tool_family || '%')
 -- drill rows that name insert geometries/variants (e.g. ["-PM","-GP"], ["-L5W"]) only match
 -- inserts with that chipbreaker (870-1200-10-PM -> PM, DS20-0104-P-L5W -> L5W)
 and (not (c.modifiers ? 'geometries') or jsonb_array_length(c.modifiers->'geometries') = 0
      or (c.modifiers->'geometries') ? ('-' || i.chipbreaker))
 -- diameter ranges must overlap; catalog ranges meet exactly (..-11.99, 12.00-..), so no tolerance
 and (i.dc_min_mm is null or c.dc_min_mm is null
      or (c.dc_min_mm <= i.dc_max_mm and c.dc_max_mm >= i.dc_min_mm));
