Playbook: come back down (from the team's strategy page `docs/strategy.html`, version 3, with the review corrections of 1:50 PM)

## Thesis

- Going up is crowded: more than half the teams have reached orbit.
- The two markets everyone entered, orbital compute and beamed power, are each capped near $98k per tick for the whole world however much hardware flies. Both were past 200% served by tick 4,000.
- The markets that pay on landing (zero-g goods, rare metals) showed no sales in any reading and are about 100 times larger. Selling 5 t of biopharma in one tick lowers its price by under 3%.
- So the main bet is the ability to return cargo from orbit, then a zero-g factory loop. Power satellites are a one-flight side bet. Geostationary power is cancelled: our rocket falls about 0.5 km/s short with a satellite aboard. Compute and the Moon are out.

## How to choose between options

Rank options by expected incremental value by the end of the match: what the option adds to Net Economic Value at tick 10,080, given its mass, propellant, cash cost, the ticks remaining, and the chance it fails or is destroyed. State that estimate, with its numbers, in the decision log whenever you commit cash.

If the state contains `mission_ranking`, it comes from the team's decision engine (branch `catalina/logistics-optimization`). Treat it as the team's current ranking: follow it unless live data or a guardrail contradicts it, and say so when you depart from it. If it is absent, rank the options yourself as above.

## One zero-g flight (estimate, not yet done by anyone)

- Recipe `zero_g_biopharma` on a `shipyard_core`, per batch: 0.25 t `refined_rare` + 0.2 t `silicon` + 0.8 t `water_ice` -> 0.45 t `zero_g_biopharma`, sold landed at about $241,800 per tonne.
- The return capsule's own mass, about 6 t, rides up with the inputs, so a 13.5 t flight carries only about 7 t of inputs, not 13.5 t.
- Realistic margin: about +$0.25M to +$0.5M per flight after propellant (about $100k), a new rocket (about $199k, inferred) and inputs, before failures and the one-off factory (about $140k). The strategy page's +$0.7M per cycle ignored the capsule's mass; do not use it.

## Track A: come down (main bet), in this order

Qualify the return first, cheaply. Until a reentry run has passed on the flight stand, Track A may spend at most about $15,000 in total: the $9,000 autopilot licence plus up to three $2,000 stand runs. Before that pass there is no factory hardware, no purchase of inputs and no Track A launch. The sender also refuses purchases of the three factory inputs until the team marks reentry as qualified.

1. Design the capsule: `design_parametric_vehicle` with a heat shield with parachutes, at least 5 t of cargo capacity and a small engine for the deorbit burn. Parachutes alone land up to 14 t.
2. Close the mass budget on paper before anything is built, and log it: capsule dry mass + deorbit propellant + cargo must stay under the 14 t parachute limit on the way down, and capsule + inputs must fit the rocket's 13.5 t on the way up.
3. Buy the reentry autopilot only if it is listed: `propose_p2p_contract` to `co-36906`, terms `{"kind": "software_license", "program_id": "gnc-38216"}`, payment 9000. At 1:56 PM it was not: `co-36906` had no listings at all. Never escrow against a listing you cannot see. Without it, reentry flight software has to be written by the team (the repository has none). It was tuned on an 18.7 t capsule, heavier than the parachute limit allows for ours, so expect to retune either way.
4. Qualify the reentry on the flight stand: phase `atmospheric_reentry`, $2,000 per run, at most three runs. Limits: 14.5 g, touchdown at 8 m/s or less. A pass here is the gate for everything below.
5. Only after that pass: design the factory with `register_blueprint` (orbital bus `frame_orbital`, `shipyard_core`, `solar_array`, `radiator`, `battery_bank`, `cargo_bay`; about 12.3 t and $140k), and get its `step_site` software written, uploaded and bound (recipe `zero_g_biopharma`, power and cooling, debris dodging).
6. Order one rocket: `build_assembly` for `bp_starter_lifter_mk1` at `earth_cornwall`. Read the receipt for the real price and build time before ordering another.
7. Flight 1, the factory, then flight 2, the capsule and inputs. Make, load, deorbit to Cornwall with `launch_transit`, sell with `spot_trade` (negative `delta_tonnes`).
8. Loop it after the first landed sale.

- Gate: the first landed sale. Until then commit no more than two flights to this track.
- Stop rule: if there is no landed sale by tick 9,000, stop launching and keep the cash.

## Track B: earn while building (one flight at most)

- One satellite with two `solar_power_transmitter` modules and a `radiator` on an orbital bus (about 11.6 t, about $200k), with site software that dodges debris.
- Fly it only if it passes every launch rule at that moment, including the crowding and orbit rules. Do not repeat it unless the first has paid for itself.

## Track C: run unattended (always on)

- Any assembly of ours without site software is decaying. Prefer stabilising it: bind a site-autonomy program (`bind_site_autonomy`). Anudeep's on-orbit FDIR program is in the repository at `agent/site_sw/site_lifter_fdir.py` and was uploaded to the game as `edge-40312`. Scrap an assembly (`scrap_assembly`) only if it cannot be stabilised.
- The first rocket's upper stage, `asm_starter_lifter_1`, was destroyed in a collision at `leo_return` at tick 4,000. Do not act on it.
- Advance each mission only on confirmed receipts.
- Watch for a new contract wave (one appeared at tick 2,400 with a 150-tick bidding window; the next may be near tick 4,800). Bid only on something a current capability can deliver before its deadline; a bid escrows a 10% bond.
- No paid snapshots. State comes from the free stream.
- Measure what a collision-risk percentage means. The state carries `collision_risk_pct` per orbit and `recent_impacts` from the public catalog, and the database keeps every snapshot and every `event` packet. Estimate, per orbit, impacts and conjunctions per tick against the published percentage (and, where visible, how often an assembly is lost), and log the estimate with its sample size. Refine it as data accumulates.

## Rules before every launch (team thresholds, not rules of the sim)

| Rule | Threshold |
| :--- | :--- |
| Software first | Nothing is deployed without site software already uploaded and bound. Our bare stage lost most of its health within about 360 ticks and was then destroyed. |
| Payback | Flight cost divided by income per tick must be under a quarter of the ticks left (`launch_rules.payback_limit_ticks` in the state). |
| Orbit | Nothing long-lived is deployed into an orbit above 20% collision risk. This rule is not waived for a first cycle or for any other reason until we know what the percentage means. |
| Crowding | Do not add hardware to a market that is over 200% served. |
| Weather | Clear at Cornwall, azimuth inside -20 to 115 degrees. |
| End game | No new power hardware after tick 8,500. Land and sell all goods and repay any credit before tick 10,080. |

Conditions flip every ten to fifteen minutes, so apply the rules to the live readings in the state, not to numbers quoted in this playbook. `leo_return` (51.6 degrees, the orbit Cornwall reaches directly) has been between 38% and 100% risk all afternoon; the free-flyer shell (`leo_freeflyer`, 28.5 degrees) has been lower but is not reachable from Cornwall, so a compliant orbit may need a rented pad at a lower latitude.

## Operating facts from our own flights

- Fly `agent/flight_sw/ascent_leo.py` for ascent. It is the controller that reached orbit (158 x 297 km at 51.6 degrees). Upload it with `upload_flight_software` (phase `ascent`, `source_file` set to that path) and bind it with `bind_flight_software` before any launch of a new rocket.
- The server leaves `body_mu_m3_s2` out of flight telemetry although the documents list it, and it does not keep `mem` between steps. Any flight or site software must tolerate both.
- Launch to `leo_return` from `earth_cornwall` at `launch_azimuth_deg` 77.
- The real Starter Lifter carries a 1.6 t fairing and a 4.2 t bus; its max-Q limit is 54,000 Pa. With no payload its upper stage arrives with 27 to 28 t of propellant; hydrogen then boils off.
- The first flight carried no payload and cost about $135k of value. Every later flight carries something that earns.
- A full propellant load for the Starter Lifter is 415 t `lox`, 91 t `lch4`, 16 t `lh2` (RP-1 does not fuel it).

## Unverified: test each at the lowest cost before betting on it

- That a `shipyard_core` on an Earth-launched bus runs the zero-g recipes.
- That goods made in orbit from Earth-bought inputs sell at the export price.
- The capsule: how much engine the deorbit needs, and whether the bought autopilot fits a capsule we design.
- That a kit and loose cargo can share one flight.
- How fast one shipyard core runs a recipe (one batch per tick was assumed).
- Where a capsule can land.
- The price and build time of a new rocket.
- What a collision-risk percentage means in hardware lost per tick.
- When the next contract wave comes.
- What a power transmitter really earns per tick.

## Things only the humans can do (do not attempt; note them in your decision log when they block you)

- Messaging other teams (`send_comms` is not available to you).
- Writing new flight or site software beyond what is in the repository. If a step needs software that does not exist yet, say exactly what is missing and wait.
- Marking reentry as qualified for the sender (`reentry_qualified` in `agent/config.json`).
- The project submission, and anything outside the game.
