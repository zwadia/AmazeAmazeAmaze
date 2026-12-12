"""Local twin of the Space Race v18.4 0.5 s polar RK4 ascent engine.

Implements PHYSICS_SPEC.md section 4 (equations of motion, atmosphere, wind,
drag, nozzle backpressure, RUD limits and orbit-insertion criteria) so ascent
controllers can be iterated locally for $0 before paying for the HITL flight
stand. Where the spec is silent, the choice made here is listed in the README.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

G0 = 9.80665
P0_PA = 101_325.0
DT_S = 0.5
MIN_THROTTLE = 0.32
MAX_ASCENT_G = 13.0
UNFAIRED_MAX_Q_PA = 14_000.0
UNFAIRED_HEAT_LIMIT_WM2 = 280_000.0
AOA_LOAD_FRACTION = 0.30
AOA_LOAD_MIN_Q_PA = 5_000.0


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


@dataclass(frozen=True)
class Body:
    id: str
    mu: float  # m^3/s^2
    radius_m: float
    rho0: float
    h_scale_m: float
    atm_top_m: float
    temp0_k: float
    gamma_r: float
    k_sg: float
    eq_rot_ms: float
    parking_alt_m: float
    wind_peak_m: float
    wind_width_m: float
    wind_amp_ms: float

    @property
    def min_safe_peri_m(self) -> float:
        return self.atm_top_m + 35_000.0


EARTH = Body(
    id="earth", mu=3.986004418e14, radius_m=6_371_000.0, rho0=1.225, h_scale_m=8400.0,
    atm_top_m=110_000.0, temp0_k=288.0, gamma_r=401.8, k_sg=1.7415e-4, eq_rot_ms=465.1,
    parking_alt_m=220_000.0, wind_peak_m=11_500.0, wind_width_m=4200.0, wind_amp_ms=26.0,
)

# propellant: (base vacuum Isp in s, tank_mass_frac)
PROPELLANTS = {"kerolox": (342.0, 0.042), "methalox": (378.0, 0.048), "hydrolox": (455.0, 0.075)}


@dataclass(frozen=True)
class Stage:
    name: str
    propellant: str
    propellant_mass_t: float
    engine_count: int
    thrust_per_engine_kn: float  # vacuum
    eps: float  # nozzle expansion ratio
    reusable: bool = False
    dry_mass_t: float = 0.0  # 0 means "use the physical dry-mass floor"

    @property
    def isp_vac_s(self) -> float:
        eps_norm = clamp(math.log(self.eps / 8.0) / math.log(15.0), 0.0, 1.0)
        return PROPELLANTS[self.propellant][0] * (0.91 + 0.13 * eps_norm)

    @property
    def dry_t(self) -> float:
        """Physical stage dry-mass floor for an Earth-built chemical stage."""
        total_kn = self.engine_count * self.thrust_per_engine_kn
        engines = max(total_kn / 1150.0, 0.08 * self.engine_count)
        recovery = min(4.5, 0.6 + 0.012 * self.propellant_mass_t) if self.reusable else 0.0
        tanks = self.propellant_mass_t * PROPELLANTS[self.propellant][1]
        floor = max(0.6, tanks + engines + 0.004 * (self.eps - 8.0) + recovery + 0.45)
        return max(self.dry_mass_t, floor)


@dataclass(frozen=True)
class Vehicle:
    name: str
    stages: tuple
    fairing_diameter_m: float
    fairing_length_m: float
    max_q_pa: float = 52_000.0
    fairing_mass_t: float = 0.0
    bus_mass_t: float = 0.0  # frame, avionics, solar and radiator carried to orbit


# Stage figures are from the quickstart page; dry masses come from the spec's
# dry-mass floor. The blueprint's fairing and bus masses are not published.
STARTER_LIFTER_MK1 = Vehicle(
    name="bp_starter_lifter_mk1",
    stages=(
        Stage("Booster-S1", "methalox", 410.0, 9, 890.0, 16.0, reusable=True),
        Stage("Upper-S2", "hydrolox", 110.0, 2, 580.0, 78.0),
    ),
    fairing_diameter_m=4.8,
    fairing_length_m=12.5,
)


@dataclass(frozen=True)
class LaunchSite:
    id: str
    lat_deg: float
    elevation_m: float
    min_azimuth_deg: float
    max_azimuth_deg: float


CORNWALL = LaunchSite("earth_cornwall", 50.44, 119.0, -20.0, 115.0)


@dataclass(frozen=True)
class Dispersion:
    atm: float = 1.0  # [0.985, 1.015]
    thrust: float = 1.0  # [0.990, 1.010]
    wind: float = 0.0  # [-1.0, 1.0]


def sample_case(seed, max_live_wind_ms=30.0):
    """Return (Dispersion, live wind shear in m/s) drawn uniformly for a seed.

    The ranges are the spec's; the server's own seed-to-sample mapping is not
    published, so a local seed does not reproduce the same server seed.
    """
    rng = random.Random(seed)
    disp = Dispersion(rng.uniform(0.985, 1.015), rng.uniform(0.990, 1.010), rng.uniform(-1.0, 1.0))
    return disp, rng.uniform(0.0, max_live_wind_ms)


def atmosphere(body, alt_m, elevation_m=0.0, atm_disp=1.0):
    """Return (rho, p_amb, a_sound, h_asl) from the elevation-shifted barometric model."""
    h = max(0.0, alt_m) + max(0.0, elevation_m)
    temp = max(190.0, body.temp0_k - 0.0055 * min(h, 12_000.0))
    a_sound = max(180.0, math.sqrt(body.gamma_r * temp))
    if h >= body.atm_top_m:
        return 0.0, 0.0, a_sound, h
    h_eff = (1.04 if h < 12_000.0 else 0.90) * body.h_scale_m
    tau = clamp((body.atm_top_m - h) / 6000.0, 0.0, 1.0)
    decay = math.exp(-h / h_eff) * tau * atm_disp
    return body.rho0 * decay, P0_PA * decay, a_sound, h


def wind_ms(body, h_asl, live_wind_shear_ms, wind_disp):
    """Jet-stream and synoptic wind along the launch azimuth at h_asl."""
    z = (h_asl - body.wind_peak_m) / body.wind_width_m
    bump = math.exp(-0.5 * z * z)
    if live_wind_shear_ms != 0.0:
        sign = -1.0 if wind_disp < -0.15 else 1.0
        fade = clamp((body.atm_top_m - h_asl) / 35_000.0, 0.0, 1.0)
        return sign * live_wind_shear_ms * (0.32 + 0.68 * bump) * fade * (1.0 + 0.10 * wind_disp)
    return wind_disp * body.wind_amp_ms * bump


def drag_cd(mach, fineness, fairing_attached):
    base = clamp(0.34 / math.sqrt(fineness), 0.14, 0.34)
    transonic = 0.28 * math.exp(-(((mach - 1.05) / 0.32) ** 2))
    supersonic = 0.13 / math.sqrt(max(0.3, mach * mach - 0.85)) if mach > 1.25 else 0.0
    return (base + transonic + supersonic) * (1.0 if fairing_attached else 2.75)


def orbit_elements(mu, radius_m, r, v_r, v_t):
    """Return (apoapsis altitude, periapsis altitude, eccentricity) by vis-viva.

    Apoapsis is infinite for an unbound trajectory.
    """
    energy = 0.5 * (v_r * v_r + v_t * v_t) - mu / r
    h = r * v_t
    ecc = math.sqrt(max(0.0, 1.0 + 2.0 * energy * h * h / (mu * mu)))
    semi_latus = h * h / mu
    periapsis = semi_latus / (1.0 + ecc) - radius_m
    apoapsis = semi_latus / (1.0 - ecc) - radius_m if energy < 0.0 and ecc < 1.0 else math.inf
    return apoapsis, periapsis, ecc


@dataclass
class FlightResult:
    ok: bool = False
    outcome: str = ""  # orbit | rud_max_q | rud_aoa | rud_heating | rud_g_load | impact | timeout | script_error
    detail: str = ""
    t_s: float = 0.0
    apoapsis_m: float = 0.0
    periapsis_m: float = 0.0
    ecc: float = 0.0
    liftoff_twr: float = 0.0
    q_limit_pa: float = 0.0
    max_q_pa: float = 0.0
    max_q_t_s: float = 0.0
    max_q_alt_m: float = 0.0
    max_aoa_load: float = 0.0  # peak Q*sin(aoa) / (0.30 * limit) while Q > 5,000 Pa; RUD above 1
    max_g: float = 0.0
    max_unfaired_heat_wm2: float = 0.0
    fuel_left_t: list = field(default_factory=list)
    events: list = field(default_factory=list)  # (t_s, name, detail)
    trace: list = field(default_factory=list)


@dataclass
class _Condition:
    rho: float
    p_amb: float
    wind: float
    v_air: float
    mach: float
    q: float
    aoa_rad: float
    heat_wm2: float
    g_load: float
    f_max_n: float
    isp_eff_s: float


def simulate_ascent(
    step_fn,
    *,
    vehicle=STARTER_LIFTER_MK1,
    site=CORNWALL,
    azimuth_deg=90.0,
    payload_t=0.0,
    live_wind_shear_ms=0.0,
    dispersion=Dispersion(),
    target_alt_m=None,
    t_max_s=1800.0,
    trace_every_s=0.0,
):
    """Fly `step_fn(telem, mem)` from the pad and return a FlightResult."""
    body = EARTH
    mu, radius = body.mu, body.radius_m
    v_rot = body.eq_rot_ms * math.cos(math.radians(site.lat_deg)) * math.sin(math.radians(azimuth_deg))
    a_ref = math.pi * (max(1.0, vehicle.fairing_diameter_m) / 2.0) ** 2
    fineness = clamp(vehicle.fairing_length_m / vehicle.fairing_diameter_m, 1.5, 12.0)
    target_alt = max(body.parking_alt_m if target_alt_m is None else target_alt_m, body.atm_top_m + 35_000.0)
    stages = vehicle.stages

    fuel_kg = [s.propellant_mass_t * 1000.0 for s in stages]
    stage_idx = 0
    fairing_attached = True
    q_limit = vehicle.max_q_pa
    r, theta, v_r, v_t = radius, 0.0, 0.0, v_rot
    t = 0.0
    pitch_rad = math.pi / 2.0
    thrust_frac = 0.0
    lifted_off = False
    mem = {}
    result = FlightResult(q_limit_pa=q_limit)

    def mass_kg():
        m = (vehicle.bus_mass_t + payload_t) * 1000.0
        if fairing_attached:
            m += vehicle.fairing_mass_t * 1000.0
        for i in range(stage_idx, len(stages)):
            m += stages[i].dry_t * 1000.0 + fuel_kg[i]
        return m

    def air(r_, v_r_, v_t_):
        rho, p_amb, a_sound, h_asl = atmosphere(body, r_ - radius, site.elevation_m, dispersion.atm)
        wind = wind_ms(body, h_asl, live_wind_shear_ms, dispersion.wind) if rho > 0.0 else 0.0
        v_air_t = v_t_ - v_rot * (r_ / radius) - wind
        return rho, p_amb, a_sound, wind, v_air_t, math.hypot(v_r_, v_air_t)

    def engine(stage, p_amb):
        """Full-throttle all-engine thrust (N) and effective Isp (s) at ambient pressure."""
        loss = clamp((p_amb / P0_PA) * (0.045 + 0.0072 * stage.eps), 0.0, 0.72)
        eta = max(0.20, 1.0 - loss)
        f_max = stage.engine_count * stage.thrust_per_engine_kn * 1000.0 * eta * dispersion.thrust
        return f_max, stage.isp_vac_s * eta

    def forces(r_, v_r_, v_t_, stage, frac, pitch):
        """Return (thrust_r, thrust_t, drag_r, drag_t, mdot) in N and kg/s."""
        rho, p_amb, a_sound, _, v_air_t, v_air = air(r_, v_r_, v_t_)
        d_r = d_t = 0.0
        if rho > 0.0 and v_air > 1e-9:
            drag = 0.5 * rho * v_air * v_air * drag_cd(v_air / a_sound, fineness, fairing_attached) * a_ref
            d_r = -drag * v_r_ / v_air
            d_t = -drag * v_air_t / v_air
        thrust = mdot = 0.0
        if frac > 0.0:
            f_max, isp_eff = engine(stage, p_amb)
            thrust = f_max * frac
            mdot = thrust / (isp_eff * G0)
        return thrust * math.sin(pitch), thrust * math.cos(pitch), d_r, d_t, mdot

    def deriv(r_, v_r_, v_t_, m_, stage, frac, pitch):
        f_r, f_t, d_r, d_t, mdot = forces(r_, v_r_, v_t_, stage, frac, pitch)
        a_r = (f_r + d_r) / m_ - mu / (r_ * r_) + v_t_ * v_t_ / r_
        a_t = (f_t + d_t) / m_ - v_r_ * v_t_ / r_
        return v_r_, v_t_ / r_ - v_rot / radius, a_r, a_t, -mdot

    def condition(stage, frac, pitch):
        rho, p_amb, a_sound, wind, v_air_t, v_air = air(r, v_r, v_t)
        fpa = math.atan2(v_r, v_air_t) if v_air > 15.0 else math.pi / 2.0
        aoa = min(math.pi, abs(pitch - fpa)) if v_air > 40.0 else 0.0
        f_r, f_t, d_r, d_t, _ = forces(r, v_r, v_t, stage, frac, pitch)
        f_max, isp_eff = engine(stage, p_amb)
        return _Condition(
            rho=rho, p_amb=p_amb, wind=wind, v_air=v_air, mach=v_air / a_sound,
            q=0.5 * rho * v_air * v_air, aoa_rad=aoa,
            heat_wm2=body.k_sg * math.sqrt(rho / 1.5) * v_air ** 3,
            g_load=math.hypot(f_r + d_r, f_t + d_t) / (mass_kg() * G0),
            f_max_n=f_max, isp_eff_s=isp_eff,
        )

    def finish(ok, outcome, detail=""):
        result.ok, result.outcome, result.detail, result.t_s = ok, outcome, detail, t
        result.apoapsis_m, result.periapsis_m, result.ecc = orbit_elements(mu, radius, r, v_r, v_t)
        result.fuel_left_t = [kg / 1000.0 for kg in fuel_kg]
        return result

    cond = condition(stages[0], 0.0, pitch_rad)
    next_trace = 0.0
    while True:
        stage = stages[stage_idx]
        alt = r - radius
        v_rel_t = v_t - v_rot * (r / radius)
        speed = math.hypot(v_r, v_t)
        telem = {
            "phase": "ascent", "body_id": body.id, "t": t, "alt_m": alt, "r_m": r,
            "body_radius_m": radius, "body_mu_m3_s2": mu, "body_g_ms2": G0, "gravity_ms2": G0,
            "local_g_ms2": mu / (r * r), "rot_vel_ms": v_rot, "escape_vel_ms": math.sqrt(2.0 * mu / radius),
            "target_alt_m": target_alt, "downrange_m": theta * radius, "pad_error_m": abs(theta * radius),
            "v_radial_ms": v_r, "v_tangential_ms": v_t, "v_rel_tangential_ms": v_rel_t,
            "v_surface_ms": math.hypot(v_r, v_rel_t), "v_air_ms": cond.v_air, "wind_shear_ms": cond.wind,
            "orbital_speed_ms": speed, "speed_ms": speed,
            "mach": cond.mach, "dyn_pressure_pa": cond.q, "max_q_limit_pa": q_limit,
            "aoa_deg": math.degrees(cond.aoa_rad), "atm_pressure_pa": cond.p_amb,
            "heat_flux_wm2": cond.heat_wm2, "convective_heat_wm2": cond.heat_wm2, "radiative_heat_wm2": 0.0,
            "ablator_remaining_t": 0.0, "g_load": cond.g_load, "mass_t": mass_kg() / 1000.0,
            "stage_idx": float(stage_idx), "stage_fuel_t": fuel_kg[stage_idx] / 1000.0,
            "engine_count": float(stage.engine_count),
            "single_engine_thrust_kn": cond.f_max_n / stage.engine_count / 1000.0,
            "min_throttle": MIN_THROTTLE, "max_thrust_kn": cond.f_max_n / 1000.0,
            "isp_eff_s": cond.isp_eff_s, "nozzle_eps": stage.eps, "fairing_attached": fairing_attached,
            # Landing, reentry and docking keys do not apply to ascent.
            "max_touchdown_speed_ms": 0.0, "chutes_deployed": False, "chute_max_mass_t": 0.0,
            "terrain_slope_deg": 0.0, "boulder_hazard": 0.0, "anchor_required_above_ms": 0.0,
            "anchor_grapple_armed": False, "rel_x_m": 0.0, "rel_y_m": 0.0, "rel_vx_ms": 0.0,
            "rel_vy_ms": 0.0, "range_m": 0.0, "closing_speed_ms": 0.0, "cone_angle_deg": 0.0,
            "mean_motion_rad_s": 0.0, "max_rcs_accel_ms2": 0.0, "rcs_fuel_t": 0.0,
        }
        try:
            cmd = step_fn(telem, mem)
            if not isinstance(cmd, dict):
                raise TypeError(f"step returned {type(cmd).__name__}, expected dict")
            throttle = float(cmd.get("throttle", 0.0))
            pitch_deg = float(cmd.get("pitch_deg", 90.0))
            active = int(cmd.get("active_engines", stage.engine_count))
            if math.isnan(throttle) or math.isnan(pitch_deg):
                raise ValueError("throttle or pitch_deg is NaN")
        except Exception as exc:  # the stand reports any runtime fault as script_error
            return finish(False, "script_error", f"{type(exc).__name__}: {exc}")

        if cmd.get("stage_sep") and stage_idx + 1 < len(stages):
            result.events.append((t, "stage_sep", f"alt {alt / 1000:.1f} km, v_r {v_r:.0f} m/s, v_t {v_t:.0f} m/s, "
                                  f"{fuel_kg[stage_idx] / 1000:.2f} t left in {stage.name}"))
            stage_idx += 1
            stage = stages[stage_idx]
            active = stage.engine_count if "active_engines" not in cmd else active
        if cmd.get("fairing_jettison") and fairing_attached:
            fairing_attached = False
            if cond.rho > 0.0:
                q_limit = min(q_limit, UNFAIRED_MAX_Q_PA)
            result.events.append((t, "fairing_jettison", f"alt {alt / 1000:.1f} km, Q {cond.q:.1f} Pa"))

        apo, peri, ecc = orbit_elements(mu, radius, r, v_r, v_t)
        if throttle < 0.01 and peri >= body.min_safe_peri_m and ecc < 0.22 and apo < 4.0 * target_alt:
            result.events.append((t, "seco", f"alt {alt / 1000:.1f} km, v_r {v_r:.1f} m/s, v_t {v_t:.1f} m/s"))
            return finish(True, "orbit")

        pitch_rad = math.radians(clamp(pitch_deg, -90.0, 90.0))
        thrust_frac = 0.0
        if throttle >= 0.01 and fuel_kg[stage_idx] > 0.0:
            thrust_frac = clamp(throttle, MIN_THROTTLE, 1.0) * clamp(active, 1, stage.engine_count) / stage.engine_count
            mdot = thrust_frac * stage.engine_count * stage.thrust_per_engine_kn * 1000.0 * dispersion.thrust / (
                stage.isp_vac_s * G0)
            thrust_frac *= min(1.0, fuel_kg[stage_idx] / (mdot * DT_S))  # burn only what is left

        if trace_every_s > 0.0 and t >= next_trace:
            next_trace += trace_every_s
            result.trace.append({
                "t": t, "alt_km": alt / 1000.0, "downrange_km": theta * radius / 1000.0, "v_r": v_r, "v_t": v_t,
                "mass_t": mass_kg() / 1000.0, "q_pa": cond.q, "pitch_deg": math.degrees(pitch_rad),
                "throttle": thrust_frac, "stage": stage_idx, "apo_km": apo / 1000.0, "peri_km": peri / 1000.0,
            })

        m = mass_kg()
        if thrust_frac > 0.0 and result.liftoff_twr == 0.0:
            result.liftoff_twr = engine(stage, cond.p_amb)[0] * thrust_frac / (m * G0)
        args = (stage, thrust_frac, pitch_rad)
        k1 = deriv(r, v_r, v_t, m, *args)
        k2 = deriv(r + 0.5 * DT_S * k1[0], v_r + 0.5 * DT_S * k1[2], v_t + 0.5 * DT_S * k1[3], m + 0.5 * DT_S * k1[4], *args)
        k3 = deriv(r + 0.5 * DT_S * k2[0], v_r + 0.5 * DT_S * k2[2], v_t + 0.5 * DT_S * k2[3], m + 0.5 * DT_S * k2[4], *args)
        k4 = deriv(r + DT_S * k3[0], v_r + DT_S * k3[2], v_t + DT_S * k3[3], m + DT_S * k3[4], *args)
        w = DT_S / 6.0
        r_new = r + w * (k1[0] + 2.0 * k2[0] + 2.0 * k3[0] + k4[0])
        theta += w * (k1[1] + 2.0 * k2[1] + 2.0 * k3[1] + k4[1])
        v_r += w * (k1[2] + 2.0 * k2[2] + 2.0 * k3[2] + k4[2])
        v_t += w * (k1[3] + 2.0 * k2[3] + 2.0 * k3[3] + k4[3])
        fuel_kg[stage_idx] = max(0.0, fuel_kg[stage_idx] + w * (k1[4] + 2.0 * k2[4] + 2.0 * k3[4] + k4[4]))
        t += DT_S
        if not lifted_off and r_new <= radius:
            r_new, theta, v_r, v_t = radius, 0.0, 0.0, v_rot  # still held by the pad
        elif not lifted_off:
            lifted_off = True
            result.events.append((t, "liftoff", f"TWR {result.liftoff_twr:.3f}"))
        r = r_new

        cond = condition(stage, thrust_frac, pitch_rad)
        if cond.q > result.max_q_pa:
            result.max_q_pa, result.max_q_t_s, result.max_q_alt_m = cond.q, t, r - radius
        result.max_g = max(result.max_g, cond.g_load)
        aoa_load = cond.q * math.sin(cond.aoa_rad) / (AOA_LOAD_FRACTION * q_limit)
        if cond.q > AOA_LOAD_MIN_Q_PA:
            result.max_aoa_load = max(result.max_aoa_load, aoa_load)
        if not fairing_attached:
            result.max_unfaired_heat_wm2 = max(result.max_unfaired_heat_wm2, cond.heat_wm2)

        if cond.q > q_limit:
            return finish(False, "rud_max_q", f"Q {cond.q:.0f} Pa over the {q_limit:.0f} Pa limit")
        if cond.q > AOA_LOAD_MIN_Q_PA and aoa_load > 1.0:
            return finish(False, "rud_aoa", f"Q*sin(aoa) at {aoa_load:.2f} of the limit, "
                          f"aoa {math.degrees(cond.aoa_rad):.1f} deg, Q {cond.q:.0f} Pa")
        if not fairing_attached and cond.heat_wm2 > UNFAIRED_HEAT_LIMIT_WM2:
            return finish(False, "rud_heating", f"unfaired heat flux {cond.heat_wm2:.0f} W/m^2")
        if cond.g_load > MAX_ASCENT_G:
            return finish(False, "rud_g_load", f"{cond.g_load:.2f} g over the {MAX_ASCENT_G:.0f} g limit")
        if lifted_off and r < radius:
            return finish(False, "impact", f"hit the surface {theta * radius / 1000:.0f} km downrange")
        if t >= t_max_s:
            return finish(False, "timeout", "no liftoff" if not lifted_off else f"no orbit after {t_max_s:.0f} s")
