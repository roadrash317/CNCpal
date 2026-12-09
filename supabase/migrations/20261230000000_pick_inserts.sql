-- pick_inserts: example inserts for the grades shown on the Best picks cards, so a turning card can name a
-- full insert (shape, size, corner radius, chipbreaker and grade: "CNMG 12 04 08-PM GC4325") and give a feed
-- where the brand prints its speeds without one.
--
-- p_picks is a JSON array of {brand, grade, iso} (the cards' grades and the material's ISO group per brand).
-- For each grade, candidates are the inserts the brand sells in that grade for the application. Shape, corner
-- radius and chipbreaker come from the inserts table, or are read from an ISO code when the table has none
-- ("DNMG150608CT" -> DNMG, 0.8 mm, CT). Each candidate gets the brand's catalog feed window for its
-- chipbreaker (insert_feed_ranges, matched on grade and ISO group where the window lists them), and is
-- classed finishing / medium / roughing by the middle of that window (< 0.2, < 0.4 mm/rev, above).
-- The window printed for that exact insert is used when the catalog has one (sizes and radii differ),
-- else the chipbreaker's general window.
-- Ranking: recommended for this ISO group first, then a chipbreaker with a feed window, then the grade's most
-- sold shape (code family for grooving / threading codes) and size, corner radius nearest 0.8 mm, then the code. One example per class (up to three); a grade
-- whose inserts have no feed windows gets its single best example.
create or replace function public.pick_inserts(p_application text, p_picks jsonb)
returns table (brand text, grade text, examples jsonb)
language sql stable security definer set search_path = public as $$
    with p as (
        select x.brand, x.grade, nullif(x.iso, '') as iso
        from jsonb_to_recordset(coalesce(p_picks, '[]'::jsonb)) as x(brand text, grade text, iso text)
        where x.brand is not null and x.grade is not null
    ),
    c0 as (
        select distinct on (p.brand, p.grade, i.iso_code)
               p.brand, p.grade, p.iso, i.iso_code,
               (i.recommendation = 'recommended' and i.iso_group = p.iso) as rec,
               coalesce(nullif(i.chipbreaker, ''), nullif(m[5], '')) as cb,
               coalesce(nullif(i.insert_shape, ''), m[1]) as shape, m[2] as size,
               regexp_replace(upper(i.iso_code), '[^A-Z0-9]', '', 'g') as norm,
               coalesce(case when i.corner_radius_mm > 0 then i.corner_radius_mm end,
                        case when m[4] ~ '^[0-9]{2}$' and m[4] <> '00' then m[4]::numeric / 10 end) as re
        from p
        join public.inserts i on i.brand = p.brand and i.grade = p.grade and i.application = p_application
        left join lateral regexp_match(upper(i.iso_code),
            '^([A-Z]{4}) ?([0-9]{2}) ?([0-9T][0-9]) ?([0-9]{2}|M0) ?-?([A-Z][A-Z0-9]*)?') m on true
        order by p.brand, p.grade, i.iso_code, (i.recommendation = 'recommended' and i.iso_group = p.iso) desc
    ),
    c as (
        select c0.*, w.fn_min, w.fn_max, w.fn_start, w.ap_min, w.ap_max,
               -- popularity of the shape (or, for codes that aren't ISO turning codes, of the code family:
               -- its first four letters and digits), and of the size within it
               count(*) over (partition by c0.brand, c0.grade, coalesce(c0.shape, left(c0.norm, 4))) as shape_n,
               count(*) over (partition by c0.brand, c0.grade, coalesce(c0.shape, left(c0.norm, 4)), c0.size) as size_n,
               case when w.fn_min is null then null
                    when (w.fn_min + w.fn_max) / 2 < 0.2 then 'finishing'
                    when (w.fn_min + w.fn_max) / 2 < 0.4 then 'medium' else 'roughing' end as cls
        from c0
        left join lateral (      -- the window printed for this exact insert if there is one, else the chipbreaker's
            select min(f.fn_min_mm_rev) as fn_min, max(f.fn_max_mm_rev) as fn_max,
                   percentile_cont(0.5) within group (order by f.fn_start_mm_rev) as fn_start,
                   min(f.ap_min_mm) as ap_min, max(f.ap_max_mm) as ap_max
            from (select f.*, rank() over (order by (f.insert_code <> '' and
                                                     regexp_replace(upper(f.insert_code), '[^A-Z0-9]', '', 'g') = c0.norm) desc,
                                                    (f.insert_code = '') desc) as k
                  from public.insert_feed_ranges f
                  where c0.cb is not null and f.brand = c0.brand and f.application = p_application and f.geometry = c0.cb
                    and (cardinality(f.grades) = 0 or c0.grade = any (f.grades))
                    and (c0.iso is null or cardinality(f.iso_groups) = 0 or c0.iso = any (f.iso_groups))) f
            where f.k = 1
        ) w on true
    ),
    ranked as (
        select c.*, row_number() over (
                   partition by c.brand, c.grade, coalesce(c.cls, '')
                   order by c.rec desc, (c.fn_min is not null) desc, c.shape_n desc, c.size_n desc,
                            abs(coalesce(c.re, 0.8) - 0.8), length(c.iso_code), c.iso_code) as rk,
               bool_or(c.cls is not null) over (partition by c.brand, c.grade) as any_window
        from c
    )
    select r.brand, r.grade,
           jsonb_agg(jsonb_build_object(
               'code', r.iso_code,
               'label', case when upper(replace(r.iso_code, ' ', '')) like '%' || upper(replace(r.grade, ' ', '')) || '%'
                             then r.iso_code else r.iso_code || ' ' || r.grade end,
               'chipbreaker', r.cb, 'shape', r.shape, 'corner_radius_mm', r.re, 'class', r.cls,
               'recommended', r.rec, 'fn_min', r.fn_min, 'fn_max', r.fn_max,
               'fn_start', round(r.fn_start::numeric, 3), 'ap_min', r.ap_min, 'ap_max', r.ap_max)
               order by case r.cls when 'finishing' then 1 when 'medium' then 2 when 'roughing' then 3 else 4 end)
    from ranked r
    where r.rk = 1 and (r.cls is not null or not r.any_window)
    group by r.brand, r.grade;
$$;
revoke all on function public.pick_inserts(text, jsonb) from public;
grant execute on function public.pick_inserts(text, jsonb) to anon, authenticated;
