-- The website calls the API with the publishable key, which runs as the anon role, and Supabase gives anon a
-- 3 s statement timeout. With the larger tables (Walter added ~74k rows) material_overview takes 1-4 s and the
-- speeds page's material_recommendations 5-10 s, so pages failed with "canceling statement due to statement
-- timeout". Give anon 30 s, still short enough that a runaway request is cut off; PostgREST applies role
-- settings per request once it reloads its config.
alter role anon set statement_timeout = '30s';
notify pgrst, 'reload config';
