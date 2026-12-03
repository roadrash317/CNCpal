-- condition_groups rows that apply only to materials whose own code for the brand matches own_like:
-- Sandvik's cast ferritic / martensitic stainless, hardened (P5.0.C.HT, 330 HB) for materials it places in
-- P5.0.C (cast), with its wrought groups as fallback. When a brand has such a row for the material, only
-- those rows are used for that brand.
-- Beta titanium, aged: Sandvik's older solid-tool tables print S4.4.Z.AN (410 HB, the S4.4 beta group's
-- hardness) where C-2900-29 prints S4.4.Z.AG; it stands in where a table has no S4.4.Z.AG row.
alter table public.condition_groups add column if not exists own_like text;
alter table public.condition_groups drop constraint if exists condition_groups_pkey;
create unique index if not exists condition_groups_key
    on public.condition_groups (brand, scheme, code, kind, hrc_min, coalesce(own_like, ''));

delete from public.condition_groups
where brand = 'Sandvik Coromant' and (code = 'P5.0.C.HT' or own_like is not null
      or (kind = 'beta titanium aged' and code in ('S4.3.Z.AG', 'S4.4.Z.AN')));
insert into public.condition_groups (brand, scheme, code, kind, hrc_min, hrc_max, narrower, note, own_like) values
  ('Sandvik Coromant', 'MC', 'P5.0.C.HT', 'tempered stainless', 25, 40, '{}',
   'Cast ferritic / martensitic stainless, hardened, 330 HB', 'P5.0.C.%'),
  ('Sandvik Coromant', 'MC', 'P5.0.Z.HT', 'tempered stainless', 25, 40, '{P5.0.C.HT}',
   'Ferritic / martensitic stainless, hardened and tempered, 330 HB', 'P5.0.C.%'),
  ('Sandvik Coromant', 'MC', 'P5.0.Z.HT.1', 'tempered stainless', 25, 40, '{P5.0.C.HT,P5.0.Z.HT}',
   'Ferritic / martensitic stainless, hardened and tempered, 330 HB', 'P5.0.C.%'),
  ('Sandvik Coromant', 'MC', 'S4.4.Z.AN', 'beta titanium aged', 0, 99, '{S4.4.Z.AG}',
   'Titanium beta alloys, 410 HB (older tables)', null),
  ('Sandvik Coromant', 'MC', 'S4.3.Z.AG', 'beta titanium aged', 0, 99, '{S4.4.Z.AG,S4.4.Z.AN}',
   'Titanium beta alloys, annealed or aged', null);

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
    cg0 as (
        select g.brand, g.scheme, g.code, g.narrower, g.own_like from public.condition_groups g, cond
        where g.kind = cond.kind and (cond.family = 'titanium' or (p_hrc >= g.hrc_min and p_hrc < g.hrc_max))
          and (g.own_like is null or exists (select 1 from own o where o.brand = g.brand and o.code like g.own_like))),
    cg as (     -- rows for the material's own code win over the brand's general rows
        select c.brand, c.scheme, c.code, c.narrower from cg0 c
        where c.own_like is not null or not exists (select 1 from cg0 x where x.brand = c.brand and x.own_like is not null)),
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
