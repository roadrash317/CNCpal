-- Faster first visits to the speeds page and every page after a catalog load.
--
-- 1. Estimated rows are saved. On the speeds page nearly all the time goes to the machinability estimates
--    (milling in 1.4404: 16 s with estimates, 1.2 s without). material_recommendations gains p_estimates
--    (default true, so every existing call is unchanged); material_recommendations_all now works out the
--    catalog rows live and takes the estimated rows from page_cache, worked out once per material, operation
--    and condition. Brand and diameter are applied to the saved rows (an estimate row's diameter band is part
--    of what it is grouped by, so filtering after is the same as filtering before). The estimates come after
--    the catalog rows, as in the function's own order.
-- 2. Saved answers last 30 days instead of 1: warm_cache.py fills them for every material after a catalog
--    load, and the refresh that each load runs still empties them first.

drop function public.material_recommendations(text, text, numeric, text, boolean, int, numeric);
create function public.material_recommendations(
    p_wnr text, p_application text default null, p_diameter_mm numeric default null,
    p_brand text default null, p_include_inferred boolean default true, max_rows int default 2000,
    p_hrc numeric default null, p_estimates boolean default true)
returns table (brand text, grade text, grade_fit_pct numeric, application text, tool_family text, operation text,
               brand_material_code text, brand_material text, code_inferred boolean, code_confidence text,
               feed_type text, dc_min_mm numeric, dc_max_mm numeric,
               vc_min_m_min numeric, vc_mid_m_min numeric, vc_max_m_min numeric, vc_typical_m_min numeric,
               vc_typical_sfm numeric, fn_min numeric, fn_mid numeric, fn_max numeric,
               feed_min_in numeric, feed_mid_in numeric, feed_max_in numeric,
               machinability_pct numeric, modifiers jsonb, source text, page int)
language sql stable security definer set search_path = public as $$
    with mc as materialized (
        select l.brand, l.scheme, l.code, l.inferred, l.confidence, l.narrower_codes, l.hardened
        from public.material_links(p_wnr, p_hrc) l
        where l.scheme in ('MC', 'CMC', 'group', 'SMG')
          and (p_brand is null or l.brand = p_brand)
          and (p_include_inferred or not l.inferred)),
    d as (
        select mc.brand, c.grade, gf.fit_pct as grade_fit_pct, c.application, c.tool_family, c.operation,
               mc.code as brand_material_code, c.material as brand_material, mc.inferred as code_inferred,
               mc.confidence as code_confidence, c.feed_type, c.dc_min_mm, c.dc_max_mm,
               c.vc_at_fn_min_m_min, c.vc_at_fn_mid_m_min, c.vc_at_fn_max_m_min,
               c.fn_min_mm_rev, c.fn_mid_mm_rev, c.fn_max_mm_rev, mm.pct as machinability_pct,
               c.modifiers, c.source, c.page,
               coalesce(c.vc_at_fn_mid_m_min, (c.vc_at_fn_min_m_min + c.vc_at_fn_max_m_min) / 2,
                        c.vc_at_fn_min_m_min, c.vc_at_fn_max_m_min) as vc,
               false as est
        from mc
        cross join lateral (
            select x.* from public.cutting_data x
            where mc.scheme <> 'CMC' and x.brand = mc.brand and x.material_code = mc.code
              and (p_application is null or x.application = p_application)
              and (cardinality(mc.narrower_codes) = 0 or not exists (
                      select 1 from public.cutting_data y
                      where y.brand = x.brand and y.material_code = any(mc.narrower_codes)
                        and y.application = x.application and y.source = x.source
                        and y.page is not distinct from x.page))
            union all
            select x.* from public.cutting_data x
            where mc.scheme = 'CMC' and x.brand = mc.brand and x.material_code = '' and x.cmc_no = mc.code
              and (p_application is null or x.application = p_application)) c
        left join public.material_machinability mm
          on mm.wnr = p_wnr and mm.condition = case when mc.hardened then 'hardened' else 'soft' end
        left join public.grade_fit gf
          on gf.brand = mc.brand and gf.scheme = mc.scheme and gf.code = mc.code
         and gf.application = c.application and gf.grade = c.grade
        where p_diameter_mm is null
           or ((c.dc_min_mm is null or c.dc_min_mm <= p_diameter_mm)
               and (c.dc_max_mm is null or p_diameter_mm <= c.dc_max_mm))),
    -- brands with no rows for the operation: the printed rows their estimates come from, one line per tool,
    -- operation and diameter, speed scaled by machinability % (material / source group), feeds as printed
    e as materialized (
        select ef.* from public.estimate_fill(p_wnr, p_application, p_hrc) ef
        where p_include_inferred and p_estimates and (p_brand is null or ef.brand = p_brand)),
    er as (
        select e.brand, e.grade, e.grade_fit_pct, e.application, x.tool_family, x.operation, x.feed_type,
               x.dc_min_mm, x.dc_max_mm, e.same_class, e.source_codes, e.material_pct,
               coalesce(nullif(x.material_code, ''), x.cmc_no) as src_code,
               e.material_pct / b.pct as ratio,
               case when e.source_iso = 'N' then 5000 else 3500 end as cap,
               x.vc_at_fn_min_m_min, x.vc_at_fn_mid_m_min, x.vc_at_fn_max_m_min,
               x.fn_min_mm_rev, x.fn_mid_mm_rev, x.fn_max_mm_rev
        from e
        join public.cutting_data x
          on x.brand = e.brand and x.application = e.application and x.grade = e.grade
         and ((x.material_code <> '' and x.material_code = any(e.source_codes))
              or (x.material_code = '' and x.cmc_no = any(e.source_codes)))
        join public.brand_code_machinability b
          on b.brand = x.brand
         and ((b.scheme <> 'CMC' and b.code = x.material_code) or (b.scheme = 'CMC' and x.material_code = '' and b.code = x.cmc_no))
        where p_diameter_mm is null
           or ((x.dc_min_mm is null or x.dc_min_mm <= p_diameter_mm)
               and (x.dc_max_mm is null or p_diameter_mm <= x.dc_max_mm))),
    ed as (
        select er.brand, er.grade, max(er.grade_fit_pct) as grade_fit_pct, er.application, er.tool_family, er.operation,
               '≈ ' || string_agg(distinct er.src_code, ', ' order by er.src_code) as brand_material_code,
               'Estimate from the brand''s ' || case when bool_and(er.same_class) then '' else 'related-class ' end
                   || 'groups at ' || round(min(er.material_pct), 0) || ' % machinability' as brand_material,
               true as code_inferred, 'estimate' as code_confidence, er.feed_type, er.dc_min_mm, er.dc_max_mm,
               round(least(percentile_cont(0.5) within group (order by er.vc_at_fn_min_m_min * er.ratio), min(er.cap))::numeric, 0) as vmin,
               round(least(percentile_cont(0.5) within group (order by er.vc_at_fn_mid_m_min * er.ratio), min(er.cap))::numeric, 0) as vmid,
               round(least(percentile_cont(0.5) within group (order by er.vc_at_fn_max_m_min * er.ratio), min(er.cap))::numeric, 0) as vmax,
               round((percentile_cont(0.5) within group (order by er.fn_min_mm_rev))::numeric, 4) as fmin,
               round((percentile_cont(0.5) within group (order by er.fn_mid_mm_rev))::numeric, 4) as fmid,
               round((percentile_cont(0.5) within group (order by er.fn_max_mm_rev))::numeric, 4) as fmax,
               min(er.material_pct) as machinability_pct,
               jsonb_build_object('machinability_estimate', true,
                                  'source_codes', array_agg(distinct er.src_code order by er.src_code),
                                  'same_class', bool_and(er.same_class),
                                  'estimate_note', 'Estimated as calculated by CNCpal''s material machinability '
                                                   'coefficient and not in the catalog.') as modifiers
        from er
        group by er.brand, er.grade, er.application, er.tool_family, er.operation, er.feed_type, er.dc_min_mm, er.dc_max_mm),
    allrows as (
        select d.brand, d.grade, d.grade_fit_pct, d.application, d.tool_family, d.operation,
               d.brand_material_code, d.brand_material, d.code_inferred, d.code_confidence,
               d.feed_type, d.dc_min_mm, d.dc_max_mm,
               d.vc_at_fn_min_m_min, d.vc_at_fn_mid_m_min, d.vc_at_fn_max_m_min, d.vc,
               d.fn_min_mm_rev, d.fn_mid_mm_rev, d.fn_max_mm_rev,
               d.machinability_pct, d.modifiers, d.source, d.page, d.est
        from d
        union all
        select ed.brand, ed.grade, ed.grade_fit_pct, ed.application, ed.tool_family, ed.operation,
               ed.brand_material_code, ed.brand_material, ed.code_inferred, ed.code_confidence,
               ed.feed_type, ed.dc_min_mm, ed.dc_max_mm,
               ed.vmin, ed.vmid, ed.vmax, coalesce(ed.vmid, (ed.vmin + ed.vmax) / 2, ed.vmin, ed.vmax),
               ed.fmin, ed.fmid, ed.fmax,
               ed.machinability_pct, ed.modifiers, 'CNCpal machinability estimate', null::int, true
        from ed)
    select a.brand, a.grade, a.grade_fit_pct, a.application, a.tool_family, a.operation,
           a.brand_material_code, a.brand_material, a.code_inferred, a.code_confidence,
           a.feed_type, a.dc_min_mm, a.dc_max_mm,
           a.vc_at_fn_min_m_min, a.vc_at_fn_mid_m_min, a.vc_at_fn_max_m_min,
           round(a.vc, 0), round(a.vc * 3.28084, 0),
           a.fn_min_mm_rev, a.fn_mid_mm_rev, a.fn_max_mm_rev,
           round(a.fn_min_mm_rev / 25.4, 4), round(a.fn_mid_mm_rev / 25.4, 4), round(a.fn_max_mm_rev / 25.4, 4),
           a.machinability_pct, a.modifiers, a.source, a.page
    from allrows a
    order by a.est, a.code_inferred, a.brand, a.application, a.grade_fit_pct desc nulls last, a.vc desc nulls last,
             a.grade, a.tool_family, a.operation, a.brand_material_code, a.dc_min_mm nulls first, a.dc_max_mm nulls first,
             a.feed_type, a.fn_min_mm_rev, a.fn_mid_mm_rev, a.fn_max_mm_rev, a.vc_at_fn_min_m_min, a.vc_at_fn_max_m_min,
             a.source, a.page, a.modifiers::text
    limit greatest(1, least(max_rows, 50000));
$$;
revoke all on function public.material_recommendations(text, text, numeric, text, boolean, int, numeric, boolean) from public;
grant execute on function public.material_recommendations(text, text, numeric, text, boolean, int, numeric, boolean) to anon, authenticated;

create or replace function public.page_cache_get(p_key text, p_wnr text)
returns jsonb language sql stable security definer set search_path = public as $$
    select c.result from public.page_cache c
    where c.key = p_key and c.created_at > now() - interval '30 days'
      and exists (select 1 from public.materials m where m.wnr = p_wnr);
$$;
revoke all on function public.page_cache_get(text, text) from public, anon, authenticated;

-- the estimated rows for a material, operation and condition, all brands and diameters (saved once worked out)
create function public.material_estimates_c(p_wnr text, p_application text, p_hrc numeric default null)
returns jsonb language plpgsql volatile security definer set search_path = public as $$
declare k text := 'estimates|' || p_wnr || '|' || coalesce(p_application, '') || '|' || coalesce(p_hrc::text, ''); r jsonb;
begin
    r := public.page_cache_get(k, p_wnr);
    if r is not null then return r; end if;
    select coalesce(jsonb_agg(t), '[]'::jsonb) into r
    from public.material_recommendations(p_wnr, p_application, null, null, true, 50000, p_hrc) t
    where t.source = 'CNCpal machinability estimate';
    perform public.page_cache_put(k, p_wnr, r, p_hrc, p_application);
    return r;
end $$;
grant execute on function public.material_estimates_c(text, text, numeric) to anon, authenticated;

drop function public.material_recommendations_all(text, text, numeric, text, boolean, numeric);
create function public.material_recommendations_all(
    p_wnr text, p_application text default null, p_diameter_mm numeric default null,
    p_brand text default null, p_include_inferred boolean default true, p_hrc numeric default null)
returns jsonb language plpgsql volatile security definer set search_path = public as $$
declare live jsonb; est jsonb := '[]'::jsonb;
begin
    select coalesce(jsonb_agg(t), '[]'::jsonb) into live
    from public.material_recommendations(p_wnr, p_application, p_diameter_mm, p_brand, p_include_inferred, 50000, p_hrc, false) t;
    if p_include_inferred and p_application is not null then
        select coalesce(jsonb_agg(e.v order by e.n), '[]'::jsonb) into est
        from jsonb_array_elements(public.material_estimates_c(p_wnr, p_application, p_hrc)) with ordinality as e(v, n)
        where (p_brand is null or e.v->>'brand' = p_brand)
          and (p_diameter_mm is null
               or ((e.v->>'dc_min_mm' is null or (e.v->>'dc_min_mm')::numeric <= p_diameter_mm)
                   and (e.v->>'dc_max_mm' is null or p_diameter_mm <= (e.v->>'dc_max_mm')::numeric)));
    end if;
    return live || est;
end $$;
grant execute on function public.material_recommendations_all(text, text, numeric, text, boolean, numeric) to anon, authenticated;

notify pgrst, 'reload schema';
