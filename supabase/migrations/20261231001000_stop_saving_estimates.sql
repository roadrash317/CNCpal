-- Stop saving the speeds page's estimated rows in page_cache.
-- They turned out far larger live than in testing (e.g. ~7 MB for one common steel's milling rows; ~320 MB
-- for the first 97 materials), which would outgrow the database's storage. The speeds page goes back to
-- working out estimates on each request; the small summaries (overview, brand comparison, best picks)
-- are still saved.
create or replace function public.material_recommendations_all(
    p_wnr text, p_application text default null, p_diameter_mm numeric default null,
    p_brand text default null, p_include_inferred boolean default true, p_hrc numeric default null)
returns jsonb language plpgsql volatile security definer set search_path = public as $$
declare r jsonb;
begin
    select coalesce(jsonb_agg(t), '[]'::jsonb) into r
    from public.material_recommendations(p_wnr, p_application, p_diameter_mm, p_brand, p_include_inferred, 50000, p_hrc) t;
    return r;
end $$;

drop function public.material_estimates_c(text, text, numeric);
delete from public.page_cache where key like 'estimates|%';

notify pgrst, 'reload schema';
