-- Layer 1 of the cross-brand machinability work: inferred material codes.
-- When a brand's own list doesn't include a material, its group is inferred from (a) the other
-- brands' codes for that material and how those codes co-occur with this brand's codes on
-- materials all brands list, limited to (b) groups this brand uses for the material's family
-- (decoded from its W.-Nr. / standard name). Only high- and medium-confidence inferences are stored,
-- each with the accuracy measured for its tier by leave-one-out testing on catalog-listed materials.

alter table public.material_codes
    add column inferred   boolean not null default false,
    add column method     text    not null default 'catalog'
        check (method in ('catalog', 'cross-brand', 'family')),
    add column confidence text    not null default ''
        check (confidence in ('', 'high', 'medium')),
    add column accuracy   numeric check (accuracy is null or accuracy between 0 and 1),
    add column evidence   jsonb   not null default '{}'::jsonb;

comment on column public.material_codes.accuracy is
    'For inferred codes: share of catalog-listed materials whose code this method/tier predicted correctly (leave-one-out).';

-- Material family decoded from the W.-Nr. (EN 10027-2 numbering groups) and the standard name.
alter table public.materials
    add column family text not null default '';

drop view if exists public.material_cutting_data;
create view public.material_cutting_data with (security_invoker = true) as
select m.wnr, m.din_en, m.aisi_sae, m.uns, m.jis, m.family,
       mc.brand, mc.scheme as code_scheme, mc.code as brand_material_code,
       mc.inferred as code_inferred, mc.method as code_method, mc.confidence as code_confidence,
       mc.accuracy as code_accuracy,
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

comment on view public.material_cutting_data is
    'Every brand''s cutting data for a real material. code_inferred = true means the brand''s own list does not '
    'include the material and its group was inferred (see code_method, code_confidence, code_accuracy): show it as an estimate.';
