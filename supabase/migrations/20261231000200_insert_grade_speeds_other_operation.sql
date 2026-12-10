-- Insert pages: the grade's speeds from another operation where it has none under the insert's own.
-- 13 turning-type grades sell inserts under one operation and print their speeds under another (Seco TGP25 /
-- CP30 inserts listed under general turning, speeds under parting and grooving; Kennametal KCS10B the other
-- way; Sandvik CC6220). insert_grade_cutting_data now joins across turning, grooving, threading and boring and
-- says whether the row is the insert's own operation (same_application, a new last column). tool_speeds uses
-- another operation's rows only for an insert and grade with none under its own, and adds
-- modifiers.data_application so the app names the operation the speeds were printed for.
create or replace view public.insert_grade_cutting_data with (security_invoker = true) as
SELECT i.brand,
    i.iso_code,
    i.ansi_code,
    i.insert_shape,
    i.chipbreaker,
    i.corner_radius_mm,
    i.grade,
    i.iso_group,
    i.recommendation,
    i.product_family,
    i.application,
    i.insert_size,
    i.dc_min_mm AS insert_dc_min_mm,
    i.dc_max_mm AS insert_dc_max_mm,
    c.tool_family,
    c.operation,
    c.material_code,
    c.cmc_no,
    c.material,
    c.hardness,
    c.hardness_hb,
    c.feed_type,
    c.values_paired,
    c.dc_min_mm,
    c.dc_max_mm,
    c.fn_min_mm_rev,
    c.fn_mid_mm_rev,
    c.fn_max_mm_rev,
    c.vc_at_fn_min_m_min,
    c.vc_at_fn_mid_m_min,
    c.vc_at_fn_max_m_min,
    c.ap_mm,
    c.modifiers,
    round(c.vc_at_fn_min_m_min * 3.28084, 0) AS vc_min_sfm,
    round(c.vc_at_fn_mid_m_min * 3.28084, 0) AS vc_mid_sfm,
    round(c.vc_at_fn_max_m_min * 3.28084, 0) AS vc_max_sfm,
    round(c.fn_min_mm_rev / 25.4, 4) AS feed_min_in,
    round(c.fn_mid_mm_rev / 25.4, 4) AS feed_mid_in,
    round(c.fn_max_mm_rev / 25.4, 4) AS feed_max_in,
    round(c.ap_mm / 25.4, 3) AS ap_in,
    round(i.corner_radius_mm / 25.4, 4) AS corner_radius_in,
    round(i.dc_min_mm / 25.4, 3) AS insert_dc_min_in,
    round(i.dc_max_mm / 25.4, 3) AS insert_dc_max_in,
    round(c.dc_min_mm / 25.4, 3) AS dc_min_in,
    round(c.dc_max_mm / 25.4, 3) AS dc_max_in,
    c.application AS data_application,
    c.source,
    c.page,
    c.application = i.application OR c.application = ''::text OR i.application = ''::text AS same_application
   FROM public.inserts i
     JOIN public.cutting_data c ON c.brand = i.brand AND c.grade = i.grade AND (c.iso_group = i.iso_group OR c.iso_group = ''::text OR i.iso_group = ''::text) AND (NOT c.modifiers ? 'geometries'::text OR jsonb_array_length(c.modifiers -> 'geometries'::text) = 0 OR (c.modifiers -> 'geometries'::text) ? ('-'::text || i.chipbreaker)) AND (NOT c.modifiers ? 'tap_lines'::text OR (EXISTS ( SELECT 1
           FROM jsonb_array_elements_text(c.modifiers -> 'tap_lines'::text) t(line)
          WHERE i.iso_code ~~ (t.line || '%'::text)))) AND (i.dc_min_mm IS NULL OR c.dc_min_mm IS NULL OR c.dc_min_mm <= i.dc_max_mm AND c.dc_max_mm >= i.dc_min_mm)
  WHERE i.application = ANY (ARRAY['GENERAL TURNING'::text, 'PARTING AND GROOVING'::text, 'THREAD TURNING'::text, 'BORING'::text])
    AND (c.application = ANY (ARRAY['GENERAL TURNING'::text, 'PARTING AND GROOVING'::text, 'THREAD TURNING'::text, 'BORING'::text]) OR c.application = ''::text);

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
        join (select v.*, true as same_application, false as grade_level
              from public.insert_cutting_data v
              where (v.brand, v.iso_code) in (select t.brand, t.code from t)
              union all          -- the grade's speeds where none are tied to this insert (see above)
              select g.*, true
              from public.insert_grade_cutting_data g
              where (g.brand, g.iso_code) in (select t.brand, t.code from t)
                and not exists (select 1 from public.insert_cutting_data v
                                where v.brand = g.brand and v.iso_code = g.iso_code and v.grade = g.grade)
                -- another operation's speeds only where the grade has none under the insert's own
                and (g.same_application or not exists (
                        select 1 from public.insert_grade_cutting_data x
                        where x.brand = g.brand and x.iso_code = g.iso_code and x.grade = g.grade and x.same_application))) c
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
