# Physics-informed logistics and mission optimization

Contributor: Catalina / blueoceandata

## Run alongside the team recorder

From the repository root:

    python3 -m logistics.live

Reads live company cash, debt, simulation time,
power revenue, weather and command queue from spacerace.db.

## Evaluate candidate missions

    python3 -m logistics.live mission_plan.json

The JSON input contains a reserve and a missions list.
Each mission uses the fields defined in optimizer.Mission.

## Reproduce the demonstration

    python3 -m logistics.demo

## Architecture

- optimizer.py: constrained expected-value mission ranking
- physics.py: orbital mechanics and return-cargo economics
- state_reader.py: read-only recorder database integration
- decision.py: explainable recommendations and HOLD fallback
- live.py: live company telemetry integration
- demo.py: illustrative integration tests

## Validation and limitations

Live telemetry ingestion successfully tested during the match.
Initial mission ranking and database tests passed.
Market and contract mapping remain pending.
Mission-specific qualification and probabilities require
verified inputs. Expected cash contribution approximates
incremental economic value, not the full simulator score.
Telemetry freshness must be checked before execution.

Advisory only. No action submissions, paid snapshots,
or additional simulator API calls.
