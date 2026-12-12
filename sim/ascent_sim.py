"""Local 0.5 s polar-2D RK4 ascent surrogate (Space Race v18.4 /docs/physics §4).

White-box re-implementation of the documented ascent model so controllers can be
iterated for $0 before any metered HITL run. Everything here comes from
/docs/physics and /docs/flight-vm; anything the docs leave unspecified is listed
in ASSUMPTIONS and chosen conservatively.

Usage:
    python sim/ascent_sim.py gnc/ascent_leo.py                 # nominal run
    python sim/ascent_sim.py gnc/ascent_leo.py --seed 7 -v     # one dispersed run, trace
"""
import argparse
import json
import math
import os
import random

ASSUMPTIONS = """
- The 4.21 t of blueprint dry mass not assigned to a stage or fairing rides on the
  upper stack (worst case for orbit performance).
- Ascent max-Q limit = min(52,000 Pa doc default, fairing max_q_pa).
- 'Axial load' = |thrust + drag| / m / g0.
- Commands are held constant across one RK4 step; stage_sep / fairing_jettison are
  applied before the step's thrust is integrated.
- Vehicle holds on the pad until net upward acceleration is positive.
- Server dispersion RNG is not reproducible; seeds draw uniformly from the documented
  ranges (atm 0.985..1.015, thrust 0.990..1.010, wind -1..1) plus a live shear value.
"""

G0 = 9.80665
DT = 0.5

EARTH = {
    "id": "earth", "mu": 3.986004418e14, "R": 6371.0e3, "g0": 9.80665,
    "rho0": 1.225, "p0": 101325.0, "H": 8400.0, "atm_top": 110.0e3, "temp0": 288.0,
    "gamma_R": 401.8, "k_sg": 1.7415e-4, "parking_alt": 220.0e3,
    "jet": (11500.0, 4200.0, 26.0),
}

PROP = {  # base vac Isp
    "kerolox": 342.0, "methalox": 378.0, "hydrolox": 455.0,
}

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def load_json(rel):
    with open(os.path.join(ROOT, rel)) as f:
        return json.load(f)


def isp_vac(prop, eps):
    eps_norm = min(1.0, max(0.0, math.log(eps / 8.0) / math.log(15.0)))
    return PROP[prop] * (0.91 + 0.13 * eps_norm)


def eta_p(p_amb, eps):
    loss = min(0.72, max(0.0, (p_amb / 101325.0) * (0.045 + 0.0072 * eps)))
    return max(0.20, 1.0 - loss)


class Atmos:
    def __init__(self, body, elevation_m, atm_disp, wind_disp, live_shear):
        self.b = body
        self.elev = elevation_m
        self.atm_disp = atm_disp
        self.wind_disp = wind_disp
        self.live_shear = live_shear

    def h_asl(self, alt):
        return max(0.0, alt) + max(0.0, self.elev)

    def props(self, alt):
        """Return (rho, p_amb, a_sound, v_wind, h_asl)."""
        b = self.b
        h = self.h_asl(alt)
        if h < b["atm_top"]:
            h_eff = (1.04 if h < 12000.0 else 0.90) * b["H"]
            tau = min(1.0, max(0.0, (b["atm_top"] - h) / 6000.0))
            ex = math.exp(-h / h_eff) * tau * self.atm_disp
            rho = b["rho0"] * ex
            p = b["p0"] * ex
        else:
            rho = 0.0
            p = 0.0
        temp = max(190.0, b["temp0"] - 0.0055 * min(h, 12000.0))
        a_snd = max(180.0, math.sqrt(b["gamma_R"] * temp))
        peak, width, amp = b["jet"]
        z = (h - peak) / width
        if self.live_shear != 0.0:
            sign = -1.0 if self.wind_disp < -0.15 else 1.0
            fade = min(1.0, max(0.0, (b["atm_top"] - h) / 35000.0))
            vw = (sign * self.live_shear * (0.32 + 0.68 * math.exp(-0.5 * z * z))
                  * fade * (1.0 + 0.10 * self.wind_disp))
        else:
            vw = self.wind_disp * amp * math.exp(-0.5 * z * z)
        return rho, p, a_snd, vw, h


def cd_ascent(mach, fineness, faired):
    cd_base = min(0.34, max(0.14, 0.34 / math.sqrt(fineness)))
    cd_trans = 0.28 * math.exp(-((mach - 1.05) / 0.32) ** 2)
    cd_sup = 0.13 / math.sqrt(max(0.3, mach * mach - 0.85)) if mach > 1.25 else 0.0
    return (cd_base + cd_trans + cd_sup) * (1.0 if faired else 2.75)


class Vehicle:
    def __init__(self, bp, payload_t, thrust_disp):
        self.stages = bp["stages"]
        f = bp["fairing"]
        self.fairing_mass = f["mass_t"]
        self.fairing_qlim = f.get("max_q_pa", 52000.0)
        stage_dry = sum(s["dry_mass_t"] for s in self.stages)
        self.extra_upper = bp["dry_mass_t"] - stage_dry - self.fairing_mass
        self.payload = payload_t
        self.thrust_disp = thrust_disp
        d = max(1.0, f["diameter_m"])
        self.a_ref = math.pi * (d / 2.0) ** 2
        self.fineness = min(12.0, max(1.5, f["length_m"] / f["diameter_m"]))
        self.idx = 0
        self.fuel = [s["propellant_mass_t"] for s in self.stages]
        self.fairing = True

    @property
    def stage(self):
        return self.stages[self.idx]

    def mass_t(self, fuel_now=None):
        m = self.extra_upper + self.payload + (self.fairing_mass if self.fairing else 0.0)
        for i in range(self.idx, len(self.stages)):
            m += self.stages[i]["dry_mass_t"]
            m += fuel_now if (i == self.idx and fuel_now is not None) else self.fuel[i]
        return m


class Sim:
    def __init__(self, controller, bp, site, azimuth_deg, payload_t=0.0, seed=None,
                 live_shear=0.0, target_alt_m=400e3, max_t=1800.0, drop_keys=None, keep_only=None):
        self.drop_keys = set(drop_keys or ())
        self.keep_only = set(keep_only) if keep_only else None
        rng = random.Random(seed)
        if seed is None:
            atm_disp, thrust_disp, wind_disp = 1.0, 1.0, 0.0
        else:
            atm_disp = rng.uniform(0.985, 1.015)
            thrust_disp = rng.uniform(0.990, 1.010)
            wind_disp = rng.uniform(-1.0, 1.0)
        self.disp = {"atm": atm_disp, "thrust": thrust_disp, "wind": wind_disp,
                     "live_shear": live_shear}
        self.b = EARTH
        self.atm = Atmos(EARTH, site["elevation_m"], atm_disp, wind_disp, live_shear)
        self.veh = Vehicle(bp, payload_t, thrust_disp)
        self.ctrl = controller
        lat = math.radians(site["lat_deg"])
        self.v_rot = 465.1 * math.cos(lat) * math.sin(math.radians(azimuth_deg))
        self.target_alt = max(target_alt_m, EARTH["atm_top"] + 35e3)
        self.min_safe_peri = EARTH["atm_top"] + 35e3
        self.max_t = max_t
        self.qlim_faired = min(52000.0, self.veh.fairing_qlim)
        self.jettisoned_in_atm = False

    # ---- dynamics -------------------------------------------------------
    def thrust_n(self, p_amb, throttle, active):
        st = self.veh.stage
        if throttle <= 0.0 or self.veh.fuel[self.veh.idx] <= 0.0:
            return 0.0, 0.0
        n = st["engine_count"]
        ivac = isp_vac(st["propellant"], st["nozzle_expansion_ratio"])
        eta = eta_p(p_amb, st["nozzle_expansion_ratio"])
        fmax = n * st["thrust_per_engine_kn"] * 1e3 * eta * self.veh.thrust_disp
        f = fmax * min(1.0, max(0.32, throttle)) * (active / n)
        mdot = f / (ivac * eta * G0)
        return f, mdot

    def aero(self, r, vr, vt):
        alt = r - self.b["R"]
        rho, p, a_snd, vw, h = self.atm.props(alt)
        v_air_t = vt - self.v_rot * (r / self.b["R"]) - vw
        v_air = math.hypot(vr, v_air_t)
        mach = v_air / a_snd
        q = 0.5 * rho * v_air * v_air
        cd = cd_ascent(mach, self.veh.fineness, self.veh.fairing)
        drag = q * cd * self.veh.a_ref
        return dict(rho=rho, p=p, vw=vw, h=h, v_air_t=v_air_t, v_air=v_air,
                    mach=mach, q=q, drag=drag)

    def deriv(self, s, cmd):
        r, th, vr, vt, m = s
        a = self.aero(r, vr, vt)
        f, mdot = self.thrust_n(a["p"], cmd["throttle"], cmd["active"])
        pr = math.radians(cmd["pitch"])
        fr, ft = f * math.sin(pr), f * math.cos(pr)
        if a["v_air"] > 1e-6:
            dr = -a["drag"] * vr / a["v_air"]
            dt_ = -a["drag"] * a["v_air_t"] / a["v_air"]
        else:
            dr = dt_ = 0.0
        mkg = m * 1e3
        mu = self.b["mu"]
        return (vr,
                vt / r - self.v_rot / self.b["R"],
                (fr + dr) / mkg - mu / r ** 2 + vt * vt / r,
                (ft + dt_) / mkg - vr * vt / r,
                -mdot / 1e3)

    def rk4(self, s, cmd):
        def add(a, k, h):
            return tuple(x + h * y for x, y in zip(a, k, strict=True))
        k1 = self.deriv(s, cmd)
        k2 = self.deriv(add(s, k1, DT / 2), cmd)
        k3 = self.deriv(add(s, k2, DT / 2), cmd)
        k4 = self.deriv(add(s, k3, DT), cmd)
        return tuple(x + DT / 6 * (a + 2 * b + 2 * c + d)
                     for x, a, b, c, d in zip(s, k1, k2, k3, k4, strict=True))

    # ---- orbit ----------------------------------------------------------
    def elements(self, r, vr, vt):
        mu, R = self.b["mu"], self.b["R"]
        en = 0.5 * (vr * vr + vt * vt) - mu / r
        h = r * vt
        e = math.sqrt(max(0.0, 1 + 2 * en * h * h / mu ** 2))
        if en >= 0:
            return float("inf"), -R, e
        a = -mu / (2 * en)
        return a * (1 + e) - R, a * (1 - e) - R, e

    # ---- telemetry ------------------------------------------------------
    def telem(self, t, s, last_cmd):
        tel = self._telem(t, s, last_cmd)
        if self.keep_only is not None:
            tel = {k: v for k, v in tel.items() if k in self.keep_only}
        for k in self.drop_keys:
            tel.pop(k, None)
        return tel

    def _telem(self, t, s, last_cmd):
        r, th, vr, vt, m = s
        R = self.b["R"]
        a = self.aero(r, vr, vt)
        st = self.veh.stage
        n = st["engine_count"]
        eps = st["nozzle_expansion_ratio"]
        eta = eta_p(a["p"], eps)
        fmax_kn = n * st["thrust_per_engine_kn"] * eta * self.veh.thrust_disp
        fpa = math.atan2(vr, a["v_air_t"]) if a["v_air"] > 15.0 else math.pi / 2
        aoa = min(math.pi, abs(math.radians(last_cmd["pitch"]) - fpa)) if a["v_air"] > 40 else 0.0
        v_rel_t = vt - self.v_rot * (r / R)
        return {
            "phase": "ascent", "body_id": "earth", "t": t,
            "alt_m": r - R, "r_m": r, "body_radius_m": R,
            "body_mu_m3_s2": self.b["mu"], "body_g_ms2": self.b["g0"],
            "gravity_ms2": self.b["g0"], "local_g_ms2": self.b["mu"] / r ** 2,
            "rot_vel_ms": self.v_rot, "escape_vel_ms": math.sqrt(2 * self.b["mu"] / R),
            "target_alt_m": self.target_alt, "downrange_m": th * R,
            "pad_error_m": abs(th * R),
            "v_radial_ms": vr, "v_tangential_ms": vt, "v_rel_tangential_ms": v_rel_t,
            "v_surface_ms": math.hypot(vr, v_rel_t), "v_air_ms": a["v_air"],
            "wind_shear_ms": a["vw"], "orbital_speed_ms": math.hypot(vr, vt),
            "speed_ms": math.hypot(vr, vt), "mach": a["mach"],
            "dyn_pressure_pa": a["q"], "max_q_limit_pa": self.q_limit(a["h"]),
            "aoa_deg": math.degrees(aoa), "atm_pressure_pa": a["p"],
            "heat_flux_wm2": 0.0 if self.veh.fairing else
            self.b["k_sg"] * math.sqrt(a["rho"] / 1.5) * a["v_air"] ** 3,
            "g_load": self.last_g, "mass_t": m, "stage_idx": float(self.veh.idx),
            "stage_fuel_t": self.veh.fuel[self.veh.idx], "engine_count": float(n),
            "single_engine_thrust_kn": fmax_kn / n, "min_throttle": 0.32,
            "max_thrust_kn": fmax_kn,
            "isp_eff_s": isp_vac(st["propellant"], eps) * eta,
            "nozzle_eps": eps, "fairing_attached": self.veh.fairing,
        }

    def q_limit(self, h_asl):
        if not self.veh.fairing and self.jettisoned_in_atm and h_asl < self.b["atm_top"]:
            return 14000.0
        return self.qlim_faired

    # ---- main loop ------------------------------------------------------
    def run(self, verbose=False, trace_every=20.0):
        R = self.b["R"]
        s = (R, 0.0, 0.0, self.v_rot, self.veh.mass_t())
        mem = {}
        t = 0.0
        last_cmd = {"pitch": 90.0, "throttle": 0.0, "active": 1}
        self.last_g = 0.0
        lifted = False
        peak = {"q": 0.0, "qsin": 0.0, "g": 0.0, "heat": 0.0, "mach": 0.0}
        events = []
        trace = []
        steps = 0
        while t <= self.max_t:
            tel = self.telem(t, s, last_cmd)
            out = self.ctrl(tel, mem)
            steps += 1
            if not isinstance(out, dict):
                return self._result("fail", "controller returned non-dict", t, s, peak, events, mem, trace, steps)
            thr = float(out.get("throttle", 0.0))
            if not (thr == 0.0 or 0.32 <= thr <= 1.0):
                return self._result("fail", f"invalid throttle {thr}", t, s, peak, events, mem, trace, steps)
            pitch = float(out.get("pitch_deg", 90.0))
            if not -90.0 <= pitch <= 90.0:
                return self._result("fail", f"invalid pitch {pitch}", t, s, peak, events, mem, trace, steps)
            n = self.veh.stage["engine_count"]
            active = int(out.get("active_engines", n))
            if not 1 <= active <= n:
                return self._result("fail", f"invalid active_engines {active}", t, s, peak, events, mem, trace, steps)

            # SECO check (success criteria evaluated on commanded cutoff)
            r, th, vr, vt, m = s
            apo, peri, e = self.elements(r, vr, vt)
            if thr < 0.01 and peri >= self.min_safe_peri and e < 0.22 and apo < 4 * self.target_alt:
                events.append(f"T+{t:.1f}s SECO {peri/1e3:.1f} x {apo/1e3:.1f} km")
                return self._result("success", "orbit achieved", t, s, peak, events, mem, trace, steps)

            # discrete events
            if out.get("stage_sep") and self.veh.idx < len(self.veh.stages) - 1:
                events.append(f"T+{t:.1f}s stage_sep alt {tel['alt_m']/1e3:.1f} km "
                              f"S1 fuel left {self.veh.fuel[self.veh.idx]:.2f} t")
                self.veh.idx += 1
                s = (r, th, vr, vt, self.veh.mass_t())
                n = self.veh.stage["engine_count"]
                active = min(active, n) if "active_engines" in out else n
            if out.get("fairing_jettison") and self.veh.fairing:
                h_asl = self.atm.h_asl(r - R)
                self.veh.fairing = False
                self.jettisoned_in_atm = h_asl < self.b["atm_top"]
                events.append(f"T+{t:.1f}s fairing jettison h_asl {h_asl/1e3:.1f} km")
                s = (r, th, vr, vt, self.veh.mass_t())

            cmd = {"throttle": thr, "pitch": pitch, "active": active}
            last_cmd = cmd
            fuel = self.veh.fuel[self.veh.idx]
            # cap burn so we never integrate negative propellant
            ns = self.rk4(s, cmd)
            used = s[4] - ns[4]
            if used > fuel:
                frac = fuel / used if used > 0 else 0.0
                ns = tuple(a + frac * (b - a) for a, b in zip(s, ns, strict=True))
                used = fuel
            self.veh.fuel[self.veh.idx] = max(0.0, fuel - used)

            # loads from mid-step state
            a = self.aero(ns[0], ns[2], ns[3])
            f, _ = self.thrust_n(a["p"], thr, active) if fuel > 0 else (0.0, 0.0)
            self.last_g = (f + a["drag"]) / (ns[4] * 1e3) / G0
            fpa = math.atan2(ns[2], a["v_air_t"]) if a["v_air"] > 15.0 else math.pi / 2
            aoa = min(math.pi, abs(math.radians(pitch) - fpa)) if a["v_air"] > 40 else 0.0
            qsin = a["q"] * math.sin(aoa)
            heat = 0.0 if self.veh.fairing else self.b["k_sg"] * math.sqrt(a["rho"] / 1.5) * a["v_air"] ** 3
            peak["q"] = max(peak["q"], a["q"])
            peak["qsin"] = max(peak["qsin"], qsin)
            peak["g"] = max(peak["g"], self.last_g)
            peak["heat"] = max(peak["heat"], heat)
            peak["mach"] = max(peak["mach"], a["mach"])

            # pad hold
            if not lifted:
                if ns[2] <= 0.0 and ns[0] <= R:
                    ns = (R, 0.0, 0.0, self.v_rot, ns[4])
                else:
                    lifted = True
                    events.append(f"T+{t:.1f}s liftoff")
            s = ns
            t += DT

            qlim = self.q_limit(a["h"])
            if a["q"] > qlim:
                return self._result("rud", f"max-Q {a['q']:.0f} > {qlim:.0f} Pa", t, s, peak, events, mem, trace, steps)
            if a["q"] > 5000.0 and qsin > 0.30 * qlim:
                return self._result("rud", f"Q*sin(aoa) {qsin:.0f} > {0.3*qlim:.0f} Pa",
                                    t, s, peak, events, mem, trace, steps)
            if heat > 280000.0:
                return self._result("rud", f"unfaired heating {heat:.0f} W/m2", t, s, peak, events, mem, trace, steps)
            if self.last_g > 13.0:
                return self._result("rud", f"axial load {self.last_g:.2f} g", t, s, peak, events, mem, trace, steps)
            if lifted and s[0] < R:
                return self._result("crash", "impacted surface", t, s, peak, events, mem, trace, steps)

            if verbose and (t % trace_every) < DT / 2:
                apo, peri, e = self.elements(s[0], s[2], s[3])
                trace.append((t, (s[0] - R) / 1e3, s[2], s[3], s[4], pitch, thr, a["q"],
                              apo / 1e3, peri / 1e3, self.veh.idx))
        return self._result("timeout", "no SECO within time limit", t, s, peak, events, mem, trace, steps)

    def _result(self, outcome, diag, t, s, peak, events, mem, trace, steps):
        r, th, vr, vt, m = s
        apo, peri, e = self.elements(r, vr, vt)
        return {
            "outcome": outcome, "diagnostic": diag, "t": t, "steps": steps,
            "apo_km": apo / 1e3, "peri_km": peri / 1e3, "ecc": e,
            "s2_fuel_t": self.veh.fuel[-1], "stage_idx": self.veh.idx,
            "mass_t": m, "peak_q": peak["q"], "peak_qsin": peak["qsin"],
            "peak_g": peak["g"], "peak_heat": peak["heat"], "peak_mach": peak["mach"],
            "events": events, "disp": self.disp, "trace": trace,
            "mem_bytes": len(json.dumps(mem)),
        }


VM_BUILTINS = {
    "fabs": math.fabs, "sqrt": math.sqrt, "sin": math.sin, "cos": math.cos,
    "tan": math.tan, "asin": math.asin, "acos": math.acos, "atan": math.atan,
    "atan2": math.atan2, "hypot": math.hypot, "exp": math.exp, "log": math.log,
    "log10": math.log10, "pow": math.pow, "floor": math.floor, "ceil": math.ceil,
    "radians": math.radians, "degrees": math.degrees, "isnan": math.isnan,
    "isinf": math.isinf, "clamp": lambda x, lo, hi: min(hi, max(lo, x)),
}


def load_controller(path):
    """Exec a VM-subset source with the VM's bare builtins injected."""
    with open(path) as f:
        src = f.read()
    ns = dict(VM_BUILTINS)
    ns["math"] = math
    exec(compile(src, path, "exec"), ns)
    return ns["step"]


def make_sim(ctrl_path, seed=None, payload_t=0.0, live_shear=0.0, azimuth=None, site_id=None,
             drop_keys=None, keep_only=None):
    cfg = load_json("sim/mission_cornwall_leo_return.json")
    bp = load_json(cfg["blueprint_file"])
    site = cfg["spaceport"] if site_id is None else load_json(site_id)
    az = cfg["launch_azimuth_deg"] if azimuth is None else azimuth
    return Sim(load_controller(ctrl_path), bp, site, az, payload_t=payload_t, seed=seed,
               live_shear=live_shear, target_alt_m=cfg["target_alt_m"],
               drop_keys=drop_keys, keep_only=keep_only)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("controller")
    ap.add_argument("--seed", type=int)
    ap.add_argument("--payload", type=float, default=0.0)
    ap.add_argument("--shear", type=float, default=0.0)
    ap.add_argument("--azimuth", type=float)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    res = make_sim(a.controller, a.seed, a.payload, a.shear, a.azimuth).run(verbose=a.verbose)
    if a.verbose:
        print(f"{'t':>6} {'alt':>7} {'vr':>7} {'vt':>7} {'m':>7} {'pitch':>6} {'thr':>5} "
              f"{'Q':>7} {'apo':>8} {'peri':>8} st")
        for row in res["trace"]:
            print("{:6.0f} {:7.1f} {:7.0f} {:7.0f} {:7.1f} {:6.1f} {:5.2f} {:7.0f} {:8.1f} {:8.1f} {}".format(*row))
        for ev in res["events"]:
            print(" ", ev)
    res.pop("trace")
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
