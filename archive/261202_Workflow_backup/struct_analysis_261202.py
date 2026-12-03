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

import sqlite3  # import modul for SQLite
import numpy as np
from scipy.optimize import minimize
import math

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
        inquiry = ("SELECT strength_bend, strength_shea, E_modulus, density_load, burn_rate, creep_coef FROM material_prop WHERE"
                   " name=" + mech_prop)
        cursor.execute(inquiry)
        result = cursor.fetchall()
        self.fmk, self.fvd, self.Emmean, self.weight, self.burn_rate, self.creep_coef = result[0]
        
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
        self.cost = 0
        self.cost2 = 0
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
        inquiry = ("SELECT strength_comp, strength_tens, E_modulus, density_load, creep_coef FROM material_prop WHERE name="
                   + mech_prop)
        cursor.execute(inquiry)
        result = cursor.fetchall()
        # check, wo fehler entsteht
        if not result:
            print(f"DEBUG: Keine Daten gefunden für Materialsuche! Mech_prop war: {mech_prop}")
            # Hier könnte man einen Standardwert setzen oder das Programm sauber beenden
        else:
            self.fck, self.fctm, self.Ecm, self.weight, self.creep_coef = result[0]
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
        self.cost = 0
        self.cost2 = 0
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
        self.cost = 0
        self.fsd = self.get_design_values()

    def get_design_values(self, gamma_s=1.15):  # calculate design values
        fsd = self.fsk / gamma_s  # SIA 262, 2.3.2.5, Formel (4)
        return fsd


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
        s_max = 25*s  # SIA262, Zif. 5.5.2.2 im Balken sind stets Bügel anzuodnen, deren gegenseitiger Abstand 25*dsw (Durchmesser Bewehrungstaebe) nicht übersteigt #TODO Anpassung Formel? 25*d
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
        s_max = 25*s  # SIA262, Zif. 5.5.2.2 im Balken sind stets Bügel anzuodnen, deren gegenseitiger Abstand 25*dsw (Durchmesser Bewehrungstaebe) nicht übersteigt #TODO Anpassung Formel? 25*d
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
        mr_slab = self.b * self.h_f ** 2 / 6  * self.concrete_type.fctm  # Platte (Slab) cracking moment (SIA262:2025, 4.4.1.3: mr = fctm * bh^2/6)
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
        #Bewehrung Rippen vs. Mindestebewerung nach SIA262_2025, Formel (116)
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
        a_s_tot = self.as_stat_2 * (1 + self.joint_surcharge) / (self.b *1)  #[m3/m2]

        # Bewehrungsgehalt Decke (kg Stahl / m3 Beton / m')
        self.Bew_Gehalt = a_s_tot * self.rebar_type.density / (self.h_w * self.b_w + self.h_f * self.b) # [kg CO2 eq / m3]

        self.co2_rebar = a_s_tot * self.rebar_type.GWP * self.rebar_type.density/self.b  # [kg_CO2_eq/m2]
        self.co2_concrete = (self.a_brutt - a_s_tot) * self.concrete_type.GWP * self.concrete_type.density /self.b # [kg_CO2_eq/m2]
        self.ei1 = self.concrete_type.Ecm * self.iy  # elastic stiffness concrete (uncracked behaviour) [Nm^2]
        self.co2 = (self.co2_rebar + self.co2_concrete) #[kgCO2_eq/m2]
        

        # same formula as GWP (incl. the known unit error for rib spacing b != 1 m) -> fix all three together later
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


class FloorStruc:  # create a floor structure
    def __init__(self, mat_layers, database_name, name = ""):
        self.name = name
        self.layers = []
        self.co2_Floor = 0
        self.gk_area = 0
        self.h_Floor = 0
        self.ei = 0
        self.co2_a_Floor = 0
        for mat_name, h_input, roh_input in mat_layers:
            current_layer = MatLayer(mat_name, h_input, roh_input, database_name)
            self.layers.append(current_layer)
            self.co2_Floor += current_layer.co2_Fi
            self.co2_a_Floor += current_layer.co2_a_Fi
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
        conn = sqlite3.connect("260625_slab_properties.db")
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

# DEFINITIONS OF THE 1D AND THE 2D MEMBER FOR ULS AND SLS (ultimate and service)
class Member1D:
    def __init__(self, section, system, floorstruc, requirements, g2k=0.0, qk=2e3, psi0=0.7, psi1=0.5, psi2=0.3,
                 fire_b=True, fire_l=False, fire_t=False, fire_r=False):
        self.section = section
        self.system = system
        self.floorstruc = floorstruc
        self.requirements = requirements
        self.li_max = self.system.li_max
        self.g0k = self.section.g0k #[N/m]
        self.g0k_b  = self.section.g0k_b #[N/m2]
        self.g1k = self.floorstruc.gk_area #[N/m2]
        self.g2k = g2k #[N/m2]
        self.gk = self.g0k + self.g1k * self.section.b + self.g2k * self.section.b #[N/m']
        self.qk_area = qk #[N/m2] Nutzlast pro Flächeneineheit (Eingabewert)
        self.qk = qk * self.section.b #[N/m']
        self.psi = [psi0, psi1, psi2]
        self.q_rare = self.gk + self.qk  #mit qk als Leiteinwirkung [N/m']
        self.q_freq = self.gk + self.psi[1] * self.qk # [N/m']
        self.q_per = self.gk + self.psi[2] * self.qk # [N/m']
        self.q_gzt = 1.35*self.gk + 1.5*self.qk # [N/m']
        self.mEd_n = self.system.alpha_m[0] * self.q_gzt * self.system.l_tot ** 2
        self.mEd_p = self.system.alpha_m[1] * self.q_gzt * self.system.l_tot ** 2
        self.vEd = max(self.system.alpha_v[0] , self.system.alpha_v[1]) * self.q_gzt * self.system.l_tot
        self.m = self.q_per / 10 # [kg/m'] Masse pro Querschnittsbreite
        self.w_install_adm = self.system.li_max / self.requirements.lw_install
        self.w_use_adm = self.system.li_max / self.requirements.lw_use
        self.w_app_adm = self.system.li_max / self.requirements.lw_app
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
        self.fire_resistance = []

        # calculation of deflections uncracked (plus cracked for concrete sections self.section.section_type[0:2] = rc))
        section_material = self.section.section_type[0:2]
        self.unit_def = self.system.alpha_w * self.system.l_tot ** 4 / self.section.ei1  # deflection for q = 1, phi = 0
        # --- Aenderung 25.11.2026 -------------------------------------------------------------------------
        # VORHER: alle f_w_ger(...)-Aufrufe in diesem Block riefen mit  self.section.d  auf.
        #         Beim Plattenbalken ist self.section.d die statische Hoehe der PLATTE, waehrend roh und rohs
        #         in RibbedConcrete (Z. 866/867) auf den STEG bezogen sind. (h/d)^3 wurde damit aus zwei
        #         unvereinbaren Groessen gebildet.
        # NEU:    d_ger = d_PB beim Plattenbalken, sonst unveraendert self.section.d.
        # Quelle: SIA 262:2025, Ziff. 4.4.3.2.5 zu Formel (104): "Die geometrischen Bewehrungsgehalte roh und
        #         roh' beziehen sich auf die statische Hoehe d des Bauteils sowie die mitwirkenden
        #         Plattenbreiten gemaess 4.1.3.3.2."

        # --- CHECK_30.11.2026: Vorschlag rho_m / rho' fuer SIA 262 (104) -----------------------------------------
        # PROBLEM: Heute gilt fuer alle Systeme roh = as_p/d (Feld unten) und rohs = as_n/ds (Stuetze oben).
        #          - BeamSimpleSup: korrekt (as_n = obere Mindestbewehrung im Feld = Druckbewehrung).
        #          - BeamContinuousSupEl: roh zu klein (nur Feld) und rohs zu gross (Stuetzenbewehrung statt
        #            Druckbewehrung im Feld) -> Durchbiegung wird ueberschaetzt (sichere Seite, unwirtschaftlich).
        # QUELLE:  Favre/Charif (1992), Gl. (24) und Bild 12: Fuer Durchlauftraeger mittlerer Zugbewehrungsgehalt
        #          rho_m = (rho_a*l_a + rho_0*l_0 + rho_b*l_b)/l, gewichtet ueber die Laengen mit negativem bzw.
        #          positivem Moment. rho' = Druckbewehrung im massgebenden Bereich (Feld oben); Einfluss gering.
        # VORSCHLAG (nur rc_rec, rc_rib hat eigene roh/rohs):
        #          Momentennullpunkte bei Gleichlast und beidseitig gleichem Stuetzenmoment M_st = alpha_m[0]*q*L^2:
        #          xi*(1-xi) = -2*alpha_m[0]  ->  xi = (1 - sqrt(1 + 8*alpha_m[0])) / 2
        #          SupEl (alpha_m[0] = -1/12): xi = 0.211 -> Anteil Stuetze 2*xi = 0.423, Feld 0.577
        #          SimpleSup (alpha_m[0] = 0): xi = 0 -> rho_m = roh_feld, rohs unveraendert
        #
        # roh_ger, rohs_ger = self.section.roh, self.section.rohs  # Standard (SimpleSup, rc_rib)
        # if self.section.section_type == "rc_rec" and min(self.system.alpha_m) < 0:
        #     xi = (1 - (1 + 8 * min(self.system.alpha_m)) ** 0.5) / 2      # Momentennullpunkt / L
        #     anteil_st = 2 * xi                                             # Laenge negatives Moment / L
        #     roh_feld = self.section.as_p / self.section.d                  # Zugbewehrung Feld unten
        #     roh_st = self.section.as_n / self.section.ds                   # Zugbewehrung Stuetze oben
        #     roh_ger = (1 - anteil_st) * roh_feld + anteil_st * roh_st      # Favre/Charif Gl. (24)
        #     rohs_ger = self.section.as_min / self.section.d                # Druckbewehrung Feld oben (Mindestbew.,
        #                                                                    # wie in a_s_stat), bezogen auf d (4.4.3.2.5)
        # -> anschliessend in allen f_w_ger(...)-Aufrufen unten self.section.roh / self.section.rohs
        #    durch roh_ger / rohs_ger ersetzen (ductile und brittle, f_w_ger_2, f_w_ger_0, w_install_ger).
        # HINWEIS: section.Faktor_ger und section.ei2 (RectangularConcrete Z. 346/373) kennen das statische
        #          System nicht und bleiben bei roh/rohs aus dem Feld. Faktor_ger wird nur in auskommentierten
        #          Bloecken verwendet, ei2 nur fuer Plots (opt_and_plot.py, plot_datasets_2D.py) -> kein Einfluss
        #          auf die Bemessung.
        # ---------------------------------------------------------------------------------------------------------

        if self.requirements.install == "ductile": #Lastfall häufig und w < L/350
            self.w_install = self.unit_def * (self.q_freq + self.q_per * (self.section.phi - 1))

            
            if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)

                if self.section.section_type == "rc_rib":
                    d_ger = self.section.d_PB
                else:
                    d_ger = self.section.d

                self.f_w_ger_2 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                           self.section.h, d_ger)
                self.f_w_ger_0 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, 0,
                                                             self.section.h, d_ger)

                ''''# Vereinfachte Berechnung für gerissene Durchbiegung mit SIA262:2025, Formel (104)
                self.f_w_ger = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                           self.section.h, self.section.d)
                self.w_install_ger = self.unit_def * self.q_freq * min(10.0, max(3.4, self.section.Faktor_ger))  #SIA262:2025, Formel (104), wobei fger immer grösser 3.4 sein muss.
                '''
                #Detaillierte Berechnung gerissene Durchbiegung Langzeit
                self.w_install_ger = self.unit_def * (
                        self.q_per * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                                 self.section.h, d_ger)
                        + (self.q_freq - self.q_per) * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs,
                                                                                   0, self.section.h, d_ger)  
                        # Aenderung 25.11.2026 -- VORHER: - self.q_per
                        # Abgezogen wird die beim Einbau bereits vorhandene sofortige Durchbiegung
                        # unter q_per. Im gerissenen Zustand ist diese q_per*f(0) und nicht q_per*1.0;
                        # der Faktor 1.0 gilt nur im ungerissenen Zustand (vgl. self.w_install).
                        - self.q_per * self.f_w_ger_0
                )

        elif self.requirements.install == "brittle": #Lastfall selten und w < L/500
            self.w_install = self.unit_def * (self.q_rare + self.q_per * (self.section.phi - 1))
            if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)
                if self.section.section_type == "rc_rib":
                    d_ger = self.section.d_PB
                else:
                    d_ger = self.section.d

                self.f_w_ger_2 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                             self.section.h, d_ger)
                self.f_w_ger_0 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, 0,
                                                             self.section.h, d_ger)
                
                '''
                # Vereinfachte Berechnung für gerissene Durchbiegung mit SIA262:2025, Formel (104)
                self.f_w_ger = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                           self.section.h, self.section.d)
                self.w_install_ger = self.unit_def * self.q_rare * min(10.0, max(3.4, self.section.Faktor_ger)) # SIA262:2025, Formel (104)
                '''

                # Detaillierte Berechnung gerissene Durchbiegung Langzeit
                self.w_install_ger = self.unit_def * (
                        self.q_per * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                                 self.section.h, d_ger)
                        + (self.q_rare - self.q_per) * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs,
                                                                                   0, self.section.h, d_ger)
                        # Aenderung 25.11.2026 -- VORHER: - self.q_per
                        # Abgezogen wird die beim Einbau bereits vorhandene sofortige Durchbiegung
                        # unter q_per. Im gerissenen Zustand ist diese q_per*f(0) und nicht q_per*1.0;
                        # der Faktor 1.0 gilt nur im ungerissenen Zustand (vgl. self.w_install).
                        - self.q_per * self.f_w_ger_0
                )

        self.w_use = self.unit_def * (self.q_freq - self.gk) #Lastfall häufig, aber Durchbiegung infolge veränderlicher Einwirkung und w < L/350

        if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)

            if self.section.section_type == "rc_rib":
                d_ger = self.section.d_PB
            else:
                d_ger = self.section.d
            self.f_w_ger_2 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                         self.section.h, d_ger)
            self.f_w_ger_0 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, 0,
                                                         self.section.h, d_ger)

            '''# Vereinfachte Berechnung für gerissene Durchbiegung mit SIA262:2025, Formel (104)
            self.f_w_ger = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                       self.section.h, self.section.d)
            self.w_use_ger = self.unit_def * self.q_freq * min(10.0, max(3.4, self.section.Faktor_ger)) # SIA262:2025, Formel (104)
            '''
            #Detaillierte Berechnung gerissene Durchbiegung
            self.w_use_ger = self.unit_def * (
                    # Aenderung 25.11.2026 -- VORHER: (self.q_freq - self.q_per)
                    # Lastanteil an die ungerissene Variante w_use angeglichen, die mit
                    # (q_freq - gk) = psi1*qk rechnet. SIA 260:2013, Anhang A, Tabelle 3,
                    # Fussnote 3: "Durchbiegung infolge der veraenderlichen Einwirkungen."
                    (self.q_freq - self.gk) * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, 0,
                                                                             self.section.h, d_ger)
            )

        self.w_app = self.unit_def * self.q_per * (1 + self.section.phi)
        if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(104)

            if self.section.section_type == "rc_rib":
                d_ger = self.section.d_PB
            else:
                d_ger = self.section.d
            self.f_w_ger_2 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                         self.section.h, d_ger)
            '''# Vereinfachte Berechnung für gerissene Durchbiegung mit SIA262:2025, Formel (104)
            self.f_w_ger = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                       self.section.h, self.section.d)
            self.w_app_ger = self.unit_def * self.q_per * min(10.0, max(3.4, self.section.Faktor_ger))  # SIA262:2025, Formel (104)
            '''

            # Detaillierte Berechnung gerissene Durchbiegung
            self.w_app_ger = self.unit_def * (
                    self.q_per * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                             self.section.h, d_ger)
            )

        self.co2 = system.l_tot * (self.floorstruc.co2_Floor + self.section.co2)
        self.co2_a = system.l_tot * (self.floorstruc.co2_a_Floor  + self.section.co2/60)

        # calculation first frequency (uncracked cross-section, method for cracked cross-section is not implemented jet)
        self.f1 = self.calc_f1()
        # calculation of further vibration criteria for wooden cross-sections
        section_material = self.section.section_type[0:2]
        if section_material == "wd":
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

        # Beim Plattenbalken ist der Steg nachzuweisen, nicht die Platte. mu_max und mu_min stammen
        # aus calc_mu_pb. Rissmoment, Druckzonenhoehe, statische Hoehe und Querkraftwiderstand muessen
        # ebenfalls die Groessen des Plattenbalkens sein (Index PB bzw. pb). Vorher wurden hier die
        # Groessen der Platte verwendet; insbesondere blieb der Querkraftwiderstand der Rippe (vu_PB_p,
        # vu_PB_n) ungenutzt, womit qu fuer rc_rib falsch ermittelt wurde.
        rippe = self.section.section_type == "rc_rib"
        if rippe:
            vu_p, vu_n = self.section.vu_PB_p, self.section.vu_PB_n
        else:
            vu_p, vu_n = self.section.vu_p, self.section.vu_n

        if min(alpha_m) >= 0 or abs(alpha_m[1]) >= abs(alpha_m[0]):
            if qs_class_vorh[1] <= qs_class_erf[1]:
                # if cross-section fulfills the ductility criterion (e.g. required: PP, present PP) then assign the full
                # bending strength
                qu_bend = self.section.mu_max / (max(alpha_m) * self.system.l_tot ** 2)
            else:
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
                    if rippe:
                        mr, x, d = self.section.mr_pb_p, self.section.x_PB_p, self.section.d_PB
                    else:
                        mr, x, d = self.section.mr_p, self.section.x_p, self.section.d
                    x_d = x / d
                    factor = min(0.5 * (1 + 2 / np.pi * np.arctan((self.section.mu_max - mr) / epsilon)),    #README: Wieso wird hier mit diesem factor gearbeitet? und nicht ienfahc mit qu_bend = 0 wie beim Mehrfehldträger?
                                 1 - 0.5 * (1 + 2 / np.pi * np.arctan((x_d - shift) / epsilon)))
                    qu_bend = factor * self.section.mu_max / (max(alpha_m) * self.system.l_tot ** 2)
                else:
                    # for all other cross-sections bending strength = 0
                    qu_bend = 0
            qu_shear = vu_p / (max(alpha_v) * self.system.l_tot)
        else:
            if qs_class_vorh[1] <= qs_class_erf[1]:
                qu_bend = self.section.mu_min / (min(alpha_m) * self.system.l_tot ** 2)
            else:
                # if the cross-section is not fulfilling the ductility criterion (e.g. required: EP, present PP) then
                # assign a value, which drops from the full bending strength fast towards 0 (for concrete sections)
                # or a value of 0 (for all other sections)
                if self.section.section_type[0:2] == "rc":
                    # for reinforced concrete cross-sections: smooth change to 0 load bearing capacity when roh<roh_min
                    # or roh>roh_zul (enables more efficient optimization)
                    epsilon = 1.0e-3
                    if qs_class_vorh[0] == 1:
                        shift = 0.35
                    else:
                        shift = 0.5
                    if rippe:
                        mr, x, d = self.section.mr_pb_n, self.section.x_PB_n, self.section.ds_PB
                    else:
                        mr, x, d = self.section.mr_n, self.section.x_n, self.section.ds
                    x_d = x / d
                    factor = min(0.5 * (1 + 2 / np.pi * np.arctan((self.section.mu_min - mr) / epsilon)),
                                 1 - 0.5 * (1 + 2 / np.pi * np.arctan((x_d - shift) / epsilon)))
                    qu_bend = factor * self.section.mu_min / (min(alpha_m) * self.system.l_tot ** 2)
                else:
                    # for all other cross-sections bending strength = 0
                    qu_bend = 0
            qu_shear = vu_n / (min(alpha_v) * self.system.l_tot)
        return min(qu_bend, qu_shear)

        # CHECK_26.11.2026 -- Vorschlag A (nicht aktiv): Feld UND Stuetze nachweisen, Minimum aus Feld, Stuetze, Querkraft
        # Problem: Oben wird nur das betragsmaessig groessere Moment nachgewiesen. Bei BeamContinuousSupEl
        #   (alpha_m = [-1/12, 1/24]) wird so nur die Stuetze geprueft, das Feld (ql^2/24) nie. Beispiel C25/30,
        #   h = 0.20 m, L = 7.5 m, Lage 1 D8/150, Lage 4 D16/150: mEd+ = 28.1 > mRd+ = 25.0 kNm/m, qu Code = 19.2 kN/m
        #   (genuegend), qu Feld = 10.7 kN/m < qd = 12.0 kN/m.
        # Weitere Punkte im bestehenden Stuetzen-Zweig (else), im Vorschlag mitkorrigiert:
        #   - Ductility-Pruefung mit qs_class_vorh[1] / qs_class_erf[1] (Feld) statt [0] (Stuetze).
        #   - factor: (mu_min - mr) hat bei negativen Momenten das falsche Vorzeichen. Fuer |mu_min| < |mr| (sproedes
        #     Versagen) ergibt sich factor ~ 1 statt ~ 0, fuer |mu_min| > |mr| factor ~ 0 statt ~ 1. Richtig: |mu| - |mr|.
        #     Praktisch wenig Wirkung, da Lage 4 heute immer >= Mindestbewehrung ist und qs_cl_erf = 3.
        #   - Querkraft mit min(alpha_v); fuer BeamContinuousSupEl ohne Wirkung (0.5 / 0.5), fuer BeamTwoSpan falsch.
        # Glaettungsfaktor je Vorzeichen unveraendert (arctan-Uebergang bei Mr und bei x/d = 0.35 bzw. 0.5).
        # Vorschlag (ersetzt den gesamten Block ab "if min(alpha_m) >= 0 ..."):
        #
        # def qu_biegung(i):
        #     # i = 1: Feld (positives Moment, alpha_m[1]); i = 0: Stuetze (negatives Moment, alpha_m[0])
        #     alpha = alpha_m[i]
        #     if alpha == 0:
        #         return np.inf  # kein Moment dieses Vorzeichens -> kein Nachweis
        #     mu = self.section.mu_max if i == 1 else self.section.mu_min
        #     if qs_class_vorh[i] <= qs_class_erf[i]:
        #         return mu / (alpha * self.system.l_tot ** 2)
        #     if self.section.section_type[0:2] != "rc":
        #         return 0
        #     if rippe:
        #         mr, x, d = ((self.section.mr_pb_p, self.section.x_PB_p, self.section.d_PB) if i == 1 else
        #                     (self.section.mr_pb_n, self.section.x_PB_n, self.section.ds_PB))
        #     else:
        #         mr, x, d = ((self.section.mr_p, self.section.x_p, self.section.d) if i == 1 else
        #                     (self.section.mr_n, self.section.x_n, self.section.ds))
        #     epsilon = 1.0e-3
        #     shift = 0.35 if qs_class_vorh[i] == 1 else 0.5
        #     factor = min(0.5 * (1 + 2 / np.pi * np.arctan((abs(mu) - abs(mr)) / epsilon)),
        #                  1 - 0.5 * (1 + 2 / np.pi * np.arctan((x / d - shift) / epsilon)))
        #     return factor * mu / (alpha * self.system.l_tot ** 2)
        #
        # qu_feld = qu_biegung(1)
        # qu_stuetze = qu_biegung(0)
        # # Querkraft am Auflager mit dem groessten Faktor; bei Einspannung/Durchlauf (Stuetzmoment vorhanden)
        # # ist oben Zug -> Widerstand mit ds (vu_n), sonst mit d (vu_p)
        # vu_auflager = vu_n if min(alpha_m) < 0 else vu_p
        # qu_shear = vu_auflager / (max(alpha_v) * self.system.l_tot)
        # return min(qu_feld, qu_stuetze, qu_shear)

    def calc_qk_zul_gzt(self, gamma_g=1.35, gamma_q=1.5):
        self.qk_zul_gzt = (self.qu - gamma_g * self.gk) / gamma_q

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
        #TODO: Everything for lx and ly!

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

        # calculation of deflections cracked for concrete sections self.section.section_type[0:2] = rc))
        section_material = self.section.section_type[0:2]
        self.unit_def = self.system.alpha_w * self.system.l_tot ** 4 / self.section.ei1  # deflection for q = 1, phi = 0

        #Faktor für Durchbiegung gerissen für phi = 0 (exkl. Kriechen) und phi = 2 (inkl. Kriechen). gemäss SIA262, (104)
        self.f_w_ger_2 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi,
                                                     self.section.h, self.section.d)
        self.f_w_ger_0 = RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, 0,
                                                     self.section.h, self.section.d)

        if self.requirements.install == "ductile":

            self.w_install = self.unit_def * (self.q_freq + self.q_per * (self.section.phi - 1))

            '''# Vereinfachte Berechnung für gerissene Durchbiegung mit SIA262:2025, Formel (104)
            self.w_install_ger = self.unit_def * self.q_freq * max(3.4,self.f_w_ger_2)  # SIA262:2025, Formel (104)'''
            # Detaillierte Berechnung Durchbiegung
            if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(102)
                self.w_install_ger = self.unit_def * (
                        self.q_per * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi, self.section.h, self.section.d)
                        + (self.q_freq - self.q_per) * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs,0, self.section.h,self.section.d)
                        - self.q_per
                        )

        elif self.requirements.install == "brittle":
            self.w_install = self.unit_def * (self.q_rare + self.q_per * (self.section.phi - 1))
            if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(102)
                    ''''# Vereinfachte Berechnung für gerissene Durchbiegung mit SIA262:2025, Formel (104)
                     self.w_install_ger = unit_def * self.q_rare * max(3.4,self.f_w_ger_2)  # SIA262:2025, Formel (104)'''

                    # Detaillierte Berechnung Durchbiegung
                    self.w_install_ger = unit_def * (
                        self.q_per * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs, self.section.phi, self.section.h, self.section.d)
                        + (self.q_rare - self.q_per) * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs,0, self.section.h, self.section.d)
                        - self.q_per
                        )

        self.w_use = self.unit_def * (self.q_freq - self.gk)
        if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(102)
                '''# Vereinfachte Berechnung für gerissene Durchbiegung mit SIA262:2025, Formel (104)
                self.w_use_ger = self.unit_def * self.q_freq * max(3.4,self.f_w_ger_2) # SIA262:2025, Formel (104)'''
                #Detaillierte Berechnung Durchbiegung
                self.w_use_ger = self.unit_def * (
                            (self.q_freq - self.q_per) * RectangularConcrete.f_w_ger(self.section.roh,
                                                                                     self.section.rohs, 0,
                                                                                     self.section.h, self.section.d)
                    )

        self.w_app = self.unit_def * (self.q_per * (1 + self.section.phi))
        if section_material == "rc":  # Alternative Durchbiegungsberechnung für Betonquerschnitte gem. SIA262,(102)
                    '''# Vereinfachte Berechnung für gerissene Durchbiegung mit SIA262:2025, Formel (104)
                    self.w_app_ger = self.unit_def * self.q_per * max(3.4,self.f_w_ger_2)  # SIA262:2025, Formel (104)'''
                    #Detaillierte Berechnung Durchbiegung
                    self.w_app_ger = self.unit_def * (
                            self.q_per * RectangularConcrete.f_w_ger(self.section.roh, self.section.rohs,
                                                                     self.section.phi,
                                                                     self.section.h, self.section.d)
                    )

        self.co2 = system.l_tot * (self.floorstruc.co2_Floor + self.section.co2)
        self.co2_a = system.l_tot * (self.floorstruc.co2_a_Floor + self.section.co2 / 60)

        # calculation first frequency (uncracked cross-section, method for cracked cross-section is not implemented jet)
        """
        self.f1 = self.calc_f1()
        # calculation of further vibration criteria for wooden cross-sections
        section_material = self.section.section_type[0:2]
        if section_material == "wd" or section_material == "rc":  # check for material type
            self.ei_b = max(self.section.ei_b,
                            self.floorstruc.ei)  # Berücksichtigung n.t. Bodenaufbau gemäss Beispielsammlung HBT)
            self.bm_rech = self.system.li_max / 1.1 * (self.ei_b / self.section.ei1) ** 0.25  # HBT Seite 46
            self.a_ed = self.calc_vib1()
            self.wf_ed, self.ve_ed = self.calc_vib2()
            if self.section.xi < 0.015:
                self.r1 = 1.0  # HBT S. 48
            elif self.section.xi < 0.025:
                self.r1 = 1.15  # HBT S. 48
            else:
                self.r1 = 1.25  # HBT S. 48
            self.ve_cd = self.requirements.alpha_ve_cd * 100 ** (self.f1 * self.section.xi - 1)
        """

        self.a_ed = 0
        self.wf_ed = 0
        self.ve_cd = 0
        self.ve_ed = 0
        self.r1 = 1.15
        self.f1 = 100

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
    '''
    def calc_f1(self):
        # calculates first frequency of system according to HBT, Seite 46
        kf2 = self.system.kf2
        l_rech = self.system.li_max
        section_material = self.section.section_type[0:2]
        if section_material == "rc":  # take cracked stiffness for calculation of concrete sections if section is cracked
            if self.mkd_p < self.section.mr_p and self.mkd_n > self.section.mr_n:
                eil = self.section.ei1
            else:
                eil = self.section.ei2
        else:
            eil = self.section.ei1
        m = self.m
 #       print("m =", m)
        f1 = kf2 * np.pi / (2 * l_rech ** 2) * (eil / m) ** 0.5  # HBT, Seite 46    #FEHLER WARNUNG IN COMPARISON ULS SLS
        return f1

    def calc_vib1(self, f0=700):
        # calculates a_Ed according to HBT, Seite 47
        f1 = self.f1
        m_gen = self.m * self.system.li_max / 2 * self.bm_rech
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
        wf_ed = self.system.alpha_w_f_cd * f * self.system.li_max ** 3 / (self.bm_rech * self.section.ei1)
        section_material = self.section.section_type[0:2]
        if section_material == "rc":  # take cracked stiffness for calculation of concrete sections
            eil = self.section.ei2
        else:
            eil = self.section.ei1
        ve_ed = 364 / (self.bm_rech * (self.m ** 3 * eil * 1e6) ** 0.25)        #FEHLER WARNUNG IN COMPARISON ULS SLS
        return wf_ed, ve_ed
    '''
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
