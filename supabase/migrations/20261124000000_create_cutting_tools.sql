-- Creates the cutting_tools table used by ingest.py. Applied by the Supabase GitHub integration.
create table if not exists public.cutting_tools (
    id                        bigint generated always as identity primary key,
    brand                     text   not null,
    catalog_number            text   not null,
    insert_shape              text,
    grade                     text,
    workpiece_material_group  text   not null,
    vc_m_min                  double precision,  -- cutting speed, m/min
    fn_mm_rev                 double precision,  -- feed per revolution, mm/rev
    ap_mm                     double precision,  -- depth of cut, mm
    modifiers                 jsonb  not null default '{}'::jsonb,
    created_at                timestamptz not null default now(),
    updated_at                timestamptz not null default now(),
    -- Matches the upsert in ingest.py: on_conflict="brand, catalog_number, workpiece_material_group"
    constraint cutting_tools_brand_catalog_material_key
        unique (brand, catalog_number, workpiece_material_group)
);

-- Keep updated_at current on upserts.
create or replace function public.set_updated_at()
returns trigger language plpgsql as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

drop trigger if exists cutting_tools_set_updated_at on public.cutting_tools;
create trigger cutting_tools_set_updated_at
    before update on public.cutting_tools
    for each row execute function public.set_updated_at();

-- Lock the table down; the ingest script uses the secret key, which bypasses RLS.
alter table public.cutting_tools enable row level security;
