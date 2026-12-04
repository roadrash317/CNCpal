-- CMC links from the MC -> CMC crosswalk (sandvik_cmc_codes.py, method 'crosswalk') reach only rows printed with a
-- CMC number and no MC code (C-2900-29 pp. 360-364, C-2900-27 pp. 352-354). Rows printed with both keep matching
-- by MC code for those materials, as before: a material's crosswalked CMC number no longer stops its MC code
-- from matching them. The other speed functions already use CMC links only for rows without an MC code.
create or replace function public.tool_speeds(p_code text, p_wnr text, p_brand text default null,
                                   max_rows int default 200, p_hrc numeric default null)
returns table (brand text, code text, grade text, recommendation text, application text, tool_family text,
               operation text, material_code text, material text, hardness text,
               code_inferred boolean, code_method text,
               dc_min_mm numeric, dc_max_mm numeric, printed_diameter_mm numeric, feed_type text,
               fn_min_mm_rev numeric, fn_mid_mm_rev numeric, fn_max_mm_rev numeric,
               vc_at_fn_min_m_min numeric, vc_at_fn_mid_m_min numeric, vc_at_fn_max_m_min numeric,
               vc_start_m_min numeric, vc_start_sfm numeric, modifiers jsonb)
language sql stable security definer set search_path = public, extensions as $$
    with t as (
        select tc.brand, tc.code
        from public.tool_codes tc
        where tc.norm = regexp_replace(lower(coalesce(p_code, '')), '[^a-z0-9]+', '', 'g')
          and (p_brand is null or tc.brand = p_brand)
    ), mc as (
        select m.brand, m.scheme, m.code, m.inferred, m.method, m.narrower_codes
        from public.material_links(p_wnr, p_hrc) m
    ), rows as (
        select c.*, mc.inferred as mi, mc.method as mm,
               case c.recommendation when 'recommended' then 1 when 'complementary' then 2 else 3 end as rk
        from t
        join public.insert_cutting_data c on c.brand = t.brand and c.iso_code = t.code
        join mc on mc.brand = c.brand
         and (   (mc.scheme = 'CMC' and c.cmc_no <> '' and c.cmc_no = mc.code
                  and (mc.method <> 'crosswalk' or c.material_code = ''))
              or (mc.scheme = 'MC' and c.material_code = mc.code
                  and (c.cmc_no = '' or not exists (select 1 from mc x where x.brand = c.brand and x.scheme = 'CMC'
                                                                         and x.method <> 'crosswalk')))
              or (mc.scheme in ('group', 'SMG') and c.material_code = mc.code))
         and (cardinality(mc.narrower_codes) = 0 or not exists (
                 select 1 from public.cutting_data y
                 where y.brand = c.brand and y.material_code = any(mc.narrower_codes)
                   and y.application = c.data_application and y.source = c.source
                   and y.page is not distinct from c.page))
    ), one as (                  -- a row printed for several ISO groups once, with its best recommendation
        select distinct on (r.brand, r.iso_code, r.grade, r.application, r.tool_family, r.operation, r.material_code,
                            r.dc_min_mm, r.dc_max_mm, r.feed_type, r.fn_min_mm_rev, r.fn_mid_mm_rev, r.fn_max_mm_rev,
                            r.vc_at_fn_min_m_min, r.vc_at_fn_mid_m_min, r.vc_at_fn_max_m_min) r.*
        from rows r
        order by r.brand, r.iso_code, r.grade, r.application, r.tool_family, r.operation, r.material_code,
                 r.dc_min_mm, r.dc_max_mm, r.feed_type, r.fn_min_mm_rev, r.fn_mid_mm_rev, r.fn_max_mm_rev,
                 r.vc_at_fn_min_m_min, r.vc_at_fn_mid_m_min, r.vc_at_fn_max_m_min, r.rk
    ), s as (
        select o.*, coalesce(o.vc_at_fn_mid_m_min, (o.vc_at_fn_min_m_min + o.vc_at_fn_max_m_min) / 2,
                             o.vc_at_fn_min_m_min, o.vc_at_fn_max_m_min) as vs
        from one o
    )
    select s.brand, s.iso_code, s.grade, nullif(s.recommendation, ''), s.application,
           coalesce(nullif(s.tool_family, ''), initcap(lower(s.application))), s.operation, s.material_code,
           s.material, s.hardness, s.mi, s.mm, s.dc_min_mm, s.dc_max_mm, (s.modifiers ->> 'printed_diameter_mm')::numeric, s.feed_type,
           s.fn_min_mm_rev, s.fn_mid_mm_rev, s.fn_max_mm_rev,
           s.vc_at_fn_min_m_min, s.vc_at_fn_mid_m_min, s.vc_at_fn_max_m_min,
           round(s.vs, 1), round(s.vs * 3.28084, 0), s.modifiers
    from s
    order by s.rk, s.vs desc nulls last, s.grade
    limit greatest(1, least(max_rows, 1000));
$$;
revoke all on function public.tool_speeds(text, text, text, int, numeric) from public;
grant execute on function public.tool_speeds(text, text, text, int, numeric) to anon, authenticated;
