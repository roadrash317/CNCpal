-- material_recommendations: raise the row cap from 5000 to 50000 and make the order total.
--
-- A brand can print more than 5000 rows for one material and application (Seco, 4140, milling:
-- 7,828 across all diameters), so the cap cut rows off. The app reads results in pages of 1000
-- (PostgREST's per-request limit, ?offset=N), which needs the same order on every call: rows that tied
-- on brand / fit / speed could swap between pages, so the order now runs through grade, cutter family,
-- operation, material class, diameter band, feeds, source and page.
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
    order by d.code_inferred, d.brand, d.application, d.grade_fit_pct desc nulls last, t.vc desc nulls last,
             d.grade, d.tool_family, d.operation, d.brand_material_code, d.dc_min_mm nulls first, d.dc_max_mm nulls first,
             d.feed_type, d.fn_min_mm_rev, d.fn_mid_mm_rev, d.fn_max_mm_rev, d.vc_at_fn_min_m_min, d.vc_at_fn_max_m_min,
             d.source, d.page, d.modifiers::text
    limit greatest(1, least(max_rows, 50000));
$$;

revoke all on function public.material_recommendations(text, text, numeric, text, boolean, int) from public;
grant execute on function public.material_recommendations(text, text, numeric, text, boolean, int) to anon, authenticated;
