-- Faster pages.
-- The material page, best picks and the speeds page ask for the same summaries again and again, and on the
-- hosted database the first ask after a quiet spell reads from disk (material_overview 3-5 s cold, ~1 s warm;
-- best_picks up to 6 s cold). page_cache keeps each answer once worked out, so later asks are one row read.
-- The cache is emptied whenever the summary is refreshed after a catalog load (refresh_cutting_speed_summary,
-- run by machinability.py), and an entry older than a day is worked out again, so it can't go stale for long.
-- Only real materials are cached (the key holds the W.-Nr., so junk input can't fill the table).
--
-- material_recommendations_all: the speeds page's rows in one call. The API returns at most 1000 rows per
-- call, so the page asked brand by brand and page by page (up to ~15 calls, each re-running the whole query);
-- a single jsonb value isn't subject to that limit.
create table public.page_cache (
    key         text primary key,
    result      jsonb not null,
    created_at  timestamptz not null default now()
);
alter table public.page_cache enable row level security;
revoke all on public.page_cache from anon, authenticated;

create function public.page_cache_get(p_key text, p_wnr text)
returns jsonb language sql stable security definer set search_path = public as $$
    select c.result from public.page_cache c
    where c.key = p_key and c.created_at > now() - interval '1 day'
      and exists (select 1 from public.materials m where m.wnr = p_wnr);
$$;
revoke all on function public.page_cache_get(text, text) from public, anon, authenticated;

-- stored only for a real material, a whole-number hardness step (or none) and a known operation
create function public.page_cache_put(p_key text, p_wnr text, p_result jsonb, p_hrc numeric default null, p_application text default null)
returns void language sql volatile security definer set search_path = public as $$
    insert into public.page_cache (key, result)
    select p_key, p_result
    where exists (select 1 from public.materials m where m.wnr = p_wnr)
      and (p_hrc is null or (p_hrc = round(p_hrc) and p_hrc between 20 and 70))
      and (p_application is null or p_application in ('GENERAL TURNING', 'MILLING', 'DRILLING', 'PARTING AND GROOVING',
                                                      'THREAD TURNING', 'REAMING', 'BORING', 'TAPPING'))
    on conflict (key) do update set result = excluded.result, created_at = now();
$$;
revoke all on function public.page_cache_put(text, text, jsonb, numeric, text) from public, anon, authenticated;

create function public.material_overview_c(p_wnr text, p_hrc numeric default null)
returns jsonb language plpgsql volatile security definer set search_path = public as $$
declare k text := 'material_overview|' || p_wnr || '|' || coalesce(p_hrc::text, ''); r jsonb;
begin
    r := public.page_cache_get(k, p_wnr);
    if r is not null then return r; end if;
    select coalesce(jsonb_agg(t), '[]'::jsonb) into r from public.material_overview(p_wnr, p_hrc) t;
    perform public.page_cache_put(k, p_wnr, r, p_hrc);
    return r;
end $$;

create function public.best_picks_c(p_wnr text, p_application text, p_hrc numeric default null)
returns jsonb language plpgsql volatile security definer set search_path = public as $$
declare k text := 'best_picks|' || p_wnr || '|' || coalesce(p_application, '') || '|' || coalesce(p_hrc::text, ''); r jsonb;
begin
    r := public.page_cache_get(k, p_wnr);
    if r is not null then return r; end if;
    select coalesce(jsonb_agg(t), '[]'::jsonb) into r from public.best_picks(p_wnr, p_application, p_hrc) t;
    perform public.page_cache_put(k, p_wnr, r, p_hrc, p_application);
    return r;
end $$;

create function public.brand_comparison_c(p_wnr text, p_hrc numeric default null)
returns jsonb language plpgsql volatile security definer set search_path = public as $$
declare k text := 'brand_comparison|' || p_wnr || '|' || coalesce(p_hrc::text, ''); r jsonb;
begin
    r := public.page_cache_get(k, p_wnr);
    if r is not null then return r; end if;
    select coalesce(jsonb_agg(t), '[]'::jsonb) into r from public.brand_comparison(p_wnr, p_hrc) t;
    perform public.page_cache_put(k, p_wnr, r, p_hrc);
    return r;
end $$;

create function public.material_recommendations_all(
    p_wnr text, p_application text default null, p_diameter_mm numeric default null,
    p_brand text default null, p_include_inferred boolean default true, p_hrc numeric default null)
returns jsonb language sql stable security definer set search_path = public as $$
    select coalesce(jsonb_agg(t), '[]'::jsonb)
    from public.material_recommendations(p_wnr, p_application, p_diameter_mm, p_brand, p_include_inferred, 50000, p_hrc) t;
$$;

grant execute on function public.material_overview_c(text, numeric) to anon, authenticated;
grant execute on function public.best_picks_c(text, text, numeric) to anon, authenticated;
grant execute on function public.brand_comparison_c(text, numeric) to anon, authenticated;
grant execute on function public.material_recommendations_all(text, text, numeric, text, boolean, numeric) to anon, authenticated;

-- a catalog load refreshes the summary: empty the cache with it
create or replace function public.refresh_cutting_speed_summary()
returns void language sql security definer set search_path = public as $$
    refresh materialized view public.cutting_speed_summary;
    truncate public.page_cache;
$$;
revoke all on function public.refresh_cutting_speed_summary() from public, anon, authenticated;
grant execute on function public.refresh_cutting_speed_summary() to service_role;

notify pgrst, 'reload schema';
