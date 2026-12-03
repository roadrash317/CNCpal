-- Aluminium-based metal matrix composites (Kennametal / WIDIA N7) have no standard number. They are keyed
-- "MMC-" + matrix / reinforcement / volume % (MMC-A359-SIC-20P); see add_materials.py.
alter table public.materials drop constraint if exists materials_wnr_check;
alter table public.materials add constraint materials_wnr_check check (
    wnr ~ '^[0-3]\.[0-9]{4}$'                -- W.-Nr., e.g. 1.7225
    or wnr ~ '^EN-GJ[A-Z]-[0-9A-Z-]+$'       -- EN cast iron designation, e.g. EN-GJS-1050-6
    or wnr ~ '^UNS [A-Z][0-9]{5}$'           -- UNS number, e.g. UNS R56410
    or wnr ~ '^NM-[A-Z0-9-]+$'               -- non-metal, e.g. NM-POM
    or wnr ~ '^MMC-[A-Z0-9-]+$');            -- metal matrix composite, e.g. MMC-A359-SIC-20P
comment on column public.materials.wnr is
    'W.-Nr. (1.7225); for materials without one, the EN cast iron designation (EN-GJS-800-10), "UNS " + UNS number, '
    '"NM-" + a plastic''s ISO 1043 abbreviation / short name (NM-POM, NM-CFRP), or "MMC-" + matrix / reinforcement '
    '(MMC-A359-SIC-20P)';
