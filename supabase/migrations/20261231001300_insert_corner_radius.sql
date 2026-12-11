-- Corner radius of every insert from its code, where the code states it.
--
-- inserts.corner_radius_mm came from each catalog's tables, and some loaders read the wrong column (insert
-- length or width, an inch value read as mm: XOEX120402 stored as 20.5 mm, WNMA080416 as 0.6) or left it
-- empty (Ingersoll's ANSI turning codes such as CNMG431). The code is the definition, so it now wins:
--   ISO 1832        CNMG120408, CNMG 12 04 08-PM, SPMW120408   last two digits, 1/10 mm (08 = 0.8 mm)
--   ANSI            CNMG431, CNMG 432-MF                         last digit, 1/64 in (1 = 0.4 mm, 2 = 0.8 mm,
--                                                                3 = 1.2 mm, 4 = 1.6 mm; 0.5 = 0.2 mm)
--   Kennametal      grooving / profiling ...C20R010              R + 1/100 mm (0.10 mm)
--   Walter Cut      GX24-3E400N04                                after N / R / L, 1/10 mm (0.4 mm)
--   Sandvik         CoroCut N123H2-0400-0004 (angle, then r in 1/10 mm); ...-RO full radius 1/10 mm; RO = half the width
--                   milling R390-11T308M-PM                      1/10 mm (0.8 mm)
-- Round inserts (R...) have no corner. A stored radius above 4 mm that no code confirms is a diameter or a
-- length, so it is cleared. A trigger applies the same rule to every row a loader writes.

create or replace function public.insert_corner_radius(p_brand text, p_code text)
returns numeric language sql immutable as $$
    with c as (select upper(coalesce(p_code, '')) as s)
    select round(case
        -- round inserts have no corner
        when s ~ '^R[A-Z]{3}' then null
        -- ISO 1832: CNMG120408, CNMG 12 04 08-PM, SPMW120408, TCMT16T308: radius in 1/10 mm (00 = sharp)
        when s ~ '^[A-Z]{4} ?[0-9]{2} ?[0-9T][0-9] ?[0-9]{2}(?![0-9])' then
             (regexp_match(s, '^[A-Z]{4} ?[0-9]{2} ?[0-9T][0-9] ?([0-9]{2})'))[1]::numeric / 10
        -- ANSI: CNMG431, CNMG 432-MF: radius in 1/64 in (0.5 = 1/128)
        when s ~ '^[A-QS-Z][A-Z]{3} ?[1-9](\.5)?[1-9T](\.5)?(0\.5|[1-8])(?![0-9.]|-[0-9])' then
             case (regexp_match(s, '^[A-Z]{4} ?[1-9](?:\.5)?[1-9T](?:\.5)?(0\.5|[1-8])'))[1]
                 when '0.5' then 0.2 when '1' then 0.4 when '2' then 0.8 when '3' then 1.2 when '4' then 1.6
                 when '5' then 2.0 when '6' then 2.4 when '8' then 3.2 end
        -- Kennametal grooving / profiling (A4, Top Notch): ...C20R010 = r 0.10 mm
        when p_brand = 'Kennametal' and s ~ '[0-9]R[0-9]{3}$' then (regexp_match(s, 'R([0-9]{3})$'))[1]::numeric / 100
        -- Walter Cut: GX24-3E400N04-UF4 = r 0.4 mm (N / R / L handed, then 1/10 mm)
        when p_brand = 'Walter' and s ~ '^GX[0-9]{2}-[0-9][A-Z][0-9]{3}[NRL][0-9]{2}' then
             (regexp_match(s, '^GX[0-9]{2}-[0-9][A-Z][0-9]{3}[NRL]([0-9]{2})'))[1]::numeric / 10
        -- Sandvik CoroCut: N123H2-0400-0004-GM, L123F2-0250-0501-CF = front angle 00 / 05 deg, r 0.4 / 0.1 mm
        when p_brand = 'Sandvik Coromant' and s ~ '^[NRL]?[0-9]{3}[A-Z][0-9]?-[0-9]{4}-[0-9]{4}' then
             (regexp_match(s, '^[NRL]?[0-9]{3}[A-Z][0-9]?-[0-9]{4}-[0-9]{2}([0-9]{2})'))[1]::numeric / 10
        -- Sandvik milling inserts: R390-11T308M-PM, 490R-08T308M-PM = r 0.8 mm (1/10 mm)
        -- (also printed with spaces: R390-11 T3 08E-PM)
        when p_brand = 'Sandvik Coromant' and replace(s, ' ', '') ~ '^[A-Z0-9.]{3,9}-[0-9]{2}[0-9T][0-9][0-9]{2}[A-Z]'
             and s !~ '^(CXS|R217)' then  -- CoroTurn XS bars and R217 cutters, not inserts
             (regexp_match(replace(s, ' ', ''), '^[A-Z0-9.]{3,9}-[0-9]{2}[0-9T][0-9]([0-9]{2})[A-Z]'))[1]::numeric / 10
        -- Sandvik full-radius grooving inserts: N123H2-0400-RO = r 2.0 mm (half the 4.00 mm width)
        when p_brand = 'Sandvik Coromant' and s ~ '^[NRL/G]*[0-9]{3}[A-Z][0-9]?-[0-9]{4}-R[OM]' then
             (regexp_match(s, '^[NRL/G]*[0-9]{3}[A-Z][0-9]?-([0-9]{4})-R[OM]'))[1]::numeric / 200
        -- Solid end mills. A flat (square) end mill has no corner radius: its corner is sharp or carries a small
        -- protection chamfer, and a radius on it is wear. So flat = 0, corner-radius = its radius, ball = half the diameter.
        -- Seco / Niagara / Jabro: ...-0.375-D3-R010.0-Z2 (inch: R in 1/1000 in), JS720160D3R300.3Z9 (metric: 16.0 mm,
        -- R in 1/100 mm); S = square, C = chamfer (both flat), B = ball
        when p_brand = 'Seco Tools' and s ~ '([0-9]*\.[0-9]{2,4}|[0-9]{3})-?[DEF][0-9]-?[SRBC][0-9]*\.[0-9]' then (
             select case m[2] when 'S' then 0 when 'C' then 0
                    when 'R' then case when m[1] ~ '\.' then m[3]::numeric * 0.0254 else m[3]::numeric / 100 end
                    when 'B' then case when m[1] ~ '\.' then m[1]::numeric * 12.7 else m[1]::numeric / 20 end end
             from regexp_match(s, '([0-9]*\.[0-9]{2,4}|[0-9]{3})-?[DEF][0-9]-?([SRBC])([0-9]*)\.[0-9]') m
             where m[2] <> 'R' or m[3] <> '')
        -- Sandvik CoroMill Plura / Dura: 2S342-0300-050-PA = DC 3.00 mm, RE 0.50 mm; 2P342-1000-PB (no radius group) is
        -- flat with a chamfer; 2B320-0300-NG ball nose = RE 1.5 mm
        when p_brand = 'Sandvik Coromant' and s ~ '^(1K|2F|2S|2P)[0-9]{3}-[0-9]{4}-[0-9]{3}' then
             (regexp_match(s, '^..[0-9]{3}-[0-9]{4}-([0-9]{3})'))[1]::numeric / 100
        when p_brand = 'Sandvik Coromant' and s ~ '^(1K|1P|2N|2P)[0-9]{3}-[0-9]{4}-[A-Z]' then 0
        when p_brand = 'Sandvik Coromant' and s ~ '^[12]B[0-9]{3}-[0-9]{4}-' then
             (regexp_match(s, '^..[0-9]{3}-([0-9]{4})'))[1]::numeric / 200
        -- ISCAR solid end mills: EC-A2 010-015/8C6R.3H50, ECP-H7 20-80W20CFR1.0-140 = r 0.3 / 1.0 mm
        when p_brand = 'ISCAR' and s ~ '^E[A-Z0-9-]* [0-9].*R[0-9]*\.[0-9]+' then
             (regexp_match(s, 'R([0-9]*\.[0-9]+)'))[1]::numeric
    end, 2) from c;
$$;

-- a 2 in ball-nose end mill has a 25.4 mm radius
alter table public.inserts drop constraint if exists inserts_corner_radius_mm_check;
alter table public.inserts add constraint inserts_corner_radius_mm_check
    check (corner_radius_mm is null or corner_radius_mm between 0 and 50);

create or replace function public.inserts_corner_radius_fill()
returns trigger language plpgsql as $$
declare r numeric := public.insert_corner_radius(new.brand, new.iso_code);
begin
    if r is not null then
        new.corner_radius_mm := r;
    elsif upper(new.iso_code) ~ '^R[A-Z]{3}' or new.corner_radius_mm > 4 then
        new.corner_radius_mm := null;
    end if;
    -- ANSI codes (Ingersoll) carry no separate shape: the four letters, as for ISO codes
    if coalesce(new.insert_shape, '') = '' and upper(new.iso_code) ~ '^[A-Z]{4} ?[0-9]'
       and (r is not null or upper(new.iso_code) ~ '^R[A-Z]{3}') then
        new.insert_shape := left(upper(new.iso_code), 4);
    end if;
    return new;
end $$;

drop trigger if exists inserts_corner_radius on public.inserts;
create trigger inserts_corner_radius before insert or update of iso_code, corner_radius_mm, insert_shape
    on public.inserts for each row execute function public.inserts_corner_radius_fill();

-- the rows already loaded (only those that change)
update public.inserts i set corner_radius_mm = i.corner_radius_mm
where i.corner_radius_mm is distinct from coalesce(public.insert_corner_radius(i.brand, i.iso_code),
          case when upper(i.iso_code) ~ '^R[A-Z]{3}' or i.corner_radius_mm > 4 then null else i.corner_radius_mm end)
   or (coalesce(i.insert_shape, '') = '' and upper(i.iso_code) ~ '^[A-Z]{4} ?[0-9]'
       and (public.insert_corner_radius(i.brand, i.iso_code) is not null or upper(i.iso_code) ~ '^R[A-Z]{3}'));

-- the turning filter lists and saved summaries read the radius
select public.refresh_grade_facets();
truncate public.page_cache;
