# Ascent guidance v1 for the Starter Lifter Mk-I (Space Race Python-subset VM).
#
# Stage 1: vertical rise, then an altitude-scheduled pitch-over held close to
# the surface-relative velocity vector while dynamic pressure is high, with a
# throttle bucket near the max-Q limit.
# Stage 2: closed-loop radial guidance to a circular parking orbit, g-limited,
# ending in an explicit vis-viva SECO (the VM has no auto-SECO).
#
# Written for the strictest reading of the VM grammar: no tuples, keyword
# arguments, methods other than dict .get(), or module-level state.


def step(telem, mem):
    # Tuning constants (locals, since module-level state is not documented).
    h_kick = 400.0        # m, end of the vertical rise
    h_end = 62000.0       # m, altitude where the pitch program reaches p_end
    p_end = 24.0          # deg above the horizon at h_end
    n_exp = 0.62          # shape of the pitch program
    aoa_max = 6.0         # deg allowed off the velocity vector while Q is high
    a_cap = 34.0          # m/s^2 thrust acceleration cap on Stage 2 (about 3.5 g)
    peri_floor = 152000.0  # m, lowest periapsis accepted (the server requires 145 km)

    r = telem["r_m"]
    radius = telem["body_radius_m"]
    mu = telem["body_mu_m3_s2"]
    alt = telem["alt_m"]
    vr = telem["v_radial_ms"]
    vt = telem["v_tangential_ms"]
    q = telem["dyn_pressure_pa"]
    q_lim = telem["max_q_limit_pa"]
    stage = telem["stage_idx"]
    mass = telem["mass_t"]
    fmax = max(telem["max_thrust_kn"], 1.0)
    engine_count = int(telem["engine_count"])

    if mem.get("init", 0) == 0:
        mem["init"] = 1
        mem["v_rot"] = vt  # on the pad the inertial tangential speed is the rotation assist
        mem["seco"] = 0

    if mem["seco"] == 1:
        return {"throttle": 0.0, "pitch_deg": 0.0}

    # Vis-viva orbital elements from raw telemetry.
    energy = 0.5 * (vr * vr + vt * vt) - mu / r
    ang = r * vt
    ecc = sqrt(max(0.0, 1.0 + 2.0 * energy * ang * ang / (mu * mu)))
    peri = -radius
    apo = 1.0e12
    if energy < 0.0:
        sma = -mu / (2.0 * energy)
        peri = sma * (1.0 - ecc) - radius
        apo = sma * (1.0 + ecc) - radius
    h_ins = clamp(telem["target_alt_m"], 200000.0, 260000.0)  # insertion altitude
    peri_seco = max(peri_floor, h_ins - 35000.0)
    # Normal cutoff is on periapsis. If the stage arrives low and is already
    # raising apoapsis instead, cut off as soon as the orbit is safe.
    if ecc < 0.2 and (peri >= peri_seco or (peri >= peri_floor and apo > h_ins + 60000.0)):
        mem["seco"] = 1
        return {"throttle": 0.0, "pitch_deg": 0.0}

    throttle = 1.0
    engines = engine_count
    sep = False
    jettison = False
    if telem["fairing_attached"] and alt > 112000.0:
        jettison = True  # only above the 110 km atmosphere top, so no unfaired Q or heating limit

    if stage == 0:
        if telem["stage_fuel_t"] <= 0.3:
            sep = True
        pitch = 90.0
        if alt > h_kick:
            frac = clamp((alt - h_kick) / (h_end - h_kick), 0.0, 1.0)
            pitch = 90.0 - (90.0 - p_end) * frac ** n_exp
        if q > 2000.0:
            v_rel_t = vt - mem["v_rot"] * r / radius
            fpa = degrees(atan2(vr, v_rel_t))
            pitch = clamp(pitch, fpa - aoa_max, fpa + aoa_max)
        if q > 0.80 * q_lim:
            throttle = 0.60
    else:
        v_circ = sqrt(mu / (radius + h_ins))
        dv = max(0.0, v_circ - vt)
        acc_full = fmax / mass  # kN per tonne is m/s^2
        throttle = clamp(a_cap / acc_full, 0.32, 1.0)
        if dv < 80.0:
            throttle = 0.32
            engines = 1
        acc = acc_full * throttle * engines / engine_count
        v_exh = max(telem["isp_eff_s"], 100.0) * 9.80665
        t_go = mass * v_exh / fmax * (1.0 - exp(-dv / v_exh))  # rocket-equation burn time at full thrust
        t_go = max(40.0, max(t_go, dv / a_cap))
        g_eff = mu / (r * r) - vt * vt / r
        a_r = 6.0 * (h_ins - alt) / (t_go * t_go) - 4.0 * vr / t_go
        s = clamp((a_r + g_eff) / acc, -0.35, 0.70)
        pitch = degrees(asin(s))

    return {
        "throttle": throttle,
        "active_engines": engines,
        "pitch_deg": pitch,
        "stage_sep": sep,
        "fairing_jettison": jettison,
    }
