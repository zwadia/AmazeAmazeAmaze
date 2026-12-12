"""Scenario check for a step_site program (fresh mem every call; bytecode-op proxy).

    python tools/site_check.py gnc/site_lifter_fdir.py
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sim"))
from ascent_sim import VM_BUILTINS  # noqa: E402

# Live state at tick ~3509 (spacerace.db): all three faults, battery empty, brownout.
NOW = {"anomaly_code": "coolant_loop", "loop_a_kpa": 40.0, "loop_b_kpa": 210.0, "edac_seu_count": 11,
       "sel_latched": False, "solar_gen_kw": 4.48, "nuclear_gen_kw": 0.0, "base_draw_kw": 4.0,
       "battery_kwh": 0.0, "battery_cap_kwh": 60.0, "last_power_ratio": 0.24, "cryocooler_kw_cmd": 0.0,
       "lox_ullage_kpa": 300.0, "lh2_ullage_kpa": 315.0, "lch4_ullage_kpa": 0.0, "bus_temp_k": 325.0,
       "heat_reject_kw": 15.0, "heat_gen_kw": 4.0, "collision_risk_pct": 3.0}
SUN = {"solar_gen_kw": 12.0, "last_power_ratio": 1.0, "battery_kwh": 60.0}
# (name, overrides, checks on output)
CASES = [
    ("NOW: 3 faults, brownout", {}, {"coolant_loop": 2, "cryocooler_kw": 0.0, "heater_kw": 0.0, "edac_scrub": True}),
    ("surplus + overpressure", {**SUN, "cryocooler_kw_cmd": 2.0}, {"cryocooler_kw": 4.0}),
    ("surplus, bus hot 352 K", {**SUN, "bus_temp_k": 352.0, "cryocooler_kw_cmd": 4.0}, {"cryocooler_kw": 0.0}),
    ("pressure normal: back off", {**SUN, "lox_ullage_kpa": 200.0, "lh2_ullage_kpa": 210.0,
                                   "cryocooler_kw_cmd": 4.0, "anomaly_code": ""}, {"cryocooler_kw": 2.0}),
    ("SEL latched", {"sel_latched": True}, {"avionics_power_cycle": True}),
    ("Loop-B dead, Loop-A ok", {"loop_b_kpa": 20.0, "loop_a_kpa": 190.0, "anomaly_code": ""}, {"coolant_loop": 1}),
    ("cold bus 230 K + surplus", {"bus_temp_k": 230.0, "solar_gen_kw": 8.0, "last_power_ratio": 1.0,
                                  "lh2_ullage_kpa": 100.0, "lox_ullage_kpa": 100.0, "anomaly_code": ""},
     {"heater_kw": 3.7, "cryocooler_kw": 0.0}),
    ("collision risk 35%", {"collision_risk_pct": 35.0}, {"evade_conjunction": True}),
    ("EMPTY telem", None, {"coolant_loop": 2}),
]


def main():
    path = sys.argv[1]
    ns = dict(VM_BUILTINS)
    ns["math"] = math
    exec(compile(open(path).read(), "site", "exec"), ns)
    fn = ns["step_site"]
    worst, fails = 0, 0
    for name, over, want in CASES:
        telem = {} if over is None else {**NOW, **over}
        n = [0]

        def tr(fr, ev, a, n=n):
            if fr.f_code.co_filename == "site":
                fr.f_trace_opcodes = True
                if ev == "opcode":
                    n[0] += 1
                return tr
        sys.settrace(tr)
        out = fn(telem, {})
        sys.settrace(None)
        worst = max(worst, n[0])
        bad = {k: (out.get(k), v) for k, v in want.items()
               if not (abs(out.get(k, -1) - v) < 0.01 if isinstance(v, float) else out.get(k) == v)}
        fails += bool(bad)
        print(f"{'FAIL' if bad else 'ok  '} {name:28s} {json.dumps(out)}" + (f"  mismatch {bad}" if bad else ""))
    print(f"max bytecode ops/tick {worst} / 2400; mem unused (fresh dict each call)")
    print("PASS" if not fails else f"FAIL ({fails})")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
