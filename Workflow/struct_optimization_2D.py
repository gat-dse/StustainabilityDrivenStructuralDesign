from scipy.optimize import direct
import struct_analysis
import struct_optimization  # h_min_schall (minimum height for sound insulation)
from scipy.optimize import basinhopping, Bounds  # import Minimierungsfunktion aus dem SyiPy-Paket
from scipy.optimize import minimize  # import Minimierungsfunktion aus dem SyiPy-Paket
import numpy as np
import optuna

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

# available rebar diameters for TPE (same list as struct_optimization.opt_rc_rec)
BEWEHRUNG_D = [0.006, 0.008, 0.010, 0.012, 0.014, 0.016, 0.018, 0.020, 0.022, 0.026, 0.030, 0.034, 0.040]

# OPTIMIZATION OF CROSS-SECTIONS FOR DEFINED MEMBERS
# ----------------------------------------------------------------------------------------------------------------------


#OPTIMIZATION OF RECTANGULAR CONCRETE CROSS-SECTIONS
#.......................................................................................................................
def opt_rc_rec(m, to_opt="GWP", criterion="ULS", max_iter=100, h_min=0.16, alg="basinhoppin"):
    # definition of initial values for variables, which are going to be optimized
    h0 = m.section.h  # start value for height corresponds to 1/20 of system length
    di_xu0 = m.section.bw[0][0]  # start value for rebar diameter 40 mm
    di_xo0 = m.section.bw[1][0]  # start value for rebar diameter 40 mm
    di_yu0 = m.section.bw[2][0]
    di_yo0 = m.section.bw[3][0]
    var0 = [h0, di_xu0, di_xo0, di_yu0, di_yo0]



    #define bound for height depending on Schallschutzanforderung
    bh = (max(0.08, m.section.hmin_c, struct_optimization.h_min_schall(m.floorstruc)), 0.8)  # h_max_dynamisch)


    # define bounds of variables
    bdi_xu = (max(0.008, m.section.di_xu_min), 0.04)  # diameter of rebars between 8 mm and 40 mm
    bdi_xo = (max(0.008, m.section.di_xo_min), 0.04)  # diameter of rebars between 8 mm and 40 mm
    bdi_yu = (max(0.008, m.section.di_yu_min), 0.04)  # diameter of rebars between 8 mm and 40 mm
    bdi_yo = (max(0.008, m.section.di_yo_min), 0.04)  # diameter of rebars between 8 mm and 40 mm
    bounds = [bh, bdi_xu, bdi_xo, bdi_yu, bdi_yo]

    # definition of fixed values of cross-section
    b = m.section.b
    s_xu, s_xo = m.section.bw[0][1], m.section.bw[1][1]
    s_yu, s_yo = m.section.bw[2][1], m.section.bw[3][1]
    di_bw, s_bw, n_bw = m.section.bw_bg[0], m.section.bw_bg[1], m.section.bw_bg[2]
    phi, c_nom, xi, jnt_srch = m.section.phi, m.section.c_nom, m.section.xi, m.section.joint_surcharge

    co, st = m.section.concrete_type, m.section.rebar_type
    add_arg = [m.system, co, st, b, s_xu, s_xo, s_yu, s_yo, di_bw, s_bw, n_bw, phi, c_nom, xi, jnt_srch, m.floorstruc, m.requirements, to_opt, criterion, m.g2k, m.qk]

    if alg == "TPE":
        return opt_rc_rec_tpe(m, bounds, add_arg, to_opt, max_iter)

    # optimize with basinhopping algorithm with bounds also implemented on both levels (inner and outer):
    bounded_step = RandomDisplacementBounds(np.array([b[0] for b in bounds]), np.array([b[1] for b in bounds]))
    opt = basinhopping(rc_rqs2d, var0, niter=max_iter, T=1, minimizer_kwargs={"args": (add_arg,), "bounds": bounds,
                                                                            "method": "Powell"}, take_step=bounded_step)
    h, di_xu, di_xo, di_yu, di_yo = opt.x
    optimized_section = struct_analysis.FlatSlab2D(co, st, b, h, di_xu, s_xu, di_xo, s_xo, di_yu, s_yu, di_yo, s_yo, di_bw, s_bw, n_bw,
                                                            phi, c_nom, xi, jnt_srch)
    return optimized_section

# optimization with TPE algorithm (Optuna): h in steps of 1 cm, the 4 diameters from BEWEHRUNG_D, spacings stay fixed
def opt_rc_rec_tpe(m, bounds, add_arg, to_opt, max_iter):
    bh = bounds[0]
    layers = ["di_xu", "di_xo", "di_yu", "di_yo"]
    kandidaten = {name: [d for d in BEWEHRUNG_D if bnd[0] <= d <= bnd[1]] for name, bnd in zip(layers, bounds[1:])}
    if not all(kandidaten.values()):  # no available diameter fulfills the minimum reinforcement
        return None

    def objective(trial):
        h = trial.suggest_float("h", bh[0], bh[1], step=0.01)
        var = [h] + [trial.suggest_categorical(name, kandidaten[name]) for name in layers]
        try:
            return rc_rqs2d(var, add_arg)
        except Exception:
            return 1e20

    study = optuna.create_study(direction="minimize", sampler=optuna.samplers.TPESampler(seed=42))
    # CHECK_03.12.2026 -- Vorschlag: h, di_xu, di_xo, di_yu, di_yo werden hier bereits GEMEINSAM optimiert.
    #   Ohne multivariate=True zieht TPE aber jede Variable unabhaengig; die Kopplung h <-> Bewehrung wird nicht
    #   gelernt. Vorschlag (wie 1D):
    # study = optuna.create_study(direction="minimize",
    #                             sampler=optuna.samplers.TPESampler(seed=42, multivariate=True))
    #   Mit 5 Variablen ggf. n_trials erhoehen (z.B. 3 * max_iter).
    #   Hinweis: Nur mit alg="TPE" gilt die Durchmesserliste BEWEHRUNG_D. Default von opt_rc_rec ist "basinhoppin"
    #   (kontinuierliche Durchmesser, nicht auf vorhandene Stäbe gerundet) -> Aufrufe auf alg="TPE" pruefen.

    # start point: h = L/25 (as 1D), diameters closest to the initial cross-section
    n_steps = round((min(max(m.li_max / 25, bh[0]), bh[1]) - bh[0]) / 0.01)
    start = {"h": bh[0] + n_steps * 0.01}
    for name, layer in zip(layers, m.section.bw):
        start[name] = min(kandidaten[name], key=lambda d: abs(d - layer[0]))
    study.enqueue_trial(start)

    study.optimize(objective, n_trials=max_iter)

    h = study.best_params["h"]
    var = [h] + [study.best_params[name] for name in layers]

    if study.best_value >= 1e20:  # every candidate crashed
        return None
    co, st, b = add_arg[1:4]
    s_xu, s_xo, s_yu, s_yo, di_bw, s_bw, n_bw, phi, c_nom, xi, jnt_srch = add_arg[4:15]
    di_xu, di_xo, di_yu, di_yo = var[1:]
    optimized_section = struct_analysis.FlatSlab2D(co, st, b, h, di_xu, s_xu, di_xo, s_xo, di_yu, s_yu, di_yo, s_yo,
                                                   di_bw, s_bw, n_bw, phi, c_nom, xi, jnt_srch)
    return optimized_section

# inner function for optimizing reinforced concrete section for criteria ULS or SLS1 in terms of GWP or height
def rc_rqs2d(var, add_arg):
    # input: variables, which have to be optimized, additional info about cross-section and system, optimizing option
    # output: if criterion == GWP -> co2 of cross-section, punished by delta 10*(qk_zul-qk)
    # output: if criterion == h -> height of cross-section, punished by delta 1*(qk_zul-qk)
    h, di_xu, di_xo, di_yu, di_yo = var
    system = add_arg[0]
    concrete = add_arg[1]
    reinfsteel = add_arg[2]
    b = add_arg[3]
    s_xu, s_xo, s_yu, s_yo, di_bw, s_bw, n_bw, phi, c_nom, xi, jnt_srch = add_arg[4:15]
    floorstruc = add_arg[15]
    criteria = add_arg[16]
    to_opt = add_arg[17]
    criterion = add_arg[18]
    g2k = add_arg[19]
    qk = add_arg[20]

    # create section
    section = struct_analysis.FlatSlab2D(concrete, reinfsteel, b, h, di_xu, s_xu, di_xo, s_xo, di_yu, s_yu,
                                                  di_yo, s_yo, di_bw, s_bw, n_bw, phi, c_nom, xi, jnt_srch)

    # create member
    member = struct_analysis.Member2D(section, system, floorstruc, criteria, g2k, qk)
    member.calc_qk_zul_gzt()  # calculate admissible live load

    # define penalty1, if ULS is not fulfilled
    penalty1 = max(10000*(member.qk - member.qk_zul_gzt), 0)

    # define penalty2, if SLS1 (deflections) are not fulfilled
    if member.mkd_p < member.section.mr_p and abs(member.mkd_n) < abs(member.section.mr_n):
        d1, d2, d3 = [member.w_install - member.w_install_adm, member.w_use - member.w_use_adm,
                      member.w_app - member.w_app_adm]
    else:
        d1, d2, d3 = [member.w_install_ger - member.w_install_adm, member.w_use_ger - member.w_use_adm,
                      member.w_app_ger - member.w_app_adm]
    penalty2 = 1e6 * max(d1, d2, d3, 0)

    # define penalty3, if SLS2 (vibrations) are not fulfilled
    # CHECK_09.12.2026: für Betonplatten (FlatSlab2D) wird kein Schwingungsnachweis geführt (f1 = None)
    penalty3 = 0
    # define penalty4, if fire resistance is not fulfilled
    member.get_fire_resistance()
    penalty4 = max(member.requirements.t_fire-member.fire_resistance, 0)

    # optimize ULS only
    if criterion == "ULS":  # optimize ultimate limit state
        if to_opt == "GWP":
            return member.section.co2*(1+penalty1)
        elif to_opt == "h":
            return member.section.h*(1+penalty1)

    # optimize SLS1 (deflections). Make sure, that also ULS is fulfilled
    elif criterion == "SLS1":  # optimize service limit state (deflections)
        if to_opt == "GWP":
            return member.section.co2*(1+penalty2)
        elif to_opt == "h":
            return member.section.h*(1+penalty2)

    # optimize SLS2 (vibrations). Make sure, that also ULS is fulfilled
    elif criterion == "SLS2":
        if to_opt == "GWP":
            to_minimize = member.section.co2*(1+penalty3)
        elif to_opt == "h":
            to_minimize = member.section.h*(1+penalty3)

    # optimize fire resistance only
    elif criterion == "FIRE":
        if to_opt == "GWP":
            return member.section.co2*(1+penalty4)
        elif to_opt == "h":
            return member.section.h * (1+penalty4)

    # optimize solution, which fulfills all requirements (ULS, SLS1 and SLS2, FIRE)
    elif criterion == "ENV":
        if to_opt == "GWP":
            to_minimize = member.section.co2*(1+penalty1+penalty2+penalty3+penalty4)
        elif to_opt == "h":
            to_minimize = member.section.h*(1+penalty1+penalty2+penalty3+penalty4)
    else:
        to_minimize = 99
        print("criterion " + criterion + " is not defined")
        print("criterion has to be 'ULS', 'SLS1', 'SLS2', 'FIRE' or 'ENV'")
    return to_minimize




#-----------------------------------------------------------------------------------------------------------------------
# function for returning optimal section for defined QS-type, system, requirements, loads, criterion and type of optimum
def get_optimized_section(member, criterion, to_opt, max_iter, h_min=0.16, alg="basinhoppin"):
    if member.section.section_type == "rc_rec":
        # available to_opt arguments: "GWP", "h"
        # available criterion arguments: "ULS", "SLS1", "SLS2"
        # available alg arguments: "basinhoppin", "TPE" (the result is verified by struct_optimization.failed_checks)
        return opt_rc_rec(member, to_opt, criterion, max_iter, h_min, alg)
    else:
        print("There is no optimization for the section type " + member.section.section_type + " available!")
        return member.section
# ----------------------------------------------------------------------------------------------------------------------

