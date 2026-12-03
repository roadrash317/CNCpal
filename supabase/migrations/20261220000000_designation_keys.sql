-- Materials without a Werkstoffnummer. Austempered ductile iron (EN 1564 ausferritic grades) and the beta
-- titanium alloys have none in the 0-3 range, though Sandvik prints rows for them (K5.1.C.NS, S4.3.Z.AG).
-- They are keyed by their standard designation instead: EN-GJS-800-10 (EN 1564) or "UNS R56410".
-- The app shows a W.-Nr. only for keys of the W.-Nr. form.
alter table public.materials drop constraint if exists materials_wnr_check;
alter table public.materials add constraint materials_wnr_check check (
    wnr ~ '^[0-3]\.[0-9]{4}$'                -- W.-Nr., e.g. 1.7225
    or wnr ~ '^EN-GJ[A-Z]-[0-9A-Z-]+$'       -- EN cast iron designation, e.g. EN-GJS-1050-6
    or wnr ~ '^UNS [A-Z][0-9]{5}$');         -- UNS number, e.g. UNS R56410
comment on column public.materials.wnr is
    'W.-Nr. (1.7225); for materials without one, the EN cast iron designation (EN-GJS-800-10) or "UNS " + UNS number';
