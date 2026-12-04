-- Brand comparison on a material, with machinability estimates.
--
-- cutting_speed_summary: one line per brand material group (material_code, or Sandvik's CMC number on rows
--   printed without an MC code), application and grade: the spread of printed starting speeds and feeds.
--   It is a materialized view, refreshed by refresh_cutting_speed_summary() (machinability.py calls it after
--   recomputing the machinability tables; run it after loading cutting data too).
--
-- machinability_estimates(wnr, application, hrc): what each brand's grades would run at on this material,
--   estimated from the speeds the grade is printed at for the brand's other material groups:
--       estimated vc = printed vc x (material machinability % / group machinability %)
--   both percentages on the same C45 / 1045 = 100 scale (material_machinability, brand_code_machinability).
--   Groups of the material's own ISO class are used first; a related class only when the grade is printed for
--   none of them (P <- M, K; M <- P, S; K <- P; N <- K; S <- M; H <- P below 50 HRC). Within the class the
--   groups within 1.5x of the material's machinability are used, else the nearest one, and never one more than
--   4x away: past that the estimate is out of the realm of the printed data. Feeds are the source groups'
--   printed feeds, not scaled.
--
-- brand_comparison(wnr, hrc): per application and brand, a suggested grade (the catalog's own pick where the
--   brand lists the material, else the best-supported estimated grade) with its catalog values and its
--   machinability estimate side by side. Where the brand lists the material, its estimates are calibrated by the
--   median catalog / estimate ratio of its other grades on the material (same operation first), and an estimate
--   shown beside a catalog value is held within 30 m/min of it. On a sample of 300 materials the calibration
--   alone put 86 % of estimates within 30 m/min of the catalog (96 % below 100 m/min, 28 % above 600 m/min).

create materialized view public.cutting_speed_summary as
select c.brand, c.material_code, case when c.material_code = '' then c.cmc_no else '' end as cmc_no,
       c.application, c.grade,
       mode() within group (order by c.iso_group) as iso_group,
       mode() within group (order by c.tool_family) as tool_family,
       mode() within group (order by c.feed_type) as feed_type,
       count(*)::int as rows_n,
       bool_or(coalesce((c.modifiers ->> 'first_choice')::boolean, false)
               or coalesce(c.modifiers ->> 'choice', '') in ('first', 'first choice')) as first_choice,
       percentile_cont(0.1) within group (order by s.vc) as vc_p10,
       percentile_cont(0.5) within group (order by s.vc) as vc_p50,
       percentile_cont(0.9) within group (order by s.vc) as vc_p90,
       percentile_cont(0.5) within group (order by coalesce(c.fn_min_mm_rev, c.fn_mid_mm_rev, c.fn_max_mm_rev)) as fn_lo,
       percentile_cont(0.5) within group (order by coalesce(c.fn_max_mm_rev, c.fn_mid_mm_rev, c.fn_min_mm_rev)) as fn_hi
from public.cutting_data c
cross join lateral (select coalesce(c.vc_at_fn_mid_m_min, (c.vc_at_fn_min_m_min + c.vc_at_fn_max_m_min) / 2,
                                    c.vc_at_fn_min_m_min, c.vc_at_fn_max_m_min) as vc) s
where c.grade <> '' and s.vc is not null and (c.material_code <> '' or c.cmc_no <> '')
group by c.brand, c.material_code, case when c.material_code = '' then c.cmc_no else '' end, c.application, c.grade;

create index cutting_speed_summary_code_idx on public.cutting_speed_summary (brand, material_code, cmc_no, application);
create unique index cutting_speed_summary_key on public.cutting_speed_summary (brand, material_code, cmc_no, application, grade);
revoke all on public.cutting_speed_summary from public, anon, authenticated;

create or replace function public.refresh_cutting_speed_summary()
returns void language sql security definer set search_path = public as $$
    refresh materialized view public.cutting_speed_summary;
$$;
revoke all on function public.refresh_cutting_speed_summary() from public, anon, authenticated;
grant execute on function public.refresh_cutting_speed_summary() to service_role;

-- The ISO class a material is cut as: H when hardened, else from its family.
create or replace function public.material_iso_class(p_wnr text, p_hrc numeric default null)
returns text language sql stable security definer set search_path = public as $$
    select case when p_hrc is not null then 'H' else
           case m.family
               when 'unalloyed' then 'P' when 'free_cutting' then 'P' when 'low_alloy' then 'P'
               when 'high_alloy' then 'P' when 'cast_steel' then 'P' when 'stainless_ferritic_martensitic' then 'P'
               when 'stainless_austenitic' then 'M' when 'stainless_duplex' then 'M'
               when 'gray_iron' then 'K' when 'nodular_iron' then 'K' when 'malleable_iron' then 'K'
               when 'cgi_iron' then 'K' when 'white_iron' then 'K'
               when 'nickel_base' then 'S' when 'cobalt_base' then 'S' when 'iron_base_heat_resistant' then 'S'
               when 'titanium' then 'S'
               when 'aluminium' then 'N' when 'aluminium_mmc' then 'N' when 'copper' then 'N' when 'tin' then 'N'
               when 'thermoplastic' then 'N' when 'thermoset' then 'N' when 'carbon_composite' then 'N'
               when 'fibre_composite' then 'N' when 'tp_carbon_composite' then 'N' when 'tp_glass_composite' then 'N'
               when 'graphite' then 'N' when 'hard_rubber' then 'N'
           end end
    from public.materials m where m.wnr = p_wnr;
$$;
revoke all on function public.material_iso_class(text, numeric) from public, anon, authenticated;

create or replace function public.machinability_estimates(p_wnr text, p_application text default null,
                                                          p_hrc numeric default null)
returns table (application text, brand text, grade text, tool_family text, same_class boolean,
               source_iso text, source_codes text[], source_rows int, feed_type text,
               vc_low_m_min numeric, vc_median_m_min numeric, vc_high_m_min numeric,
               fn_low numeric, fn_high numeric, material_pct numeric, grade_fit_pct numeric)
language sql stable security definer set search_path = public as $$
    with tgt as (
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
        join public.brand_code_machinability b
          on b.brand = s.brand
         and ((b.scheme <> 'CMC' and s.material_code = b.code) or (b.scheme = 'CMC' and s.material_code = '' and s.cmc_no = b.code))
        -- scaled against the material's own groups at the brand, else the brand's rating of the material, else
        -- the cross-brand median; the material's own groups are its catalog values and are not estimated from
        left join own_pct op on op.brand = s.brand
        cross join lateral (
            select coalesce(op.pct, (tgt.brand_pct -> s.brand ->> 'pct')::numeric, tgt.pct) as pct) r
        where not exists (select 1 from public.material_links(p_wnr, p_hrc) l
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
revoke all on function public.machinability_estimates(text, text, numeric) from public;
grant execute on function public.machinability_estimates(text, text, numeric) to anon, authenticated;
comment on function public.machinability_estimates(text, text, numeric) is
    'Estimated speeds for a material from each grade''s printed speeds on the brand''s other groups, scaled by '
    'machinability % (C45 / 1045 = 100). Not catalog values: label them "Estimated as calculated by CNCpal''s '
    'material machinability coefficient and not in the catalog."';

create or replace function public.brand_comparison(p_wnr text, p_hrc numeric default null)
returns table (application text, brand text, grade text, tool_family text, basis text,
               catalog_listed boolean, code_inferred boolean, feed_type text,
               cat_vc_low numeric, cat_vc_median numeric, cat_vc_high numeric, cat_fn_low numeric, cat_fn_high numeric,
               est_vc_low numeric, est_vc_median numeric, est_vc_high numeric, est_fn_low numeric, est_fn_high numeric,
               est_same_class boolean, est_source_codes text[], est_source_rows int, material_pct numeric,
               est_calibration numeric, est_held boolean)
language sql stable security definer set search_path = public as $$
    with links as materialized (
        select l.brand, l.scheme, l.code, l.inferred
        from public.material_links(p_wnr, p_hrc) l
        where l.scheme in ('MC', 'CMC', 'group', 'SMG')),
    cat_rows as (
        select s.application, s.brand, s.grade, s.tool_family, s.feed_type, s.rows_n, s.first_choice,
               s.vc_p10, s.vc_p50, s.vc_p90, s.fn_lo, s.fn_hi, l.inferred, gf.fit_pct
        from links l
        join public.cutting_speed_summary s
          on s.brand = l.brand
         and ((l.scheme <> 'CMC' and s.material_code = l.code) or (l.scheme = 'CMC' and s.material_code = '' and s.cmc_no = l.code))
        left join public.grade_fit gf
          on gf.brand = l.brand and gf.scheme = l.scheme and gf.code = l.code
         and gf.application = s.application and gf.grade = s.grade),
    cat as materialized (
        select c.application, c.brand, c.grade,
               mode() within group (order by c.tool_family) as tool_family,
               mode() within group (order by c.feed_type) as feed_type,
               bool_and(c.inferred) as inferred, bool_or(c.first_choice) as first_choice, max(c.fit_pct) as fit,
               sum(c.rows_n) as rows_n,
               min(c.vc_p10) as lo, percentile_cont(0.5) within group (order by c.vc_p50) as med, max(c.vc_p90) as hi,
               percentile_cont(0.5) within group (order by c.fn_lo) as fn_lo,
               percentile_cont(0.5) within group (order by c.fn_hi) as fn_hi
        from cat_rows c group by c.application, c.brand, c.grade),
    cat_pick as (
        select distinct on (c.application, c.brand) c.*
        from cat c
        order by c.application, c.brand, c.inferred, c.first_choice desc, c.fit desc nulls last, c.med desc, c.rows_n desc, c.grade),
    est as materialized (select * from public.machinability_estimates(p_wnr, null, p_hrc)),
    est_pick as (
        select distinct on (e.application, e.brand) e.*
        from est e
        order by e.application, e.brand, e.same_class desc, e.grade_fit_pct desc nulls last, e.source_rows desc,
                 e.vc_median_m_min desc, e.grade),
    -- calibration: how far the brand's catalog speeds on this material sit from the estimates for the same grades
    calib as materialized (
        select c.application, c.brand, c.grade, c.med / e.vc_median_m_min as ratio
        from cat c join est e on e.application = c.application and e.brand = c.brand and e.grade = c.grade
        where e.vc_median_m_min > 0 and c.med > 0),
    pairs as (
        select cp.application, cp.brand from cat_pick cp
        union select ep.application, ep.brand from est_pick ep),
    joined as (
        select p.application, p.brand, cp, ep, e,
               cp.grade is not null as listed,
               case when cp.grade is null then ep.vc_low_m_min else e.vc_low_m_min end as raw_lo,
               case when cp.grade is null then ep.vc_median_m_min else e.vc_median_m_min end as raw_med,
               case when cp.grade is null then ep.vc_high_m_min else e.vc_high_m_min end as raw_hi,
               coalesce(cp.grade, ep.grade) as shown_grade
        from pairs p
        left join cat_pick cp on cp.application = p.application and cp.brand = p.brand
        left join est_pick ep on ep.application = p.application and ep.brand = p.brand
        left join est e on e.application = p.application and e.brand = p.brand and e.grade = cp.grade),
    -- k from the brand's other grades in this operation, else in any operation (never from the grade shown, so
    -- the estimate stays independent of its own catalog value); 1 where the brand doesn't list the material
    scaled as (
        select j.*, k.k,
               j.raw_med * k.k as med_k,
               case when j.listed and j.raw_med is not null
                    then least(greatest(j.raw_med * k.k, (j.cp).med::numeric - 30), (j.cp).med::numeric + 30) end as med_held
        from joined j
        cross join lateral (
            select greatest(0.25, least(4, coalesce(
                (select percentile_cont(0.5) within group (order by c.ratio) from calib c
                  where c.brand = j.brand and c.application = j.application and c.grade <> j.shown_grade),
                (select percentile_cont(0.5) within group (order by c.ratio) from calib c
                  where c.brand = j.brand and not (c.application = j.application and c.grade = j.shown_grade)),
                1)))::numeric as k) k)
    select s.application, s.brand, s.shown_grade,
           coalesce(nullif((s.cp).tool_family, ''), (s.e).tool_family, (s.ep).tool_family),
           case when (s.cp).grade is null then 'machinability estimate'
                when (s.cp).first_choice then 'catalog first choice'
                when (s.cp).fit is not null then 'best grade fit' else 'fastest catalog grade' end,
           s.listed, coalesce((s.cp).inferred, false), coalesce((s.cp).feed_type, (s.ep).feed_type),
           round((s.cp).lo::numeric, 0), round((s.cp).med::numeric, 0), round((s.cp).hi::numeric, 0),
           round((s.cp).fn_lo::numeric, 3), round((s.cp).fn_hi::numeric, 3),
           -- a value beside a catalog value is held within 30 m/min of it; the range moves with it
           round((s.raw_lo * s.k * coalesce(s.med_held / nullif(s.med_k, 0), 1))::numeric, 0),
           round(coalesce(s.med_held, s.med_k)::numeric, 0),
           round((s.raw_hi * s.k * coalesce(s.med_held / nullif(s.med_k, 0), 1))::numeric, 0),
           case when s.listed then (s.e).fn_low else (s.ep).fn_low end,
           case when s.listed then (s.e).fn_high else (s.ep).fn_high end,
           case when s.listed then (s.e).same_class else (s.ep).same_class end,
           case when s.listed then (s.e).source_codes else (s.ep).source_codes end,
           case when s.listed then (s.e).source_rows else (s.ep).source_rows end,
           coalesce((s.e).material_pct, (s.ep).material_pct),
           case when s.raw_med is not null then round(s.k, 2) end,
           coalesce(abs(s.med_held - s.med_k) > 0.5, false)
    from scaled s
    order by s.application, s.brand;
$$;
revoke all on function public.brand_comparison(text, numeric) from public;
grant execute on function public.brand_comparison(text, numeric) to anon, authenticated;
comment on function public.brand_comparison(text, numeric) is
    'Per application and brand: a suggested grade with its catalog speeds (when the brand lists the material) and '
    'its machinability estimate (est_*), which is not a catalog value. Estimates are calibrated by est_calibration '
    '(median catalog / estimate over the brand''s other grades on this material) and, beside a catalog value, held '
    'within 30 m/min of it (est_held).';
