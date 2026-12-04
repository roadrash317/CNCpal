-- EN cast iron designations with a two-letter symbol: malleable iron EN-GJMB- (blackheart) and EN-GJMW- (whiteheart),
-- e.g. EN-GJMB-300-6 (add_materials.py).
alter table public.materials drop constraint if exists materials_wnr_check;
alter table public.materials add constraint materials_wnr_check check (
    wnr ~ '^[0-3]\.[0-9]{4}$'                -- W.-Nr., e.g. 1.7225
    or wnr ~ '^EN-GJ[A-Z]{1,2}-[0-9A-Z-]+$'  -- EN cast iron designation, e.g. EN-GJS-1050-6, EN-GJMB-300-6
    or wnr ~ '^UNS [A-Z][0-9]{5}$'           -- UNS number, e.g. UNS R56410
    or wnr ~ '^NM-[A-Z0-9-]+$'               -- non-metal, e.g. NM-POM
    or wnr ~ '^MMC-[A-Z0-9-]+$');            -- metal matrix composite, e.g. MMC-A359-SIC-20P
