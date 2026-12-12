# AmazeAmazeAmaze

Team AmazeAmazeAmaze: Space Race agents for the Systems of Intelligence hackathon (2026-12-12).

## Setup

1. Copy `.env.example` to `.env` and paste in the team token. The token is shared privately between teammates and must never be committed.
2. Load it into your shell:

   ```bash
   set -a && . ./.env && set +a
   ```

3. Check that the token works:

   ```bash
   curl -fsSL -H "Authorization: Bearer $SPACERACE_API_TOKEN" \
     "$SPACERACE_API_URL/v1/company/whoami" | jq '{company_id, cash_usd, home_spaceport_id}'
   ```

## Azure access for agents

See [`docs/azure-hack-rg.md`](docs/azure-hack-rg.md) for the services that agents can create in `hack-rg`, the roles they hold, and the services that are still blocked. Agent rules are in [`AGENTS.md`](AGENTS.md).

## Our company

- Company: AmazeAmazeAmaze (`co-36922`)
- Home spaceport: `earth_cornwall` (Spaceport Cornwall, latitude 50.44°, launch azimuth corridor -20° to 115°)
- Starting cash: $4,000,000
- Starting hardware, limits and costs to avoid: [docs/starting-hardware.md](docs/starting-hardware.md)

## Local ascent simulator (quickstart Step 04)

`sim/ascent.py` is a local copy of the server's 0.5 s polar RK4 ascent engine, written from `spacerace-docs/PHYSICS_SPEC.md` section 4. It flies `flight_sw/ascent_v1.py`, our `step(telem, mem)` ascent controller for the Starter Lifter Mk-I. Everything here runs offline and costs nothing in the match. It needs Python 3.11+ and no packages.

```bash
python3 tools/lint_vm.py flight_sw/ascent_v1.py step          # VM grammar check, prints OK
python3 tools/sim_ascent.py flight_sw/ascent_v1.py            # nominal flight, event timeline
python3 tools/sim_ascent.py flight_sw/ascent_v1.py --trace 30 # plus a state table every 30 s
python3 tools/sim_ascent.py flight_sw/ascent_v1.py --seeds 50 # dispersion sweep, payloads 0 and 13.5 t
python3 -m unittest                                           # tests
```

`tools/sim_ascent.py --help` lists the flags for payload, azimuth, wind, max-Q limit, target altitude, and fairing and bus mass. The sweep exits non-zero if any flight fails.

A local pass is not a server pass. The flight stand (`POST /v1/company/test-stand/flight`, $2,000 per run) has not been run against this controller. These assumptions need checking against it:

- **Vehicle figures.** Stage propellant, engine count, thrust, nozzle ratio and fairing size come from the quickstart page; the blueprint is not in the public catalog. 890 kN and 580 kN are taken as vacuum thrust per engine.
- **Dry masses.** Stage dry masses come from the spec's dry-mass floor (Stage 1 31.63 t, Stage 2 9.99 t). Fairing and bus mass are unpublished and default to 0; use `--fairing-mass` and `--bus-mass` to vary them.
- **Max-Q limit.** Simulated at 52,000 Pa, the docs default. The quickstart page says 54,000 Pa for this rocket.
- **Target altitude.** 220 km, Earth's parking altitude. What the server puts in `target_alt_m` for a real launch is unconfirmed. The controller inserts at the target clamped to 200-260 km.
- **Dispersion seeds.** The ranges are the spec's, drawn with a local random generator, so local seed 7 is not server seed 7. Live wind shear is drawn from 0-30 m/s per seed.
- **Engine behaviour the spec leaves open.** Load is (thrust + drag) / weight. Stage separation happens only on command and the next stage lights in the same step. Drag keeps the fairing geometry after jettison. Throttle below 0.01 is engine-off. A flight times out at 1,800 s. `v_rel_tangential_ms` excludes wind. The VM's ops and memory budgets are not emulated.
- **Linter strictness.** `sim/vm.py` rejects anything the VM spec does not list (tuples, slices, keyword arguments, list methods), so it may refuse scripts the server would accept.

## Links

- Event site and quickstart: https://mntnview-hack.durableintel.com/quickstart
- Match server API: https://space-race.durableintel.com
- API docs index: https://space-race.durableintel.com/docs

## Ground rules

- The team is already registered. Do not call `POST /v1/register` again: the server allows duplicate names, so a second call creates a second company.
- `.env` and `.mcp.json` hold the team token and are gitignored. Keep the token out of commits, issues and public channels.
