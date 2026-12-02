-- Material codes derived from another code scheme of the same brand (a crosswalk): e.g. Niagara
-- Cutter's tables use Seco's older numeric material groups SMG 1-22, which map_old_smg.py links to
-- materials through today's Seco SMG codes (P1, M2 ...). Stored as inferred rows with method
-- 'crosswalk' so the app can show them as estimates.
alter table public.material_codes drop constraint if exists material_codes_method_check;
alter table public.material_codes add constraint material_codes_method_check
    check (method in ('catalog', 'cross-brand', 'family', 'crosswalk'));
