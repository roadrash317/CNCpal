-- Material search that ranks best matches.
--
-- material_names: every name a material is known by (W.-Nr., AISI/SAE, EN/DIN, UNS, JIS, BS, AFNOR ...,
-- and common trade names such as Inconel 718 or 17-4 PH), validated per standard and normalised to
-- lower-case letters and digits (material_names.py fills it). material_display: the cleanest name per
-- standard for showing a result (some merged materials columns hold mis-split cross-reference cells).
--
-- search_materials(q) scores each material by its best-matching name:
--   100  the whole query is one of its names (4140, 42CrMo4, 1.7225, Inconel 718)
--    90  the query is a whole word of a name (718 -> Inconel 718)
--   60-80 a name starts with the query (shorter names first: 316 -> 316, 316L, 316Ti)
--    55  a name contains the query
--    50  every word of the query is in its names (304 stainless, ss 316l)
--  <=40  a close spelling (trigram similarity: inconal 718, 42crmo)
-- plus 8 for a common trade name (the usual material for that name: 316L -> 1.4404), 5 for W.-Nr.,
-- AISI, EN, UNS and JIS, and up to 6 for the number of brands with
-- cutting data, so the common material wins a tie. Prefixes such as AISI, SAE, SS, SUS, W.-Nr. are ignored.
create extension if not exists pg_trgm with schema extensions;

create table if not exists public.material_names (
    wnr     text not null references public.materials (wnr) on delete cascade,
    name    text not null,
    norm    text not null,
    kind    text not null,         -- wnr, aisi, en, uns, jis, bs, afnor, ..., trade name
    source  text not null default '',
    primary key (wnr, norm, kind)
);
create index if not exists material_names_norm_trgm on public.material_names using gin (norm extensions.gin_trgm_ops);
create index if not exists material_names_norm on public.material_names (norm);
alter table public.material_names enable row level security;

create table if not exists public.material_display (
    wnr   text primary key references public.materials (wnr) on delete cascade,
    aisi  text,
    en    text,
    uns   text,
    jis   text
);
alter table public.material_display enable row level security;

drop function if exists public.search_materials(text, int);
create function public.search_materials(q text, max_results int default 20)
returns table (wnr text, din_en text, aisi_sae text, uns text, jis text, family text,
               machinability_pct numeric, n_brands int, match_rank int,
               matched_name text, matched_kind text, score numeric, trade_name text)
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
            order by length(t.name) desc limit 1)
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
