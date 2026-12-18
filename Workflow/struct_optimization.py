from scipy.optimize import direct
import struct_analysis
from scipy.optimize import basinhopping, Bounds, OptimizeResult  # import Minimierungsfunktion aus dem SyiPy-Paket
from scipy.optimize import minimize  # import Minimierungsfunktion aus dem SyiPy-Paket
import numpy as np
import optuna
import math
import itertools

# Vorhandene Bewehrungsdurchmesser [m]; wird auch von struct_analysis.RectangularConcrete importiert
BEWEHRUNG_D = [0.008, 0.010, 0.012, 0.014, 0.016, 0.018, 0.020, 0.022, 0.026, 0.030, 0.034, 0.040]

# Mindesthoehe Betonplatte fuer Schallschutz [m], falls der Bodenaufbau keinen Wert h_min_schall mitbringt
# (Werte fuer Mindestanforderungen, Zementestrich; aeltere Skripte ohne 261203_floors.py)
H_MIN_SCHALL_DEFAULT = {"massiv": 0.16, "Schuettung": 0.13}


def h_min_schall(floorstruc):
    # minimum concrete plate thickness for sound insulation: attribute h_min_schall of the floor structure (set by
    # the templates from 261203_floors.H_MIN_SCHALL, depends on floor and sound requirement), otherwise by floor name;
    # 0 if there is no requirement
    h = getattr(floorstruc, "h_min_schall", None)
    return h if h is not None else H_MIN_SCHALL_DEFAULT.get(floorstruc.name, 0.0)


def h_start(h0, bnd, step=0.01):
    # start value of a height for optuna.enqueue_trial: within the bounds bnd = (low, high) and on the grid
    # low + k * step of trial.suggest_float (enqueued values are not limited to the bounds by optuna)
    n_steps = math.floor((bnd[1] - bnd[0]) / step + 1e-9)
    return bnd[0] + min(max(round((h0 - bnd[0]) / step), 0), n_steps) * step


# SLS2 (vibration) penalty, taken from SDSD_Bieg together with opt_tcc (currently only used by tcc_rqs)
SLS2_FREQUENCY_PENALTY_WEIGHT = 25.0
SLS2_ACCELERATION_PENALTY_WEIGHT = 1e2
SLS2_WALKING_DEFLECTION_PENALTY_WEIGHT = 1e5
SLS2_VELOCITY_PENALTY_WEIGHT = 1e3

def calc_sls2_penalty(member):
    pen_f = member.requirements.f1 - member.f1
    pen_a = member.a_ed - member.requirements.a_cd
    pen_w = member.wf_ed - member.requirements.w_f_cdr1 * member.r1
    pen_v = member.ve_ed - member.ve_cd
    # f1 >= f1_required OR a_ed <= a_cd is sufficient -> the smaller of both penalties counts
    resonance_penalty = min(
        SLS2_FREQUENCY_PENALTY_WEIGHT * pen_f,
        SLS2_ACCELERATION_PENALTY_WEIGHT * pen_a,
    )
    return max(
        resonance_penalty,
        SLS2_WALKING_DEFLECTION_PENALTY_WEIGHT * pen_w,
        SLS2_VELOCITY_PENALTY_WEIGHT * pen_v,
        0.0,
    )


class RandomDisplacementBounds(object):
    # random displacement with bounds for basinhopping optimization
    def __init__(self, xmin, xmax, stepsize=0.1):
        self.xmin = xmin
        self.xmax = xmax
        self.stepsize = stepsize

    def __call__(self, x):
        """take a random step but ensure the new position is within the bounds """
        min_step = np.maximum(self.xmin - x, -self.stepsize)
        max_step = np.minimum(self.xmax - x, self.stepsize)

        random_step = np.random.uniform(low=min_step, high=max_step, size=x.shape)
        xnew = x + random_step

        return xnew



# define database
database_name = "database_261009.db"
# database_name = "dummy_sustainability.db"  # define database name
# create_dummy_database.create_database(database_name)  # create database


# create floor structure for solid reinforced concrete cross-section
bodenaufbau_rcdecke = [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                       ["'Unterlagsboden Zement, 85 mm'", False, False],
                       ["'Glaswolle'", 0.03, False]]
bodenaufbau_rc = struct_analysis.FloorStruc(bodenaufbau_rcdecke, database_name, name="massiv")

# create floor structure for ribbed reinforced concrete cross-section
bodenaufbau_rcdecke_slim = [["'Parkett 2-Schicht werkversiegelt, 11 mm'", False, False],
                       ["'Unterlagsboden Zement, 85 mm'", False, False],
                       ["'Glaswolle'", 0.03, False],["'Kies gebrochen'", 0.06, False]]
bodenaufbau_rc_rib = struct_analysis.FloorStruc(bodenaufbau_rcdecke_slim, database_name, name="Schuettung")




# ----------------------------------------------------------------------------------------------------------------------
# OPTIMIZATION OF RECTANGULAR CONCRETE CROSS-SECTIONS
# .......................................................................................................................
def opt_rc_rec(m, to_opt="GWP", criterion="ULS", max_iter=100, h_min=0.2, alg="TPE"):
    # Definition des stabilen, spanweitenabhängigen Startwerts L/25
    l0 = m.li_max
    h0 = l0 / 25

    # =========================================================================
    # FALL 1: DURCHLAUFTRÄGER / TRÄGER MIT STÜTZMOMENT
    # gemeinsame Optimierung von h, di_xu (Feld unten) und di_xo (Stütze oben)
    # Stababstände s_xu, s_xo und die y-Lagen bleiben fix.
    # =========================================================================
    if min(m.system.alpha_m) < 0:
        optimise = "feld_stuetze"
        bh = (max(0.08, m.section.hmin_c, h_min_schall(m.floorstruc)), 0.8)
        di_xu_kandidaten = [d for d in BEWEHRUNG_D if max(0.008, m.section.di_xu_min) <= d <= 0.04]
        di_xo_kandidaten = [d for d in BEWEHRUNG_D if max(0.008, m.section.di_xo_min) <= d <= 0.04]

        # Fixe Werte aus dem Querschnitt auslesen
        b = m.section.b
        s_xu, s_xo = m.section.bw[0][1], m.section.bw[1][1]  # Stababstände fix
        di_yu, s_yu = 0.008, m.section.bw[2][1]  # 2. Lage fix: Start mit kleinstem Durchmesser
        di_yo, s_yo = 0.008, m.section.bw[3][1]  # 3. Lage fix: Start mit kleinstem Durchmesser
        di_bw, s_bw, n_bw = m.section.bw_bg[0], m.section.bw_bg[1], m.section.bw_bg[2]
        phi, c_nom, xi, jnt_srch = m.section.phi, m.section.c_nom, m.section.xi, m.section.joint_surcharge
        co, st = m.section.concrete_type, m.section.rebar_type

        add_arg = [m.system, co, st, b, s_xu, s_xo, di_yu, s_yu, di_yo, s_yo,
                   m.floorstruc, m.requirements, to_opt, criterion, m.g2k, m.qk_area, optimise]

        def objective(trial):
            h = trial.suggest_float("h", bh[0], bh[1], step=0.01)
            di_xu = trial.suggest_categorical("di_xu", di_xu_kandidaten)
            di_xo = trial.suggest_categorical("di_xo", di_xo_kandidaten)
            try:
                return rc_rqs([h, di_xu, di_xo], add_arg, alg)
            except Exception:
                return 1e20

        # multivariate=True: TPE modelliert die Abhängigkeit h <-> di_xu <-> di_xo gemeinsam
        study = optuna.create_study(direction="minimize",
                                    sampler=optuna.samplers.TPESampler(seed=42, multivariate=True))
        # Statisch solider Schätzwert für die Stütze, gekoppelt an die Spannweite (nur als Startpunkt)
        di_xo_schaetzwert = max(0.012, min(0.032, 0.008 + (l0 - 4.0) * 0.002))
        study.enqueue_trial({
            # start value within the bounds (enqueued values are not limited by optuna, e.g. h_min_schall)
            "h": h_start(h0, bh),
            "di_xu": min(di_xu_kandidaten, key=lambda d: abs(d - m.section.bw[0][0])),
            "di_xo": min(di_xo_kandidaten, key=lambda d: abs(d - di_xo_schaetzwert)),
        })
        # 3 statt 2 Variablen -> 5 * max_iter Trials. Test 03.12.2026 (C25/30, BeamContinuousSupEl, ENV/GWP), Vergleich
        # mit vollständiger Suche über alle h/di_xu/di_xo: L = 10 m braucht ca. 200, L = 12 m ca. 500 Trials bis zum
        # exakten Optimum. Ein Trial dauert ca. 3 ms -> 500 Trials ca. 2 s.
        study.optimize(objective, n_trials=5 * max_iter)

        h = study.best_params["h"]
        di_xu = study.best_params["di_xu"]
        di_xo = study.best_params["di_xo"]

        #lokale Nachsuche nach TPE: Nachbarn h +-5 cm (1-cm-Schritte), di_xu und di_xo je
        # +-2 Durchmesser (274 Nachbarn), wiederholen bis keine Verbesserung. TPE allein lag im Test bei L = 12 m mit
        # max_iter = 50 noch 4-7 % über dem exakten Optimum. Gleiche Nachbarschaft wie Fall 2: mit nur +-1 cm / +-1
        # Durchmesser kann die Suche in einem lokalen Optimum hängen bleiben, wenn ein kleineres h gleichzeitig einen
        # deutlich grösseren Durchmesser braucht.
        best = (study.best_value, h, di_xu, di_xo)
        verbessert = True
        while verbessert:
            verbessert = False
            _, h_b, xu_b, xo_b = best
            iu, io = di_xu_kandidaten.index(xu_b), di_xo_kandidaten.index(xo_b)
            for k in range(-5, 6):
                h_n = round(h_b + 0.01 * k, 2)
                if not bh[0] - 1e-9 <= h_n <= bh[1] + 1e-9:
                    continue
                for du in (-2, -1, 0, 1, 2):
                    for do in (-2, -1, 0, 1, 2):
                        if (k, du, do) == (0, 0, 0):
                            continue
                        if not (0 <= iu + du < len(di_xu_kandidaten) and 0 <= io + do < len(di_xo_kandidaten)):
                            continue
                        var_n = [h_n, di_xu_kandidaten[iu + du], di_xo_kandidaten[io + do]]
                        try:
                            wert = rc_rqs(var_n, add_arg, alg)
                        except Exception:
                            continue
                        if wert < best[0] - 1e-9:
                            best = (wert, *var_n)
                            verbessert = True
        _, h, di_xu, di_xo = best

    # =========================================================================
    # FALL 2: SIMPLE BEAM / EINFELDTRÄGER
    # =========================================================================
    else:
        # Optimierung mit TPE-Algorithmus (Optuna)
        optimise = "unten"
        di_xu0 = m.section.bw[0][0]

        bh = (max(0.08, m.section.hmin_c, h_min_schall(m.floorstruc)), 0.8)

        bdi_xu = (max(0.008, m.section.di_xu_min), 0.04)

        bounds = [bh, bdi_xu]

        # Fixe Werte aus dem Querschnitt auslesen
        b = m.section.b
        s_xu, s_xo = m.section.bw[0][1], m.section.bw[1][1]  # Stababstände fix
        di_xo = 0.008  # 4. Lage fix: Start mit kleinstem Durchmesser, RectangularConcrete setzt max(8 mm, Mindestbewehrung)
        di_yu, s_yu = 0.008, m.section.bw[2][1]  # 2. Lage fix: Start mit kleinstem Durchmesser
        di_yo, s_yo = 0.008, m.section.bw[3][1]  # 3. Lage fix: Start mit kleinstem Durchmesser
        di_bw, s_bw, n_bw = m.section.bw_bg[0], m.section.bw_bg[1], m.section.bw_bg[2]
        phi, c_nom, xi, jnt_srch = m.section.phi, m.section.c_nom, m.section.xi, m.section.joint_surcharge
        co, st = m.section.concrete_type, m.section.rebar_type

        add_arg = [
            m.system, co, st, b,
            s_xu, di_xo, s_xo,
            di_yu, s_yu,
            di_yo, s_yo,
            m.floorstruc, m.requirements,
            to_opt, criterion,
            m.g2k, m.qk_area,
            optimise
        ]

        di_xu_kandidaten = [
            d for d in BEWEHRUNG_D
            if bounds[1][0] <= d <= bounds[1][1]
        ]

        def objective(trial):

            h = trial.suggest_float(
                "h",
                bounds[0][0],
                bounds[0][1],
                step=0.01
            )

            di_xu = trial.suggest_categorical(
                "di_xu",
                di_xu_kandidaten
            )

            try:
                return rc_rqs([h, di_xu], add_arg, alg)
            except Exception:
                return 1e20

        study = optuna.create_study(
            direction="minimize",
            sampler=optuna.samplers.TPESampler(seed=42)
        )

        study.enqueue_trial({
            # start value within the bounds (enqueued values are not limited by optuna, e.g. h_min_schall)
            "h": h_start(h0, bounds[0]),
            "di_xu": min(di_xu_kandidaten, key=lambda d: abs(d - di_xu0)),
        })

        study.optimize(
            objective,
            n_trials=max_iter
        )

        h = study.best_params["h"]
        di_xu = study.best_params["di_xu"]

        # lokale Nachsuche nach TPE: Nachbarn h +-5 cm (1-cm-Schritte) und di_xu +-2 Durchmesser
        # (54 Nachbarn), wiederholen bis keine Verbesserung. TPE allein lag im Test (C25/30, L = 10/12 m,
        # max_iter = 100) noch 3-5 % über dem exakten Optimum. Mit nur +-1 cm / +-1 Durchmesser blieb die Suche bei
        # L = 12 m in einem lokalen Optimum hängen (h 0.53/D26 statt h 0.49/D30: kleineres h braucht gleichzeitig
        # einen grösseren Durchmesser).
        best = (study.best_value, h, di_xu)
        verbessert = True
        while verbessert:
            verbessert = False
            _, h_b, xu_b = best
            iu = di_xu_kandidaten.index(xu_b)
            for k in range(-5, 6):
                h_n = round(h_b + 0.01 * k, 2)
                if not bh[0] - 1e-9 <= h_n <= bh[1] + 1e-9:
                    continue
                for du in (-2, -1, 0, 1, 2):
                    if (k, du) == (0, 0) or not 0 <= iu + du < len(di_xu_kandidaten):
                        continue
                    var_n = [h_n, di_xu_kandidaten[iu + du]]
                    try:
                        wert = rc_rqs(var_n, add_arg, alg)
                    except Exception:
                        continue
                    if wert < best[0] - 1e-9:
                        best = (wert, *var_n)
                        verbessert = True
        _, h, di_xu = best

    # Generierung des optimierten End-Querschnitts
    optimized_section = struct_analysis.RectangularConcrete(co, st, b, h, di_xu, s_xu, di_xo, s_xo, di_yu, s_yu, di_yo,
                                                            s_yo, di_bw, s_bw, n_bw, phi, c_nom, xi, jnt_srch)
    return optimized_section


# inner function for optimizing reinforced concrete section
def rc_rqs(var, add_arg, alg="basinhoppin"):

    optimise = add_arg[-1]

    if optimise == "feld":

        # Stufe 1 (Durchlaufträger): h, di_xu variabel; s_xu, s_xo fix
        h, di_xu = var

        system = add_arg[0]
        concrete = add_arg[1]
        reinfsteel = add_arg[2]
        b = add_arg[3]

        s_xu = add_arg[4]
        di_xo = add_arg[5]
        s_xo = add_arg[6]

        di_yu, s_yu = add_arg[7:9]
        di_yo, s_yo = add_arg[9:11]

        floorstruc = add_arg[11]
        criteria = add_arg[12]
        to_opt = add_arg[13]
        criterion = add_arg[14]
        g2k = add_arg[15]
        qk = add_arg[16]

    elif optimise == "unten":

        # Einfeldträger: h, di_xu variabel; s_xu, di_xo, s_xo fix
        h, di_xu = var

        system = add_arg[0]
        concrete = add_arg[1]
        reinfsteel = add_arg[2]
        b = add_arg[3]

        s_xu = add_arg[4]
        di_xo = add_arg[5]
        s_xo = add_arg[6]

        di_yu, s_yu = add_arg[7:9]
        di_yo, s_yo = add_arg[9:11]

        floorstruc = add_arg[11]
        criteria = add_arg[12]
        to_opt = add_arg[13]
        criterion = add_arg[14]
        g2k = add_arg[15]
        qk = add_arg[16]

    # Zweig für die gemeinsame Optimierung (Durchlaufträger)
    elif optimise == "feld_stuetze":
        # h, di_xu, di_xo variabel; s_xu, s_xo und y-Lagen fix
        h, di_xu, di_xo = var
        system, concrete, reinfsteel, b = add_arg[0:4]
        s_xu, s_xo = add_arg[4:6]
        di_yu, s_yu = add_arg[6:8]
        di_yo, s_yo = add_arg[8:10]
        floorstruc, criteria, to_opt, criterion, g2k, qk = add_arg[10:16]
    # Die Durchbiegungsabfrage unten (3. Fall, "else") gilt auch für "feld_stuetze".

    # Querschnitt erzeugen
    section = struct_analysis.RectangularConcrete(concrete, reinfsteel, b, h, di_xu, s_xu, di_xo, s_xo, di_yu, s_yu,
                                                  di_yo, s_yo)

    # create member
    member = struct_analysis.Member1D(section, system, floorstruc, criteria, g2k, qk)
    member.calc_qk_zul_gzt()  # calculate admissible live load

    # define penalty1, if ULS is not fulfilled
    penalty1 = 1e3 * max(member.qk - member.qk_zul_gzt, 0)

    # define penalty2, if SLS1 (deflections) are not fulfilled
    # 1. Fall: Reine Kragarme oder Bauteile mit reinem negativen Moment ("oben")
    if optimise == "oben":
        if abs(member.mkd_n) < abs(member.section.mr_n): #falls Biegemoment kleiner ist als Rissmoment ist QS ungerissen
            d1, d2, d3 = [member.w_install - member.w_install_adm, member.w_use - member.w_use_adm,
                          member.w_app - member.w_app_adm] #Durchbiegung ungerissen
        else:
            d1, d2, d3 = [member.w_install_ger - member.w_install_adm, member.w_use_ger - member.w_use_adm,
                          member.w_app_ger - member.w_app_adm] #Durchbiegung gerissen?

    # 2. Fall: Reiner Einfeldträger ("unten") -> Prüft nur das Feld
    elif optimise == "unten":
        if member.mkd_p < member.section.mr_p: #falls positives Biegemoment kleiner ist als Rissmoment, ist QS ungerissen
            d1, d2, d3 = [member.w_install - member.w_install_adm, member.w_use - member.w_use_adm,
                          member.w_app - member.w_app_adm] #Durchbiegung ungerissen
        else:
            d1, d2, d3 = [member.w_install_ger - member.w_install_adm, member.w_use_ger - member.w_use_adm,
                          member.w_app_ger - member.w_app_adm]

    # 3. Fall: Der Durchlaufträger ("feld_stuetze")
    else:
        # UNGERISSEN NUR WENN: Feld ungerissen UND Stütze ungerissen
        # Hinweis: Da mr_n negativ definiert ist, prüfen wir mit absoluten Werten.
        if member.mkd_p < member.section.mr_p and abs(member.mkd_n) < abs(member.section.mr_n):
            # Für beide Bereiche ist Biegemoment < Rissmoment und somit Zustand I -> Ungerissen
            d1, d2, d3 = [member.w_install - member.w_install_adm,
                          member.w_use - member.w_use_adm,
                          member.w_app - member.w_app_adm]
        else:
            # Sobald für Feld ODER Stütze das Biegemoment > Rissmoment wird, gilt Zustand II -> Gerissen rechnen
            d1, d2, d3 = [member.w_install_ger - member.w_install_adm,
                          member.w_use_ger - member.w_use_adm,
                          member.w_app_ger - member.w_app_adm]

    penalty2 = 1e5 * max(d1, d2, d3, 0)



    # define penalty3, if SLS2 (vibrations) are not fulfilled
    #für rc_rec wird kein Schwingungsnachweis geführt
    penalty3 = 0

    # define penalty4, if fire resistance is not fulfilled
    member.get_fire_resistance()
    penalty4 = max(member.requirements.t_fire - member.fire_resistance, 0)

    # optimize ULS only
    if criterion == "ULS":
        if to_opt == "GWP":
            return member.section.co2 * (1 + penalty1)
        elif to_opt == "h":
            return member.section.h * (1 + penalty1)

    # optimize SLS1 (deflections). Make sure, that also ULS is fulfilled
    elif criterion == "SLS1":
        if to_opt == "GWP":
            return member.section.co2 * (1 + penalty2)
        elif to_opt == "h":
            return member.section.h * (1 + penalty2)

    # optimize SLS2 (vibrations). Make sure, that also ULS is fulfilled
    elif criterion == "SLS2":
        if to_opt == "GWP":
            to_minimize = member.section.co2 * (1 + penalty3)
            return to_minimize
        elif to_opt == "h":
            to_minimize = member.section.h * (1 + penalty3)
            return to_minimize

    # optimize fire resistance only
    elif criterion == "FIRE":
        if to_opt == "GWP":
            return member.section.co2 * (1 + penalty4)
        elif to_opt == "h":
            return member.section.h * (1 + penalty4)

    # optimize solution, which fulfills all requirements (ULS, SLS1 and SLS2, FIRE)
    elif criterion == "ENV":
        if to_opt == "GWP":
            to_minimize = member.section.co2 * (1 + penalty1 + penalty2 + penalty3 + penalty4)
        elif to_opt == "h":
            to_minimize = member.section.h * (1 + penalty1 + penalty2 + penalty3 + penalty4)
    else:
        to_minimize = 99
        print("criterion " + criterion + " is not defined")
        print("criterion has to be 'ULS', 'SLS1', 'SLS2', 'FIRE' or 'ENV'")

    return to_minimize






#OPTIMIZATION OF RIB CONCRETE CROSS-SECTIONS
#.......................................................................................................................
# zulässige Rippenabstände b [m] für opt_rc_rib: 1.0, 1.5, ..., 3.5 m. Als Zahl mit Schrittweite (nicht als Kategorie),
# damit TPE benachbarte Abstände als ähnlich erkennt; mit Kategorien blieb die Suche bei 9 und 12 m teils hängen
B_MIN_RCRIB, B_MAX_RCRIB, B_STEP_RCRIB = 1.0, 3.5, 0.5


def opt_rc_rib(m, to_opt="GWP", criterion="ULS", max_iter=100, alg="basinhoppin"):
    # definition of initial values for variables, which are going to be optimized
    h_w0 = m.section.h - m.section.h_f  # start value for height corresponds to 1/20 of system length
    h_f0 = m.section.h_f
    di_x_w0 = m.section.bw_r[0]  # start value for rebar diameter 40 mm
    di_pb_bw0 = m.section.bw_bg_r[0]  # start value for rebar diameter 8 mm
    b_w0 = m.section.b_w
    b0 = m.section.b

    # Fallunterscheidung für Bodenaufbau, falls die Flanchstärke über 16 cm ist (Mindestanforderung Schallschutz)
    # kann der Bodenaufbau reduziert werden auf den Aufbau ohne Schüttung
    # if m.section.h_f >= 0.16:
    #    floorstruc = bodenaufbau_rc
    #    m.floorstruc = bodenaufbau_rc
    # else:
    #    floorstruc = bodenaufbau_rc_rib
    #    m.floorstruc = bodenaufbau_rc_rib

    # Definition von maximaler effektiver Breite beff für Einfeldträger (Optimierung Durchlaufträger aktuell in anderem File)
    l0 = m.li_max
    b_eff_max = 2 * 0.2 * l0 + b_w0  # max.eff. Breite mit l0 =l für Einfeldträger: 2*beff,i + bw und beff,i,max = 0.2*l0

    var0 = [h_w0, h_f0, di_x_w0, b_w0, b0, di_pb_bw0] #Höhe Steg, Höhe Flanch, Durchmesser Längsbewehrung Steg, Breite Steg, Abstand Rippen, Durchmesser Bügelbewehrung Steg

    # define bounds of variables
    # flange height fixed to the minimum (Schallschutz, see h_min_schall)
    h_fix = max(0.08, m.section.hmin_c, h_min_schall(m.floorstruc))
    bh_f = (h_fix, h_fix)
    # bh_f = (max(0.08, m.section.hmin_c, h_min_schall(m.floorstruc)), 0.5)  # h_f_max_dynamisch)

    # bh_f = (max(0.08, m.section.hmin_c), 0.5)  # height between max(8 cm, Mindestplattenstärke für 4 Bewehrungslsagen) and 50 cm
    bh_w = (0.1, 1.2)  # height between 10 cm and 2.0 m
    bdi_x_w = (0.008, 0.04)  # diameter of rebars between 8 mm and 40 mm
    bdi_pb_bw = (0.008, 0.016)  # diameter of rebars between 8mm and 16 mm for stirrups
    # Statische Grenze für Rippenbreite. Das exakte bewehrungsabhängige Minimum wird dynamisch über eine Penalty in der Zielfunktion erzwungen.
    bb_w = (0.15, 0.4)  # 15 cm entspricht Mindeststegbreite für R60

    # Dynamische Grenze für Rippenbreite
    # b_w_min_c = (2 * m.section.c_nom +  # 2 * Überdeckung
    #                  0.032 * (m.section.bw_r[1] - 1)  # (n-1) * Grösstkorn zwischen Bew.-Stäben in Längsrichtung
    #                  + 2 * m.section.bw_bg_r[0]  # 2 * Bügeldurchmesser
    #                  + m.section.bw_r[0] * m.section.bw_r[1]  # n * Durchmesser
    #                  +0.03 )
    # bb_w = (max(0.15, b_w_min_c), 0.4)  # rib width between 15 and 40 cm # 15 cm entspricht Mindeststegbreite für R60

    bb = (B_MIN_RCRIB, B_MAX_RCRIB)  # rib spacing, in steps of B_STEP_RCRIB
    #bb = (1.0,
    #     1.0)  # rib spacing between 0.4 und 3.8 m (max Rippenbreite für Einfeldträger, sodass GZT für Platte in Querrichtung i.O.)

    bounds = [bh_w, bh_f, bdi_x_w, bb_w, bb, bdi_pb_bw]

    s_xu, s_xo = m.section.bw[0][1], m.section.bw[1][1]
    di_xu, di_xo = max(0.008, m.section.di_xu_min, m.section.bw[0][0]), max(0.008, m.section.di_xo_min,
                                                                            m.section.bw[1][0])  #

    s_pb_bw, n_pb_bw = m.section.bw_bg_r[1], m.section.bw_bg_r[2]
    n_x_w = m.section.bw_r[1]
    n_lagen = 1
    phi, c_nom, xi, jnt_srch = m.section.phi, m.section.c_nom, m.section.xi, m.section.joint_surcharge

    co, st = m.section.concrete_type, m.section.rebar_type
    add_arg = [m.system, co, st, l0, di_xu, s_xu, di_xo, s_xo, n_x_w, s_pb_bw, n_pb_bw, m.floorstruc,
               m.requirements, to_opt, criterion, m.g2k, m.qk_area, c_nom, phi, xi, jnt_srch]

    # alg: "systematic" -> alle Kombinationen prüfen (search_rc_rib_systematic), sonst TPE mit max_iter Versuchen

    # zulässige Werte (für beide Suchen)

    BEWEHRUNG_D = [
        0.008, 0.010, 0.012, 0.014,
        0.016, 0.018, 0.020, 0.022,
        0.026, 0.030, 0.034, 0.040
    ]

    BUEGEL_D = [
        0.008, 0.010, 0.012, 0.014, 0.016
    ]

    N_X_W = [1, 2, 3, 4, 5, 6, 7, 8] #Anzahl Bewehrungsstäbe in Rippe unten

    N_LAGEN = [1, 2]
    # ggf. vergrössern falls konstruktiv zulässig

    di_x_w_kandidaten = [
        d for d in BEWEHRUNG_D
        if bdi_x_w[0] <= d <= bdi_x_w[1]
    ]

    di_pb_bw_kandidaten = [
        d for d in BUEGEL_D
        if bdi_pb_bw[0] <= d <= bdi_pb_bw[1]
    ]

    if alg == "systematic":
        n_b = round((bb[1] - bb[0]) / B_STEP_RCRIB)
        h_w, h_f, di_x_w, b_w, b, di_pb_bw, n_x_w, n_lagen = search_rc_rib_systematic(
            add_arg, h_fix, bh_w, bb_w, [bb[0] + i * B_STEP_RCRIB for i in range(n_b + 1)], di_x_w_kandidaten,
            di_pb_bw_kandidaten, N_X_W, N_LAGEN)
        return struct_analysis.RibbedConcrete(co, st, l0, b, b_w, h_f + h_w, h_f, di_xu, s_xu, di_xo, s_xo, di_x_w, n_x_w,
                                              di_pb_bw, s_pb_bw, n_pb_bw, n_lagen, phi, c_nom, xi, jnt_srch)

    # TPE-Algorithmus mit Optuna

    def objective_rib(trial):

        h_w = trial.suggest_float(
            "h_w",
            bh_w[0],
            bh_w[1],
            step=0.01
        )

        h_f = trial.suggest_float(
            "h_f",
            bh_f[0],
            bh_f[1],
            step=0.01
        )

        b_w = trial.suggest_float(
            "b_w",
            bb_w[0],
            bb_w[1],
            step=0.01
        )

        b = trial.suggest_float(
            "b",
            bb[0],
            bb[1],
            step=B_STEP_RCRIB
        )

        di_x_w = trial.suggest_categorical(
            "di_x_w",
            di_x_w_kandidaten
        )

        di_pb_bw = trial.suggest_categorical(
            "di_pb_bw",
            di_pb_bw_kandidaten
        )

        n_x_w = trial.suggest_categorical(
            "n_x_w",
            N_X_W
        )

        n_lagen = trial.suggest_categorical(
            "n_lagen",
            N_LAGEN
        )

        try:

            return rc_rib_rqs(
                [
                    h_w,
                    h_f,
                    di_x_w,
                    b_w,
                    b,
                    di_pb_bw,
                    n_x_w,
                    n_lagen
                ],
                add_arg,
                alg="TPE"
            )

        except Exception:
            return 1e20

    study = optuna.create_study(
        direction="minimize",
        sampler=optuna.samplers.TPESampler(seed=42)
    )

    study.enqueue_trial({

        "h_w": round(h_w0 / 0.01) * 0.01,
        "h_f": h_start(h_f0, bh_f),  # within the bounds (h_min_schall)

        "di_x_w": min(
            di_x_w_kandidaten,
            key=lambda d: abs(d - di_x_w0)
        ),

        "b_w": round(b_w0 / 0.01) * 0.01,
        # start value on the grid bb[0] + k * B_STEP_RCRIB and within the bounds
        "b": min(max(bb[0] + round((b0 - bb[0]) / B_STEP_RCRIB) * B_STEP_RCRIB, bb[0]), bb[1]),

        "di_pb_bw": min(
            di_pb_bw_kandidaten,
            key=lambda d: abs(d - di_pb_bw0)
        ),

        "n_x_w": n_x_w,

        "n_lagen": n_lagen
    })

    study.optimize(
        objective_rib,
        n_trials=max_iter
    )

    h_w = study.best_params["h_w"]
    h_f = study.best_params["h_f"]
    di_x_w = study.best_params["di_x_w"]
    b_w = study.best_params["b_w"]
    b = study.best_params["b"]
    di_pb_bw = study.best_params["di_pb_bw"]
    n_x_w = study.best_params["n_x_w"]
    n_lagen = study.best_params["n_lagen"]
    if n_lagen == 2 and n_x_w == 1:  # wie in rc_rib_rqs: ein einzelner Stab liegt immer in einer Lage
        n_lagen = 1

    optimized_section = struct_analysis.RibbedConcrete(co, st, l0, b, b_w, h_f + h_w, h_f, di_xu, s_xu, di_xo, s_xo,
                                                       di_x_w, n_x_w, di_pb_bw, s_pb_bw, n_pb_bw, n_lagen, phi, c_nom, xi,
                                                       jnt_srch)
    # print(l0,round(b,5),round(b_w,5), round(h_w,5), round(h_f,5), di_x_w)

    return optimized_section


def search_rc_rib_systematic(add_arg, h_f, bh_w, bb_w, b_values, di_x_w_values, di_pb_bw_values, n_x_w_values,
                             n_lagen_values):
    # SYSTEMATISCHE SUCHE (alg = "systematic"): prüft alle Kombinationen aus Rippenabstand b, Stabdurchmesser, Anzahl
    # Stäbe, Lagen und Bügeldurchmesser. Kein Zufall, max_iter wird nicht verwendet. Pro Kombination werden direkt
    # bestimmt:
    #   b_w: kleinste Rippenbreite (auf 1 cm aufgerundet), in der die Bewehrung Platz hat (rib_b_w_required);
    #        bis 3 cm breiter nur, wenn damit keine Steghöhe zulässig (oder besser als das bisherige Resultat) ist
    #   h_w: kleinste Steghöhe (1-cm-Schritte), die alle Nachweise erfüllt (gleiche Nachweise wie TPE: rc_rib_rqs)
    # return: [h_w, h_f, di_x_w, b_w, b, di_pb_bw, n_x_w, n_lagen] des Querschnitts mit dem kleinsten GWP (rsp. h)
    concrete, reinfsteel, l0, di_xu, s_xu, di_xo, s_xo = add_arg[1:8]
    s_pb_bw, n_pb_bw = add_arg[9], add_arg[10]
    to_opt, c_nom, phi, xi, jnt_srch = add_arg[13], add_arg[17], add_arg[18], add_arg[19], add_arg[20]
    i_min, i_max = round(bh_w[0] * 100), round(bh_w[1] * 100)  # Steghöhe in cm

    def build(i_h, combi):
        di_x_w, b_w, b, di_pb_bw, n_x_w, n_lagen = combi
        return struct_analysis.RibbedConcrete(concrete, reinfsteel, l0, b, b_w, h_f + i_h / 100, h_f, di_xu, s_xu,
                                              di_xo, s_xo, di_x_w, n_x_w, di_pb_bw, s_pb_bw, n_pb_bw, n_lagen, phi,
                                              c_nom, xi, jnt_srch)

    def target(i_h, combi):
        # Zielwert ohne Strafwerte: GWP oder Höhe des Querschnitts
        section = build(i_h, combi)
        return section.co2 if to_opt == "GWP" else section.h

    def objective(i_h, combi):
        # Zielwert inkl. Strafwerte für nicht erfüllte Nachweise
        di_x_w, b_w, b, di_pb_bw, n_x_w, n_lagen = combi
        return rc_rib_rqs([i_h / 100, h_f, di_x_w, b_w, b, di_pb_bw, n_x_w, n_lagen], add_arg, alg="TPE")

    def is_feasible(i_h, combi):
        # alle Nachweise erfüllt <=> keine Strafwerte (1e-6: nur Rundung der Gleitkommazahlen)
        return objective(i_h, combi) <= target(i_h, combi) * (1 + 1e-6)

    def is_ductile(i_h, combi):
        # Mindestbewehrung der Rippe: Biegewiderstand >= Rissmoment (wird mit zunehmender Höhe ungünstiger)
        section = build(i_h, combi)
        return section.mu_max >= section.mr_pb_p

    def highest_better(combi, best_value):
        # grösste Steghöhe [cm], mit der die Kombination noch besser wäre als best_value, None: keine
        # (GWP und Höhe nehmen linear mit der Steghöhe zu)
        low, high = target(i_min, combi), target(i_max, combi)
        if low >= best_value:
            return None
        if high < best_value:
            return i_max
        i_h = min(i_min + math.ceil((best_value - low) / (high - low) * (i_max - i_min)), i_max)
        while target(i_h, combi) >= best_value:
            i_h -= 1
        return i_h

    def smallest_height(combi, top):
        # kleinste zulässige Steghöhe [cm] <= top durch Halbieren, None: keine zulässig. Alle Nachweise werden mit der
        # Höhe günstiger ausser der Mindestbewehrung -> zuerst die grösste Höhe suchen, die diese noch erfüllt
        if not is_feasible(top, combi):
            if is_ductile(top, combi) or not is_ductile(i_min, combi):
                return None
            low, high = i_min, top  # low: Mindestbewehrung erfüllt, high: nicht erfüllt
            while high - low > 1:
                mid = (low + high) // 2
                if is_ductile(mid, combi):
                    low = mid
                else:
                    high = mid
            top = low
            if not is_feasible(top, combi):
                return None
        low, high = i_min - 1, top
        while high - low > 1:
            mid = (low + high) // 2
            if is_feasible(mid, combi):
                high = mid
            else:
                low = mid
        return high

    def b_w_min(di_x_w, n_x_w, di_pb_bw, n_lagen):
        # kleinste Rippenbreite [cm], auf 1 cm aufgerundet
        b_w = max(rib_b_w_required(c_nom, di_x_w, n_x_w, di_pb_bw, n_lagen), bb_w[0])
        return math.ceil(round(b_w * 100, 6))

    best_value, best = math.inf, None
    for b, di_pb_bw, di_x_w, n_x_w, n_lagen in itertools.product(sorted(b_values, reverse=True), di_pb_bw_values,
                                                                 sorted(di_x_w_values, reverse=True), n_x_w_values,
                                                                 n_lagen_values):
        if n_x_w == 1 and n_lagen == 2:  # ein einzelner Stab liegt immer in einer Lage
            continue
        i_b_w = b_w_min(di_x_w, n_x_w, di_pb_bw, n_lagen)
        for i in range(i_b_w, min(i_b_w + 3, round(bb_w[1] * 100)) + 1):
            combi = (di_x_w, i / 100, b, di_pb_bw, n_x_w, n_lagen)
            top = highest_better(combi, best_value)
            if top is None:  # kann nicht besser werden als das bisher beste Resultat -> überspringen
                break
            i_h = smallest_height(combi, top)
            if i_h is not None:
                best_value = target(i_h, combi)
                best = [i_h / 100, h_f, di_x_w, i / 100, b, di_pb_bw, n_x_w, n_lagen]
                break

    if best is None:
        # kein zulässiger Querschnitt: der mit den kleinsten Strafwerten bei grösster Höhe (wird als unzulässig ausgegeben)
        candidates = [(d, b_w_min(d, n, bg, l) / 100, b, bg, n, l) for b, d, n, l, bg in itertools.product(
            b_values, di_x_w_values, n_x_w_values, n_lagen_values, di_pb_bw_values) if not (n == 1 and l == 2)]
        d, b_w, b, bg, n, l = min((c for c in candidates if c[1] <= bb_w[1]), key=lambda c: objective(i_max, c))
        best = [bh_w[1], h_f, d, b_w, b, bg, n, l]
    return best


# inner function for optimizing reinforced concrete section
def rib_b_w_required(c_nom, di_x_w, n_x_w, di_pb_bw, n_lagen):
    # required rib width for the current longitudinal bars (di_x_w, n_x_w) and stirrups (di_pb_bw)
    b_w_min_c = (2 * c_nom +  # 2 * Überdeckung
                         0.032 * (n_x_w - 1) +  # (n-1) * Grösstkorn zwischen Längsstäben
                         2 * di_pb_bw +  # 2 * AKTUELLER Bügeldurchmesser
                         di_x_w * n_x_w  # n * AKTUELLER Längsstabdurchmesser
                         + 0.01)  # Reserve 10 mm
    b_w_min_c2 = (2 * c_nom +  # 2 * Überdeckung
                  0.032 * (math.ceil(
                n_x_w / 2) - 1)  # (n/2-1) * Grösstkorn zwischen Bew.-Stäben in Längsrichtung
                  + 2 * di_pb_bw  # 2 * Bügeldurchmesser
                  + di_x_w * math.ceil(n_x_w / 2)  # n/2 * Durchmesser
                  )
    return max(0.15, b_w_min_c2 if n_lagen == 2 and n_x_w > 1 else b_w_min_c)


def rc_rib_rqs(var, add_arg, alg="basinhoppin"):


    h_w, h_f, di_x_w, b_w, b, di_pb_bw, n_x_w, n_lagen = var

    system = add_arg[0]
    concrete = add_arg[1]
    reinfsteel = add_arg[2]
    l0 = add_arg[3]

    di_xu = add_arg[4]
    s_xu = add_arg[5]
    di_xo = add_arg[6]
    s_xo = add_arg[7]

    s_pb_bw = add_arg[9]
    n_pb_bw = add_arg[10]

    floorstruc = add_arg[11]
    criteria = add_arg[12]
    to_opt = add_arg[13]
    criterion = add_arg[14]
    g2k = add_arg[15]
    qk = add_arg[16]
    c_nom = add_arg[17]
    phi = add_arg[18]
    xi = add_arg[19]
    jnt_srch = add_arg[20]


    #TODO: nicht alle Inputs für Ribbed Concrete sind hier übertragen


    #TODO Penalty für bw hier integrieren

    if n_lagen == 2 and n_x_w == 1:
        n_lagen = 1

    #TODO Flanschbreiten check mit 2 Lagen hier einfügen

    b_w_erforderlich = rib_b_w_required(c_nom, di_x_w, n_x_w, di_pb_bw, n_lagen)

    # Wenn b_w zu klein ist, wird ein Geometrie-Strafwert generiert
    penalty_bw = max(b_w_erforderlich - b_w, 0)

    # Skalierungsfaktor für die Strafe (muss hoch sein, da Abweichungen im Millimeterbereich liegen)
    penalty_bw_scaled = penalty_bw * 1e8

    #create section
    section = struct_analysis.RibbedConcrete(concrete, reinfsteel, l0, b, b_w, h_f+h_w, h_f, di_xu, s_xu, di_xo, s_xo, di_x_w, n_x_w, di_pb_bw, s_pb_bw, n_pb_bw, n_lagen, phi, c_nom, xi, jnt_srch)

     # create member
    member = struct_analysis.Member1D(section, system, floorstruc, criteria, g2k, qk)
    member.calc_qk_zul_gzt()  # calculate admissible live load

    # define penalty1, if ULS is not fulfilled
    penalty1 = 1e8 *max(member.qk - member.qk_zul_gzt, 0)


    # define penalty2, if SLS1 (deflections) are not fulfilled
    '''if member.mkd_p < member.section.mr_p and abs(member.mkd_n) < abs(member.section.mr_n):
        d1, d2, d3 = [member.w_install - member.w_install_adm, member.w_use - member.w_use_adm,
                      member.w_app - member.w_app_adm]
    else:
        d1, d2, d3 = [member.w_install - member.w_install_adm, member.w_use - member.w_use_adm,
                      member.w_app - member.w_app_adm]
        #d1, d2, d3 = [member.w_install_ger - member.w_install_adm, member.w_use_ger - member.w_use_adm,
        #              member.w_app_ger - member.w_app_adm]'''

    #Berechnung immer für Durchbiegung gerissen
    d1, d2, d3 = [member.w_install_ger - member.w_install_adm, member.w_use_ger - member.w_use_adm,
                      member.w_app_ger - member.w_app_adm]

    penalty2 = 1e8 * max(d1, d2, d3, 0)

    # define penalty3, if SLS2 (vibrations) are not fulfilled
    #für rc_rib wird kein Schwingungsnachweis geführt
    penalty3 = 0

    # define penalty4, if fire resistance is not fulfilled
    member.get_fire_resistance()
    penalty4 = 1e5 *max(member.requirements.t_fire-member.fire_resistance, 0)

    # optimize ULS only
    if criterion == "ULS":  # optimize ultimate limit state
        if to_opt == "GWP":
            return member.section.co2*(1+penalty1+ penalty_bw_scaled)
        elif to_opt == "h":
            return member.section.h*(1+penalty1+ penalty_bw_scaled)

    # optimize SLS1 (deflections). Make sure, that also ULS is fulfilled
    elif criterion == "SLS1":  # optimize service limit state (deflections)
        if to_opt == "GWP":
            return member.section.co2*(1+penalty2+ penalty_bw_scaled)
        elif to_opt == "h":
            return member.section.h*(1+penalty2+ penalty_bw_scaled)

    # optimize SLS2 (vibrations). Make sure, that also ULS is fulfilled
    elif criterion == "SLS2":
        if to_opt == "GWP":
            to_minimize = member.section.co2*(1+penalty3+ penalty_bw_scaled)
        elif to_opt == "h":
            to_minimize = member.section.h*(1+penalty3+ penalty_bw_scaled)

    # optimize fire resistance only
    elif criterion == "FIRE":
        if to_opt == "GWP":
            return member.section.co2*(1+penalty4+ penalty_bw_scaled)
        elif to_opt == "h":
            return member.section.h * (1+penalty4+ penalty_bw_scaled)

    # optimize solution, which fulfills all requirements (ULS, SLS1 and SLS2, FIRE)
    elif criterion == "ENV":
        if to_opt == "GWP":
            to_minimize = member.section.co2*(1+penalty1+penalty2+penalty3+penalty4+ penalty_bw_scaled)
        elif to_opt == "h":
            to_minimize = member.section.h*(1+penalty1+penalty2+penalty3+penalty4+ penalty_bw_scaled)
    else:
        to_minimize = 99
        print("criterion " + criterion + " is not defined")
        print("criterion has to be 'ULS', 'SLS1', 'SLS2', 'FIRE' or 'ENV'")
    return to_minimize


#OPTIMIZATION OF WOOD CROSS-SECTIONS-------------------------------------------------------------------

# ----------------------------------------------------------------------------------------------------------------------
# OPTIMIZATION OF RECTANGULAR TIMBER CROSS-SECTIONS
# .......................................................................................................................

available_h = [0.1, 0.12, 0.14, 0.16, 0.18, 0.2, 0.22, 0.24, 0.26, 0.28] #verfügbare Deckenstärke für Brettstapeldecken gemäss Herstellerdaten

# Nachweise, die je Optimierungskriterium erfüllt sein müssen (None = alle aus failed_checks)
CHECKS_PER_CRITERION = {
    "ULS": {"ULS"},
    "SLS1": {"SLS1"},
    "SLS2": {"SLS2"},
    "FIRE": {"FIRE"},
    "ENV": None,
}

def opt_gzt_wd_rqs(member, criterion="ULS", h_max=0.28, max_iter=None, alg=None):
    # Massivholzdecke: alle handelsüblichen Höhen aufsteigend prüfen und die erste (= kleinste) zurückgeben,
    # die alle für 'criterion' relevanten Nachweise erfüllt. Da co2 ~ h (b fix), ist das auch das GWP-Optimum.
    # max_iter und alg werden nicht benötigt (nur für einheitliche Signatur).
    m = member
    relevant = CHECKS_PER_CRITERION.get(criterion)

    for h in sorted(x for x in available_h if x <= h_max):
        section = struct_analysis.RectangularWood(m.section.wood_type, m.section.b, h, m.section.phi)
        test_member = struct_analysis.Member1D(section, m.system, m.floorstruc, m.requirements, m.g2k, m.qk_area)

        failed = failed_checks(test_member)
        if relevant is not None:
            failed = [f for f in failed if f in relevant]
        if not failed:
            return section

    return None  # keine verfügbare Höhe erfüllt die Nachweise -> Aufrufer meldet "no feasible section"



##Otpimierung WD_RIB---------------------------------------------------------------------------------------

# Optimierung durch Berechnung aller handelsüblichen Kombinationen
# Handelsübliche Abmessungen (kategorial) für opt_wd_rib
T_KANDIDATEN_WDRIB = [0.027, 0.04]  # Beplankungsstärken t2 (unten) / t3 (oben)
T2_FIX_WDRIB = 0.027 #Stärke Beplankung unten t2 fix (keine Optimierungsvariable)
BW_KANDIDATEN_WDRIB = [0.1, 0.12, 0.14, 0.16, 0.18, 0.2, 0.22, 0.24]  # Rippenbreite bw
B_KANDIDATEN_WDRIB = [0.625, 0.7]  # Rippenabstand b (Lignum 4.1, Table 433-2)

# Rippenhöhe h: Handelsstärken hängen vom Werkstoff der Rippe ab (Vollholz/BSH "C.." vs. Brettschichtholz "GL..")
H_KANDIDATEN_C = [0.12, 0.14, 0.16, 0.18, 0.2, 0.22, 0.24, 0.26, 0.28, 0.3] #2cm Schritte
H_KANDIDATEN_GL = [0.12, 0.16, 0.2, 0.24, 0.28, 0.32, 0.36, 0.4, 0.44, 0.48, 0.52, 0.56, 0.6, 0.64, 0.68, 0.72, 0.76, 0.8]  # 4 cm Schritte


def opt_wd_rib(m, to_opt="GWP", criterion="ULS", max_iter=None, alg=None, t2=T2_FIX_WDRIB, t3=T_KANDIDATEN_WDRIB[0]):
    # Hohlkasten: alle handelsüblichen Kombinationen (bw, h, b) werden berechnet. Zurückgegeben wird die zulässige
    # Kombination mit minimalem CO2 (to_opt="GWP") bzw. minimaler Höhe (to_opt="h").
    # t2 und t3 sind fix vorgegeben und werden nicht optimiert. Pro Spannweite wird diese Funktion zweimal aufgerufen:
    # einmal je Wert aus T_KANDIDATEN_WDRIB für t3 (Beplankung oben).
    # max_iter und alg werden nicht benötigt (nur für einheitliche Signatur mit den anderen opt_*-Funktionen).

    # Randbedingungen Abmessungen für R60 und Aufbau gemäss Lignum 4.1, Tabelle 433-2, Spalte G:
    # Unten keine Beplankung, aber Hohlraumdämmung und Mindestabmessungen Rippen
    bh = (0.20, 1.0)     # Rippenhöhe zwischen 20 cm (Mindestmass b x h = 120 x 200 für R60) und 1 m
    bbw = (0.12, 0.52)   # Rippenbreite zwischen 12 cm (Mindestmass für R60) und 52 cm
    bt2 = (0.025, 0.16)  # Beplankung unten zwischen 2.5 cm (Mindestmass für R60) und 16 cm
    bt3 = (0.027, 0.16)  # Beplankung oben zwischen 2.7 cm (Mindestmass für R60) und 16 cm
    bb = (0.625, 0.7)    # Rippenabstand b zwischen 0.625 und 0.7 m (Lignum 4.1, Table 433-2)

    # t2, t3 sind fix vorgegeben -> nur prüfen, ob sie innerhalb der Randbedingungen liegen
    if not (bt2[0] <= t2 <= bt2[1] and bt3[0] <= t3 <= bt3[1]):
        return None

    l0 = m.li_max
    ti1, ti2, ti3 = m.section.wood_type_1, m.section.wood_type_2, m.section.wood_type_3

    # Handelsübliche Kandidaten auf die Randbedingungen (R60, Lignum 4.1) einschränken
    bw_kandidaten = [x for x in BW_KANDIDATEN_WDRIB if bbw[0] <= x <= bbw[1]]
    b_kandidaten = [x for x in B_KANDIDATEN_WDRIB if bb[0] <= x <= bb[1]]

    # Höhenkandidaten in Abhängigkeit vom Werkstoff der Rippe (wood_type_1):
    # mech_prop ist z.B. "'C24'" oder "'GL24h'" (inkl. Anführungszeichen aus der DB-Abfrage)
    mech_prop_1 = ti1.mech_prop.strip("'\"")
    h_kandidaten_full = H_KANDIDATEN_GL if mech_prop_1.startswith("GL") else H_KANDIDATEN_C
    h_kandidaten = [x for x in h_kandidaten_full if bh[0] <= x <= bh[1]]

    if not (bw_kandidaten and b_kandidaten and h_kandidaten):
        # keine handelsübliche Kombination innerhalb der Randbedingungen (R60) verfügbar
        return None

    # Nachweise, die für das gewählte Kriterium erfüllt sein müssen (None = alle Nachweise aus failed_checks)
    relevant = CHECKS_PER_CRITERION.get(criterion)

    best_section, best_key = None, None

    # alle Kombinationen berechnen
    for bw, h, b in itertools.product(bw_kandidaten, h_kandidaten, b_kandidaten):
        section = struct_analysis.RibWood(ti1, ti2, ti3, l0, bw, h, b, t2, t3)
        test_member = struct_analysis.Member1D(section, m.system, m.floorstruc, m.requirements, m.g2k, m.qk_area)

        # gleiche Nachweise wie bei der Auswertung im Aufrufer (failed_checks)
        failed = failed_checks(test_member)
        if relevant is not None:
            failed = [f for f in failed if f in relevant]
        if failed:
            continue  # Kombination unzulässig

        # Zielgrösse; bei Gleichstand entscheidet die jeweils andere Grösse
        key = (section.co2, section.h) if to_opt == "GWP" else (section.h, section.co2)
        if best_key is None or key < best_key:
            best_section, best_key = section, key

    return best_section  # None -> keine zulässige Kombination, Aufrufer meldet "no feasible section"





# ----------------------------------------------------------------------------------------------------------------------
# VERIFICATIONS OF AN OPTIMIZED MEMBER
# ----------------------------------------------------------------------------------------------------------------------
def failed_checks(member):
    # returns the names of all verifications the member does not fulfill ([] -> all fulfilled), whatever criterion it
    # was optimized for. 1D and 2D. Same rules as the objective functions, so only the active verifications count:
    # SLS2 only for wood (switched off for concrete), FIRE not for wd_rib (switched off in wd_rib_rqs)
    section = member.section
    section_type = section.section_type
    failed = []

    member.calc_qk_zul_gzt()
    if member.qk > member.qk_zul_gzt:
        failed.append("ULS")

    # Aenderung 25.11.2026 -- VORHER:
    #     if section_type == "rc_rec":
    #         cracked = not (member.mkd_p < section.mr_p and abs(member.mkd_n) < abs(section.mr_n))
    #     else:
    #         cracked = section_type == "rc_rib"
    # Fuer rc_rib war "gerissen" fest gesetzt, ohne Vergleich der Momente. SIA 262:2025, Ziff. 4.2.1.14
    # knuepft den Uebergang ungerissen -> gerissen an das Erreichen der Betonzugfestigkeit, Ziff. 4.4.3.2.4
    # nennt dafuer das Kriterium M_d < M_r; eine Sonderregel fuer Plattenbalken enthaelt die Norm nicht.
    # NEU: fuer rc_rib wird das Rissmoment des Stegs (mr_pb_p / mr_pb_n) ausgewertet, da die Durchbiegung
    #      in Spannrichtung vom Plattenbalken und nicht von der Platte bestimmt wird.
    # deflections: wood uncracked, concrete uncracked only if field and support are uncracked
    if section_type == "rc_rec":
        cracked = not (member.mkd_p < section.mr_p and abs(member.mkd_n) < abs(section.mr_n))
    elif section_type == "rc_rib":
        cracked = not (member.mkd_p < section.mr_pb_p and abs(member.mkd_n) < abs(section.mr_pb_n))
    else:
        cracked = False
    if cracked:
        d1, d2, d3 = [member.w_install_ger - member.w_install_adm, member.w_use_ger - member.w_use_adm,
                      member.w_app_ger - member.w_app_adm]
    else:
        d1, d2, d3 = [member.w_install - member.w_install_adm, member.w_use - member.w_use_adm,
                      member.w_app - member.w_app_adm]
    if max(d1, d2, d3) > 0:
        failed.append("SLS1")

    if section_type in ("wd_rec", "wd_rib", "tcc"):
        pen_a = member.a_ed - member.requirements.a_cd
        pen_w = member.wf_ed - member.requirements.w_f_cdr1 * member.r1
        pen_v = member.ve_ed - member.ve_cd
        if member.f1 < member.requirements.f1:
            pen_sls2 = max(pen_a, pen_w, pen_v)
        else:
            pen_sls2 = max(pen_w, pen_v)
        if pen_sls2 > 0:
            failed.append("SLS2")

    if section_type != "wd_rib":
        member.get_fire_resistance()
        if member.requirements.t_fire > member.fire_resistance:
            failed.append("FIRE")

    if section_type == "rc_rib":
        di_x_w, n_x_w, n_lagen = section.bw_r
        # Toleranz 1e-9 m: b_w genau gleich gross wie erforderlich gilt als erfüllt (Rundung der Gleitkommazahlen)
        if section.b_w + 1e-9 < rib_b_w_required(section.c_nom, di_x_w, n_x_w, section.bw_bg_r[0], n_lagen):
            failed.append("b_w")
    return failed

#-----------------------------------------------------------------------------------------------------------------------

def tcc_feasible_start(var0, bounds, make_member):
    lower = np.array([bound[0] for bound in bounds], dtype=float)
    upper = np.array([bound[1] for bound in bounds], dtype=float)
    base = np.clip(np.asarray(var0, dtype=float), lower, upper)
    span = make_member(base).system.l_tot

    hc_candidates = [
        base[0], lower[0], 0.10, 0.12, 0.15, 0.18, 0.24, upper[0],
    ]
    hw_candidates = [
        base[1], lower[1],
        0.03 * span, 0.04 * span, 0.05 * span, 0.06 * span,
        0.07 * span, 0.08 * span, 0.10 * span, upper[1],
    ]

    best_feasible = None
    best_fallback = (float("-inf"), base)
    seen = set()
    for h_c in hc_candidates:
        for h_w in hw_candidates:
            point = np.clip(np.array([h_c, h_w], dtype=float), lower, upper)
            key = tuple(np.round(point, 8))
            if key in seen:
                continue
            seen.add(key)
            try:
                member = make_member(point)
                member.calc_qk_zul_gzt()
            except Exception:
                continue
            qk_zul = getattr(member, "qk_zul_gzt", float("-inf"))
            if qk_zul > best_fallback[0]:
                best_fallback = (qk_zul, point)
            if qk_zul + 1e-6 >= member.qk:
                candidate = (member.section.co2, point)
                if best_feasible is None or candidate[0] < best_feasible[0]:
                    best_feasible = candidate

    return best_feasible[1] if best_feasible is not None else best_fallback[1]


def best_tcc_basinhopping(func, var0, bounds, max_iter, add_arg, is_feasible=None):
    minimizer_kwargs = {
        "args": (add_arg,),
        "bounds": bounds,
        "method": "Powell",
        "options": {"maxfev": 250, "xtol": 1e-4, "ftol": 1e-4},
    }
    start = np.asarray(var0, dtype=float)
    best = OptimizeResult(x=start, fun=func(start, add_arg), success=True)
    bounded_step = RandomDisplacementBounds(
        np.array([bound[0] for bound in bounds]),
        np.array([bound[1] for bound in bounds]),
    )
    optimized = basinhopping(
        func,
        start,
        niter=max_iter,
        T=1,
        minimizer_kwargs=minimizer_kwargs,
        take_step=bounded_step,
    )
    start_feasible = is_feasible(start) if is_feasible is not None else True
    optimized_feasible = is_feasible(optimized.x) if is_feasible is not None else True
    if optimized_feasible and (not start_feasible or optimized.fun < best.fun):
        best = optimized
    elif not start_feasible and optimized.fun < best.fun:
        best = optimized
    return best


# Outer function to find optimal TCC cross-section
def opt_tcc(m, to_opt="GWP", criterion="ULS", max_iter=100, hc_min=0.08, hw_min=0.05):
    #Initial values for optimization variables
    hc0 = m.section.h_c
    hw0 = m.section.h_w
    var0 = [hc0, hw0]
    #Bounds for optimization variables
    bhc = (hc_min, 0.5)  
    h_w_max = getattr(m.section, "h_w_max", 1.0) or 1.0
    bhw = (hw_min, h_w_max)
    bounds = [bhc, bhw]
    #Definition of fixed values for optimization
    conc, reb, wood, conn = m.section.concrete_type, m.section.rebar_type, m.section.wood_type, m.section.connector_type
    s, a_ribs, bw, d, l0 = m.section.s, m.section.a_ribs, m.section.b_w, m.section.d, m.li_max
    #Extract loads and fire settings to pass to the trail members
    add_arg = [m.system, conc, reb, wood, conn, s, a_ribs, bw, d, l0, m.floorstruc, m.requirements, to_opt, criterion, m.g2k, m.qk, m.psi[0], m.psi[1], m.psi[2], m.fire, m.section.xi, m.section.phi_c]    # Optimize step definition

    def make_seed_member(point):
        section = struct_analysis.TCC(
            conc, reb, wood, conn, s, a_ribs, point[0], point[1], bw, d, l0, m.section.xi, m.section.phi_c
        )
        return struct_analysis.Member1D(
            section,
            m.system,
            m.floorstruc,
            m.requirements,
            g2k=m.g2k,
            qk=m.qk,
            psi0=m.psi[0],
            psi1=m.psi[1],
            psi2=m.psi[2],
            fire=m.fire,
        )

    if criterion in ("ULS", "ENV"):
        var0 = tcc_feasible_start(var0, bounds, make_seed_member)

    def is_uls_feasible(point):
        member = make_seed_member(point)
        member.calc_qk_zul_gzt()
        return member.qk_zul_gzt + 1e-6 >= member.qk

    # Keep the feasible raw start as a candidate, as done for PT concrete.
    opt = best_tcc_basinhopping(
        tcc_rqs,
        var0,
        bounds,
        max_iter,
        add_arg,
        is_feasible=is_uls_feasible if criterion in ("ULS", "ENV") else None,
    )
    hc_opt, hw_opt = opt.x
    optimized_section = struct_analysis.TCC(conc, reb, wood, conn, s, a_ribs, hc_opt, hw_opt, bw, d, l0,
                                            m.section.xi, m.section.phi_c)
    optimized_section.h_w_max = h_w_max

    #TCC debugging line
    #print(f"Optimized TCC section: hc = {hc_opt:.3f} m, hw = {hw_opt:.3f} m, l0 = {l0:.3f} m, GWP = {optimized_section.co2:.2f} kg CO2e, height = {optimized_section.h:.3f} m")
    return optimized_section

# Inner function for evaluating penalties
def tcc_rqs(var, add_arg):
    hc, hw = var
    # Unpack static arguments
    system = add_arg[0]
    co, st, wd, conn = add_arg[1:5]
    s, a_ribs, bw, d, l0 = add_arg[5:10]
    floorstruc = add_arg[10]
    criteria = add_arg[11]
    to_opt = add_arg[12]
    criterion = add_arg[13]
    g2k, qk, psi0, psi1, psi2 = add_arg[14:19]
    fire = add_arg[19]
    xi, phi_c = add_arg[20:22]
    
    # Create trial section and member (passing the individual load kwargs to __init__)
    section = struct_analysis.TCC(co, st, wd, conn, s, a_ribs, hc, hw, bw, d, l0, xi, phi_c)
    member = struct_analysis.Member1D(section, system, floorstruc, criteria, 
                                      g2k=g2k, qk=qk, psi0=psi0, psi1=psi1, psi2=psi2, 
                                      fire=fire)
    
    # Trigger structural calculations
    member.calc_qk_zul_gzt()
    # ULS penalty 
    penalty1 = max(member.qk - member.qk_zul_gzt, 0) 

    # SLS1 penalty (deflection)
    d1, d2, d3 = [member.w_install - member.w_install_adm, member.w_use - member.w_use_adm, member.w_app - member.w_app_adm]
    penalty2 = 1e5 * max(d1, d2, d3, 0) 
    
    # SLS2 penalty (vibration)
    penalty3 = calc_sls2_penalty(member)
    # Fire resistance penalty
    member.get_fire_resistance()
    penalty4 = max(member.requirements.t_fire - member.fire_resistance, 0)

    # Optimization criteria
    if criterion == "ULS":
        if to_opt == "GWP":
            return member.section.co2 * (1 + penalty1)
        elif to_opt == "h":
            return member.section.h * (1 + penalty1)
    elif criterion == "SLS1":
        if to_opt == "GWP":
            return member.section.co2 * (1 + penalty2)
        elif to_opt == "h":
            return member.section.h * (1 + penalty2)
    elif criterion == "SLS2":
        if to_opt == "GWP":
            return member.section.co2 * (1 + penalty3)
        elif to_opt == "h":
            return member.section.h * (1 + penalty3)
    elif criterion == "FIRE":
        if to_opt == "GWP":
            return member.section.co2 * (1 + penalty4)
        elif to_opt == "h":
            return member.section.h * (1 + penalty4)
    elif criterion == "ENV":
        if to_opt == "GWP":
            return member.section.co2 * (1 + penalty1 + penalty2 + penalty3 + penalty4)
        elif to_opt == "h":
            return member.section.h * (1 + penalty1 + penalty2 + penalty3 + penalty4)
    else:
        print("criterion " + criterion + " is not defined")
        print("criterion has to be 'ULS', 'SLS1', 'SLS2', 'FIRE' or 'ENV'")
        return 99



#-----------------------------------------------------------------------------------------------------------------------
# function for returning optimal section for defined QS-type, system, requirements, loads, criterion and type of optimum
def get_optimized_section(member, criterion, to_opt, max_iter, alg, fixed_params=None):
    # fixed_params: optional dict of section-specific parameters that are held fixed (not optimized),
    # e.g. {"t3": 0.04} for wd_rib. Forwarded as **kwargs to the matching opt_* function, which must
    # accept a keyword of that name; unused for section types whose opt_* function doesn't declare it.
    fixed_params = fixed_params or {}
    if member.section.section_type == "rc_rec":
        # available to_opt arguments: "GWP", "h"
        # available criterion arguments: "ULS", "SLS1", "SLS2"
        return opt_rc_rec(member, to_opt, criterion, max_iter, 0.2, alg, **fixed_params)
    elif member.section.section_type == "wd_rec":
        # available criterion arguments: "ULS", "SLS1", "SLS2"
        return opt_gzt_wd_rqs(member, criterion=criterion, **fixed_params)
    elif member.section.section_type == "rc_rib":
        # available to_opt arguments: "GWP", "h"
        # available criterion arguments: "ULS", "SLS1", "SLS2"
        return opt_rc_rib(member, to_opt, criterion, max_iter, alg, **fixed_params)
    elif member.section.section_type == "wd_rib":
        # available to_opt arguments: "GWP", "h"
        # available criterion arguments: "ULS", "SLS1", "SLS2"
        return opt_wd_rib(member, to_opt, criterion, max_iter, **fixed_params)
    elif member.section.section_type == "tcc":
        # available to_opt arguments: "GWP", "h"
        # available criterion arguments: "ULS", "SLS1", "SLS2", "FIRE", "ENV"
        return opt_tcc(member, to_opt, criterion, max_iter)
    else:
        print("There is no optimization for the section type " + member.section.section_type + " available!")
        return member.section
# ----------------------------------------------------------------------------------------------------------------------


# ----------------------------------------------------------------------------------------------------------------------
# OPTIMIZATION OF CROSS-SECTIONS REGARDING PERFORMANCE WITHIN A DEFINED GWP BUDGET
# ----------------------------------------------------------------------------------------------------------------------
def get_opt_sec(section, gwp_budget):
    if section.section_type == "wd_rec":
        # outer function for finding optimal wooden rectangular cross-section
        h_0 = section.h
        bnds = [(0.02, 10.0)]
        minimal_h = minimize(wd_rec_crsc, h_0, args=[section, gwp_budget], bounds=bnds, method='Powell')
        h_opt = minimal_h.x[0]
        opt_section = struct_analysis.RectangularWood(section.wood_type, section.b, h_opt)

        return opt_section

    elif section.section_type == "rc_rec":
        # get initial values
        h_0 = section.h
        di_xu0 = section.bw[0][0]
        var0 = [h_0, di_xu0]

        # define bounds of variables
        bh = (0.08, 2.0)  # height between 8 cm and 2.0 m
        bdi_xu = (0.008, 0.04)  # diameter of rebars between 6 mm and 40 mm
        bounds = [bh, bdi_xu]

        # definition of fixed values of cross-section
        b = section.b
        s_xu, s_xo = section.bw[0][1], section.bw[1][1]
        di_xo = 0.008  # 4. Lage fix: Start mit kleinstem Durchmesser, RectangularConcrete setzt max(8 mm, Mindestbewehrung)
        di_bw, s_bw, n_bw = section.bw_bg[0], section.bw_bg[1], section.bw_bg[2]
        phi, c_nom, xi, jnt_srch = section.phi, section.c_nom, section.xi, section.joint_surcharge
        co, st = section.concrete_type, section.rebar_type
        add_arg = [co, st, b, s_xu, di_xo, s_xo, di_bw, s_bw, n_bw, phi, c_nom, xi, jnt_srch, gwp_budget]

        # optimize with basinhopping algorithm with bounds also implemented on both levels (inner and outer):
        bounded_step = RandomDisplacementBounds(np.array([b[0] for b in bounds]), np.array([b[1] for b in bounds]))
        opt = basinhopping(rc_rec_crsc, var0, minimizer_kwargs={"args": (add_arg,), "bounds": bounds,
                                                                "method": "Powell"},
                           take_step=bounded_step)
        h, di_xu = opt.x
        opt_section = struct_analysis.RectangularConcrete(co, st, b, h, di_xu, s_xu, di_xo, s_xo, di_bw, s_bw,
                                                                n_bw, phi, c_nom, xi, jnt_srch)


        return opt_section

    elif section.section_type == "rc_rib":
        # get initial values
        h_0 = section.h
        di_xu0 = section.bw[0][0]
        b_w0 = section.b_w
        b0 = section.b
        var0 = [h_0, di_xu0, b_w0, b0]

        # define bounds of variables
        bh = (0.08, 1)  # height between 8 cm and 1.0 m #TODO Bounds anpassen!!
        bdi_x_w = (0.008, 0.04)  # diameter of rebars between 8 mm and 40 mm
        bb_w = (0.12, 0.4)  # rib width between 12 and 60 cm
        bb = (1, 1.5)  # rib spacing between 0.5 and 2.5 m
        bounds = [bh, bdi_x_w, bb_w, bb]


        # definition of fixed values of cross-section
        l0 = section.li_max
        h_f = section.h_f
        di_xu, s_xu, di_xo, s_xo = section.bw[0][0], section.bw[0][1], section.bw[1][0], section.bw[1][1]
        di_pb_bw, s_pb_bw, n_pb_bw = section.bw_bg[0], section.bw_bg[1], section.bw_bg[2]
        n_x_w = section.bw_r[1]
        phi, c_nom, xi, jnt_srch = section.phi, section.c_nom, section.xi, section.joint_surcharge
        co, st = section.concrete_type, section.rebar_type
        add_arg = [co, st, l0, h_f, di_xu, s_xu, di_xo, s_xo, n_x_w, di_pb_bw, s_pb_bw, n_pb_bw, phi, c_nom, xi, jnt_srch, gwp_budget]

        # optimize with basinhopping algorithm with bounds also implemented on both levels (inner and outer):
        bounded_step = RandomDisplacementBounds(np.array([b[0] for b in bounds]), np.array([b[1] for b in bounds]))
        opt = basinhopping(rc_rib_crsc, var0, minimizer_kwargs={"args": (add_arg,), "bounds": bounds,
                                                                "method": "Powell"},
                           take_step=bounded_step)
        h, di_x_w, b_w, b = opt.x
        opt_section = struct_analysis.RibbedConcrete(co, st, l0, b, b_w, h, h_f, di_xu, s_xu, di_xo, s_xo, di_x_w, n_x_w, di_pb_bw, s_pb_bw, n_pb_bw, phi, c_nom, xi, jnt_srch)
        return opt_section

    elif section.section_type == "wd_rib":
        # get initial values
        h_0 = section.h
        b_0 = section.b
        var0 = [h_0, b_0]
        print("wd-rib not yet defined for this plot")

    elif section.section_type == "tcc":
        var0 = np.array([section.h_c, section.h_w])
        hc_min, hw_min = 0.08, 0.12
        bnds = Bounds([hc_min, hw_min], [0.4, 1.0])
        add_arg = [section.concrete_type, section.rebar_type, section.wood_type, section.connector_type, 
                   section.s, section.a_ribs, section.b_w, section.d, section.l0, gwp_budget,
                   section.xi, section.phi_c]
        take_step = RandomDisplacementBounds(np.array([hc_min, hw_min]), np.array([0.4, 1.0]), stepsize=0.05)
        
        # args as tuple (add_arg,) like the other branches; niter default (max_iter was not defined in this function)
        opt = basinhopping(tcc_crsc, var0, minimizer_kwargs={'args': (add_arg,), 'bounds': bnds}, take_step=take_step)
        
        opt_hc, opt_hw = opt.x
        opt_section = struct_analysis.TCC(section.concrete_type, section.rebar_type, section.wood_type, 
                                          section.connector_type, section.s, section.a_ribs, 
                                          opt_hc, opt_hw, section.b_w, section.d, section.l0,
                                          section.xi, section.phi_c)
        return opt_section

## XXXXXXXXXXX neuen Querschnittstyp für optimierung vorbereiten. Für mehrere parameter: basinhopping methode.

    else:
        print("no optimization for section type " + section.section_type + " is defined yet within method get_opt_sec")
        return section

# inner function used for optimizing rectangular wooden section in terms of maximal bending moment and within gwp_budget
def wd_rec_crsc(h, args):
    s, gwp_budget = args
    section_updated = struct_analysis.RectangularWood(s.wood_type, s.b, h)
    penalty = 1e6*max(section_updated.co2-gwp_budget, 0)
    to_minimize = penalty - section_updated.mu_max
    return to_minimize

# inner function for optimizing reinforced concrete section in terms of maximal bending moment and within gwp_budget
def rc_rec_crsc(var, add_arg):
    h, di_xu = var
    concrete = add_arg[0]
    reinfsteel = add_arg[1]
    b = add_arg[2]
    s_xu, di_xo, s_xo = add_arg[3:6]
    di_bw, s_bw, n_bw = add_arg[6:9]
    phi, c_nom, xi, jnt_srch = add_arg[9:13]
    gwp_budget = add_arg[13]
    section_updated = struct_analysis.RectangularConcrete(concrete, reinfsteel, b, h, di_xu, s_xu, di_xo, s_xo, di_bw,
                                                          s_bw, n_bw, phi, c_nom, xi, jnt_srch)
    penalty = 1e6*max(section_updated.co2-gwp_budget, 0)
    to_minimize = penalty - section_updated.mu_max
    return to_minimize

def rc_rib_crsc(var, add_arg):
    h, di_x_w, b_w, b = var
    concrete = add_arg[0]
    reinfsteel = add_arg[1]
    l0 = add_arg[2]
    h_f = add_arg[3]
    di_xu, s_xu, di_xo, s_xo, n_x_w, di_pb_bw, s_pb_bw, n_pb_bw = add_arg[4:12]
    phi, c_nom, xi, jnt_srch = add_arg[12:16]
    gwp_budget = add_arg[16]
    section_updated = struct_analysis.RibbedConcrete(concrete, reinfsteel, l0, b, b_w, h, h_f, di_xu, s_xu, di_xo, s_xo, di_x_w, n_x_w, di_pb_bw, s_pb_bw, n_pb_bw, phi, c_nom, xi, jnt_srch)
    penalty = 1e6*max(section_updated.co2-gwp_budget, 0)
    to_minimize = penalty - section_updated.mu_max
    return to_minimize



#inner function for optimizing TCC section in terms of maximal bending moment and within gwp_budget
def tcc_crsc(var, add_arg):
    h_c, h_w = var
    # Unpack static arguments
    co, st, wd, conn = add_arg[0:4]
    s, a_ribs, b_w, d, l0, gwp_budget = add_arg[4:10]
    xi, phi_c = add_arg[10:12]
    # Generate updated section
    section_updated = struct_analysis.TCC(co, st, wd, conn, s, a_ribs, h_c, h_w, b_w, d, l0, xi, phi_c)
    
    # Calculate penalty if GWP budget is exceeded
    penalty = 1e6 * max(section_updated.co2 - gwp_budget, 0.0)  # was CO_2 (attribute does not exist)

    # Mu for t=inf conservatively (Mu is a numpy array [t=0, t=inf]; the old isinstance(list) check fell back
    # to the non-existing attribute Mu_inf)
    mu_capacity = section_updated.Mu[1]
    
    to_minimize = penalty - mu_capacity 
    return to_minimize
