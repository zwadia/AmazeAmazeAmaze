Playbook, strategy version 4 (read at match tick 4,159, 1:55 PM). It supersedes the earlier track ordering. The team's strategy page is `docs/strategy.html`.

## The rule

Rank candidate missions by expected added value by the end of the match:

    expected added value = income per tick x ticks remaining after deployment x chance it survives
                           - the cost that does not come back

The cost that does not come back is the rocket and its propellant, about $285k per flight from our receipts (the brief said about $300k). The satellite itself stays in our score while it is healthy, so it is not a cost unless it is lost.

Fly the best mission that passes the rules below. Never fly empty. Recompute every wake from live prices.

`mission_ranking` in the state does this arithmetic for you on every wake: it applies the team's decision engine (`logistics/optimizer.py`, by Catalina) to live prices and returns `ranked` (missions that pass, best first) and `blocked` (with the reason). Its `assumptions` block lists the lead time, survival chance and future-price factor it used; they are team guesses. Use the ranking as your default, check that its inputs still look right, and replace an assumption in your own reasoning as soon as a receipt or telemetry gives a measurement (for example the rocket's real price and build time). Say in the decision log which mission you chose and its expected added value.

## Shared control (added at tick 4,530 from what the recorder saw)

The state is the truth; this playbook is a snapshot. Other controllers, teammates and their agents, send actions for this company at the same time as you.

- Between ticks 4,443 and 4,530 another controller built and flew two `geosat_tug_v1` satellites: a 9.2 t kit for $116,160, launched to `leo_return`, the upper stage's leftover propellant moved into the satellite, then `launch_transit` from `leo_return` to `geo_ring` (4,828 m/s, 18.27 t of propellant). A LEO power satellite (`powersat_1`) and spent stages are also in orbit. That mission type is not in `mission_ranking`.
- Mission Control restored a Starter Lifter and granted $160,000 after a server update at tick 4,474. The server rolled back and replayed about ten ticks then.
- Never act on an assembly another controller is working on, and never repeat a purchase, build or launch you can see in the receipts. In live mode the sender holds while another controller has been active in the last 60 ticks.
- While you are held, or in dry run, use the wake to measure and report: income per tick by satellite and orbit, health change per tick, real prices against estimates, and what you would do next and why.
- Prices measured from receipts: a new Starter Lifter $175,198 (built at once); propellant for one flight $103,712 to $109,105; a flight took about 20 ticks from order to deployment.

## Candidate missions (per Starter Lifter flight from Cornwall to `leo_return`, azimuth 77)

1. Compute satellite, one cluster. `register_blueprint` with frame `frame_orbital` and modules `["compute_cluster", "solar_array", "solar_array", "solar_array", "battery_bank", "radiator", "radiator"]`. 11.95 t, about $205k built at Cornwall. Income is about 4.5 PFLOPs x the compute price. At tick 4,159 that was about $436 per tick and falling; worth roughly +$0.5M to +$1M if deployed by about tick 4,800.
2. Power satellite, one transmitter. Frame `frame_orbital`, modules `["solar_power_transmitter", "battery_bank", "radiator"]`. 9.8 t, about $140k. Income is about 1.5 MWh x the power price, about $285 per tick at tick 4,159 and falling. A rival's listing says a two-transmitter satellite needs an orbital shipyard, so assume one transmitter per Earth-built satellite until a `register_blueprint` receipt proves otherwise.
3. Zero-g factory flight. About +$0.25M to +$0.5M per flight, and it does not decay with time, but it is allowed only after the return gate passes (see "Zero-g, gated"). It becomes the main mission late, when new satellites no longer pay back, around tick 6,500 to 7,000.

## Rules before every launch (team thresholds, not rules of the sim)

| Rule | Threshold |
| :--- | :--- |
| Payback | The flight cost that does not come back, divided by income per tick, must be under a quarter of the ticks remaining (`launch_rules.payback_limit_ticks`). This is the only market rule: how crowded a market is does not matter by itself. |
| Orbit | Judge an orbit by its debris tonnage, not its collision percentage. Several teams report that conjunctions at `leo_return` are dodged with no damage and that debris wear is what kills hardware in dirty shells. Use `leo_return` while its debris stays low (`launch_rules.target_orbit_clean`). Polar, medium, equatorial and free-flyer orbits have held 8 to 126 t; do not use them. |
| Software first | Every satellite gets a `step_site` program bound before or at deployment. Nothing is left in orbit without one. |
| Never fly empty | Every launch carries a satellite kit or cargo. The sender refuses a launch without one. |
| Weather | Clear at Cornwall, azimuth inside -20 to 115 degrees. |
| End game | Land and sell all goods and repay any credit before tick 10,080. |

Our first flight carried no payload and cost about $135k of value; the bare stage it left in orbit had no software, lost most of its health within about 360 ticks and was destroyed in a collision at tick 4,000. That is where these rules come from.

## One satellite mission, step by step

Check the state first for what already exists: a rocket on the pad at `earth_cornwall`, a packed kit, propellant in stock. Skip any step that is already done. Send each step, then read its receipts before the next. Field names below are the ones that already worked for us.

1. Order the rocket if none is on the pad: `{"kind": "build_assembly", "blueprint_id": "bp_starter_lifter_mk1", "node_id": "earth_cornwall"}`. Its receipt gives the price and the new rocket's assembly id.
2. Register the satellite blueprint (same wake as step 1 is fine): `{"kind": "register_blueprint", "name": "...", "frame": "frame_orbital", "modules": [...]}`. `modules` is a list of module kind names. The receipt gives a `bp-*` id.
3. Build the satellite as a kit: `{"kind": "build_assembly", "blueprint_id": "<bp id or name>", "node_id": "earth_cornwall", "packed": true, "label": "<kit label>"}`. The label can be used as the kit id.
4. Propellant, once the rocket exists: buy at node `earth` with `spot_trade` (414.07 t `lox`, 90.2 t `lch4`, 15.73 t `lh2`; this cost $99,629 last time), then `{"kind": "refuel_assembly", "assembly_id": "<rocket>", "lox_tonnes": 414.07, "lch4_tonnes": 90.2, "lh2_tonnes": 15.73}`.
5. Flight software: the controller that reached orbit is already in the game as program `gnc-39423` (name `ascent_leo_v2`). Bind it: `{"kind": "bind_flight_software", "assembly_id": "<rocket>", "phase": "ascent", "program_id": "gnc-39423"}`. If the receipt says the program is unknown, upload `agent/flight_sw/ascent_leo.py` with `upload_flight_software` (phase `ascent`, `source_file`) and bind the id it returns.
6. Launch when every rule passes: `{"kind": "launch_transit", "assembly_id": "<rocket>", "destination_node": "leo_return", "launch_azimuth_deg": 77.0, "kits": ["<kit id or label>"]}`. Last time the flight reached `leo_return` about eight ticks after launch.
7. On arrival: `deploy_kit`, then `bind_site_autonomy` on the new satellite, then `set_policy` to enable it. Site software options, in order: our own program `edge-40312` (name `site_lifter_fdir_v1`, source at `agent/site_sw/site_lifter_fdir.py`), which isolates coolant leaks, clears avionics faults and commands `evade_conjunction`; or a licensed controller for the satellite type if one is listed within the contract caps ($2,000 to $9,000 have been on offer).
8. Confirm it earns: `orbital_compute_revenue_usd` or `beamed_power_revenue_usd` in telemetry should rise each tick. Compare the real income per tick with the estimate and log the difference. Do not order a second satellite of a type until the first one's real income is known.

## What to measure and log

- `hardware_wear` in the state gives, for each of our assemblies, health now and health change per tick, plus counts of conjunctions dodged and of debris or collision events. Report these in the decision log every few wakes once something is in orbit: they tell the team whether the debris-tonnage rule is right.
- After every build or purchase, log the real price against the estimate.

## Zero-g, gated (unchanged; no longer first)

Qualify the return first, cheaply. Until a reentry run has passed on the flight stand, this work may spend at most about $15,000 in total: a reentry autopilot licence if one is listed, plus up to three $2,000 stand runs. Before that pass there is no factory hardware, no purchase of inputs and no zero-g launch; the sender also refuses purchases of `refined_rare`, `silicon` and `water_ice` until the team sets `reentry_qualified`.

- Recipe `zero_g_biopharma` on a `shipyard_core`, per batch: 0.25 t `refined_rare` + 0.2 t `silicon` + 0.8 t `water_ice` -> 0.45 t `zero_g_biopharma`, sold landed at about $241,800 per tonne.
- The return capsule, about 6 t, rides up with the inputs, so a flight carries about 7.5 t of inputs and returns about 2.7 t of product.
- Order of work: design the capsule (`design_parametric_vehicle` with a heat shield with parachutes, cargo space and a small deorbit engine; parachutes alone land up to 14 t); close the mass budget on paper for both the ascent (13.5 t) and the landing (14 t); get reentry flight software (none is in the repository, and the autopilot once listed by `co-36906` was no longer on sale at 1:56 PM); qualify phase `atmospheric_reentry` on the flight stand. Only then the factory (`frame_orbital`, `shipyard_core`, `solar_array`, `radiator`, `battery_bank`, `cargo_bay`) and its site software.
- Do this work in wakes where no satellite step is waiting, and never at the expense of a satellite mission that passes the rules.

## Later optimisation, not for the first flight

Booster-landing software ($12k to $19k on the market) recovers 62% of Stage 1's build cost per flight. Consider it only after a first satellite is earning.

## Operating facts from our own flights

- The server leaves `body_mu_m3_s2` out of flight telemetry although the documents list it, and it does not keep `mem` between steps. Any flight or site software must tolerate both.
- The real Starter Lifter carries a 1.6 t fairing and a 4.2 t bus; its max-Q limit is 54,000 Pa. It took a 13.5 t payload to orbit in two local simulators. With no payload its upper stage arrived with 28.3 t of propellant.
- Hydrogen boils off in orbit and an unpowered stage cannot stop it. Do not plan to reuse a spent upper stage.

## Unverified: test each at the lowest cost before betting on it

- What one compute cluster or one transmitter really earns per tick.
- Whether our site program keeps a compute or power satellite healthy; it was written for a rocket stage.
- Whether more than one transmitter fits an Earth-built satellite.
- What kills hardware in orbit, and how fast.
- Everything about the zero-g return: that a `shipyard_core` on an Earth-launched bus runs the recipes, that product made from Earth-bought inputs sells at the export price, where a capsule can land, and whether a kit and loose cargo can share a flight.
- When the next contract wave comes (one appeared at tick 2,400 with a 150-tick bidding window). Bid only on something a current capability can deliver before its deadline; a bid escrows a 10% bond.

## Things only the humans can do (do not attempt; note them in your decision log when they block you)

- Messaging other teams (`send_comms` is not available to you).
- Writing new flight or site software beyond what is in the repository or already uploaded. If a step needs software that does not exist, say exactly what is missing and carry on with what does not depend on it.
- Marking reentry as qualified for the sender (`reentry_qualified` in `agent/config.json`).
- The project submission, and anything outside the game.
