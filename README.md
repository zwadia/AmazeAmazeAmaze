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

## Autonomous agent (Fable-led)

`agent/` is a persistent daemon that runs our strategy without anyone watching. Its strategic decisions are made by Claude Fable 5.2 (`claude-fable-5-2`); everything it sends goes through a guarded sender.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m agent.run            # dry run: decides and logs, sends nothing
.venv/bin/python -m agent.run --live     # really sends actions to the game
.venv/bin/python -m unittest             # guardrail tests (plus the simulator's)
```

- **Status page:** http://localhost:8787/ (and `/status.json`): tick, cash, value and rank, assemblies, launch-rule readings, every decision with its reason, and the action ledger.
- **Kill switch:** `touch agent/STOP` and nothing more is sent. Remove the file to resume.
- **Credentials:** read from `.env` (`SPACERACE_API_URL`, `SPACERACE_API_TOKEN`, `ANTHROPIC_API_KEY`); never logged.
- **Settings:** defaults are in `agent/config.py`; override any of them in `agent/config.json` (not committed).

How it is put together:

| Piece | File | What it does |
| :--- | :--- | :--- |
| Recorder | `agent/recorder.py` | Polls the free stream cursor every 2 s and stores every packet in SQLite. Never calls the paid snapshot endpoints. |
| World reader | `agent/world.py` | Every 30 s reads the free public endpoints and builds one compact state summary. |
| Guarded sender | `agent/sender.py` | The only path to the game. Checks every batch against the guardrails, then sends it (live) or logs it (dry run). |
| Strategist | `agent/strategist.py` | Wakes every 75 s and on receipts, failures, flight results and new contracts. One Claude tool-use conversation per wake, ending in a logged decision. |
| Playbook | `agent/playbook.md` | The strategy the strategist follows, from `docs/strategy.html`. |
| Status page | `agent/status.py` | Read-only page for the team and the judges. |

Guardrails (defaults):

| Guardrail | Default |
| :--- | :--- |
| Cash floor | Below $2,500,000 everything is refused except selling, repaying credit, cancelling, `set_policy` and `scrap_assembly` |
| Never allowed | `draw_credit`, `send_comms`, `set_trusted_peers`, any `delete_*`, transfers to other companies, `weather_override` |
| Earth launches | At most 2 per 600 ticks, only in clear weather, and never empty (a kit or cargo must be aboard) |
| Market buys | Only at `earth`, at most 600 t per batch |
| Factory inputs | No purchase of `refined_rare`, `silicon` or `water_ice` until `reentry_qualified` is set to true |
| Contracts we propose | At most $15,000 each and $40,000 in total |
| Flight-stand runs | At most 3 in total, one at a time, never retried |
| One controller at a time | In live mode, holds while receipts show actions this agent did not send in the last 60 ticks (`allow_shared_control` overrides) |

A batch is all-or-nothing: one refused action refuses the whole batch. Execution is confirmed only from `action_receipt` packets, never from the HTTP response.

**Mission ranking.** On every wake the agent ranks candidate missions (compute satellite, power satellite, zero-g factory flight) by expected added value by the end of the match, from live prices, and shows the table on the status page. The ranking and its blockers come from `logistics/optimizer.py`, the decision engine by Catalina Buttz (branch `catalina/logistics-optimization`, copied here unchanged). The assumptions it needs (lead time, survival chance, future-price factor, flight cost) are in `agent/config.py`. A JSON file at `decision/ranked_missions.json`, `logistics/ranked_missions.json` or `agent/mission_ranking.json` is also passed to the strategist, as `mission_ranking_from_file`.

The recorder and API client build on `ground.py` by Anudeep Gumpula (branch `anudeep/recorder`). The ascent controller in `agent/flight_sw/` and the on-orbit site program in `agent/site_sw/` are his, from branch `gnc/ascent-leo-v2`.

## Links

- Event site and quickstart: https://mntnview-hack.durableintel.com/quickstart
- Match server API: https://space-race.durableintel.com
- API docs index: https://space-race.durableintel.com/docs

## Ground rules

- The team is already registered. Do not call `POST /v1/register` again: the server allows duplicate names, so a second call creates a second company.
- `.env` and `.mcp.json` hold the team token and are gitignored. Keep the token out of commits, issues and public channels.
