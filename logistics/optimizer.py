"""Risk-adjusted mission selection for AmazeAmazeAmaze.

Advisory only: never sends simulator actions.
"""
from dataclasses import dataclass
from math import exp, isfinite

G0 = 9.80665


def propellant_required(final_mass_kg, delta_v_ms, isp_s):
    if final_mass_kg <= 0 or delta_v_ms < 0 or isp_s <= 0:
        raise ValueError("Invalid propulsion parameters")
    return final_mass_kg * (
        exp(delta_v_ms / (G0 * isp_s)) - 1
    )


@dataclass
class Mission:
    name: str
    cost: float
    revenue: float
    success_probability: float
    duration_ticks: int
    payload_t: float
    payload_limit_t: float
    qualified: bool = False
    failure_recovery: float = 0.0

    @property
    def expected_value(self):
        p = self.success_probability
        return (
            p * self.revenue
            + (1 - p) * self.failure_recovery
            - self.cost
        )

    @property
    def break_even_probability(self):
        upside = self.revenue - self.failure_recovery
        if upside <= 0:
            return float("inf")
        return max(
            0, (self.cost - self.failure_recovery) / upside
        )

    def blockers(self, cash, reserve, ticks_left):
        problems = []
        values = [
            self.cost, self.revenue,
            self.payload_t, self.payload_limit_t,
            self.failure_recovery
        ]
        if any(not isfinite(x) or x < 0 for x in values):
            problems.append("Invalid mission inputs")
        if not self.qualified:
            problems.append("Mission not qualified")
        if self.payload_t > self.payload_limit_t:
            problems.append("Payload exceeds capacity")
        if self.cost > cash - reserve:
            problems.append("Insufficient available capital")
        if not 0 < self.duration_ticks <= ticks_left:
            problems.append("Insufficient mission time")
        if not 0 <= self.success_probability <= 1:
            problems.append("Invalid probability")
        if self.expected_value <= 0:
            problems.append("Nonpositive expected return")
        return problems


def rank_missions(missions, cash, reserve, ticks_left):
    feasible = [
        m for m in missions
        if not m.blockers(cash, reserve, ticks_left)
    ]
    return sorted(
        feasible,
        key=lambda m: m.expected_value,
        reverse=True
    )
