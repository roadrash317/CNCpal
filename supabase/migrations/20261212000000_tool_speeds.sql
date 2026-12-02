-- A tool's speeds and feeds for any material, and its catalog feed / depth window.
--
-- tool_speeds(p_code, p_wnr [, p_brand]): every cutting-data row that applies to the tool (through
-- insert_cutting_data: grade, ISO group, application, cutter family, diameter band ...) for the
-- material's codes at that brand (material_codes: Sandvik MC / CMC, Seco SMG, ISCAR / Kennametal /
-- WIDIA / Hertel groups). The code is matched ignoring spaces, dashes and case (tool_codes.norm), so
-- "CNMG120408PM" finds "CNMG 12 04 08-PM"; p_brand narrows a code two brands share.
--   * Sandvik rows printed for a CMC hardness class match the material's CMC codes; rows with no CMC
--     match its MC code (so 4140 annealed doesn't also get the hardened-and-tempered rows).
--   * A row printed for several ISO groups appears once, with its best recommendation.
--   * vc_start_m_min: the catalog's start / recommended speed, else the middle of its window.
--   * material / hardness: the brand's description of the row's material class; a material can link to
--     more than one (42CrMo4: Sandvik's annealed P2.1.Z.AN and hardened-and-tempered P2.5.Z.HT).
--   * code_inferred / code_method say when the material's group at that brand is an estimate.
-- Ordered recommended first, then by start speed.
--
-- tool_feed_window(p_code [, p_brand]): the catalog's feed and depth-of-cut window for the tool from
-- insert_feed_ranges: per insert (Sandvik, ISCAR) or per chipbreaker (Seco: negative / positive
-- shape; Kennametal: when the chipbreaker names one geometry). start_printed = false means the start is
-- the middle of the range, not a printed value.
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
        select m.brand, m.scheme, m.code, m.inferred, m.method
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

create or replace function public.tool_feed_window(p_code text, p_brand text default null)
returns table (brand text, code text, basis text, fn_min_mm_rev numeric, fn_max_mm_rev numeric,
               fn_start_mm_rev numeric, ap_min_mm numeric, ap_max_mm numeric, ap_start_mm numeric,
               start_printed boolean, feed_min_in numeric, feed_max_in numeric, feed_start_in numeric,
               ap_min_in numeric, ap_max_in numeric, ap_start_in numeric, start_note text, source text, page int)
language sql stable security definer set search_path = public, extensions as $$
    with t as (
        select tc.brand, tc.code, tc.norm,
               substring(upper(tc.code) from '^([A-Z]{4})[0-9 ]') as shape,
               substring(upper(tc.code) from '-?([A-Z][A-Z0-9]{0,4})$') as geo
        from public.tool_codes tc
        where tc.norm = regexp_replace(lower(coalesce(p_code, '')), '[^a-z0-9]+', '', 'g')
          and (p_brand is null or tc.brand = p_brand)
    ), byinsert as (
        select t.brand as tb, t.code as tcode, 'per insert'::text as basis, g.*
        from t join public.insert_feed_ranges g
          on g.brand = t.brand and g.insert_code <> ''
         and regexp_replace(lower(g.insert_code), '[^a-z0-9]+', '', 'g') = t.norm
    ), bygeo as (
        select t.brand as tb, t.code as tcode, 'per chipbreaker -' || g.geometry as basis, g.*
        from t join public.insert_feed_ranges g
          on g.brand = t.brand and g.insert_code = '' and g.geometry = t.geo and t.shape is not null
         and (g.brand <> 'Seco Tools' or g.variant = case when substr(t.shape, 2, 1) = 'N' then 'negative' else 'positive' end)
        where not exists (select 1 from byinsert bi where bi.tb = t.brand and bi.tcode = t.code)
          and (select count(*) from public.insert_feed_ranges x
               where x.brand = t.brand and x.insert_code = '' and x.geometry = t.geo
                 and (x.brand <> 'Seco Tools'
                      or x.variant = case when substr(t.shape, 2, 1) = 'N' then 'negative' else 'positive' end)) = 1
    ), w as (select * from byinsert union all select * from bygeo)
    select w.tb, w.tcode, w.basis, w.fn_min_mm_rev, w.fn_max_mm_rev,
           coalesce(w.fn_start_mm_rev, round((w.fn_min_mm_rev + w.fn_max_mm_rev) / 2, 3)),
           w.ap_min_mm, w.ap_max_mm, coalesce(w.ap_start_mm, round((w.ap_min_mm + w.ap_max_mm) / 2, 2)),
           (w.fn_start_mm_rev is not null and w.ap_start_mm is not null),
           round(w.fn_min_mm_rev / 25.4, 4), round(w.fn_max_mm_rev / 25.4, 4),
           round(coalesce(w.fn_start_mm_rev, (w.fn_min_mm_rev + w.fn_max_mm_rev) / 2) / 25.4, 4),
           round(w.ap_min_mm / 25.4, 3), round(w.ap_max_mm / 25.4, 3),
           round(coalesce(w.ap_start_mm, (w.ap_min_mm + w.ap_max_mm) / 2) / 25.4, 3),
           w.start_note, w.source, w.page
    from w;
$$;

comment on function public.tool_speeds(text, text, text, int) is
    'A tool''s cutting data for one material (W.-Nr.), recommended grades first; code matched ignoring spaces, dashes and case.';
comment on function public.tool_feed_window(text, text) is
    'The catalog feed / depth-of-cut window for a tool: per insert, or per chipbreaker where the catalog prints one.';
revoke all on function public.tool_speeds(text, text, text, int) from public;
revoke all on function public.tool_feed_window(text, text) from public;
grant execute on function public.tool_speeds(text, text, text, int) to anon, authenticated;
grant execute on function public.tool_feed_window(text, text) to anon, authenticated;
