# File enthält Code für die Strukturanalyse (Bauteil- und Querschnittsanalyse)
# units: [m], [kg], [s], [N], [CHF]

# Abgebildete Materialien:
# - Beton
# - Betonstahl
# - Holz
#
# Abgebildete Querschnitte 1D:
# - Betonrechteck-QS
# - Holzrechteck-QS
# - Beton-Rippen-QS
# - Holz-Hohlkasten-QS
#
# Abgebildete Statische Systeme 1D:
# - Einfacher Balken
# - Durchlaufträger (in Bearbeitung)
#
#Statische Systeme 2D:
# - Platte 4-seitig gelagert für vordefinierte Spannweiten
#
# Weitere Klassen:
# - Bauteil 1D
# - Bodenaufbauschicht
# - Bodenaufbau
# - Rechteckquerschnitte
# - Anforderungen (Durchbiegung usw.)

import copy
import sqlite3  # import modul for SQLite
import numpy as np
from scipy.optimize import minimize, root_scalar
import math

g = 10.0  # simplified gravitational acceleration [m/s^2] (used for specific_weight of materials, as in SDSD_Bieg)

def per_kg(v):
    # transform a per-tonne value from the database to per kg; empty values (e.g. UBP/GE of EPD rows) give NaN
    if v is None or v == '':
        return math.nan
    return float(v) / 1e3

#DEFINITONS OF MATERIAL PROPERTIES--------------------------------------------------------------------------------------
#-----------------------------------------------------------------------------------------------------------------------
class Wood:
    # defines properties of wooden material
    def __init__(self, mech_prop, database, prod_id="undef"):  # retrieve basic mechanical data from database
        self.mech_prop = mech_prop
        connection = sqlite3.connect(database)
        cursor = connection.cursor()
        # get mechanical properties from database
        inquiry = ("SELECT strength_bend, strength_shea, E_modulus, density_load, burn_rate, creep_coef, ftd, fcd"
                   " FROM material_prop WHERE name=" + mech_prop)
        cursor.execute(inquiry)
        result = cursor.fetchall()
        self.fmk, self.fvd, self.Emmean, self.weight, self.burn_rate, self.creep_coef, self.ftd, self.fcd = result[0]
        # ftd, fcd: design values f_t,0,d / f_c,0,d parallel to grain from DB (SIA 265, already divided by gamma_M),
        # used by TCC.calc_mu
        
        # get GWP, UBP, GE properties from database
        if prod_id == "undef":  # no specific product is defined, chose first product entry with required mechanical
            # properties in database
            inquiry = "SELECT PRO_ID, DENSITY, Total_GWP, Cost, Total_UBP, Graue_Energie FROM products WHERE MECH_PROP=" + mech_prop
        else:
            inquiry = "SELECT PRO_ID, DENSITY, Total_GWP, Cost, Total_UBP, Graue_Energie FROM products WHERE PRO_ID=" + prod_id
        cursor.execute(inquiry)
        result = cursor.fetchall()
        self.prod_id, density, GWP, self.cost, ubp, ge = result[0]
        self.GWP = GWP/1e3  # transform unit from [kg-Co2-eq/t] to [kg-Co2-eq/kg]
        self.UBP = per_kg(ubp)  # transform unit from [UBP/t] to [UBP/kg]
        self.graue_energie = per_kg(ge)  # transform unit from [kWh oil-eq/t] to [kWh oil-eq/kg]

        self.density = float(density)
        self.specific_weight = self.density * g  # [N/m^3] from product density (used by TCC)
        self.kdef = self.creep_coef  # k_def acc. to EN 1995-1-1 (= phi in SIA 265), name used by TCC
        self.cost = 0
        self.cost2 = 0
        self.construction_time = 0.0  # [h/m^3] no T_construction column in this database (used by TCC)
        self.fmd = self.get_design_values()

    def get_design_values(self, gamma_m=1.7, eta_m=1, eta_t=1, eta_w=1):  # calculate design values
        if self.mech_prop[1:3] == "GL":
            gamma_m = 1.5  # SIA 265, 2.2.5: reduzierter Sicherheitsbeiwert für BSH
        fmd = self.fmk * eta_m * eta_t * eta_w / gamma_m  # SIA 265, 2.2.2, Formel (3)
        return fmd


class ReadyMixedConcrete:
    # defines properties of concrete material
    def __init__(self, mech_prop, database, dmax=32,
                 prod_id="undef"):  # retrieve basic mechanical data from database (self, table,
        self.mech_prop = mech_prop
        connection = sqlite3.connect(database)
        cursor = connection.cursor()
        # get mechanical properties from database
        # ftd: design tensile strength f_ctd = alpha_ct * f_ctk,0.05 / gamma_c = 0.7 * f_ctm / 1.5 (EN 1992-1-1:2004,
        # 3.1.6(2), alpha_ct = 1.0), used for the concrete tension check of TCC (CEN/TS 19103, 8.2.2, Gl. (8.2)).
        # Correct values only from database_261212 on (before: f_ctk,0.05 without gamma_c).
        inquiry = ("SELECT strength_comp, strength_tens, E_modulus, density_load, creep_coef, ftd FROM material_prop WHERE name="
                   + mech_prop)
        cursor.execute(inquiry)
        result = cursor.fetchall()
        # check, wo fehler entsteht
        if not result:
            print(f"DEBUG: Keine Daten gefunden für Materialsuche! Mech_prop war: {mech_prop}")
            # Hier könnte man einen Standardwert setzen oder das Programm sauber beenden
        else:
            self.fck, self.fctm, self.Ecm, self.weight, self.creep_coef, self.fctd = result[0]
        # creep coefficient for timber-concrete composite (TCC), column since database_261127 (see Excel notes):
        # CEN/TS 19103 Tab. 7.1 covers phi = 2.5 ... 3.5. None for older databases without the column.
        try:
            cursor.execute("SELECT creep_coef_tcc FROM material_prop WHERE name=" + mech_prop)
            self.creep_coef_tcc = cursor.fetchall()[0][0]
        except sqlite3.OperationalError:
            self.creep_coef_tcc = None
        #self.fck, self.fctm, self.Ecm, self.weight, self.creep_coef = result[0]
        
        
        # get GWP, UBP, GE properties from database
        if prod_id == "undef":  # no specific product is defined, chose first product entry with required mechanical
            # properties in database
            inquiry = ("""SELECT PRO_ID, DENSITY, Total_GWP, Cost, Total_UBP, Graue_Energie FROM products WHERE MECH_PROP LIKE """
                       + mech_prop)
        else:
            inquiry = ("""SELECT PRO_ID, DENSITY, Total_GWP, Cost, Total_UBP, Graue_Energie FROM products WHERE PRO_ID LIKE """
                       + prod_id)
        cursor.execute(inquiry)
        result = cursor.fetchall()
        self.prod_id, density, GWP, self.cost, ubp, ge = result[0]
        self.GWP = GWP/1e3  # transform unit from [kg-Co2-eq/t] to [kg-Co2-eq/kg]
        self.UBP = per_kg(ubp)  # transform unit from [UBP/t] to [UBP/kg]
        self.graue_energie = per_kg(ge)  # transform unit from [kWh oil-eq/t] to [kWh oil-eq/kg]

        self.density = float(density)
        self.specific_weight = self.density * g  # [N/m^3] from product density (used by TCC)
        self.cost = 0
        self.cost2 = 0
        self.construction_time = 0.0  # [h/m^3] no T_construction column in this database (used by TCC)
        self.dmax = dmax
        self.fcd, self.tcd, self.ec2d = self.get_design_values()

    def get_design_values(self, gamma_c=1.5, eta_t=1):  # calculate design values
        eta_fc = min((40e6 / self.fck) ** (1 / 3), 1)  # SIA 262(2025), 4.2.1.2, Formel (26)
        fcd = self.fck * eta_fc * eta_t / gamma_c  # SIA 262, 2.3.2.3, Formel (2)
        tcd = 0.3 * eta_t * 1e6 * (self.fck * 1e-6) ** 0.5 / gamma_c  # SIA 262, 2.3.2.4, Formel (3)
        ec2d = 0.003  # SIA 262, 4.2.4, Tabelle 8
        return fcd, tcd, ec2d

class SteelReinforcingBar:
    # defines properties of reinforcement  material
    def __init__(self, mech_prop, database, prod_id="undef"):
        # retrieve basic mechanical data from database (self, table, database name)
        self.mech_prop = mech_prop
        connection = sqlite3.connect(database)
        cursor = connection.cursor()
        # get mechanical properties from database
        inquiry = "SELECT strength_tens, E_modulus FROM material_prop WHERE name=" + mech_prop
        cursor.execute(inquiry)
        result = cursor.fetchall()
        self.fsk, self.Es = result[0]
        
        
        # get GWP, UBP, GE properties from database
        if prod_id == "undef":  # no specific product is defined, chose first product entry with required mechanical
            # properties in database
            inquiry = "SELECT PRO_ID, DENSITY, Total_GWP, Cost, Total_UBP, Graue_Energie FROM products WHERE MECH_PROP=" + mech_prop
        else:
            inquiry = "SELECT PRO_ID, DENSITY, Total_GWP, Cost, Total_UBP, Graue_Energie FROM products WHERE PRO_ID=" + prod_id
        cursor.execute(inquiry)
        result = cursor.fetchall()
        self.prod_id, density, GWP, self.cost, ubp, ge = result[0]
        self.GWP = GWP/1e3  # transform unit from [kg-Co2-eq/t] to [kg-Co2-eq/kg]
        self.UBP = per_kg(ubp)  # transform unit from [UBP/t] to [UBP/kg]
        self.graue_energie = per_kg(ge)  # transform unit from [kWh oil-eq/t] to [kWh oil-eq/kg]

        self.density = float(density)
        self.specific_weight = self.density * g  # [N/m^3] from product density (used by TCC)
        self.cost = 0
        self.construction_time = 0.0  # [h/m^3] no T_construction column in this database (used by TCC)
        self.fsd = self.get_design_values()

    def get_design_values(self, gamma_s=1.15):  # calculate design values
        fsd = self.fsk / gamma_s  # SIA 262, 2.3.2.5, Formel (4)
        return fsd

class ConnectorTCC:
    # defines properties of connectors for timber-concrete composite slabs
    # Table connector_TCC (sheet in the Datenbankdefinition since 261127): name, type (screw / notch), d, L [m],
    # K_ser [N/m], Cost [CHF/pc], T_construction [h/pc], steel_PRO_ID_kbob (steel product of screws).
    # All values in the table are per ONE screw. Column screw_pair (since 261211): 1 = the connector is a crossed
    # +-45 deg screw pair -> K_ser, Cost, T_construction and steel mass are doubled here (n_screws = 2); empty = 1 piece.
    #   e.g. DBS_7.5 (SFS VB-48-7.5x165, ETA-13/0699): K_ser = 240 * l_ef per pair = 2 x 120 * 165 N/mm.
    # Environmental values per connector [kg CO2-eq/pc, UBP/pc, kWh oil-eq/pc] from the steel mass of the screw(s):
    #   m = n_screws * pi*d^2/4 * L * DENSITY (nominal diameter, conservative); notches (kerve) have no steel -> 0.
    # steel_prod_id: PRO_ID of the steel product; None -> steel_PRO_ID_kbob from the table (KBOB 06.012).
    # For EPD runs the template passes the steel product of the material variant (minmin / mean / maxmax).
    def __init__(self, mech_prop, database, steel_prod_id=None):
        self.mech_prop = mech_prop
        connection = sqlite3.connect(database)  # SDSD_Bieg used paths.db_path(); this repo passes the file name directly
        cursor = connection.cursor()
        # get mechanical properties, cost and geometry from database (screw_pair only in databases since 261211)
        columns = [row[1] for row in cursor.execute("PRAGMA table_info(connector_TCC)")]
        pair_col = ", screw_pair" if "screw_pair" in columns else ", NULL"
        inquiry = ("SELECT name, type, d, L, K_ser, Cost, T_construction, steel_PRO_ID_kbob" + pair_col +
                   " FROM connector_TCC WHERE name=" + mech_prop)
        cursor.execute(inquiry)
        result = cursor.fetchall()
        if not result:
            raise ValueError(f"connector {mech_prop} not found in table connector_TCC of {database}")
        (self.name, self.type, self.d, self.L, self.K_ser, self.cost, self.construction_time,
         steel_kbob, screw_pair) = result[0]

        # screw pair: values of one screw x 2 (stiffness, cost, construction time; steel mass below)
        self.n_screws = 2 if screw_pair == 1 else 1
        self.K_ser = self.n_screws * self.K_ser
        self.cost = self.n_screws * self.cost
        self.construction_time = self.n_screws * self.construction_time

        # steel mass and environmental values per connector
        self.steel_prod_id, self.steel_mass = None, 0.0
        self.GWP, self.UBP, self.graue_energie = 0.0, 0.0, 0.0
        if self.type == "screw":
            self.steel_prod_id = int(steel_prod_id if steel_prod_id is not None else steel_kbob)
            inquiry = ("SELECT DENSITY, Total_GWP, Total_UBP, Graue_Energie FROM products WHERE PRO_ID="
                       + str(self.steel_prod_id))
            cursor.execute(inquiry)
            density, gwp, ubp, ge = cursor.fetchall()[0]
            self.steel_mass = self.n_screws * math.pi * self.d ** 2 / 4 * self.L * float(density)  # [kg/pc]
            self.GWP = self.steel_mass * float(gwp) / 1e3  # [kg CO2-eq/pc], DB value per tonne
            self.UBP = self.steel_mass * per_kg(ubp)  # [UBP/pc], NaN for EPD rows without UBP
            self.graue_energie = self.steel_mass * per_kg(ge)  # [kWh oil-eq/pc]
        connection.close()

    def get_design_values(self):
        return self.K_ser 

#DEFINITIONS OF GEOMETRIC CLASSES (ALSO SPECIFIED FOR DIFFERENT MATERIALS)-----------------------------------------------------------------------------------------------------------------------
#-----------------------------------------------------------------------------------------------------------------------
class Section:
    # contains fundamental section properties like section type weight, resistance and stiffness
    def __init__(self, section_type):
        self.section_type = section_type
        # The following properties are defined in the specific cross-section classes. However, it could make sense to
        # provide them in this more general parent class.
        #
        # properties:
        # self.mu_max = float
        # self.mu_min = float
        # self.vu = float
        # self.qs_class_n = int
        # self.qs_class_p = int
        # self.g0k = float
        # self.ei1 = float
        # self.co2 = float
        # self.cost = float


class SupStrucRectangular(Section):
    # defines cross-section dimensions and has methods to calculate static properties of rectangular,
    # non-cracked sections
    def __init__(self, section_type, b, h, phi=0):  # create a rectangular object
        super().__init__(section_type)
        self.b = b  # width [m]
        self.h = h  # height [m]
        self.a_brutt = self.calc_area()
        self.iy = self.calc_moment_of_inertia()
        self.phi = phi

    def calc_area(self):
        #  in: width b [m], height h [m]
        #  out: area [m^2]
        a_brutt = self.b * self.h
        return a_brutt

    def calc_moment_of_inertia(self):
        #  in: width b [m], height h [m]
        #  out: second moment of inertia Iy [m^4]
        iy = self.b * self.h ** 3 / 12
        return iy

    def calc_strength_elast(self, fy, ty):
        #  in: yielding strength fy [Pa], shear strength ty [Pa]
        #  out: elastic bending resistance mu_el [Nm], elastic shear resistance vu_el [N]
        mu_el = self.iy * fy * 2 / self.h
        vu_el = self.b * self.h * ty / 1.5
        return mu_el, vu_el

    def calc_strength_plast(self, fy, ty):
        #  in: yielding strength fy [Pa], shear strength ty [Pa]
        #  out: plastic bending resistance mu_pl [Nm], plastic shear resistance vu_pl [N]
        mu_pl = self.b * self.h ** 2 * fy / 4
        vu_pl = self.b * self.h * ty
        return mu_pl, vu_pl

    def calc_weight(self, spec_weight):
        #  in: specific weight [N/m^3]
        #  out: weight of cross section per m length [N/m]
        w = spec_weight * self.a_brutt # w: spec_weight
        return w

#........................................................................
class RectangularWood(SupStrucRectangular, Section):
    # defines properties of rectangular, wooden cross-section (Brettstapeldecke)
    def __init__(self, wood_type, b, h, phi=0.6, xi=0.02, ei_b=0.0):  # create a rectangular timber object
        section_type = "wd_rec"
        super().__init__(section_type, b, h, phi)
        self.wood_type = wood_type
        self.phi = wood_type.creep_coef
        mu_el, vu_el = self.calc_strength_elast(wood_type.fmd, wood_type.fvd)
        self.mu_max, self.mu_min = [mu_el, -mu_el]  #Readme: Why is this needed for wood? -> is not needed for wood.
        # However, as the same resistance values should be provided for all cross-sections, I defined them for both
        # directions for wood too
        self.vu_p, self.vu_n = vu_el, vu_el
        self.qs_class_n, self.qs_class_p = [3, 3]  # Required cross-section class: 1:PP, 2:EP, 3:EE
        self.g0k = self.calc_weight(wood_type.weight) # dead weight of cross section [N/m]
        self.g0k_b = self.g0k / self.b  # dead weight of cross section [N/m]
        self.ei1 = self.wood_type.Emmean * self.iy  # elastic stiffness [Nm^2]
        self.co2 = self.a_brutt * self.wood_type.GWP * self.wood_type.density  # [kg_CO2_eq/m]
       
        self.ubp = self.a_brutt * self.wood_type.UBP * self.wood_type.density  # [UBP/m]
        self.graue_energie = self.a_brutt * self.wood_type.graue_energie * self.wood_type.density  # [kWh oil-eq/m]

        self.cost = self.a_brutt * self.wood_type.cost # [CHF] #TODO: Not implemented yet!
        self.ei_b = ei_b  # stiffness perpendicular to direction of span [Nm^2]
        self.xi = xi  # damping factor, preset value see: HBT, Page 47 (higher value for some buildups possible)

    @staticmethod
    def fire_resistance(member):
        bnds = [(0, 240)]   #Randbedingungen für Definition Brand - mind. 0 min max. 240 min
        t0 = 60     #Brandeinwirkungsdauer
        max_t = minimize(RectangularWood.fire_minimizer, t0, args=[member], bounds=bnds)    #Brandwiderstanddauer → maximale Brandeinwirkungszeit
        t_max = max_t.x[0]
        return t_max

    @staticmethod
    def fire_minimizer(t, args):
        member = args[0]
        rem_sec = RectangularWood.remaining_section(member.section, member.fire, t)
        mu_fire = 1.8 * rem_sec.mu_max
        vu_fire = 1.8 * rem_sec.vu_p  # SIA 265 (51)
        qd_fire = member.psi[2] * member.qk + member.gk
        qd_fire_zul = min(mu_fire / (max(member.system.alpha_m) * member.system.l_tot ** 2),
                          vu_fire / (max(member.system.alpha_v) * member.system.l_tot))
        to_opt = abs(qd_fire - qd_fire_zul)
        return to_opt

    @staticmethod
    def remaining_section(section, fire, t=60, dred=0.007):
        betan = section.wood_type.burn_rate
        dcharn = betan * t
        d_ef = dcharn + dred
        h_fire = max(section.h - d_ef * (fire[0] + fire[2]))
        b_fire = max(section.b - d_ef * (fire[1] + fire[3]), 0)
        rem_sec = RectangularWood(section.wood_type, b_fire, h_fire)
        return rem_sec

# ........................................................................
class RectangularConcrete(SupStrucRectangular):
    # defines properties of rectangular, reinforced concrete cross-section
    def __init__(self, concrete_type, rebar_type, b, h, di_xu, s_xu, di_xo, s_xo, di_yu, s_yu, di_yo, s_yo, di_bw=0.0, s_bw=0.15, n_bw=0, phi=2.0,
                 c_nom=0.02, xi=0.0, jnt_srch=0.15):
        # create a rectangular concrete object
        section_type = "rc_rec"
        super().__init__(section_type, b, h)
        self.concrete_type = concrete_type
        self.rebar_type = rebar_type
        self.c_nom = c_nom #Bewehrungsüberdeckung
        self.phi = phi

        #Definition Bewehrung gemäss Eingabe
        self.bw = [[di_xu, s_xu], [di_xo, s_xo], [di_yu, s_yu],[di_yo, s_yo]] #Definition Biegebewehrung 4-Lagig. x-Richtung ist dabei die Haupttragrichtung, di = Durchmesser, s = Abstand, u = untere Lagen (positives Biegemoment), o = obere Lagen (negatives Biegemoment)
        self.bw_bg = [di_bw, s_bw, n_bw] #Definition Querkraftbewehrung

        #Berechnung Rissmoment und statische Höhe
        mr = self.b * self.h ** 2 / 6 * self.concrete_type.fctm  #cracking moment mr = fctm * b*h^2/6 (SIA262:2025, 4.4.1.3)
        self.mr_p, self.mr_n = mr, -mr #mr_p: positives Rissmoment, mr_n: negatives Rissmoment
        [self.d, self.ds] = self.calc_d() #Statische Höhe. d für positive Biegung (untere Lagen), ds für negative Biegung (obere Lagen)

        # Mindestbewehrung für Vermeiden von Sprödbruchversagen mit MRd > Mr
        self.as_min = mr / (0.9 * self.d * self.rebar_type.fsd)  # Mindestbewehrung zur Verhinderung Sprödversagen für Rechteck-QS mit Annäherung z_eff = ca. 0.9*d

        # Durchmesser Mindestbewehrung je Lage, aufgerundet auf den nächsten vorhandenen Durchmesser (BEWEHRUNG_D)
        # Import hier statt oben, weil struct_optimization seinerseits struct_analysis importiert (zirkulärer Import)
        from struct_optimization import BEWEHRUNG_D

        def d_vorhanden(di):
            return min((d for d in BEWEHRUNG_D if d >= di), default=di)

        self.di_xu_min = d_vorhanden(((self.as_min * s_xu * 4) / np.pi) ** 0.5)  # 1. Lage mit Abstand s_xu
        self.di_xo_min = d_vorhanden(((self.as_min * s_xo * 4) / np.pi) ** 0.5)  # 4. Lage mit Abstand s_xo
        self.di_yu_min = d_vorhanden(((self.as_min * s_yu * 4) / np.pi) ** 0.5)  # 2. Lage mit Abstand s_yu
        self.di_yo_min = d_vorhanden(((self.as_min * s_yo * 4) / np.pi) ** 0.5)  # 3. Lage mit Abstand s_yo

        # Update Bewehrungsmatrix: max(8 mm, Mindestbewehrung, Eingabe). Für feste Lagen wird als Eingabe der
        # kleinste vorhandene Durchmesser (8 mm) übergeben, womit max(8 mm, Mindestbewehrung) massgebend ist.
        self.bw[0][0] = max(0.008, self.di_xu_min, di_xu)  # 1. Lage
        self.bw[1][0] = max(0.008, self.di_xo_min, di_xo)  # 4. Lage
        self.bw[2][0] = max(0.008, self.di_yu_min, di_yu)  # 2. Lage
        self.bw[3][0] = max(0.008, self.di_yo_min, di_yo)  # 3. Lage

        # Mindestplattenstärke hmin = 2*cnom + Durchmesser aller 4 Lagen + 32 mm (Grösstkorn)
        self.hmin_c = 2 * c_nom + 0.032 + sum(lage[0] for lage in self.bw)

        #Update Statische Höhe und Rissmoment
        [self.d, self.ds] = self.calc_d() #Statische Höhe. d für positive Biegung (untere Lagen), ds für negative Biegung (obere Lagen)
        mr = self.b * self.h ** 2 / 6 * self.concrete_type.fctm  # cracking moment mr = fctm * b*h^2/6 (SIA262:2025, 4.4.1.3)
        self.mr_p, self.mr_n = mr, -mr  # mr_p: positives Rissmoment, mr_n: negatives Rissmoment

        #Berechnung Traglasten und Eigengewicht
        [self.mu_max, self.x_p, self.as_p, self.qs_class_p] = self.calc_mu('pos') #
        [self.mu_min, self.x_n, self.as_n, self.qs_class_n] = self.calc_mu('neg')
        self.roh, self.rohs = self.as_p / self.d, self.as_n / self.ds #Bewehrungsgehalt für Hauptbewehrungsrichtung x (oben und unten)
        [self.vu_p, self.vu_n, self.as_bw] = self.calc_shear_resistance()
        self.g0k = self.calc_weight(concrete_type.weight) #dead weight of cross section per length [N/m]
        self.g0k_b = self.g0k / self.b # dead weight of cross section per m2 [N/m2]

        #Faktor für Durchbiegung Langzeit, gerissen
        self.Faktor_ger = self.f_w_ger(self.roh, self.rohs, self.phi, self.h, self.d)


        #Gesamte Bewehrungsfläche as_tot: Feldbewehrung nur über 60% des Members und Stützenbewehrung über 40%. Die restlichen Bereiche mit Mindestbewehrung.
        self.a_s_stat = 0.6 * self.as_p + 0.4 * self.as_n + (0.6 + 0.4 + 1 + 1) * self.as_min + self.as_bw  # Abgestuft bei den Momentennullpunkten, Rest mit Asmin
        self.joint_surcharge = jnt_srch  # joint surcharge
        a_s_tot = self.a_s_stat * (1 + self.joint_surcharge)  # rebar area with reinforcement joint surcharge
        #Bewehrungsgehalt Decke (kg Stahl / m3 Beton / m')
        self.Bew_Gehalt = a_s_tot*self.rebar_type.density / (self.h * self.b * 1) # [kg CO2 eq / m3]

        self.co2_rebar = a_s_tot * self.rebar_type.GWP * self.rebar_type.density  # [kg_CO2_eq/m]
        self.co2_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.GWP * self.concrete_type.density  # [kg_CO2_eq/m]
        self.ei1 = self.concrete_type.Ecm * self.iy  # elastic stiffness concrete (uncracked behaviour) [Nm^2]
        self.co2 = (self.co2_rebar + self.co2_concrete)
   
        self.ubp_rebar = a_s_tot * self.rebar_type.UBP * self.rebar_type.density  # [UBP/m]
        self.ubp_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.UBP * self.concrete_type.density  # [UBP/m]
        self.ubp = self.ubp_rebar + self.ubp_concrete
        self.graue_energie_rebar = a_s_tot * self.rebar_type.graue_energie * self.rebar_type.density  # [kWh oil-eq/m]
        self.graue_energie_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.graue_energie * self.concrete_type.density  # [kWh oil-eq/m]
        self.graue_energie = self.graue_energie_rebar + self.graue_energie_concrete

        self.cost = (a_s_tot * self.rebar_type.cost + (self.a_brutt - a_s_tot) * self.concrete_type.cost
                     + self.concrete_type.cost2)
        self.ei_b = self.ei1
        self.xi = xi
        #Biegesteifigkeit gerissen im Feld
        self.ei2 = self.ei1 / self.f_w_ger(self.roh, self.rohs, 0, self.h, self.d)


    def calc_d(self):
        d = self.h - self.c_nom - self.bw_bg[0] - self.bw[0][0] / 2 #Statische Höhe für Positives Biegemoment
        ds = self.h - self.c_nom - self.bw_bg[0] - self.bw[1][0] / 2 #Statische Höhe für Negatives Biegemoment
        if d <= 0 or ds <= 0:
            print("d of ds<=0. Cross-section is not valid")
        return d, ds

    def calc_mu(self, sign='pos'):
        #in: self
        #out: Biegewiderstand mu [Nm], Druckzonenhöhe x [m], Bewehrungsfläche a_s [m2], Querschnittsklasse qs_klasse []
        b = self.b  #Querschnittsbreite
        fsd = self.rebar_type.fsd
        fcd = self.concrete_type.fcd
        if sign == 'pos':
            [mu, x, a_s, qs_klasse] = self.mu_unsigned(self.bw[0][0], self.bw[0][1], self.d, b, fsd, fcd, self.mr_p)
        elif sign == 'neg':
            [mus, x, a_s, qs_klasse] = self.mu_unsigned(self.bw[1][0], self.bw[1][1], self.ds, b, fsd, fcd, self.mr_n)
            mu = -mus
        else:
            [mu, x, a_s, qs_klasse] = [0, 0, 0, 0]
            print("sign of moment resistance has to be 'neg' or 'pos'")
        return mu, x, a_s, qs_klasse

    @staticmethod
    def mu_unsigned(di, s, d, b, fsd, fcd, mr):
        #in: Bewehrungsdurchmesser di, Bewehrungsabstand s, Statische Höhe d, fsd, fcd, mr
        #out: mu, x, a_s, qs_klasse
        # units input: [m, m, m, m, N/m^2, N/m^2]
        a_s = np.pi * di ** 2 / (4 * s) * b  # [m^2]
        omega = a_s * fsd / (d * b * fcd)  # [-]
        mu = a_s * fsd * d * (1 - omega / 2)  # [Nm]
        x = omega * d / 0.85  # [m]
        if x / d <= 0.35 and mu >= mr:
            return mu, x, a_s, 1
        elif x / d <= 0.5 and mu >= mr:
            return mu, x, a_s, 2
        else:  # zero resistance for x/d>0.5
            epsilon = 1.0e-3
            shift = 0.5
            factor = 1 - 0.5 * (1 + 2 / np.pi * np.arctan((x/d - shift) / epsilon)) #irgendein Faktor, um die Funktion richtig auf 0 gehen zu lassen. Ist keine Formel aus irgendeiner Norm o.Ä., hat auch nichts mit der Statik zu tun#
            return factor*mu, x, a_s, 99  # Querschnitt hat ungenügendes Verformungsvermögen

    def calc_shear_resistance(self, d_installation=0.0):
        # in: self
        # out: Querkraftwiderstand positiv vu_p [N], Querkraftwiderstand negativ vu_n [N], Querkraftbewehrung as_bw [m2]

        di = self.bw_bg[0]      # diameter
        s = self.bw_bg[1]       # spacing
        n = self.bw_bg[2]       # number of stirrups per spacing
        fck = self.concrete_type.fck        #SIA 262
        fcd = self.concrete_type.fcd        #SIA 262
        tcd = self.concrete_type.tcd        #SIA 262
        dmax = self.concrete_type.dmax      #dmax in mm
        fsk = self.rebar_type.fsk           #SIA 262
        fsd = self.rebar_type.fsd           #SIA 262
        es = self.rebar_type.Es             #SIA 262
        bw = self.b         #Stegbreite
        d = self.d          #Statische Höhe für positives Biegemoment (untere Lagen)
        ds = self.ds        #Statische Höhe für negatives Biegemoment (obere Lagen)
        x_p = self.x_p      #Druckzonenhöhe positives Biegemoment (obere Querschnittsrand)
        x_n = self.x_n      #Druckzonenhöhe negatives Biegemoment (unterer Querschnittsrand)
        as_bw = self.calc_as_bw(di, n, s, d)
        if d_installation < d / 6: #SIA262, 4.3.3.2.9
            dv_p = d                    #Wirksame statische Höhe für Querkraft entspricht statischer Höhe für positives Biegemoment d (untere Lagen), einbetonierte Leitungen, Einlagen, etc. können vernachlässigt werden, wenn kleiner d/6
        else:
            dv_p = d - d_installation   #Wirksame statische Höhe für Querkraft, , einbetonierte Leitungen, Einlagen, etc. müssen verücksichtigt werden, wenn grösser d/6
        if d_installation < ds / 6:
            dv_n = ds                   #Wirksame statische Höhe für Querkraft
        else:
            dv_n = ds - d_installation  #Wirksame statische Höhe für Querkraft
        vu_p = self.vu_unsigned(bw, di, n, s, as_bw, d, dv_p, x_p, fck, fcd, tcd, fsk, fsd, es, dmax)   #Positiver Querkraftwiderstand [N]
        vu_n = self.vu_unsigned(bw, di, n, s, as_bw, ds, dv_n, x_n, fck, fcd, tcd, fsk, fsd, es, dmax)  #Negativer Querkraftwiederstand [N]
        return vu_p, vu_n, as_bw

    @staticmethod
    def calc_as_bw(di, n, s, d):
        #in: Bewehrungsduchmesser di [m], Anzahl Stäbe n [], Bewehrungsabstand s [m], Statische Höhe d [m]
        #out: Bewehrungsquerschnittsfläche Querkraftbewehrung as_bw [mm2]
        as_bw = np.pi * di ** 2 / 4 * n / s #SIA262(2025) (116), asw = As / s = pi*d^2/4 * n / s
        return as_bw

    @staticmethod
    def vu_unsigned(bw, di, n, s, as_bw, d, dv, x, fck, fcd, tcd, fsk, fsd, es, dmax=32, alpha=np.pi / 4, kc=0.55):
        rohw = as_bw / bw  # SIA 262, Zif. 5.5.2.2
        rohw_min = 0.001 * (fck * 1e-6 / 30) ** 0.5 * 500 / (fsk * 1e-6)  # SIA 262, Zif. 5.5.2.2 Mindestbewehrungsgehalt Bügel für Balken
        s_max = 25*di  # SIA262, Zif. 5.5.2.2 im Balken sind stets Bügel anzuodnen, deren gegenseitiger Abstand 25*dsw (Durchmesser Bewehrungstaebe) nicht übersteigt
        if bw < 0.5:  # SIA262, Zif. 5.5.2.3 für Stegbreiten > 500 mm sind idR mehrschnittige Bügel anzuordnen
            n_min = 2
        else:
            n_min = 4
        if rohw < rohw_min or s > s_max or n < n_min:  # cross-section resistance without stirrups
            ev = 1.5 * fsd / es         #SIA 262
            fck_MPa = fck / 1e6
            kg = max(48 / (16 + dmax * min(1, (60 / (fck_MPa)) ** 2)),
                     1.2)  # SIA 262
            kd = 1 / (1 + ev * d * 1000 * kg)  # SIA 262 #d in mm
            vrd = kd * tcd * dv
            return vrd #Querkraftwiderstand OHNE Querkraftbewehrung SIA 262
        else:  # cross-section resistance with vertical stirrups
            z = d - 0.85 * x / 2
            vrds = as_bw * z * fsd #mit alpha = 45° und cot(alpa) = 1.0
            vrdc = bw * z * kc * fcd * np.sin(alpha) * np.cos(alpha)  # unit of alpha: [rad]
            return min(vrds, vrdc) #Querkraftwiderstand MIT Querkraftbewehrung SIA 262

    @staticmethod
    def f_w_ger(roh, rohs, phi, h, d):
        f = ((1 - 20 * rohs) / (10 * roh ** 0.7)) * (0.75 + 0.1 * phi) * (h / d) ** 3
        return f

    @staticmethod
    def fire_resistance(section):
        # fire resistance of 1-D load-bearing plates according to SIA 262, Tab.16
        c_nom = section.c_nom
        h = section.h
        b = section.b
        if c_nom >= 0.04 and h >= 0.15 and b >= 0.4:
            resistance = 180
        elif c_nom >= 0.03 and h >= 0.12 and b >= 0.3:
            resistance = 120
        elif c_nom >= 0.03 and h >= 0.1 and b >= 0.2:
            resistance = 90
        elif c_nom >= 0.02 and h >= 0.08 and b >= 0.15:
            resistance = 60
        elif c_nom >= 0.02 and h >= 0.06 and b >= 0.1:
            resistance = 30
        else:
            resistance = 0
        return resistance

# ........................................................................
class FlatSlab2D(SupStrucRectangular):
    # defines properties of rectangular, reinforced concrete cross-section
    def __init__(self, concrete_type, rebar_type, b, h, di_xu, s_xu, di_xo, s_xo, di_yu, s_yu, di_yo, s_yo, di_bw=0.0, s_bw=0.15, n_bw=0, phi=2.0,
                 c_nom=0.02, xi=0.0, jnt_srch=0.15):
        # create a rectangular concrete object
        section_type = "rc_rec"
        super().__init__(section_type, b, h)
        self.concrete_type = concrete_type
        self.rebar_type = rebar_type
        self.c_nom = c_nom #Bewehrungsüberdeckung
        self.phi = phi

        #Definition Bewehrung gemäss Eingabe
        self.bw = [[di_xu, s_xu], [di_xo, s_xo], [di_yu, s_yu],[di_yo, s_yo]] #Definition Biegebewehrung 4-Lagig. x-Richtung ist dabei die Haupttragrichtung, di = Durchmesser, s = Abstand, u = untere Lagen (positives Biegemoment), o = obere Lagen (negatives Biegemoment)
        self.bw_bg = [di_bw, s_bw, n_bw] #Definition Querkraftbewehrung
        #Berechnung Rissmoment und statische Höhe
        mr = self.b * self.h ** 2 / 6 * self.concrete_type.fctm  #cracking moment mr = fctm * b*h^2/6 (SIA262:2025, 4.4.1.3)
        self.mr_p, self.mr_n = mr, -mr #mr_p: positives Rissmoment, mr_n: negatives Rissmoment
        [self.d, self.ds, self.dy, self.dsy] = self.calc_d() #Statische Höhe. d für positive Biegung (untere Lagen), ds für negative Biegung (obere Lagen)

        # Mindestbewehrung für Vermeiden von Sprödbruchversagen mit MRd > Mr
        self.as_min = mr / ( 0.9 * self.d * self.rebar_type.fsd)  # Mindestbewehrung zur Verhinderung Sprödversagen für Rechteck-QS mit Annäherung z_eff = ca. 0.9*d

        # Durchmesser Mindestbewehrung für 1. & 4. Lage
        # Durchmesserliste nur einmal definiert (struct_optimization_2D.BEWEHRUNG_D); Import hier statt oben,
        # weil struct_optimization_2D seinerseits struct_analysis importiert (zirkulärer Import)
        from struct_optimization_2D import BEWEHRUNG_D
        self.di_xu_min = ((self.as_min * s_xu * 4) / np.pi) ** 0.5  # 1. Lage mit Abstand s_xu
        self.di_xo_min = ((self.as_min * s_xo * 4) / np.pi) ** 0.5  # 4. Lage mit Abstand s_xo
        self.di_yu_min = ((self.as_min * s_yu * 4) / np.pi) ** 0.5  # 2. Lage mit Abstand s_yu
        self.di_yo_min = ((self.as_min * s_yo * 4) / np.pi) ** 0.5  # 3. Lage mit Abstand s_yo
        
        # aufrunden auf nächsten Realen Bewehrungsdurchmesser
        self.di_xu_min = min((d for d in BEWEHRUNG_D if d >= self.di_xu_min), default=self.di_xu_min) 
        self.di_xo_min = min((d for d in BEWEHRUNG_D if d >= self.di_xo_min), default=self.di_xo_min)
        self.di_yu_min = min((d for d in BEWEHRUNG_D if d >= self.di_yu_min), default=self.di_yu_min)
        self.di_yo_min = min((d for d in BEWEHRUNG_D if d >= self.di_yo_min), default=self.di_yo_min)
        

        # Mindestplattenstärke hmin = 2*cnom + Durchmesser aller 4 Lagen + 32 mm (Grösstkorn)
        self.hmin_c = (2 * self.c_nom + 0.032
                       + max(0.008, self.di_xu_min, self.bw[0][0])  # 1. Lage
                       + max(0.008, self.di_xo_min, self.bw[1][0])  # 2. Lage
                       + max(0.008, self.di_yu_min, self.bw[2][0])  # 3. Lage
                       + max(0.008, self.di_yo_min, self.bw[3][0]))  # 4. Lage

        # Update Bewehrungsmatrix unter Berücksichtigung von Mindestbewehrung und d,min = 8 mm
        self.bw[0][0] = max(0.008, self.di_xu_min, di_xu)  # 1. Lage
        self.bw[1][0] = max(0.008, self.di_xo_min, di_xo)  # 4. Lage
        self.bw[2][0] = max(0.008, self.di_yu_min, di_yu)  # 2. Lage
        self.bw[3][0] = max(0.008, self.di_yo_min, di_yo)  # 3. Lage

        # Berechnung Traglasten und Eigengewicht
        [self.mu_max, self.x_p, self.as_p, self.qs_class_p] = self.calc_mu('x','pos')
        [self.mu_min, self.x_n, self.as_n, self.qs_class_n] = self.calc_mu('x','neg')
        [self.mu_max_y, self.x_p_y, self.as_p_y, self.qs_class_p_y] = self.calc_mu('y', 'pos')
        [self.mu_min_y, self.x_n_y, self.as_n_y, self.qs_class_n_y] = self.calc_mu('y', 'neg')
        self.roh, self.rohs, self.rohy, self.rohsy = self.as_p / self.d, self.as_n / self.ds, self.as_p_y / self.dy, self.as_n_y / self.dsy  #Bewehrungsgehalt für Hauptbewehrungsrichtung x (oben und unten)
        [self.vu_p, self.vu_n, self.as_bw] = self.calc_shear_resistance()
        self.g0k = self.calc_weight(concrete_type.weight) #dead weight of cross section per length [N/m]
        self.g0k_b = self.g0k / self.b # dead weight of cross section per m2 [N/m2]

        #Gesamte Bewehrungsfläche as_tot: Feldbewehrung nur über 60% des Members und Stützenbewehrung über 40%. Die restlichen Bereiche mit Mindestbewehrung.
        #TODO: asy ist so angesetzt, als würde es auch in x-Richtung verlaufen ! solange lx = ly ist es nicht relevant.
        self.a_s_stat = 0.6*self.as_p + 0.4*self.as_n + 0.6*self.as_p_y + 0.4*self.as_n_y + (0.6+0.4+0.6+0.4)*self.as_min +self.as_bw # Abgestuft bei den Momentennullpunkten, Rest mit Asmin
        #self.a_s_stat = max(self.as_p,self.as_min) + max(self.as_n,self.as_min) + max(self.as_p_y,self.as_min) + max(self.as_n_y,self.as_min) + self.as_bw  # rebar area without reinforcement joint surcharge
        self.joint_surcharge = jnt_srch  # joint surcharge
        a_s_tot = self.a_s_stat * (1 + self.joint_surcharge)  # rebar area with reinforcement joint surcharge

        # Bewehrungsgehalt Decke (kg Stahl / m3 Beton / m')
        self.Bew_Gehalt = a_s_tot * self.rebar_type.density / (self.h * self.b * 1) # [kg CO2 eq / m3]

        self.co2_rebar = a_s_tot * self.rebar_type.GWP * self.rebar_type.density  # [kg_CO2_eq/m]
        self.co2_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.GWP * self.concrete_type.density  # [kg_CO2_eq/m]
        self.ei1 = self.concrete_type.Ecm * self.iy  # elastic stiffness concrete (uncracked behaviour) [Nm^2]
        self.co2 = (self.co2_rebar + self.co2_concrete)

        self.ubp_rebar = a_s_tot * self.rebar_type.UBP * self.rebar_type.density  # [UBP/m]
        self.ubp_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.UBP * self.concrete_type.density  # [UBP/m]
        self.ubp = self.ubp_rebar + self.ubp_concrete
        self.graue_energie_rebar = a_s_tot * self.rebar_type.graue_energie * self.rebar_type.density  # [kWh oil-eq/m]
        self.graue_energie_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.graue_energie * self.concrete_type.density  # [kWh oil-eq/m]
        self.graue_energie = self.graue_energie_rebar + self.graue_energie_concrete

        self.cost = (a_s_tot * self.rebar_type.cost + (self.a_brutt - a_s_tot) * self.concrete_type.cost
                     + self.concrete_type.cost2)
        self.ei_b = self.ei1
        self.xi = xi
        self.ei2 = self.ei1 / self.f_w_ger(self.roh, self.rohs, 0, self.h, self.d)

    def calc_d(self):
        d = self.h - self.c_nom - self.bw_bg[0] - self.bw[0][0] / 2 #Statische Höhe für Positives Biegemoment in x-Richtung
        ds = self.h - self.c_nom - self.bw_bg[0] - self.bw[1][0] / 2 #Statische Höhe für Negatives Biegemoment in x-Richtung
        dy = self.h - self.c_nom - self.bw_bg[0] - self.bw[0][0]- self.bw[2][0] / 2  # Statische Höhe für Positives Biegemoment in y-Richtung
        dsy = self.h - self.c_nom - self.bw_bg[0] - self.bw[1][0]- self.bw[3][0] / 2  # Statische Höhe für Negatives Biegemoment in y-Richtung
        if d <= 0 or ds <= 0 or dy<=0 or dsy <=0:
            print("d of ds<=0. Cross-section is not valid")
        return d, ds, dy, dsy

    def calc_mu(self, direction = 'x', sign='pos'):
        #in: self
        #out: Biegewiderstand mu [Nm], Druckzonenhöhe x [m], Bewehrungsfläche a_s [m2], Querschnittsklasse qs_klasse []
        b = self.b  #Querschnittsbreite
        fsd = self.rebar_type.fsd
        fcd = self.concrete_type.fcd
        if direction == 'x' and sign == 'pos':
            [mu, x, a_s, qs_klasse] = self.mu_unsigned(self.bw[0][0], self.bw[0][1], self.d, b, fsd, fcd, self.mr_p)
        elif direction == 'x' and sign == 'neg':
            [mus, x, a_s, qs_klasse] = self.mu_unsigned(self.bw[1][0], self.bw[1][1], self.ds, b, fsd, fcd, self.mr_n)
            mu = -mus
        elif direction == 'y' and sign == 'pos':
            [mu, x, a_s, qs_klasse] = self.mu_unsigned(self.bw[2][0], self.bw[2][1], self.dy, b, fsd, fcd, self.mr_p)
        elif direction == 'y' and sign == 'neg':
            [mus, x, a_s, qs_klasse] = self.mu_unsigned(self.bw[3][0], self.bw[3][1], self.dsy, b, fsd, fcd, self.mr_n)
            mu = -mus
        else:
            [mu, x, a_s, qs_klasse] = [0, 0, 0, 0]
            print("sign of moment resistance has to be 'neg' or 'pos'")
        return mu, x, a_s, qs_klasse

    @staticmethod
    def mu_unsigned(di, s, d, b, fsd, fcd, mr):
        #in: Bewehrungsdurchmesser di, Bewehrungsabstand s, Statische Höhe d, fsd, fcd, mr
        #out: mu, x, a_s, qs_klasse
        # units input: [m, m, m, m, N/m^2, N/m^2]
        a_s = np.pi * di ** 2 / (4 * s) * b  # [m^2]
        omega = a_s * fsd / (d * b * fcd)  # [-]
        mu = a_s * fsd * d * (1 - omega / 2)  # [Nm]
        x = omega * d / 0.85  # [m]
        if x / d <= 0.35 and mu >= mr:
            return mu, x, a_s, 1
        elif x / d <= 0.5 and mu >= mr:
            return mu, x, a_s, 2
        else:  # zero resistance for x/d>0.5
            epsilon = 1.0e-3
            shift = 0.5
            factor = 1 - 0.5 * (1 + 2 / np.pi * np.arctan((x/d - shift) / epsilon)) #irgendein Faktor, um die Funktion richtig auf 0 gehen zu lassen. Ist keine Formel aus irgendeiner Norm o.Ä., hat auch nichts mit der Statik zu tun#
            return factor*mu, x, a_s, 99  # Querschnitt hat ungenügendes Verformungsvermögen

    def calc_shear_resistance(self, d_installation=0.0):
        # in: self
        # out: Querkraftwiderstand positiv vu_p [N], Querkraftwiderstand negativ vu_n [N], Querkraftbewehrung as_bw [m2]

        di = self.bw_bg[0]      # diameter
        s = self.bw_bg[1]       # spacing
        n = self.bw_bg[2]       # number of stirrups per spacing
        fck = self.concrete_type.fck        #SIA 262
        fcd = self.concrete_type.fcd        #SIA 262
        tcd = self.concrete_type.tcd        #SIA 262
        dmax = self.concrete_type.dmax      #dmax in mm
        fsk = self.rebar_type.fsk           #SIA 262
        fsd = self.rebar_type.fsd           #SIA 262
        es = self.rebar_type.Es             #SIA 262
        bw = self.b         #Stegbreite
        d = self.d          #Statische Höhe für positives Biegemoment (untere Lagen)
        ds = self.ds        #Statische Höhe für negatives Biegemoment (obere Lagen)
        x_p = self.x_p      #Druckzonenhöhe positives Biegemoment (obere Querschnittsrand)
        x_n = self.x_n      #Druckzonenhöhe negatives Biegemoment (unterer Querschnittsrand)
        as_bw = self.calc_as_bw(di, n, s, d)
        if d_installation < d / 6: #SIA262, 4.3.3.2.9
            dv_p = d                    #Wirksame statische Höhe für Querkraft entspricht statischer Höhe für positives Biegemoment d (untere Lagen), einbetonierte Leitungen, Einlagen, etc. können vernachlässigt werden, wenn kleiner d/6
        else:
            dv_p = d - d_installation   #Wirksame statische Höhe für Querkraft, , einbetonierte Leitungen, Einlagen, etc. müssen verücksichtigt werden, wenn grösser d/6
        if d_installation < ds / 6:
            dv_n = ds                   #Wirksame statische Höhe für Querkraft
        else:
            dv_n = ds - d_installation  #Wirksame statische Höhe für Querkraft
        vu_p = self.vu_unsigned(bw, di, n, s, as_bw, d, dv_p, x_p, fck, fcd, tcd, fsk, fsd, es, dmax)   #Positiver Querkraftwiderstand [N]
        vu_n = self.vu_unsigned(bw, di, n, s, as_bw, ds, dv_n, x_n, fck, fcd, tcd, fsk, fsd, es, dmax)  #Negativer Querkraftwiederstand [N]
        return vu_p, vu_n, as_bw

    @staticmethod
    def calc_as_bw(di, n, s, d):
        #in: Bewehrungsduchmesser di [m], Anzahl Stäbe n [], Bewehrungsabstand s [m], Statische Höhe d [m]
        #out: Bewehrungsquerschnittsfläche Querkraftbewehrung as_bw [mm2]
        as_bw = np.pi * di ** 2 / 4 * n / s  # SIA262(2025) (116), asw = As / s = pi*d^2/4 * n / s
        return as_bw

    @staticmethod
    def vu_unsigned(bw, di, n, s, as_bw, d, dv, x, fck, fcd, tcd, fsk, fsd, es, dmax=32, alpha=np.pi / 4, kc=0.55):
        rohw = as_bw / bw  # SIA 262, Zif. 5.5.2.2
        rohw_min = 0.001 * (fck * 1e-6 / 30) ** 0.5 * 500 / (fsk * 1e-6)  # SIA 262, Zif. 5.5.2.2 Mindestbewehrungsgehalt Bügel für Balken
        s_max = 25*di  # SIA262, Zif. 5.5.2.2 im Balken sind stets Bügel anzuodnen, deren gegenseitiger Abstand 25*dsw (Durchmesser Bewehrungstaebe) nicht übersteigt
        if bw < 0.5:  # SIA262, Zif. 5.5.2.3 für Stegbreiten > 500 mm sind idR mehrschnittige Bügel anzuordnen
            n_min = 2
        else:
            n_min = 4
        if rohw < rohw_min or s > s_max or n < n_min:  # cross-section resistance without stirrups
            ev = 1.5 * fsd / es         #SIA 262
            fck_MPa = fck/1e6
            kg = max(48 / (16 + dmax * min(1, (60 / (fck_MPa)) ** 2)),
                     1.2)  # SIA 262
            kd = 1 / (1 + ev * d*1000 * kg)  #SIA 262 #d in mm
            vrd = kd * tcd * dv
            return vrd #Querkraftwiderstand OHNE Querkraftbewehrung SIA 262
        else:  # cross-section resistance with vertical stirrups
            z = d - 0.85 * x / 2
            vrds = as_bw * z * fsd #mit alpha = 45° und cot(alpa) = 1.0
            vrdc = bw * z * kc * fcd * np.sin(alpha) * np.cos(alpha)  # unit of alpha: [rad]
            return min(vrds, vrdc) #Querkraftwiderstand MIT Querkraftbewehrung SIA 262

    @staticmethod
    def f_w_ger(roh, rohs, phi, h, d):
        f = (1 - 20 * rohs) / (10 * roh ** 0.7) * (0.75 + 0.1 * phi) * (h / d) ** 3
        return f

    @staticmethod
    def fire_resistance(section):
        # fire resistance of 1-D load-bearing plates according to SIA 262, Tab.16
        c_nom = section.c_nom
        h = section.h
        b = section.b
        if c_nom >= 0.04 and h >= 0.15 and b >= 0.4:
            resistance = 180
        elif c_nom >= 0.03 and h >= 0.12 and b >= 0.3:
            resistance = 120
        elif c_nom >= 0.03 and h >= 0.1 and b >= 0.2:
            resistance = 90
        elif c_nom >= 0.02 and h >= 0.08 and b >= 0.15:
            resistance = 60
        elif c_nom >= 0.02 and h >= 0.06 and b >= 0.1:
            resistance = 30
        else:
            resistance = 0
        return resistance

#-----------------------------------------------------------------------------------------------------------------------
#-----------------------------------------------------------------------------------------------------------------------
class SupStrucRibbedConcrete(Section):
    def __init__(self, section_type, b, b_w, h, h_f, l0, phi=0):
        super().__init__(section_type)
        self.b = b              # flange width [m] (Abstand Rippenachse-Rippenachse)
        self.b_w = b_w          # web width [m]
        self.h = h              # total height [m]
        self.h_f = h_f          # flange height [m]
        self.h_w = h - h_f      # web height [m]
        self.l0 = l0            # Abstand Momentennullpunkte [m] #ACHTUNG l0 ist abhängig vom statischen System
        self.b_eff = self.calc_beff()               #Effective width [m]
        self.a_brutt = self.calc_area()             #Bruttoquerschnittsfläche [m2]
        self.z_s = self.calc_center_of_gravity()    #center of gravity [m]
        self.iy = self.calc_moment_of_inertia()     #moment of inertia [m4]
        self.w = self.calc_weight()                 #Eigengenlast QS pro Laufmeter [N/m]
        self.phi = phi                              #Kriechzahl

    def calc_area(self):
        # in: width b and bw [m], height h and h_f[m]
        # out: area [m2]
        a_brutt = self.b * self.h_f + self.b_w * (self.h - self.h_f)
        return a_brutt

    def calc_beff(self):
        # in: width b [m], bw [m], l_0 [m] #ACHTUNG: l0 ist abhängig von statischem System
        # out: effective width b_eff
        l_0 = self.l0
        b_eff_i = 0.2 * (self.b - self.b_w) / 2 + 0.1 * l_0  # SIA 262, 4.1.3.3.2 (20)
        if b_eff_i > 0.2 * l_0:
            b_eff_i = 0.2 * l_0
        else:
            pass
        b_eff = 2 * b_eff_i + self.b_w  # SIA 262, 4.1.3.3.2 (19)
        if b_eff > self.b:
            b_eff = self.b
        else:
            pass
        return b_eff

    def calc_center_of_gravity(self):
        # in: Geometry effective width b_eff [m], slab height h_f [m], rib width b_w [m], rib height h_w [m]
        # out: center of gravity z_s [m], z = 0: OK Slab
        z_s = (self.b_eff * self.h_f ** 2 / 2 + self.b_w * self.h_w * (self.h_f +self.h_w/2)) / (
                    self.b_eff * self.h_f + self.b_w * self.h_w)
        return z_s

    def calc_moment_of_inertia(self):
        # in: Geometry effective width b_eff [m], slab height h_f [m], rib width b_w [m], rib height h_w [m], center of gravity z_s [m]
        # out: moment of inertia I_y [m^4]
        i_01 = self.b_eff * self.h_f ** 3 / 12
        as_01 = self.b_eff * self.h_f * abs(self.z_s - self.h_f / 2) ** 2
        i_02 = self.b_w * self.h_w ** 3 / 12
        as_02 = self.b_w * self.h_w * abs(self.z_s - (self.h_f + self.h_w/2)) ** 2
        iy = i_01 + i_02 + as_01 + as_02
        return iy

    #def calc_strength_elast(self, fy, ty):
    #def calc_strength_plast(self, fy, ty):

    def calc_weight(self,
                    spec_weight=25):  #README: Spec-Weight muss automatisch aus Tabelle eingelesen werden können! Ergänzen!
        #  in: specific weight [N/m^3]
        #  out: weight of cross section per m length [N/m]
        w = spec_weight * self.a_brutt
        return w


#.....................................................................................
class RibbedConcrete(SupStrucRibbedConcrete):
    #defines properties of a rectangular, reinforced concrete section
    #di_x_w, n_x_w = diameter and number of longitudinal reinforcement in rib
    def __init__(self, concrete_type, rebar_type, l0, b, b_w, h, h_f, di_xu, s_xu, di_xo, s_xo, di_x_w, n_x_w,
                 di_pb_bw, s_pb_bw, n_pb_bw=2, n_lagen=1,
                 phi=2.0, c_nom=0.02, xi=0.03, jnt_srch=0.15):
        section_type = "rc_rib"
        super().__init__(section_type, b, b_w, h, h_f, l0, phi)
        self.concrete_type = concrete_type
        self.rebar_type = rebar_type
        self.c_nom = c_nom

        # Definition Bewehrung für Initial-QS
        self.bw = [[di_xu, s_xu], [di_xo, s_xo]]  # Slab reinforcement in Hauptrichtung (1. & 4. Lage)
        self.bw_bg = [0, 0.15, 2]  # Allow for no slab shear reinforcement
        self.bw_r = [di_x_w, n_x_w, n_lagen]  # Longitudinal reinforcement in rib: Diameter, total number, number of layers
        self.bw_bg_r = [di_pb_bw, s_pb_bw, n_pb_bw]  # Shear reinforcement in rib

        #Rissmoment und statische Höhe für Platte und Plattenbalken
        #Rissmoment der Platte pro 1 m Breite statt pro Rippenabstand b (vorher: self.b * self.h_f ** 2 / 6),
        # weil die Plattenbewehrung (Durchmesser, Abstand s) und mu (calc_mu, b = 1) pro Laufmeter gelten.
        # Vorher war die Mindestbewehrung der Platte um den Faktor b zu gross.
        mr_slab = 1.0 * self.h_f ** 2 / 6  * self.concrete_type.fctm  # Platte (Slab) cracking moment (SIA262:2025, 4.4.1.3: mr = fctm * bh^2/6)
        mr_pb = self.iy / (self.h - self.z_s) * self.concrete_type.fctm  # Plattenbalken (PB) cracking moment (SIA262:2025, 4.4.1.3: mr = fctm * bh^2/6)
        self.mr_p, self.mr_n = mr_slab, -mr_slab
        self.mr_pb_p = mr_pb
        self.mr_pb_n = -mr_pb

        # Platte (slab): Mindestbewehrung für Vermeiden von Sprödbruchversagen mit MRd > Mr
        self.as_min = mr_slab / (0.8 * self.h_f * self.rebar_type.fsd)  # Mindestbewehrung zur Verhinderung Sprödversagen für Rechteck-QS mit Annäherung z_eff = ca. 0.8*h
        self.di_xu_min = ((self.as_min * s_xu * 4) / np.pi) ** 0.5  # 1. Lage mit Abstand s_xu
        self.di_xo_min = ((self.as_min * s_xo * 4) / np.pi) ** 0.5  # 4. Lage mit Abstand s_xo

        # Platte (slab): Mindestplattenstärke hmin = 2*cnom + Durchmesser aller 4 Lagen + 32 mm (Grösstkorn)
        self.hmin_c = (2 * self.c_nom + 0.032
                       + max(0.008, self.di_xu_min, self.bw[0][0])  # 1. Lage
                       + max(0.008, self.di_xo_min, self.bw[1][0])  # 4. Lage
                       + max(0.008, self.di_xu_min)  # 2. Lage analog 1. Lage
                       + max(0.008, self.di_xo_min))  # 3. Lage analog 4. Lage


        #Mindestbreite Steg
        self.b_w_min_c = (2 * self.c_nom +               # 2 * Überdeckung
                          0.032 * (self.bw_r[1]-1)       # (n-1) * Grösstkorn zwischen Bew.-Stäben in Längsrichtung
                          + 2 * self.bw_bg_r[0]          # 2 * Bügeldurchmesser
                          + self.bw_r[0] * self.bw_r[1]  # n * Durchmesser
                          )
        self.b_w_min_c2 = (2 * self.c_nom +  # 2 * Überdeckung
                           0.032 * (math.ceil(
                    self.bw_r[1] / 2) - 1)  # (n/2-1) * Grösstkorn zwischen Bew.-Stäben in Längsrichtung
                           + 2 * self.bw_bg_r[0]  # 2 * Bügeldurchmesser
                           + self.bw_r[0] * math.ceil(self.bw_r[1] / 2)  #   Durchmesser * n/2
                           )

        # Platte (slab): Update Bewehrungsmatrix unter Berücksichtigung von Mindestbewehrung und d,min = 8 mm
        self.bw[0][0] = max(0.008, self.di_xu_min, di_xu)  # 1. Lage
        self.bw[1][0] = max(0.008, self.di_xo_min, di_xo)  # 4. Lage

        #Update Statische Höhe
        [self.d, self.ds, self.d_PB, self.ds_PB] = self.calc_d()

        #Berechnung Statische Höhe, Mu (Biegewiderstand charak.) und Bew.-Gehalt für Platte (Slab) & Plattenbalken
        [self.mu_max_slab, self.x_p, self.as_p, self.qs_class_p_slab] = self.calc_mu('pos')
        [self.mu_min_slab, self.x_n, self.as_n, self.qs_class_n_slab] = self.calc_mu('neg')
        [self.mu_max, self.x_PB_p, self.as_PB_p, self.qs_class_p] = self.calc_mu_pb('pos')
        [self.mu_min, self.x_PB_n, self.as_PB_n, self.qs_class_n] = self.calc_mu_pb('neg')
        self.roh_slab = self.as_p / self.d

        #Berechnung Geometrischer Bewehrungsgehalt roh für PB (aus Hausübung 02, Stahlbeton II)
        self.roh  = 0.85 * (self.concrete_type.fcd/self.rebar_type.fsd) * (self.x_PB_p/self.d_PB)
        self.rohs = 0.85 * (self.concrete_type.fcd/self.rebar_type.fsd) * (self.x_PB_n/self.ds_PB)

        # Faktor für Durchbiegung Langzeit, gerissen
        self.Faktor_ger = self.f_w_ger(self.roh, self.rohs, self.phi, self.h, self.d_PB)


        # Berechnung Vu (Querkraftwiderstand charak.) für Platte (Slab) & Plattenbalken
        [self.vu_p, self.vu_n, self.as_bw] = self.calc_shear_resistance('Platte')  #Platte "Querrichtung"
        [self.vu_PB_p, self.vu_PB_n, self.as_PB_bw] = self.calc_shear_resistance('Plattenbalken')  #Rippe Plattenbalken "Längsrichtung"
        #Bewehrung Rippen vs. Mindestebewehrung nach SIA262_2025, Formel (116)
        # SIA 262:2025, Formel (116): rho_w = (A_sw/s) / min(b_w; 400 mm).
        # as_PB_bw ist bereits A_sw/s [m2/m]. Die frueher enthaltene Division durch 0.9*d gehoert
        # nicht zur Formel; sie machte rho_w dimensionsbehaftet und bei d < 0.9 m zu gross, sodass
        # die Unterschreitung der Mindestbewehrung zu selten gemeldet wurde.
        # Die Begrenzung von b_w auf 400 mm ist nach Norm zulaessig.
        self.rohw = self.as_PB_bw / min(self.b_w, 0.4)
        self.rohw_min = 0.001 * (self.concrete_type.fck * 1e-6 / 30) ** 0.5 * 500 / (self.rebar_type.fsk * 1e-6)  # Formel (116) mit fck und fyk in MPa

        self.g0k = self.calc_weight(concrete_type.weight) #Eigenlast QS pro Länge in [N/m']
        self.g0k_b = self.g0k / self.b  #Eigenlast QS geteilt durch Rippenabstand  b -> Eigenlast QS pro m2 [N/m2]

        # Gesamte Bewehrungsfläche as_tot inkl. Mindestbewehrung für Bewehrung in y-Richtung in Platte
        self.as_Platte = (self.as_p + self.as_n)* self.b * 1 * 2 # [m3]
        self.as_Rippe_bg = (np.pi * self.bw_bg_r[0]**2 /4)* 2 * (self.h + self.b_w) / self.bw_bg_r[1] # [m3]
        self.as_Rippe_x = self.as_PB_p * 1 # [m3}
        self.as_stat_2 = self.as_Platte + self.as_Rippe_bg + self.as_Rippe_x #[m3]
        self.a_s_stat = self.as_p + self.as_n + self.as_bw + self.as_PB_p + self.as_PB_n + (np.pi * self.bw_bg_r[0]**2 /4)* 2 * (self.h + self.b_w)/self.bw_bg_r[1]# rebar area without reinforcement joint surcharge

        #TODO: Achtung - es fehlt die Spreizbewehrung
        self.joint_surcharge = jnt_srch
        #Division durch b entfernt (vorher: ... / (self.b * 1)). a_s_tot gilt pro Rippe und Laufmeter, gleich
        # wie a_brutt; durch b wird erst unten geteilt (co2, ubp, graue_energie). Vorher wurde zweimal durch b geteilt:
        # CO2 der Bewehrung und Bewehrungsgehalt waren um den Faktor b zu klein.
        a_s_tot = self.as_stat_2 * (1 + self.joint_surcharge)  # [m3/m'] pro Rippe

        # Bewehrungsgehalt Decke (kg Stahl / m3 Beton / m')
        self.Bew_Gehalt = a_s_tot * self.rebar_type.density / (self.h_w * self.b_w + self.h_f * self.b) # [kg CO2 eq / m3]

        self.co2_rebar = a_s_tot * self.rebar_type.GWP * self.rebar_type.density/self.b  # [kg_CO2_eq/m2]
        self.co2_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.GWP * self.concrete_type.density /self.b # [kg_CO2_eq/m2]
        self.ei1 = self.concrete_type.Ecm * self.iy  # elastic stiffness concrete (uncracked behaviour) [Nm^2]
        self.co2 = (self.co2_rebar + self.co2_concrete) #[kgCO2_eq/m2]
        

        self.ubp_rebar = a_s_tot * self.rebar_type.UBP * self.rebar_type.density/self.b  # [UBP/m2]
        self.ubp_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.UBP * self.concrete_type.density /self.b  # [UBP/m2]
        self.ubp = self.ubp_rebar + self.ubp_concrete
        self.graue_energie_rebar = a_s_tot * self.rebar_type.graue_energie * self.rebar_type.density/self.b  # [kWh oil-eq/m2]
        self.graue_energie_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.graue_energie * self.concrete_type.density /self.b  # [kWh oil-eq/m2]
        self.graue_energie = self.graue_energie_rebar + self.graue_energie_concrete

        self.cost = (a_s_tot * self.rebar_type.cost + (self.a_brutt - a_s_tot) * self.concrete_type.cost
                     + self.concrete_type.cost2)
        self.ei_b = self.ei1  #!!!!!!!ANPASSEN AUF PB  --- stimmt doch so als ungerissene Steifigkeit?
        self.xi = xi
        self.ei2 = self.ei1 / self.f_w_ger(self.roh, self.rohs, 0, self.h, self.d_PB)  #!!!!!ANPASSEN AUF PB

    def calc_d(self):
        d = self.h_f - self.c_nom - self.bw[0][0] / 2  # Statische Höhe 1. Lage Platte
        ds = self.h_f - self.c_nom - self.bw[1][0] / 2  # Statische Höhe 4. Lage Platte
        if self.bw_r[2]==1: # Fall einlagige Hauptbiegebewehrung im Steg
            d_PB = self.h - self.c_nom - self.bw_bg_r[0] - self.bw_r[  0] / 2
            ds_PB = self.h - self.h_f / 2  # Mittlere statische Höhe azûf Mitte Platte (obere Lagen unter Zug)
        elif self.bw_r[2]==2: # Fall zweilagige Hauptbiegebewehrung im Steg
            d_PB = self.h - self.c_nom - self.bw_bg_r[0] - self.bw_r[0] * 3 / 2 - self.c_nom
            ds_PB = self.h - self.h_f / 2  # Mittlere statische Höhe azûf Mitte Platte (obere Lagen unter Zug)
        return d, ds, d_PB, ds_PB

    #Slab = Platte in Querrichtung. ACHTUNG: DURCHLAUFWIRKUNG MUSS NOCH IMPLEMENTIERT WERDEN!
    #Kann man die Berechnung der Platte zusammenführen mit Rectangular Concrete?

    def calc_mu(self, sign='pos'):
        # calculates moment resistence of slab
        b = 1
        fsd = self.rebar_type.fsd
        fcd = self.concrete_type.fcd
        if sign == 'pos':
            [mu, x, a_s, qs_klasse] = self.mu_unsigned(self.bw[0][0], self.bw[0][1], self.d, b, fsd, fcd, self.mr_p)
        elif sign == 'neg':
            [mus, x, a_s, qs_klasse] = self.mu_unsigned(self.bw[1][0], self.bw[1][1], self.ds, b, fsd, fcd, self.mr_n)
            mu = -mus
        else:
            [mu, x, a_s, qs_klasse] = [0, 0, 0, 0]
            print("sign of moment resistance has to be 'neg' or 'pos'")

        return mu, x, a_s, qs_klasse

    def calc_mu_pb(self, sign='pos'):
        # calculates moment resistence of Plattenbalken = PB
        fsd = self.rebar_type.fsd
        fcd = self.concrete_type.fcd
        if sign == 'pos':
            [mu_PB, x, a_s, qs_klasse] = self.mu_unsigned_PB(self.bw_r[0], self.bw_r[1], self.d_PB, self.b_eff,
                                                             self.h_f, fsd, fcd, self.mr_pb_p)
        elif sign == 'neg':
            [mus_PB, x, a_s, qs_klasse] = self.mu_unsigned_4l(self.bw[1][0], self.bw[1][1],self.bw[0][0],self.bw[0][1], self.ds_PB, self.b_w, fsd, fcd,
                                                           self.mr_pb_n)
            mu_PB = - mus_PB
        else:
            [mu_PB, x, a_s, qs_klasse] = [0, 0, 0, 0]
            print("sign of moment resistance has to be 'neg' or 'pos'")

        return mu_PB, x, a_s, qs_klasse

    @staticmethod
    def mu_unsigned(di, s,  d, b, fsd, fcd, mr):
        # units input: [m, m, m, m, N/m^2, N/m^2]
        a_s = np.pi * di ** 2 / (4 * s) * b  # [m^2]
        omega = a_s * fsd / (d * b * fcd)  # [-]
        mu = a_s * fsd * d * (1 - omega / 2)  # [Nm]
        x = omega * d / 0.85  # [m]
        if x / d <= 0.35 and mu >= mr:
            return mu, x, a_s, 1
        elif x / d <= 0.5 and mu >= mr:
            return mu, x, a_s, 2
        else:
            return mu, x, a_s, 99  # Querschnitt hat ungenügendes Verformungsvermögen

    @staticmethod
    def mu_unsigned_4l(diO, sO, diU, sU, d, b, fsd, fcd, mr):
        # units input: [m, m, m, m, N/m^2, N/m^2]
        a_s = np.pi * diO ** 2 / (4 * sO) * b +  np.pi * diU ** 2 / (4 * sU) * b # [m^2]
        omega = a_s * fsd / (d * b * fcd) # [-]
        mu = a_s * fsd * d * (1 - omega / 2)  # [Nm]
        x = omega * d / 0.85  # [m]
        if x / d <= 0.35 and mu >= mr:
            return mu, x, a_s, 1
        elif x / d <= 0.5 and mu >= mr:
            return mu, x, a_s, 2
        else:
            return mu, x, a_s, 99  # Querschnitt hat ungenügendes Verformungsvermögen

    @staticmethod
    def mu_unsigned_PB(di, n, d, b, h_f, fsd, fcd, mr):
        a_s = np.pi * di ** 2 / 4 * n  # [m^2]
        omega = a_s * fsd / (d * b * fcd)  #[-]
        mu_PB = a_s * fsd * d * (1 - omega / 2)  # [Nm]
        x = omega * d / 0.85
        if x > h_f:
            #print("Druckzonenhöhe > Plattenhöhe")
            mu_PB = 0
            return mu_PB, x, a_s, 99
        else:
            pass

        if x / d <= 0.35 and mu_PB >= mr:
            return mu_PB, x, a_s, 1
        elif x / d <= 0.5 and mu_PB >= mr:
            return mu_PB, x, a_s, 2
        else:
            return mu_PB, x, a_s, 99  # Querschnitt hat ungenügendes Verformungsvermögen

    def calc_shear_resistance(self, bauteil='Platte', d_installation=0.0):
        # calculates shear resistance with d
        di_r = self.bw_bg_r[0]  # diameter
        s_r = self.bw_bg_r[1]  # spacing
        n_r = self.bw_bg_r[2]  # number of stirrups per spacing
        fck = self.concrete_type.fck
        fcd = self.concrete_type.fcd
        tcd = self.concrete_type.tcd
        dmax = self.concrete_type.dmax  # dmax in mm
        fsk = self.rebar_type.fsk
        fsd = self.rebar_type.fsd
        es = self.rebar_type.Es
        bw = self.b
        b_w = self.b_w
        d, d_PB = self.d, self.d_PB
        ds, ds_PB = self.ds, self.ds_PB
        x_p, x_PB_p = self.x_p, self.x_PB_p
        x_n, x_PB_n = self.x_n, self.x_PB_n
        as_bw = 0
        #Berechnung Bew.-fläche Bügel in Rippen
        as_PB_bw = np.pi * di_r ** 2 / 4 * n_r / s_r #Bewehrungsfläche Bügel in Rippen [mm2/mm']

        if bauteil == 'Platte':
            if d_installation < d / 6:  #SIA 262 4.3.3.2.8
                dv_p = d
            else:
                dv_p = d - d_installation
            if d_installation < ds / 6:
                dv_n = ds
            else:
                dv_n = ds - d_installation

            vu_p = self.vu_unsigned(bw, as_bw, d, dv_p, x_p, fck, fcd, tcd, fsk, fsd, es, dmax)
            vu_n = self.vu_unsigned(bw, as_bw, ds, dv_n, x_n, fck, fcd, tcd, fsk, fsd, es, dmax)

            return vu_p, vu_n, as_bw

        else:
            if d_installation < d_PB / 6:  #SIA 262 4.3.3.2.8
                dv_PB_p = d_PB
            else:
                dv_PB_p = d_PB - d_installation
            if d_installation < ds_PB / 6:
                dv_PB_n = ds_PB
            else:
                dv_PB_n = ds_PB - d_installation

            vu_PB_p = self.vu_unsigned(b_w, as_PB_bw, d_PB, dv_PB_p, x_PB_p, fck, fcd, tcd, fsk, fsd, es, dmax)
            vu_PB_n = self.vu_unsigned(b_w, as_PB_bw, ds_PB, dv_PB_n, x_PB_n, fck, fcd, tcd, fsk, fsd, es, dmax)
            return vu_PB_p, vu_PB_n, as_PB_bw

    @staticmethod
    def vu_unsigned(bw, as_bw, d, dv, x, fck, fcd, tcd, fsk, fsd, es, dmax=32, alpha=np.pi / 4, kc=0.55):
        if as_bw == 0:  # cross-section without stirrups
            ev = 1.5 * fsd / es  # SIA 262, 4.3.3.2.2, (39)
            fck_MPa = fck/1e6
            kg = max(48 / (16 + dmax * min(1, (60 / (fck_MPa)) ** 2)),
                     1.2)  # SIA 262
            kd = 1 / (1 + ev * d*1000 * kg)  #SIA 262 #d in mm
            vrd = kd * tcd * dv  # SIA 262, 4.3.3.2.1, (35)
            return vrd
        else:  # cross-section with vertical stirrups
            z = d - 0.85 * x / 2
            vrds = as_bw * z * fsd / np.tan(alpha)  # SIA 262, 4.3.3.4.3, (43)
            vrdc = bw * z * kc * fcd * np.sin(alpha) * np.cos(alpha)  # unit of alpha: [rad]    # SIA 262, 4.3.3.4.6, (45)
            rohw = as_bw / bw  # SIA 262:2025, (116); as_bw ist A_sw/s
            rohw_min = 0.001 * (fck * 1e-6 / 30) ** 0.5 * 500 / (fsk * 1e-6) #Formel mit fck und fyk in MPa
            if rohw < rohw_min:
                print("minimal reinforcement ratio of stirrups is lower than required according to SIA 262:2025, (116)")
            return min(vrds, vrdc)

    #ÜBERNOMMEN VON RECHTECK-QS, NICHT ANGEPASST
    @staticmethod
    #SIA 262, 4.4.3.2.5: Annahme für den vollständig gerissenen Zustand
    def f_w_ger(roh, rohs, phi, h, d):
        f = ((1 - 20 * rohs) / (10 * roh ** 0.7)) * (0.75 + 0.1 * phi) * (h / d) ** 3
        return f

    @staticmethod
    def fire_resistance(section):
        # fire resistance of 1-D load-bearing plates according to SIA 262, Tab.16
        c_nom = section.c_nom
        h = section.h
        b = section.b
        if c_nom >= 0.04 and h >= 0.15 and b >= 0.4:
            resistance = 180
        elif c_nom >= 0.03 and h >= 0.12 and b >= 0.3:
            resistance = 120
        elif c_nom >= 0.03 and h >= 0.1 and b >= 0.2:
            resistance = 90
        elif c_nom >= 0.02 and h >= 0.08 and b >= 0.15:
            resistance = 60
        elif c_nom >= 0.02 and h >= 0.06 and b >= 0.1:
            resistance = 30
        else:
            resistance = 0
        return resistance


# .....................................................................................
class SupStrucRibWood(Section):
    def __init__(self, section_type, bw, h, b, t2, t3, n, n_inf):
        super().__init__(section_type)
        self.bw = bw  # rib width [m]
        self.h = h  # rib height [m]
        self.b = b  # spacing between ribs [m]
        self.t2 = t2  # slab height bottom flange [m]
        self.t3 = t3  # slab height top flange [m]
        self.bc_ef = self.calc_bef('comp') + bw  # Effective width top flange compression [m] -> b3
        self.bt_ef = self.calc_bef('tens') + bw  # Effective width bottom flange tension [m] -> b2
        self.a_brutt = self.calc_area() #Bruttoquerschnittsfläche [m2] (QS zwischen zwei Rippen, Abstand a)
        self.n = n
        self.n_inf = n_inf
        self.z_s = self.calc_center_of_gravity(self.n)
        self.z_s_inf = self.calc_center_of_gravity(self.n_inf)
        self.iy, self.iy_inf = self.calc_moment_of_inertia()
        self.w = self.calc_weight() #Eigenlast QS pro Laufmeter [N/m']

    def calc_area(self):
        # in: width bw (Stegbreite) and b (Stegabstand) [m], height h and h_f[m]
        # out: area [m2]
        a_brutt = self.bw * self.h + self.b * (self.t2 + self.t3)  #Bruttoquerschnittsfläche [m2]
        return a_brutt

    def calc_bef(self, sign='comp' ):
        # in: width bw and b [m], Abstand Momentennullpunkte l_0 [m]
        # out: effective width b_eff
        l_0 = self.l0
        if sign == 'comp':
            b_ef_schub = 0.1 * l_0 #SIA265, Tab. 17 für BSP (für OSB Wäre es 0.15 * l)
            b_ef_beulen = 20 * self.t3  #SIA265, Tab. 17 für BSP (Faser parallel  falls Fasern rechtwinklig zu Stegen wären, gilt: 25*ti
            #Die Berechnung für alle Beplankungen mit 0.1*l und 20*ti ist konservativ. Es wird nicht unterschieden je nach Spannrichtung.
            b_ef = min(b_ef_schub, b_ef_beulen, self.b - self.bw)
            return b_ef
        else:
            b_ef_schub = 0.1 * l_0
            b_ef = min(b_ef_schub, self.b - self.bw)
            return b_ef

    def calc_center_of_gravity(self, n):
        # in: Geometry effective width bw, h, t2, b_ef_t, t3, b_ef_c including Wertigkeit n
        # out: center of gravity z_s [m], z=0: Oberkante obere Beplankung
        z_s1 = self.t3 + self.h/2
        z_s2 = self.t3 + self.h + self.t2/2
        z_s3 = self.t3/2
        a1 = n[0]*self.bw*self.h
        a2 = n[1]*self.bt_ef * self.t2
        a3 = n[2]*self.bc_ef * self.t3
        z_s = ((a1 *z_s1 + a2 * z_s2 + a3 * z_s3) / (a1 + a2 + a3))
        return z_s

    def calc_moment_of_inertia(self):
        # in: Geometry bw, h, t2, bt_ef, t3, bc_ef, zs
        # out: moment of inertia I_y [m^4]

        #z=0: Oberkante obere Beplankung
        z_s1 = self.t3 + self.h/2
        z_s2 = self.t3 + self.h + self.t2/2
        z_s3 = self.t3/2

        i_1 = self.n[0] * self.bw * self.h ** 3 / 12                           #Iys(QS1)
        as_1 = self.n[0] * self.bw * self.h * abs(self.z_s - z_s1) ** 2        #Steiner Anteil (QS1)
        i_2 = self.n[1] * self.bt_ef * self.t2 ** 3 / 12                       #Iys(QS2)
        as_2 = self.n[1] * self.bt_ef * self.t2 * abs(self.z_s - z_s2) ** 2    #Steiner Anteil (QS2)
        i_3 = self.n[2] * self.bc_ef * self.t3 ** 3 / 12                       #Iys(QS3)
        as_3 = self.n[2] * self.bc_ef * self.t3 * abs(self.z_s - z_s3) ** 2    #Steiner Anteil (QS3)
        iy = i_1 + as_1 + i_2 + as_2 + i_3 + as_3
        i_1_inf = self.n_inf[0] * self.bw * self.h ** 3 / 12
        as_1_inf = self.n_inf[0] * self.bw * self.h * abs(self.z_s_inf - z_s1) ** 2
        i_2_inf = self.n_inf[1] * self.bt_ef * self.t2 ** 3 / 12
        as_2_inf = self.n_inf[1] * self.bt_ef * self.t2 * abs(self.z_s_inf - z_s2) ** 2
        i_3_inf = self.n_inf[2] * self.bc_ef * self.t3 ** 3 / 12
        as_3_inf = self.n_inf[2] * self.bc_ef * self.t3 * abs(self.z_s_inf - z_s3) ** 2
        iy_inf = i_1_inf + as_1_inf + i_2_inf + as_2_inf + i_3_inf + as_3_inf
        return iy, iy_inf

    #     #def calc_strength_elast(self, fy, ty):
    #     #def calc_strength_plast(self, fy, ty):

    def calc_weight(self, spec_weight=5):
        #  in: specific weight [N/m^3]
        #  out: weight of cross section per m length [N/m]
        w = spec_weight * self.a_brutt
        return w

#................................................................
class RibWood(SupStrucRibWood):
    # defines properties of ribbed timber slab = "Hohlkastendecke" → box beam floor or "Ripendecke" = → joist floor
    def __init__(self, wood_type_1, wood_type_2, wood_type_3, l0, bw, h, b, t2, t3, phi_1=0.6, phi_2=0.6, phi_3=0.6,
                 xi=0.03, ei_b=0.0):  # create a rectangular timber object
        section_type = "wd_rib"
        self.wood_type_1 = wood_type_1 #Steg mit Mech_Prop aus Datenbank

        self.wood_type_2 = wood_type_2  # Beplankung unten (unter Zug), t2 = 0.027 (wird nicht varriert)
        self.dsp_2 = self.dsp_props_tension()  # DSP-Bemessungswerte aus HBT (ersetzen Werte aus mech_prop Datenbank)

        self.wood_type_3 = wood_type_3  # Beplankung oben (unter Druck), t3 = [0.027, 0.04] -> jeweils beide Optionen werden gerechnet für Optimierung
        self.dsp_3 = self.dsp_props_compression(t3)  # DSP-Bemessungswerte aus HBT(ersetzen Werte aus mech_prop Datenbank)


        self.phi_1 = phi_1
        self.phi_2 = phi_2
        self.phi_3 = phi_3
        self.phi = phi_1

        self.l0 = l0

        n, n_inf = self.calc_n()
        super().__init__(section_type, bw, h, b, t2, t3, n, n_inf)

        self.mu1_rand_u, self.mu1_rand_o, self.mu2_rand_u, self.mu2_rand_o, self.mu3_rand_u, self.mu3_rand_o = self.calc_mu()
        #print(f"mu1_rand_u, muq_rand_o, mu2_rand_u, mu2_rand_o, mu3_rand_u, mu3_rand_o = {mu1_rand_u/1000:.2f}, {mu1_rand_o/1000:.2f}, {mu2_rand_u/1000:.2f}, {mu2_rand_o/1000:.2f}, {mu3_rand_u/1000:.2f}, {mu3_rand_o/1000:.2f}")
        mu_el = min(self.mu1_rand_u, self.mu1_rand_o, self.mu2_rand_u, self.mu2_rand_o, self.mu3_rand_u, self.mu3_rand_o)
        self.mu_max, self.mu_min = [mu_el, 0]

        vu_el = self.calc_vu()     #vereinfachte  Berechnung, nur Steg wirkt mit
        self.vu_1_mitte, self.vu_2_fuge, self.vu_3_fuge = self.calc_vu_detail()
        #massgebender Querkraftwiderstand: Minimum aus vereinfachtem Rippennachweis und Nachweis Schub in den Fugen (Steg-Beplankung)
        vu_el =  min(vu_el, self.vu_1_mitte, self.vu_2_fuge, self.vu_3_fuge)
        self.vu_p, self.vu_n = vu_el, vu_el


        self.qs_class_n, self.qs_class_p = [3, 3]  # Required cross-section class: 1:=PP, 2:EP, 3:EE
        self.g0k = self.calc_weight(wood_type_1.weight) # Eigenlast QS pro Laufmeter [N/m]
        self.g0k_b = self.g0k / self.b  #Eigenlast QS geteilt durch Rippenabstand b -> Eigenlast QS pro m2 [N/m2]
        self.ei1 = self.wood_type_1.Emmean * self.iy  # elastic stiffness [Nm^2], Zeitpunkt t = 0

        self.co2 = (self.bw * self.h * self.wood_type_1.GWP * self.wood_type_1.density) / self.b + 1 * self.t2 * self.wood_type_2.GWP * self.wood_type_2.density + 1 * self.t3 * self.wood_type_3.GWP * self.wood_type_3.density # [kg_CO2_eq/m2]

        self.ubp = (self.bw * self.h * self.wood_type_1.UBP * self.wood_type_1.density) / self.b + 1 * self.t2 * self.wood_type_2.UBP * self.wood_type_2.density + 1 * self.t3 * self.wood_type_3.UBP * self.wood_type_3.density  # [UBP/m2]
        self.graue_energie = (self.bw * self.h * self.wood_type_1.graue_energie * self.wood_type_1.density) / self.b + 1 * self.t2 * self.wood_type_2.graue_energie * self.wood_type_2.density + 1 * self.t3 * self.wood_type_3.graue_energie * self.wood_type_3.density  # [kWh oil-eq/m2]
        
        self.cost = self.bw * self.h / self.b * self.wood_type_1.cost + 1 * self.t2 * self.wood_type_2.cost + 1 * self.t3  * self.wood_type_3.cost #[CHF/m2]
        self.ei_b = ei_b  # stiffness perpendicular to direction of span
        self.xi = xi  # damping factor, preset value for builddup with "Schwimmendem Estrich" see: HBT, Page 47

    @staticmethod
    def dsp_props_tension():
        # DSP-Festigkeitswerte für Beplankung unten (Zuggurt) gemäss HBT, für t > 20 bis 30 mm
        return dict(Emmean=8200000000,  # Plattenbeanspruchung parallel: Em,0,mean = 8200 N/mm2
                    fvd=1000000,  # Schubfestigkeit DSP mit fvd = 1.0 N/mm2
                    fmd=5500000)  # Scheibenbeanspruchung parallel: ft0d = 5.5 N/mm2 (Beplankung unter Zug)

    @staticmethod
    def dsp_props_compression(t3):
        # DSP-Festigkeitswerte für Beplankung oben (Druckgurt) gemäss HBT, abhängig von Plattendicke t3
        if 0.03 < t3 <= 0.042: #Wert aus HBT für t > 30 bis 42mm
            return dict(Emmean=7600000000,  # Plattenbeanspruchung parallel: Em,0,mean = 7600 N/mm2 (Beplankung unter Druck)
                        fvd=750000,  # Rollschubfestigkeit DSP mit fr0d = 0.75 N/mm2
                        fmd=6200000)  # Scheibenbeanspruchung parallel: fc0d = 6.2 N/mm2 (Beplankung unter Druck)
        else: #Wert aus HBT für t >20 bis 30mm
            return dict(Emmean=8200000000,  #Plattenbeanspruchung parallel: Em,0,mean = 8200 N/mm2 (Beplankung unter Druck)
                        fvd=1000000,  # Rollschubfestigkeit DSP mit fr0d = 1.0 N/mm2 (aus HBT für DSP mit t >20 bis 30 mm)
                        fmd=9800000)  # Scheibenbeanspruchung parallel: fc0d = 9.8 N/mm2 (Beplankung unter Druck

    def calc_n(self):
        #Die Beplankung wird durch Biegedruck bzw. Biegezug parallel zur Faserrichtung der Decklagen beanpsrucht.
        n1 = self.wood_type_1.Emmean / self.wood_type_1.Emmean          # Wertigkeit Rippe
        n2 = self.dsp_2['Emmean'] / self.wood_type_1.Emmean  # Wertigkeit Beplankung unten
        n3 = self.dsp_3['Emmean'] / self.wood_type_1.Emmean  # Wertigkeit Beplankung oben
        n = [n1, n2, n3]
        n1_inf = (self.wood_type_1.Emmean / (1 + self.phi_1)) / (
                self.wood_type_1.Emmean / (1 + self.phi_1))  # Wertigkeit Rippe t=inf
        n2_inf = (self.dsp_2['Emmean'] / (1 + self.phi_2)) / (
                self.wood_type_1.Emmean / (1 + self.phi_1))  # Wertigkeit Beplankung unten t=inf
        n3_inf = (self.dsp_3['Emmean'] / (1 + self.phi_3)) / (
                self.wood_type_1.Emmean / (1 + self.phi_1))  # Wertigkeit Beplankung oben t=inf
        n_inf = [n1_inf, n2_inf, n3_inf]
        return n, n_inf

    def calc_mu(self):
        #Nachweise nach SIA 5.3.5 Tafelelemente (Biegeelemente)-----#TODO PRÜFEN

        fy1 = self.wood_type_1.fmd
        fy2 = self.dsp_2['fmd']
        fy3 = self.dsp_3['fmd']

        #Biegewiderstand Steg (1) (Rand oben und unten)
        mu1_rand_o = min(self.mu_unsigned(fy1, self.iy, (self.z_s - self.t3), self.n[0]),  # z = zs -t3
                       self.mu_unsigned(fy1, self.iy_inf, (self.z_s_inf - self.t3), self.n_inf[0]))
        mu1_rand_u = min(self.mu_unsigned(fy1, self.iy, (self.h + self.t3 - self.z_s), self.n[0]),  # z = h + t3 -zs
                       self.mu_unsigned(fy1, self.iy_inf,(self.h + self.t3 - self.z_s_inf), self.n_inf[0]))

        # Biegewidersatnd Flanch unten (2) (Rand oben und unten)
        mu2_rand_o = min(self.mu_unsigned(fy2, self.iy, (self.t3 + self.h - self.z_s ), self.n[1]),  # z = t3 + h - zs
                         self.mu_unsigned(fy2, self.iy_inf, (self.t3 + self.h - self.z_s_inf ), self.n_inf[1]))
        mu2_rand_u = min(self.mu_unsigned(fy2, self.iy, (self.t3 + self.h + self.t2- self.z_s ), self.n[1]),  # z = t3 + h + t2 - zs
                         self.mu_unsigned(fy2, self.iy_inf, (self.t3 + self.h + self.t2- self.z_s_inf ), self.n_inf[1]))

        # Biegewiderstand Flanch oben (3) (Rand oben und unten)
        mu3_rand_o = min(self.mu_unsigned(fy3, self.iy, self.z_s, self.n[2]),  # z = zs
                         self.mu_unsigned(fy3, self.iy_inf, self.z_s_inf, self.n_inf[2]))
        mu3_rand_u = min(self.mu_unsigned(fy3, self.iy, (self.z_s - self.t3), self.n[2]),  # z = zs -t3
                         self.mu_unsigned(fy3, self.iy_inf, (self.z_s_inf - self.t3), self.n_inf[2]))
        return mu1_rand_u, mu1_rand_o, mu2_rand_u, mu2_rand_o, mu3_rand_u, mu3_rand_o

    @staticmethod
    def mu_unsigned(fy, iy, z, n):
        mu = fy * iy / z / n
        return mu

    def calc_vu(self): #Querkraftwiderstand vereinfacht nur mit Widerstand Steg
        #Steg
        ty1 = self.wood_type_1.fvd
        vu_1 = ty1 * self.bw * self.h / 1.5  #Widerstand Steg (nur Rippe angesetzt)
        return vu_1

    def calc_vu_detail(self): #Querkraftwiderstand im Detail inkl. Schubnachweis in Fuge
        # Statisches Moment in Fuge Steg-Beplankung oben (3)
        Sy3 = self.n[2] * (self.z_s - self.t3 / 2) * self.t3 * self.bc_ef
        # Statisches Moment in der Schwerachse (zs), HBT: tmax
        Sy1 = Sy3 + self.n[0] * (self.z_s - self.t3)**2 / 2 * self.bw
        # Statisches Moment  in Fuge Steg-Beplankung unten (2)
        Sy2 = self.n[1] * (self.t3 + self.h + self.t2/2 - self.z_s) * self.t2 * self.bt_ef

        ty1 = self.wood_type_1.fvd
        vu_1_mitte = ty1 * self.bw * self.iy / Sy1  #Widerstand in der Schwerachse
        ty2 = self.dsp_2['fvd']
        vu_2_fuge = ty2 * self.bw * self.iy / Sy2  # Widerstand in Beplankung unten (2) bei der Fuge Steg-Beplankung

        ty3 = self.dsp_3['fvd']
        vu_3_fuge = ty3 * self.bw * self.iy / Sy3  #Widerstand in Beplankung oben (3) bei der Fuge Steg-Beplankung

        return vu_1_mitte, vu_2_fuge, vu_3_fuge



#TODO: Aktueller Stand wird kein Abbrand des Hohlkastenquerschnitts berechnet, die Schichtdicken werden gem. Lignum so gewählt, dass der Abbrand nicht Bemessen werden muss.
#TODO: Folgende Zeilen müssen angepasst werden, wenn ein anderes Prinzip gewählt wird.
    @staticmethod
    def fire_resistance(section):
         #bnds = [(0, 240)]
         #t0 = 60
         #max_t = minimize(RectangularWood.fire_minimizer, t0, args=[member], bounds=bnds)
         #t_max = max_t.x[0]
        # LLICHECK (27.11.2026, not changed): t2, t3, h are in [m] but compared with [mm] limits (t2 >= 50 ...)
        # -> always resistance = 0; 'b' is undefined (bw?), only not crashing because t2 >= 26 is never true;
        # the if-chain overwrites 90/60 with 30/0 (if/elif order). wd_rib fire is switched off in the optimizer.
        t2 = section.t2
        t3 = section.t3
        bw = section.bw
        h = section.h
        if t2 >= 50: #and b > ? and h > ? and t3 >= ?
            resistance = 90
        if t2 >= 26 and b > 60 and h > 180 and t3 >= 27:
            resistance = 60
        if t2 >= 10: #and b > ? and h > ? and t3 >= ?
            resistance = 30
        else:
            resistance = 0
        return resistance

    # @staticmethod
    # def fire_minimizer(t, args):
    #     member = args[0]
    #     rem_sec = RectangularWood.remaining_section(member.section, member.fire, t)
    #     mu_fire = 1.8 * rem_sec.mu_max
    #     vu_fire = 1.8 * rem_sec.vu_p  # SIA 265 (51)
    #     qd_fire = member.psi[2] * member.qk + member.gk
    #     qd_fire_zul = min(mu_fire / (max(member.system.alpha_m) * member.system.l_tot ** 2),
    #                           vu_fire / (max(member.system.alpha_v) * member.system.l_tot))
    #     to_opt = abs(qd_fire - qd_fire_zul)
    #     return to_opt
    #
    #     staticmethod
    # def remaining_section(section, fire, t=60, dred=0.007):
    #     betan = section.wood_type.burn_rate
    #     dcharn = betan * t
    #     d_ef = dcharn + dred
    #     h_fire = max(section.h - d_ef * (fire[0] + fire[2]))
    #     b_fire = max(section.b - d_ef * (fire[1] + fire[3]), 0)
    #     rem_sec = RectangularWood(section.wood_type, b_fire, h_fire)
    #     return rem_sec

#................................................................
class SupStrucTCC(Section): #takes the geometric parameters of the TCC cross-section as input parameters and calculates the geometric cross-sectional values
    def __init__(self, section_type, a_ribs, h_c, h_w, b_w, d, l0):
        super().__init__(section_type)
        self.a_ribs = a_ribs  # spacing of timber beams [m]  
        self.h_c = h_c  # height of concrete layer [m]
        self.h_w = h_w  # height of timber beam [m]
        self.d = d  # thickness of formwork [m]
        self.h = h_c + h_w + d  # total height of cross section
        self.b_w = b_w  # width of timber beam [m]
        self.l0 = l0  # distance between moment zero points in span direction [m] -> CKECK IF ADAPTS TO STATIC SYSTEM LATER
        self.b_ceff = self.calc_beff(a_ribs, b_w, l0)  # effective width of concrete layer [m]
        self.A_w = self.calc_area(h_w, b_w)  # area of timber beam [m^2]
        self.A_c = self.calc_area(h_c, self.b_ceff)  # area of concrete layer according to effective width [m^2]
        self.I_yw = self.calc_moment_of_inertia(h_w, b_w)  # moment of inertia of timber beam [m^4]
        self.I_yc = self.calc_moment_of_inertia(h_c, self.b_ceff)  # moment of inertia of concrete layer according to effective width [m^4]
        self.w = 0.0 

    def calc_beff(self, a_ribs, b_w, l0):
        # in: spacing of timber beams [m], width of timber beam [m]
        # out: effective width of concrete layer according to SIA 262 [m]
        b_effi = min(0.2*(a_ribs-b_w)/2+0.1*l0, 0.2*l0) 
        b_ceff = min(2*b_effi + b_w, a_ribs)
        return b_ceff
    
    def calc_area(self, h, b):
        # in: height of layer [m], width of layer [m]
        # out: area of layer [m^2]
        A = h * b
        return A
    
    def calc_moment_of_inertia(self, h, b):
        # in: height of layer [m], width of layer [m]
        # out: moment of inertia of layer [m^4]
        I_y = b * h**3 / 12
        return I_y
    
    def calc_weight(self, wood_material, concrete_material, rebar_material=None, wood_volume=None,
                    concrete_volume=None, reinforcement_volume=0.0):
        # out: product-specific TCC weight per floor area [N/m2]
        wood_volume = self.A_w / self.a_ribs if wood_volume is None else max(wood_volume, 0.0)
        concrete_volume = self.h_c if concrete_volume is None else max(concrete_volume, 0.0)
        rebar_weight = 0.0 
        if rebar_material is not None:
            rebar_weight = rebar_material.specific_weight * max(reinforcement_volume, 0.0)
        return (
            wood_material.specific_weight * wood_volume
            + concrete_material.specific_weight * concrete_volume
            + rebar_weight
        )

class TCC(SupStrucTCC):
    def __init__(self, concrete_type, rebar_type, wood_type, connector_type, s, a_ribs, h_c, h_w, b_w, d, l0, xi=0.025,
                 phi_c=None):
        section_type = "tcc"
        super().__init__(section_type, a_ribs, h_c, h_w, b_w, d, l0)
        # phi_c: creep coefficient of the concrete layer. None -> DB column material_prop.creep_coef_tcc (2.5,
        # lower value of CEN/TS 19103 Tab. 7.1, as SDSD_Bieg), not the general creep_coef (2.0). Explicit value
        # overrides the DB (e.g. sensitivity checks).
        if phi_c is None:
            phi_c = getattr(concrete_type, "creep_coef_tcc", None)
            if phi_c is None:
                raise ValueError(f"no creep_coef_tcc for concrete {concrete_type.mech_prop} in the database "
                                 "(column exists since database_261127.db); pass phi_c explicitly")
        self.phi_c = float(phi_c)
        self.concrete_type = concrete_type
        self.rebar_type = rebar_type
        self.wood_type = wood_type
        self.connector_type = connector_type
        self.qs_class_n, self.qs_class_p = [3, 3] 

        self.s = s  # spacing of connectors [m]
        self.gamma_ULS, self.gamma_SLS, self.psi_ULS, self.psi_SLS = self.calc_gamma()
        # Reinforcement: one mesh Ø6 @ 150 laid in the middle of the concrete layer (h_c/2),
        # two orthogonal bar directions. Defined before calc_mu(), which uses rebar_d / rebar_s.
        self.rebar_d = 0.006 # Only one rebar size -> only field moment counts
        self.rebar_s = 0.150
        self.rebar_layers = 2

        self.EI_ULS, self.EI_SLS, self.a_ULS, self.a_SLS = self.calc_EIeff()
        self.Mu_checks = self.calc_mu()  # {check point: [M_R ULS_0, M_R ULS_fin]} [Nm/m']
        # TEMPORARY until calc_qk_zul_gzt combines per check point (step 2): governing M_R per stiffness state
        self.Mu = np.array([min(m[i] for m in self.Mu_checks.values()) for i in range(2)])  # [Nm/m']
        self.Vu = self.calc_vu() #N/m'
        self.crack_control = self.calc_crack_control()  # report only (cracking, bare slab, min. reinforcement)

        self.rebar_volume = self.calc_tcc_rebar_volume_per_area(self.rebar_d, self.rebar_s, self.rebar_layers) # m^3/m^2
        wood_volume = self.d + self.A_w / self.a_ribs           # m^3/m^2
        concrete_volume = max(self.h_c - self.rebar_volume, 0.0)    # m^3/m^2
        connector_gwp = getattr(self.connector_type, "GWP", 0.0) / (self.s * self.a_ribs) 
        self.volume_wood = wood_volume
        self.volume_concrete = concrete_volume
        self.volume_reinforcement = self.rebar_volume
        self.co2_wood = wood_volume * self.wood_type.GWP * self.wood_type.density
        self.co2_concrete = concrete_volume * self.concrete_type.GWP * self.concrete_type.density
        self.co2_rebar = self.rebar_volume * self.rebar_type.GWP * self.rebar_type.density
        self.co2_connector = connector_gwp
        # INCOMPLETE (27.11.2026): cost and construction_time currently contain ONLY the connectors (Cost,
        # T_construction from sheet connector_TCC, source SDSD_Bieg). Material cost / construction time are 0 in
        # this repo (Cost column empty, construction_time = 0 in the material classes) -> not comparable with other
        # sections, not used in any evaluation.
        self.cost_wood = wood_volume * self.wood_type.cost
        self.cost_concrete = concrete_volume * self.concrete_type.cost
        self.cost_rebar = self.rebar_volume * self.rebar_type.cost
        self.cost_connector = self.connector_type.cost / (self.s * self.a_ribs)
        self.co2 = self.co2_wood + self.co2_concrete + self.co2_rebar + self.co2_connector  # [kg_CO2_eq/m2]
        self.cost = self.cost_connector + self.cost_wood + self.cost_concrete + self.cost_rebar  # [CHF/m2]
        self.construction_time = (self.connector_type.construction_time / (self.s * self.a_ribs)
                                  + wood_volume * self.wood_type.construction_time
                                  + concrete_volume * self.concrete_type.construction_time
                                  + self.rebar_volume * self.rebar_type.construction_time)  # [h/m2]
        self.g0k = self.calc_weight(
            self.wood_type,
            self.concrete_type,
            self.rebar_type,
            wood_volume,
            concrete_volume,
            self.rebar_volume,
        )
        self.w = self.g0k
        # All TCC values (EI, Mu, Vu, g0k, co2) are per 1 m of slab width. Member1D in this repo multiplies area
        # loads with section.b and divides stiffness/mass by section.b, so b = 1 m keeps the units consistent.
        self.b = 1.0  # [m]
        self.g0k_b = self.g0k / self.b  # [N/m2]
        self.ubp = (wood_volume * self.wood_type.UBP * self.wood_type.density
                    + concrete_volume * self.concrete_type.UBP * self.concrete_type.density
                    + self.rebar_volume * self.rebar_type.UBP * self.rebar_type.density
                    + self.connector_type.UBP / (self.s * self.a_ribs))  # [UBP/m2]
        self.graue_energie = (wood_volume * self.wood_type.graue_energie * self.wood_type.density
                              + concrete_volume * self.concrete_type.graue_energie * self.concrete_type.density
                              + self.rebar_volume * self.rebar_type.graue_energie * self.rebar_type.density
                              + self.connector_type.graue_energie / (self.s * self.a_ribs))  # [kWh oil-eq/m2]
        self.ei1 = self.EI_SLS[0]  # elastic stiffness at t=0 for SLS checks
        self.xi = xi # given by Default
        self.ei_b = self.concrete_type.Ecm * self.h_c**3 / 12  # stiffness perpendicular to direction of span per m witdh
        self.phi = 1 #dummy that is not used, but needed that nothing crashes
        
        # Positive capacities (dummy values)
        self.mu_max = float("nan")
        self.vu_p = float("nan")
        # Negative capacities (Never used, just here to prevent crashes)
        self.mu_min = 0.0
        self.vu_n = 0.0

        self.variant = "flat" if self.b_w >= self.a_ribs else "ribs"  # flat slab or ribs (fire sides, plot)
        self.h_installation = self.get_h_installation() # height available for installation of services. In case of box beam floor, this is the web height.
        # Define string as plot label that names connector type and fixed geometric parameters of TCC for plotting purposes
        #self.plot_label = f"TCC: {connector_type.name}, b_w={b_w}m, a_ribs={a_ribs}, s={s}m, d={d}m"
    @staticmethod
    def calc_tcc_rebar_volume_per_area(di=0.006, spacing=0.150, n_layers=2): 
        # one slab of 1x1 = bxb
        # number of rebars i = b/s
        # out: n_layers * (A*b*i/b^2) [m^3/m^2]
        return n_layers * np.pi * di ** 2 / 4 / spacing

    def get_h_installation(self):
        if self.b_w == self.a_ribs: #Solid slab
            c_nom_tcc = 0.02  # [m] SIA 262 4.3.10.6.1 Tabelle 16
            return max(self.h_c - c_nom_tcc*2,0) 
        else: #Ribbed slab
            return self.h_w
    
    def calc_gamma(self):
        # Initialize array for gamma values at different time points
        gamma_ULS = np.zeros(2) #gamma_ULS[0] for t=0, gamma_ULS[1] for t=infty
        gamma_SLS = np.zeros(2) #gamma_SLS[0] for t=0, gamma_SLS[1] for t=infty

        # Initialize 2x3 array for psi values at different time points for concrete, wood, and connector for ULS
        psi_ULS = np.zeros((2, 3)) # Rows: 0 for t=0, 1 for t=infty; Columns: 0 for concrete, 1 for wood, 2 for connector
        # Initialize 2x3 array for psi values at different time points for concrete, wood, and connector for SLS
        psi_SLS = np.zeros((2, 3)) # Rows: 0 for t=0, 1 for t=infty; Columns: 0 for concrete, 1 for wood, 2 for connector

        # All psi at t=0 are 0 #CHECK before "are 1"
        psi_ULS[0, :] = 0
        psi_SLS[0, :] = 0

        # K_u / K_ser: screws 2/3; notches (kerve) K_u = K_ser (DIN CEN/TS 19103, 10.3.4.2 (1), Gl. (10.12))
        k_u = 2/3 if self.connector_type.type == "screw" else 1.0

        # t_0
        gamma_ULS[0] = 1 / (1 + np.pi**2 * self.concrete_type.Ecm * self.A_c * self.s / (self.connector_type.K_ser * k_u * self.l0**2))
        gamma_SLS[0] = 1 / (1 + np.pi**2 * self.concrete_type.Ecm * self.A_c * self.s / (self.connector_type.K_ser * self.l0**2))

        # Note: there is also an easier verfication process documented in the Lignum Holzbautabellen S.78
        # Precompute common terms for interpolation
        # wood_type.kdef is set in Wood from the DB column creep_coef; phi_c is a TCC argument (see __init__)
        # psi_conc at t=infty acc. to CEN/TS 19103, Table 7.1 -> see psi_conc_infty()

        # ULS
        # psi t=infty
        psi_ULS[1, 0] = self.psi_conc_infty(gamma_ULS[0], self.phi_c, self.wood_type.kdef)  # psi t=infty for concrete
        psi_ULS[1, 1] = psi_ULS[1, 2] = 1 # psi t=infty for wood and connector
        # Calculate gamma ULS at t=infty
        E_c_ULSinfty = self.concrete_type.Ecm / (1 + psi_ULS[1, 0] * self.phi_c)
        K_ULSinfty = self.connector_type.K_ser * k_u / (1 + psi_ULS[1, 2] * self.wood_type.kdef * 2)    # k'_def = 2*k_def -> wood_type.kdef = k_def (Was wood_type.phi before)
        gamma_ULS[1] = 1 / (1 + np.pi**2 * E_c_ULSinfty * self.A_c * self.s / (K_ULSinfty * self.l0**2)) # gamma ULS at t=infty

        # SLS
        # psi t=infty
        psi_SLS[1, 0] = self.psi_conc_infty(gamma_SLS[0], self.phi_c, self.wood_type.kdef)  # psi t=infty for concrete
        psi_SLS[1, 1] = psi_SLS[1, 2] = 1 # psi t=infty for wood and connector
        # Calculate gamma SLS at t=infty
        E_c_SLSinfty = self.concrete_type.Ecm / (1 + psi_SLS[1, 0] * self.phi_c)
        K_SLSinfty = self.connector_type.K_ser / (1 + psi_SLS[1, 2] * self.wood_type.kdef * 2)
        gamma_SLS[1] = 1 / (1 + np.pi**2 * E_c_SLSinfty * self.A_c * self.s / (K_SLSinfty * self.l0**2)) # gamma SLS at t=infty

        #gamma must be between 0...1
        gamma_ULS = np.clip(gamma_ULS, 0.0001, 1)
        gamma_SLS = np.clip(gamma_SLS, 0.0001, 1)

        return gamma_ULS, gamma_SLS, psi_ULS, psi_SLS
    

    @staticmethod
    def psi_conc_infty(gamma_1, phi_c, kdef):
        # Creep modification factor of the concrete for t=infty acc. to CEN/TS 19103, Table 7.1
        # (slab systems b_tim = b_conc and beam systems b_conc,ef/b_tim > 5), gamma_1 = gamma at t = 0.
        # Table values for phi = 2.5 and 3.5 and k_def = 0.6 and 0.8, linear interpolation (footnote a).
        # Fixed 27.11.2026: the version taken from SDSD_Bieg had the phi end points swapped (it returned the
        # phi = 3.5 row for phi = 2.5).
        # Outside 2.5 <= phi_c <= 3.5 / 0.6 <= kdef <= 0.8 the interpolation is extrapolated (not covered by the TS).
        psi_25_06 = 2.0 - 0.5 * gamma_1 ** 1.9   # phi = 2.5, k_def = 0.6
        psi_25_08 = 1.8 - 0.3 * gamma_1 ** 2.5   # phi = 2.5, k_def = 0.8
        psi_35_06 = 2.6 - 0.8 * gamma_1 ** 2     # phi = 3.5, k_def = 0.6
        psi_35_08 = 2.3 - 0.5 * gamma_1 ** 2.6   # phi = 3.5, k_def = 0.8
        r_phi = (phi_c - 2.5) / (3.5 - 2.5)
        r_kdef = (kdef - 0.6) / (0.8 - 0.6)  # k_def of the timber (EN 1995-1-1; service class 1: 0.6)
        psi_06 = psi_25_06 + (psi_35_06 - psi_25_06) * r_phi
        psi_08 = psi_25_08 + (psi_35_08 - psi_25_08) * r_phi
        return psi_06 + (psi_08 - psi_06) * r_kdef

    def calc_EIeff(self):
        # Initialize arrays for effective stiffness at ULS and SLS
        EI_ULS = np.zeros(2) #EI_ULS[0] for t=0, EI_ULS[1] for t=infty
        EI_SLS = np.zeros(2) #EI_SLS[0] for t=0, EI_SLS[1] for t=infty
        # Initialize 2x2 array for a_i values at ULS and SLS
        a_ULS = np.zeros((2, 2)) #Rows for t=0, t=infty, Columns for concrete and wood 
        a_SLS = np.zeros((2, 2)) #Rows for t=0, t=infty, Columns for concrete and wood 

        # Calculate lever arms (a_i) & effective stiffness (EI) for ULS at different time points i
        for i in range(2):  # Only t=0 and t=infty
            Ec = self.concrete_type.Ecm/(1+self.psi_ULS[i,0]*self.phi_c) 
            Ew = self.wood_type.Emmean/(1+self.psi_ULS[i,1]*self.wood_type.kdef)
            a_ULS[i, 1] = (self.gamma_ULS[i] * Ec * self.A_c*((self.h_c+self.h_w)/2+self.d)) / ((self.gamma_ULS[i] * Ec * self.A_c + Ew * self.A_w)) #a_wood at ULS
            a_ULS[i, 0] = ((self.h_c+self.h_w)/2 + self.d) - a_ULS[i,1] #a_concrete at ULS
            EI_ULS[i] += Ec*(self.I_yc + self.gamma_ULS[i]*self.A_c*a_ULS[i,0]**2)/self.a_ribs #divide by a_ribs to get per m of total width
            EI_ULS[i] += Ew*(self.I_yw + self.A_w*a_ULS[i,1]**2)/self.a_ribs #divide by a_ribs to get per m of total width

        # Calculate lever arms (a_i) & effective stiffness (EI) for SLS at different time points i
        for i in range(2):  # Only t=0 and t=infty
            Ec = self.concrete_type.Ecm/(1+self.psi_SLS[i,0]*self.phi_c) #Ec,0 or Ec,infty 
            Ew = self.wood_type.Emmean/(1+self.psi_SLS[i,1]*self.wood_type.kdef) #Ew,0 or Ew,infty 
            a_SLS[i, 1] = (self.gamma_SLS[i] * Ec * self.A_c*((self.h_c+self.h_w)/2+self.d)) / ((self.gamma_SLS[i] * Ec * self.A_c + Ew * self.A_w)) #a_wood at SLS
            a_SLS[i, 0] = ((self.h_c+self.h_w)/2 + self.d) - a_SLS[i,1] #a_concrete at SLS
            EI_SLS[i] += Ec*(self.I_yc + self.gamma_SLS[i]*self.A_c*a_SLS[i,0]**2)/self.a_ribs #divide by a_ribs to get per m of total width
            EI_SLS[i] += Ew*(self.I_yw + self.A_w*a_SLS[i,1]**2)/self.a_ribs #divide by a_ribs to get per m of total width          
        
        return EI_ULS, EI_SLS, a_ULS, a_SLS
    
    def calc_cracked_cs_props(self, i, h_c, d):
        # Cross-section properties (gamma method) with cracked concrete, for ONE ULS stiffness state:
        # only the load-bearing (compressed) concrete height h_c counts, the cracked zone below is added to the gap d
        # (CEN/TS 19103, 7.1.1(9)&10)). Same formulas as calc_gamma / calc_EIeff, but h_c and d are inputs.
        # Uncracked section: h_c = self.h_c, d = self.d (gives exactly gamma_ULS, a_ULS, EI_ULS).
        # in:  i = 0: ULS_0 (t=0), i = 1: ULS_fin (t=infty); h_c = load-bearing concrete height [m];
        #      d = gap between concrete and timber (formwork + cracked zone) [m]
        # out: Ec, Ew [Pa], gamma_c [-], a_c, a_w [m], EI [Nm^2/m]
        # Creep factors psi_ULS are taken from the uncracked section (calc_gamma).
        Ec = self.concrete_type.Ecm / (1 + self.psi_ULS[i, 0] * self.phi_c)
        Ew = self.wood_type.Emmean / (1 + self.psi_ULS[i, 1] * self.wood_type.kdef)
        k_u = 2/3 if self.connector_type.type == "screw" else 1.0   # K_u/K_ser: screws 2/3, notches 1 (TS 10.3.4.2)
        K = self.connector_type.K_ser * k_u / (1 + self.psi_ULS[i, 2] * self.wood_type.kdef * 2)  # k'_def = 2*k_def

        A_c = self.calc_area(h_c, self.b_ceff)
        I_c = self.calc_moment_of_inertia(h_c, self.b_ceff)
        gamma_c = 1 / (1 + np.pi**2 * Ec * A_c * self.s / (K * self.l0**2))
        gamma_c = min(max(gamma_c, 0.0001), 1)                      # same limits as calc_gamma

        e = (h_c + self.h_w) / 2 + d                                 # distance centroid concrete -> centroid timber
        a_w = gamma_c * Ec * A_c * e / (gamma_c * Ec * A_c + Ew * self.A_w)  # neutral axis -> centroid timber
        a_c = e - a_w                                                # neutral axis -> centroid concrete
        EI = (Ec * (I_c + gamma_c * A_c * a_c**2) + Ew * (self.I_yw + self.A_w * a_w**2)) / self.a_ribs  # per m width
        return Ec, Ew, gamma_c, a_c, a_w, EI

    def calc_mu(self):
        # Moment resistance of the composite section, gamma method (EN 1995-1-1 Annex B / CEN/TS 19103), per check
        # point (sup = top edge, inf = bottom edge) and ULS stiffness state i (0: ULS_0, 1: ULS_fin) [Nm/m'].
        # The load split perm/inst (t=0, t=3-7y, t=infty) is done in Member1D.calc_qk_zul_gzt, not here.
        #
        # Steps per stiffness state:
        #   1) uncracked section (full concrete height h_c)
        #   2) concrete bottom edge in tension? -> concrete cracked. In ULS the tensile strength of the concrete is
        #      neglected: tensile strength in cracked regions = 0 (CEN/TS 19103 7.1.1(9); as for bending in
        #      EN 1992-1-1 6.1(2)P). Every tension counts as cracked (load-independent, conservative: compared with
        #      the exact rule "uncracked up to sigma_t = f_ctd, TS 8.2.2(8.2)" max. 2.7 % lower M_R, see HANDOFF).
        #      The cracked zone counts as a non-load-bearing layer between the timber and the compression zone of
        #      the concrete (CEN/TS 19103 8.2.2(2) -> 7.1.1(10)): concrete height h_c_eff, gap d + (h_c - h_c_eff).
        #      h_c_eff is the height where the bottom edge of the remaining concrete has exactly zero stress.
        #      The reinforcement mesh in the cracked zone is neglected (allowed by 7.1.1(10), conservative;
        #      E_s*A_s of Ø6 @ 150 is only ~2 % of E_c*A_c,eff).
        #      ULS_fin: the cracked zone is at least the one of ULS_0, because cracks formed by all load
        #      combinations up to the considered time remain (note to 7.1.1(10)) -> h_c_eff[1] <= h_c_eff[0].
        #   3) stresses at the check points with the (cracked) section -> resistance per check point
        # Concrete bottom edge: stress = 0 if cracked, compression (< top edge) if uncracked -> no own check.
        mu = {
            "c_sup": np.zeros(2),   # concrete top edge, compression        -> fcd_c
            "w_sup": np.zeros(2),   # timber top edge, compression          -> fc0d_w
            "w_inf": np.zeros(2),   # timber bottom edge, tension + bending -> ft0d_w, fmd_w
        }
        self.h_c_eff = np.zeros(2)  # load-bearing concrete height per stiffness state [m] (= h_c if uncracked)

        # Design strengths [Pa] (DB values, already divided by gamma_M / gamma_c)
        fcd_c  = self.concrete_type.fcd    # concrete compression f_cd
        fmd_w  = self.wood_type.fmd        # timber bending f_m,d
        ft0d_w = self.wood_type.ftd        # timber tension parallel to grain f_t,0,d
        fc0d_w = self.wood_type.fcd        # timber compression parallel to grain f_c,0,d
        # No k_mod between the stiffness states: creep acts only via stiffness (E_inf, K_inf -> gamma, a, I_ef);
        # load duration is already in the design strengths (formula collection 9.3).

        for i in range(2):  # i = 0: ULS_0, i = 1: ULS_fin
            # --- 1) uncracked section ------------------------------------------------------------------------
            h_c, d = self.h_c, self.d
            Ec, Ew, gamma_c, a_c, a_w, EI = self.calc_cracked_cs_props(i, h_c, d)

            # --- 2) cracked? Concrete bottom edge in tension if bending part (h_c/2) > normal part (gamma*a_c) --
            if gamma_c * a_c < h_c / 2:
                def bottom_edge_stress_sign(h):
                    # > 0: bottom edge of a concrete layer with height h in compression, < 0: in tension
                    _, _, g, a, _, _ = self.calc_cracked_cs_props(i, h, self.d + (self.h_c - h))
                    return g * a - h / 2
                # very thin layer -> compression (> 0); full height -> tension (< 0) -> root in between
                h_c = root_scalar(bottom_edge_stress_sign, bracket=[1e-6 * self.h_c, self.h_c], method="brentq").root

            # cumulative cracking (note to TS 7.1.1(10)): at ULS_fin at least the cracked zone of ULS_0
            if i == 1:
                h_c = min(h_c, self.h_c_eff[0])

            if h_c < self.h_c:  # cracked -> section properties with the remaining concrete height
                d = self.d + (self.h_c - h_c)
                Ec, Ew, gamma_c, a_c, a_w, EI = self.calc_cracked_cs_props(i, h_c, d)
            self.h_c_eff[i] = h_c

            # --- 3) check points --------------------------------------------------------------------------------
            # Stresses acc. to formula collection 9.2: sigma_1 = M/I_ef*n1*(gamma1*a1 +- h1/2),
            # sigma_2 = M/I_ef*(a2 +- h2/2) (gamma2 = 1). I_ef with concrete / timber as reference: EI/Ec, EI/Ew.
            # eta_* = utilisation per 1 Nm/m of moment (stress per Nm / design strength) [1/Nm]
            I_ef_c = EI / Ec
            I_ef_w = EI / Ew
            ga_c = gamma_c * a_c        # neutral axis of the composite section -> centroid concrete
            ga_w = a_w                  # neutral axis -> centroid timber (gamma2 = 1)

            # a) concrete top edge: compression from normal force + bending
            eta_c_sup = (ga_c + h_c/2) / I_ef_c / fcd_c

            # b) timber top edge: compression only if bending part > normal part (else tension, covered by c))
            eta_w_sup = max(self.h_w/2 - ga_w, 0.0) / I_ef_w / fc0d_w

            # c) timber bottom edge: tension + bending, sigma_t,0/f_t,0,d + sigma_m/f_m,d <= 1
            eta_w_N = ga_w / I_ef_w / ft0d_w           # normal force part
            eta_w_M = (self.h_w/2) / I_ef_w / fmd_w    # bending part
            eta_w_inf = eta_w_N + eta_w_M

            # moment resistance = 1/eta [Nm/m']; eta = 0 -> check point not active -> inf
            for key, eta in (("c_sup", eta_c_sup), ("w_sup", eta_w_sup), ("w_inf", eta_w_inf)):
                mu[key][i] = 1/eta if eta > 0 else np.inf

        return mu

    def calc_crack_control(self, rho_min=0.002):
        # Cracking of the concrete slab and minimum reinforcement. REPORT ONLY: does not change Mu / Vu.
        # Scope acc. to supervisor (bare-slab M_cr check + 0.2 % minimum reinforcement) and CEN/TS 19103 9.4.
        # All values per 1 m slab width (b = 1 m), reinforcement per bar direction of the mesh (Ø rebar_d @ rebar_s,
        # one layer at mid-depth -> effective depth d = h_c/2).
        #
        # a) Composite section: when does the concrete start to crack in service?
        #    M_cr_composite[i] = composite moment at which the UNCRACKED concrete bottom edge reaches f_ctm
        #    (SLS stiffness with K_ser, i = 0: SLS_0, i = 1: SLS_fin). Includes the compressive normal force of the
        #    slab from composite action (sigma = -N_c/A_c + M_c/W_c). inf -> bottom edge never in tension.
        #    To be compared with M_Ed,SLS in Member1D (M_Ed > M_cr_composite -> concrete cracks in service).
        #    In ULS the concrete is always treated as cracked (f_ct = 0, see calc_mu).
        # b) Bare slab (concrete + mesh, without timber), no brittle failure when the concrete cracks:
        #    M_R,slab >= M_cr,slab (EN 1992-1-1:2023, 12.2(2)), M_cr,slab = f_ctm*b*h_c^2/6,
        #    M_R,slab = A_s*f_yk*z with z = 0.9*d
        # c) Minimum reinforcement A_s,prov >= A_s,min:
        #    - crack limitation without crack width calculation, CEN/TS 19103 9.4.2 -> EN 1992-1-1:2004 7.3.2(2):
        #      A_s,min = k_c * k * f_ct,eff * A_ct / sigma_s, k_c = 0.4 (pure bending), k = 1.0, f_ct,eff = f_ctm,
        #      A_ct = b*h_c/2 (tension zone of the slab before cracking), sigma_s = f_yk;
        #      lower bound 0.80 cm2/m' (CEN/TS 19103 11.3.3(3)).
        #      Identical to CEN/TS 19103 Tab. 9.1 (all 99 table values reproduced, max. deviation 0.008 cm2/m').
        #    - supervisor: rho_min = 0.2 % of b*d (d = h_c/2, as in the former stub) -> OPEN: of b*d or of b*h_c?
        b = 1.0                                   # [m]
        d = self.h_c / 2                          # effective depth, mesh at mid-depth [m]
        fctm = self.concrete_type.fctm            # [Pa]
        fyk = self.rebar_type.fsk                 # [Pa]
        A_s_prov = np.pi * self.rebar_d**2 / 4 / self.rebar_s * b   # per bar direction [m2/m']

        # --- a) composite cracking moment (SLS, uncracked section) ----------------------------------------
        M_cr_composite = np.zeros(2)
        for i in range(2):  # i = 0: SLS_0, i = 1: SLS_fin
            Ec = self.concrete_type.Ecm / (1 + self.psi_SLS[i, 0] * self.phi_c)
            I_ef_c = self.EI_SLS[i] / Ec
            ga_c = self.gamma_SLS[i] * self.a_SLS[i, 0]
            if ga_c < self.h_c / 2:
                M_cr_composite[i] = fctm * I_ef_c / (self.h_c / 2 - ga_c)   # [Nm/m']
            else:
                M_cr_composite[i] = np.inf    # bottom edge in compression

        # --- b) bare slab: resistance vs. cracking moment ---------------------------------------------------
        M_cr_slab = fctm * b * self.h_c**2 / 6    # [Nm/m']
        M_R_slab = A_s_prov * fyk * 0.9 * d       # [Nm/m']

        # --- c) minimum reinforcement ------------------------------------------------------------------------
        k_c = 0.4                                 # stress distribution factor, pure bending (EN 1992-1-1 7.3.2(2))
        k = 1.0                                   # non-uniform self-equilibrating stresses (EN 1992-1-1 7.3.2(2))
        A_ct = b * self.h_c / 2                   # tension zone of the slab before cracking [m2/m']
        A_s_min_lower = 0.80e-4                   # lower bound 0.80 cm2/m' (CEN/TS 19103 11.3.3(3)) [m2/m']
        A_s_min_crack = max(k_c * k * fctm * A_ct / fyk, A_s_min_lower)   # [m2/m']
        A_s_min_rho = rho_min * b * d             # supervisor's minimum ratio [m2/m']

        result = {
            "M_cr_composite": M_cr_composite,      # [Nm/m'] per SLS state
            "M_cr_slab": M_cr_slab,                # [Nm/m']
            "M_R_slab": M_R_slab,                  # [Nm/m']
            "ductile_slab": M_R_slab >= M_cr_slab,
            "A_s_prov": A_s_prov,                  # [m2/m'] per direction
            "A_s_min_crack": A_s_min_crack,        # [m2/m'] EN 1992-1-1 7.3.2 (= CEN/TS 19103 Tab. 9.1)
            "A_s_min_rho": A_s_min_rho,            # [m2/m'] rho_min * b * d
            "ok_crack": A_s_prov >= A_s_min_crack,
            "ok_rho": A_s_prov >= A_s_min_rho,
        }
        return result

    def calc_vu(self):
        # Shear resistance of the timber per ULS stiffness state i (0: ULS_0, 1: ULS_fin) [N/m']
        # Formula collection 9.2 / EN 1995-1-1 Annex B: tau_2,max = V / (2*I_ef) * (a_w + h_w/2)^2 <= f_v,d
        #   -> V_R = 2 * f_v,d * I_ef / (a_w + h_w/2)^2, I_ef = EI/Ew (timber as reference)
        # Same section as in calc_mu: cracked concrete height h_c_eff and gap d + (h_c - h_c_eff) -> calc_mu must
        # run first. No k_mod between the stiffness states (see calc_mu).
        vu = np.zeros(2)  # vu[0]: ULS_0, vu[1]: ULS_fin
        fvd_w = self.wood_type.fvd  # timber shear f_v,d [Pa]

        for i in range(2):  # i = 0: ULS_0, i = 1: ULS_fin
            h_c = self.h_c_eff[i]
            d = self.d + (self.h_c - h_c)
            _, Ew, _, _, a_w, EI = self.calc_cracked_cs_props(i, h_c, d)  # only timber values needed
            I_ef_w = EI / Ew
            vu[i] = 2 * fvd_w * I_ef_w / (a_w + self.h_w/2)**2  # [N/m']

        return vu
    
    @staticmethod
    def fire_resistance(member):
        t_max_limit = max(60.0, member.requirements.t_fire)
        
        # Check interval endpoints first
        diff_0 = TCC.fire_minimizer(0.0, member)
        if diff_0 < 0:
            return 0.0 # member fails even at t=0, so fire resistance is 0 minutes  
        diff_max = TCC.fire_minimizer(t_max_limit, member)
        if diff_max > 0:
            return t_max_limit
            
        # Find the root between 0 and t_max_limit 
        try:
            sol = root_scalar(TCC.fire_minimizer, args=(member,), bracket=[0.0, t_max_limit],  method='brentq')
            if sol.converged:
                return sol.root
            else:
                return 0.0
        except ValueError:
            return 0.0 

    @staticmethod
    def fire_minimizer(t, member):
        
        if isinstance(t, (list, np.ndarray)):
            t_val = float(t[0])
        else:
            t_val = float(t)
            
        qd_fire = member.psi[2] * member.qk + member.gk # Ed Einwirkung nach SIA 260

        rem_sec = TCC.remaining_section(member.section, member.fire, t_val)

        if rem_sec is None: # timber burned through (or section invalid) -> no resistance left at this t
            return -qd_fire

        # Moment resistance in fire per check point (remaining section, stiffness state ULS_0), factor per material:
        #   timber checks:   x 1.8 (SIA 265 4.5.2.5, eq. (265.51): R_d,fi ≈ 1.8 * R_d, only for components of timber
        #                    and wood-based materials with the ideal residual section; Lignum bsv 3.1, 3.2.3)
        #   concrete check:  x f_ck/f_cd -> sigma_c,d,fi <= f_ck (Lignum bsv 3.1, appendix 4 TCC slabs, A.4.7 eq. (A4));
        #                    concrete designed acc. to EN 1992-1-2, not with the timber factor (EN 1995-1-2:2025,
        #                    7.2.5.1(6))
        mu_checks = rem_sec.Mu_checks
        factor_c_fi = rem_sec.concrete_type.fck / rem_sec.concrete_type.fcd
        mu_fire = min(1.8 * mu_checks["w_sup"][0],
                      1.8 * mu_checks["w_inf"][0],
                      factor_c_fi * mu_checks["c_sup"][0])
        vu_fire = 1.8 * rem_sec.Vu[0] # SIA 265 (51)
        
        # member system alpha is depending on the static system -> See class:BeamSimpleSup,BeamTwoSpan and so on
        qd_fire_zul = min(mu_fire / (max(member.system.alpha_m) * member.system.l_tot ** 2),
                          vu_fire / (max(member.system.alpha_v) * member.system.l_tot))     
        return qd_fire_zul - qd_fire #return t_opt

    @staticmethod
    def remaining_section(section, fire, t, dred=0.007):
        # Fire is a list of integers: [bottom, left, top, right] 1: means exposed to fire, 0 means not exposed to fire.
        # For TCC ribbed, [1,1,0,1] 
        # For TCC slab, [1,0,0,0] 
    
        # Wood charring rate (beta_n)
        dcharn = section.wood_type.burn_rate #  m/min for compatibility with other dimensions in m -> EN 1995-1-2:2025
        if t > 0:
            d_ef = dcharn * t + dred # Effective charring depth m
        else:
            d_ef = 0

        # Reduce timber rib width (usually exposed on left and right)
        b_w_red = section.b_w
        b_w_red -= d_ef*fire[1]  # Left side
        b_w_red -= d_ef*fire[3]  # Right side

        # Reduce timber rib height (exposed from bottom)
        h_w_red = section.h_w
        h_w_red -= d_ef*fire[0]  # Bottom
        
        # Wood has completely burned away -> no remaining section, fire_minimizer returns -qd_fire (no resistance at this t)
        # (old version clamped to b_w_red = 0.06, h_w_red = 0.08, which gave a fictitious remaining section)
        if b_w_red <= 0 or h_w_red <= 0:
            return None

        # Reduce the connector stiffness if screws are used as connectors
        k_modFi = 1 # Modification factor for connector stiffness according to Lignum 3.1, Table 46-1
        # only screws are reduced (column type in connector_TCC: screw / notch), independent of the connector name
        if section.connector_type.type == "screw":
            a = (section.b_w - 0.03)/2 # original lateral timber cover acc. to Lignum 3.1 A46-1 (charring is included via t), assume connectors use 3cm of timber width
            a_mm = a * 1000 # convert to mm to correctly use the formula from Lignum 3.1, Table 46-1
            if a_mm<=0.6*t: k_modFi = 0.0001 #prevent division by zero 
            elif a_mm<=0.8*t+3: k_modFi = (0.2*a_mm-0.12*t)/(0.2*t+3)
            elif a_mm<= t+24: k_modFi = (a_mm*0.8-0.6*t+1.8)/(0.2*t+21)
            else: k_modFi = 1
        
        try:
            # reduced connector stiffness
            reduced_connector = copy.deepcopy(section.connector_type)
            reduced_connector.K_ser = float(reduced_connector.K_ser) * k_modFi
            
            # Return remaining section
            return TCC(section.concrete_type, section.rebar_type, section.wood_type, 
                       reduced_connector, section.s, section.a_ribs, section.h_c, 
                       h_w_red, b_w_red, section.d, section.l0, section.xi, section.phi_c)
        
        except Exception as e:
            # gamma calculation crashes as section becomes to small 
            return None
    
    
       
#-----------------------------------------------------------------------------------------------------------------------
#-----------------------------------------------------------------------------------------------------------------------
class MatLayer:  # create a material layer
    def __init__(self, mat_name, h_input, roh_input, database):  # get initial data from database
        self.name = mat_name
        connection = sqlite3.connect(database)
        cursor = connection.cursor()
        # get properties from database
        inquiry = ("""SELECT "h_fix [float, m]", "E [float, N/m^2]", "density [float, kg/m^3]", "weight [float, N/m^3]",
         "GWP [float, kg/kg]", "Amortisations-zeit [Jahre]"  FROM floor_struc_prop WHERE "name[string]"=""" + mat_name)
        cursor.execute(inquiry)
        result = cursor.fetchall()
        h_fix, e, density, weight, self.GWP, self.lifespan = result[0]
        # UBP and PrE (Graue Energie) per kg from KBOB V9.0, columns exist since database_261129.db;
        # older databases give None (values not available)
        columns = [row[1] for row in cursor.execute("PRAGMA table_info(floor_struc_prop)")]
        self.UBP, self.graue_energie = None, None
        if "UBP [float, UBP/kg]" in columns and "PrE [float, kWh/kg]" in columns:
            cursor.execute("""SELECT "UBP [float, UBP/kg]", "PrE [float, kWh/kg]" FROM floor_struc_prop
             WHERE "name[string]"=""" + mat_name)
            self.UBP, self.graue_energie = cursor.fetchall()[0]
        connection.close()
        if h_input is False:
            self.h_Fi = h_fix
        else:
            self.h_Fi = h_input
        if roh_input is False:
            self.density = density
            self.weight = weight
        else:
            self.density = roh_input
            self.weight = roh_input * 10
        if e == None:
            self.ei = 0.0
        else:
            i = 1 * self.h_Fi ** 3 / 12
            self.ei = e * i
        self.gk = self.weight * self.h_Fi  # weight per area in N/m^2
        self.co2_Fi = self.density * self.h_Fi * self.GWP  # CO2-eq per area in kg-C02/m^2
        self.co2_a_Fi = self.density * self.h_Fi * self.GWP * (60/self.lifespan)/60 # CO2-eq per area in kg-C02/m^2*a
        mass = self.density * self.h_Fi  # mass per area in kg/m^2
        self.ubp_Fi = None if self.UBP is None else mass * self.UBP  # UBP per area in UBP/m^2
        self.ubp_a_Fi = None if self.UBP is None else self.ubp_Fi / self.lifespan  # UBP/m^2*a
        self.pre_Fi = None if self.graue_energie is None else mass * self.graue_energie  # PrE per area in kWh/m^2
        self.pre_a_Fi = None if self.graue_energie is None else self.pre_Fi / self.lifespan  # kWh/m^2*a


class FloorStruc:  # create a floor structure
    def __init__(self, mat_layers, database_name, name = ""):
        self.name = name
        self.layers = []
        self.co2_Floor = 0
        self.gk_area = 0
        self.h_Floor = 0
        self.ei = 0
        self.co2_a_Floor = 0
        # UBP [UBP/m^2], PrE [kWh/m^2] and per year; None if one layer has no value (database older than 261129)
        self.ubp_Floor, self.ubp_a_Floor, self.pre_Floor, self.pre_a_Floor = 0, 0, 0, 0
        for mat_name, h_input, roh_input in mat_layers:
            current_layer = MatLayer(mat_name, h_input, roh_input, database_name)
            self.layers.append(current_layer)
            self.co2_Floor += current_layer.co2_Fi
            self.co2_a_Floor += current_layer.co2_a_Fi
            for attr, value in (("ubp_Floor", current_layer.ubp_Fi), ("ubp_a_Floor", current_layer.ubp_a_Fi),
                                ("pre_Floor", current_layer.pre_Fi), ("pre_a_Floor", current_layer.pre_a_Fi)):
                total = getattr(self, attr)
                setattr(self, attr, None if total is None or value is None else total + value)
            self.gk_area += current_layer.gk
            self.h_Floor += current_layer.h_Fi
            self.ei = max(self.ei, current_layer.ei)


#DEFINITIONS OF CLASSES FOR DIFFERENT STATIC SYSTEMS-----------------------------------------------------------------------------------------------------------------------
#-----------------------------------------------------------------------------------------------------------------------
class BeamSimpleSup:
    """
    Definiert die statischen Eigenschaften (Faktoren) eines Einfeldträgers
    :M = ql^2/8, 0
    :V = ql/2, -ql/2
    :w = 5/384·ql4/EI
    """
    def __init__(self, length):
        self.l_tot = length
        self.li_max = self.l_tot    # max span (used for calculation of admissible deflections)
        self.alpha_m = [0, 1 / 8]   # Faktor zur Berechung des Momentes unter verteilter Last
        self.alpha_v = [0, 1 / 2]   # Faktor zur Berechung der Querkarft unter verteilter Last
        self.qs_cl_erf = [3, 3]     # Querschnittsklasse: 1 == PP, 2 == EP, 3 == EE
        self.alpha_w = 5 / 384      # Faktor zur Berechung der Durchbiegung unter verteilter Last
        self.kf2 = 1.0              # Hilfsfaktor zur Brücksichtigung der Spannweitenverhältnisse bei Berechnung f1 gem. HBT, S. 46
        self.alpha_w_f_cd = 1 / 48  # Faktor zur Berechnung der Durchbiegung unter Einzellast

class BeamTwoSpan:
    def __init__(self, length):
        self.l_tot = length
        self.li_max = self.l_tot  # max span (used for calculation of admissible deflections)
        self.alpha_m = [-0.125, 0.0703]  # Faktor zur Berechung des Momentes unter verteilter Last
        self.alpha_v = [3/8, 5/8]  # Faktor zur Berechung der Querkarft unter verteilter Last
        self.qs_cl_erf = [3, 3]  # Querschnittsklasse: 1 == PP, 2 == EP, 3 == EE
        self.alpha_w = 2 / 369  # Faktor zur Berechung der Durchbiegung unter verteilter Last
        self.kf2 = 1.0  # Hilfsfaktor zur Brücksichtigung der Spannweitenverhältnisse bei Berechnung f1 gem. HBT, S. 46
        self.alpha_w_f_cd = 1/(48*5**0.5)  # Faktor zur Berechnung der Durchbiegung unter Einzellast

class BeamContinuousSupEl:
    def __init__(self, length):
        self.l_tot = length
        self.li_max = self.l_tot  # max span (used for calculation of admissible deflections)
        self.alpha_m = [-1/12, 1/24]  # Faktor zur Berechung des Momentes unter verteilter Last
        self.alpha_v = [0.5, 0.5]  # Faktor zur Berechung der Querkarft unter verteilter Last
        self.qs_cl_erf = [3, 3]  # Querschnittsklasse: 1 == PP, 2 == EP, 3 == EE
        self.alpha_w = 1 / 384  # Faktor zur Berechung der Durchbiegung unter verteilter Last
        self.kf2 = 1.0  # Hilfsfaktor zur Brücksichtigung der Spannweitenverhältnisse bei Berechnung f1 gem. HBT, S. 46
        self.alpha_w_f_cd = 1/192  # Faktor zur Berechung der Durchbiegung unter Einzellast

class BeamContinuousSupPl:
    def __init__(self, length):
        self.l_tot = length
        self.li_max = self.l_tot  # max span (used for calculation of admissible deflections)
        self.alpha_m = [-3/48, 3/48]  # Faktor zur Berechung des Momentes unter verteilter Last
        self.alpha_v = [0.5, 0.5]  # Faktor zur Berechung der Querkarft unter verteilter Last
        self.qs_cl_erf = [1,1]  # Querschnittsklasse: 1 == PP, 2 == EP, 3 == EE
        self.alpha_w = 1 / 384  # Faktor zur Berechung der Durchbiegung unter verteilter Last
        self.kf2 = 1.0  # Hilfsfaktor zur Brücksichtigung der Spannweitenverhältnisse bei Berechnung f1 gem. HBT, S. 46
        self.alpha_w_f_cd = 1/192  # Faktor zur Berechung der Durchbiegung unter Einzellast

class Slab:
    """
    Nimmt die Faktoren für die Beanspruchung der Platte aus der Tabelle slab_properties.db, welche mit FE (Cedrus) ermittelt wurden
    Tabelle wird direkt im Skript "create_slab_properties.py" erstellt.
    """

    def __init__(self, length_x, length_y, support):
        self.raender = support
        self.lx = length_x
        self.ly = length_y
        self.li_max = max(length_x, length_y)
        self.l_tot = max(length_x, length_y)
        conn = sqlite3.connect("261217_slab_properties.db")  # = 260625 + interpolierte Spannweiten 9, 11, 13, 14, 15 m (nur LL, siehe Spalte QUELLE)
        cursor = conn.cursor()
        # get mechanical properties from database
        result = cursor.execute(
                    """
                    SELECT NAME, RAENDER, LX, LY, MX_POS, MX_NEG, MY_POS, MY_NEG, V_POS, V_NEG, W, F 
                    FROM slab_properties
                    WHERE RAENDER = ? AND LX = ? AND LY = ? """, (self.raender, self.lx, self.ly)).fetchall()

        self.result = result[0]
        #Faktor alpha_m_x: Bewehrungfür l_max
        #x-Richtung = Richtung mit maximaler Spannweite
        self.alpha_m_x = (float(self.result[4]), float(self.result[5]))
        #Faktor alpha_m_x: Bewehrungfür l_min
        #y-Ritchtun = Richtung mit minimaler Spannweite
        self.alpha_m_y = (float(self.result[6]), float(self.result[7]))
        self.alpha_v = (float(self.result[8]), float(self.result[9]))
        self.qs_cl_erf = [2, 2]
        self.alpha_w = float(self.result[10])
        self.kf2 = 1.0
        self.alpha_w_f_cd = 10000

        #self.factors = [self.alpha_m, self.alpha_v, self.qs_cl_erf, self.alpha_w, self.kf2, self.alpha_w_f_cd]

class LoadCombinations:
    def __init__(self, g0k, g1k, g2k, qk=2e3, psi=[0.7, 0.5, 0.3], gamma_g=1.35, gamma_q=1.5):
        self.g0k = g0k #selfweight of the structural element
        self.g1k = g1k #dead load of the floor structure
        self.g2k = g2k #superimposed dead load
        self.qk = qk #live loads
        self.psi = psi #psi factors for combination of actions
        self.gamma_g = gamma_g #partial safety factor for permanent loads
        self.gamma_q = gamma_q #partial safety factor for variable loads
        self.gk = g0k + g1k + g2k

    def uls(self):
        return self.gamma_g * (self.g0k + self.g1k + self.g2k) + self.gamma_q * self.qk
    
    def uls_short(self):
        return self.gamma_q * self.psi[0] * self.qk #short-term combination for short-term effects
    
    def uls_per(self):
        return self.gamma_g * (self.g0k + self.g1k + self.g2k) + self.gamma_q * (1-self.psi[0]) * self.qk #quasi-permanent combination for long-term effects
    
    def sls_rare(self):
        return self.g0k + self.g1k + self.g2k + self.qk
    
    def sls_freq(self):
        return self.g0k + self.g1k + self.g2k + self.psi[1] * self.qk
    
    def sls_per(self):
        return self.g0k + self.g1k + self.g2k + self.psi[2] * self.qk

# DEFINITIONS OF THE 1D AND THE 2D MEMBER FOR ULS AND SLS (ultimate and service)
class Member1D:
    def __init__(self, section, system, floorstruc, requirements, g2k=0.0, qk=2e3, psi0=0.7, psi1=0.5, psi2=0.3,
                 fire_b=True, fire_l=False, fire_t=False, fire_r=False, fire=None):
        # fire: optional list [bottom, left, top, right] (1 = exposed); overrides fire_b/l/t/r. Used by opt_tcc
        # (SDSD_Bieg signature), e.g. TCC ribs [1, 1, 0, 1], TCC flat [1, 0, 0, 0].
        self.section = section
        self.system = system
        self.floorstruc = floorstruc
        self.requirements = requirements
        self.li_max = self.system.li_max

        # Einwirkungen und Lastkombinationen
        self.g0k = self.section.g0k #Eigengelast in [N/m]
        self.g0k_b  = self.section.g0k_b #Eigenlast in [N/m2]
        self.g1k = self.floorstruc.gk_area #Auflast Bodenaufbau in [N/m2]
        self.g2k = g2k # Auflast Trennwände in [N/m2]
        self.gk = self.g0k + self.g1k * self.section.b + self.g2k * self.section.b #Total ständige Lasten in [N/m']
        self.qk_area = qk #Nutzlast pro Flächeneineheit in [N/m2]
        self.qk = qk * self.section.b # Nutzlast pro Laufmeter in [N/m']
        self.psi = [psi0, psi1, psi2] #Lastebeiwerte
        self.q_rare = self.gk + self.qk  #Lastfall selten mit qk als Leiteinwirkung [N/m']
        self.q_freq = self.gk + self.psi[1] * self.qk #Lastfall häufig [N/m']
        self.q_per = self.gk + self.psi[2] * self.qk #Lastfall quasi-ständig [N/m']
        self.q_gzt = 1.35*self.gk + 1.5*self.qk #Lastfall GZT [N/m']

        #Schnittkräfte
        self.mEd_n = self.system.alpha_m[0] * self.q_gzt * self.system.l_tot ** 2
        self.mEd_p = self.system.alpha_m[1] * self.q_gzt * self.system.l_tot ** 2
        self.vEd = max(self.system.alpha_v[0] , self.system.alpha_v[1]) * self.q_gzt * self.system.l_tot
        self.m = self.q_per / 10 # [kg/m'] Masse pro Querschnittsbreite
        self.w_install_adm = self.system.li_max / self.requirements.lw_install #Zulässige Durchbiegung Grenzzustand Funktionstüchtigkeit (SIA260, Tab. 3)
        self.w_use_adm = self.system.li_max / self.requirements.lw_use  #Zulässige Durchbiegung Grenzzustand Funktionstüchtigkeit, Nutzung und Betrieb / Komfort, Lastfall häufig (SIA260, Tab. 3)
        self.w_app_adm = self.system.li_max / self.requirements.lw_app  #Zulässige Durchbiegung Grenzzustand Aussehen, Lastfall häufig (SIA260, Tab. 3)
        self.qu = self.calc_qu()
        self.mkd_n = self.system.alpha_m[0] * (self.gk + self.qk) * self.system.l_tot ** 2
        self.mkd_p = self.system.alpha_m[1] * (self.gk + self.qk) * self.system.l_tot ** 2
        self.qk_zul_gzt = float
        self.fire = [0, 0, 0, 0]  # fire from bottom, left, top, right (0: no fire; 1: fire)
        if fire_b is True:
            self.fire[0] = 1
        if fire_l is True:
            self.fire[1] = 1
        if fire_t is True:
            self.fire[2] = 1
        if fire_r is True:
            self.fire[3] = 1
        if fire is not None:
            self.fire = list(fire)
        elif self.section.section_type == "tcc":
            # TCC: fire sides follow the variant chosen in the template (geometry), see TCC.variant
            # ribs: bottom + both rib sides [1, 1, 0, 1]; flat: bottom only [1, 0, 0, 0]
            self.fire = [1, 1, 0, 1] if self.section.variant == "ribs" else [1, 0, 0, 0]
        self.fire_resistance = []

        # calculation of deflections uncracked (plus cracked for concrete sections self.section.section_type[0:2] = rc))
        section_material = self.section.section_type[0:2]
        self.unit_def = self.system.alpha_w * self.system.l_tot ** 4 / self.section.ei1  # deflection for q = 1, phi = 0

        # ------------------------------Durchbiegung für Betonquerschnitte nach SIA262:2025----------------------------------------


        # SIA 262:2025, Ziff. 4.4.3.2 "Begrenzung der Durchbiegungen", Text zu Gl. (103) und (104):
        #   "Ein unterer Grenzwert ergibt sich für die Annahme des ungerissenen Zustands und ein oberer Grenzwert
        #    für die Annahme des vollständig gerissenen Zustands des Tragwerks."
        #   (103) ungerissen, Md < Mr:      w = wc * (1 + phi)                                  -> w_install, w_use, w_app
        #   (104) weitgehend gerissen:      w = (1-20*rho')/(10*rho^0.7) * (0.75+0.1*phi) * (h/d)^3 * wc
        #                                                                                   -> w_install_ger, w_use_ger, w_app_ger
        #   "Die tatsächlich zu erwartenden Durchbiegungen liegen deshalb im Allgemeinen zwischen den durch die
        #    Gleichungen (103) und (104) definierten Werten."
        # Bei hohen Bewehrungsgehalten (phi = 2: ab rho ~ 1.0-1.5 %, je nach h/d) wird (104) kleiner als (103).
        # Die gerissene Durchbiegung wird deshalb nach unten auf den ungerissenen Wert (103) begrenzt: w_ger = max((103), (104)) -------------------


        # SIA 262:2025, 4.4.3.2.5, Formel (104), Durchbiegung im weitgehend gerissenen Zustand:
        #     w = (1 - 20*rho') / (10*rho^0.7) * (0.75 + 0.1*phi) * (h/d)^3 * wc
        #   roh_ger  = rho  = geometrischer Gehalt der ZUGbewehrung    = As  / (b*d)
        #   rohs_ger = rho' = geometrischer Gehalt der DRUCKbewehrung  = As' / (b*d)
        #   Beide beziehen sich auf die statische Hoehe d und die mitwirkende Breite b (4.1.3.3.2).
        #   Wirkung: groesseres rho  -> kleinere Durchbiegung (steiferer gerissener Querschnitt),
        #            groesseres rho' -> kleinere Durchbiegung (Faktor 1 - 20*rho').
        # Massgebender Querschnitt = Feldmitte (Wortlaut SIA). Bewusst konservativ: kein Mittelwert rho_m aus Feld-
        # und Stuetzenbewehrung (Favre/Charif 1992, Gl. 24), d.h. die meist staerkere Stuetzenbewehrung zaehlt nicht.
        #
        # rc_rec (Feldmitte: Zug unten, Druck oben):
        #   roh_ger  = as_p / d    Feld unten (Lage 1)
        #   rohs_ger = Feld oben / d
        #     - BeamSimpleSup (kein Stuetzmoment): as_n = obere Lage 4 (max(8 mm, Mindestbewehrung))
        #     - BeamContinuousSupEl (Stuetzmoment): as_min, weil die Stuetzenbewehrung as_n nur ueber den
        #       Stuetzbereichen liegt; im Feld oben liegt nur die Mindestbewehrung (gleiche Annahme wie a_s_stat).
        # rc_rib: d_ger = d_PB beim Plattenbalken, sonst unveraendert self.section.d (eigene Definition in RibbedConcrete, bezogen auf d_PB).
        #         Quelle: SIA 262:2025, Ziff. 4.4.3.2.5 zu Formel (104): "Die geometrischen Bewehrungsgehalte roh und
        #                 roh' beziehen sich auf die statische Hoehe d des Bauteils sowie die mitwirkenden
        #                 Plattenbreiten gemaess 4.1.3.3.2."
        # d_ger = statische Hoehe d in (h/d)^3 von (104): rc_rib Steg (d_PB), sonst section.d. Holz: None.


        roh_ger, rohs_ger, d_ger = None, None, None         # Holz (wd_*): kein (104) -> None (wird nicht verwendet; Holzquerschnitte haben kein roh/rohs).
        if section_material == "rc":
            roh_ger, rohs_ger = self.section.roh, self.section.rohs
            if self.section.section_type == "rc_rib":
                d_ger = self.section.d_PB
            else:
                d_ger = self.section.d
        if self.section.section_type == "rc_rec":
            roh_ger = self.section.as_p / self.section.d #Für die Durchbiegung ist gemäss SIA262, (104) jeweils der Bewehrungsgehalt im Feld massgebend
            if min(self.system.alpha_m) < 0: #Für Durchlaufträger gilt:
                rohs_ger = self.section.as_min / self.section.d #Bewehrung im Feld oben entspricht der Mindestbewehrung, as_n ist für den Durchlafutrgäer die obere Bewehrung über der Stütze
            else: #Für Einfeldträger
                rohs_ger = self.section.as_n / self.section.d #Bewehrung im Feld oben entspricht der oberen Bewehrung as_n
        self.roh_ger, self.rohs_ger = roh_ger, rohs_ger  # fuer Kontrolle / Ausgabe
        # ------------------------------------------------------------------------------------------------------------------------------

        #--------------------Grenzzustand "Funktionstüchtigkeit, Einbauten mit duktilem Verhalten"-----------------------------------
        if self.requirements.install == "ductile": #Lastfall häufig und w < L/350 (1)
            #aus SIA260, Tab. 3: (1) Durchbiegung infolge der Einwirkungen und Langzeitwirkungen nach dem Einbau aller sekundären Bauteile und der technischen Ausrüstung.
            self.w_install = self.unit_def * ((self.q_freq - self.gk) + self.q_per * self.section.phi)

            # Detaillierte Berechnung Durchbiegung Beton
            if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
                self.f_w_ger_2 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, self.section.phi, self.section.h, d_ger) #Faktor für gerissene Durchbiegung nach SIA262 (104) für phi = 2 (Langzeit)
                self.f_w_ger_0 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, 0, self.section.h, d_ger) #Faktor für gerissene Durchbiegung nach SIA262 (104) für phi = 0 (Kurzzeit)

                self.w_install_ger_104 = self.unit_def * (
                        self.q_per * self.f_w_ger_2
                        + (self.q_freq - self.gk) * self.f_w_ger_0
                        - self.q_per * self.f_w_ger_0)
                #SIA262:2025, 4.4.3.2: Begrenzung Durchbiegung auf untren Grenzwert von SIA262:2025, (103) und (104)
                self.w_install_ger = max(self.w_install_ger_104, self.w_install)



        # --------------------Grenzzustand "Funktionstüchtigkeit, Einbauten mit sprödem Verhalten"------------------------------------
        elif self.requirements.install == "brittle": #Lastfall selten und w < L/500
            # aus SIA260, Tab. 3: (1) Durchbiegung infolge der Einwirkungen und Langzeitwirkungen nach dem Einbau aller sekundären Bauteile und der technischen Ausrüstung.
            self.w_install = self.unit_def * ((self.q_rare - self.gk) + self.q_per * self.section.phi)

            # Detaillierte Berechnung Durchbiegung Beton
            if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
                self.f_w_ger_2 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, self.section.phi, self.section.h, d_ger)
                self.f_w_ger_0 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, 0, self.section.h, d_ger)
                self.w_install_ger_104 = self.unit_def * (
                        self.q_per * self.f_w_ger_2
                        + (self.q_rare - self.gk) * self.f_w_ger_0
                        - self.q_per * self.f_w_ger_0)
                #SIA262:2025, 4.4.3.2: Begrenzung Durchbiegung auf untren Grenzwert von SIA262:2025, (103) und (104)
                self.w_install_ger = max(self.w_install_ger_104, self.w_install)

        #--------------------Grenzzustand "Nutzung und Betrieb" / "Komfort"------------------------------------
        self.w_use = self.unit_def * (self.q_freq - self.gk) #Lastfall häufig, w < L/350
        # aus SIA260, Tab. 3: (3) Durchbiegung infolge der veränderlichen Einwirkungen.

        if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
            self.f_w_ger_2 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, self.section.phi, self.section.h, d_ger)
            self.f_w_ger_0 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, 0, self.section.h, d_ger)

            #Detaillierte Berechnung Durchbiegung Beton
            self.w_use_ger_104 = self.unit_def * ((self.q_freq - self.gk) * self.f_w_ger_0)
            # SIA262:2025, 4.4.3.2: Begrenzung Durchbiegung auf untren Grenzwert von SIA262:2025, (103) und (104)
            self.w_use_ger = max(self.w_use_ger_104, self.w_use)

        # --------------------Grenzzustand "Aussehen" --------------------------------------------------------
        self.w_app = self.unit_def * self.q_per * (1 + self.section.phi)

        if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
            self.f_w_ger_2 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, self.section.phi, self.section.h, d_ger)

            # Detaillierte Berechnung Durchbiegung Beton
            self.w_app_ger_104 = self.unit_def * (self.q_per * self.f_w_ger_2)
            # SIA262:2025, 4.4.3.2: Begrenzung Durchbiegung auf untren Grenzwert von SIA262:2025, (103) und (104)
            self.w_app_ger = max(self.w_app_ger_104, self.w_app)

        if section_material == "tc":
            # TCC (taken from SDSD_Bieg): creep is not covered by section.phi (dummy = 1) but by the effective
            # stiffnesses of the gamma-method, EI_SLS[0] (t=0) and EI_SLS[1] (t=inf).
            w_q1 = self.system.alpha_w * self.system.l_tot ** 4  # = unit_def * ei1, deflection for q = 1 and EI = 1
            ei_0, ei_inf = self.section.EI_SLS
            # LLICHECK (27.11.2026) brittle installations: q_rare as for all other sections here (SIA 260: sproede
            # Einbauten -> Lastfall selten, l/500). SDSD_Bieg used q_freq for brittle as well (its commented-out
            # line had q_rare -> probably a copy-paste slip). To compare with SDSD, swap the two lines:
            q_install = self.q_freq if self.requirements.install == "ductile" else self.q_rare
            # q_install = self.q_freq  # SDSD_Bieg variant (ductile and brittle)
            # Einbauten: long-term deflection minus the elastic part of q_per already present at installation
            self.w_install = w_q1 * (self.q_per / ei_inf - self.q_per / ei_0 + (q_install - self.q_per) / ei_0)
            # LLICHECK (27.11.2026) Nutzung: variable loads only, psi1*qk = q_freq - gk, same load share as w_use
            # above (SIA 260 Anhang A, Tabelle 3, Fussnote 3). SDSD_Bieg used (psi1 - psi2)*qk = q_freq - q_per.
            # To compare with SDSD, swap the two lines:
            self.w_use = w_q1 * (self.q_freq - self.gk) / ei_0
            # self.w_use = w_q1 * (self.q_freq - self.q_per) / ei_0  # SDSD_Bieg variant
            # Aussehen: quasi-permanent load, long-term stiffness
            self.w_app = w_q1 * self.q_per / ei_inf

        # Berechnung GWP total (Sturktur + Bodenaufbau) in kgCO2-eq/m2
        self.co2 = system.l_tot * (self.floorstruc.co2_Floor + self.section.co2)
        self.co2_a = system.l_tot * (self.floorstruc.co2_a_Floor  + self.section.co2/60)

        # calculation first frequency for timber and TCC cross sections
        section_material = self.section.section_type[0:2]
        if section_material in ("wd", "tc"):
            self.f1 = self.calc_f1()
        else:
            self.f1 = None

        # calculation of further vibration criteria for wooden and TCC cross-sections
        section_material = self.section.section_type[0:2]
        if section_material in ("wd", "tc"):
            self.ei_l = self.section.ei1 / self.section.b #Umrechnung Steifigkeit in Haupttragrichtung pro 1 m Breite
            self.ei_b = max(self.section.ei_b,
                            self.floorstruc.ei)  # Berücksichtigung n.t. Bodenaufbau gemäss Beispielsammlung HBT)
            self.bm_rech = self.system.li_max / 1.1 * (self.ei_b / self.ei_l) ** 0.25  # HBT Seite 46
            self.a_ed = self.calc_vib1()
            self.wf_ed, self.ve_ed = self.calc_vib2()
            if self.section.xi < 0.015:
                self.r1 = 1.0  # HBT S. 48
            elif self.section.xi < 0.025:
                self.r1 = 1.15  # HBT S. 48
            else:
                self.r1 = 1.25  # HBT S. 48
            self.ve_cd = self.requirements.alpha_ve_cd * 100 ** (self.f1 * self.section.xi - 1)

    def calc_qu(self):
        # calculates maximal load qu in respect to bearing moment mu_max, mu_min and static system
        alpha_m = self.system.alpha_m
        alpha_v = self.system.alpha_v
        qs_class_erf = self.system.qs_cl_erf  # z.B. [0, 2]
        qs_class_vorh = [self.section.qs_class_n, self.section.qs_class_p]

        rippe = self.section.section_type == "rc_rib"
        if rippe:
            vu_p, vu_n = self.section.vu_PB_p, self.section.vu_PB_n
        else:
            vu_p, vu_n = self.section.vu_p, self.section.vu_n


        def qu_biegung(i):
            # i = 1: Feld (positives Moment, alpha_m[1]); i = 0: Stuetze (negatives Moment, alpha_m[0])
            alpha = alpha_m[i]
            if alpha == 0:
                return np.inf  # kein Moment dieses Vorzeichens -> kein Nachweis (für Einfeldträger)
            mu = self.section.mu_max if i == 1 else self.section.mu_min
            if qs_class_vorh[i] <= qs_class_erf[i]:
                return mu / (alpha * self.system.l_tot ** 2)
            if self.section.section_type[0:2] != "rc":
                return 0
            # for reinforced concrete cross-sections: smooth change to 0 load bearing capacity when roh<roh_min
            # or roh>roh_zul (enables more efficient optimization)
            if rippe:
                mr, x, d = ((self.section.mr_pb_p, self.section.x_PB_p, self.section.d_PB) if i == 1 else
                            (self.section.mr_pb_n, self.section.x_PB_n, self.section.ds_PB))
            else:
                mr, x, d = ((self.section.mr_p, self.section.x_p, self.section.d) if i == 1 else
                            (self.section.mr_n, self.section.x_n, self.section.ds))
            epsilon = 1.0e-3
            shift = 0.35 if qs_class_vorh[i] == 1 else 0.5
            factor = min(0.5 * (1 + 2 / np.pi * np.arctan((abs(mu) - abs(mr)) / epsilon)),
                         1 - 0.5 * (1 + 2 / np.pi * np.arctan((x / d - shift) / epsilon)))
            return factor * mu / (alpha * self.system.l_tot ** 2)

        qu_feld = qu_biegung(1) #Tragwiderstand für Biegemoment in Feld
        qu_stuetze = qu_biegung(0) #Tragwiderstand für Biegemoment über Stütze

        # Querkraft am Auflager mit dem groessten Faktor; bei Einspannung/Durchlauf (Stuetzmoment vorhanden)
        # ist oben Zug -> Widerstand mit ds (vu_n), sonst mit d (vu_p)
        vu_auflager = vu_n if min(alpha_m) < 0 else vu_p
        qu_shear = vu_auflager / (max(alpha_v) * self.system.l_tot)
        self.qu_bending, self.qu_shear = min(qu_feld, qu_stuetze), qu_shear  #SDSDbieg: diagnostic only (governing mode in calc_qk_zul_gzt), not used yet, no effect on results
        return min(qu_feld, qu_stuetze, qu_shear) #massgebender Tragwiderstand ist das Minimum aus Biegewiderstand im Feld, Biegewiderstand über Stütze und Querkraftwiderstand

    def calc_qk_zul_gzt(self, gamma_g=1.35, gamma_q=1.5):
        self.qk_zul_gzt = 0
        if self.section.section_type == "tcc":
            def component_qk_zul(qu_0_component, qu_inf_component):
                if np.isnan(qu_0_component) or np.isnan(qu_inf_component):
                    return float("nan")
                if not np.isfinite(qu_0_component) and not np.isfinite(qu_inf_component):
                    return float("inf")
                if qu_0_component <= 0 or qu_inf_component <= 0:
                    return 0.0
                deg_util_gd_component = 1.25 * self.gk * gamma_g / qu_inf_component
                deg_util_qd_inf_component = 1.25 * (1 - self.psi[0]) * gamma_q / qu_inf_component
                deg_util_qd_0_component = self.psi[0] * gamma_q / qu_0_component
                denominator = deg_util_qd_inf_component + deg_util_qd_0_component
                if denominator <= 0:
                    return float("inf")
                return max((1 - deg_util_gd_component) / denominator, 0.0)

            # Capacity at t=0
            self.section.mu_max = self.section.Mu[0]
            self.section.vu_p = self.section.Vu[0]
            qu_0 = self.calc_qu()  # Entspricht der reinen Tragfähigkeit bei t=0
            qu_0_bending = getattr(self, "qu_bending", float("nan"))
            qu_0_shear = getattr(self, "qu_shear", float("nan"))
            
            # Capacity at t=inf
            self.section.mu_max = self.section.Mu[1]
            self.section.vu_p = self.section.Vu[1]
            qu_inf = self.calc_qu() # Entspricht der reinen Tragfähigkeit bei t=inf
            qu_inf_bending = getattr(self, "qu_bending", float("nan"))
            qu_inf_shear = getattr(self, "qu_shear", float("nan"))

            #Set dummy value again for mu_max and vu_p
            self.section.mu_max = float("nan")
            self.section.vu_p = float("nan")

            # Calculate degrees of utilization for permanent loads
            # Quasi-permanent 125% to cover 3...7years check 
            deg_util_gd = 1.25 * self.gk * gamma_g / qu_inf 
            deg_util_qd_inf = 1.25 * (1 - self.psi[0]) * gamma_q / qu_inf # Quasi-permament of variable loads
            deg_util_qd_0 = self.psi[0] * gamma_q / qu_0 # Short-term of variable loads
            
            # Negative values are wanted for optimization 
            self.qk_zul_gzt = (1 - deg_util_gd) / (deg_util_qd_inf + deg_util_qd_0)
            self.qk_zul_bending_gzt = component_qk_zul(qu_0_bending, qu_inf_bending)
            self.qk_zul_shear_gzt = component_qk_zul(qu_0_shear, qu_inf_shear)
            if self.qk_zul_bending_gzt <= self.qk_zul_shear_gzt:
                self.uls_governing_mode = "bending"
            else:
                self.uls_governing_mode = "shear"

        else:
            # Standard calc. (Concrete, Wood, etc.)
            self.qu = self.calc_qu()
            # not clamped to 0 (as before the TCC transfer): negative values keep the ULS penalty informative
            self.qk_zul_gzt = (self.qu - gamma_g * self.gk) / gamma_q
            qu_bending = getattr(self, "qu_bending", float("nan"))
            qu_shear = getattr(self, "qu_shear", float("nan"))
            self.qk_zul_bending_gzt = (
                max((qu_bending - gamma_g * self.gk) / gamma_q, 0)
                if np.isfinite(qu_bending)
                else float("inf")
            )
            self.qk_zul_shear_gzt = (
                max((qu_shear - gamma_g * self.gk) / gamma_q, 0)
                if np.isfinite(qu_shear)
                else float("inf")
            )

        return self.qk_zul_gzt

    def calc_f1(self):
        # calculates first frequency of system according to HBT, Seite 46
        kf2 = self.system.kf2
        l_rech = self.system.li_max
        section_material = self.section.section_type[0:2]
        if section_material == "rc":  # take cracked stiffness for calculation of concrete sections if section is cracked
            # Rissmoment des massgebenden Querschnitts: beim Plattenbalken jenes des Stegs,
            # sonst jenes des Rechteckquerschnitts
            if self.section.section_type == "rc_rib":
                mr_p, mr_n = self.section.mr_pb_p, self.section.mr_pb_n
            else:
                mr_p, mr_n = self.section.mr_p, self.section.mr_n
            if self.mkd_p < mr_p and self.mkd_n > mr_n:
                eil = self.section.ei1
            else:
                eil = self.section.ei2
            m = self.m
        else: #für Holz
            eil = self.section.ei1 / self.section.b
            m = self.m / self.section.b
 #       print("m =", m)
        f1 = kf2 * np.pi / (2 * l_rech ** 2) * (eil / m) ** 0.5  # HBT, Seite 46    #FEHLER WARNUNG IN COMPARISON ULS SLS
        return f1

    def calc_vib1(self, f0=700):
        # calculates a_Ed according to HBT, Seite 47
        f1 = self.f1
        m_gen = (self.m / self.section.b) * self.system.li_max / 2 * self.bm_rech
        xi = self.section.xi
        if f1 <= 5.1:
            alpha = 0.2
            ff = f1
        elif f1 <= 6.9:
            alpha = 0.06
            ff = f1
        else:
            alpha = 0.06
            ff = 6.9
        a_ed = 0.4 * f0 * alpha / m_gen * 1 / (
                    ((f1 / ff) ** 2 - 1) ** 2 + (2 * xi * f1 / ff) ** 2) ** 0.5  # HBT, Seite 47
        return a_ed

    def calc_vib2(self, f=1000):
        # calculates W_F,ED according to to HBT, Seite 48
        eil = self.section.ei1 / self.section.b
        wf_ed = self.system.alpha_w_f_cd * f * self.system.li_max ** 3 / (self.bm_rech * eil)
        section_material = self.section.section_type[0:2]
        if section_material == "rc":  # take cracked stiffness for calculation of concrete sections
            eil = self.section.ei2 / self.section.b
        else:
            eil = self.section.ei1 / self.section.b
        ve_ed = 364 / (self.bm_rech * ((self.m/self.section.b) ** 3 * eil * 1e6) ** 0.25)        #FEHLER WARNUNG IN COMPARISON ULS SLS
        return wf_ed, ve_ed

    def get_fire_resistance(self):
        # evaluate fire resistance
        if self.section.section_type == "rc_rec":
            fire_resistance = RectangularConcrete.fire_resistance(self.section)
        elif self.section.section_type == "wd_rec":
            fire_resistance = RectangularWood.fire_resistance(self)
        elif self.section.section_type == "rc_rib":
            fire_resistance = RibbedConcrete.fire_resistance(self.section)
        elif self.section.section_type == "wd_rib":
            fire_resistance = RibWood.fire_resistance(self.section)
        elif self.section.section_type == "tcc":
            fire_resistance = TCC.fire_resistance(self)
        else:
            #print("fire resistance for is not defined for that cross-section type.")
            fire_resistance = None
        self.fire_resistance = fire_resistance


class Member2D:
    def __init__(self, section, system, floorstruc, requirements, g2k=0.0, qk=2e3, psi0=0.7, psi1=0.5, psi2=0.3,
                     fire_b=True, fire_l=False, fire_t=False, fire_r=False):
        """
        Definiert ein 2-Dimensionales Bauteil (Platte) mit Eigenschaften
        :section:
        :system:
        """
        #Platte mit gleichen Spannweiten lx = ly -> Bemessung für x-Richtung, Bewehrung für y-Richtung gleich

        self.section = section
        self.system = system
        self.floorstruc = floorstruc
        self.requirements = requirements
        self.li_min = min(self.system.lx, self.system.ly)
        self.li_max = self.system.li_max
        self.g0k = self.section.g0k #[N/m2]
        self.g0k_b = self.section.g0k_b
        self.g1k = self.floorstruc.gk_area #[N/m2]
        self.g2k = g2k #[N/m2]
        self.gk = self.g0k + self.g1k + self.g2k #[N/m2]
        self.qk = qk #[N/m2]
        self.psi = [psi0, psi1, psi2]
        self.q_rare = self.gk + self.qk
        self.q_freq = self.gk + self.psi[1] * self.qk
        self.q_per = self.gk + self.psi[2] * self.qk # [N/m2] pro m2
        self.q_gzt = 1.35 * self.gk + 1.5 * self.qk # [N/m2] pro m2
        self.m = self.q_per / 10 #[kg/m2] Masse pro m2
        self.w_install_adm = self.li_min / self.requirements.lw_install
        self.w_use_adm = self.li_min / self.requirements.lw_use
        self.w_app_adm = self.li_min / self.requirements.lw_app
        self.qu = self.calc_qu()
        self.mkd_p = self.system.alpha_m_x[0] * (self.gk + self.qk) * self.li_max ** 2
        self.mkd_n = self.system.alpha_m_x[1] * (self.gk + self.qk) * self.li_max ** 2
        self.mkd_p_y = self.system.alpha_m_y[0] * (self.gk + self.qk) * self.li_min ** 2
        self.mkd_n_y = self.system.alpha_m_y[1] * (self.gk + self.qk) * self.li_min ** 2

        self.mEd_n = max(abs(self.system.alpha_m_x[1]), abs(self.system.alpha_m_y[1])) * self.q_gzt * self.system.l_tot ** 2
        self.mEd_p = max(abs(self.system.alpha_m_x[0]), abs(self.system.alpha_m_y[0])) * self.q_gzt * self.system.l_tot ** 2
        self.vEd = max(abs(self.system.alpha_v[0]), abs(self.system.alpha_v[1])) * self.q_gzt * self.system.l_tot

        self.qk_zul_gzt = float
        self.fire = [0, 0, 0, 0]  # fire from bottom, left, top, right (0: no fire; 1: fire)
        if fire_b is True:
            self.fire[0] = 1
        if fire_l is True:
            self.fire[1] = 1
        if fire_t is True:
            self.fire[2] = 1
        if fire_r is True:
            self.fire[3] = 1
        self.fire_resistance = []

        # Block Durchbiegung identisch mit Member1D (einzige Abweichung: alpha_m_x statt alpha_m)
        # calculation of deflections uncracked (plus cracked for concrete sections self.section.section_type[0:2] = rc))
        section_material = self.section.section_type[0:2]
        self.unit_def = self.system.alpha_w * self.system.l_tot ** 4 / self.section.ei1  # deflection for q = 1, phi = 0

        # ------------------------------Durchbiegung für Betonquerschnitte nach SIA262:2025----------------------------------------


        # SIA 262:2025, Ziff. 4.4.3.2 "Begrenzung der Durchbiegungen", Text zu Gl. (103) und (104):
        #   "Ein unterer Grenzwert ergibt sich für die Annahme des ungerissenen Zustands und ein oberer Grenzwert
        #    für die Annahme des vollständig gerissenen Zustands des Tragwerks."
        #   (103) ungerissen, Md < Mr:      w = wc * (1 + phi)                                  -> w_install, w_use, w_app
        #   (104) weitgehend gerissen:      w = (1-20*rho')/(10*rho^0.7) * (0.75+0.1*phi) * (h/d)^3 * wc
        #                                                                                   -> w_install_ger, w_use_ger, w_app_ger
        #   "Die tatsächlich zu erwartenden Durchbiegungen liegen deshalb im Allgemeinen zwischen den durch die
        #    Gleichungen (103) und (104) definierten Werten."
        # Bei hohen Bewehrungsgehalten (phi = 2: ab rho ~ 1.0-1.5 %, je nach h/d) wird (104) kleiner als (103).
        # Die gerissene Durchbiegung wird deshalb nach unten auf den ungerissenen Wert (103) begrenzt: w_ger = max((103), (104)) -------------------


        # SIA 262:2025, 4.4.3.2.5, Formel (104), Durchbiegung im weitgehend gerissenen Zustand:
        #     w = (1 - 20*rho') / (10*rho^0.7) * (0.75 + 0.1*phi) * (h/d)^3 * wc
        #   roh_ger  = rho  = geometrischer Gehalt der ZUGbewehrung    = As  / (b*d)
        #   rohs_ger = rho' = geometrischer Gehalt der DRUCKbewehrung  = As' / (b*d)
        #   Beide beziehen sich auf die statische Hoehe d und die mitwirkende Breite b (4.1.3.3.2).
        #   Wirkung: groesseres rho  -> kleinere Durchbiegung (steiferer gerissener Querschnitt),
        #            groesseres rho' -> kleinere Durchbiegung (Faktor 1 - 20*rho').
        # Massgebender Querschnitt = Feldmitte (Wortlaut SIA). Bewusst konservativ: kein Mittelwert rho_m aus Feld-
        # und Stuetzenbewehrung (Favre/Charif 1992, Gl. 24), d.h. die meist staerkere Stuetzenbewehrung zaehlt nicht.
        #
        # rc_rec (Feldmitte: Zug unten, Druck oben):
        #   roh_ger  = as_p / d    Feld unten (Lage 1)
        #   rohs_ger = Feld oben / d
        #     - BeamSimpleSup (kein Stuetzmoment): as_n = obere Lage 4 (max(8 mm, Mindestbewehrung))
        #     - BeamContinuousSupEl (Stuetzmoment): as_min, weil die Stuetzenbewehrung as_n nur ueber den
        #       Stuetzbereichen liegt; im Feld oben liegt nur die Mindestbewehrung (gleiche Annahme wie a_s_stat).
        # rc_rib: d_ger = d_PB beim Plattenbalken, sonst unveraendert self.section.d (eigene Definition in RibbedConcrete, bezogen auf d_PB).
        #         Quelle: SIA 262:2025, Ziff. 4.4.3.2.5 zu Formel (104): "Die geometrischen Bewehrungsgehalte roh und
        #                 roh' beziehen sich auf die statische Hoehe d des Bauteils sowie die mitwirkenden
        #                 Plattenbreiten gemaess 4.1.3.3.2."
        # d_ger = statische Hoehe d in (h/d)^3 von (104): rc_rib Steg (d_PB), sonst section.d. Holz: None.


        roh_ger, rohs_ger, d_ger = None, None, None         # Holz (wd_*): kein (104) -> None (wird nicht verwendet; Holzquerschnitte haben kein roh/rohs).
        if section_material == "rc":
            roh_ger, rohs_ger = self.section.roh, self.section.rohs
            if self.section.section_type == "rc_rib":
                d_ger = self.section.d_PB
            else:
                d_ger = self.section.d
        if self.section.section_type == "rc_rec":
            roh_ger = self.section.as_p / self.section.d #Für die Durchbiegung ist gemäss SIA262, (104) jeweils der Bewehrungsgehalt im Feld massgebend
            # Member2D: Slab hat alpha_m_x = (Feld, Stuetze) statt alpha_m
            if min(self.system.alpha_m_x) < 0: #Für Durchlaufträger / Ränder mit Stützmoment gilt:
                rohs_ger = self.section.as_min / self.section.d #Bewehrung im Feld oben entspricht der Mindestbewehrung, as_n ist für den Durchlafutrgäer die obere Bewehrung über der Stütze
            else: #Für Einfeldträger
                rohs_ger = self.section.as_n / self.section.d #Bewehrung im Feld oben entspricht der oberen Bewehrung as_n
        self.roh_ger, self.rohs_ger = roh_ger, rohs_ger  # fuer Kontrolle / Ausgabe
        # ------------------------------------------------------------------------------------------------------------------------------

        #--------------------Grenzzustand "Funktionstüchtigkeit, Einbauten mit duktilem Verhalten"-----------------------------------
        if self.requirements.install == "ductile": #Lastfall häufig und w < L/350 (1)
            #aus SIA260, Tab. 3: (1) Durchbiegung infolge der Einwirkungen und Langzeitwirkungen nach dem Einbau aller sekundären Bauteile und der technischen Ausrüstung.
            self.w_install = self.unit_def * ((self.q_freq - self.gk) + self.q_per * self.section.phi)

            # Detaillierte Berechnung Durchbiegung Beton
            if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
                self.f_w_ger_2 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, self.section.phi, self.section.h, d_ger) #Faktor für gerissene Durchbiegung nach SIA262 (104) für phi = 2 (Langzeit)
                self.f_w_ger_0 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, 0, self.section.h, d_ger) #Faktor für gerissene Durchbiegung nach SIA262 (104) für phi = 0 (Kurzzeit)

                self.w_install_ger_104 = self.unit_def * (
                        self.q_per * self.f_w_ger_2
                        + (self.q_freq - self.gk) * self.f_w_ger_0
                        - self.q_per * self.f_w_ger_0)
                #SIA262:2025, 4.4.3.2: Begrenzung Durchbiegung auf untren Grenzwert von SIA262:2025, (103) und (104)
                self.w_install_ger = max(self.w_install_ger_104, self.w_install)



        # --------------------Grenzzustand "Funktionstüchtigkeit, Einbauten mit sprödem Verhalten"------------------------------------
        elif self.requirements.install == "brittle": #Lastfall selten und w < L/500
            # aus SIA260, Tab. 3: (1) Durchbiegung infolge der Einwirkungen und Langzeitwirkungen nach dem Einbau aller sekundären Bauteile und der technischen Ausrüstung.
            self.w_install = self.unit_def * ((self.q_rare - self.gk) + self.q_per * self.section.phi)

            # Detaillierte Berechnung Durchbiegung Beton
            if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
                self.f_w_ger_2 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, self.section.phi, self.section.h, d_ger)
                self.f_w_ger_0 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, 0, self.section.h, d_ger)
                self.w_install_ger_104 = self.unit_def * (
                        self.q_per * self.f_w_ger_2
                        + (self.q_rare - self.gk) * self.f_w_ger_0
                        - self.q_per * self.f_w_ger_0)
                #SIA262:2025, 4.4.3.2: Begrenzung Durchbiegung auf untren Grenzwert von SIA262:2025, (103) und (104)
                self.w_install_ger = max(self.w_install_ger_104, self.w_install)

        #--------------------Grenzzustand "Nutzung und Betrieb" / "Komfort"------------------------------------
        self.w_use = self.unit_def * (self.q_freq - self.gk) #Lastfall häufig, w < L/350
        # aus SIA260, Tab. 3: (3) Durchbiegung infolge der veränderlichen Einwirkungen.

        if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
            self.f_w_ger_2 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, self.section.phi, self.section.h, d_ger)
            self.f_w_ger_0 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, 0, self.section.h, d_ger)

            #Detaillierte Berechnung Durchbiegung Beton
            self.w_use_ger_104 = self.unit_def * ((self.q_freq - self.gk) * self.f_w_ger_0)
            # SIA262:2025, 4.4.3.2: Begrenzung Durchbiegung auf untren Grenzwert von SIA262:2025, (103) und (104)
            self.w_use_ger = max(self.w_use_ger_104, self.w_use)

        # --------------------Grenzzustand "Aussehen" --------------------------------------------------------
        self.w_app = self.unit_def * self.q_per * (1 + self.section.phi)

        if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
            self.f_w_ger_2 = RectangularConcrete.f_w_ger(roh_ger, rohs_ger, self.section.phi, self.section.h, d_ger)

            # Detaillierte Berechnung Durchbiegung Beton
            self.w_app_ger_104 = self.unit_def * (self.q_per * self.f_w_ger_2)
            # SIA262:2025, 4.4.3.2: Begrenzung Durchbiegung auf untren Grenzwert von SIA262:2025, (103) und (104)
            self.w_app_ger = max(self.w_app_ger_104, self.w_app)

        self.co2 = system.l_tot * (self.floorstruc.co2_Floor + self.section.co2)
        self.co2_a = system.l_tot * (self.floorstruc.co2_a_Floor + self.section.co2 / 60)

        # calculation first frequency (uncracked cross-section, method for cracked cross-section is not implemented jet)
        #Eigenfrequenz f1 und Schwingungsnachweis nach HBT nur für Holzquerschnitte (analog Member1D).
        # Member2D wird nur für Betonplatten (FlatSlab2D) verwendet -> kein Schwingungsnachweis, f1 = None.
        self.f1 = None

    def calc_qu(self):
        """
        Idea: qu von maximaler Spannweite definiert
        Schauen, welche Nachweise man alles in beide Richtungen machen muss und bei welchen einfach l_max ausreicht!
        """
        # calculates maximal load qu in respect to bearing moment mu_max, mu_min and static system
        alpha_m_x = self.system.alpha_m_x
        alpha_m_y = self.system.alpha_m_y
        alpha_v = self.system.alpha_v
        qs_class_erf = self.system.qs_cl_erf  # z.B. [0, 2]
        qs_class_vorh = [self.section.qs_class_n, self.section.qs_class_p]
        qs_class_vorh_y = [self.section.qs_class_n_y, self.section.qs_class_p_y]

        if min(alpha_m_x) == 0 and min(alpha_m_y) == 0:
            if qs_class_vorh[1] <= qs_class_erf[1] and qs_class_vorh_y[1] <= qs_class_erf[1]:
                # if cross-section fulfills the ductility criterion (e.g. required: PP, present PP) then assign the full
                # bending strength
                qu_bend_x = self.section.mu_max / (max(alpha_m_x) * self.system.lx ** 2)
                qu_bend_y = self.section.mu_max_y / (max(alpha_m_y) * self.system.ly ** 2)
                qu_bend =min(qu_bend_x, qu_bend_y)
            else:
                qu_bend = 0
                """
                # if the cross-section is not fulfilling the ductility criterion (e.g. required: EP, present PP) then
                # assign a value, which drops from the full bending strength fast towards 0 (for concrete sections)
                # or a value of 0 (for all other sections)
                if self.section.section_type[0:2] == "rc":
                    # for reinforced concrete cross-sections: smooth change to 0 load bearing capacity when roh<roh_min
                    # or roh>roh_zul (enables more efficient optimization)
                    epsilon = 1.0e-3
                    if qs_class_vorh[1] == 1:
                        shift = 0.35
                    else:
                        shift = 0.5
                    x_d = self.section.x_p / self.section.d
                    factor_x = min(0.5 * (1 + 2 / np.pi * np.arctan((self.section.mu_max - self.section.mr_p) / epsilon)),    #README: Wieso wird hier mit diesem factor gearbeitet? und nicht ienfahc mit qu_bend = 0 wie beim Mehrfehldträger?
                                 1 - 0.5 * (1 + 2 / np.pi * np.arctan((x_d - shift) / epsilon)))
                    qu_bend_x = factor_x * self.section.mu_max / (max(alpha_m_x) * self.system.lx ** 2)
                    x_d_y = self.section.x_p_y / self.section.dy
                    factor_y = min( 0.5 * (1 + 2 / np.pi * np.arctan((self.section.mu_max_y - self.section.mr_p) / epsilon)),   # README: Wieso wird hier mit diesem factor gearbeitet? und nicht ienfahc mit qu_bend = 0 wie beim Mehrfehldträger?
                                1 - 0.5 * (1 + 2 / np.pi * np.arctan((x_d_y - shift) / epsilon)))
                    qu_bend_y = factor_y * self.section.mu_max_y / (max(alpha_m_y) * self.system.ly ** 2)
                    qu_bend = min(qu_bend_x, qu_bend_y)
                else:
                    # for all other cross-sections bending strength = 0
                    qu_bend = 0
                    """
            qu_shear = self.section.vu_p / (max(alpha_v) * self.system.l_tot)
        else:
            if qs_class_vorh[1] <= qs_class_erf[1] and qs_class_vorh_y[1] <= qs_class_erf[1]:
                if qs_class_vorh[0] <= qs_class_erf[0] and qs_class_vorh[1] <= qs_class_erf[1]:
                    qu_bend_x = min(self.section.mu_max / (max(alpha_m_x) * self.system.lx ** 2), self.section.mu_min / (min(alpha_m_x) * self.system.lx ** 2))
                    qu_bend_y = min(self.section.mu_max_y / (max(alpha_m_y) * self.system.ly ** 2), self.section.mu_min_y / (min(alpha_m_y) * self.system.ly ** 2))
                    qu_bend = min(qu_bend_x, qu_bend_y)
                else:
                    qu_bend = 0
            else:
                qu_bend = 0
            qu_shear = min(self.section.vu_p / (max(alpha_v) * self.system.l_tot),
                           self.section.vu_n / (min(alpha_v) * self.system.l_tot))
        return min(qu_bend, qu_shear)

    def calc_qk_zul_gzt(self, gamma_g=1.35, gamma_q=1.5):
        self.qk_zul_gzt = (self.qu - gamma_g * self.gk) / gamma_q

    def get_fire_resistance(self):
        # evaluate fire resistance
        if self.section.section_type == "rc_rec":
            fire_resistance = RectangularConcrete.fire_resistance(self.section)
        # elif self.section.section_type == "wd_rec":
        #     fire_resistance = RectangularWood.fire_resistance(self)
        # elif self.section.section_type == "rc_rib":
        #     fire_resistance = RibbedConcrete.fire_resistance(self.section)
        # elif self.section.section_type == "wd_rib":
        #     fire_resistance = RibWood.fire_resistance(self.section)
        else:
            #print("fire resistance for is not defined for that cross-section type.")
            fire_resistance = None
        self.fire_resistance = fire_resistance


class Requirements:
    def __init__(self, install="ductile", lw_install=350, lw_use=350, lw_app=300, f1=8, a_cd=0.1, w_f_cdr1=1.0e-3,
                 alpha_ve_cd=1 / 3, fire='R60'):
        self.install = install
        # Aenderung 25.11.2026 -- VORHER: self.lw_install = lw_install
        # SIA 260:2013, Anhang A, Tabelle 3: Einbauten mit sproedem Verhalten w <= l/500
        # (Lastfall selten), Einbauten mit duktilem Verhalten w <= l/350 (Lastfall haeufig).
        # Der Lastfall wurde ueber install bereits umgeschaltet, der Grenzwert bisher nicht.
        if install == "brittle":
            lw_install = 500
        self.lw_install = lw_install  # preset value: SIA 260
        self.lw_use = lw_use  # preset value: SIA 260
        self.lw_app = lw_app  # preset value: SIA 260
        self.f1 = f1  # preset value: HBT, Seite 46
        self.a_cd = a_cd  # preset value: HBT, Seite 46
        self.w_f_cdr1 = w_f_cdr1  # preset value: HBT, Seite 48
        self.alpha_ve_cd = alpha_ve_cd  # preset value: HBT, Seite 49
        self.t_fire = int(fire[1:])  # unit: [min]
