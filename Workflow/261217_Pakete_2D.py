# Pakete mit allen 64 zulässigen Kombinationen für 261203_Template_Examples_2D.py
# Auswahl im Template: PAKET = "LL-frei_epd" (Name aus PAKETE). Alle nicht genannten Einstellungen
# (lengths, max_iter, min_max_only, mean_gwp, ...) kommen aus DEFAULTS im Template.
# Übersicht anzeigen: dieses File direkt ausführen.
#
# ALLE PAKETE (Name für PAKET im Template)                          Runs   Dauer ca.
#   EPD:
#   "LL-frei_epd"             liniengelagert, frei drehbar            16     @A
#   "LL-eingespannt_epd"      liniengelagert, eingespannt             16     @A
#   KBOB:
#   "LL-frei_kbob"            liniengelagert, frei drehbar            16     @A
#   "LL-eingespannt_kbob"     liniengelagert, eingespannt             16     @A
#   Total                                                             64     @T
# Jedes Paket enthält alle Bodenaufbauten x Schallschutz (mind, erh) x Nutzung (Wohnen, Buero).
# Querschnitt immer rc_rec, quadratische Platten (lx = ly). Punktgestützte Platten (PL-eingespannt) sind nicht enthalten.

BODEN_BETON = ["massiv", "massiv_Anhydrit", "Schuettung", "Schuettung_Anhydrit"]  # wie ALLOWED_FLOORS im Template
SCHALLSCHUTZ = ["mind", "erh"]
NUTZUNGEN = [("Wohnen", 2e3), ("Buero", 3e3)]  # (use, qk [N/m2])


def erstelle_paket(support, basetype):
    # alle Kombinationen Bodenaufbau x Schallschutz x Nutzung für eine Lagerung
    return [{"support": support, "floor": floor, "sound": sound, "basetype": basetype, "use": use, "qk": qk}
            for floor in BODEN_BETON for sound in SCHALLSCHUTZ for use, qk in NUTZUNGEN]


PAKETE = {}
for base in ["epd", "kbob"]:
    for support in ["LL-frei", "LL-eingespannt"]:
        PAKETE[f"{support}_{base}"] = erstelle_paket(support, base)


if __name__ == "__main__":
    for name, runs in PAKETE.items():
        print(f"{name:25s} {len(runs):3d} Runs")
    print(f"{'Total':25s} {sum(len(runs) for runs in PAKETE.values()):3d} Runs")
