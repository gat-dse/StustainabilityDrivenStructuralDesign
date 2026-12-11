"""
Ergaenzt die Tabelle floor_struc_prop um UBP und Primaerenergie (Graue Energie) aus der
KBOB-Liste 2022, Version 9.0.

Ausgangslage: database_261127.db (Database/ und Workflow/ enthalten dieselbe Datei).
Ergebnis:     database_261129.db in Database/ und Workflow/, uebrige Tabellen unveraendert.

Vorgehen: Die zehn nichttragenden Materialien werden ueber die KBOB ID-Nr. gesucht
(wie in 261106_update_floor_struc_prop_KBOB_V9.py). Neue Spalten, gleiche Einheit
wie "GWP [float, kg/kg]" (pro kg) und wie die Tabelle products (pro t):
    "UBP [float, UBP/kg]", "UBP [UBP/t]"                          <- UBP'21 Total
    "PrE [float, kWh/kg]", "PrE [kWh oil-eq/t]"                   <- Primaerenergie nicht
                                                                     erneuerbar (Graue Energie) Total
Die Spalte products.Graue_Energie entspricht derselben KBOB-Spalte x 1000.
Parkett hat den Bezug m2 und wird wie das GWP ueber h_fix und Rohdichte auf kg umgerechnet.

Hinweis: Die Datenbank wird sonst ueber Convert_Excel_to_DB.py aus
261127_Datenbankdefinition.xlsx erzeugt. Dort fehlen diese Spalten; bei einer neuen
Konvertierung dieses Skript erneut laufen lassen (SRC_DB/DST_DB anpassen).

Aufruf aus dem Ordner Database/:  python 261129_add_floor_struc_prop_UBP_PrE_KBOB_V9.py
"""

import os
import shutil
import sqlite3
import tempfile

import openpyxl

KBOB_XLSX = "Ökobilanzdaten_im_Baubereich_V9.0.xlsx"
KBOB_SHEET = "Baumaterialien Matériaux"
COL_ID, COL_NAME, COL_REF, COL_UBP, COL_PRE = 0, 2, 6, 7, 20  # 0-basiert

SRC_DB = "database_261127.db"
DST_DB = "database_261129.db"
COPY_TO = os.path.join("..", "Workflow", DST_DB)

NEW_COLUMNS = ['"UBP [float, UBP/kg]"', '"UBP [UBP/t]"', '"PrE [float, kWh/kg]"', '"PrE [kWh oil-eq/t]"']


def read_kbob(path):
    """liefert {ID-Nummer: (Name, Bezug, UBP total, PrE nicht erneuerbar total)}"""
    workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    data = {}
    for row in workbook[KBOB_SHEET].iter_rows(values_only=True):
        key = row[COL_ID]
        if key is None:
            continue
        key = str(key).strip()
        if key and key[0].isdigit() and "." in key:
            data[key] = (row[COL_NAME], row[COL_REF], row[COL_UBP], row[COL_PRE])
    workbook.close()
    return data


def main():
    kbob = read_kbob(KBOB_XLSX)

    # in einem temporaeren Verzeichnis bearbeiten (SQLite-Sperren auf Cloud-Laufwerken)
    work_dir = tempfile.mkdtemp()
    work_db = os.path.join(work_dir, DST_DB)
    shutil.copyfile(SRC_DB, work_db)
    connection = sqlite3.connect(work_db)
    cursor = connection.cursor()

    existing = [r[1] for r in cursor.execute("PRAGMA table_info(floor_struc_prop)")]
    for col in NEW_COLUMNS:
        if col.strip('"') not in existing:
            cursor.execute(f"ALTER TABLE floor_struc_prop ADD COLUMN {col} REAL")

    rows = cursor.execute(
        'SELECT "mat_ID [Integer]", "KBOB ID-Nr.", "name[string]", "h_fix [float, m]", "density [float, kg/m^3]" '
        'FROM floor_struc_prop WHERE "KBOB ID-Nr." IS NOT NULL').fetchall()

    print(f"{'mat_ID':8} {'KBOB':10} {'UBP/kg':>10} {'PrE kWh/kg':>11}  name")
    for mat_id, kbob_id, name, h_fix, dens in rows:
        entry = kbob.get(str(kbob_id).strip())
        if entry is None:
            print(f"{mat_id} {kbob_id} {name}: in V9.0 nicht gefunden, bleibt leer")
            continue
        ubp, pre = float(entry[2]), float(entry[3])
        if str(entry[1]).strip().lower() == "m2":  # Parkett: Wert pro m2 -> pro kg
            ubp, pre = ubp / (h_fix * dens), pre / (h_fix * dens)
        cursor.execute(
            f'UPDATE floor_struc_prop SET {NEW_COLUMNS[0]} = ?, {NEW_COLUMNS[1]} = ?, {NEW_COLUMNS[2]} = ?, '
            f'{NEW_COLUMNS[3]} = ? WHERE "mat_ID [Integer]" = ?', (ubp, ubp * 1e3, pre, pre * 1e3, mat_id))
        print(f"{mat_id:8} {kbob_id:10} {ubp:10.4g} {pre:11.4g}  {name}")

    connection.commit()
    connection.close()
    shutil.copyfile(work_db, DST_DB)
    shutil.copyfile(work_db, COPY_TO)
    shutil.rmtree(work_dir, ignore_errors=True)
    print(f"geschrieben: {DST_DB}, {COPY_TO}")


if __name__ == "__main__":
    main()
