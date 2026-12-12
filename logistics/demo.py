"""Illustrative mission selection demo; not live data."""
import json
from logistics.optimizer import Mission
from logistics.physics import biopharma_budget
from logistics.decision import decide


def main():
    budget = biopharma_budget(
        13.5, 6, 14,
        deorbit_fuel_t=0.5,
        other_cost=100000
    )

    missions = [
        Mission(
            "Biopharma return",
            budget["cost_usd"],
            budget["revenue_usd"],
            0.8, 1000, 13.5, 13.5, False
        ),
        Mission(
            "Power satellite",
            500000, 1800000,
            0.7, 3000, 11.6, 13.5, False
        ),
        Mission(
            "Earth return contract",
            400000, 900000,
            0.8, 800, 12, 13.5, False
        )
    ]

    result = decide(missions, 3880000, 1000000, 6377)
    assert result["recommendation"] == "HOLD"
    print("UNQUALIFIED SCENARIO: HOLD")

    missions[2].qualified = True
    result = decide(missions, 3880000, 1000000, 6377)
    assert result["recommendation"] == "Earth return contract"
    print("HYPOTHETICAL QUALIFIED SCENARIO:")
    print(json.dumps(result, indent=2))
    print("PASS: Integrated decision engine")


if __name__ == "__main__":
    main()
