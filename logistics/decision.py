"""Mission decision interface. Advisory only."""
import json
import sys
from dataclasses import asdict
from math import isfinite
from logistics.optimizer import Mission


def decide(missions, cash, reserve, ticks_left):
    if not all(isfinite(x) and x >= 0 for x in
               (cash, reserve, ticks_left)):
        raise ValueError("Invalid company state")

    results = []
    for mission in missions:
        blockers = mission.blockers(cash, reserve, ticks_left)
        results.append({
            "mission": mission.name,
            "expected_value_usd": mission.expected_value,
            "cost_usd": mission.cost,
            "duration_ticks": mission.duration_ticks,
            "eligible": not blockers,
            "blockers": blockers
        })

    results.sort(
        key=lambda r: (r["eligible"], r["expected_value_usd"]),
        reverse=True
    )
    eligible = [r for r in results if r["eligible"]]

    return {
        "recommendation": eligible[0]["mission"] if eligible else "HOLD",
        "cash_usd": cash,
        "reserve_usd": reserve,
        "ticks_remaining": ticks_left,
        "evaluations": results,
        "execution_authorized": False
    }


def main():
    with open(sys.argv[1]) as f:
        data = json.load(f)
    missions = [Mission(**m) for m in data["missions"]]
    result = decide(
        missions, data["cash"], data["reserve"],
        data["ticks_left"]
    )
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
