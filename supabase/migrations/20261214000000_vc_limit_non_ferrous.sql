-- Allow cutting speeds up to 5000 m/min for ISO N (aluminium, copper, non-metallics); other materials
-- stay limited to 3500 m/min. High-speed aluminium milling is printed up to 15000 SFM (4572 m/min:
-- Ingersoll IN15K, Gold-Rush catalog p. 361), which the old limit rejected.
-- Mirrored by cncpal_common.check_cutting_row (MAX_VC_M_MIN / MAX_VC_N_M_MIN).
alter table public.cutting_data drop constraint if exists cutting_data_vc_at_fn_min_m_min_check;
alter table public.cutting_data drop constraint if exists cutting_data_vc_at_fn_mid_m_min_check;
alter table public.cutting_data drop constraint if exists cutting_data_vc_at_fn_max_m_min_check;
alter table public.cutting_data
    add constraint cutting_data_vc_at_fn_min_m_min_check check (vc_at_fn_min_m_min is null or vc_at_fn_min_m_min > 0
        and vc_at_fn_min_m_min <= case when iso_group = 'N' then 5000 else 3500 end),
    add constraint cutting_data_vc_at_fn_mid_m_min_check check (vc_at_fn_mid_m_min is null or vc_at_fn_mid_m_min > 0
        and vc_at_fn_mid_m_min <= case when iso_group = 'N' then 5000 else 3500 end),
    add constraint cutting_data_vc_at_fn_max_m_min_check check (vc_at_fn_max_m_min is null or vc_at_fn_max_m_min > 0
        and vc_at_fn_max_m_min <= case when iso_group = 'N' then 5000 else 3500 end);
