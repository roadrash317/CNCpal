-- Tool and insert code search, and one search across materials and tools.
--
-- tool_codes: one row per brand and code in the inserts table (tool_codes.py fills it), with norm =
-- lower-case letters and digits, so "CNMG120408PM", "cnmg 120408-pm" and "CNMG 12 04 08-PM" all match.
--
-- search_tools(q) scores each code like search_materials scores names:
--   110  the code itself (ignoring spaces, dashes, dots and case)
--   70-90 a code that starts with the query (shorter codes first: SD205A -> the SD205A drills)
--    55  a code that contains the query
--  <=40  a close spelling (trigram similarity), for queries of 5+ characters
-- search_all(q) returns both, materials and tools, in one list ordered by score, with kind =
-- 'material' or 'tool' and one label / detail pair for showing either.
create table if not exists public.tool_codes (
    brand           text not null,
    code            text not null,
    norm            text not null,
    applications    text[] not null default '{}',
    product_family  text not null default '',
    grades          text[] not null default '{}',
    dc_min_mm       numeric,
    dc_max_mm       numeric,
    primary key (brand, norm)
);
create index if not exists tool_codes_norm_trgm on public.tool_codes using gin (norm extensions.gin_trgm_ops);
create index if not exists tool_codes_norm on public.tool_codes (norm text_pattern_ops);
alter table public.tool_codes enable row level security;

create or replace function public.search_tools(q text, max_results int default 20)
returns table (brand text, code text, applications text[], product_family text, grades text[],
               dc_min_mm numeric, dc_max_mm numeric, match_rank int, score numeric)
language sql stable security definer set search_path = public, extensions as $$
    with qq as (select regexp_replace(lower(coalesce(q, '')), '[^a-z0-9]+', '', 'g') as v),
    hit as (
        select t.*,
               case when t.norm = qq.v then 110
                    when t.norm like qq.v || '%' then 90 - least(length(t.norm) - length(qq.v), 20)
                    when t.norm like '%' || qq.v || '%' then 55
                    else round((40 * similarity(t.norm, qq.v))::numeric, 1) end as s
        from public.tool_codes t, qq
        where length(qq.v) >= 3
          and (t.norm like '%' || qq.v || '%' or (length(qq.v) >= 5 and t.norm % qq.v))
    )
    select h.brand, h.code, h.applications, h.product_family, h.grades, h.dc_min_mm, h.dc_max_mm,
           case when h.s >= 110 then 0 when h.s >= 70 then 1 when h.s >= 55 then 2 else 3 end, h.s
    from hit h
    where h.s >= 14
    order by h.s desc, length(h.norm), h.brand, h.code
    limit greatest(1, least(max_results, 100));
$$;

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

comment on function public.search_tools(text, int) is
    'Tool / insert codes ranked by match (exact code ignoring spaces and dashes, prefix, contains, close spelling).';
comment on function public.search_all(text, int) is
    'Materials and tools in one ranked list: kind material | tool, id = W.-Nr. or brand|code.';
revoke all on function public.search_tools(text, int) from public;
revoke all on function public.search_all(text, int) from public;
grant execute on function public.search_tools(text, int) to anon, authenticated;
grant execute on function public.search_all(text, int) to anon, authenticated;
