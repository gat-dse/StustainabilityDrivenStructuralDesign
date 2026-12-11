# COLUMNS OF THE DECKENRECHNER DATABASE (261125_Deckenrechner_Datenbank_Test.xlsx, sheets "Daten_<section type>")
# Used by the templates (261030_Template_Examples_1D.py / _2D.py): every row of the Members file starts with these
# columns, with exactly the names and the order of the database sheet of its section type. The app finds the columns
# by their name, so the names must not be changed here unless they are changed in the database file as well.
#
# Column names that occur twice in a sheet (hbv: mech_prop / prod_id of the timber and of the concrete) get an internal
# suffix "#<role>" in COLUMNS (a row is a dict, a key can only occur once); header() removes it when writing the sheet.
#
# Values the code does not compute (yet) stay empty:
#   - UBP / PrE of the floor build-up with databases older than database_261129.db (no UBP / PrE in floor_struc_prop)
#   - UBP / PrE of EPD products: the EPD rows of the products table have no UBP / Graue Energie
#   - UBP / PrE of mean sections: only GWP and density are averaged (opt_and_plot.get_mean_materials)
import math

# structural members are assumed to last for the reference period -> per-year values of the structure
STRUCTURE_LIFESPAN = 60  # [a]

# ----------------------------------------------------------------------------------------------------------------------
# COLUMN LISTS (order of the database sheets)
_HEAD = ["Member_ID", "criteria", "Datenquelle", "variant", "Nutzung", "plot_label", "section_type",
         "Statisches System", "sound", "l_tot [m]", "h_QS [m]", "b [m]"]
_RC_BARS = ["d_xu [mm]", "d_xo [mm]", "d_yu [mm]", "d_yo [mm]"]
# the database sheets rc_rec_2D and rc_rib have "Mr_p, MEd_n, MEd_n, MEd_p" (typo) -> same as rc_rec: Mr_n, Mr_p
_RC_FORCES = ["Bew_Gehalt [kg/m3]", "Mr_n [kNm]", "Mr_p [kNm]", "MEd_n [kNm]", "MEd_p [kNm]", "VEd [kN]",
              "relevant_check"]
_FORCES = ["MEd_n [kNm]", "MEd_p [kNm]", "VEd [kN]", "relevant_check"]
_CONCRETE = ["concrete_type", "mech_prop", "prod_id", "GWP concrete [kgCO2eq / t]", "UBP_concrete [UBP/t]",
             "PrE_concrete [kWh/t]",
             "rebar_type", "mech_prop_1", "prod_id_1", "GWP rebar [kgCO2eq / t]", "UBP_rebar [UBP/t]",
             "PrE_rebar [kWh/t]"]
_RC_CO2 = ["h_tot [m]", "co2_rebar [kgCO2eq/m2]", "UBP_rebar [UBP/m2]", "PrE_rebar [kWh/m2]",
           "co2_concrete [kgCO2eq/m2]", "UBP_concrete [UBP/m2]", "PrE_concrete [kWh/m2]"]
_WD_CO2 = ["h_tot [m]", "co2 wood [kgCO2eq/m2]", "UBP wood [UBP/m2]", "PrE wood [kWh/m2]"]
_TAIL = ["co2 Struktur [kgCO2eq/m2]", "UBP Struktur [UBP/m2]", "PrE Struktur [kWh/m2]",
         "Bodenaufbau", "lifespan Estrich [a]", "h_Bodenaufbau [m]",
         "co2 Bodenaufbau [kgCO2eq/m2]", "UBP Bodenaufbau [UBP/m2]", "PrE Bodenaufbau [kWh/m2]",
         "co2 Bodenaufbau pro Jahr [kgCO2eq/m2a]", "UBP Bodenaufbau pro Jahr [UBP/m2a]",
         "PrE Bodenaufbau pro Jahr [kWh/m2a]",
         "co2 [kgco2eq/m2]", "UBP [UBP/m2]", "PrE [kWh/m2]",
         "co2 pro Jahr [kgco2eq/m2a]", "UBP pro Jahr [UBP/m2a]", "PrE pro Jahr [kWh/m2a]",
         "Last Struktur [kN/m2]", "Last Bodenaufbau [kN/m2]", "Last_tot [kN/m2]"]


def _totals(struct, floor, floor_a, col, col_a):
    """structure + floor build-up (total and per year); empty if one of the parts is missing"""
    if struct is None or floor is None:
        return {col: None, col_a: None}
    return {col: struct + floor, col_a: struct / STRUCTURE_LIFESPAN + floor_a}


_WOOD = ["wood_type", "mech_prop", "prod_id", "GWP_wood [kgCO2eq / t]", "UBP_wood [UBP / t]", "PrE_wood [kWh / t]"]
# hbv: concrete after the timber -> its mech_prop / prod_id are the 2nd occurrence in the sheet
_HBV_CONCRETE = [c + "#concrete" if c in ("mech_prop", "prod_id") else c for c in _CONCRETE]
_HBV_CO2 = ["h_tot [m]", "co2 wood [kgCO2eq/m2]", "UBP wood [UBP/m2]", "PrE wood [kWh/m2]",
            "co2_rebar [kgCO2eq/m2]", "UBP_rebar [UBP/m2]", "PrE_rebar [kWh/m2]",
            "co2_concrete [kgCO2eq/m2]", "UBP_concrete [UBP/m2]", "PrE_concrete [kWh/m2]",
            "co2_connector [kgCO2eq/m2]", "UBP_connector [UBP/m2]", "PrE_connector [kWh/m2]"]
# hbv: one central mesh (x and y direction) instead of a lower and an upper layer (d_xu / d_xo / d_yu / d_yo)
_HBV_BARS = ["d_x [mm]", "d_y [mm]"]
_HBV_FORCES = ["Bew_Gehalt [kg/m3]"] + _FORCES

COLUMNS = {
    "rc_rec": _HEAD + _RC_BARS + _RC_FORCES + _CONCRETE + _RC_CO2 + _TAIL,
    "rc_rec_2D": _HEAD + _RC_BARS + _RC_FORCES + _CONCRETE + _RC_CO2 + _TAIL,
    "rc_rib": (_HEAD + ["b_w [m]", "h_f [m]"] + _RC_BARS
               + ["d_wx [mm]", "n_tot_wx [-]", "n_layer_wx [-]", "d_w_bg [mm]", "n_w_bg [-]"]
               + _RC_FORCES + _CONCRETE + _RC_CO2 + _TAIL),
    "wd_rec": (_HEAD + _FORCES
               + ["wood_type", "mech_prop", "prod_id", "GWP_wood [kgCO2eq / t]", "UBP_wood [UBP / t]",
                  "PrE_wood [kWh / t]"] + _WD_CO2 + _TAIL),
    "wd_rib": (_HEAD + ["b_w [m]", "h_f_oben [m]", "h_f_unten [m]"] + _FORCES
               + ["wood_type_1", "mech_prop_1", "prod_id_1", "GWP_wood_1 [kgCO2eq / t]", "UBP_wood_1 [UBP / t]",
                  "PrE_wood_1 [kWh / t]",
                  "wood_type_2", "mech_prop_2", "prod_id_2", "GWP_wood_2 [kgCO2eq / t]", "UBP_wood_2 [UBP / t]",
                  "PrE_wood_2 [kWh / t]"] + _WD_CO2 + _TAIL),
    # timber-concrete composite (HBV): flat slab and ribs
    "hbv_rec": _HEAD + _HBV_BARS + _HBV_FORCES + _WOOD + _HBV_CONCRETE + _HBV_CO2 + _TAIL,
    "hbv_rib": _HEAD + ["b_w [m]", "h_f [m]"] + _HBV_BARS + _HBV_FORCES + _WOOD + _HBV_CONCRETE + _HBV_CO2 + _TAIL,
}


def header(col):
    # column name in the database sheet (without the internal suffix "#<role>")
    return col.split("#")[0]
# HEADER COLORS of the database sheets (fill color of row 1); columns without color stay white
_COLOR_GROUPS = {
    "92D050": ["criteria"],
    "81D41A": ["Datenquelle", "variant", "Nutzung", "section_type", "Statisches System", "sound", "l_tot [m]",
               "mech_prop", "mech_prop_1", "mech_prop_2", "Bodenaufbau", "lifespan Estrich [a]"],
    "FFD8CE": ["Bew_Gehalt [kg/m3]", "Mr_n [kNm]", "Mr_p [kNm]", "MEd_n [kNm]", "MEd_p [kNm]", "VEd [kN]"],
    "FFFF00": ["relevant_check"],
    "FFBF00": ["h_tot [m]", "co2_rebar [kgCO2eq/m2]", "co2_concrete [kgCO2eq/m2]", "co2 wood [kgCO2eq/m2]",
               "co2_connector [kgCO2eq/m2]", "co2 Struktur [kgCO2eq/m2]", "h_Bodenaufbau [m]", "co2 Bodenaufbau [kgCO2eq/m2]",
               "co2 Bodenaufbau pro Jahr [kgCO2eq/m2a]", "co2 [kgco2eq/m2]", "co2 pro Jahr [kgco2eq/m2a]",
               "Last Struktur [kN/m2]", "Last Bodenaufbau [kN/m2]", "Last_tot [kN/m2]"],
}
_COLOR = {col: color for color, cols in _COLOR_GROUPS.items() for col in cols}
_COLOR["mech_prop#concrete"] = "81D41A"
_COLOR.update({col: "FFD869" for cols in COLUMNS.values() for col in cols if col.startswith(("UBP", "PrE"))})
# prod_id columns are colored (81D41A) only in some sheets of the database (hbv: only the prod_id of the timber)
_COLORED_PROD_IDS = {"rc_rib": ["prod_id"], "wd_rec": ["prod_id"], "wd_rib": ["prod_id_1", "prod_id_2"],
                     "hbv_rec": ["prod_id"], "hbv_rib": ["prod_id"]}


def header_colors(key):
    # {column: fill color} of the database sheet "Daten_<key>", e.g. key "rc_rec_2D"
    colors = {col: _COLOR[col] for col in COLUMNS[key] if col in _COLOR}
    colors.update(dict.fromkeys(_COLORED_PROD_IDS.get(key, []), "81D41A"))
    return colors

# ----------------------------------------------------------------------------------------------------------------------
# VALUES OF THE DATABASE (sheet "Bezeichnungen" / "Statische Systeme")
CRITERIA = {"ENV": "ENV", "ULS": "GZT", "SLS1": "GZG", "SLS2": "GZG", "FIRE": "Fire"}
DATENQUELLE = {"epd": "EPD", "kbob": "KBOB"}
# "all" (min_max_only = False) has no counterpart; KBOB has one generic product per material -> "mean"
VARIANT = {"minmin": "min", "mean": "mean", "maxmax": "max", "kbob": "mean", "all": "all"}
SYSTEM = {"Simple Beam": "BeamSimpleSup", "Continuous 1D": "BeamContinuousSupEl", "Two span 1D 1D": "BeamTwoSpan",
          "LL-frei": "Slab_LL-frei", "LL-eingespannt": "Slab_LL-eingespannt", "PL-eingespannt": "Slab_punktgelagert"}


def _per_t(mat, attr):
    # material value per kg in the code -> per t in the database; mean materials only have a mean GWP and density
    if mat is None or (attr != "GWP" and str(getattr(mat, "prod_id", "")).startswith("mean_of_")):
        return None
    value = getattr(mat, attr, None)
    return None if value is None or (isinstance(value, float) and math.isnan(value)) else value * 1e3


def _clean(value):
    return None if isinstance(value, float) and math.isnan(value) else value


def _material(mat, suffix=""):
    return {"type": type(mat).__name__, f"mech_prop{suffix}": getattr(mat, "mech_prop", None),
            f"prod_id{suffix}": getattr(mat, "prod_id", None), "GWP": _per_t(mat, "GWP"), "UBP": _per_t(mat, "UBP"),
            "PrE": _per_t(mat, "graue_energie")}


def _is_mean(*mats):
    return any(str(getattr(m, "prod_id", "")).startswith("mean_of_") for m in mats)


def _rc_materials(sec):
    c, r = _material(sec.concrete_type), _material(sec.rebar_type, "_1")
    return {"concrete_type": c["type"], "mech_prop": c["mech_prop"], "prod_id": c["prod_id"],
            "GWP concrete [kgCO2eq / t]": c["GWP"], "UBP_concrete [UBP/t]": c["UBP"], "PrE_concrete [kWh/t]": c["PrE"],
            "rebar_type": r["type"], "mech_prop_1": r["mech_prop_1"], "prod_id_1": r["prod_id_1"],
            "GWP rebar [kgCO2eq / t]": r["GWP"], "UBP_rebar [UBP/t]": r["UBP"], "PrE_rebar [kWh/t]": r["PrE"]}


def _wd_materials(sec):
    if sec.section_type == "wd_rec":
        w = _material(sec.wood_type)
        return {"wood_type": w["type"], "mech_prop": w["mech_prop"], "prod_id": w["prod_id"],
                "GWP_wood [kgCO2eq / t]": w["GWP"], "UBP_wood [UBP / t]": w["UBP"], "PrE_wood [kWh / t]": w["PrE"]}
    # wd_rib: wood_type_2 = board (bottom and top board are the same product)
    out = {}
    for n, mat in ((1, sec.wood_type_1), (2, sec.wood_type_2)):
        w = _material(mat, f"_{n}")
        out.update({f"wood_type_{n}": w["type"], f"mech_prop_{n}": w[f"mech_prop_{n}"],
                    f"prod_id_{n}": w[f"prod_id_{n}"], f"GWP_wood_{n} [kgCO2eq / t]": w["GWP"],
                    f"UBP_wood_{n} [UBP / t]": w["UBP"], f"PrE_wood_{n} [kWh / t]": w["PrE"]})
    return out


def _hbv_materials(sec):
    # timber (mech_prop / prod_id), concrete (mech_prop#concrete / prod_id#concrete), rebar (..._1)
    out = {f"{k}#concrete" if k in ("mech_prop", "prod_id") else k: v for k, v in _rc_materials(sec).items()}
    w = _material(sec.wood_type)
    out.update({"wood_type": w["type"], "mech_prop": w["mech_prop"], "prod_id": w["prod_id"],
                "GWP_wood [kgCO2eq / t]": w["GWP"], "UBP_wood [UBP / t]": w["UBP"], "PrE_wood [kWh / t]": w["PrE"]})
    return out


def _materials(sec):
    if sec.section_type == "tcc":
        return _hbv_materials(sec)
    return _rc_materials(sec) if sec.section_type[:2] == "rc" else _wd_materials(sec)


def _geometry(sec):
    t = sec.section_type
    mm = lambda v: v * 1e3
    if t == "tcc":  # one central mesh (x and y direction) at h_c / 2; b = rib spacing (flat: 1 m)
        out = {"h_QS [m]": sec.h, "b [m]": sec.a_ribs, "d_x [mm]": mm(sec.rebar_d), "d_y [mm]": mm(sec.rebar_d)}
        if sec.variant == "ribs":
            out.update({"b_w [m]": sec.b_w, "h_f [m]": sec.h_c})
        return out
    if t == "rc_rec":  # FlatSlab2D and RectangularConcrete: bw = [[di, s]] of the layers xu, xo, yu, yo
        (di_xu, _), (di_xo, _), (di_yu, _), (di_yo, _) = sec.bw
        return {"h_QS [m]": sec.h, "b [m]": sec.b, "d_xu [mm]": mm(di_xu), "d_xo [mm]": mm(di_xo),
                "d_yu [mm]": mm(di_yu), "d_yo [mm]": mm(di_yo)}
    if t == "rc_rib":  # layers 2 / 3 (transverse) have the minimum diameter of layers 1 / 4, see RibbedConcrete.hmin_c
        di_x_w, n_x_w, n_lagen = sec.bw_r
        return {"h_QS [m]": sec.h, "b [m]": sec.b, "b_w [m]": sec.b_w, "h_f [m]": sec.h_f,
                "d_xu [mm]": mm(sec.bw[0][0]), "d_xo [mm]": mm(sec.bw[1][0]),
                "d_yu [mm]": mm(max(0.008, sec.di_xu_min)), "d_yo [mm]": mm(max(0.008, sec.di_xo_min)),
                "d_wx [mm]": mm(di_x_w), "n_tot_wx [-]": n_x_w, "n_layer_wx [-]": n_lagen,
                "d_w_bg [mm]": mm(sec.bw_bg_r[0]), "n_w_bg [-]": sec.bw_bg_r[2]}
    if t == "wd_rec":
        return {"h_QS [m]": sec.h, "b [m]": sec.b}
    if t == "wd_rib":  # h = rib height only
        return {"h_QS [m]": sec.h + sec.t2 + sec.t3, "b [m]": sec.b, "b_w [m]": sec.bw,
                "h_f_oben [m]": sec.t3, "h_f_unten [m]": sec.t2}
    raise ValueError(f"no Deckenrechner columns for section type {t!r}")


def _per_m2(sec, value):
    # rectangular sections give values per m (width b), ribbed sections already per m2
    if value is None:
        return None
    return value / sec.b if sec.section_type in ("rc_rec", "wd_rec") else value


def _indicators(sec):
    # co2 / UBP / PrE of the structure [.../m2]; UBP and PrE stay empty for mean sections (not averaged)
    if sec.section_type == "tcc":
        # TCC values are per m2
        mean = _is_mean(sec.wood_type, sec.concrete_type, sec.rebar_type)
        out = {}
        for name, mat, vol, co2 in (("wood", sec.wood_type, sec.volume_wood, sec.co2_wood),
                                    ("rebar", sec.rebar_type, sec.volume_reinforcement, sec.co2_rebar),
                                    ("concrete", sec.concrete_type, sec.volume_concrete, sec.co2_concrete)):
            sep = " " if name == "wood" else "_"
            out.update({f"co2{sep}{name} [kgCO2eq/m2]": co2,
                        f"UBP{sep}{name} [UBP/m2]": None if mean else _clean(vol * mat.density * mat.UBP),
                        f"PrE{sep}{name} [kWh/m2]": None if mean else _clean(vol * mat.density * mat.graue_energie)})
        # connectors: values per piece * (1 / (s * a_ribs)) pieces per m2 (as TCC.co2_connector); kerve: no steel -> 0
        n_per_m2 = 1 / (sec.s * sec.a_ribs)
        out.update({"co2_connector [kgCO2eq/m2]": sec.co2_connector,
                    "UBP_connector [UBP/m2]": _clean(sec.connector_type.UBP * n_per_m2),
                    "PrE_connector [kWh/m2]": _clean(sec.connector_type.graue_energie * n_per_m2)})
    elif sec.section_type[:2] == "rc":
        mean = _is_mean(sec.concrete_type, sec.rebar_type)
        parts = {"rebar": (sec.co2_rebar, sec.ubp_rebar, sec.graue_energie_rebar),
                 "concrete": (sec.co2_concrete, sec.ubp_concrete, sec.graue_energie_concrete)}
        out = {}
        for name, (co2, ubp, pre) in parts.items():
            out.update({f"co2_{name} [kgCO2eq/m2]": _per_m2(sec, co2),
                        f"UBP_{name} [UBP/m2]": None if mean else _clean(_per_m2(sec, ubp)),
                        f"PrE_{name} [kWh/m2]": None if mean else _clean(_per_m2(sec, pre))})
    else:
        mats = [sec.wood_type] if sec.section_type == "wd_rec" else [sec.wood_type_1, sec.wood_type_2, sec.wood_type_3]
        mean = _is_mean(*mats)
        out = {"co2 wood [kgCO2eq/m2]": _per_m2(sec, sec.co2),
               "UBP wood [UBP/m2]": None if mean else _clean(_per_m2(sec, sec.ubp)),
               "PrE wood [kWh/m2]": None if mean else _clean(_per_m2(sec, sec.graue_energie))}
    out.update({"co2 Struktur [kgCO2eq/m2]": _per_m2(sec, sec.co2),
                "UBP Struktur [UBP/m2]": None if mean else _clean(_per_m2(sec, sec.ubp)),
                "PrE Struktur [kWh/m2]": None if mean else _clean(_per_m2(sec, sec.graue_energie))})
    return out


def _cracking_moments(sec):
    # rc_rec: slab, rc_rib: T-beam (Plattenbalken), both per width b like MEd [kNm]
    if sec.section_type == "rc_rib":
        return {"Mr_n [kNm]": sec.mr_pb_n / 1e3, "Mr_p [kNm]": sec.mr_pb_p / 1e3}
    return {"Mr_n [kNm]": sec.mr_n / 1e3, "Mr_p [kNm]": sec.mr_p / 1e3}


def utilizations(member):
    # utilization (demand / resistance, > 1: not fulfilled) of every active verification; same rules as
    # struct_optimization.failed_checks, which must have been called before (sets qk_zul_gzt and fire_resistance)
    sec = member.section
    t = sec.section_type
    out = {"ULS": member.qk / member.qk_zul_gzt if member.qk_zul_gzt > 0 else math.inf}
    if t == "rc_rec":
        cracked = not (member.mkd_p < sec.mr_p and abs(member.mkd_n) < abs(sec.mr_n))
    else:
        cracked = t == "rc_rib"
    g = "_ger" if cracked else ""
    out["SLS1"] = max(getattr(member, f"w_{k}{g}") / getattr(member, f"w_{k}_adm") for k in ("install", "use", "app"))
    if t in ("wd_rec", "wd_rib", "tcc"):
        rq = member.requirements
        sls2 = [member.wf_ed / (rq.w_f_cdr1 * member.r1), member.ve_ed / member.ve_cd]
        if member.f1 < rq.f1:
            sls2.append(member.a_ed / rq.a_cd)
        out["SLS2"] = max(sls2)
    if t != "wd_rib" and member.fire_resistance is not None:
        out["FIRE"] = member.requirements.t_fire / member.fire_resistance if member.fire_resistance > 0 else math.inf
    return out


def relevant_check(member):
    # governing verification (highest utilization) in the names of the database, e.g. ("GZG", "SLS1 0.98")
    util = utilizations(member)
    name = max(util, key=util.get)
    return CRITERIA[name], f"{name} {util[name]:.2f}"


def columns_key(crsec_type, is_2d):
    return f"{crsec_type}_2D" if is_2d else crsec_type


def deckenrechner_row(run, criterion, variant, length, entry, crsec_type, system, plot_label, is_2d=False,
                      member_id=None):
    # one row of the database sheet of the section type; entry None (no feasible section): only the inputs
    key = columns_key(crsec_type, is_2d)
    mem = entry["member"] if entry is not None else None
    values = {"Member_ID": member_id, "criteria": CRITERIA.get(criterion, criterion),
              "Datenquelle": DATENQUELLE[run["basetype"]], "variant": VARIANT.get(variant, variant),
              "Nutzung": run["use"], "plot_label": plot_label, "section_type": crsec_type,
              "Statisches System": SYSTEM[system], "sound": run["sound"], "l_tot [m]": length,
              "Bodenaufbau": run["floor"]}
    if mem is None:
        return {col: values.get(col) for col in COLUMNS[key]}
    sec, fl = mem.section, mem.floorstruc
    values.update(_materials(sec))
    screed = [layer.lifespan for layer in fl.layers if "Unterlagsboden" in layer.name]
    g_struct = sec.g0k / sec.b / 1e3
    geo, ind = _geometry(sec), _indicators(sec)
    co2_struct = ind["co2 Struktur [kgCO2eq/m2]"]
    values.update(geo)
    values.update(ind)
    if crsec_type[:2] == "rc":
        values["Bew_Gehalt [kg/m3]"] = sec.Bew_Gehalt
        values.update(_cracking_moments(sec))
    elif sec.section_type == "tcc":  # mesh per m3 of concrete layer [kg/m3]
        values["Bew_Gehalt [kg/m3]"] = sec.volume_reinforcement * sec.rebar_type.density / sec.h_c
    values.update({
        "MEd_n [kNm]": mem.mEd_n / 1e3, "MEd_p [kNm]": mem.mEd_p / 1e3, "VEd [kN]": mem.vEd / 1e3,
        "relevant_check": relevant_check(mem)[0],
        "h_tot [m]": geo["h_QS [m]"] + fl.h_Floor,
        "lifespan Estrich [a]": screed[0] if screed else None,
        "h_Bodenaufbau [m]": fl.h_Floor,
        "co2 Bodenaufbau [kgCO2eq/m2]": fl.co2_Floor,
        "co2 Bodenaufbau pro Jahr [kgCO2eq/m2a]": fl.co2_a_Floor,
        "co2 [kgco2eq/m2]": co2_struct + fl.co2_Floor,
        "co2 pro Jahr [kgco2eq/m2a]": co2_struct / STRUCTURE_LIFESPAN + fl.co2_a_Floor,
        # floor UBP / PrE need database_261129.db or newer, otherwise None (and the totals stay empty)
        "UBP Bodenaufbau [UBP/m2]": fl.ubp_Floor, "PrE Bodenaufbau [kWh/m2]": fl.pre_Floor,
        "UBP Bodenaufbau pro Jahr [UBP/m2a]": fl.ubp_a_Floor, "PrE Bodenaufbau pro Jahr [kWh/m2a]": fl.pre_a_Floor,
        **_totals(ind["UBP Struktur [UBP/m2]"], fl.ubp_Floor, fl.ubp_a_Floor, "UBP [UBP/m2]", "UBP pro Jahr [UBP/m2a]"),
        **_totals(ind["PrE Struktur [kWh/m2]"], fl.pre_Floor, fl.pre_a_Floor, "PrE [kWh/m2]", "PrE pro Jahr [kWh/m2a]"),
        "Last Struktur [kN/m2]": g_struct, "Last Bodenaufbau [kN/m2]": fl.gk_area / 1e3,
        "Last_tot [kN/m2]": g_struct + fl.gk_area / 1e3})
    return {col: values.get(col) for col in COLUMNS[key]}
