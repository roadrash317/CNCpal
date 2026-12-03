-- Best picks: each brand's best grade (and inserts) for a material and operation.
--
-- material_rows(wnr, application): the material's cutting rows, looked up code by code through the
--   cutting_data indexes (as material_overview), with the typical speed of each row. Internal helper.
--
-- best_picks(wnr, application): up to three grades per brand, ranked
--   1. catalog picks first: grades the brand's insert list marks 'recommended' for the material's ISO group
--      in this application (Sandvik, Kennametal, WIDIA), on at least 10 % as many inserts as the brand's
--      most recommended grade, or the grade its own table ranks first (Ingersoll milling:
--      modifiers.first_choice);
--   2. then grade fit (grade_fit: speed relative to the brand's fastest grade for the group);
--   3. then median typical speed.
--   With each grade: speed and feed spread over its rows, the number of the brand's inserts in that grade
--   for the application, and (where the brand prints chipbreaker feed windows, turning) the chipbreakers
--   sold in that grade, classed finishing / medium / roughing by the middle of their feed window
--   (< 0.2, < 0.4, >= 0.4 mm/rev).
--
-- best_inserts_for_code(wnr, code): for an insert code or its start ("CNMG 12 04 08", "CNMG120408PM";
--   spaces, dashes and case ignored), each brand's matching inserts with the grade picked as above among
--   the grades that insert is sold in (grades with speeds for the material first), that grade's speed in
--   the material, and the chipbreaker's class and feed window where the brand prints one. Up to 10 per
--   brand: inserts with speeds first, then catalog recommended, grade fit, speed.

create or replace function public.material_rows(p_wnr text, p_application text)
returns table (brand text, scheme text, code text, code_inferred boolean, application text, grade text,
               iso_group text, feed_type text, vc numeric, fn_min numeric, fn_max numeric, first_choice boolean)
language sql stable security definer set search_path = public as $$
    with mc as materialized (
        select m.brand, m.scheme, m.code, m.inferred
        from public.material_codes m
        where m.wnr = p_wnr and m.scheme in ('MC', 'CMC', 'group', 'SMG'))
    select mc.brand, mc.scheme, mc.code, mc.inferred, x.application, x.grade, x.iso_group, x.feed_type,
           coalesce(x.vc_at_fn_mid_m_min, (x.vc_at_fn_min_m_min + x.vc_at_fn_max_m_min) / 2,
                    x.vc_at_fn_min_m_min, x.vc_at_fn_max_m_min),
           coalesce(x.fn_min_mm_rev, x.fn_mid_mm_rev, x.fn_max_mm_rev),
           coalesce(x.fn_max_mm_rev, x.fn_mid_mm_rev, x.fn_min_mm_rev),
           coalesce((x.modifiers ->> 'first_choice')::boolean, false)
    from mc
    cross join lateral (
        select c.* from public.cutting_data c
        where mc.scheme <> 'CMC' and c.brand = mc.brand and c.material_code = mc.code
        union all
        select c.* from public.cutting_data c
        where mc.scheme = 'CMC' and c.brand = mc.brand and c.material_code = '' and c.cmc_no = mc.code) x
    where p_application is null or x.application = p_application;
$$;
revoke all on function public.material_rows(text, text) from public, anon, authenticated;

create or replace function public.best_picks(p_wnr text, p_application text)
returns table (brand text, pick_rank int, grade text, basis text, recommended_inserts int, first_choice boolean,
               grade_fit_pct numeric, code_inferred boolean, iso_group text, rows_n int, feed_type text,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               fn_low numeric, fn_high numeric, inserts_n int, chipbreakers jsonb)
language sql stable security definer set search_path = public as $$
    with r as materialized (select * from public.material_rows(p_wnr, p_application)),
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
    top as (select * from ranked where rk <= 3)
    select t.brand, t.rk::int, t.grade,
           case when t.is_rec then 'catalog recommended'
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
             where cb.k <= 2)
    from top t
    order by t.brand, t.rk;
$$;
revoke all on function public.best_picks(text, text) from public;
grant execute on function public.best_picks(text, text) to anon, authenticated;

create or replace function public.best_inserts_for_code(p_wnr text, p_code text)
returns table (brand text, pick_rank int, insert_code text, chipbreaker text, cut_class text,
               cb_fn_min numeric, cb_fn_max numeric, grade text, basis text,
               application text, grade_fit_pct numeric, code_inferred boolean, iso_group text,
               vc_median_m_min numeric, fn_low numeric, fn_high numeric, feed_type text, product_family text)
language sql stable security definer set search_path = public as $$
    with qq as (select regexp_replace(lower(coalesce(p_code, '')), '[^a-z0-9]+', '', 'g') as v),
    codes as materialized (
        select t.brand, t.code from public.tool_codes t, qq
        where length(qq.v) >= 4 and t.norm like qq.v || '%'
        limit 2000),
    ins as materialized (
        select i.brand, i.iso_code, i.chipbreaker, i.grade, i.iso_group, i.recommendation, i.application, i.product_family
        from codes c join public.inserts i on i.brand = c.brand and i.iso_code = c.code),
    r as materialized (select * from public.material_rows(p_wnr, null)
                       where application in (select distinct application from ins)),
    iso as (select r.brand, r.application, mode() within group (order by r.iso_group) as iso
            from r where r.iso_group <> '' group by r.brand, r.application),
    g as (select r.brand, r.application, r.grade, bool_and(r.code_inferred) as code_inferred,
                 mode() within group (order by r.feed_type) as feed_type,
                 percentile_cont(0.5) within group (order by r.vc) as vc_med,
                 percentile_cont(0.5) within group (order by r.fn_min) as fn_lo,
                 percentile_cont(0.5) within group (order by r.fn_max) as fn_hi,
                 max(gf.fit_pct) as fit
          from r left join public.grade_fit gf
            on gf.brand = r.brand and gf.scheme = r.scheme and gf.code = r.code
           and gf.application = r.application and gf.grade = r.grade
          group by r.brand, r.application, r.grade),
    cand as (   -- one row per brand, insert code and grade sold in it
        select i.brand, i.iso_code, max(i.chipbreaker) as chipbreaker, i.grade, i.application,
               max(i.product_family) as product_family, max(iso.iso) as iso,
               coalesce(bool_or(i.recommendation = 'recommended' and i.iso_group = iso.iso), false) as rec
        from ins i left join iso on iso.brand = i.brand and iso.application = i.application
        group by i.brand, i.iso_code, i.grade, i.application),
    per_code as (   -- the grade picked for each insert code
        select c.*, g.fit, g.vc_med, g.fn_lo, g.fn_hi, g.feed_type, g.code_inferred,
               row_number() over (partition by c.brand, c.iso_code
                                  order by (g.vc_med is not null) desc, c.rec desc, g.fit desc nulls last,
                                           g.vc_med desc nulls last, c.grade) as gk
        from cand c left join g on g.brand = c.brand and g.application = c.application and g.grade = c.grade),
    cbw as (    -- chipbreaker feed windows (turning), classed as in best_picks
        select f.brand, f.application, f.geometry, min(f.fn_min_mm_rev) as fn_min, max(f.fn_max_mm_rev) as fn_max,
               percentile_cont(0.5) within group (order by (f.fn_min_mm_rev + f.fn_max_mm_rev) / 2) as mid
        from public.insert_feed_ranges f
        where f.geometry <> '' and f.fn_min_mm_rev is not null and f.fn_max_mm_rev is not null
          and (f.brand, f.application) in (select distinct c.brand, c.application from cand c)
        group by f.brand, f.application, f.geometry),
    best as (
        select p.*, w.fn_min as cb_fn_min, w.fn_max as cb_fn_max,
               case when w.mid is null then '' when w.mid < 0.2 then 'finishing'
                    when w.mid < 0.4 then 'medium' else 'roughing' end as cls,
               row_number() over (partition by p.brand
                                  order by (p.vc_med is not null) desc, p.rec desc, p.fit desc nulls last,
                                           p.vc_med desc nulls last, length(p.iso_code), p.iso_code) as rk
        from per_code p
        left join cbw w on w.brand = p.brand and w.application = p.application and w.geometry = p.chipbreaker
        where p.gk = 1)
    select b.brand, b.rk::int, b.iso_code, b.chipbreaker, b.cls, round(b.cb_fn_min::numeric, 3), round(b.cb_fn_max::numeric, 3),
           b.grade,
           case when b.rec then 'catalog recommended' when b.vc_med is not null then 'fastest grade'
                else 'no speeds for this material' end,
           b.application, round(b.fit::numeric, 1), b.code_inferred, coalesce(b.iso, ''),
           round(b.vc_med::numeric, 0), round(b.fn_lo::numeric, 3), round(b.fn_hi::numeric, 3), b.feed_type, b.product_family
    from best b where b.rk <= 10
    order by b.brand, b.rk;
$$;
revoke all on function public.best_inserts_for_code(text, text) from public;
grant execute on function public.best_inserts_for_code(text, text) to anon, authenticated;
