"""Dispersion sweep for an ascent controller on the local RK4 surrogate.

    python sim/monte_carlo.py gnc/ascent_leo.py                    # 50 seeds, 0 t payload
    python sim/monte_carlo.py gnc/ascent_leo.py --payload 13.5 -n 50
    python sim/monte_carlo.py gnc/ascent_leo.py --quiet            # summary only

Each seed draws atm/thrust/wind dispersions (documented ranges) plus a live
synoptic wind shear in [0, --max-shear] m/s. Exit code 1 if any seed fails.
"""
import argparse
import os
import random
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ascent_sim import make_sim  # noqa: E402

Q_DOC_LIMIT = 52000.0
# telem keys proven present on the live server: S1 of the 2026-12-12 test-stand run read
# them without KeyError, or they appear in the returned telemetry samples.
SERVER_PROVEN_KEYS = ["dyn_pressure_pa", "max_q_limit_pa", "v_surface_ms", "v_radial_ms",
                      "v_rel_tangential_ms", "v_air_ms", "alt_m", "stage_fuel_t", "stage_idx",
                      "mass_t", "v_tangential_ms", "fairing_attached", "mach", "g_load",
                      "heat_flux_wm2", "downrange_m", "speed_ms"]


def run_seeds(ctrl, n, payload, max_shear, base_seed=1000, azimuth=None, drop=None, keep_only=None):
    rows = []
    for i in range(n):
        seed = base_seed + i
        shear = random.Random(seed * 7919).uniform(0.0, max_shear)
        res = make_sim(ctrl, seed=seed, payload_t=payload, live_shear=shear, azimuth=azimuth,
                       drop_keys=drop, keep_only=keep_only).run()
        res["seed"] = seed
        rows.append(res)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("controller")
    ap.add_argument("-n", type=int, default=50)
    ap.add_argument("--payload", type=float, default=0.0)
    ap.add_argument("--max-shear", type=float, default=45.0)
    ap.add_argument("--base-seed", type=int, default=1000)
    ap.add_argument("--azimuth", type=float)
    ap.add_argument("--drop", action="append", default=[], help="remove a telem key (repeatable)")
    ap.add_argument("--server-proven-telem", action="store_true",
                    help="feed only telem keys proven present on the live server")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    keep = SERVER_PROVEN_KEYS if a.server_proven_telem else None
    rows = run_seeds(a.controller, a.n, a.payload, a.max_shear, a.base_seed, a.azimuth, a.drop, keep)
    if not a.quiet:
        print(f"{'seed':>5} {'outcome':>8} {'t':>6} {'peri':>6} {'apo':>6} {'ecc':>6} "
              f"{'S2fuel':>6} {'maxQ':>6} {'Qsin':>6} {'g':>5} {'shear':>5} {'wind':>5} {'atm':>6} {'thr':>6}")
        for r in rows:
            d = r["disp"]
            print(f"{r['seed']:>5} {r['outcome']:>8} {r['t']:6.0f} {r['peri_km']:6.1f} {r['apo_km']:6.1f} "
                  f"{r['ecc']:6.4f} {r['s2_fuel_t']:6.2f} {r['peak_q']:6.0f} {r['peak_qsin']:6.0f} "
                  f"{r['peak_g']:5.2f} {d['live_shear']:5.1f} {d['wind']:5.2f} {d['atm']:6.4f} {d['thrust']:6.4f}"
                  + ("" if r["outcome"] == "success" else "  <-- " + r["diagnostic"]))
    ok = [r for r in rows if r["outcome"] == "success"]
    print(f"\n{len(ok)}/{len(rows)} success  (payload {a.payload} t, live shear 0..{a.max_shear} m/s)")
    if ok:
        def rng(key):
            v = [r[key] for r in ok]
            return f"min {min(v):.2f}  mean {statistics.mean(v):.2f}  max {max(v):.2f}"
        print("  peri km     ", rng("peri_km"))
        print("  apo km      ", rng("apo_km"))
        print("  ecc         ", rng("ecc"))
        print("  S2 fuel t   ", rng("s2_fuel_t"))
        print("  peak Q Pa   ", rng("peak_q"), f"  (limit {Q_DOC_LIMIT:.0f})")
        print("  Q*sin(aoa)  ", rng("peak_qsin"), f"  (limit {0.3 * Q_DOC_LIMIT:.0f})")
        print("  peak g      ", rng("peak_g"), "  (limit 13.0)")
        print("  SECO t s    ", rng("t"))
        print("  mem bytes   ", rng("mem_bytes"), "  (limit 65536)")
    for r in rows:
        if r["outcome"] != "success":
            print(f"  FAIL seed {r['seed']}: {r['outcome']} {r['diagnostic']}")
    sys.exit(0 if len(ok) == len(rows) else 1)


if __name__ == "__main__":
    main()
