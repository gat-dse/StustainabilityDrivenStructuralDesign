#Packages: pip install pandas openpyxl
#
# Erzeugt die SQLite-Datenbank aus der Datenbankdefinition (Excel).
#
# Aufruf (im Ordner Database/):
#     python Convert_Excel_to_DB.py <excel.xlsx> <database.db>
#     z.B. python Convert_Excel_to_DB.py 261211_Datenbankdefinition.xlsx database_261211.db
#
# Hinweis fuer Anna (LLI 11.12.2026): deine fest eingetragenen Dateinamen aus 261130 sind durch die zwei
# Aufrufargumente oben ersetzt (Merge-Konflikt). Bisher stand hier:
#     excel_file = "261130_Datenbankdefinition.xlsx"
#     conn = sqlite3.connect("database_261130.db")
#
# - Eine bestehende Datenbank wird nie ueberschrieben (neues Datum im Namen verwenden).
# - Gelesen werden die gespeicherten Formelergebnisse. Die Excel muss daher zuletzt in Excel gespeichert
#   worden sein (nicht mit openpyxl), sonst fehlen die Werte der Formelspalten.
# - ValidEPD haengt von HEUTE() ab (VALID_TO <= HEUTE() -> 0): massgebend ist das Datum, an dem die Excel
#   zuletzt in Excel gespeichert wurde. Abgelaufene EPDs werden unten zur Kontrolle ausgegeben.
# - Das Blatt connector_TCC (Verbindungsmittel Holz-Beton-Verbund, seit 261127) wird uebernommen, falls vorhanden.
# - Danach die neue Datenbank von Hand nach Workflow/ kopieren.

import os
import sqlite3
import sys

import pandas as pd

SHEETS = ["products", "material_prop", "floor_struc_prop"]
OPTIONAL_SHEETS = ["connector_TCC"]

if len(sys.argv) != 3:
    sys.exit(__doc__ or "Aufruf: python Convert_Excel_to_DB.py <excel.xlsx> <database.db>")
excel_file, db_file = sys.argv[1], sys.argv[2]

if not os.path.exists(excel_file):
    sys.exit(f"Excel-Datei nicht gefunden: {excel_file}")
if os.path.exists(db_file):
    sys.exit(f"Datenbank existiert bereits, wird nicht ueberschrieben: {db_file}")

# Excel-Datei einlesen
available = pd.ExcelFile(excel_file, engine="openpyxl").sheet_names
tables = {sheet: pd.read_excel(excel_file, sheet_name=sheet, engine="openpyxl") for sheet in SHEETS}
for sheet in OPTIONAL_SHEETS:
    if sheet in available:
        tables[sheet] = pd.read_excel(excel_file, sheet_name=sheet, engine="openpyxl")
    else:
        print(f"Hinweis: Blatt {sheet} fehlt in {excel_file}, Tabelle wird nicht erstellt")

# Verbindung zur SQLite-Datenbank herstellen (neu erstellen) und Daten schreiben
conn = sqlite3.connect(db_file)
for name, df in tables.items():
    df.to_sql(name, conn, if_exists="fail", index=False)
    print(f"{name}: {len(df)} Zeilen")
conn.close()

# Kontrolle: abgelaufene EPDs (VALID_TO <= heute) und unplausible Datumswerte
products = tables["products"]
valid_to = pd.to_datetime(products["VALID_TO"], errors="coerce")
today = pd.Timestamp.today().normalize()
expired = products[valid_to <= today]
print(f"Abgelaufene EPDs (VALID_TO <= {today.date()}): {len(expired)}, davon im letzten Jahr abgelaufen:")
recent = expired[valid_to[expired.index] > today - pd.DateOffset(years=1)]
print(recent[["PRO_ID", "MATERIAL", "MECH_PROP", "PRODUCT_NAME", "VALID_TO", "ValidEPD"]].to_string(index=False))
odd = products[valid_to < pd.Timestamp("2000-01-01")]
if len(odd):
    print("Unplausibles VALID_TO (vor 2000), in der Excel pruefen:")
    print(odd[["PRO_ID", "PRODUCT_NAME", "VALID_TO"]].to_string(index=False))

print("Datenbank erfolgreich erstellt:", db_file)
