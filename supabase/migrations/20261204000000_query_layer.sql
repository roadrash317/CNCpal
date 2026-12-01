-- Query layer for the app: read-only functions over the cutting data, callable with the public
-- (anon) key. The tables stay closed (row level security, no policies); the functions run with the
-- owner's rights and only read.
--
--   search_materials(q)                   find a material by any name (4140, 42CrMo4, 1.7225, SCM440)
--   material_overview(wnr)                per brand and application: speed range, best grade, row count
--   material_recommendations(wnr, ...)    every brand's speeds and feeds for the material, filtered and ranked
--   list_applications()                   applications with row counts (for menus)

-- 1. Indexes for the joins material -> brand code -> cutting rows
create index if not exists material_codes_wnr_idx on public.material_codes (wnr);
create index if not exists cutting_data_code_idx on public.cutting_data (brand, material_code);
create index if not exists cutting_data_cmc_idx on public.cutting_data (brand, cmc_no) where material_code = '';

-- 2. material_cutting_data: ISCAR's hardened groups are 38-41 (other brands' hardened codes start with H)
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
  on mm.wnr = m.wnr
 and mm.condition = case when (mc.brand = 'ISCAR' and mc.code in ('38', '39', '40', '41'))
                           or (mc.brand <> 'ISCAR' and mc.code like 'H%') then 'hardened' else 'soft' end
left join public.grade_fit gf
  on gf.brand = mc.brand and gf.scheme = mc.scheme and gf.code = mc.code
 and gf.application = c.application and gf.grade = c.grade;
comment on view public.material_cutting_data is
    'Every brand''s cutting data for a real material. code_inferred = true means the brand''s own list does not '
    'include the material and its group was inferred (see code_method, code_confidence, code_accuracy): show it as an estimate. '
    'machinability_pct: C45 = 100 (see material_machinability); grade_fit_pct: best grade for this group and application = 100.';

-- 3. search_materials: exact name first, then names starting with the query, then names containing it
create or replace function public.search_materials(q text, max_results int default 20)
returns table (wnr text, din_en text, aisi_sae text, uns text, jis text, family text,
               machinability_pct numeric, n_brands int, match_rank int)
language sql stable security definer set search_path = public as $$
    with qq as (select lower(regexp_replace(coalesce(q, ''), '[\s\-]', '', 'g')) as v)
    select m.wnr, m.din_en, m.aisi_sae, m.uns, m.jis, m.family,
           mm.pct, mm.n_brands,
           case when lower(m.wnr) = qq.v
                  or qq.v = any (string_to_array(m.search_text, ' ')) then 0
                when m.search_text like qq.v || '%' or m.search_text like '% ' || qq.v || '%' then 1
                else 2 end as match_rank
    from public.materials m
    cross join qq
    left join public.material_machinability mm on mm.wnr = m.wnr and mm.condition = 'soft'
    where length(qq.v) >= 2 and m.search_text like '%' || qq.v || '%'
    order by match_rank, mm.n_brands desc nulls last, m.wnr
    limit greatest(1, least(max_results, 100));
$$;

-- 4. material_recommendations: one material's rows from every brand, filtered and ranked.
--    vc_typical: the recommended (mid) speed, else the middle of the min-max range.
create or replace function public.material_recommendations(
    p_wnr text, p_application text default null, p_diameter_mm numeric default null,
    p_brand text default null, p_include_inferred boolean default true, max_rows int default 2000)
returns table (brand text, grade text, grade_fit_pct numeric, application text, tool_family text, operation text,
               brand_material_code text, brand_material text, code_inferred boolean, code_confidence text,
               feed_type text, dc_min_mm numeric, dc_max_mm numeric,
               vc_min_m_min numeric, vc_mid_m_min numeric, vc_max_m_min numeric, vc_typical_m_min numeric,
               vc_typical_sfm numeric, fn_min numeric, fn_mid numeric, fn_max numeric,
               feed_min_in numeric, feed_mid_in numeric, feed_max_in numeric,
               machinability_pct numeric, modifiers jsonb, source text, page int)
language sql stable security definer set search_path = public as $$
    select d.brand, d.grade, d.grade_fit_pct, d.application, d.tool_family, d.operation,
           d.brand_material_code, d.brand_material, d.code_inferred, d.code_confidence,
           d.feed_type, d.dc_min_mm, d.dc_max_mm,
           d.vc_at_fn_min_m_min, d.vc_at_fn_mid_m_min, d.vc_at_fn_max_m_min,
           round(t.vc, 0), round(t.vc * 3.28084, 0),
           d.fn_min_mm_rev, d.fn_mid_mm_rev, d.fn_max_mm_rev,
           d.feed_min_in, d.feed_mid_in, d.feed_max_in,
           d.machinability_pct, d.modifiers, d.source, d.page
    from public.material_cutting_data d
    cross join lateral (select coalesce(d.vc_at_fn_mid_m_min,
                                        (d.vc_at_fn_min_m_min + d.vc_at_fn_max_m_min) / 2,
                                        d.vc_at_fn_min_m_min, d.vc_at_fn_max_m_min) as vc) t
    where d.wnr = p_wnr
      and (p_application is null or d.application = p_application)
      and (p_brand is null or d.brand = p_brand)
      and (p_include_inferred or not d.code_inferred)
      and (p_diameter_mm is null
           or ((d.dc_min_mm is null or d.dc_min_mm <= p_diameter_mm)
               and (d.dc_max_mm is null or p_diameter_mm <= d.dc_max_mm)))
    order by d.code_inferred, d.brand, d.application, d.grade_fit_pct desc nulls last, t.vc desc nulls last
    limit greatest(1, least(max_rows, 5000));
$$;

-- 5. material_overview: per brand and application, the spread of typical speeds and the best grade
create or replace function public.material_overview(p_wnr text)
returns table (brand text, application text, rows_n int, code_inferred boolean,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               best_grade text, best_grade_fit_pct numeric)
language sql stable security definer set search_path = public as $$
    with r as (
        select d.brand, d.application, d.code_inferred, d.grade, d.grade_fit_pct,
               coalesce(d.vc_at_fn_mid_m_min, (d.vc_at_fn_min_m_min + d.vc_at_fn_max_m_min) / 2,
                        d.vc_at_fn_min_m_min, d.vc_at_fn_max_m_min) as vc
        from public.material_cutting_data d
        where d.wnr = p_wnr)
    select r.brand, r.application, count(*)::int, bool_and(r.code_inferred),
           round(percentile_cont(0.1) within group (order by r.vc)::numeric, 0),
           round(percentile_cont(0.5) within group (order by r.vc)::numeric, 0),
           round(percentile_cont(0.9) within group (order by r.vc)::numeric, 0),
           (array_agg(r.grade order by r.grade_fit_pct desc nulls last, r.vc desc nulls last))[1],
           max(r.grade_fit_pct)
    from r
    group by r.brand, r.application
    order by r.application, r.brand;
$$;

-- 6. list_applications: for menus
create or replace function public.list_applications()
returns table (application text, rows_n bigint)
language sql stable security definer set search_path = public as $$
    select c.application, count(*) from public.cutting_data c group by c.application order by count(*) desc;
$$;

-- 7. Only these functions are callable with the public key; the tables stay closed.
revoke all on function public.search_materials(text, int) from public;
revoke all on function public.material_recommendations(text, text, numeric, text, boolean, int) from public;
revoke all on function public.material_overview(text) from public;
revoke all on function public.list_applications() from public;
grant execute on function public.search_materials(text, int) to anon, authenticated;
grant execute on function public.material_recommendations(text, text, numeric, text, boolean, int) to anon, authenticated;
grant execute on function public.material_overview(text) to anon, authenticated;
grant execute on function public.list_applications() to anon, authenticated;
