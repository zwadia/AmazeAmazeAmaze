# site_lifter_fdir v1 - step_site FDIR for asm_starter_lifter_1 parked at leo_return
# Stateless by design: every decision is recomputed from telem each tick (mem is not
# relied on; the server did not persist flight mem). Previous actuator state is read
# back from telem *_cmd keys instead.
# Priorities: 1) isolate the Loop-A coolant leak, 2) clear SEU/SEL avionics faults,
# 3) never deepen a brownout, 4) spend only real power surplus on the cryocooler.

TICK_H = 8.64           # hours per tick
BATT_RESERVE = 0.25     # keep this fraction of battery for avionics
MARGIN_KW = 0.3         # power margin kept unallocated
ULLAGE_HI = 265.0       # kPa: start/raise cryocooling (relief vents at > 285)
ULLAGE_LO = 230.0       # kPa: back cryocooling off below this
CRYO_STEP = 2.0         # kW change per tick
CRYO_MAX = 120.0
BUS_HOT = 340.0         # K: shed cryocooler heat above this (throttle starts 345)
BUS_COLD = 245.0        # K: allow a small heater below this (freeze < 218)
LOOP_DEAD = 60.0        # kPa: a loop below this is treated as failed
RISK_EVADE = 20.0       # % collision risk that triggers evade_conjunction


def step_site(telem, mem):
    code = telem.get("anomaly_code", "")
    if code == None:
        code = ""

    # ---- 1) coolant: isolate Loop-A leak onto Loop-B (2) -----------------
    loop_a = telem.get("loop_a_kpa", 200.0)
    loop_b = telem.get("loop_b_kpa", 200.0)
    coolant = 2
    if loop_b < LOOP_DEAD and loop_a > loop_b + 40.0 and code != "coolant_loop":
        coolant = 1   # Loop-B dead and Loop-A still healthy: fall back to A

    # ---- 2) avionics: scrub SEUs, power-cycle on latch-up ------------------
    seu = telem.get("edac_seu_count", 0)
    scrub = seu > 0 or code == "avionics_seu"
    cycle = bool(telem.get("sel_latched", False))

    # ---- 3) power budget (kW) ----------------------------------------------
    gen = telem.get("solar_gen_kw", 0.0) + telem.get("nuclear_gen_kw", 0.0)
    base = telem.get("base_draw_kw", 4.0)
    batt = telem.get("battery_kwh", 0.0)
    cap = telem.get("battery_cap_kwh", 60.0)
    batt_kw = max(0.0, batt - BATT_RESERVE * cap) / TICK_H
    surplus = gen + batt_kw - base - MARGIN_KW
    if telem.get("last_power_ratio", 1.0) < 0.98:
        surplus = 0.0   # brownout: demand is already unmet, allocate nothing extra

    # ---- 4) cryocooler: step on overpressure, cap by power and heat --------
    prev = telem.get("cryocooler_kw_cmd", 0.0)
    ull = max(max(telem.get("lox_ullage_kpa", 0.0), telem.get("lh2_ullage_kpa", 0.0)),
              telem.get("lch4_ullage_kpa", 0.0))
    want = prev
    if ull > ULLAGE_HI or code == "cryo_ullage":
        want = prev + CRYO_STEP
    elif ull < ULLAGE_LO:
        want = prev - CRYO_STEP
    bus = telem.get("bus_temp_k", 290.0)
    heat_room = telem.get("heat_reject_kw", 15.0) - telem.get("heat_gen_kw", 4.0)
    therm_cap = max(0.0, 0.9 * heat_room / 1.15)
    if bus > BUS_HOT:
        therm_cap = 0.0
    cryo = clamp(min(want, max(0.0, surplus), therm_cap), 0.0, CRYO_MAX)

    # ---- 5) heater only if cold and power remains --------------------------
    heater = 0.0
    if bus < BUS_COLD:
        heater = clamp(max(0.0, surplus - cryo), 0.0, 5.0)

    cmd = {"coolant_loop": coolant, "cryocooler_kw": cryo, "heater_kw": heater,
           "edac_scrub": scrub, "avionics_power_cycle": cycle,
           "bakeout_kw": 0.0, "eds_dust_sweep_kw": 0.0}
    if telem.get("collision_risk_pct", 0.0) >= RISK_EVADE or telem.get("in_conjunction", False):
        cmd["evade_conjunction"] = True
    return cmd
