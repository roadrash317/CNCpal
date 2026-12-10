-- Notes sent from the site's "Suggest a change" button: the note plus where it was written (page number,
-- address, settings), so a change request needs no screenshot. The site (anon key) can only add notes; it
-- can't read, change or delete them. Read them with the service key.
create table public.feedback (
    id          bigint generated always as identity primary key,
    created_at  timestamptz not null default now(),
    page        int,
    url         text not null default '' check (length(url) <= 2000),
    note        text not null check (length(btrim(note)) between 1 and 4000),
    context     jsonb not null default '{}'::jsonb check (length(context::text) <= 8000),
    status      text not null default 'new' check (status in ('new', 'done', 'wontfix'))
);
alter table public.feedback enable row level security;
revoke all on public.feedback from anon, authenticated;
grant insert (page, url, note, context) on public.feedback to anon, authenticated;
create policy feedback_add on public.feedback for insert to anon, authenticated with check (status = 'new');
