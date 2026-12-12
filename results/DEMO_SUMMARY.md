# Starter Lifter Mk-I → leo_return: ascent GNC demo summary

**Date:** 2026-12-12 · **Vehicle:** `bp_starter_lifter_mk1` · **Site:** `earth_cornwall` (lat 50.44°, elev 119 m)
**Controller:** `gnc/ascent_leo.py` (v1 failed on stand run 1; v2 passed stand run 2) · **Simulator:** `sim/ascent_sim.py` (0.5 s polar RK4, written from `/docs/physics`)

## 1. Launch azimuth: 77° instead of 90°

leo_return is inclined 51.64°. At 90°, Cornwall gives a 50.44° orbit and a ~163 m/s plane change later.
At 77°, cos(i) = cos(50.44°)·sin(77°) gives i = 51.6° directly, at the cost of ~8 m/s less Earth-rotation assist.

| Azimuth | Inclination | S2 Δv left | Plane change | Net usable Δv |
|---|---|---|---|---|
| 90° | 50.44° | 5005 m/s | 163 m/s | 4842 m/s |
| **77°** | **51.64°** | 4997 m/s | 0 m/s | **4996 m/s (+154)** |

## 2. One paid test-stand run (nominal, $2,000)

Request: `ascent`, `earth_cornwall`, `launch_azimuth_deg 77`, `payload_mass_t 0`, `wind_shear_ms 0`, no dispersion seed.
Raw response: `results/test_stand_20261212_122609.json`.

**Outcome: `script_error` at T+179.5 s, `line 26: KeyError: 'body_mu_m3_s2'`.**
On its first upper-stage step, the controller read `telem["body_mu_m3_s2"]`. `/docs/flight-vm` lists that key, but the
live server did not supply it. Stage 1 flew completely under controller command; the upper stage never ignited.

## 3. Server vs local simulator (identical inputs, Stage 1)

| t (s) | Altitude km (server / local) | Speed m/s | Q Pa | Mass t | Pitch ° |
|---|---|---|---|---|---|
| 30 | 1.18 / 1.18 | 310 / 310 | 4098 / 4141 | 498.7 / 498.7 | 82.2 / 82.1 |
| 60 | 5.89 / 5.92 | 466 / 467 | 21290 / 21435 | 430.0 / 430.0 | 71.0 / 71.0 |
| 75 | 10.17 / 10.23 | 602 / 604 | 29666 / 29774 | 395.6 / 395.6 | 64.4 / 64.3 |
| 105 | 23.80 / 23.91 | 1027 / 1030 | 16764 / 16653 | 326.9 / 326.9 | 49.1 / 49.0 |
| 135 | 44.94 / 45.13 | 1679 / 1685 | 3241 / 3186 | 258.2 / 258.2 | 32.0 / 31.9 |
| 165 | 72.33 / 72.58 | 2632 / 2640 | 236 / 230 | 189.5 / 189.5 | 22.0 / 22.0 |

| Event / peak | Server | Local | Difference |
|---|---|---|---|
| Stage separation | T+179.0 s, 87.1 km, 3229 m/s, 0.0 t fuel left | T+179.0 s, 87.4 km, 3239 m/s, 0.0 t | +0.3 km, +10 m/s |
| Peak dynamic pressure | 31,074 Pa | 31,159 Pa | +0.3% |
| Peak g-load | 5.1521 g | 5.1521 g | ≈0 |
| Propellant used | 410.13 t | 410.0 t (S1 load) | ≈0 |

**Differences:**
- Mass and pitch match exactly. Altitude and speed run 0.2–0.35% high locally by staging.
- Q is ~1% high before max-Q and ~2–3% low in the thin upper air. This points to a small atmosphere/drag modelling difference.
- The server reports ascent heat flux while the fairing is attached (peak 23.5 kW/m²). The local simulator only computes it once the fairing is off. That's harmless: the 280 kW/m² limit applies to unfaired flight only.
- **ICD mismatch:** `telem` lacks `body_mu_m3_s2` and possibly other documented keys. This was the cause of the failure.

## 4. Fix (controller v2) and re-verification (local, $0)

- Every `telem` read now uses `.get()` with a physical fallback: μ from `local_g·r²` → `g0·R²` → Earth μ,
  r from R + alt, and inertial v_t from v_rel + rotation. Fairing jettison is now a one-time command latched in `mem`.
- New simulator options reproduce missing keys: `--drop KEY` and `--server-proven-telem`.

| Local check (77°, 50 dispersion seeds, live shear 0–45 m/s) | Result |
|---|---|
| Full documented telemetry, 0 t cargo | 50/50 · Max-Q ≤ 33.4 kPa (limit 52) · Q·sin(AoA) ≤ 6.6 kPa (limit 15.6) · ≤ 5.2 g |
| `body_mu_m3_s2` removed | 50/50 |
| Only keys proven on the server, 0 t / 13.5 t cargo | 50/50 / 50/50 |
| Only the 9 keys Stage 1 read on the server | 50/50 |
| Nominal orbit | 207.2 × 220.0 km, SECO T+506.5 s, 28.4 t S2 propellant left |
| VM lint (`tools/vm_lint.py`) | PASS · ~400 ops/step (limit 4,000) · ~366k ops/flight (limit 12M) · 68 B mem |
| `ruff check gnc sim tools` | clean |

## 5. Test-stand run 2: controller v2, nominal, 77° ($2,000): **SUCCESS**

Raw response: `results/test_stand_20261212_123220.json`.

> Orbit achieved at T+501.0s: **164.3 × 306.3 km**, ecc 0.011 (Max-Q 31.1 kPa, peak 5.2 g, Δv 9214 m/s). Propellant left 28.0 t.

Events: S1 separation T+179.0 s at 87.1 km (3229 m/s). Fairing jettison T+209.0 s at 118.1 km. SECO T+501.0 s.

| | Server | Local, persistent `mem` | Local, `mem` reset every step |
|---|---|---|---|
| SECO | T+501.0 s | T+506.5 s | T+500.0 s |
| Orbit | 164.3 × 306.3 km | 207.2 × 220.0 km | 168.3 × 312.3 km |
| Eccentricity | 0.011 | 0.001 | 0.011 |
| S2 propellant left | 28.00 t | 28.40 t | 28.13 t |

**Finding: `mem` did not persist between steps on the server**, contrary to `/docs/flight-vm`.
The upper stage matched the local simulator to within ~0.3 km and ~15 m/s until t_go < 8 s. At that point the
guidance holds the last pitch from `mem["p2"]`. The server flew exactly the 20.0° default from
`mem.get("p2", 20.0)`, which pitched the vehicle up in the last seconds of the burn. Running the local simulator
with an empty `mem` every step reproduces the server orbit (eccentricity 0.011 in both). Stage 1 doesn't depend on `mem`
for this flight profile, which is why it matched perfectly. v2 still clears the 145 km periapsis floor by 19 km.

**Suggested v3 (not made; needs a test-stand run):** remove all safety-relevant `mem` dependence. For example, use a
stateless t_go floor `max(t_go, 8 s)` instead of a pitch hold, and make SECO a pure function of state. Add a
"fresh mem" mode to the Monte Carlo runner.

## 6. Launch plan (prepared, NOT sent; needs approval)

Built by `tools/build_flight_actions.py` into `actions/`. The upload uses v2, byte-identical to the source
qualified in run 2 (sha256 `0d5bc3eb67eee532…`, 6,706 B). Send the batches in order, each after the previous batch's
`action_receipt`s report `ok: true`:

1. `01_buy_propellant_and_upload.json`: `spot_trade` lox 414.07 t, lch4 90.20 t, lh2 15.73 t at `earth_cornwall`, and `upload_flight_software` `ascent_leo_v2` (ascent).
2. `02_refuel_and_bind.json`: `refuel_assembly` `asm_starter_lifter_1` with the same quantities, and `bind_flight_software` ascent → `ascent_leo_v2`.
3. `03_launch.json`: `launch_transit` `asm_starter_lifter_1` → `leo_return`, `launch_azimuth_deg` 77, `weather_override` false. Send only when the `earth_cornwall` clearance is not `scrub`.

| Item | Cost |
|---|---|
| LOX 414.07 t @ ask $138.21 + impact | ≈ $60,423 |
| LCH4 90.20 t @ ask $324.85 + impact | ≈ $29,648 |
| LH2 15.73 t @ ask $606.39 + impact | ≈ $9,558 |
| Upload, bind, launch (own pad; no fee in catalog) | $0 |
| **Total** | **≈ $99,629** (upper bound $103,308) |

Cash at tick 2242: **$3,977,472.59** → after launch prep: **≈ $3,877,844** (at worst $3,874,165).
Prices are the tick-2242 Cornwall mids (regional ×0.92 already applied). Ask = mid × 1.07, with exp(k·Q) impact,
k = 0.00026. LH2 boils off at 0.22%/tick, so batch 2 and the launch should follow batch 1 within a few ticks.

## 7. Spend to date

Two flight test-stand runs: **$4,000** total. No propellant bought; nothing uploaded, bound or launched.

## 8. Live launch (tick 3156): ORBIT ACHIEVED

All three batches were sent in order; every action receipt came back `ok: true`.
- Batch 1 (tick 3140): bought LOX 414.07 t ($60,423), LCH4 90.20 t ($29,648), LH2 15.73 t ($9,558) = **$99,629**, exactly as planned; uploaded `ascent_leo_v2` as `gnc-39423`.
- Batch 2 (tick 3145): refuelled to 520.0 t; bound `gnc-39423` to `asm_starter_lifter_1`.
- Batch 3 (tick 3149, weather clear, shear 7.2 m/s): `launch_transit` → `leo_return`, azimuth 77°. Transit `trn-39451`, flight `flt-39450`.

> Orbit achieved at T+498.0s: **158.2 × 297.4 km**, ecc 0.011, **inc 51.6° (plane-change Δv = 0 m/s)**, Max-Q 30.8 kPa, peak 5.2 g, Δv 9202 m/s, 28.3 t propellant left. Arrived at `leo_return` (tick 3157).

The orbit matches the test-stand result and the local "mem reset every step" model (eccentricity 0.011).

**Open issue (not acted on):** at tick 3158 the server raised `subsystem_fault` / `cryo_ullage`. Tank ullage is
self-pressurizing at 315 kPa (relief valves vent above 285 kPa), with a hint to "raise cryocooler_kw for Carnot ZBO".
Onboard propellant fell from 28.26 t to 28.04 t within ~4 ticks; this looks like the vent losing LH2/LOX.

## 9. On-orbit FDIR (step_site) — uploaded and bound

- Tick 3589: `upload_site_autonomy` `site_lifter_fdir_v1` → `edge-40312` (ok). Tick 3592: bound to `asm_starter_lifter_1`; 0-lag local control active (ok). Cost $0.
- Program (`gnc/site_lifter_fdir.py`) is stateless and doesn't use `mem`: it switches coolant to Loop-B, runs `edac_scrub` while SEUs are present and power-cycles on SEL, and gives the cryocooler power only from real surplus (zero during brownout). Checked with `tools/site_check.py` (9/9 scenarios) and the VM lint.
- Observed over the 33 ticks after binding (3592→3625):
  - Health fell 0.41 → 0.34 over the first 17 ticks, then held flat at **0.34** for 17 ticks.
  - Bus temperature fell steadily, 315 K → 291 K.
  - No new `coolant_loop` fault events.
  - `avionics_seu` recurred once (count 8, down from 11).
  - `cryo_ullage` keeps recurring at 315 kPa, and propellant keeps venting (~0.022 t/tick, 8.01 → 7.26 t). The power ratio stays at 0.24 with the battery at 0: the solar array (4.48 kW) can't cover the 4.0 kW base load plus eclipse, so there's no power for zero-boil-off cooling.
