"""Sandvik Coromant "Heat resistant super alloys application guide" (2025), hand transcribed.

The guide is an application guide, not an ordering catalog: almost all of its cutting data is printed in
"Performance" case boxes (one tool, one test, in a stated material) and in a few recommendation tables.
Its layout changes on every spread, so the values are typed in here from the printed pages rather than
read by a parser. Metric values only; where the inch value printed beside it disagrees, the metric value is
kept (noted in modifiers.catalog_note).

What is included
Page numbers are the guide's printed page numbers (each PDF page is a two-page spread; case boxes use
the left page of their spread).

- Turning "Recommended starting choices for nickel based HRSA" (p60) and "Grooving and profiling" (p61):
  vc / fn / ap ranges for 1st and 2nd choice grades per machining stage (FSM / ISM / LSM). The inch feeds
  printed in the p61 table (.040-.060 in/rev on every line) are a misprint; the mm/rev values are used.
- Turning "Roughing recommendations" (p59): six inserts in Inconel 718 46 HRC with tool life.
- Component feature tables (p77-p85) and the turning / milling / drilling Performance boxes.

What is left out
- Sweep tests whose point is a failure (chipped inserts, excessive wear), entry-method comparisons and
  rows printed without a grade or without a cutting speed.
- Thread milling, chamfering and deburring examples.

Material: most tests are age-hardened Inconel 718 (Sandvik MC S2.0.Z.AG) at 43-46 HRC. First stage
machining (FSM) is done before ageing, so FSM rows use S2.0.Z.AN (solution treated, ~26 HRC).
"""
from typing import Any, Dict, List, Optional, Tuple, Union

SOURCE = "Sandvik Heat resistant super alloys application guide (2025)"
BRAND = "Sandvik Coromant"

Num = Union[float, Tuple[Optional[float], Optional[float]]]

MATERIALS = {
    "AG": ("S2.0.Z.AG", "Ni-based HRSA, age hardened (Inconel 718)"),
    "AN": ("S2.0.Z.AN", "Ni-based HRSA, solution treated (Inconel 718 before ageing)"),
    "625": ("S2.0.Z.AN", "Ni-based HRSA, annealed (Inconel 625)"),
    "C22": ("S2.0.Z.AN", "Ni-based HRSA, annealed (Hastelloy C-22)"),
    "PM": ("S2.0.Z.AG", "Ni-based HRSA, age hardened (powder metallurgy alloy)"),
    "STELLITE": ("S3.0.C.NS", "Co-based HRSA, cast (Stellite weld overlay)"),
}

STAGE = {
    "FSM": "First stage machining (before ageing)",
    "ISM": "Intermediate stage machining",
    "LSM": "Last stage machining",
}

TURN = "GENERAL TURNING"
GROOVE = "PARTING AND GROOVING"
MILL = "MILLING"
DRILL = "DRILLING"

CASE_NOTE = "Sandvik test result in this material (application guide case study), not a catalog starting value"
REC_NOTE = "Sandvik application guide recommendation for nickel-based HRSA"

# ---------------------------------------------------------------------------------------------------
# Recommendation tables. (page, application, stage, insert style, (1st, 2nd) grades, vc, fn, ap, note)
# ---------------------------------------------------------------------------------------------------
RECOMMENDED: List[Tuple] = [
    # p60 Recommended starting choices for nickel based HRSA (turning)
    (60, TURN, "FSM", "SNMG 15/19 -SMR", ("GC1210", "S205"), (25, 60), (0.2, 0.3), (3, 10), "MRR 120 cm3/min"),
    (60, TURN, "FSM", "RNGN 19 / SNGN 19", ("CC675", "CC6165"), (150, 200), (0.15, 0.2), (None, 3), "MRR 200 cm3/min"),
    (60, TURN, "ISM", "RNGN 12", ("CC6160", "CC6165"), (200, 300), (0.1, 0.2), (1, 3), "MRR 120 cm3/min"),
    (60, TURN, "ISM", "RPGX", ("CC6160", "CC6165"), (200, 250), (0.1, 0.2), (1, 3), "MRR 80 cm3/min"),
    (60, TURN, "ISM", "SNMG 15/19 -SMR", ("S205", "GC1210"), (40, 60), (0.3, 0.45), (3, 5), "MRR 90 cm3/min"),
    (60, TURN, "ISM", "SNMG 15/19 -SM", ("S205", "GC1210"), (60, 100), (0.25, 0.35), (3, 5), "MRR 90 cm3/min"),
    (60, TURN, "ISM", "SNMG -SMR", ("S205", "GC1205"), (60, 100), (0.2, 0.45), (1, 3), "MRR 50 cm3/min"),
    (60, TURN, "ISM", "SNMG -SM", ("S205", "GC1205"), (60, 100), (0.2, 0.35), (1, 3), "MRR 50 cm3/min"),
    (60, TURN, "ISM", "RCMT -M3", ("S205", "GC1205"), (60, 100), (0.2, 0.5), (1, 3), "MRR 50 cm3/min"),
    (60, TURN, "ISM", "CNMX -SM", ("S205", "GC1205"), (60, 100), (0.2, 0.35), (1, 2.5), "MRR 50 cm3/min"),
    (60, TURN, "ISM", "SNMG / DNMG -SMR, -SM", ("GC1205", "GC1210"), (50, 80), (0.15, 0.25), (1, 3), "MRR 25 cm3/min"),
    (60, TURN, "LSM", "RCMT -SM", ("S205", "GC1205"), (60, 100), (0.25, 0.5), (0.25, 0.5), ""),
    (60, TURN, "LSM", "*NMG -SF", ("S205", "GC1205"), (60, 100), 0.15, 0.25, ""),
    (60, TURN, "LSM", "*NGG -SGF", ("GC1205", None), (40, 60), 0.15, 0.25, ""),
    # p61 Grooving and profiling (CoroCut geometries). Inch feeds misprinted as .040-.060 on every line.
    (61, GROOVE, "ISM", "CoroCut -TF / -CM", ("GC1205", "GC1225"), (40, 80), (0.1, 0.15), None,
     "for rough grooving; use the largest radius possible"),
    (61, GROOVE, "ISM", "CoroCut -RM", ("S205", "GC1225"), (60, 120), (0.2, 0.4), (None, None),
     "for profiling; max ap 0.15 x insert diameter"),
    (61, GROOVE, "ISM", "CoroCut -RE (ceramic)", ("CC6220", None), (300, 500), (0.05, 0.1), (0.25, 0.5),
     "for rough grooving under good conditions"),
    (61, GROOVE, "LSM", "CoroCut -GF", ("GC1225", "GC1125"), (40, 60), (0.1, 0.15), (0.25, 0.5),
     "for finish grooving; use 0.4 radius where possible"),
    (61, GROOVE, "LSM", "CoroCut -RO / -RF", ("S205", "GC1205"), (60, 100), (0.1, 0.35), (0.25, 0.5),
     "for finish profiling"),
]
P61_NOTE = "inch feeds printed as .040-.060 in/rev on every line of this table; the mm/rev values are used"

# ---------------------------------------------------------------------------------------------------
# Case studies and component tables: one tested condition each.
# (page, application, tool_family, catalog_number, grade, operation, vc, feed, extra)
# feed is fn (mm/rev) for turning / drilling, fz (mm/tooth) for milling.
# extra: ap, ae (mm), d (tool diameter, mm), z (teeth), mat (MATERIALS key, default AG), hrc,
#        hb, life (tool life, min), note, misprint
# ---------------------------------------------------------------------------------------------------
CASES: List[Tuple] = [
    # ---- turning case boxes (43 HRC, 60 bar coolant)
    (17, TURN, "T-Max P", "SNMG 120408-SMR", "S205", "longitudinal turning", 60, 0.35, {"ap": 4}),
    (24, TURN, "CoroTurn Prime", "CNMX 1204A2-SM", "S205", "ISM ring, turning to a shoulder", 60, 0.35,
     {"ap": 2, "life": 22, "note": "TMR 628 cm3 per edge"}),
    (30, TURN, "CoroTurn 107", "RCMT 1204MP-M3", "S205", "radial pocket, dynamic turning", 80, 0.6,
     {"ap": 1, "note": "6.9 min per pocket, 332 cm3"}),
    (30, TURN, "CBN", "RCGW 0803 MTED", "CB7014", "finishing", 250, 0.25, {"ap": 0.3}),
    (34, GROOVE, "CoroCut 2", "C2I-J2N-0600-RO", "S205", "dynamic turning, OD 200 / ID 60 mm", 100, 0.4,
     {"ap": 1}),
    (34, GROOVE, "CoroCut 2", "C2I-H2N-0400-0004-TF", "GC1205", "plunge grooving, 4 mm wide x 12 mm deep", 45, 0.12,
     {}),
    (36, GROOVE, "CoroCut 1-2", "L123H1-0200-RO", "S205", "seal fin, roll in / roll out", 60, 0.4,
     {"ap": 0.3, "life": 25, "note": "TMR 180 cm3"}),
    (36, GROOVE, "CoroCut angled", "LG123H1-0300-RO", "GC1115", "angled profile, one way turning", 35, 0.3,
     {"ap": 0.5, "life": 23, "note": "TMR 120 cm3"}),
    (38, GROOVE, "CoroCut 1-2 (ceramic)", "CSGX 090708T01020", "CC675", "plunge grooving, 60 wide x 20 mm deep",
     250, 0.04, {"ap": 9.5}),
    (40, TURN, "T-Max P", "RCMX 090700-SM", "S205", "radial groove, dynamic turning", 64, 0.6,
     {"ap": 1, "note": "8.65 min per pocket, 332 cm3"}),
    (40, TURN, "T-Max (ceramic)", "RCGX 090700 E", "CC6160", "radial groove, dynamic turning", 220, 0.25,
     {"ap": 1.5, "note": "4 min per pocket, 332 cm3",
      "misprint": "printed 220 m/min (210 ft/min); 220 m/min = 722 ft/min, the metric value is used"}),
    (46, TURN, "CoroTurn 107", "RCMT 1204MP-M3", "S205", "face turning, OD 200 to 40 mm", 80, 0.5,
     {"ap": 2, "note": "TMR 322 cm3"}),
    (48, GROOVE, "CoroCut 2", "C2I-J2N-0600-RM", "S205", "dynamic grooving", 80, 0.4,
     {"ap": 1, "life": 15, "note": "TMR 322 cm3"}),
    (52, TURN, "CoroCut 1-2", "N123J2-0600-RO", "S205", "high speed finishing, longitudinal", 125, 0.15,
     {"ap": 0.25, "life": 13.35, "note": "SCL 1668 m; flank wear 84 um (S05F in the same test: 378 um)"}),
    # ---- p59 roughing recommendations (Inconel 718 46 HRC; also valid for Udimet 720 and Waspaloy)
    (59, TURN, "T-Max P", "CNMG 120408-SM", "S205", "roughing", 60, 0.25, {"ap": 2, "life": 14, "hrc": 46}),
    (59, TURN, "CoroTurn Prime", "CNMX 1204A2-SM", "S205", "roughing", 60, 0.35, {"ap": 2, "life": 22, "hrc": 46}),
    (59, TURN, "T-Max P", "SNMG 120408-SMR", "S205", "roughing", 60, 0.35, {"ap": 4, "life": 14, "hrc": 46}),
    (59, TURN, "T-Max (ceramic)", "SNMG 150616-QM", "CC6160", "roughing", 160, 0.25, {"ap": 2, "life": 12, "hrc": 46}),
    (59, TURN, "CoroTurn 107", "RCMT 1204M0-SM", "S205", "roughing", 70, 0.5, {"ap": 2, "life": 20, "hrc": 46}),
    (59, TURN, "T-Max (ceramic)", "RNGN 120700 E", "CC6160", "roughing", 240, 0.24, {"ap": 2, "life": 6, "hrc": 46}),
    # ---- component feature solutions (p77-p85)
    (77, TURN, "T-Max P", "S-SNMM 190616-SR", "GC2015", "FSM roughing, high depth of cut", 20, 0.6,
     {"ap": 10, "mat": "AN", "hrc": 26, "note": "MRR 120 cm3/min"}),
    (77, TURN, "T-Max P", "S-SNMM 250924-SR", "GC2015", "FSM roughing, high depth of cut", 20, 0.6,
     {"ap": 15, "mat": "AN", "hrc": 26, "note": "MRR 180 cm3/min"}),
    (77, GROOVE, "CoroCut 1-2 (ceramic)", "150.23-0635 08E", "CC675", "deep grooving, 6.35 mm wide", 300, 0.07, {}),
    (77, GROOVE, "CoroCut 2", "C2I-0635-0003-GM", "GC1225", "deep grooving breakthrough, 6 mm wide", 50, 0.12, {}),
    (78, TURN, "T-Max P", "SNMG 190616-SM", "S205", "ISM roughing, high depth of cut", 60, 0.35,
     {"ap": 5, "hrc": 46, "note": "MRR 105 cm3/min"}),
    (78, TURN, "T-Max P", "SNMG 120408-SMR", "S205", "ISM roughing, high depth of cut", 60, 0.35,
     {"ap": 3, "hrc": 46, "note": "MRR 63 cm3/min"}),
    (78, TURN, "T-Max (ceramic)", "RNGN 120700 E", "CC6160", "ISM machining into a corner", 250, 0.2,
     {"ap": 2.4, "hrc": 46, "note": "MRR 120 cm3/min"}),
    (78, TURN, "T-Max (ceramic)", "RNGN 120700 E", "CC6165", "ISM machining into a corner", 250, 0.2,
     {"ap": 2, "hrc": 46, "note": "MRR 100 cm3/min"}),
    (78, TURN, "CoroTurn Prime", "CP-B1208D-M7", "S205", "ISM machining into a corner", 70, 0.2,
     {"ap": 2, "hrc": 46, "note": "MRR 28 cm3/min"}),
    (79, TURN, "T-Max (ceramic)", "RNGN 120700 E", "CC6160", "ISM profiling and pocketing", 300, 0.15,
     {"ap": 2, "hrc": 46}),
    (79, GROOVE, "CoroCut 1-2 (ceramic)", "150.23 0952 08T01020", "CC675", "ISM profiling and pocketing", 300, 0.07,
     {"ap": 9.5, "hrc": 46}),
    (79, TURN, "T-Max (ceramic)", "RCGX 090700 E", "CC6160", "ISM profiling and pocketing", 300, 0.15,
     {"ap": 1.5, "hrc": 46}),
    (79, TURN, "T-Max (ceramic)", "RCGX 090700 E", "CC6160", "ISM profiling and pocketing, second feature", 240, 0.24,
     {"ap": 1, "hrc": 46}),
    (79, TURN, "CoroTurn 107", "RCMT 10T3M0-M3", "S205", "ISM profiling and pocketing", 90, 0.3,
     {"ap": 1, "hrc": 46, "note": "MRR 27 cm3/min",
      "misprint": "printed 90 m/min (161 ft/min); 90 m/min = 295 ft/min, the metric value is used"}),
    (79, TURN, "CoroTurn 107", "RCMT 12T3M0-H7", "S205", "ISM profiling and pocketing", 70, 0.5,
     {"ap": 1.8, "hrc": 46, "note": "MRR 63 cm3/min"}),
    (80, GROOVE, "CoroCut 2", "C2I-L2N-0800-RM", "S205", "ISM profiling and pocketing, trochoidal", 80, 0.5,
     {"ap": 1.2, "hrc": 46, "note": "MRR 48 cm3/min"}),
    (80, GROOVE, "CoroCut 2", "C2I-J2N-0600-RM", "S205", "ISM profiling and pocketing, trochoidal", 80, 0.4,
     {"ap": 1, "hrc": 46, "note": "MRR 32 cm3/min"}),
    (80, GROOVE, "CoroCut 2", "C2I-H2N-0600-RF", "S205", "ISM profiling and pocketing, trochoidal", 80, 0.3,
     {"ap": 0.6, "hrc": 46, "note": "MRR 14.4 cm3/min"}),
    (81, GROOVE, "CoroCut 1-2 (ceramic)", "150.23-0635 T01020", "CC675", "ISM wide grooving", 300, 0.07,
     {"ap": 6.35, "hrc": 46, "note": "MRR 133 cm3/min"}),
    (81, GROOVE, "CoroCut 1-2 (ceramic)", "CSGX 090708 T01020", "CC675", "ISM wide grooving", 300, 0.07,
     {"ap": 9.5, "hrc": 46, "note": "MRR 199 cm3/min"}),
    (81, GROOVE, "CoroCut 2", "C2I-K2N-0600-TF", "GC1205", "ISM wide grooving", 75, 0.16,
     {"ap": 6, "hrc": 46, "note": "MRR 72 cm3/min"}),
    (81, GROOVE, "CoroCut 2", "C2I-G2N-0300 0004-GF", "GC1205", "ISM narrow grooving", 85, 0.09,
     {"ap": 3, "hrc": 46, "note": "MRR 22 cm3/min"}),
    (81, GROOVE, "CoroCut 2", "C2I-G2N-0300 0004-TF", "GC1205", "ISM narrow grooving", 95, 0.1,
     {"ap": 3, "hrc": 46, "note": "MRR 25 cm3/min",
      "misprint": "printed 95 m/min, fn 0.1 mm/rev (.0035 in/rev), MRR 25 cm3/min: 95 x 3 x 0.1 = 28.5, so one value "
                  "is off (fn 0.09 or vc 85 would give 25; p83 runs this insert at 85 m/min, fn 0.1)"}),
    (81, GROOVE, "CoroCut 2", "C2I-F2N-0300-RM", "S205", "ISM narrow grooving, full radius", 95, 0.12,
     {"ap": 3, "hrc": 46, "note": "MRR 34 cm3/min"}),
    (82, GROOVE, "CoroCut 1-2", "L123H1-0200-RO", "S205", "ISM seal-fin grooves", 60, 0.4, {"ap": 0.3, "hrc": 46}),
    (82, GROOVE, "CoroCut 2", "C2I-H2N-0400-0004-TF", "GC1205", "ISM blade grooves on disc / spool", 90, 0.12,
     {"ap": 4, "hrc": 46}),
    (82, GROOVE, "CoroCut 2", "C2I-F2N-0300-RM", "S205", "ISM blade grooves on disc / spool", 75, 0.4,
     {"ap": 0.6, "hrc": 46}),
    (82, GROOVE, "CoroCut engineered", "", "GC1205", "ISM blade grooves on disc / spool, engineered insert", 60, 0.25,
     {"ap": 0.5, "hrc": 46}),
    (82, GROOVE, "CoroCut 90 degree", "", "GC1115", "ISM grooves on stator vanes, roughing", 30, 0.1,
     {"ap": 2, "hrc": 46}),
    (82, GROOVE, "CoroCut 90 degree", "", "GC1115", "ISM grooves on stator vanes, finishing", 30, 0.15,
     {"ap": 0.25, "hrc": 46}),
    (83, TURN, "T-Max P", "CNMG 120408-SM", "S205", "ISM rings, operation 1a", 75, 0.2, {"ap": 1.5, "hrc": 46}),
    (83, GROOVE, "CoroCut 2", "C2I-G2N-0300 0004-GF", "GC1205", "ISM rings, operations 1b / 1e", 85, 0.09,
     {"ap": 3, "hrc": 46}),
    (83, TURN, "T-Max P", "DNMG 150612-SM", "GC1205", "ISM rings, operation 1c", 60, 0.2, {"ap": 1, "hrc": 46}),
    (83, TURN, "T-Max P", "DNGG 150604-SGF", "GC1205", "ISM rings, operation 1d", 80, 0.12, {"ap": 0.3, "hrc": 46}),
    (83, GROOVE, "CoroCut 2", "C2I-G2N-0300 0003-TF", "GC1205", "ISM rings, operation 1f", 85, 0.1,
     {"ap": 3, "hrc": 46}),
    (84, TURN, "T-Max P", "CNMG 120408-SM", "GC1205", "ISM thin walls / unstable", 50, 0.2,
     {"ap": 1.5, "hrc": 46, "note": "MRR 15 cm3/min"}),
    (84, TURN, "T-Max P", "CNMG 120404-SF", "GC1205", "ISM thin walls / unstable", 50, 0.2,
     {"ap": 1, "hrc": 46, "note": "MRR 10 cm3/min"}),
    (84, TURN, "T-Max P", "DNMG 150608-SM", "GC1205", "ISM internal machining", 60, 0.15, {"ap": 2, "hrc": 46}),
    (85, TURN, "CoroTurn 107", "RCMT 1204MP-M3", "S205", "ISM finishing profile", 75, 0.5,
     {"ap": 0.25, "hrc": 46, "note": "MRR 9.38 cm3/min"}),
    (85, TURN, "CoroTurn 107", "RCMT 10T3MP-L3", "S205", "ISM finishing profile", 75, 0.45,
     {"ap": 0.25, "hrc": 46, "note": "MRR 8.44 cm3/min"}),
    (85, TURN, "CoroTurn 107", "RCMT 0803MP-L3", "S205", "ISM finishing profile", 75, 0.4,
     {"ap": 0.25, "hrc": 46, "note": "MRR 7.5 cm3/min"}),
    (85, GROOVE, "CoroCut 2", "C2I-J2N-0600-RM", "S205", "ISM finish profiling", 80, 0.35,
     {"ap": 0.25, "hrc": 46,
      "misprint": "printed fn 0.35 mm/rev (.0157 in/rev = 0.4 mm) and MRR 32 cm3/min, which belong to the p80 "
                  "roughing line (80 x 1 x 0.4 = 32); 80 x 0.25 x 0.35 = 7. The mm/rev value is used"}),
    (85, GROOVE, "CoroCut 2", "C2I-H2N-0500-RF", "S205", "ISM finish profiling", 80, 0.3,
     {"ap": 0.25, "hrc": 46, "note": "MRR 6 cm3/min"}),
    (85, GROOVE, "CoroCut 2", "C2I-H2N-0400-RF", "S205", "ISM finish profiling", 80, 0.25,
     {"ap": 0.25, "hrc": 46, "note": "MRR 5 cm3/min"}),
    (85, TURN, "T-Max P", "CNMG 120404-SGF", "GC1205", "ISM finishing, small features", 50, 0.1,
     {"ap": 0.3, "hrc": 46, "note": "MRR 1.5 cm3/min"}),

    # ---- milling (fz, mm/tooth), 43 HRC, 20 bar coolant
    (104, MILL, "CoroMill 300", "R300-1240M-PM", "S40T", "face milling, best toughness / security", 25, 0.2,
     {"ap": 2, "d": 63, "z": 7, "note": "guide summary for carbide face milling in HRSA; ae 36-48 mm in the tests"}),
    (104, MILL, "CoroMill 300", "R300-1240M-PM", "S30T", "face milling, best productivity", 30, 0.2,
     {"ap": 2, "d": 63, "z": 7,
      "note": "guide summary for carbide face milling in HRSA; ae 36-48 mm in the tests"}),
    (96, MILL, "CoroMill 390", "R390-11T308M-PM", "GC1010", "shoulder milling", 30, 0.117,
     {"ap": 2, "ae": 15, "d": 63, "z": 7, "note": "GC1010 wore more evenly than S40T (edge after 6 passes)"}),
    (108, MILL, "CoroMill 390", "R390-11T308M-MM", "S30T", "shoulder milling, low ap", 30, 0.11,
     {"ap": 2, "ae": 15, "d": 63, "z": 6}),
    (110, MILL, "CoroMill 390", "R390-11T308E-MM", "S30T", "full slotting", 26, 0.1,
     {"ap": 4, "ae": 25, "d": 25, "z": 2, "note": "ap 4 mm removed twice the material of ap 2 mm at the same insert wear"}),
    (114, MILL, "CoroMill MS20", "MS20-10T308E-L50", "S30T", "face milling off weld", 20, 0.1,
     {"ap": 2, "ae": 13, "d": 63, "z": 6, "mat": "STELLITE", "hb": 300, "life": 150}),
    (114, MILL, "CoroMill MS20", "MS20-10T308E-L50", "S30T", "shoulder milling, low radial immersion", 40, 0.11,
     {"ap": 5, "ae": 2, "d": 25, "z": 3, "mat": "625", "hb": 258, "life": 105}),
    (118, MILL, "CoroMill MH20", "MH20-080425E-L50", "S30T", "helical ramping, 30 mm hole 18 mm deep", 30, 0.4,
     {"ap": 1, "ae": 16, "d": 20, "z": 2, "life": 20, "note": "pitch 1 mm; TMR 72 cm3"}),
    (120, MILL, "CoroMill MH20", "MH20-080425E-L50", "S30T", "slot milling", 20, 0.4,
     {"ap": 1, "ae": 20, "d": 20, "z": 2}),
    (120, MILL, "CoroMill MH20", "MH20-080425E-L50", "S30T", "shoulder milling", 30, 0.4,
     {"ap": 1, "ae": 16, "d": 20, "z": 2}),
    (126, MILL, "CoroMill 300 (ceramic)", "RNGN 120700 E", "CC6160", "ceramic face milling", 1000, 0.1,
     {"ap": 2, "ae": 20, "note": "guide recommends 1000 m/min for ceramic milling (650-1100 tested)"}),
    (127, MILL, "CoroMill 300", "R300-1240E-MM", "S30T", "face milling, wet climb milling", 30, 0.3,
     {"ap": 2, "ae": 35, "d": 63, "z": 6, "life": 25, "note": "TMR 475 cm3"}),
    (132, MILL, "CoroMill Plura HD", "2S440-1000-100-SD", "1725", "full slot milling", 18, 0.02,
     {"ap": 7.5, "ae": 10, "d": 10, "note": "optimal fz 0.01-0.02 mm"}),
    (134, MILL, "CoroMill Plura", "R216.24-12050-GAK26P", "1620", "HSM profile milling", 75, 0.1,
     {"ap": 10, "ae": 0.5, "d": 12, "note": "75-100 m/min gives the best balance of tool life and speed"}),
    (144, MILL, "CoroMill Plura HFS", "2F341-1000-100-SD", "1710", "high feed side milling, closed slot", 75, 0.078,
     {"ap": 20, "ae": 0.7, "d": 10, "z": 5, "note": "hex 0.04 mm; 16 slots, 139 cm3"}),
    (142, MILL, "CoroMill Plura Gannet", "2P070-1000-PB", "1610", "plunge milling, slot 2 x D", 25, 0.02,
     {"ap": 20, "ae": 2.5, "d": 10, "z": 4, "life": 45, "note": "TMR 72 cm3; roughing only"}),
    (152, MILL, "CoroMill Plura", "2S440-1200-050-SD", "1725", "profile milling, blisk roughing", 18, 0.04,
     {"ap": 7.3, "ae": 2.2, "d": 12, "z": 6}),
    (152, MILL, "CoroMill Plura ball nose", "2B286-0800-RA", "R2AH", "contour finishing", 40, 0.08,
     {"ap": 0.3, "ae": 0.4, "d": 8, "z": 6,
      "misprint": "printed 40 m/min (82 ft/min), fz 0.08 mm (0.0016 in); the metric values are used"}),
    (154, MILL, "CoroMill Plura barrel", "2A146-1000A020-RCMI", "R2AH", "contour finishing, barrel", 100, 0.05,
     {"ap": 0.5, "ae": 0.2, "d": 10, "z": 6, "life": 88, "note": "Ra 0.22"}),
    (156, MILL, "CoroMill Plura conical ball nose", "2A146-1000A020-RCMI", "R2AH", "contour finishing, conical",
     100, 0.05, {"ap": 0.44, "ae": 0.6, "d": 10, "z": 6}),
    (158, MILL, "CoroMill MH20", "MH20-080425E-L50", "S30T", "engine casing, rough mill sole plate band", 30, 0.5,
     {"ap": 1, "ae": 38, "d": 54, "z": 6}),
    (158, MILL, "CoroMill (ceramic)", "RNGN 120700 E", "CC6160", "engine casing, rough mill sole plate band, dry",
     1000, 0.1, {"ap": 2, "ae": 50, "d": 80, "z": 5}),
    (158, MILL, "CoroMill 300", "R300-0828E-PL", "S30T", "engine casing, finish mill ignitor face", 45, 0.25,
     {"ap": 0.7, "ae": 38, "d": 50, "z": 6}),
    (158, MILL, "CoroMill 216", "R216-20T3E-M", "GC1230", "engine casing, machine radius", 45, 0.15,
     {"ap": 3, "ae": 3, "d": 20, "z": 2}),
    (160, MILL, "CoroMill Plura HFS", "2F341-1600-300-SC", "1710", "opening a 20 mm hole to 59 mm, high feed side milling",
     75, 0.12, {"ap": 30, "ae": 1.1, "d": 16, "z": 5}),
    (160, MILL, "CoroMill Plura HFS", "2F341-1000-100-SC", "1710", "engine scallops", 75, 0.1,
     {"ap": 10, "ae": 0.8, "d": 10, "z": 5}),
    (160, MILL, "CoroMill 331 (M5C331)", "R331.1A-084515H-WL", "S30T", "blisk slot roughing", 40, 0.1,
     {"ap": 11, "ae": 43, "d": 193, "z": 10, "life": 84.5, "note": "6.5 min per slot, 13 slots"}),

    # ---- drilling (fn), 43 HRC, 20 bar through coolant
    (166, DRILL, "CoroDrill 860-SD", "860.1-0680-035A1-SD", "CoroDrill 860-SD", "blind hole", 25, 0.16,
     {"d": 6.8, "note": "24.5 mm deep; 200 holes at 2 % diameter flank wear"}),
    (168, DRILL, "CoroDrill 860-SD", "860.1-0550-017A1-SD", "CoroDrill 860-SD", "through hole", 24, 0.13,
     {"d": 5.5, "mat": "PM", "hrc": None, "note": "17 mm deep; 349 holes"}),
    (170, DRILL, "CoroDrill DE10", "DE10-1300-130-M5", "GC2334", "blind hole 8 x D", 26, 0.14,
     {"d": 13, "note": "100 mm deep; 540 holes"}),
    (170, DRILL, "CoroDrill DE10", "DE10-1700-170-M5", "GC2334", "through hole 1 x D", 26.7, 0.1,
     {"d": 17, "mat": "C22", "hb": 250, "hrc": None}),
    (172, DRILL, "CoroDrill 880", "880-0403W07H-P-MS", "GC2044", "through hole 1 x D", 30, 0.12,
     {"d": 20, "note": "central insert 880-040305H-C-LM 1044"}),
    (180, DRILL, "CoroDrill 860-SD", "860.1-0510-016A1-SD", "CoroDrill 860-SD", "engine casing, boss hole", 25, 0.13,
     {"d": 5.1}),
    (182, DRILL, "CoroDrill 860-SD", "860.1-0750-023A1-SD", "CoroDrill 860-SD", "turbine disc, boss face hole", 25, 0.16,
     {"d": 7.5}),
]


def _range(v: Num) -> Tuple[Optional[float], Optional[float]]:
    return (v[0], v[1]) if isinstance(v, tuple) else (v, v)


def _fmt(x: float) -> str:
    return f"{x:g}"


def _ap_text(ap) -> str:
    if ap is None:
        return ""
    lo, hi = _range(ap)
    if lo is None and hi is None:
        return ""
    if lo is None:
        return f"ap up to {_fmt(hi)} mm"
    return f"ap {_fmt(lo)} mm" if lo == hi else f"ap {_fmt(lo)}-{_fmt(hi)} mm"


def _base(page: int, application: str, mat: str, hardness: str, hb: Optional[float]) -> Dict[str, Any]:
    code, material = MATERIALS[mat]
    return {"brand": BRAND, "iso_group": "S", "material_code": code, "cmc_no": "", "material": material,
            "hardness": hardness, "hardness_hb": hb, "application": application, "source": SOURCE, "page": page}


def recommendation_rows() -> List[Dict[str, Any]]:
    rows = []
    for page, app, stage, style, grades, vc, fn, ap, note in RECOMMENDED:
        vlo, vhi = _range(vc)
        flo, fhi = _range(fn)
        mat = "AN" if stage == "FSM" else "AG"
        for choice, grade in zip(("1st choice", "2nd choice"), grades):
            if not grade:
                continue
            ap_txt = _ap_text(ap)
            mods: Dict[str, Any] = {"basis": REC_NOTE, "stage": STAGE[stage], "choice": choice, "insert_style": style}
            if note:
                mods["note"] = note
            if page == 61:
                mods["catalog_note"] = P61_NOTE
            if ap is not None:
                alo, ahi = _range(ap)
                if alo is not None or ahi is not None:
                    mods["ap_range_mm"] = [alo, ahi]
            row = _base(page, app, mat, "", None) | {
                "grade": grade, "catalog_number": "", "tool_family": "",
                "operation": "; ".join(x for x in (f"{stage} {choice}", style, ap_txt) if x),
                "feed_type": "fn", "values_paired": vlo == vhi and flo == fhi,
                "ap_mm": (_range(ap)[1] if ap is not None else None), "modifiers": mods,
            }
            if vlo == vhi:
                row["vc_at_fn_mid_m_min"] = vlo
            else:
                row["vc_at_fn_min_m_min"], row["vc_at_fn_max_m_min"] = vlo, vhi
            if flo == fhi:
                row["fn_mid_mm_rev"] = flo
            else:
                row["fn_min_mm_rev"], row["fn_max_mm_rev"] = flo, fhi
            rows.append(row)
    return rows


def case_rows() -> List[Dict[str, Any]]:
    rows = []
    for page, app, family, catno, grade, op, vc, feed, x in CASES:
        mat = x.get("mat", "AG")
        hrc = x.get("hrc", 43 if mat in ("AG",) else None)
        hardness = f"{hrc:g} HRC" if hrc else (f"{x['hb']:g} HB" if x.get("hb") else "")
        parts = [op]
        if x.get("ap") is not None:
            parts.append(f"ap {_fmt(x['ap'])} mm")
        if x.get("ae") is not None:
            parts.append(f"ae {_fmt(x['ae'])} mm")
        if x.get("d") is not None:
            parts.append(f"Ø{_fmt(x['d'])} mm" + (f" z{x['z']}" if x.get("z") else ""))
        if x.get("life") is not None:
            parts.append(f"tool life {_fmt(x['life'])} min")
        mods: Dict[str, Any] = {"basis": CASE_NOTE}
        for k, name in (("ae", "ae_mm"), ("d", "tool_diameter_mm"), ("z", "teeth"), ("life", "tool_life_min"),
                        ("note", "note")):
            if x.get(k) is not None:
                mods[name] = x[k]
        if x.get("misprint"):
            mods["catalog_note"] = x["misprint"]
        if app == MILL and family.startswith("CoroMill Plura") or family.startswith("CoroDrill 860"):
            mods["carbide_grade"] = grade
        row = _base(page, app, mat, hardness, x.get("hb")) | {
            "grade": grade if not family.startswith(("CoroMill Plura", "CoroDrill 860")) else family,
            "catalog_number": catno, "tool_family": family, "operation": ", ".join(parts),
            "feed_type": "fz" if app == MILL else "fn", "values_paired": True,
            "ap_mm": x.get("ap"), "vc_at_fn_mid_m_min": vc, "fn_mid_mm_rev": feed, "modifiers": mods,
        }
        rows.append(row)
    return rows


def all_rows() -> List[Dict[str, Any]]:
    return recommendation_rows() + case_rows()
