-- Raise the feed sanity limit from 3 to 5 mm/rev. Real catalog values reach 3.5 mm/rev
-- (Seco Precimaster reamers, z=10), which the old limit rejected. Cutting speeds stay limited to 3500 m/min.
alter table public.cutting_data drop constraint if exists cutting_data_fn_min_mm_rev_check;
alter table public.cutting_data drop constraint if exists cutting_data_fn_mid_mm_rev_check;
alter table public.cutting_data drop constraint if exists cutting_data_fn_max_mm_rev_check;
alter table public.cutting_data
    add constraint cutting_data_fn_min_mm_rev_check check (fn_min_mm_rev is null or fn_min_mm_rev > 0 and fn_min_mm_rev <= 5),
    add constraint cutting_data_fn_mid_mm_rev_check check (fn_mid_mm_rev is null or fn_mid_mm_rev > 0 and fn_mid_mm_rev <= 5),
    add constraint cutting_data_fn_max_mm_rev_check check (fn_max_mm_rev is null or fn_max_mm_rev > 0 and fn_max_mm_rev <= 5);
