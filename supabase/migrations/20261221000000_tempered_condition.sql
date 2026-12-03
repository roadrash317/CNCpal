-- Quenched-and-tempered steel (25-40 HRC) and aged titanium, below the hardened range (40 HRC and up,
-- hardness_groups). Brands print these as their own groups:
--   Hertel: Non- / Low- / High-Alloyed Steel, Tempered; Corrosion-Resistant Steel, Martensitic
--   Sandvik: P1.3.Z.HT unalloyed 300 HB; P2.5.Z.HT.1 / HT / HT.2 low-alloy 285 / 330 / 350 HB;
--     P3.0.Z.HT (.1) high-alloy 380 HB; P5.0.Z.HT (.1) ferritic / martensitic stainless 330 HB;
--     S4.3.Z.AG alpha+beta aged (beta annealed or aged); S4.4.Z.AG beta aged 410 HB
--   Kennametal and WIDIA: P3 alloy and tool steels < 35 HRC, P4 35-48 HRC; P5 ferritic / martensitic
--     stainless < 35 HRC, P6 high-strength
--   ISCAR, WIDIA and Ingersoll (VDI 3323): 3 / 5 unalloyed quenched (250 / 300 HB), 7 / 8 / 9 low-alloy
--     quenched and tempered (275 / 300 / 350 HB), 11 high-alloy Q&T (325 HB), 13 martensitic stainless;
--     37 titanium alpha+beta, hardened
-- HB to HRC: 250 ~ 24, 275 ~ 28, 285 ~ 30, 300 ~ 32, 325 ~ 35, 330 ~ 35.5, 350 ~ 37.5, 380 ~ 41.
-- Seco's P groups run to Rm 1200 MPa (about 38 HRC) and its titanium groups cover both conditions, so
-- Seco keeps the material's own groups there (and H5 / H8 / H11 from 38 HRC, as before).
-- A row with narrower codes is used only where the table prints no row for them (as material_codes).

create table if not exists public.condition_groups (
    brand    text not null,
    scheme   text not null,
    code     text not null,
    kind     text not null check (kind in ('tempered unalloyed', 'tempered low alloy', 'tempered high alloy',
                                           'tempered stainless', 'titanium aged', 'beta titanium aged')),
    hrc_min  numeric not null,
    hrc_max  numeric not null,
    narrower text[] not null default '{}',
    note     text not null default '',
    primary key (brand, scheme, code, kind, hrc_min)
);
alter table public.condition_groups enable row level security;
comment on table public.condition_groups is
    'Brand groups for quenched-and-tempered steel (25-40 HRC) and aged titanium, by kind of material and hardness.';

delete from public.condition_groups;
insert into public.condition_groups (brand, scheme, code, kind, hrc_min, hrc_max, narrower, note) values
  ('Sandvik Coromant', 'MC', 'P1.3.Z.HT', 'tempered unalloyed', 25, 40, '{}', 'Unalloyed steel, hardened and tempered, 300 HB'),
  ('Sandvik Coromant', 'MC', 'P2.5.Z.HT.1', 'tempered low alloy', 25, 33, '{}', 'Low-alloy steel, hardened and tempered, 285 HB'),
  ('Sandvik Coromant', 'MC', 'P2.5.Z.HT', 'tempered low alloy', 25, 33, '{P2.5.Z.HT.1}', 'Low-alloy steel, hardened and tempered, 330 HB'),
  ('Sandvik Coromant', 'MC', 'P2.5.Z.HT', 'tempered low alloy', 33, 36.5, '{}', 'Low-alloy steel, hardened and tempered, 330 HB'),
  ('Sandvik Coromant', 'MC', 'P2.5.Z.HT.2', 'tempered low alloy', 33, 36.5, '{P2.5.Z.HT}', 'Low-alloy steel, hardened and tempered, 350 HB'),
  ('Sandvik Coromant', 'MC', 'P2.5.Z.HT.1', 'tempered low alloy', 33, 36.5, '{P2.5.Z.HT,P2.5.Z.HT.2}', 'Low-alloy steel, hardened and tempered, 285 HB'),
  ('Sandvik Coromant', 'MC', 'P2.5.Z.HT.2', 'tempered low alloy', 36.5, 40, '{}', 'Low-alloy steel, hardened and tempered, 350 HB'),
  ('Sandvik Coromant', 'MC', 'P2.5.Z.HT', 'tempered low alloy', 36.5, 40, '{P2.5.Z.HT.2}', 'Low-alloy steel, hardened and tempered, 330 HB'),
  ('Sandvik Coromant', 'MC', 'P3.0.Z.HT', 'tempered high alloy', 25, 40, '{}', 'High-alloy steel, hardened and tempered, 380 HB'),
  ('Sandvik Coromant', 'MC', 'P3.0.Z.HT.1', 'tempered high alloy', 25, 40, '{P3.0.Z.HT}', 'High-alloy steel, hardened and tempered, 380 HB'),
  ('Sandvik Coromant', 'MC', 'P5.0.Z.HT', 'tempered stainless', 25, 40, '{}', 'Ferritic / martensitic stainless, hardened and tempered, 330 HB'),
  ('Sandvik Coromant', 'MC', 'P5.0.Z.HT.1', 'tempered stainless', 25, 40, '{P5.0.Z.HT}', 'Ferritic / martensitic stainless, hardened and tempered, 330 HB'),
  ('Sandvik Coromant', 'MC', 'S4.3.Z.AG', 'titanium aged', 0, 99, '{}', 'Titanium alpha+beta alloys, aged'),
  ('Sandvik Coromant', 'MC', 'S4.4.Z.AG', 'beta titanium aged', 0, 99, '{}', 'Titanium beta alloys, aged, 410 HB'),
  ('Sandvik Coromant', 'MC', 'S4.3.Z.AG', 'beta titanium aged', 0, 99, '{S4.4.Z.AG}', 'Titanium beta alloys, annealed or aged'),
  ('Kennametal', 'group', 'P3', 'tempered unalloyed', 25, 35, '{}', 'Alloy and tool steels < 35 HRC'),
  ('Kennametal', 'group', 'P4', 'tempered unalloyed', 35, 40, '{}', 'Alloy and tool steels 35-48 HRC'),
  ('Kennametal', 'group', 'P3', 'tempered low alloy', 25, 35, '{}', 'Alloy and tool steels < 35 HRC'),
  ('Kennametal', 'group', 'P4', 'tempered low alloy', 35, 40, '{}', 'Alloy and tool steels 35-48 HRC'),
  ('Kennametal', 'group', 'P3', 'tempered high alloy', 25, 35, '{}', 'Alloy and tool steels < 35 HRC'),
  ('Kennametal', 'group', 'P4', 'tempered high alloy', 35, 40, '{}', 'Alloy and tool steels 35-48 HRC'),
  ('Kennametal', 'group', 'P5', 'tempered stainless', 25, 35, '{}', 'Ferritic, martensitic and PH stainless < 35 HRC'),
  ('Kennametal', 'group', 'P6', 'tempered stainless', 35, 40, '{}', 'High-strength ferritic, martensitic and PH stainless'),
  ('Widia', 'group', 'P3', 'tempered unalloyed', 25, 35, '{}', 'Alloy and tool steels < 35 HRC'),
  ('Widia', 'group', 'P4', 'tempered unalloyed', 35, 40, '{}', 'Alloy and tool steels 35-48 HRC'),
  ('Widia', 'group', 'P3', 'tempered low alloy', 25, 35, '{}', 'Alloy and tool steels < 35 HRC'),
  ('Widia', 'group', 'P4', 'tempered low alloy', 35, 40, '{}', 'Alloy and tool steels 35-48 HRC'),
  ('Widia', 'group', 'P3', 'tempered high alloy', 25, 35, '{}', 'Alloy and tool steels < 35 HRC'),
  ('Widia', 'group', 'P4', 'tempered high alloy', 35, 40, '{}', 'Alloy and tool steels 35-48 HRC'),
  ('Widia', 'group', 'P5', 'tempered stainless', 25, 35, '{}', 'Ferritic, martensitic and PH stainless < 35 HRC'),
  ('Widia', 'group', 'P6', 'tempered stainless', 35, 40, '{}', 'High-strength ferritic, martensitic and PH stainless'),
  ('Hertel', 'group', 'Non-Alloyed Steel, Tempered', 'tempered unalloyed', 25, 40, '{}', 'Non-alloyed steel, tempered'),
  ('Hertel', 'group', 'Low-Alloyed Steel, Tempered', 'tempered low alloy', 25, 40, '{}', 'Low-alloyed steel, tempered'),
  ('Hertel', 'group', 'High-Alloyed Steel, Tempered', 'tempered high alloy', 25, 40, '{}', 'High-alloyed steel, tempered (350 HB)'),
  ('Hertel', 'group', 'Corrosion-Resistant Steel, Martensitic', 'tempered stainless', 25, 40, '{}', 'Martensitic corrosion-resistant steel');
insert into public.condition_groups (brand, scheme, code, kind, hrc_min, hrc_max, narrower, note)
select b.brand, 'group', v.code, v.kind, v.lo, v.hi, '{}', v.note
from (values ('ISCAR'), ('Widia'), ('Ingersoll')) b(brand),
     (values ('3', 'tempered unalloyed', 25, 28, 'VDI 3: unalloyed steel, C < 0.55 %, quenched (250 HB)'),
             ('5', 'tempered unalloyed', 28, 40, 'VDI 5: unalloyed steel, C >= 0.55 %, quenched (300 HB)'),
             ('7', 'tempered low alloy', 25, 30, 'VDI 7: low-alloy steel, quenched and tempered (275 HB)'),
             ('8', 'tempered low alloy', 30, 35, 'VDI 8: low-alloy steel, quenched and tempered (300 HB)'),
             ('9', 'tempered low alloy', 35, 40, 'VDI 9: low-alloy steel, quenched and tempered (350 HB)'),
             ('11', 'tempered high alloy', 25, 40, 'VDI 11: high-alloy and tool steel, quenched and tempered (325 HB)'),
             ('13', 'tempered stainless', 25, 40, 'VDI 13: martensitic stainless steel (240 HB)'),
             ('37', 'titanium aged', 0, 99, 'VDI 37: titanium alpha+beta alloys, hardened'),
             ('37', 'beta titanium aged', 0, 99, 'VDI 37: titanium alpha+beta alloys, hardened'))
     v(code, kind, lo, hi, note);

create or replace function public.material_links(p_wnr text, p_hrc numeric default null)
returns table (brand text, scheme text, code text, inferred boolean, method text, confidence text,
               accuracy numeric, narrower_codes text[], hardened boolean)
language sql stable security definer set search_path = public as $$
    with own as materialized (
        select c.brand, c.scheme, c.code, c.inferred, c.method, c.confidence, c.accuracy, c.narrower_codes,
               hg.kind is not null as hardened, hg.kind, hg.hrc_min, hg.hrc_max
        from public.material_codes c
        left join public.hardness_groups hg on hg.brand = c.brand and hg.scheme = c.scheme and hg.code = c.code
        where c.wnr = p_wnr),
    mat as (select m.family, coalesce(m.names -> 'standard' ->> 'note', '') ~* '\mbeta\M' as beta
            from public.materials m where m.wnr = p_wnr and p_hrc is not null),
    fam as (   -- hardened (40 HRC and up; Seco's hardened groups from 38)
        select mat.family,
               case when mat.family in ('unalloyed', 'free_cutting', 'low_alloy', 'high_alloy', 'cast_steel',
                                        'stainless_ferritic_martensitic') and p_hrc >= 38 then 'steel'
                    when mat.family in ('gray_iron', 'nodular_iron', 'malleable_iron', 'cgi_iron') then 'cast iron'
               end as k
        from mat),
    cond as (  -- quenched and tempered (25-40 HRC) or aged titanium
        select case when mat.family = 'titanium' then case when mat.beta then 'beta titanium aged' else 'titanium aged' end
                    when p_hrc < 40 and mat.family in ('unalloyed', 'free_cutting', 'cast_steel') then 'tempered unalloyed'
                    when p_hrc < 40 and mat.family = 'low_alloy' then 'tempered low alloy'
                    when p_hrc < 40 and mat.family = 'high_alloy' then 'tempered high alloy'
                    when p_hrc < 40 and mat.family = 'stainless_ferritic_martensitic' then 'tempered stainless'
               end as kind, mat.family
        from mat),
    cg as (
        select g.brand, g.scheme, g.code, g.narrower from public.condition_groups g, cond
        where g.kind = cond.kind and (cond.family = 'titanium' or (p_hrc >= g.hrc_min and p_hrc < g.hrc_max))),
    seco_own as (   -- the material's own Seco H group, when the hardness is in its range
        select o.code from own o, fam
        where fam.k = 'steel' and o.brand = 'Seco Tools' and o.scheme = 'SMG' and o.kind = 'seco type' and not o.inferred
          and (o.hrc_min is null or (p_hrc >= o.hrc_min and p_hrc <= o.hrc_max))),
    seco_hard as (
        select x.code from fam, lateral (select case
                when fam.family in ('unalloyed', 'free_cutting', 'low_alloy', 'cast_steel')
                    then case when p_hrc >= 56 then 'H7' else 'H5' end
                when fam.family = 'high_alloy' then 'H8'
                when fam.family = 'stainless_ferritic_martensitic' then 'H11' end as code) x
        where fam.k = 'steel' and x.code is not null and not exists (select 1 from seco_own))
    select o.brand, o.scheme, o.code, o.inferred, o.method, o.confidence, o.accuracy, o.narrower_codes, o.hardened
    from own o
    where p_hrc is null
      and (not o.hardened or not exists (select 1 from own x where x.brand = o.brand and not x.hardened))
    union all
    select hg.brand, hg.scheme, hg.code, false, 'hardness', '', null::numeric, '{}'::text[], true
    from public.hardness_groups hg, fam
    where fam.k is not null and (hg.kind = 'any' or hg.kind = fam.k)
      and p_hrc >= hg.hrc_min and p_hrc < hg.hrc_max
    union all
    select 'Seco Tools', 'SMG', s.code, false, 'catalog', '', null::numeric, '{}'::text[], true
    from seco_own s
    union all
    select 'Seco Tools', 'SMG', s.code, true, 'crosswalk', 'medium', null::numeric, '{}'::text[], true
    from seco_hard s
    union all
    select g.brand, g.scheme, g.code, false, 'hardness', '', null::numeric, g.narrower, true
    from cg g
    union all   -- in the tempered / aged range, brands with no group for it keep the material's own groups
                -- (Seco's P groups reach Rm 1200 MPa; titanium groups cover both conditions)
    select o.brand, o.scheme, o.code, o.inferred, o.method, o.confidence, o.accuracy, o.narrower_codes, false
    from own o, cond
    where cond.kind is not null and not o.hardened
      and (cond.family = 'titanium' or (o.brand = 'Seco Tools' and o.scheme = 'SMG'
                                        and not exists (select 1 from seco_own) and not exists (select 1 from seco_hard)))
      and not exists (select 1 from cg where cg.brand = o.brand);
$$;
revoke all on function public.material_links(text, numeric) from public, anon, authenticated;
comment on function public.material_links(text, numeric) is
    'The brand material codes a material''s speeds are read through: as supplied (p_hrc null), quenched and '
    'tempered (steels, p_hrc 25-40: condition_groups), hardened to p_hrc HRC (steels and cast irons, 40 and up: '
    'hardness_groups) or aged (titanium, any p_hrc). Internal helper for the speed functions.';
