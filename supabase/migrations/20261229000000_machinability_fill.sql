-- Every brand, every material: where a brand prints no rows for a material and operation (its catalog doesn't
-- list the material, or its group for it has no table for the operation, e.g. Sandvik's P1.4 free-cutting steels
-- in turning), the speeds page, the material overview and best picks now show the brand's machinability
-- estimates (machinability_estimates): its grades' printed values on its other groups, speed scaled by
-- machinability % (C45 / 1045 = 100), feeds as printed. They are labelled estimates (code_inferred = true,
-- estimated = true) and are never mixed into a brand that has rows of its own for the operation.
--
-- estimate_fill(wnr, application, hrc): machinability_estimates for the (application, brand) pairs with no rows.
--   A brand's estimates from groups of the material's own ISO class are used when there are any; groups of a
--   related class only when there are none (so a CBN grade printed only for cast iron isn't offered for soft
--   steel at cast-iron speeds while the brand's steel grades are available).

create or replace function public.estimate_fill(p_wnr text, p_application text default null, p_hrc numeric default null)
returns table (application text, brand text, grade text, tool_family text, same_class boolean,
               source_iso text, source_codes text[], source_rows int, feed_type text,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               fn_low numeric, fn_high numeric, material_pct numeric, grade_fit_pct numeric)
language sql stable security definer set search_path = public as $$
    with have as materialized (
        select distinct r.brand, r.application from public.material_rows(p_wnr, p_application, p_hrc) r),
    e as materialized (
        select e.* from public.machinability_estimates(p_wnr, p_application, p_hrc) e
        where not exists (select 1 from have where have.brand = e.brand and have.application = e.application))
    select e.* from e
    where e.same_class or not exists (select 1 from e e2
                                      where e2.brand = e.brand and e2.application = e.application and e2.same_class);
$$;
revoke all on function public.estimate_fill(text, text, numeric) from public, anon, authenticated;

drop function if exists public.material_overview(text, numeric);
create function public.material_overview(p_wnr text, p_hrc numeric default null)
returns table (brand text, application text, rows_n int, code_inferred boolean,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               best_grade text, best_grade_fit_pct numeric, estimated boolean)
language sql stable security definer set search_path = public as $$
    with mc as materialized (
        select l.brand, l.scheme, l.code, l.inferred, l.narrower_codes, l.hardened
        from public.material_links(p_wnr, p_hrc) l
        where l.scheme in ('MC', 'CMC', 'group', 'SMG')),
    r as (
        select mc.brand, c.application, mc.inferred as code_inferred, c.grade, gf.fit_pct as grade_fit_pct,
               coalesce(c.vc_at_fn_mid_m_min, (c.vc_at_fn_min_m_min + c.vc_at_fn_max_m_min) / 2,
                        c.vc_at_fn_min_m_min, c.vc_at_fn_max_m_min) as vc
        from mc
        cross join lateral (
            select x.application, x.grade, x.vc_at_fn_min_m_min, x.vc_at_fn_mid_m_min, x.vc_at_fn_max_m_min
            from public.cutting_data x
            where mc.scheme <> 'CMC' and x.brand = mc.brand and x.material_code = mc.code
              and (cardinality(mc.narrower_codes) = 0 or not exists (
                      select 1 from public.cutting_data y
                      where y.brand = x.brand and y.material_code = any(mc.narrower_codes)
                        and y.application = x.application and y.source = x.source
                        and y.page is not distinct from x.page))
            union all
            select x.application, x.grade, x.vc_at_fn_min_m_min, x.vc_at_fn_mid_m_min, x.vc_at_fn_max_m_min
            from public.cutting_data x
            where mc.scheme = 'CMC' and x.brand = mc.brand and x.material_code = '' and x.cmc_no = mc.code) c
        left join public.grade_fit gf
          on gf.brand = mc.brand and gf.scheme = mc.scheme and gf.code = mc.code
         and gf.application = c.application and gf.grade = c.grade),
    cat as (
        select r.brand, r.application, count(*)::int as rows_n, bool_and(r.code_inferred) as code_inferred,
               round(percentile_cont(0.1) within group (order by r.vc)::numeric, 0) as lo,
               round(percentile_cont(0.5) within group (order by r.vc)::numeric, 0) as med,
               round(percentile_cont(0.9) within group (order by r.vc)::numeric, 0) as hi,
               (array_agg(r.grade order by r.grade_fit_pct desc nulls last, r.vc desc nulls last, r.grade))[1] as best,
               max(r.grade_fit_pct) as fit
        from r group by r.brand, r.application),
    -- estimates only for pairs without rows (estimate_fill), counted as the rows material_recommendations returns
    -- at most (the source rows; the app pages on it)
    est as (
        select e.brand, e.application, sum(e.source_rows)::int as rows_n, true as code_inferred,
               round(percentile_cont(0.1) within group (order by e.vc_median_m_min)::numeric, 0) as lo,
               round(percentile_cont(0.5) within group (order by e.vc_median_m_min)::numeric, 0) as med,
               round(percentile_cont(0.9) within group (order by e.vc_median_m_min)::numeric, 0) as hi,
               (array_agg(e.grade order by e.grade_fit_pct desc nulls last, e.vc_median_m_min desc nulls last, e.grade))[1] as best,
               max(e.grade_fit_pct) as fit
        from public.estimate_fill(p_wnr, null, p_hrc) e
        where not exists (select 1 from cat where cat.brand = e.brand and cat.application = e.application)
        group by e.brand, e.application)
    select brand, application, rows_n, code_inferred, lo, med, hi, best, fit, false from cat
    union all
    select brand, application, rows_n, code_inferred, lo, med, hi, best, fit, true from est
    order by 2, 1;
$$;
revoke all on function public.material_overview(text, numeric) from public;
grant execute on function public.material_overview(text, numeric) to anon, authenticated;
comment on function public.material_overview(text, numeric) is
    'Per brand and operation: row count and speed spread on the material. estimated = true: the brand prints no rows '
    'for it, so the line is CNCpal''s machinability estimate (estimate_fill), not catalog values.';

drop function if exists public.best_picks(text, text, numeric);
create function public.best_picks(p_wnr text, p_application text, p_hrc numeric default null)
returns table (brand text, pick_rank int, grade text, basis text, recommended_inserts int, first_choice boolean,
               grade_fit_pct numeric, code_inferred boolean, iso_group text, rows_n int, feed_type text,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               fn_low numeric, fn_high numeric, inserts_n int, chipbreakers jsonb, estimated boolean)
language sql stable security definer set search_path = public as $$
    with r as materialized (select * from public.material_rows(p_wnr, p_application, p_hrc)),
    iso as (select r.brand, mode() within group (order by r.iso_group) as iso
            from r where r.iso_group <> '' group by r.brand),
    rec as (select i.brand, i.grade, count(*)::int as n
            from public.inserts i join iso on iso.brand = i.brand and i.iso_group = iso.iso
            where i.application = p_application and i.recommendation = 'recommended'
            group by i.brand, i.grade),
    g as (select r.brand, r.grade, bool_and(r.code_inferred) as code_inferred, count(*)::int as rows_n,
                 mode() within group (order by r.feed_type) as feed_type, bool_or(r.first_choice) as first_choice,
                 percentile_cont(0.1) within group (order by r.vc) as vc_lo,
                 percentile_cont(0.5) within group (order by r.vc) as vc_med,
                 percentile_cont(0.9) within group (order by r.vc) as vc_hi,
                 percentile_cont(0.5) within group (order by r.fn_min) as fn_lo,
                 percentile_cont(0.5) within group (order by r.fn_max) as fn_hi,
                 max(gf.fit_pct) as fit
          from r left join public.grade_fit gf
            on gf.brand = r.brand and gf.scheme = r.scheme and gf.code = r.code
           and gf.application = r.application and gf.grade = r.grade
          where r.grade <> ''
          group by r.brand, r.grade),
    gr as (
        select g.*, coalesce(rec.n, 0) as rec_n, iso.iso,
               coalesce(rec.n, 0) > 0 and coalesce(rec.n, 0) >= 0.1 * max(coalesce(rec.n, 0)) over (partition by g.brand) as is_rec
        from g left join rec on rec.brand = g.brand and rec.grade = g.grade
        left join iso on iso.brand = g.brand),
    ranked as (
        select gr.*, row_number() over (partition by gr.brand
                   order by (gr.is_rec or gr.first_choice) desc, gr.fit desc nulls last, gr.vc_med desc nulls last,
                            gr.rec_n desc, gr.grade) as rk
        from gr),
    -- brands with no rows here: their machinability estimates, best grade fit first, then speed
    est as (
        select e.brand, e.grade, true as code_inferred, e.source_rows as rows_n, e.feed_type, false as first_choice,
               e.vc_low_m_min as vc_lo, e.vc_median_m_min as vc_med, e.vc_high_m_min as vc_hi,
               e.fn_low as fn_lo, e.fn_high as fn_hi, e.grade_fit_pct as fit, 0 as rec_n, e.source_iso as iso,
               false as is_rec,
               row_number() over (partition by e.brand order by e.grade_fit_pct desc nulls last,
                                  e.vc_median_m_min desc nulls last, e.source_rows desc, e.grade) as rk
        from public.estimate_fill(p_wnr, p_application, p_hrc) e
        where p_application is not null and not exists (select 1 from gr where gr.brand = e.brand)),
    top as (
        select brand, grade, code_inferred, rows_n, feed_type, first_choice, vc_lo, vc_med, vc_hi, fn_lo, fn_hi,
               fit, rec_n, iso, is_rec, rk, false as est from ranked where rk <= 3
        union all
        select brand, grade, code_inferred, rows_n, feed_type, first_choice, vc_lo, vc_med, vc_hi, fn_lo, fn_hi,
               fit, rec_n, iso, is_rec, rk, true from est where rk <= 3)
    select t.brand, t.rk::int, t.grade,
           case when t.est then 'machinability estimate' when t.is_rec then 'catalog recommended'
                when t.first_choice then 'catalog first choice' else 'fastest grade' end,
           t.rec_n, t.first_choice, round(t.fit::numeric, 1), t.code_inferred, coalesce(t.iso, ''), t.rows_n, t.feed_type,
           round(t.vc_lo::numeric, 0), round(t.vc_med::numeric, 0), round(t.vc_hi::numeric, 0),
           round(t.fn_lo::numeric, 3), round(t.fn_hi::numeric, 3),
           (select count(*)::int from public.inserts i
             where i.brand = t.brand and i.grade = t.grade and i.application = p_application),
           (select coalesce(jsonb_agg(jsonb_build_object('class', cb.cls, 'geometry', cb.geometry, 'inserts', cb.n,
                                                         'fn_min', cb.fn_min, 'fn_max', cb.fn_max,
                                                         'ap_min', cb.ap_min, 'ap_max', cb.ap_max)
                                      order by cb.ord, cb.n desc, cb.geometry), '[]'::jsonb)
              from (select w.geometry, w.fn_min, w.fn_max, w.ap_min, w.ap_max, s.n,
                           case when w.mid < 0.2 then 'finishing' when w.mid < 0.4 then 'medium' else 'roughing' end as cls,
                           case when w.mid < 0.2 then 1 when w.mid < 0.4 then 2 else 3 end as ord,
                           row_number() over (partition by case when w.mid < 0.2 then 1 when w.mid < 0.4 then 2 else 3 end
                                              order by s.n desc, w.geometry) as k
                    from (select f.geometry, min(f.fn_min_mm_rev) as fn_min, max(f.fn_max_mm_rev) as fn_max,
                                 min(f.ap_min_mm) as ap_min, max(f.ap_max_mm) as ap_max,
                                 percentile_cont(0.5) within group (order by (f.fn_min_mm_rev + f.fn_max_mm_rev) / 2) as mid
                          from public.insert_feed_ranges f
                          where f.brand = t.brand and f.application = p_application and f.geometry <> ''
                            and f.fn_min_mm_rev is not null and f.fn_max_mm_rev is not null
                            and (t.iso is null or cardinality(f.iso_groups) = 0 or t.iso = any (f.iso_groups))
                            and (cardinality(f.grades) = 0 or t.grade = any (f.grades))
                          group by f.geometry) w
                    join lateral (select count(*)::int as n from public.inserts i
                                  where i.brand = t.brand and i.grade = t.grade and i.application = p_application
                                    and i.chipbreaker = w.geometry) s on s.n > 0) cb
             where cb.k <= 2),
           t.est
    from top t
    order by t.est, t.brand, t.rk;
$$;
revoke all on function public.best_picks(text, text, numeric) from public;
grant execute on function public.best_picks(text, text, numeric) to anon, authenticated;

drop function if exists public.material_recommendations(text, text, numeric, text, boolean, int, numeric);
create function public.material_recommendations(
    p_wnr text, p_application text default null, p_diameter_mm numeric default null,
    p_brand text default null, p_include_inferred boolean default true, max_rows int default 2000,
    p_hrc numeric default null)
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
        where p_include_inferred and (p_brand is null or ef.brand = p_brand)),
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
revoke all on function public.material_recommendations(text, text, numeric, text, boolean, int, numeric) from public;
grant execute on function public.material_recommendations(text, text, numeric, text, boolean, int, numeric) to anon, authenticated;
comment on function public.material_recommendations(text, text, numeric, text, boolean, int, numeric) is
    'Catalog rows for the material, then (p_include_inferred) CNCpal machinability estimates for brands with no rows '
    'for the operation: source = ''CNCpal machinability estimate'', modifiers.machinability_estimate = true.';
