-- Machinability % for materials no brand lists by name (white irons, a few tool steels, tin babbitts):
-- machinability.py now rates them from the groups CNCpal placed them in (inferred material_codes) and
-- records how a value was reached in material_machinability.basis:
--   'catalog'          brands' own material lists (as before)
--   'inferred groups'  only groups CNCpal placed the material in
-- search_materials returns it as machinability_basis so the app can say so.

alter table public.material_machinability add column if not exists basis text not null default 'catalog';

drop function if exists public.search_materials(text, int) cascade;
create function public.search_materials(q text, max_results int default 20)
returns table (wnr text, din_en text, aisi_sae text, uns text, jis text, family text,
               machinability_pct numeric, n_brands int, match_rank int,
               matched_name text, matched_kind text, score numeric, trade_name text, machinability_basis text)
language sql stable security definer set search_path = public, extensions as $$
    with raw as (
        select regexp_replace(lower(coalesce(q, '')),
                              '^\s*(aisi|sae|astm|ss|sus|type|grade|gr|w\.?-?\s?nr\.?|werkstoff|din|en|uns|jis)\s*', '') as t
    ), qq as (
        select regexp_replace(t, '[^a-z0-9]+', '', 'g') as v,
               array(select x from unnest(regexp_split_to_array(t, '[^a-z0-9.]+')) x
                     where length(regexp_replace(x, '[^a-z0-9]', '', 'g')) >= 1) as toks
        from raw
    ), hit as (
        select n.wnr, n.name, n.kind,
               case when n.norm = qq.v then 100
                    when qq.v = any (regexp_split_to_array(lower(n.name), '[^a-z0-9]+')) then 90
                    when n.norm like qq.v || '%' then 80 - least(length(n.norm) - length(qq.v), 20)
                    when n.norm like '%' || qq.v || '%' then 55
                    else round((40 * similarity(n.norm, qq.v))::numeric, 1) end as s
        from public.material_names n, qq
        where length(qq.v) >= 2 and (n.norm like '%' || qq.v || '%' or n.norm % qq.v)
    ), words as (            -- every word of a multi-word query somewhere in the material's names
        select n.wnr, min(n.name) as name, 'words'::text as kind, 50::numeric as s
        from public.material_names n, qq, unnest(qq.toks) tok
        where cardinality(qq.toks) > 1
          and n.norm like '%' || regexp_replace(tok, '[^a-z0-9]', '', 'g') || '%'
        group by n.wnr, qq.toks
        having count(distinct tok) = cardinality(qq.toks)
    ), best as (
        select distinct on (h.wnr) h.wnr, h.name, h.kind,
               h.s + case when h.kind = 'trade name' then 8 when h.kind in ('wnr', 'aisi', 'en', 'uns', 'jis') then 5 else 0 end as s
        from (select * from hit union all select * from words) h
        order by h.wnr, h.s + case when h.kind = 'trade name' then 8 when h.kind in ('wnr', 'aisi', 'en', 'uns', 'jis') then 5 else 0 end desc
    )
    select m.wnr,
           case when d.wnr is null then m.din_en else d.en end,
           case when d.wnr is null then m.aisi_sae else d.aisi end,
           case when d.wnr is null then m.uns else d.uns end,
           case when d.wnr is null then m.jis else d.jis end,
           m.family, mm.pct, mm.n_brands,
           case when b.s >= 100 then 0 when b.s >= 60 then 1 when b.s >= 50 then 2 else 3 end,
           b.name, b.kind,
           b.s + least(coalesce(mm.n_brands, 0), 6),
           (select t.name from public.material_names t where t.wnr = m.wnr and t.kind = 'trade name'
            order by length(t.name) desc limit 1),
           mm.basis
    from best b
    join public.materials m on m.wnr = b.wnr
    left join public.material_display d on d.wnr = m.wnr
    left join public.material_machinability mm on mm.wnr = m.wnr and mm.condition = 'soft'
    where b.s >= 12
    order by b.s + least(coalesce(mm.n_brands, 0), 6) desc, m.wnr
    limit greatest(1, least(max_results, 100));
$$;

comment on function public.search_materials(text, int) is
    'Materials ranked by how well one of their names matches q (exact, whole word, prefix, contains, all words, close spelling); score and the name that matched are returned.';
revoke all on function public.search_materials(text, int) from public;
grant execute on function public.search_materials(text, int) to anon, authenticated;

-- search_all reads search_materials; recreated unchanged after the cascade
create or replace function public.search_all(q text, max_results int default 20)
returns table (kind text, id text, brand text, label text, detail text, matched_name text,
               match_rank int, score numeric)
language sql stable security definer set search_path = public, extensions as $$
    (select 'material', m.wnr, '',
            coalesce(nullif(m.aisi_sae, ''), nullif(m.trade_name, ''), nullif(m.din_en, ''), m.wnr),
            concat_ws(' · ', 'W.-Nr. ' || m.wnr, nullif(m.din_en, ''), nullif(m.uns, ''),
                      replace(m.family, '_', ' ')),
            m.matched_name, m.match_rank, m.score
     from public.search_materials(q, max_results) m)
    union all
    (select 'tool', t.brand || '|' || t.code, t.brand, t.code,
            concat_ws(' · ', t.brand, nullif(t.product_family, ''),
                      lower(array_to_string(t.applications, ', ')),
                      case when cardinality(t.grades) > 0 then array_to_string(t.grades[1:4], ', ')
                           || case when cardinality(t.grades) > 4 then ' …' else '' end end,
                      case when t.dc_min_mm is not null then 'Ø ' || round(t.dc_min_mm, 2) || ' mm' end),
            t.code, t.match_rank, t.score
     from public.search_tools(q, max_results) t)
    order by 8 desc, 1
    limit greatest(1, least(max_results, 100));
$$;
comment on function public.search_all(text, int) is
    'Materials and tools in one ranked list: kind material | tool, id = W.-Nr. or brand|code.';
revoke all on function public.search_all(text, int) from public;
grant execute on function public.search_all(text, int) to anon, authenticated;
