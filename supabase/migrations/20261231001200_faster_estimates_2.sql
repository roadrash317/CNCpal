-- Faster speeds page, second pass.
--
-- 1. estimate_fill decided which brands need estimates by working out all of the material's catalog rows
--    (material_rows), the same rows the page then works out again. It now only checks whether there are any,
--    from the cutting_data index alone.
-- 2. machinability_estimates worked out the material's ISO class once per summary row (~4,000 times for one
--    steel's milling) and looked up each row's group with an OR join that can't use the index; both now run
--    once / through the index.
-- 3. material_recommendations reads the grade fit of the material's groups once instead of once per row, and
--    sorts in memory (work_mem 32 MB) instead of in temporary files on disk.
-- 4. The turning filter lists (grade_facets: each grade's insert shapes, corner radii and cut classes) are
--    kept in grade_facet_cache, rebuilt by refresh_cutting_speed_summary after a catalog load (~1,100 rows,
--    ~200 KB); a grade not in it is worked out as before.
--
-- Results are unchanged: checked on 19 material / operation / filter cases for material_recommendations,
-- estimate_fill, machinability_estimates and material_overview. One steel's milling now reads ~24,000
-- database pages instead of ~57,000 (and ~279,000 before 20261231001100).

create or replace function public.machinability_estimates(p_wnr text, p_application text default null,
                                                          p_hrc numeric default null)
returns table (application text, brand text, grade text, tool_family text, same_class boolean,
               source_iso text, source_codes text[], source_rows int, feed_type text,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               fn_low numeric, fn_high numeric, material_pct numeric, grade_fit_pct numeric)
language sql stable security definer set search_path = public as $$
    with tgt as materialized (
        select mm.pct, mm.brand_pct, public.material_iso_class(p_wnr, p_hrc) as iso
        from public.material_machinability mm
        where mm.wnr = p_wnr and mm.condition = case when p_hrc is null then 'soft' else 'hardened' end),
    allowed(target, src, prio) as (values
        ('P', 'P', 0), ('P', 'M', 1), ('P', 'K', 2),
        ('M', 'M', 0), ('M', 'P', 1), ('M', 'S', 2),
        ('K', 'K', 0), ('K', 'P', 1),
        ('N', 'N', 0), ('N', 'K', 1),
        ('S', 'S', 0), ('S', 'M', 1),
        ('H', 'H', 0), ('H', 'P', 1)),
    -- the material's own groups at each brand (catalog-listed ones over inferred ones) and their geometric mean %
    own as materialized (
        select l.brand, l.scheme, l.code, l.inferred, b.pct
        from public.material_links(p_wnr, p_hrc) l
        join public.brand_code_machinability b on b.brand = l.brand and b.scheme = l.scheme and b.code = l.code
        where l.narrower_codes is null or cardinality(l.narrower_codes) = 0),
    -- every group the material is linked to (catalog values: not estimated from)
    links as materialized (select l.brand, l.scheme, l.code from public.material_links(p_wnr, p_hrc) l),
    own_pct as (
        select o.brand, exp(avg(ln(o.pct)) filter (where o.inferred = (select bool_and(o2.inferred) from own o2
                                                                        where o2.brand = o.brand))) as pct
        from own o group by o.brand),
    src as materialized (
        select s.application, s.brand, s.grade, s.tool_family, s.iso_group, s.feed_type, s.rows_n,
               s.vc_p10, s.vc_p50, s.vc_p90, s.fn_lo, s.fn_hi, a.prio,
               case when b.scheme = 'CMC' then b.code else s.material_code end as code,
               b.scheme, b.code as bcode,
               r.pct / b.pct as ratio, abs(ln(r.pct / b.pct)) as dist, tgt.iso, r.pct as tpct
        from tgt
        join allowed a on a.target = tgt.iso
        join public.cutting_speed_summary s on s.iso_group = a.src
        -- the summary row's group: by material code, or by CMC number where the code is empty (one index lookup)
        join public.brand_code_machinability b
          on b.brand = s.brand and b.code = case when s.material_code = '' then s.cmc_no else s.material_code end
         and ((b.scheme <> 'CMC' and s.material_code <> '') or (b.scheme = 'CMC' and s.material_code = ''))
        -- scaled against the material's own groups at the brand, else the brand's rating of the material, else
        -- the cross-brand median; the material's own groups are its catalog values and are not estimated from
        left join own_pct op on op.brand = s.brand
        cross join lateral (
            select coalesce(op.pct, (tgt.brand_pct -> s.brand ->> 'pct')::numeric, tgt.pct) as pct) r
        where not exists (select 1 from links l
                          where l.brand = b.brand and l.scheme = b.scheme and l.code = b.code)
          and (p_application is null or s.application = p_application)
          and (a.src <> 'P' or tgt.iso <> 'H' or p_hrc < 50)
          and abs(ln(r.pct / b.pct)) <= ln(4)),
    best_prio as (
        select src.*, min(src.prio) over (partition by src.application, src.brand, src.grade) as top_prio
        from src),
    near as (
        select bp.*, min(bp.dist) over (partition by bp.application, bp.brand, bp.grade) as min_dist
        from best_prio bp where bp.prio = bp.top_prio),
    kept as (
        select n.* from near n where n.dist <= ln(1.5) or n.dist = n.min_dist)
    select k.application, k.brand, k.grade,
           mode() within group (order by k.tool_family), min(k.prio) = 0,
           min(k.iso_group), array_agg(distinct k.code order by k.code), sum(k.rows_n)::int,
           mode() within group (order by k.feed_type),
           round(least(min(k.vc_p10 * k.ratio), case when min(k.iso) = 'N' then 5000 else 3500 end)::numeric, 0),
           round(least(percentile_cont(0.5) within group (order by k.vc_p50 * k.ratio),
                       case when min(k.iso) = 'N' then 5000 else 3500 end)::numeric, 0),
           round(least(max(k.vc_p90 * k.ratio), case when min(k.iso) = 'N' then 5000 else 3500 end)::numeric, 0),
           round((percentile_cont(0.5) within group (order by k.fn_lo))::numeric, 3),
           round((percentile_cont(0.5) within group (order by k.fn_hi))::numeric, 3),
           round(min(k.tpct)::numeric, 1),
           round(max(gf.fit_pct)::numeric, 1)
    from kept k
    left join public.grade_fit gf
      on gf.brand = k.brand and gf.scheme = k.scheme and gf.code = k.bcode
     and gf.application = k.application and gf.grade = k.grade
    group by k.application, k.brand, k.grade;
$$;

create or replace function public.estimate_fill(p_wnr text, p_application text default null, p_hrc numeric default null)
returns table (application text, brand text, grade text, tool_family text, same_class boolean,
               source_iso text, source_codes text[], source_rows int, feed_type text,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               fn_low numeric, fn_high numeric, material_pct numeric, grade_fit_pct numeric)
language sql stable security definer set search_path = public as $$
    -- the brands and operations with catalog rows for the material: the same rows material_rows returns, but
    -- only whether there are any (read from the index alone, not the rows themselves)
    with mc as materialized (
        select l.brand, l.scheme, l.code, l.narrower_codes
        from public.material_links(p_wnr, p_hrc) l
        where l.scheme in ('MC', 'CMC', 'group', 'SMG')),
    have as materialized (
        select distinct mc.brand, x.application
        from mc
        cross join lateral (
            select c.application from public.cutting_data c
            where mc.scheme <> 'CMC' and c.brand = mc.brand and c.material_code = mc.code
              and (p_application is null or c.application = p_application)
              and (cardinality(mc.narrower_codes) = 0 or not exists (
                      select 1 from public.cutting_data y
                      where y.brand = c.brand and y.material_code = any(mc.narrower_codes)
                        and y.application = c.application and y.source = c.source
                        and y.page is not distinct from c.page))
            union all
            select c.application from public.cutting_data c
            where mc.scheme = 'CMC' and c.brand = mc.brand and c.material_code = '' and c.cmc_no = mc.code
              and (p_application is null or c.application = p_application)) x),
    e as materialized (
        select e.* from public.machinability_estimates(p_wnr, p_application, p_hrc) e
        where not exists (select 1 from have where have.brand = e.brand and have.application = e.application))
    select e.* from e
    where e.same_class or not exists (select 1 from e e2
                                      where e2.brand = e.brand and e2.application = e.application and e2.same_class);
$$;

create or replace function public.material_recommendations(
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
language sql stable security definer set search_path = public set work_mem = '32MB' as $$
    with mc as materialized (
        select l.brand, l.scheme, l.code, l.inferred, l.confidence, l.narrower_codes, l.hardened
        from public.material_links(p_wnr, p_hrc) l
        where l.scheme in ('MC', 'CMC', 'group', 'SMG')
          and (p_brand is null or l.brand = p_brand)
          and (p_include_inferred or not l.inferred)),
    -- grade fit of the material's groups, read once (not once per row)
    gfm as materialized (
        select g.brand, g.scheme, g.code, g.application, g.grade, g.fit_pct
        from public.grade_fit g join mc on g.brand = mc.brand and g.scheme = mc.scheme and g.code = mc.code
        where p_application is null or g.application = p_application),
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
        left join gfm gf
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
    -- each estimate's source groups with the group's machinability %, looked up once per group (not per row)
    es as materialized (
        select e.brand, e.grade, e.grade_fit_pct, e.application, e.same_class, e.source_codes, e.material_pct,
               e.source_iso, s.code, b.scheme = 'CMC' as cmc, b.pct
        from e
        cross join lateral (select distinct unnest(e.source_codes) as code) s
        join public.brand_code_machinability b on b.brand = e.brand and b.code = s.code
        where (b.scheme <> 'CMC' and s.code <> '') or b.scheme = 'CMC'),
    er as (
        select es.brand, es.grade, es.grade_fit_pct, es.application, x.tool_family, x.operation, x.feed_type,
               x.dc_min_mm, x.dc_max_mm, es.same_class, es.source_codes, es.material_pct,
               es.code as src_code,
               es.material_pct / es.pct as ratio,
               case when es.source_iso = 'N' then 5000 else 3500 end as cap,
               x.vc_at_fn_min_m_min, x.vc_at_fn_mid_m_min, x.vc_at_fn_max_m_min,
               x.fn_min_mm_rev, x.fn_mid_mm_rev, x.fn_max_mm_rev
        from es
        cross join lateral (
            select x.* from public.cutting_data x
            where not es.cmc and x.brand = es.brand and x.application = es.application and x.grade = es.grade
              and x.material_code = es.code
            union all
            select x.* from public.cutting_data x
            where es.cmc and x.brand = es.brand and x.application = es.application and x.grade = es.grade
              and x.material_code = '' and x.cmc_no = es.code) x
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

-- 4. turning filter lists, kept
alter function public.grade_facets(text, jsonb) rename to grade_facets_live;
revoke all on function public.grade_facets_live(text, jsonb) from public, anon, authenticated;

create table public.grade_facet_cache (
    application text not null,
    brand       text not null,
    grade       text not null,
    grade_type  text,
    combos      jsonb not null,
    primary key (application, brand, grade)
);
alter table public.grade_facet_cache enable row level security;
revoke all on public.grade_facet_cache from anon, authenticated;

create function public.refresh_grade_facets()
returns void language sql volatile security definer set search_path = public as $$
    truncate public.grade_facet_cache;
    insert into public.grade_facet_cache (application, brand, grade, grade_type, combos)
    select a.application, f.brand, f.grade, f.grade_type, f.combos
    from (select x.application, jsonb_agg(jsonb_build_object('brand', x.brand, 'grade', x.grade)) as picks
          from (select distinct i.application, i.brand, i.grade from public.inserts i
                where i.grade <> '' and i.application is not null) x
          group by x.application) a
    cross join lateral public.grade_facets_live(a.application, a.picks) f;
$$;
revoke all on function public.refresh_grade_facets() from public, anon, authenticated;
grant execute on function public.refresh_grade_facets() to service_role;

create function public.grade_facets(p_application text, p_picks jsonb)
returns table (brand text, grade text, grade_type text, combos jsonb)
language plpgsql stable security definer set search_path = public as $$
declare missing jsonb;
begin
    return query
        select c.brand, c.grade, c.grade_type, c.combos
        from public.grade_facet_cache c
        join (select distinct x.brand, x.grade
              from jsonb_to_recordset(coalesce(p_picks, '[]'::jsonb)) as x(brand text, grade text)) p
          on p.brand = c.brand and p.grade = c.grade
        where c.application = p_application;
    -- grades not in the cache (none after a refresh): worked out as before
    select jsonb_agg(jsonb_build_object('brand', x.brand, 'grade', x.grade)) into missing
    from (select distinct x.brand, x.grade
          from jsonb_to_recordset(coalesce(p_picks, '[]'::jsonb)) as x(brand text, grade text)
          where x.brand is not null and x.grade is not null) x
    where not exists (select 1 from public.grade_facet_cache c
                      where c.application = p_application and c.brand = x.brand and c.grade = x.grade);
    if missing is not null then
        return query select f.brand, f.grade, f.grade_type, f.combos from public.grade_facets_live(p_application, missing) f;
    end if;
end $$;
revoke all on function public.grade_facets(text, jsonb) from public;
grant execute on function public.grade_facets(text, jsonb) to anon, authenticated;

create or replace function public.refresh_cutting_speed_summary()
returns void language sql security definer set search_path = public as $$
    refresh materialized view public.cutting_speed_summary;
    truncate public.page_cache;
    select public.refresh_grade_facets();
$$;

select public.refresh_grade_facets();

notify pgrst, 'reload schema';
