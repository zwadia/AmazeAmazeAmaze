"""Tests for the local RK4 ascent twin, the VM linter and the ascent_v1 controller.

Run from the repo root: python3 -m unittest
"""
import dataclasses
import itertools
import math
import tempfile
import unittest
from pathlib import Path

from sim.ascent import (
    EARTH, STARTER_LIFTER_MK1, Dispersion, atmosphere, drag_cd, orbit_elements, sample_case,
    simulate_ascent, wind_ms,
)
from sim.vm import MAX_SOURCE_BYTES, VmCompileError, lint_source, load_controller

ROOT = Path(__file__).resolve().parents[1]
ASCENT_V1 = ROOT / "flight_sw" / "ascent_v1.py"
MU, RADIUS = EARTH.mu, EARTH.radius_m


class PhysicsHelpers(unittest.TestCase):
    def test_atmosphere_sea_level_and_top(self):
        rho, p_amb, a_sound, h_asl = atmosphere(EARTH, 0.0)
        self.assertAlmostEqual(rho, 1.225)
        self.assertAlmostEqual(p_amb, 101_325.0)
        self.assertAlmostEqual(a_sound, math.sqrt(401.8 * 288.0))
        self.assertEqual(atmosphere(EARTH, 110_000.0)[:2], (0.0, 0.0))

    def test_atmosphere_scale_height_switch_and_fade(self):
        self.assertAlmostEqual(atmosphere(EARTH, 11_999.999)[0], 1.225 * math.exp(-12_000 / (1.04 * 8400)), places=6)
        self.assertAlmostEqual(atmosphere(EARTH, 12_000.0)[0], 1.225 * math.exp(-12_000 / (0.90 * 8400)), places=9)
        # 3 km below the 110 km top the fade factor tau is 0.5
        self.assertAlmostEqual(atmosphere(EARTH, 107_000.0)[0], 1.225 * math.exp(-107_000 / 7560) * 0.5, places=15)

    def test_atmosphere_elevation_shift_and_dispersion(self):
        self.assertEqual(atmosphere(EARTH, 0.0, elevation_m=119.0), atmosphere(EARTH, 119.0))
        self.assertAlmostEqual(atmosphere(EARTH, 5000.0, atm_disp=1.015)[0], 1.015 * atmosphere(EARTH, 5000.0)[0])

    def test_wind_profiles(self):
        self.assertAlmostEqual(wind_ms(EARTH, 11_500.0, 20.0, 0.5), 20.0 * 1.05)  # jet-stream peak, live wind
        self.assertAlmostEqual(wind_ms(EARTH, 11_500.0, 20.0, -1.0), -20.0 * 0.90)  # sign flips below -0.15
        self.assertAlmostEqual(wind_ms(EARTH, 11_500.0, 0.0, 1.0), 26.0)  # no live wind: seeded jet stream only
        self.assertEqual(wind_ms(EARTH, 11_500.0, 0.0, 0.0), 0.0)

    def test_stage_dry_mass_floor(self):
        s1, s2 = STARTER_LIFTER_MK1.stages
        # 410*0.048 tanks + 8010/1150 engines + 0.004*(16-8) nozzle + 4.5 recovery kit + 0.45
        self.assertAlmostEqual(s1.dry_t, 19.68 + 8010 / 1150 + 0.032 + 4.5 + 0.45)
        # 110*0.075 tanks + 1160/1150 engines + 0.004*(78-8) nozzle + 0.45, not reusable
        self.assertAlmostEqual(s2.dry_t, 8.25 + 1160 / 1150 + 0.28 + 0.45)
        self.assertEqual(dataclasses.replace(s2, dry_mass_t=15.0).dry_t, 15.0)

    def test_nozzle_vacuum_isp(self):
        s1, s2 = STARTER_LIFTER_MK1.stages
        self.assertAlmostEqual(s1.isp_vac_s, 378.0 * (0.91 + 0.13 * math.log(2.0) / math.log(15.0)))
        self.assertAlmostEqual(s2.isp_vac_s, 455.0 * (0.91 + 0.13 * math.log(78 / 8) / math.log(15.0)))

    def test_drag_coefficient(self):
        base = 0.34 / math.sqrt(12.5 / 4.8)
        self.assertAlmostEqual(drag_cd(1.05, 12.5 / 4.8, True), base + 0.28)  # transonic peak
        supersonic = base + 0.28 * math.exp(-((2.0 - 1.05) / 0.32) ** 2) + 0.13 / math.sqrt(4.0 - 0.85)
        self.assertAlmostEqual(drag_cd(2.0, 12.5 / 4.8, True), supersonic)
        self.assertAlmostEqual(drag_cd(2.0, 12.5 / 4.8, False), 2.75 * supersonic)

    def test_orbit_elements(self):
        r = RADIUS + 300_000.0
        v_circ = math.sqrt(MU / r)
        apo, peri, ecc = orbit_elements(MU, RADIUS, r, 0.0, v_circ)
        self.assertAlmostEqual(apo, 300_000.0, delta=1e-3)
        self.assertAlmostEqual(peri, 300_000.0, delta=1e-3)
        self.assertAlmostEqual(ecc, 0.0, places=7)
        # 5% over circular speed at periapsis: apoapsis from the vis-viva semi-major axis
        v = 1.05 * v_circ
        sma = 1.0 / (2.0 / r - v * v / MU)
        apo, peri, ecc = orbit_elements(MU, RADIUS, r, 0.0, v)
        self.assertAlmostEqual(apo, 2.0 * sma - r - RADIUS, delta=1e-2)
        self.assertAlmostEqual(peri, 300_000.0, delta=1e-2)
        self.assertEqual(orbit_elements(MU, RADIUS, r, 0.0, 1.5 * v_circ)[0], math.inf)  # unbound

    def test_sample_case_is_deterministic_and_in_range(self):
        self.assertEqual(sample_case(7), sample_case(7))
        for seed in range(200):
            disp, wind = sample_case(seed)
            self.assertTrue(0.985 <= disp.atm <= 1.015 and 0.990 <= disp.thrust <= 1.010)
            self.assertTrue(-1.0 <= disp.wind <= 1.0 and 0.0 <= wind <= 30.0)


class Linter(unittest.TestCase):
    def test_accepts_ascent_v1(self):
        self.assertEqual(lint_source(ASCENT_V1.read_text()), [])

    def test_accepts_documented_grammar(self):
        src = (
            "import math\n"
            "def helper(x):\n"
            "    return clamp(x, 0.0, 1.0) if x != None else 0.0\n"
            "def step(telem, mem):\n"
            "    total = 0\n"
            "    for i in range(3):\n"
            "        total += i % 2 + i // 2 + i ** 2\n"
            "    while total > 100:\n"
            "        total -= 1\n"
            "        if total == 50:\n"
            "            break\n"
            "    items = [1.0, 2.0]\n"
            "    mem['n'] = mem.get('n', 0) + len(items)\n"
            "    ok = not (total in items) and telem['alt_m'] >= 0.0\n"
            "    return {'throttle': helper(math.pi / 4.0), 'pitch_deg': degrees(math.atan2(1.0, sqrt(2.0)))}\n"
        )
        self.assertEqual(lint_source(src), [])

    def test_rejects_forbidden_syntax(self):
        body = {
            "is None": "    x = telem is None\n",
            "is not": "    x = telem is not None\n",
            "lambda": "    f = lambda v: v\n",
            "try": "    try:\n        x = 1\n    except Exception:\n        x = 2\n",
            "with": "    with mem:\n        pass\n",
            "global": "    global G\n",
            "del": "    del mem['a']\n",
            "assert": "    assert telem\n",
            "floor-div assign": "    x = 4\n    x //= 2\n",
            "mod assign": "    x = 4\n    x %= 2\n",
            "pow assign": "    x = 4\n    x **= 2\n",
            "f-string": "    s = f'{telem}'\n",
            "comprehension": "    xs = [v for v in range(3)]\n",
            "tuple": "    a, b = 1, 2\n",
            "slice": "    xs = [1, 2, 3]\n    ys = xs[0:2]\n",
            "keyword argument": "    x = round(1.234, ndigits=1)\n",
            "unknown name": "    print(telem)\n",
            "list method": "    xs = []\n    xs.append(1)\n",
            "undocumented math attr": "    import math\n    x = math.gamma(2.0)\n",
            "math without import": "    x = math.pi\n",
            "yield": "    yield 1\n",
        }
        for label, lines in body.items():
            with self.subTest(label):
                self.assertTrue(lint_source("def step(telem, mem):\n" + lines + "    return {}\n"))
        top_level = {
            "class": "class A:\n    pass\ndef step(telem, mem):\n    return {}\n",
            "import os": "import os\ndef step(telem, mem):\n    return {}\n",
            "from-import": "from math import pi\ndef step(telem, mem):\n    return {}\n",
            "missing entry": "def other(telem, mem):\n    return {}\n",
            "wrong arity": "def step(telem):\n    return {}\n",
            "default argument": "def step(telem, mem=None):\n    return {}\n",
            "syntax error": "def step(telem, mem)\n    return {}\n",
            "oversize": "def step(telem, mem):\n    return {}\n" + "#" * MAX_SOURCE_BYTES,
        }
        for label, src in top_level.items():
            with self.subTest(label):
                self.assertTrue(lint_source(src))

    def test_entry_point_name(self):
        src = "def step_site(telem, mem):\n    return {}\n"
        self.assertEqual(lint_source(src, "step_site"), [])
        self.assertTrue(lint_source(src, "step"))

    def test_loader_refuses_scripts_that_fail_lint(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.py"
            bad.write_text("def step(telem, mem):\n    return {'throttle': open('x')}\n")
            with self.assertRaises(VmCompileError):
                load_controller(bad)


class AscentEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.step = staticmethod(load_controller(ASCENT_V1))

    def assert_orbit(self, res):
        self.assertTrue(res.ok, f"{res.outcome}: {res.detail}")
        self.assertGreaterEqual(res.periapsis_m, EARTH.min_safe_peri_m)
        self.assertLess(res.ecc, 0.22)
        self.assertLess(res.max_q_pa, res.q_limit_pa)
        self.assertLess(res.max_aoa_load, 1.0)
        self.assertLess(res.max_g, 13.0)

    def test_nominal_ascent_reaches_orbit(self):
        for payload in (0.0, 13.5):
            with self.subTest(payload=payload):
                res = simulate_ascent(self.step, payload_t=payload)
                self.assert_orbit(res)
                self.assertEqual([name for _, name, _ in res.events], ["liftoff", "stage_sep", "fairing_jettison", "seco"])

    def test_dispersion_box_corners_at_30_ms_wind(self):
        heavy = dataclasses.replace(STARTER_LIFTER_MK1, fairing_mass_t=2.5, bus_mass_t=3.0)
        loads = {"empty": {"payload_t": 0.0}, "full": {"payload_t": 13.5}, "heavy": {"payload_t": 13.5, "vehicle": heavy}}
        for atm, thrust, wind in itertools.product((0.985, 1.015), (0.990, 1.010), (-1.0, 1.0)):
            for label, kwargs in loads.items():
                with self.subTest(atm=atm, thrust=thrust, wind=wind, load=label):
                    self.assert_orbit(simulate_ascent(self.step, live_wind_shear_ms=30.0,
                                                      dispersion=Dispersion(atm, thrust, wind), **kwargs))

    def test_vacuum_coast_conserves_energy_and_angular_momentum(self):
        # Cut off early, at a 120 km periapsis: above the atmosphere but below the
        # 145 km success floor, so the engine keeps coasting for more than one orbit.
        cut = {"done": False}

        def early_seco(telem, mem):
            _, peri, _ = orbit_elements(MU, RADIUS, telem["r_m"], telem["v_radial_ms"], telem["v_tangential_ms"])
            cut["done"] = cut["done"] or peri >= 120_000.0
            return {"throttle": 0.0} if cut["done"] else self.step(telem, mem)

        res = simulate_ascent(early_seco, t_max_s=7000.0, trace_every_s=60.0)
        self.assertEqual(res.outcome, "timeout")
        coast = [row for row in res.trace if row["throttle"] == 0.0 and row["t"] > 60.0]
        self.assertGreater(coast[-1]["t"] - coast[0]["t"], 5400.0)  # longer than one orbital period
        self.assertGreater(min(row["alt_km"] for row in coast), 110.0)

        def energy_and_momentum(row):
            r = RADIUS + row["alt_km"] * 1000.0
            return 0.5 * (row["v_r"] ** 2 + row["v_t"] ** 2) - MU / r, r * row["v_t"]

        e0, h0 = energy_and_momentum(coast[0])
        for row in coast:
            energy, momentum = energy_and_momentum(row)
            self.assertAlmostEqual(energy / e0, 1.0, places=9)
            self.assertAlmostEqual(momentum / h0, 1.0, places=9)

    def test_do_nothing_controller_never_lifts_off(self):
        res = simulate_ascent(lambda telem, mem: {"throttle": 0.0}, t_max_s=30.0)
        self.assertFalse(res.ok)
        self.assertEqual((res.outcome, res.detail), ("timeout", "no liftoff"))

    def test_seco_below_safe_periapsis_is_not_success(self):
        # A 20 s hop: throttle 0.0 is commanded with no orbit, so the flight goes on until it lands hard.
        res = simulate_ascent(lambda telem, mem: {"throttle": 1.0 if telem["t"] < 20.0 else 0.0})
        self.assertFalse(res.ok)
        self.assertEqual(res.outcome, "impact")

    def test_script_faults_are_reported(self):
        def raises(telem, mem):
            return {"throttle": 1.0 / 0.0}

        for label, controller in {"exception": raises, "not a dict": lambda telem, mem: None,
                                  "nan": lambda telem, mem: {"throttle": math.nan}}.items():
            with self.subTest(label):
                self.assertEqual(simulate_ascent(controller).outcome, "script_error")

    def test_pitching_broadside_at_high_q_breaks_up(self):
        res = simulate_ascent(lambda telem, mem: {"throttle": 1.0, "pitch_deg": 90.0 if telem["t"] < 60.0 else 0.0})
        self.assertEqual(res.outcome, "rud_aoa")

    def test_fairing_jettison_in_atmosphere_lowers_q_limit(self):
        res = simulate_ascent(lambda telem, mem: {"throttle": 1.0, "fairing_jettison": telem["t"] >= 60.0})
        self.assertEqual(res.outcome, "rud_max_q")
        self.assertIn("14000 Pa limit", res.detail)

    def test_axial_load_limit(self):
        s1, s2 = STARTER_LIFTER_MK1.stages
        hot = dataclasses.replace(STARTER_LIFTER_MK1, max_q_pa=1e9,
                                  stages=(dataclasses.replace(s1, thrust_per_engine_kn=4000.0), s2))
        res = simulate_ascent(lambda telem, mem: {"throttle": 1.0}, vehicle=hot)
        self.assertEqual(res.outcome, "rud_g_load")

    def test_throttle_floor_and_engine_count(self):
        full = simulate_ascent(lambda telem, mem: {"throttle": 1.0}, t_max_s=5.0)
        floor = simulate_ascent(lambda telem, mem: {"throttle": 0.05}, t_max_s=5.0)
        three = simulate_ascent(lambda telem, mem: {"throttle": 1.0, "active_engines": 3}, t_max_s=5.0)
        self.assertAlmostEqual(floor.liftoff_twr / full.liftoff_twr, 0.32)  # deep-throttle floor
        self.assertAlmostEqual(three.liftoff_twr / full.liftoff_twr, 3.0 / 9.0)


if __name__ == "__main__":
    unittest.main()
