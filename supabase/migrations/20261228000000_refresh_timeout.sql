-- refresh_cutting_speed_summary() rebuilds a materialized view over all of cutting_data (238k rows). On the
-- hosted database that now takes longer than the API's default 8 s statement timeout, so machinability.py's
-- call was cancelled. A function's own SET statement_timeout doesn't extend the calling statement's timer, so
-- the service role (the only role allowed to call the refresh) gets a longer limit instead; PostgREST applies
-- role settings per request once it reloads its config.
alter role service_role set statement_timeout = '5min';
notify pgrst, 'reload config';

-- and bring the summary up to date now, with the rows loaded since the last refresh
refresh materialized view public.cutting_speed_summary;
