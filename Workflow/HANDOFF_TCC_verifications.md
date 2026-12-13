# HANDOFF: TCC cross-section verifications (status 13.12.2026)

Goal: keep the TCC checks in `struct_analysis.py` **superficial** (first-pass comparison of slab variants), but cover the
critical ones properly and **cite standards only** (no theses). Dynamics, shrinkage, construction stage stay out for
now. Work happens **directly in this repo** (`Workflow/struct_analysis.py`, class `TCC`); test afterwards with
`Workflow/261030_Template_Examples_1D.py` (run with `../.venv/bin/python`, system python has no `optuna`; ~6 min).
Approach: **step by step** (diagnose → add one check → see effect), not "implement everything and remove later".

Trigger (supervisor Anna): the concrete slab is not fully in compression in some cases → check the stresses at **all 4
points** (concrete top/bottom, timber top/bottom) + connector. In addition: M_cr vs. bare slab + minimum reinforcement.

Visual summary (3 A4 pages, decisions, comparisons, sources): `~/Downloads/TCC_verification_overview.html`.

## Sources (local)
`~/Desktop/NORMEN|FoSa/EC/Holz/`
- `3232343.pdf` = **DIN CEN/TS 19103:2022** (TCC standard) ← main reference
- `3655330.pdf` = EN 1995-1-1:2025 (γ-method in Annex B.5)
- `3644707.pdf` = EN 1995-1-2:2026 (TCC in fire: 7.2.5, for later)
- `fulltext382625376.pdf` = draft DIN CEN/TS 19103/NA
- ETH formula collection: `~/Desktop/STUDIUM MASTER/SS 2026/TS_I&II/AMIV_ETHZ_Summaries_Template_Landscape__TS_I_II_.pdf`,
  section 9 "Gamma Method (TCC)" (9.1 stiffnesses, 9.2 stresses, 9.3 verifications t=0 / t=3–7 y / t=∞)

## Status per check (CEN/TS 19103)
| Check | Clause | Status |
|---|---|---|
| ① Concrete top σ_c,d ≤ f_cd | 8.2.2 (8.1) | **done** `Mu_checks["c_sup"]` |
| ② Concrete bottom σ_t,d ≤ f_ctd; if not → cracked, cracked zone = non-load-bearing layer | 8.2.2 (8.2), (2); 7.1.1(10) | **done** via cracked section (f_ct = 0 in ULS, EN 1992-1-1 6.1(2)P) |
| ③ Timber top, compression ≤ f_c,0,d | 8.2.1 → EN 1995-1-1 | **done** `Mu_checks["w_sup"]` (can govern for C24 + soft joints) |
| ④ Timber bottom σ_t,0/f_t,0,d + σ_m/f_m,d ≤ 1 | 8.2.1 → EN 1995-1-1 6.2.3 | **done** `Mu_checks["w_inf"]` |
| Timber shear | EN 1995-1-1 Annex B | **done** `calc_vu`, same cracked section |
| Connector F_v,Ed / F_v,Rd ≤ 1, F_v,Rd = k'_mod·F_v,Rk/γ_v, γ_v = 1.25 | 8.2.3, 4.4.2(5), 10.3 | **open** (no F_Rd in DB) |
| Crack control / min. reinforcement / bare slab | 9.4.2 (→ EN 1992-1-1 7.3.2), EN 1992-1-1:2023 12.2(2), Anna 0.2 % | **done as report** `calc_crack_control` |

## Done in this session (13.12.2026) — part 1 = section resistance
Code in `Workflow/struct_analysis.py` (line numbers as of 13.12.):
- **`Wood`** (l.52): SELECT also reads `ftd`, `fcd` (DB design values f_t,0,d, f_c,0,d; SIA 265).
- **`TCC.calc_cracked_cs_props(i, h_c, d)`** (l.1723): γ-method for one ULS stiffness state with a given load-bearing
  concrete height h_c and gap d. Same formulas as `calc_gamma`/`calc_EIeff` (checked: identical for h_c = self.h_c).
- **`TCC.calc_mu`** (l.1748), per ULS stiffness state i (0: ULS_0, 1: ULS_fin):
  1) uncracked section; 2) if γ₁a₁ < h_c/2 (bottom edge in tension) → cracked: solve h_c_eff with σ(bottom of h_c_eff) = 0
  (brentq), gap d + (h_c − h_c_eff), recompute (f_ct = 0: TS 7.1.1(9); gap: 7.1.1(10); mesh in the cracked zone
  neglected, E_s·A_s ≈ 2 % of E_c·A_c,eff); ULS_fin uses at most h_c_eff of ULS_0 (note to 7.1.1(10): cracks remain;
  effect on M_R,fin −0.1…+1.1 %); 3) η = stress per 1 Nm / design strength at ①③④, **M_R = 1/η**.
  Returns `{"c_sup", "w_sup", "w_inf"}: [M_R ULS_0, M_R ULS_fin]` → `self.Mu_checks`; also `self.h_c_eff[i]`.
  No `k_mod` between the states (creep only via stiffness; formula collection 9.3).
- **`TCC.__init__`** (l.1544): `self.Mu = min over Mu_checks per state` is **TEMPORARY** (compatibility for
  `calc_qk_zul_gzt`, `fire_minimizer`, `struct_optimization.py:1406`) until part 2.
- **`TCC.calc_vu`** (l.1884): uses the same cracked section, `k_mod` removed.
- **`TCC.fire_minimizer`** (l.1925): fire factor per check point: timber × 1.8 (SIA 265 4.5.2.5 eq. (265.51), only
  timber/wood-based materials), concrete c_sup × f_ck/f_cd → σ_c,d,fi ≤ f_ck (Lignum bsv 3.1 appendix 4, A.4.7 eq. (A4);
  EN 1995-1-2:2025 7.2.5.1(6): concrete acc. to EN 1992-1-2). Connector in fire for step 3: Lignum A.4.8 eq. (A5)
  R_d,fi = k_mod,fi·R_v,k, R_v,k per SFS VB screw pair from eq. (A1) → possible F_Rk source.
- **`TCC.calc_crack_control(rho_min=0.002)`** (l.1820), report only, stored in `self.crack_control`:
  a) `M_cr_composite[i]`: composite moment at which the uncracked concrete bottom edge reaches f_ctm (SLS stiffness,
  includes N_c) → compare with M_Ed,SLS in Member1D (part 2);
  b) bare slab M_R,slab = A_s·f_yk·0.9d ≥ M_cr,slab = f_ctm·b·h_c²/6 (`ductile_slab`);
  c) A_s,min = max(k_c·k·f_ctm·A_ct/f_yk, 0.80 cm²/m) with k_c = 0.4, k = 1, A_ct = b·h_c/2 (EN 1992-1-1 7.3.2, ≙ TS
  Tab. 9.1: all 99 table values reproduced, no table in code) and `rho_min·b·d`.
- Stub `m_crack_control` and the old `max(composite, m_cmin, mr)` in `calc_mu` removed.
- Naming: `inf` = inferior (bottom edge), `infty` = t = ∞ in the whole TCC section; `sup` = top edge.

## Key results (details in the HTML overview)
- **Concrete in tension, 4 approaches:** A ignore (formula collection) → up to +19 % unconservative at ULS_0;
  B σ_t ≤ f_ctd as failure → governs everywhere, 3–10× too conservative; **C always cracked (implemented)**;
  D exact load path (uncracked up to M_cr,d, cracked above). **C vs D over 3 072 sections/state: median 1.000, worst
  0.973, 0 % deviate > 5 %** → the simplification does not drive results. Scripts: `/tmp/tcc_proto/` (temporary).
- With screws the concrete bottom is in tension at ULS_0 in practically all sections (γ₀ ≈ 0.06–0.26).
- Template (min variant, h_QS [m]) hbv_rec 4–12 m: 0.138 / 0.207 / 0.274 / 0.356 / 0.423; hbv_rib: 0.184 / 0.263 /
  0.350 / 0.462 / 0.532. **"Fire" governs everywhere**; long spans unchanged by all ULS changes → another part of the
  fire check governs there (not diagnosed).
- Crack control (C30/37, Ø6 @ 150 at mid-depth, A_s = 1.88 cm²/m): bare slab **brittle from h_c ≈ 100 mm**
  (M_R 4.2 < M_cr 4.8 kNm/m) although A_s,min (7.3.2) is met; in service the concrete cracks at ≈ 0.5·M_u (SLS_0).

## Next steps
1. **Part 2 — `Member1D.calc_qk_zul_gzt`** (l.2465) per check point k with `section.Mu_checks` / `Vu`:
   - t = 0: M_Ed/M_R,k[0]; t = 3–7 y: 1.25·M_perm/M_R,k[1] + M_inst/M_R,k[0]; t = ∞: same without 1.25
     (always covered by 3–7 y as long as η ≥ 0); minimum over k × cases → `uls_governing_mode` (e.g. "w_inf, t=3–7y").
   - **ψ₂ instead of ψ₀**: perm = g + ψ₂·q, inst = (1 − ψ₂)·q (now (1−ψ₀), identical for cat. A/B only by coincidence).
   - The pure t = 0 check is missing today (matters for c_sup).
   - Compare M_Ed,SLS with `crack_control["M_cr_composite"]` (report).
   - Then remove the TEMPORARY `self.Mu` (check `fire_minimizer`, `struct_optimization.py:1406`).
2. **Ask Anna:** 0.2 % of b·d (now) or b·h_c? crack control report-only or limiting? brittle bare slab from h_c ≈ 100 mm
   (more / lower-placed reinforcement?); ξ = 0.025 vs 0.035 with floating screed (TS 9.3.2(2)).
3. **Connector check:** add `F_Rd` (or `F_Rk`) to sheet `connector_TCC` in the Datenbankdefinition (values from ETA,
   do not invent; DBS_7.5 = SFS VB-48-7.5x165, ETA-13/0699; notches TS 10.3.4.3) → V_u,conn per check point with the
   cracked section: F = γ₁·E_c·A_c·a₁·s·V/(EI)_ef (B.96).
4. **Fire diagnosis:** what governs at long spans (burn-through in `remaining_section`, connector stiffness k_modFi
   → concrete almost fully cracked in fire). `remaining_section` swallows all exceptions (`except Exception`) → returns None.
5. Later: validity flags (5 % rule TS 7.1.1(3)/(4) — `hbv_rec` s = 0.50 m violates it for spans < 10 m; neutral axis in
   timber for the shear formula), vibration, fire acc. to EN 1995-1-2:2026 7.2.5, ψ_conc wording (TS Tab. 7.1, γ_ULS,0
   vs γ_SLS,0).

Working rules: ask before touching other people's code or deviating from the plan; data/tabulated values belong in
the Excel Datenbankdefinition → DB (or use the formula behind the table), not hard-coded; the user implements step by
step and asks for a review afterwards.
