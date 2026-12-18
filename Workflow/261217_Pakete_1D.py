# Pakete mit allen 128 zulässigen Kombinationen für 261203_Template_Examples_1D.py
# Auswahl im Template: PAKET = "rc_rec_simple_epd" (Name aus PAKETE). Alle nicht genannten Einstellungen
# (lengths, min_max_only, mean_gwp, ...) kommen aus DEFAULTS im Template.
# Übersicht anzeigen: dieses File direkt ausführen.
#
# ALLE PAKETE (Name für PAKET im Template)         Runs   Dauer ca.
#   EPD:
#   "rc_rec_simple_epd"        Simple Beam           16     10 min
#   "rc_rec_continuous_epd"    Continuous 1D         16     65 min
#   "rc_rib_epd"               Simple Beam           16     40 min   (systematische Suche, ohne max_iter)
#   "wd_rec_epd"               Simple Beam            8      3 min
#   "wd_rib_epd"               Simple Beam            8      1 min
#   KBOB:
#   "rc_rec_simple_kbob"       Simple Beam           16     10 min
#   "rc_rec_continuous_kbob"   Continuous 1D         16     65 min
#   "rc_rib_kbob"              Simple Beam           16     40 min   (systematische Suche, ohne max_iter)
#   "wd_rec_kbob"              Simple Beam            8      2 min
#   "wd_rib_kbob"              Simple Beam            8      1 min
#   Total                                           128    ca. 4 h
# Jedes Paket enthält alle Bodenaufbauten des Querschnitts x Schallschutz (mind, erh) x Nutzung (Wohnen, Buero).

# Bodenaufbauten pro Querschnitt (wie ALLOWED_FLOORS im Template)
BODEN_BETON = ["massiv", "massiv_Anhydrit", "Schuettung", "Schuettung_Anhydrit"]
BODEN_VOLLHOLZ = ["Vollholz", "Vollholz_Anhydrit"]
BODEN_HOHLKASTEN = ["Hohlkasten", "Hohlkasten_Anhydrit"]

SCHALLSCHUTZ = ["mind", "erh"]
NUTZUNGEN = [("Wohnen", 2e3), ("Buero", 3e3)]  # (use, qk [N/m2])


def erstelle_paket(crsec_type, boeden, basetype, system="Simple Beam", max_iter=100):
    # alle Kombinationen Bodenaufbau x Schallschutz x Nutzung für einen Querschnitt
    return [{"crsec_type": crsec_type, "system": system, "floor": floor, "sound": sound, "basetype": basetype,
             "use": use, "qk": qk, "max_iter": max_iter}
            for floor in boeden for sound in SCHALLSCHUTZ for use, qk in NUTZUNGEN]


PAKETE = {}
for base in ["epd", "kbob"]:
    PAKETE[f"rc_rec_simple_{base}"] = erstelle_paket("rc_rec", BODEN_BETON, base)
    PAKETE[f"rc_rec_continuous_{base}"] = erstelle_paket("rc_rec", BODEN_BETON, base, system="Continuous 1D")
    PAKETE[f"rc_rib_{base}"] = erstelle_paket("rc_rib", BODEN_BETON, base)  # nur Simple Beam
    PAKETE[f"wd_rec_{base}"] = erstelle_paket("wd_rec", BODEN_VOLLHOLZ, base)
    PAKETE[f"wd_rib_{base}"] = erstelle_paket("wd_rib", BODEN_HOHLKASTEN, base)


if __name__ == "__main__":
    for name, runs in PAKETE.items():
        print(f"{name:25s} {len(runs):3d} Runs")
    print(f"{'Total':25s} {sum(len(runs) for runs in PAKETE.values()):3d} Runs")
