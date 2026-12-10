-- Walter's machining groups in the hardened and tempered conditions (see 20261219000000 and 20261221000000).
-- Walter prints H1 / H2 / H3 hardened steel at 50 / 55 / 60 HRC and H4 hardened cast iron at 55 HRC; among its
-- P groups the quenched-and-tempered ones are P3 / P5 unalloyed (210 / 300 HB), P8 / P9 low-alloy (285 / 380 HB),
-- P12 / P13 high-alloy and tool steel (300 / 380 HB) and P15 martensitic stainless (330 HB); S7 is titanium
-- alpha+beta alloys hardened, S8 beta alloys (410 HB).
-- HB to HRC: 285 ~ 30, 300 ~ 32, 330 ~ 35.5, 380 ~ 41.

insert into public.hardness_groups (brand, scheme, code, kind, hrc_min, hrc_max, note) values
  ('Walter', 'group', 'H1', 'steel', 40, 52.5, 'Walter H1: hardened and tempered steel, 50 HRC'),
  ('Walter', 'group', 'H2', 'steel', 52.5, 57.5, 'Walter H2: hardened and tempered steel, 55 HRC'),
  ('Walter', 'group', 'H3', 'steel', 57.5, 99, 'Walter H3: hardened and tempered steel, 60 HRC'),
  ('Walter', 'group', 'H4', 'cast iron', 40, 99, 'Walter H4: hardened cast iron, 55 HRC')
on conflict do nothing;

insert into public.condition_groups (brand, scheme, code, kind, hrc_min, hrc_max, narrower, note) values
  ('Walter', 'group', 'P3', 'tempered unalloyed', 25, 28, '{}', 'Walter P3: non-alloyed steel C 0.25-0.55 %, heat-treated (210 HB)'),
  ('Walter', 'group', 'P5', 'tempered unalloyed', 28, 40, '{}', 'Walter P5: non-alloyed steel C > 0.55 %, heat-treated (300 HB)'),
  ('Walter', 'group', 'P8', 'tempered low alloy', 25, 35, '{}', 'Walter P8: low-alloyed steel, heat-treated (285 HB)'),
  ('Walter', 'group', 'P9', 'tempered low alloy', 35, 40, '{}', 'Walter P9: low-alloyed steel, heat-treated (380 HB)'),
  ('Walter', 'group', 'P12', 'tempered high alloy', 25, 35, '{}', 'Walter P12: high-alloyed and tool steel, hardened and tempered (300 HB)'),
  ('Walter', 'group', 'P13', 'tempered high alloy', 35, 40, '{}', 'Walter P13: high-alloyed and tool steel, hardened and tempered (380 HB)'),
  ('Walter', 'group', 'P15', 'tempered stainless', 25, 40, '{}', 'Walter P15: martensitic stainless steel, heat-treated (330 HB)'),
  ('Walter', 'group', 'S7', 'titanium aged', 0, 99, '{}', 'Walter S7: titanium alpha and beta alloys, hardened'),
  ('Walter', 'group', 'S8', 'beta titanium aged', 0, 99, '{}', 'Walter S8: titanium beta alloys (410 HB)')
on conflict do nothing;
