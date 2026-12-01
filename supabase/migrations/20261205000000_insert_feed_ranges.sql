-- Feed and depth-of-cut ranges for each insert or insert geometry (chipbreaker), as the catalogs print them.
--
--   Kennametal: one row per geometry ("Chip Control Geometries" pages), insert_code = ''.
--               Ranges only; Kennametal advises the centre 60% of the feed range (start_note).
--   ISCAR:      one row per insert ("Recommended Machining Data" columns ap (mm), f (mm/rev)),
--               with the grades the insert is sold in.
--   fn_start / ap_start are filled only where a catalog prints a starting value.

create table if not exists public.insert_feed_ranges (
    brand            text not null,
    application      text not null,
    insert_style     text not null,               -- MG-FW, CNMG, ...
    geometry         text not null default '',    -- chipbreaker: FW, M3P, ...; '' = flat top
    variant          text not null default '',    -- e.g. 'single sided', 'O.D. turning'
    insert_code      text not null default '',    -- full designation where the catalog lists one insert
    description      text not null default '',
    operation        text not null default '',    -- e.g. 'finishing', 'heavy roughing'
    iso_groups       text[] not null default '{}',
    grades           text[] not null default '{}',
    fn_min_mm_rev    numeric not null check (fn_min_mm_rev > 0 and fn_min_mm_rev <= 5),
    fn_max_mm_rev    numeric not null check (fn_max_mm_rev > 0 and fn_max_mm_rev <= 5),
    fn_start_mm_rev  numeric check (fn_start_mm_rev is null or fn_start_mm_rev > 0 and fn_start_mm_rev <= 5),
    ap_min_mm        numeric not null check (ap_min_mm > 0 and ap_min_mm <= 50),
    ap_max_mm        numeric not null check (ap_max_mm > 0 and ap_max_mm <= 50),
    ap_start_mm      numeric check (ap_start_mm is null or ap_start_mm > 0 and ap_start_mm <= 50),
    start_note       text not null default '',
    source           text not null,
    page             int,
    created_at       timestamptz not null default now(),
    primary key (brand, application, insert_style, variant, insert_code),
    check (fn_min_mm_rev <= fn_max_mm_rev),
    check (ap_min_mm <= ap_max_mm)
);
create index if not exists insert_feed_ranges_geometry_idx on public.insert_feed_ranges (brand, geometry);
alter table public.insert_feed_ranges enable row level security;

comment on table public.insert_feed_ranges is
    'Catalog feed (mm/rev) and depth-of-cut (mm) range per insert or insert geometry. fn_start/ap_start only where '
    'the catalog prints a starting value; otherwise the app shows the middle of the range and says so (start_printed = false).';

-- For the app: ranges for a brand, searched by insert code, style or geometry.
create or replace function public.insert_ranges(p_brand text default null, p_query text default null,
                                                max_rows int default 500)
returns table (brand text, application text, insert_style text, geometry text, variant text, insert_code text,
               description text, operation text, iso_groups text[], grades text[],
               fn_min_mm_rev numeric, fn_max_mm_rev numeric, fn_start_mm_rev numeric,
               ap_min_mm numeric, ap_max_mm numeric, ap_start_mm numeric, start_printed boolean,
               feed_min_in numeric, feed_max_in numeric, feed_start_in numeric,
               ap_min_in numeric, ap_max_in numeric, ap_start_in numeric,
               start_note text, source text, page int)
language sql stable security definer set search_path = public as $$
    with r as (
        select g.*,
               coalesce(g.fn_start_mm_rev, round((g.fn_min_mm_rev + g.fn_max_mm_rev) / 2, 3)) as fs,
               coalesce(g.ap_start_mm, round((g.ap_min_mm + g.ap_max_mm) / 2, 2)) as aps
        from public.insert_feed_ranges g
        where (p_brand is null or g.brand = p_brand)
          and (p_query is null
               or replace(g.insert_code, ' ', '') ilike '%' || replace(p_query, ' ', '') || '%'
               or g.insert_style ilike p_query || '%'
               or g.geometry = upper(p_query)))
    select r.brand, r.application, r.insert_style, r.geometry, r.variant, r.insert_code,
           r.description, r.operation, r.iso_groups, r.grades,
           r.fn_min_mm_rev, r.fn_max_mm_rev, r.fs, r.ap_min_mm, r.ap_max_mm, r.aps,
           (r.fn_start_mm_rev is not null and r.ap_start_mm is not null),
           round(r.fn_min_mm_rev / 25.4, 4), round(r.fn_max_mm_rev / 25.4, 4), round(r.fs / 25.4, 4),
           round(r.ap_min_mm / 25.4, 3), round(r.ap_max_mm / 25.4, 3), round(r.aps / 25.4, 3),
           r.start_note, r.source, r.page
    from r
    order by r.brand, r.insert_style, r.geometry, r.insert_code
    limit greatest(1, least(max_rows, 5000));
$$;
revoke all on function public.insert_ranges(text, text, int) from public;
grant execute on function public.insert_ranges(text, text, int) to anon, authenticated;
