"""Conventional orbital mechanics and payload constraints."""
from math import sqrt, exp, pi

G0 = 9.80665
EARTH_MU = 3.986004418e14
EARTH_RADIUS = 6371000.0


def hohmann_transfer(r1, r2, mu=EARTH_MU):
    """Circular, coplanar, impulsive transfer."""
    if min(r1, r2, mu) <= 0:
        raise ValueError("Invalid orbital parameters")
    a = (r1 + r2) / 2
    dv1 = abs(sqrt(mu * (2/r1 - 1/a)) - sqrt(mu/r1))
    dv2 = abs(sqrt(mu/r2) - sqrt(mu * (2/r2 - 1/a)))
    return dv1 + dv2, pi * sqrt(a**3 / mu)


def deorbit_delta_v(altitude_m, perigee_m=30000):
    r1 = EARTH_RADIUS + altitude_m
    r2 = EARTH_RADIUS + perigee_m
    if not 0 <= perigee_m < altitude_m:
        raise ValueError("Invalid deorbit geometry")
    a = (r1 + r2) / 2
    return sqrt(EARTH_MU/r1) - sqrt(
        EARTH_MU * (2/r1 - 1/a)
    )


def biopharma_budget(
    payload_limit_t, capsule_t, return_limit_t,
    deorbit_fuel_t=0, price_per_t=241800,
    input_cost_per_t=176000/13.5,
    launch_cost=298700, other_cost=0
):
    values = [
        payload_limit_t, capsule_t, return_limit_t,
        deorbit_fuel_t, price_per_t, input_cost_per_t,
        launch_cost, other_cost
    ]
    if any(x < 0 for x in values):
        raise ValueError("Negative mass or cost")
    overhead = capsule_t + deorbit_fuel_t
    ascent_capacity = max(0, payload_limit_t - overhead)
    landing_capacity = max(0, return_limit_t - overhead)
    yield_fraction = 4.86 / 13.5
    inputs = min(
        ascent_capacity, landing_capacity / yield_fraction
    )
    product = inputs * yield_fraction
    revenue = product * price_per_t
    cost = inputs * input_cost_per_t + launch_cost + other_cost
    return {
        "feedstock_t": round(inputs, 3),
        "product_t": round(product, 3),
        "revenue_usd": round(revenue, 2),
        "cost_usd": round(cost, 2),
        "gross_margin_usd": round(revenue-cost, 2),
        "break_even_probability": round(cost/revenue, 4)
        if revenue > 0 else None
    }


if __name__ == "__main__":
    import json
    for mass in [2, 4, 6, 8]:
        print("Hypothetical capsule mass:", mass, "t")
        print(json.dumps(
            biopharma_budget(13.5, mass, 14),
            indent=2
        ))
