-- material_overview: a stable best_grade. Grades tied on fit and speed were picked in whatever order the rows
-- came (the pick could change between calls); ties now go to the first grade by name.
create or replace function public.material_overview(p_wnr text)
returns table (brand text, application text, rows_n int, code_inferred boolean,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               best_grade text, best_grade_fit_pct numeric)
language sql stable security definer set search_path = public as $$
    with mc as materialized (
        select m.brand, m.scheme, m.code, m.inferred
        from public.material_codes m
        where m.wnr = p_wnr and m.scheme in ('MC', 'CMC', 'group', 'SMG')),
    r as (
        select mc.brand, c.application, mc.inferred as code_inferred, c.grade, gf.fit_pct as grade_fit_pct,
               coalesce(c.vc_at_fn_mid_m_min, (c.vc_at_fn_min_m_min + c.vc_at_fn_max_m_min) / 2,
                        c.vc_at_fn_min_m_min, c.vc_at_fn_max_m_min) as vc
        from mc
        cross join lateral (
            select x.application, x.grade, x.vc_at_fn_min_m_min, x.vc_at_fn_mid_m_min, x.vc_at_fn_max_m_min
            from public.cutting_data x
            where mc.scheme <> 'CMC' and x.brand = mc.brand and x.material_code = mc.code
            union all
            select x.application, x.grade, x.vc_at_fn_min_m_min, x.vc_at_fn_mid_m_min, x.vc_at_fn_max_m_min
            from public.cutting_data x
            where mc.scheme = 'CMC' and x.brand = mc.brand and x.material_code = '' and x.cmc_no = mc.code) c
        left join public.grade_fit gf
          on gf.brand = mc.brand and gf.scheme = mc.scheme and gf.code = mc.code
         and gf.application = c.application and gf.grade = c.grade)
    select r.brand, r.application, count(*)::int, bool_and(r.code_inferred),
           round(percentile_cont(0.1) within group (order by r.vc)::numeric, 0),
           round(percentile_cont(0.5) within group (order by r.vc)::numeric, 0),
           round(percentile_cont(0.9) within group (order by r.vc)::numeric, 0),
           (array_agg(r.grade order by r.grade_fit_pct desc nulls last, r.vc desc nulls last, r.grade))[1],
           max(r.grade_fit_pct)
    from r
    group by r.brand, r.application
    order by r.application, r.brand;
$$;
revoke all on function public.material_overview(text) from public;
grant execute on function public.material_overview(text) to anon, authenticated;
