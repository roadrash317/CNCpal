-- tool_speeds: the grade's speeds per material, not only where an insert has none at all.
-- The speeds table links each grade to an example insert. When the grade's speeds for that material come from
-- one of the brand's tables and the insert belongs to another (ISCAR IC908: 4140 is in its PICCO / XCMT table,
-- the example LNMX 110408L-HT's own table doesn't list 4140), the insert page had no speeds for the grade there
-- (74 of 1,063 links on six materials). Now, for each grade and material, an insert without rows of its own
-- shows the grade's rows (modifiers.grade_level), under its own operation if there are any, else, between general turning and
-- parting and grooving only, the other one's (modifiers.data_application). Threading and boring rows are no
-- longer offered to other operations' inserts.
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
    ), rows_all as (
        select c.*, mc.inferred as mi, mc.method as mm,
               case c.recommendation when 'recommended' then 1 when 'complementary' then 2 else 3 end as rk
        from t
        join (select v.*, true as same_application, false as grade_level
              from public.insert_cutting_data v
              where (v.brand, v.iso_code) in (select t.brand, t.code from t)
              union all          -- the grade's speeds, used below where none are tied to this insert
              select g.*, true
              from public.insert_grade_cutting_data g
              where (g.brand, g.iso_code) in (select t.brand, t.code from t)) c
          on c.brand = t.brand and c.iso_code = t.code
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
    ), rows as (
        -- per material: the insert's own rows for a grade; else the grade's rows under the insert's operation;
        -- else the grade's rows under another turning-type operation
        select r.* from rows_all r
        where not r.grade_level
           or (not exists (select 1 from rows_all x where not x.grade_level and x.iso_code = r.iso_code and x.grade = r.grade)
               and (r.same_application
                    -- another operation's speeds only between turning and grooving (MDT-type inserts are sold
                    -- under one and printed under the other), never threading or boring
                    or (r.application in ('GENERAL TURNING', 'PARTING AND GROOVING')
                        and r.data_application in ('GENERAL TURNING', 'PARTING AND GROOVING')
                        and not exists (select 1 from rows_all x where x.grade_level and x.same_application
                                                               and x.iso_code = r.iso_code and x.grade = r.grade))))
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
           round(s.vs, 1), round(s.vs * 3.28084, 0),
           case when s.grade_level then coalesce(s.modifiers, '{}'::jsonb) || jsonb_build_object('grade_level', true)
                    || case when s.same_application then '{}'::jsonb else jsonb_build_object('data_application', s.data_application) end
                else s.modifiers end
    from s
    order by s.rk, s.vs desc nulls last, s.grade
    limit greatest(1, least(max_rows, 1000));
$$;
revoke all on function public.tool_speeds(text, text, text, int, numeric) from public;
grant execute on function public.tool_speeds(text, text, text, int, numeric) to anon, authenticated;
