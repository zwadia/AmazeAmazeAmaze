#!/usr/bin/env python3
"""Fly an ascent controller on the local 0.5 s RK4 twin of the Starter Lifter Mk-I.

  python3 tools/sim_ascent.py flight_sw/ascent_v1.py              # nominal run
  python3 tools/sim_ascent.py flight_sw/ascent_v1.py --trace 30   # plus a table every 30 s
  python3 tools/sim_ascent.py flight_sw/ascent_v1.py --seeds 50   # dispersion sweep

Costs nothing: it never talks to the match server.
"""
import argparse
import dataclasses
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sim.ascent import (  # noqa: E402
    CORNWALL, EARTH, MAX_ASCENT_G, STARTER_LIFTER_MK1, Dispersion, sample_case, simulate_ascent,
)
from sim.vm import VmCompileError, load_controller  # noqa: E402


def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("controller", help="path to a script defining step(telem, mem)")
    p.add_argument("--seeds", type=int, default=0, help="run a dispersion sweep over this many seeds")
    p.add_argument("--payload", type=float, nargs="+", metavar="T",
                   help="payload mass(es) in tonnes (default 0; sweep default 0 and 13.5)")
    p.add_argument("--azimuth", type=float, default=90.0, help="launch azimuth in degrees (default 90)")
    p.add_argument("--wind", type=float, help="live wind shear in m/s (default 0; sweep default random 0-30)")
    p.add_argument("--max-q", type=float, default=STARTER_LIFTER_MK1.max_q_pa,
                   help="structural max-Q limit in Pa (default 52000, the docs default)")
    p.add_argument("--target-alt-km", type=float, default=EARTH.parking_alt_m / 1000.0,
                   help="target parking orbit altitude in km (default 220)")
    p.add_argument("--fairing-mass", type=float, default=0.0, help="fairing mass in tonnes (default 0)")
    p.add_argument("--bus-mass", type=float, default=0.0, help="frame and bus mass in tonnes (default 0)")
    p.add_argument("--trace", type=float, default=0.0, metavar="SECONDS", help="print a state table at this interval")
    return p.parse_args(argv)


def print_flight(res, vehicle):
    timeline = list(res.events)
    if res.max_q_pa > 0.0:
        timeline.append((res.max_q_t_s, "max-Q", f"{res.max_q_pa:,.0f} Pa at {res.max_q_alt_m / 1000:.1f} km "
                         f"({100 * res.max_q_pa / res.q_limit_pa:.0f}% of the limit)"))
    for t, name, detail in sorted(timeline):
        print(f"  T+{t:6.1f} s  {name:<17} {detail}")
    if res.trace:
        print("       t   alt_km  downrange_km     v_r     v_t  mass_t     Q_Pa  pitch  thrust  stage    apo_km    peri_km")
        for row in res.trace:
            print("  {t:6.1f}  {alt_km:7.2f}  {downrange_km:12.1f}  {v_r:6.0f}  {v_t:6.0f}  {mass_t:6.1f}  {q_pa:7.0f}"
                  "  {pitch_deg:5.1f}  {throttle:6.2f}  {stage:5d}  {apo_km:8.1f}  {peri_km:9.1f}".format(**row))
    if res.ok:
        print(f"RESULT: ORBIT at T+{res.t_s:.1f} s, {res.apoapsis_m / 1000:.1f} x {res.periapsis_m / 1000:.1f} km, "
              f"eccentricity {res.ecc:.4f}")
    else:
        print(f"RESULT: FAILED ({res.outcome}) at T+{res.t_s:.1f} s: {res.detail}")
    fuel = ", ".join(f"{s.name} {left:.2f} t" for s, left in zip(vehicle.stages, res.fuel_left_t))
    print(f"  peak load {res.max_g:.2f} g (limit {MAX_ASCENT_G:.0f} g), "
          f"peak Q*sin(aoa) {100 * res.max_aoa_load:.0f}% of its limit, fuel left: {fuel}")


def run_sweep(step, args, vehicle, payloads, common):
    target_alt = max(args.target_alt_km * 1000.0, EARTH.atm_top_m + 35_000.0)
    flights = []
    for seed in range(1, args.seeds + 1):
        dispersion, wind = sample_case(seed)
        if args.wind is not None:
            wind = args.wind
        for payload in payloads:
            res = simulate_ascent(step, payload_t=payload, live_wind_shear_ms=wind, dispersion=dispersion, **common)
            flights.append((seed, payload, wind, res))
            if not res.ok:
                print(f"  FAIL seed {seed}, payload {payload:g} t, wind {wind:.1f} m/s: {res.outcome}: {res.detail}")
    passed = [f for f in flights if f[3].ok]
    wind_note = f"{args.wind:g} m/s" if args.wind is not None else "random 0-30 m/s"
    print(f"Dispersion sweep: {args.seeds} seeds x payloads {payloads} t, live wind {wind_note}")
    print(f"{'PASS' if len(passed) == len(flights) else 'FAIL'}: {len(passed)}/{len(flights)} flights reached orbit")

    def worst(key, pick=max, pool=flights):
        seed, payload, _, res = pick(pool, key=lambda f: key(f[3]))
        return key(res), f"(seed {seed}, payload {payload:g} t)"

    print("Worst case against each limit:")
    v, who = worst(lambda r: r.max_q_pa)
    print(f"  max-Q              {v:>9,.0f} Pa   {100 * v / vehicle.max_q_pa:.0f}% of the {vehicle.max_q_pa:,.0f} Pa limit  {who}")
    v, who = worst(lambda r: r.max_aoa_load)
    print(f"  Q*sin(aoa)         {100 * v:>9.0f} %    of its limit  {who}")
    v, who = worst(lambda r: r.max_g)
    print(f"  axial load         {v:>9.2f} g    limit {MAX_ASCENT_G:.0f} g  {who}")
    if passed:
        v, who = worst(lambda r: r.periapsis_m, min, passed)
        print(f"  lowest periapsis   {v / 1000:>9.1f} km   minimum {EARTH.min_safe_peri_m / 1000:.0f} km  {who}")
        v, who = worst(lambda r: r.ecc, max, passed)
        print(f"  eccentricity       {v:>9.4f}      limit 0.22  {who}")
        v, who = worst(lambda r: r.apoapsis_m, max, passed)
        print(f"  highest apoapsis   {v / 1000:>9.1f} km   limit {4 * target_alt / 1000:.0f} km  {who}")
        v, who = worst(lambda r: r.fuel_left_t[-1], min, passed)
        print(f"  Stage 2 fuel left  {v:>9.2f} t    lowest  {who}")
    return 0 if len(passed) == len(flights) else 1


def main(argv):
    args = parse_args(argv)
    if not CORNWALL.min_azimuth_deg <= args.azimuth <= CORNWALL.max_azimuth_deg:
        print(f"azimuth {args.azimuth:g} is outside the {CORNWALL.id} corridor "
              f"[{CORNWALL.min_azimuth_deg:g}, {CORNWALL.max_azimuth_deg:g}]")
        return 2
    try:
        step = load_controller(args.controller)
    except VmCompileError as exc:
        print(f"VM LINT ERROR: {exc}")
        return 2
    vehicle = dataclasses.replace(STARTER_LIFTER_MK1, max_q_pa=args.max_q,
                                  fairing_mass_t=args.fairing_mass, bus_mass_t=args.bus_mass)
    common = {"vehicle": vehicle, "azimuth_deg": args.azimuth, "target_alt_m": args.target_alt_km * 1000.0}
    if args.seeds > 0:
        return run_sweep(step, args, vehicle, args.payload or [0.0, 13.5], common)

    status = 0
    for payload in args.payload or [0.0]:
        wind = args.wind or 0.0
        print(f"{vehicle.name}: payload {payload:g} t, azimuth {args.azimuth:g} deg from {CORNWALL.id}, "
              f"live wind {wind:g} m/s, max-Q limit {vehicle.max_q_pa:,.0f} Pa, target {args.target_alt_km:g} km")
        res = simulate_ascent(step, payload_t=payload, live_wind_shear_ms=wind, dispersion=Dispersion(),
                              trace_every_s=args.trace, **common)
        print_flight(res, vehicle)
        status = status or (0 if res.ok else 1)
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
