# Starting hardware and constraints

Recorded 2026-12-12 at match tick ~740 for company `co-36922` (AmazeAmazeAmaze).

Source: quickstart Step 03 ("Check your starting hardware"), cross-checked against the Space Race `v18.4` docs in `spacerace-docs/` and the server's free (`$0`) endpoints. Each row says whether it was confirmed elsewhere or comes from the quickstart page only.

## Starting state

| Item | Value | Check |
| :--- | :--- | :--- |
| Cash | $4,000,000 at enrolment | Confirmed: `starting_cash` in `/v1/event` and our registration response |
| Venture Credit line | $1.0M ceiling, $2.5M after first Earth orbit | Confirmed in `SKILL.md` and `ACTIONS_REF.md`; see the correction below |
| Propellant on hand | 0.0 t | Confirmed live (`fuel_t: 0.0`) |
| Launch pad | 1 operational Earth pad at the home spaceport | Confirmed in `SKILL.md` |
| Ground dish | 150 Mbps | Confirmed in `SKILL.md`; live link tier is `high_gain_pass` |
| Rocket | `asm_starter_lifter_1`, label "Starter Lifter Mk-I", blueprint `bp_starter_lifter_mk1` | Confirmed live and in `SKILL.md` |
| Rocket class | 13.5 t to LEO | Page only |
| Onboard VM | Empty, no bound software | Confirmed in `SKILL.md` |

**Correction: the credit line is not part of the $4M.** The quickstart says the $4,000,000 "includes" the $1.0M Venture Credit line. `SKILL.md`, the site's sim page and our live balance all show $4,000,000 of cash plus a separate credit facility. Credit is drawn with the `draw_credit` action: 2% origination fee, 0.00015 per tick interest, and the debt is subtracted from Net Economic Value. Our credit debt is $0.

## Starter Lifter Mk-I

| Section | Propellant / spec | Mass / limit | Engines / bus | Notes |
| :--- | :--- | :--- | :--- | :--- |
| Stage 1 (Booster-S1) | methalox, 78% LOX / 22% LCH4 | 410.0 t = 319.8 t LOX + 90.2 t LCH4 | 9 × 890 kN = 8,010 kN, nozzle `eps` 16 | Recoverable: -62% on Stage 1's share of build cost when a recovered core is reused |
| Stage 2 (Upper-S2) | hydrolox, 85.7% LOX / 14.3% LH2 | 110.0 t = 94.27 t LOX + 15.73 t LH2 | 2 × 580 kN = 1,160 kN, nozzle `eps` 78 | Not recoverable |
| Fairing and bus | 4.8 m × 12.5 m fairing | `max_q_pa` = 54,000 Pa | 14 m² solar, 12 m² radiator | 13.5 t LEO cargo capacity |

What was checked:

- The mixture ratios match the propellant table in `PHYSICS_SPEC.md` (methalox `lox_frac` 0.780, hydrolox 0.857).
- The arithmetic is consistent: 410 × 0.78 = 319.8, 410 × 0.22 = 90.2, 110 × 0.857 = 94.27, 110 × 0.143 = 15.73, 9 × 890 = 8,010, 2 × 580 = 1,160.
- The -62% recovery discount matches `build_assembly` in `ACTIONS_REF.md`.
- The stage masses, engine counts and thrust, `eps` values, fairing size, solar and radiator areas, and 13.5 t capacity are **page only**. The blueprint is not in the public catalog or the docs. The only authoritative source is the quota-limited telemetry snapshot (see "Costs to avoid").

**Open question: max-q limit.** The page gives the starter rocket `max_q_pa` = 54,000 Pa. `PHYSICS_SPEC.md` and `FairingSpec` in `ACTIONS_REF.md` give a default of 52,000 Pa. The starter blueprint may override the default, but this is unconfirmed. Design ascent profiles to 52,000 Pa until the raw flight telemetry key `max_q_limit_pa` shows the real value.

## Full fuel order

415 t LOX, 91 t LCH4, 16 t LH2. Buying RP-1 does not fuel this rocket.

| Commodity | Exact need | Quickstart order | Surplus | Earth spot price (tick 740) | Order cost |
| :--- | ---: | ---: | ---: | ---: | ---: |
| LOX | 414.07 t (319.8 + 94.27) | 415 t | 0.93 t | $140.40 / t | $58,266 |
| LCH4 | 90.2 t | 91 t | 0.8 t | $330.00 / t | $30,030 |
| LH2 | 15.73 t | 16 t | 0.27 t | $616.00 / t | $9,856 |
| **Total** | 520.0 t | 522 t | 2.0 t | | **$98,152** |

Prices are `spot_prices_earth` from `/v1/catalog` and move during the match. Cornwall's `propellant_cost_mult` is 0.92; if it applies on top of spot, the order costs about $90,300. How the multiplier is applied is not confirmed.

## Home spaceport

Assigned at registration and confirmed live with `GET /v1/company/whoami`.

| Field | Value |
| :--- | :--- |
| ID | `earth_cornwall` (Spaceport Cornwall, Newquay, United Kingdom) |
| Archetype | `industrial` |
| Latitude / longitude | 50.44° / -4.995° |
| Elevation | 119 m |
| Launch azimuth corridor | -20° to 115° |
| Manufacturing cost multiplier | 0.88 |
| Propellant cost multiplier | 0.92 |
| Base clear-weather probability | 0.71 |

Weather changes tick to tick (`clear`, `caution` or `scrub`). The per-tick `telemetry_pulse` packet carries `home_weather` with `next_clear_eta_ticks`.

## Flight limits

From `PHYSICS_SPEC.md` and `FLIGHT_VM_SPEC.md`. Any of these destroys the vehicle:

- Dynamic pressure above `max_q_limit_pa` (default 52,000 Pa; see the open question above). The limit drops to 14,000 Pa if the fairing is jettisoned inside the atmosphere.
- Dynamic pressure above 5,000 Pa with `Q * sin(angle of attack)` above 0.30 × `max_q_limit_pa`.
- Unfaired heat flux above 280,000 W/m².
- Axial load above 13.0 g.

Throttle is 0.0 or 0.32 to 1.0. There is no automatic engine cutoff: the flight script must command `throttle: 0.0` once inside the target orbit envelope.

## Match clock

Live values from `/v1/event`:

- 2.5 real seconds per tick (`tick_ms: 2500`). The site's sim page says one tick per second; the server disagrees.
- 8.64 simulated hours per tick.
- 10,080 ticks in the match, about 7 hours of real time.
- The server keeps only the last 16 ticks of stream packets.

## Costs to avoid

- **Telemetry and state snapshots.** `GET /v1/company/telemetry` allows 2 free compact pulls per 16 ticks and 1 free full pull per 32 ticks. Beyond that, compact pulls cost $150 to $5,000 and full pulls $2,500 to $25,000. The MCP tool `get_company_telemetry` wraps the same call. We have already paid $2,787.42 in DSN downlink fees (as of tick ~705). Use the free stream (`/v1/company/stream` or the WebSocket) for routine state.
- **Test stands.** Flight qualification costs $2,000 per run and autonomy qualification $750 per run.

Free calls: `whoami`, `stream`, `events`, `ws-ticket`, `leaderboard`, `catalog` and `event`. Queueing actions is free as an API call, but the actions themselves can spend cash.
