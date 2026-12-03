-- Hardened condition: speeds for a steel or cast iron hardened to a given HRC.
--
-- Brands print hardened material in separate groups, chosen by hardness rather than by alloy:
--   Sandvik H1.1 / H1.2 / H1.3 / H1.4.Z.HA (hardness level 50 / 55 / 60 HRC, extra hard),
--   Kennametal and WIDIA H1-H4 (44-48, 48-55, 56-60, > 60 HRC),
--   ISCAR / Ingersoll / WIDIA VDI 3323 groups 38 (hardened steel, 55 HRC), 39 (60 HRC), 41 (hardened cast iron),
--   Ingersoll's milling classes (hardened steel < 50, 48-54, 54-63, > 63 HRC),
-- except Seco, whose groups are by kind of steel, each with a hardness range (Seco turning catalog, SMG
-- table): H3 case-hardened 58-62, H5 quenched and tempered 38-56, H7 bearing steels 56-64, H8 tool steels
-- and HSS 38-64, H11 martensitic stainless 38-50, H12 maraging / PH stainless (by Rm), H21 manganese steels,
-- H31 white cast irons.
-- hardness_groups stores those groups. material_links(wnr, hrc) gives the codes every reader uses:
--   hrc null (as supplied): the material's own codes, without a brand's hardened groups when that brand also
--     lists the material in a soft group (Seco lists 42CrMo4 in P5 and in H5: its H5 rows, at 50 HRC, were
--     mixed into 4140's soft speeds). Materials a brand lists only as hardened (white irons) keep them.
--   hrc given (steels and cast irons only): each brand's group for that hardness; for Seco, the H group the
--     material is listed in when the hardness is in its range, else the group for its kind of steel
--     (H5 / H7 by hardness for carbon and low-alloy steels, H8 tool steels, H11 martensitic stainless),
--     stored as an estimate.
-- material_overview, material_rows, best_picks, best_inserts_for_code, material_recommendations and
-- tool_speeds take p_hrc (default null: as before, apart from the soft-condition fix above).
-- material_recommendations now reads the material's codes one by one (as material_overview) instead of the
-- material_cutting_data view; the view is unchanged.

create table public.hardness_groups (
    brand    text not null,
    scheme   text not null,
    code     text not null,
    kind     text not null check (kind in ('any', 'steel', 'cast iron', 'chilled iron', 'seco type', 'legacy')),
    hrc_min  numeric,            -- [hrc_min, hrc_max): the hardness the group is used for
    hrc_max  numeric,
    note     text not null default '',
    primary key (brand, scheme, code)
);
alter table public.hardness_groups enable row level security;
comment on table public.hardness_groups is
    'Brands'' hardened material groups with the hardness each is used for (see migration 20261219000000). '
    'kind: any / steel / cast iron = chosen by hardness for those materials; chilled iron = chilled / white cast '
    'iron; seco type = Seco''s groups by kind of steel; legacy = Seco''s old SMG 7 (not chosen, only kept out of '
    'soft results).';

insert into public.hardness_groups (brand, scheme, code, kind, hrc_min, hrc_max, note) values
  ('Sandvik Coromant', 'MC', 'H1.1.Z.HA', 'steel', 40, 52.5, 'Steel, hardness level 50 HRC'),
  ('Sandvik Coromant', 'MC', 'H1.2.Z.HA', 'steel', 52.5, 57.5, 'Steel, hardness level 55 HRC'),
  ('Sandvik Coromant', 'MC', 'H1.3.Z.HA', 'steel', 57.5, 62.5, 'Steel, hardness level 60 HRC'),
  ('Sandvik Coromant', 'MC', 'H1.4.Z.HA', 'steel', 62.5, 99, 'Extra hard steel'),
  ('Sandvik Coromant', 'MC', 'H2.0.C.UT', 'chilled iron', null, null, 'Chilled cast iron, 400 HB'),
  ('Kennametal', 'group', 'H1', 'any', 40, 48, 'Hardened materials 44-48 HRC'),
  ('Kennametal', 'group', 'H2', 'any', 48, 55.5, 'Hardened materials 48-55 HRC'),
  ('Kennametal', 'group', 'H3', 'any', 55.5, 60.5, 'Hardened materials 56-60 HRC'),
  ('Kennametal', 'group', 'H4', 'any', 60.5, 99, 'Hardened materials > 60 HRC'),
  ('Widia', 'group', 'H1', 'any', 40, 48, 'Hardened materials 44-48 HRC'),
  ('Widia', 'group', 'H2', 'any', 48, 55.5, 'Hardened materials 48-55 HRC'),
  ('Widia', 'group', 'H3', 'any', 55.5, 60.5, 'Hardened materials 56-60 HRC'),
  ('Widia', 'group', 'H4', 'any', 60.5, 99, 'Hardened materials > 60 HRC'),
  ('ISCAR', 'group', '38', 'steel', 40, 57.5, 'VDI 3323 38: hardened steel, 55 HRC'),
  ('ISCAR', 'group', '39', 'steel', 57.5, 99, 'VDI 3323 39: hardened steel, 60 HRC'),
  ('ISCAR', 'group', '40', 'chilled iron', null, null, 'VDI 3323 40: chilled cast iron, 400 HB'),
  ('ISCAR', 'group', '41', 'cast iron', 40, 99, 'VDI 3323 41: hardened cast iron, 55 HRC'),
  ('Ingersoll', 'group', '38', 'steel', 40, 57.5, 'VDI 3323 38: hardened steel, 55 HRC'),
  ('Ingersoll', 'group', '39', 'steel', 57.5, 99, 'VDI 3323 39: hardened steel, 60 HRC'),
  ('Ingersoll', 'group', '40', 'chilled iron', null, null, 'VDI 3323 40: chilled cast iron, 400 HB'),
  ('Ingersoll', 'group', '41', 'cast iron', 40, 99, 'VDI 3323 41: hardened cast iron, 55 HRC'),
  ('Widia', 'group', '38', 'steel', 40, 57.5, 'VDI 3323 38: hardened steel, 55 HRC'),
  ('Widia', 'group', '39', 'steel', 57.5, 99, 'VDI 3323 39: hardened steel, 60 HRC'),
  ('Widia', 'group', '40', 'chilled iron', null, null, 'VDI 3323 40: chilled cast iron, 400 HB'),
  ('Widia', 'group', '41', 'cast iron', 40, 99, 'VDI 3323 41: hardened cast iron, 55 HRC'),
  -- Ingersoll's milling classes come from two catalogs (< 50 / < 58 HRC; 48-54 / 54-63 / > 63 HRC): taken
  -- as consecutive bands within each catalog
  ('Ingersoll', 'group', 'Hardened steel < 50 HRC', 'steel', 40, 50, 'milling class'),
  ('Ingersoll', 'group', 'Hardened steel < 58 HRC', 'steel', 50, 58, 'milling class'),
  ('Ingersoll', 'group', 'Hardened steel 48-54 HRC', 'steel', 40, 54, 'milling class'),
  ('Ingersoll', 'group', 'Hardened steel 54-63 HRC', 'steel', 54, 63, 'milling class'),
  ('Ingersoll', 'group', 'Hardened steel > 63 HRC', 'steel', 63, 99, 'milling class'),
  ('Ingersoll', 'group', 'Hardened steel', 'steel', 40, 99, 'milling class'),
  ('Seco Tools', 'SMG', 'H3', 'seco type', 58, 62, 'Case-hardened steels 58-62 HRC (16MnCr5)'),
  ('Seco Tools', 'SMG', 'H5', 'seco type', 38, 56, 'Quenched and tempered steels 38-56 HRC (42CrMo4)'),
  ('Seco Tools', 'SMG', 'H7', 'seco type', 56, 64, 'Quenched and tempered / bearing steels 56-64 HRC (100Cr6)'),
  ('Seco Tools', 'SMG', 'H8', 'seco type', 38, 64, 'Tool steels, HSS 38-64 HRC (X40CrMoV5-1)'),
  ('Seco Tools', 'SMG', 'H11', 'seco type', 38, 50, 'Martensitic stainless steels 38-50 HRC (X20Cr13)'),
  ('Seco Tools', 'SMG', 'H12', 'seco type', null, null, 'Maraged and PH stainless steels, Rm 1200-1650'),
  ('Seco Tools', 'SMG', 'H21', 'seco type', 23, 64, 'Manganese steels (X120Mn12)'),
  ('Seco Tools', 'SMG', 'H31', 'seco type', 50, 64, 'White cast irons'),
  ('Seco Tools', 'group', 'SMG7', 'legacy', 42, 56, 'old SMG 7: hardened steels'),
  ('Seco Tools', 'group', 'SMG7a', 'legacy', 42, 56, 'old SMG 7a'),
  ('Seco Tools', 'group', 'SMG7b', 'legacy', 42, 56, 'old SMG 7b'),
  ('Seco Tools', 'group', 'SMG7c', 'legacy', 42, 56, 'old SMG 7c'),
  ('Seco Tools', 'group', 'SMG7d', 'legacy', 42, 56, 'old SMG 7d');

create or replace function public.material_links(p_wnr text, p_hrc numeric default null)
returns table (brand text, scheme text, code text, inferred boolean, method text, confidence text,
               accuracy numeric, narrower_codes text[], hardened boolean)
language sql stable security definer set search_path = public as $$
    with own as materialized (
        select c.brand, c.scheme, c.code, c.inferred, c.method, c.confidence, c.accuracy, c.narrower_codes,
               hg.kind is not null as hardened, hg.kind, hg.hrc_min, hg.hrc_max
        from public.material_codes c
        left join public.hardness_groups hg on hg.brand = c.brand and hg.scheme = c.scheme and hg.code = c.code
        where c.wnr = p_wnr),
    fam as (
        select m.family,
               case when m.family in ('unalloyed', 'free_cutting', 'low_alloy', 'high_alloy', 'cast_steel',
                                      'stainless_ferritic_martensitic') then 'steel'
                    when m.family in ('gray_iron', 'nodular_iron', 'malleable_iron', 'cgi_iron') then 'cast iron'
               end as k
        from public.materials m where m.wnr = p_wnr and p_hrc is not null),
    seco_own as (   -- the material's own Seco H group, when the hardness is in its range
        select o.code from own o, fam
        where fam.k = 'steel' and o.brand = 'Seco Tools' and o.scheme = 'SMG' and o.kind = 'seco type' and not o.inferred
          and (o.hrc_min is null or (p_hrc >= o.hrc_min and p_hrc <= o.hrc_max)))
    select o.brand, o.scheme, o.code, o.inferred, o.method, o.confidence, o.accuracy, o.narrower_codes, o.hardened
    from own o
    where p_hrc is null
      and (not o.hardened or not exists (select 1 from own x where x.brand = o.brand and not x.hardened))
    union all
    select hg.brand, hg.scheme, hg.code, false, 'hardness', '', null::numeric, '{}'::text[], true
    from public.hardness_groups hg, fam
    where fam.k is not null and (hg.kind = 'any' or hg.kind = fam.k)
      and p_hrc >= hg.hrc_min and p_hrc < hg.hrc_max
    union all
    select 'Seco Tools', 'SMG', s.code, false, 'catalog', '', null::numeric, '{}'::text[], true
    from seco_own s
    union all
    select 'Seco Tools', 'SMG', x.code, true, 'crosswalk', 'medium', null::numeric, '{}'::text[], true
    from fam, lateral (select case
            when fam.family in ('unalloyed', 'free_cutting', 'low_alloy', 'cast_steel')
                then case when p_hrc >= 56 then 'H7' else 'H5' end
            when fam.family = 'high_alloy' then 'H8'
            when fam.family = 'stainless_ferritic_martensitic' then 'H11' end as code) x
    where fam.k = 'steel' and x.code is not null and not exists (select 1 from seco_own);
$$;
revoke all on function public.material_links(text, numeric) from public, anon, authenticated;
comment on function public.material_links(text, numeric) is
    'The brand material codes a material''s speeds are read through: as supplied (p_hrc null) or hardened to '
    'p_hrc HRC (steels and cast irons). Internal helper for the speed functions.';

drop function if exists public.material_overview(text);
drop function if exists public.material_rows(text, text);
drop function if exists public.best_picks(text, text);
drop function if exists public.best_inserts_for_code(text, text);
drop function if exists public.material_recommendations(text, text, numeric, text, boolean, int);
drop function if exists public.tool_speeds(text, text, text, int);

create function public.material_overview(p_wnr text, p_hrc numeric default null)
returns table (brand text, application text, rows_n int, code_inferred boolean,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               best_grade text, best_grade_fit_pct numeric)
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
revoke all on function public.material_overview(text, numeric) from public;
grant execute on function public.material_overview(text, numeric) to anon, authenticated;

create function public.material_rows(p_wnr text, p_application text, p_hrc numeric default null)
returns table (brand text, scheme text, code text, code_inferred boolean, application text, grade text,
               iso_group text, feed_type text, vc numeric, fn_min numeric, fn_max numeric, first_choice boolean)
language sql stable security definer set search_path = public as $$
    with mc as materialized (
        select l.brand, l.scheme, l.code, l.inferred, l.narrower_codes, l.hardened
        from public.material_links(p_wnr, p_hrc) l
        where l.scheme in ('MC', 'CMC', 'group', 'SMG'))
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
revoke all on function public.material_rows(text, text, numeric) from public, anon, authenticated;

create function public.best_picks(p_wnr text, p_application text, p_hrc numeric default null)
returns table (brand text, pick_rank int, grade text, basis text, recommended_inserts int, first_choice boolean,
               grade_fit_pct numeric, code_inferred boolean, iso_group text, rows_n int, feed_type text,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               fn_low numeric, fn_high numeric, inserts_n int, chipbreakers jsonb)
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
revoke all on function public.best_picks(text, text, numeric) from public;
grant execute on function public.best_picks(text, text, numeric) to anon, authenticated;

create function public.best_inserts_for_code(p_wnr text, p_code text, p_hrc numeric default null)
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
    r as materialized (select * from public.material_rows(p_wnr, null, p_hrc)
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
revoke all on function public.best_inserts_for_code(text, text, numeric) from public;
grant execute on function public.best_inserts_for_code(text, text, numeric) to anon, authenticated;

create function public.tool_speeds(p_code text, p_wnr text, p_brand text default null,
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

revoke all on function public.tool_speeds(text, text, text, int, numeric) from public;
grant execute on function public.tool_speeds(text, text, text, int, numeric) to anon, authenticated;
comment on function public.tool_speeds(text, text, text, int, numeric) is
    'Speeds and feeds for one tool / insert code in one material (as supplied, or hardened to p_hrc HRC): '
    'recommended grades first, then by start speed.';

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
                        c.vc_at_fn_min_m_min, c.vc_at_fn_max_m_min) as vc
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
               and (c.dc_max_mm is null or p_diameter_mm <= c.dc_max_mm)))
    select d.brand, d.grade, d.grade_fit_pct, d.application, d.tool_family, d.operation,
           d.brand_material_code, d.brand_material, d.code_inferred, d.code_confidence,
           d.feed_type, d.dc_min_mm, d.dc_max_mm,
           d.vc_at_fn_min_m_min, d.vc_at_fn_mid_m_min, d.vc_at_fn_max_m_min,
           round(d.vc, 0), round(d.vc * 3.28084, 0),
           d.fn_min_mm_rev, d.fn_mid_mm_rev, d.fn_max_mm_rev,
           round(d.fn_min_mm_rev / 25.4, 4), round(d.fn_mid_mm_rev / 25.4, 4), round(d.fn_max_mm_rev / 25.4, 4),
           d.machinability_pct, d.modifiers, d.source, d.page
    from d
    order by d.code_inferred, d.brand, d.application, d.grade_fit_pct desc nulls last, d.vc desc nulls last,
             d.grade, d.tool_family, d.operation, d.brand_material_code, d.dc_min_mm nulls first, d.dc_max_mm nulls first,
             d.feed_type, d.fn_min_mm_rev, d.fn_mid_mm_rev, d.fn_max_mm_rev, d.vc_at_fn_min_m_min, d.vc_at_fn_max_m_min,
             d.source, d.page, d.modifiers::text
    limit greatest(1, least(max_rows, 50000));
$$;
revoke all on function public.material_recommendations(text, text, numeric, text, boolean, int, numeric) from public;
grant execute on function public.material_recommendations(text, text, numeric, text, boolean, int, numeric) to anon, authenticated;
