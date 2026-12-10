-- Speeds page filters for turning: insert shape, corner radius, cut (chipbreaker class) and grade type.
--
-- grade_type(brand, grade): the kind of cutting material a grade is, from each brand's grade naming
-- (CVD / PVD coated carbide, uncoated carbide, cermet, ceramic, CBN, PCD). Grades whose naming doesn't say
-- for certain return null ("not classified") rather than a guess.
create function public.grade_type(p_brand text, p_grade text)
returns text language sql immutable set search_path = public as $$
    select case
        when p_brand = 'Sandvik Coromant' then case
            when p_grade ~ '^CB' then 'CBN' when p_grade ~ '^CC' then 'Ceramic' when p_grade ~ '^CD' then 'PCD'
            when p_grade ~ '^CT' or p_grade = 'GC1525' then 'Cermet'
            when p_grade ~ '^GC1' or p_grade = 'GC2035' then 'PVD coated carbide'
            when p_grade ~ '^GC[234]' or p_grade = 'S05F' then 'CVD coated carbide'
            when p_grade ~ '^H1' then 'Uncoated carbide' end
        when p_brand = 'Seco Tools' then case
            when p_grade ~ '^(CBN|CH)' then 'CBN' when p_grade ~ '^PCD' then 'PCD'
            when p_grade ~ '^T[PKMS][0-9]501$' or p_grade in ('TP1020', 'TP1030') then 'CVD coated carbide'
            when p_grade ~ '^CP[0-9]' or p_grade in ('TS2000', 'TS2500', 'TH1000', 'TH1500') then 'PVD coated carbide'
            when p_grade in ('CS100', 'CW100') then 'Ceramic'
            when p_grade in ('883', '890') then 'Uncoated carbide' end
        when p_brand = 'Kennametal' then case
            when p_grade ~ '^KB' then 'CBN' when p_grade ~ '^KD' then 'PCD' when p_grade ~ '^KY' then 'Ceramic'
            when p_grade in ('KT315', 'KTP10') then 'Cermet'
            when p_grade ~ '^KC(P|K|M[0-9])' or p_grade ~ '^KC9' then 'CVD coated carbide'
            when p_grade ~ '^KC(5|U|S)' or p_grade in ('KU10', 'KU25T') then 'PVD coated carbide'
            when p_grade in ('K1', 'K2', 'K3', 'K313', 'K68') then 'Uncoated carbide' end
        when p_brand = 'ISCAR' then case
            when p_grade ~ '^IB' then 'CBN' when p_grade ~ '^ID' then 'PCD' when p_grade ~ '^(IN|IW)[0-9]' then 'Ceramic'
            when p_grade ~ '^IC[0-9]+N$' then 'Cermet'
            when p_grade ~ '^IC(5[0-9]{3}|6[0-9]{3}|8[0-9]{3}|9[0-9]{3})$' then 'CVD coated carbide'
            when p_grade ~ '^IC(1[0-9]{3}|3[0-9]{3}|[2-9][0-9]{2})$' then 'PVD coated carbide'
            when p_grade in ('IC04', 'IC07', 'IC08', 'IC20') then 'Uncoated carbide' end
        when p_brand = 'Walter' then case
            when p_grade ~ '^WCB' then 'CBN' when p_grade ~ '^WCD' then 'PCD' when p_grade ~ '^WIS' then 'Ceramic'
            when p_grade ~ '^W(PP|KP|KK|MP|AK)' then 'CVD coated carbide'
            when p_grade ~ '^W(SM|XM|XP|SP)' then 'PVD coated carbide'
            when p_grade in ('WK1', 'WN10', 'WNN10') then 'Uncoated carbide' end
        when p_brand = 'Widia' then case
            when p_grade ~ '^W[PKM][0-9]+CT$' then 'CVD coated carbide'
            when p_grade ~ '^W[SU][0-9]+PT$' then 'PVD coated carbide'
            when p_grade = 'THM' then 'Uncoated carbide' end
        when p_brand = 'Ingersoll' then case
            when p_grade ~ '^KB' then 'CBN' when p_grade in ('AB20', 'AB2010', 'AB30', 'AS10') then 'Ceramic'
            when p_grade in ('CT3000', 'PV3010') then 'Cermet'
            when p_grade ~ '^TT8' then 'CVD coated carbide' end
    end;
$$;
grant execute on function public.grade_type(text, text) to anon, authenticated;

-- grade_facets: for each brand and grade on the page, its grade type and the inserts it is sold in for the
-- operation as [shape letter, corner radius mm, cut class] (shape: ISO 1832 turning letters only; class from the
-- chipbreaker's catalog feed window: finishing under 0.2, medium under 0.4, roughing above, mm/rev), so the page
-- can offer what is present and keep the rows whose grade comes in the chosen combination.
create function public.grade_facets(p_application text, p_picks jsonb)
returns table (brand text, grade text, grade_type text, combos jsonb)
language sql stable security definer set search_path = public as $$
    with p as (
        select distinct x.brand, x.grade
        from jsonb_to_recordset(coalesce(p_picks, '[]'::jsonb)) as x(brand text, grade text)
        where x.brand is not null and x.grade is not null
    ),
    i as (
        select distinct p.brand, p.grade,
               nullif(left(coalesce(nullif(i.insert_shape, ''), m[1], ''), 1), '') as shape,
               coalesce(case when i.corner_radius_mm > 0 then i.corner_radius_mm end,
                        case when m[4] ~ '^[0-9]{2}$' and m[4] <> '00' then m[4]::numeric / 10 end) as re,
               coalesce(nullif(i.chipbreaker, ''), nullif(m[5], '')) as cb
        from p
        join public.inserts i on i.brand = p.brand and i.grade = p.grade and i.application = p_application
        left join lateral regexp_match(upper(i.iso_code),
            '^([A-Z]{4}) ?([0-9]{2}) ?([0-9T][0-9]) ?([0-9]{2}|M0) ?-?([A-Z][A-Z0-9]*)?') m on true
    ),
    w as (
        select f.brand, f.geometry, (min(f.fn_min_mm_rev) + max(f.fn_max_mm_rev)) / 2 as mid
        from public.insert_feed_ranges f
        where f.application = p_application and f.brand in (select p.brand from p)
        group by f.brand, f.geometry
    )
    select p.brand, p.grade, public.grade_type(p.brand, p.grade),
           coalesce((select jsonb_agg(distinct jsonb_build_array(
                                case when i.shape in ('C', 'D', 'E', 'K', 'L', 'M', 'R', 'S', 'T', 'V', 'W') then i.shape end,
                                case when i.re <= 3.2 then i.re end,
                                case when w.mid is null then null when w.mid < 0.2 then 'finishing'
                                     when w.mid < 0.4 then 'medium' else 'roughing' end))
                     from i left join w on w.brand = i.brand and w.geometry = i.cb
                     where i.brand = p.brand and i.grade = p.grade), '[]'::jsonb)
    from p;
$$;
revoke all on function public.grade_facets(text, jsonb) from public;
grant execute on function public.grade_facets(text, jsonb) to anon, authenticated;

drop function public.pick_inserts(text, jsonb);
create function public.pick_inserts(p_application text, p_picks jsonb, p_shape text default null, p_radius numeric default null)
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
        where p_shape is null or left(coalesce(nullif(i.insert_shape, ''), m[1], ''), 1) = upper(p_shape)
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
        where p_radius is null or c.re = p_radius
    ),
    -- the check reads a view over every cutting-data row, so it runs only on each class's top five
    checked as (
        select r.*, exists (select 1 from public.insert_cutting_data v
                            where v.brand = r.brand and v.iso_code = r.iso_code and v.grade = r.grade) as has_data
        from ranked r
        where r.rk <= 5 and (r.cls is not null or not r.any_window)
    ),
    final as (
        select k.*, row_number() over (partition by k.brand, k.grade, coalesce(k.cls, '') order by k.has_data desc, k.rk) as rk2
        from checked k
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
    from final r
    where r.rk2 = 1
    group by r.brand, r.grade;
$$;
revoke all on function public.pick_inserts(text, jsonb, text, numeric) from public;
grant execute on function public.pick_inserts(text, jsonb, text, numeric) to anon, authenticated;

notify pgrst, 'reload schema';
