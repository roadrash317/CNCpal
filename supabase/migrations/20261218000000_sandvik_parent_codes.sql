-- Sandvik's broad material codes. Sandvik's tables print many rows for a whole group with sub-group 0
-- (M1.0.Z.AQ: austenitic stainless; P1.0.Z.AN; P3.0.Z.AN) and only some for the sub-groups its material
-- list uses (304 is M1.1.Z.AQ). Turning, grooving, threading and milling for 304 are printed only under
-- M1.0.Z.AQ, so 304 had no Sandvik turning data.
--
-- derive_parent_codes.py now links each material to the parent code of its Sandvik codes (same group,
-- process and treatment, sub-group 0), with the material's own codes in narrower_codes (method,
-- inferred and confidence are its own codes'). A parent's row is used only where the same table (brand, application, source,
-- page) has no row for a narrower code: the drill tables that print both M1.0 and M1.1 rows give 304
-- its M1.1 values, not both. Every reader of material_codes applies that rule: material_cutting_data,
-- material_overview, material_rows and tool_speeds (which needs the row's own application, source and
-- page, now at the end of insert_cutting_data).

alter table public.material_codes add column if not exists narrower_codes text[] not null default '{}';
comment on column public.material_codes.narrower_codes is
    'For a parent-class link (Sandvik M1.0.Z.AQ for a material listed as M1.1.Z.AQ): the material''s own codes '
    'under this one. The parent''s rows are used only in tables (brand, application, source, page) that have no '
    'row for one of these. Empty for every other link.';
-- the fallback check looks up a narrower code's rows in one table: without this index it reads all of
-- the code's rows for every parent row (material_overview for 304: 1.2 s instead of 40 ms)
create index if not exists cutting_data_table_idx
    on public.cutting_data (brand, material_code, application, source, page);

create or replace view public.material_cutting_data with (security_invoker = true) as
select m.wnr, m.din_en, m.aisi_sae, m.uns, m.jis, m.family,
       mc.brand, mc.scheme as code_scheme, mc.code as brand_material_code,
       mc.inferred as code_inferred, mc.method as code_method, mc.confidence as code_confidence,
       mc.accuracy as code_accuracy,
       mm.pct as machinability_pct, mm.condition as machinability_condition,
       c.grade, gf.fit_pct as grade_fit_pct,
       c.application, c.tool_family, c.operation, c.iso_group, c.material as brand_material,
       c.hardness, c.feed_type, c.values_paired, c.dc_min_mm, c.dc_max_mm,
       c.fn_min_mm_rev, c.fn_mid_mm_rev, c.fn_max_mm_rev,
       c.vc_at_fn_min_m_min, c.vc_at_fn_mid_m_min, c.vc_at_fn_max_m_min,
       round(c.vc_at_fn_min_m_min * 3.28084, 0) as vc_min_sfm,
       round(c.vc_at_fn_mid_m_min * 3.28084, 0) as vc_mid_sfm,
       round(c.vc_at_fn_max_m_min * 3.28084, 0) as vc_max_sfm,
       round(c.fn_min_mm_rev / 25.4, 4) as feed_min_in,
       round(c.fn_mid_mm_rev / 25.4, 4) as feed_mid_in,
       round(c.fn_max_mm_rev / 25.4, 4) as feed_max_in,
       c.modifiers, c.source, c.page
from public.materials m
join public.material_codes mc on mc.wnr = m.wnr
join public.cutting_data c
  on c.brand = mc.brand
 and (   (mc.scheme = 'MC'  and c.material_code = mc.code)
      or (mc.scheme = 'CMC' and c.material_code = '' and c.cmc_no = mc.code)
      or (mc.scheme in ('group', 'SMG') and c.material_code = mc.code))
 and (cardinality(mc.narrower_codes) = 0 or not exists (
         select 1 from public.cutting_data y
         where y.brand = c.brand and y.material_code = any(mc.narrower_codes) and y.application = c.application
           and y.source = c.source and y.page is not distinct from c.page))
left join public.material_machinability mm
  on mm.wnr = m.wnr
 and mm.condition = case when (mc.brand = 'ISCAR' and mc.code in ('38', '39', '40', '41'))
                           or (mc.brand <> 'ISCAR' and mc.code like 'H%') then 'hardened' else 'soft' end
left join public.grade_fit gf
  on gf.brand = mc.brand and gf.scheme = mc.scheme and gf.code = mc.code
 and gf.application = c.application and gf.grade = c.grade;

create or replace view public.insert_cutting_data with (security_invoker = true) as
select i.brand, i.iso_code, i.ansi_code, i.insert_shape, i.chipbreaker, i.corner_radius_mm,
       i.grade, i.iso_group, i.recommendation, i.product_family, i.application,
       i.insert_size, i.dc_min_mm as insert_dc_min_mm, i.dc_max_mm as insert_dc_max_mm,
       c.tool_family, c.operation, c.material_code, c.cmc_no, c.material, c.hardness, c.hardness_hb,
       c.feed_type, c.values_paired, c.dc_min_mm, c.dc_max_mm,
       c.fn_min_mm_rev, c.fn_mid_mm_rev, c.fn_max_mm_rev,
       c.vc_at_fn_min_m_min, c.vc_at_fn_mid_m_min, c.vc_at_fn_max_m_min, c.ap_mm, c.modifiers,
       -- imperial
       round(c.vc_at_fn_min_m_min * 3.28084, 0) as vc_min_sfm,
       round(c.vc_at_fn_mid_m_min * 3.28084, 0) as vc_mid_sfm,
       round(c.vc_at_fn_max_m_min * 3.28084, 0) as vc_max_sfm,
       round(c.fn_min_mm_rev / 25.4, 4) as feed_min_in,
       round(c.fn_mid_mm_rev / 25.4, 4) as feed_mid_in,
       round(c.fn_max_mm_rev / 25.4, 4) as feed_max_in,
       round(c.ap_mm / 25.4, 3) as ap_in,
       round(i.corner_radius_mm / 25.4, 4) as corner_radius_in,
       round(i.dc_min_mm / 25.4, 3) as insert_dc_min_in,
       round(i.dc_max_mm / 25.4, 3) as insert_dc_max_in,
       round(c.dc_min_mm / 25.4, 3) as dc_min_in,
       round(c.dc_max_mm / 25.4, 3) as dc_max_in,
       -- the cutting-data row's own application and table (tool_speeds' parent-class fallback)
       c.application as data_application, c.source, c.page
from public.inserts i
join public.cutting_data c
  on c.brand = i.brand and c.grade = i.grade
 and (c.iso_group = i.iso_group or c.iso_group = '' or i.iso_group = '')
 and (c.application = i.application or c.application = '' or i.application = '')
 and (c.catalog_number = '' or c.catalog_number = i.iso_code or c.catalog_number = any(i.tool_families))
 and (c.tool_family = '' or i.product_family like c.tool_family || '%' or c.tool_family = any(i.tool_families))
 -- drill rows that name insert geometries/variants (e.g. ["-PM","-GP"], ["-L5W"]) only match
 -- inserts with that chipbreaker (870-1200-10-PM -> PM, DS20-0104-P-L5W -> L5W)
 and (not (c.modifiers ? 'geometries') or jsonb_array_length(c.modifiers->'geometries') = 0
      or (c.modifiers->'geometries') ? ('-' || i.chipbreaker))
 -- tap rows that name tap lines / tool codes only match taps whose code starts with one of them
 and (not (c.modifiers ? 'tap_lines')
      or exists (select 1 from jsonb_array_elements_text(c.modifiers->'tap_lines') t(line)
                 where i.iso_code like t.line || '%'))
 -- diameter ranges must overlap; catalog ranges meet exactly (..-11.99, 12.00-..), so no tolerance
 and (i.dc_min_mm is null or c.dc_min_mm is null
      or (c.dc_min_mm <= i.dc_max_mm and c.dc_max_mm >= i.dc_min_mm));


create or replace function public.material_overview(p_wnr text)
returns table (brand text, application text, rows_n int, code_inferred boolean,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               best_grade text, best_grade_fit_pct numeric)
language sql stable security definer set search_path = public as $$
    with mc as materialized (
        select m.brand, m.scheme, m.code, m.inferred, m.narrower_codes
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

create or replace function public.material_rows(p_wnr text, p_application text)
returns table (brand text, scheme text, code text, code_inferred boolean, application text, grade text,
               iso_group text, feed_type text, vc numeric, fn_min numeric, fn_max numeric, first_choice boolean)
language sql stable security definer set search_path = public as $$
    with mc as materialized (
        select m.brand, m.scheme, m.code, m.inferred, m.narrower_codes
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
          and (cardinality(mc.narrower_codes) = 0 or not exists (
                  select 1 from public.cutting_data y
                  where y.brand = c.brand and y.material_code = any(mc.narrower_codes)
                    and y.application = c.application and y.source = c.source
                    and y.page is not distinct from c.page))
        union all
        select c.* from public.cutting_data c
        where mc.scheme = 'CMC' and c.brand = mc.brand and c.material_code = '' and c.cmc_no = mc.code) x
    where p_application is null or x.application = p_application;
$$;
revoke all on function public.material_rows(text, text) from public, anon, authenticated;

create or replace function public.tool_speeds(p_code text, p_wnr text, p_brand text default null,
                                              max_rows int default 200)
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
        from public.material_codes m
        where m.wnr = p_wnr
    ), rows as (
        select c.*, mc.inferred as mi, mc.method as mm,
               case c.recommendation when 'recommended' then 1 when 'complementary' then 2 else 3 end as rk
        from t
        join public.insert_cutting_data c on c.brand = t.brand and c.iso_code = t.code
        join mc on mc.brand = c.brand
         and (   (mc.scheme = 'CMC' and c.cmc_no <> '' and c.cmc_no = mc.code)
              or (mc.scheme = 'MC' and c.material_code = mc.code
                  and (c.cmc_no = '' or not exists (select 1 from mc x where x.brand = c.brand and x.scheme = 'CMC')))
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
           round(s.vs, 1), round(s.vs * 3.28084, 0), s.modifiers
    from s
    order by s.rk, s.vs desc nulls last, s.grade
    limit greatest(1, least(max_rows, 1000));
$$;

grant execute on function public.tool_speeds(text, text, text, int) to anon, authenticated;
