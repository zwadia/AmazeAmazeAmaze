# ascent_leo v2 - Starter Lifter Mk-I ascent GNC (Space Race v18.4 flight VM subset)
# S1: vertical rise -> pitch kick -> closed-loop FPA profile with max-Q throttling
#     and Q*sin(aoa)-bounded attitude.
# S2: closed-loop linear-acceleration guidance to a circular parking orbit, then
#     explicit SECO once the vis-viva orbit is inside the success envelope.
# v2: every telem read goes through .get() with a physical fallback. The live
#     server omitted body_mu_m3_s2 (test stand T+179.5s KeyError), despite the ICD.
# VM subset only: bare math builtins, no tuples/comprehensions/try/is/lambda.

H_TGT = 220000.0       # guidance target altitude (m), circular
PERI_CUT = 200000.0    # SECO when periapsis reaches this (m)
PERI_MIN = 150000.0    # never SECO below this periapsis (doc floor 145 km)
KICK_V = 50.0          # surface speed to start the pitch kick (m/s)
KICK_DEG = 1.0         # pitch kick magnitude (deg off vertical)
ALT_END = 60000.0      # S1 FPA profile reaches FPA_END at this altitude (m)
FPA_END = 22.0         # S1 reference flight-path angle at/after ALT_END (deg)
PROF_EXP = 0.55        # S1 profile shape exponent
K_FPA = 1.0            # S1 FPA-tracking gain (deg pitch per deg FPA error)
Q_SOFT = 0.62          # begin throttling at this fraction of max_q_limit_pa
Q_HARD = 0.80          # throttle at floor by this fraction
AOA_MAX = 20.0         # hard cap on commanded AoA about air-relative FPA in S1 (deg)
AOA_Q_FRAC = 0.5       # fraction of the Q*sin(aoa) structural allowance S1 may use
FAIRING_ALT = 118000.0 # jettison fairing above this (m), safely above atm_top
TRIM_DV = 45.0         # final trim on 1 engine at min throttle below this dv (m/s)
G0 = 9.80665
# Fallbacks used only if a telem key is absent (Earth / Starter Lifter Mk-I S2).
EARTH_MU = 3.986004418e14
EARTH_R = 6371000.0
S2_THRUST_KN = 1160.0
S2_ISP_S = 463.79
TARGET_ALT = 400000.0
QLIM_DEFAULT = 52000.0


def kin(telem):
    big_r = telem.get("body_radius_m", EARTH_R)
    alt = telem.get("alt_m", 0.0)
    r = telem.get("r_m", big_r + alt)
    mu = telem.get("body_mu_m3_s2", 0.0)
    if mu <= 0.0:
        lg = telem.get("local_g_ms2", 0.0)
        g0 = telem.get("body_g_ms2", telem.get("gravity_ms2", 0.0))
        if lg > 0.0:
            mu = lg * r * r
        elif g0 > 0.0:
            mu = g0 * big_r * big_r
        else:
            mu = EARTH_MU
    vr = telem.get("v_radial_ms", 0.0)
    vrel = telem.get("v_rel_tangential_ms", 0.0)
    vt = telem.get("v_tangential_ms", vrel + telem.get("rot_vel_ms", 0.0) * r / big_r)
    return {"R": big_r, "alt": alt, "r": r, "mu": mu, "vr": vr, "vt": vt, "vrel": vrel}


def orbit(k):
    mu = k["mu"]
    r = k["r"]
    vr = k["vr"]
    vt = k["vt"]
    en = 0.5 * (vr * vr + vt * vt) - mu / r
    h = r * vt
    e = sqrt(max(0.0, 1.0 + 2.0 * en * h * h / (mu * mu)))
    if en >= 0.0:
        return {"apo": 1.0e12, "peri": -k["R"], "e": e}
    a = -mu / (2.0 * en)
    return {"apo": a * (1.0 + e) - k["R"], "peri": a * (1.0 - e) - k["R"], "e": e}


def air_fpa_deg(telem, k):
    vr = k["vr"]
    va = telem.get("v_air_ms", sqrt(vr * vr + k["vrel"] * k["vrel"]))
    if va <= 15.0:
        return 90.0
    vat = sqrt(max(0.0, va * va - vr * vr))
    return degrees(atan2(vr, vat))


def s1_cmd(telem, mem, k):
    q = telem.get("dyn_pressure_pa", 0.0)
    qlim = telem.get("max_q_limit_pa", QLIM_DEFAULT)
    vr = k["vr"]
    vs = telem.get("v_surface_ms", sqrt(vr * vr + k["vrel"] * k["vrel"]))
    va = telem.get("v_air_ms", vs)
    fpa_air = air_fpa_deg(telem, k)
    # surface-relative FPA drives the trajectory shape (wind-independent)
    fpa = 90.0
    if vs > 15.0:
        fpa = degrees(atan2(vr, k["vrel"]))
    mode = mem.get("s1", 0)
    if mode == 0 and vs >= KICK_V:
        mode = 1
    if mode == 1 and fpa <= 90.0 - KICK_DEG and vs > 40.0:
        mode = 2
    mem["s1"] = mode
    if mode == 0:
        pitch = 90.0
    elif mode == 1:
        pitch = 90.0 - KICK_DEG
    else:
        # closed-loop: steer surface FPA onto an altitude-scheduled profile
        x = clamp(k["alt"] / ALT_END, 0.0, 1.0)
        fpa_ref = 90.0 - (90.0 - FPA_END) * pow(x, PROF_EXP)
        pitch = fpa + K_FPA * (fpa_ref - fpa)
    # aero-safe: bound AoA about the air-relative FPA so that Q*sin(aoa) uses at
    # most AOA_Q_FRAC of the 0.30*max_q structural allowance
    if mode > 0 and va > 40.0:
        s = AOA_Q_FRAC * 0.30 * qlim / max(q, 1.0)
        lim = AOA_MAX
        if s < 1.0:
            lim = min(AOA_MAX, degrees(asin(s)))
        pitch = clamp(pitch, fpa_air - lim, fpa_air + lim)
    # max-Q throttling
    frac = q / qlim
    thr = 1.0
    if frac > Q_SOFT:
        thr = 1.0 - 0.68 * (frac - Q_SOFT) / (Q_HARD - Q_SOFT)
    thr = clamp(thr, 0.32, 1.0)
    # rate-limit throttle increases to avoid chatter
    last = mem.get("thr", 1.0)
    if thr > last + 0.05:
        thr = last + 0.05
    mem["thr"] = thr
    cmd = {"throttle": thr, "pitch_deg": clamp(pitch, -90.0, 90.0)}
    if telem.get("stage_fuel_t", 1.0) <= 0.02:
        cmd["stage_sep"] = True
    return cmd


def s2_cmd(telem, mem, k):
    orb = orbit(k)
    r = k["r"]
    mu = k["mu"]
    vr = k["vr"]
    vt = k["vt"]
    m = telem.get("mass_t", 30.0)
    f_kn = telem.get("max_thrust_kn", S2_THRUST_KN)
    ve = max(100.0, telem.get("isp_eff_s", S2_ISP_S) * G0)
    fuel = telem.get("stage_fuel_t", 10.0)
    v_tgt = sqrt(mu / (k["R"] + H_TGT))
    dvh = v_tgt - vt
    dv = sqrt(dvh * dvh + vr * vr)

    # SECO: inside the envelope with margin, or out of fuel with a valid orbit
    ok = orb["peri"] >= PERI_MIN and orb["e"] < 0.2 and orb["apo"] < 3.5 * telem.get("target_alt_m", TARGET_ALT)
    if ok and (orb["peri"] >= PERI_CUT or fuel < 0.3 or dvh < 0.0):
        mem["seco"] = 1
    if mem.get("seco", 0) == 1:
        return {"throttle": 0.0, "pitch_deg": 0.0}

    a_t = f_kn / max(m, 0.1)
    mdot = f_kn / ve
    tgo = (m / max(mdot, 1e-6)) * (1.0 - exp(-max(dv, 0.0) / ve))
    pitch = mem.get("p2", 20.0)
    if tgo > 8.0:
        dh = H_TGT - k["alt"]
        acc = 6.0 * dh / (tgo * tgo) - 4.0 * vr / tgo
        need = acc + mu / (r * r) - vt * vt / r
        pitch = degrees(asin(clamp(need / a_t, -0.5, 0.95)))
        mem["p2"] = pitch
    cmd = {"throttle": 1.0, "pitch_deg": clamp(pitch, -30.0, 70.0)}
    if dv < TRIM_DV:
        cmd["throttle"] = 0.32
        cmd["active_engines"] = 1
    if mem.get("fj", 0) == 0 and k["alt"] > FAIRING_ALT and telem.get("atm_pressure_pa", 0.0) <= 0.0:
        cmd["fairing_jettison"] = True
        mem["fj"] = 1
    return cmd


def step(telem, mem):
    k = kin(telem)
    if telem.get("stage_idx", 0.0) < 0.5:
        return s1_cmd(telem, mem, k)
    return s2_cmd(telem, mem, k)
