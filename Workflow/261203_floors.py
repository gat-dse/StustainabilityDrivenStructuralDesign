
#-----------------------------------------------------------------------------------------------------------------------
# FLOOR STRUCTURES (non load bearing layers: [product name, thickness or False for default, False])
# The name is used in the Excel file name and the result tables.
#
# Source: 260827_Deckensysteme_Aufbauten_Anm261118.pdf
#   1a: Zementestrich 85 mm             2a: Anhydritestrich 60 mm
#   1b: Zementestrich 85 mm + Schuettung 2b: Anhydritestrich 60 mm + Schuettung
# Only the non load bearing layers are listed here. Load bearing layers (Betonplatte, Brettstapeldecke,
# Holzrippe, DSP-Beplankung, Trapezblech) are part of the cross-section and are not included.
# "Zusatzdaemmung 30 mm" (HBV, Hohlkasten 2b) is modelled as an additional layer 'Glaswolle' 30 mm.
#
#-----------------------------------------------------------------------------------------------------------------------
# UEBERSICHT ZULAESSIGE KOMBINATIONEN (gemaess PDF): Deckensystem x Bodenaufbau -> Key in FLOORS_mind / FLOORS_erh
#   "-" = keine Kombination im PDF (Feld leer)
#
#   Deckensystem                 | 1a Zement            | 1b Zement+Schuettung | 2a Anhydrit            | 2b Anhydrit+Schuettung
#   -----------------------------+----------------------+----------------------+------------------------+-----------------------
#   Flachdecke Beton             | massiv               | Schuettung           | massiv_Anhydrit        | Schuettung_Anhydrit
#   Rippendecke Beton            | massiv               | Schuettung           | massiv_Anhydrit        | Schuettung_Anhydrit
#   Massivholzdecke (Brettstapel)| -                    | Vollholz             | -                      | Vollholz_Anhydrit
#   Holz-Hohlkastendecke         | -                    | Hohlkasten           | -                      | Hohlkasten_Anhydrit
#   HBV Rippendecke              | HBV                  | -                    | HBV_Anhydrit           | -
#   HBV Massivholzdecke          | HBV                  | -                    | HBV_Anhydrit           | -
#   Stahlbetonverbund (Holorib)  | Stahlverbund         | -                    | Stahlverbund_Anhydrit  | -
#
# Zusaetzliche Schichten je Deckensystem, die sich zwischen Mindestanf. (mind) und erhoehten Anf. (erh) unterscheiden:
#   Schuettung Massivholz / Hohlkasten: mind 60 mm, erh 120 mm (Beton: immer 60 mm)
#   Mindesthoehe Betonplatte (Flach- und Rippendecke Beton, siehe H_MIN_SCHALL am Ende des Files) [mm]:
#                  1a    1b    2a    2b
#     mind        160   130   170   140
#     erh         240   210   260   220
#   HBV / Stahlbetonverbund: Betonhoehen gemaess PDF (HBV mind 80/120 mm, erh 120/140 mm; Holorib mind 190/200 mm,
#   erh 270/290 mm fuer 1a/2a) sind noch nicht in der Optimierung umgesetzt (kein Querschnittstyp vorhanden).
#
# Zuordnung zu den Querschnittstypen der Templates (ALLOWED_FLOORS in 261203_Template_Examples_1D/2D.py):
#   rc_rec, rc_rib, 2D: massiv, Schuettung, massiv_Anhydrit, Schuettung_Anhydrit
#   wd_rec: Vollholz, Vollholz_Anhydrit
#   wd_rib: Hohlkasten, Hohlkasten_Anhydrit
#   HBV, HBV_Anhydrit, Stahlverbund, Stahlverbund_Anhydrit: noch kein Querschnittstyp


#--------------------------------------------------------------------------------------
#BODENAUFBAUTEN FUER MINDESTANFORDERUNGEN SCHALLSCHUTZ
#-------------------------------------------------------------------------------------
h_ins = 0.18
FLOORS_mind = {
    # solid reinforced concrete cross-section (Flachdecke Beton, 1a)
    "massiv": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
               ["'Unterlagsboden Zement, 85 mm'", False, False],
               ["'Glaswolle'", 0.03, False]],

    # solid reinforced concrete cross-section with anhydrite screed (Flachdecke Beton, 2a)
    "massiv_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                        ["'Unterlagsboden Anhydrit, 60 mm'", False, False],
                        ["'Glaswolle'", 0.03, False]],



    # ribbed reinforced concrete cross-section (additional gravel) (Flach-/Rippendecke Beton, 1b)
    "Schuettung": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                   ["'Unterlagsboden Zement, 85 mm'", False, False],
                   ["'Glaswolle'", 0.03, False], ["'Kies gebrochen'", 0.06, False]],

    # ribbed reinforced concrete cross-section with anhydrite screed (Flach-/Rippendecke Beton, 2b)
    "Schuettung_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                            ["'Unterlagsboden Anhydrit, 60 mm'", False, False],
                            ["'Glaswolle'", 0.03, False], ["'Kies gebrochen'", 0.06, False]],



    # solid wooden cross-section (Massivholzdecke / Brettstapeldecke, 1b and 2b)
    # Schuettung 60 mm for Mindestanforderungen (Lignumdata A1088 / A1090)
    "Vollholz": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                 ["'Unterlagsboden Zement, 85 mm'", False, False], ["'Glaswolle'", 0.03, False],
                 ["'Kies gebrochen'", 0.06, False]],

    "Vollholz_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                 ["'Unterlagsboden Anhydrit, 60 mm'", False, False], ["'Glaswolle'", 0.03, False],
                 ["'Kies gebrochen'", 0.06, False]],


    # ribbed wooden cross-section (Hohlkastendecke, 1b)
    # For reaching REI60, Lignum 4.1, Table 433-2, Column G is applied. Thus Steinwolle
    # (180 mm) and Estrich (mind. 30mm) required as non load bearing layers.
    # Schuettung 60 mm for Mindestanforderungen (Lignumdata A0438)
    # NOTE: PDF specifies Flumroc Daemmung 160 mm; h_ins = 180 mm kept for REI60 (see above)
    "Hohlkasten": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                   ["'Unterlagsboden Zement, 85 mm'", False, False], ["'Glaswolle'", 0.03, False],
                   ["'Kies gebrochen'", 0.06, False], ["'Steinwolle'", h_ins, False]],

    # ribbed wooden cross-section with anhydrite screed (Hohlkastendecke, 2b, Lignumdata A0439)
    # Zusatzdaemmung 30 mm + Schuettung 60 mm
    "Hohlkasten_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                            ["'Unterlagsboden Anhydrit, 60 mm'", False, False], ["'Glaswolle'", 0.03, False],
                            ["'Glaswolle'", 0.03, False], ["'Kies gebrochen'", 0.06, False],
                            ["'Steinwolle'", h_ins, False]],



    # timber-concrete composite (Holzbetonverbund Rippendecke and Massivholzdecke, 1a)
    # Zusatzdaemmung 30 mm (Annahme analog HBV-Massivdecke, Lignumdata A1347)
    "HBV": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
            ["'Unterlagsboden Zement, 85 mm'", False, False], ["'Glaswolle'", 0.03, False],
            ["'Glaswolle'", 0.03, False]],

    # timber-concrete composite with anhydrite screed (Holzbetonverbund Rippendecke and Massivholzdecke, 2a)
    # Zusatzdaemmung 30 mm (Annahme analog HBV-Massivdecke, Lignumdata A1349)
    "HBV_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                     ["'Unterlagsboden Anhydrit, 60 mm'", False, False], ["'Glaswolle'", 0.03, False],
                     ["'Glaswolle'", 0.03, False]],



    # steel-concrete composite (Stahlbetonverbund, HoloRib HR51/SHR51, 1a) - no additional layers
    "Stahlverbund": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                     ["'Unterlagsboden Zement, 85 mm'", False, False],
                     ["'Glaswolle'", 0.03, False]],

    # steel-concrete composite with anhydrite screed (Stahlbetonverbund, 2a) - no additional layers
    "Stahlverbund_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                              ["'Unterlagsboden Anhydrit, 60 mm'", False, False],
                              ["'Glaswolle'", 0.03, False]],
}
# insulation lies within the element -> subtract from the total height of the floor structure
FLOOR_H_CORRECTION = {"Hohlkasten": h_ins, "Hohlkasten_Anhydrit": h_ins}



#--------------------------------------------------------------------------------------
#BODENAUFBAUTEN FUER ERHOEHTE ANFORDERUNGEN SCHALLSCHUTZ
#-------------------------------------------------------------------------------------
FLOORS_erh = {
    # solid reinforced concrete cross-section (Flachdecke Beton, 1a)
    "massiv": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
               ["'Unterlagsboden Zement, 85 mm'", False, False],
               ["'Glaswolle'", 0.03, False]],
    # solid reinforced concrete cross-section with anhydrite screed (Flachdecke Beton, 2a)
    "massiv_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                        ["'Unterlagsboden Anhydrit, 60 mm'", False, False],
                        ["'Glaswolle'", 0.03, False]],

    # ribbed reinforced concrete cross-section (additional gravel) (Flach-/Rippendecke Beton, 1b)
    "Schuettung": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                   ["'Unterlagsboden Zement, 85 mm'", False, False],
                   ["'Glaswolle'", 0.03, False], ["'Kies gebrochen'", 0.06, False]],
    # ribbed reinforced concrete cross-section with anhydrite screed (Flach-/Rippendecke Beton, 2b)
    "Schuettung_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                            ["'Unterlagsboden Anhydrit, 60 mm'", False, False],
                            ["'Glaswolle'", 0.03, False], ["'Kies gebrochen'", 0.06, False]],

    # solid wooden cross-section (Massivholzdecke / Brettstapeldecke, 1b, Lignumdata A1098)
    "Vollholz": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                 ["'Unterlagsboden Zement, 85 mm'", False, False], ["'Glaswolle'", 0.03, False],
                 ["'Kies gebrochen'", 0.12, False]],
    # solid wooden cross-section with anhydrite screed (Massivholzdecke, 2b, Lignumdata A1100)
    "Vollholz_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                          ["'Unterlagsboden Anhydrit, 60 mm'", False, False], ["'Glaswolle'", 0.03, False],
                          ["'Kies gebrochen'", 0.12, False]],

    # ribbed wooden cross-section (Hohlkastendecke, 1b)
    # For reaching REI60, Lignum 4.1, Table 433-2, Column G is applied. Thus Steinwolle
    # (180 mm) and Estrich (mind. 30mm) required as non load bearing layers.
    "Hohlkasten": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                   ["'Unterlagsboden Zement, 85 mm'", False, False], ["'Glaswolle'", 0.03, False],
                   ["'Kies gebrochen'", 0.12, False], ["'Steinwolle'", h_ins, False]],
    # ribbed wooden cross-section with anhydrite screed (Hohlkastendecke, 2b)
    # Zusatzdaemmung 30 mm + Schuettung 120 mm (no structure with gravel in Lignumdata)
    "Hohlkasten_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                            ["'Unterlagsboden Anhydrit, 60 mm'", False, False], ["'Glaswolle'", 0.03, False],
                            ["'Glaswolle'", 0.03, False], ["'Kies gebrochen'", 0.12, False],
                            ["'Steinwolle'", h_ins, False]],

    # timber-concrete composite (Holzbetonverbund Rippendecke and Massivholzdecke, 1a)
    # Zusatzdaemmung 30 mm (Lignumdata A1347)
    "HBV": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
            ["'Unterlagsboden Zement, 85 mm'", False, False], ["'Glaswolle'", 0.03, False],
            ["'Glaswolle'", 0.03, False]],
    # timber-concrete composite with anhydrite screed (Holzbetonverbund Rippendecke and Massivholzdecke, 2a)
    # Zusatzdaemmung 30 mm (Lignumdata A1349)
    "HBV_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                     ["'Unterlagsboden Anhydrit, 60 mm'", False, False], ["'Glaswolle'", 0.03, False],
                     ["'Glaswolle'", 0.03, False]],

    # steel-concrete composite (Stahlbetonverbund, HoloRib HR51/SHR51, 1a) - no additional layers
    "Stahlverbund": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                     ["'Unterlagsboden Zement, 85 mm'", False, False],
                     ["'Glaswolle'", 0.03, False]],
    # steel-concrete composite with anhydrite screed (Stahlbetonverbund, 2a) - no additional layers
    "Stahlverbund_Anhydrit": [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                              ["'Unterlagsboden Anhydrit, 60 mm'", False, False],
                              ["'Glaswolle'", 0.03, False]],
}
# insulation lies within the element -> subtract from the total height of the floor structure
FLOOR_H_CORRECTION = {"Hohlkasten": h_ins, "Hohlkasten_Anhydrit": h_ins}



#--------------------------------------------------------------------------------------
#MINDESTHOEHE BETONPLATTE FUER SCHALLSCHUTZ [m]
#-------------------------------------------------------------------------------------
# Flachdecke Beton (rc_rec: total height) and Rippendecke Beton (rc_rib: flange height h_f), PDF
# 260827_Deckensysteme_Aufbauten_Anm261118.pdf. Used as lower bound in struct_optimization(_2D).py.
# Floors without an entry have no minimum height for sound insulation.
H_MIN_SCHALL = {
    "mind": {"massiv": 0.16, "Schuettung": 0.13, "massiv_Anhydrit": 0.17, "Schuettung_Anhydrit": 0.14},
    "erh": {"massiv": 0.24, "Schuettung": 0.21, "massiv_Anhydrit": 0.26, "Schuettung_Anhydrit": 0.22},
}
