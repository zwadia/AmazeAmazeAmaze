"""Live company state and advisory mission selection."""
import json
import sys
from logistics.state_reader import StateReader
from logistics.optimizer import Mission
from logistics.decision import decide

END_TICK = 10080


def company_state(path="spacerace.db"):
    packet = StateReader(path).latest("telemetry_pulse")
    if not packet:
        raise RuntimeError("No recorded telemetry")
    data = packet["data"]
    return {
        "tick": data["tick"],
        "cash": data["cash"],
        "credit_debt": data["credit_debt"],
        "ticks_left": max(0, END_TICK-data["tick"]),
        "power_revenue": data.get("beamed_power_revenue_usd"),
        "compute_revenue": data.get("orbital_compute_revenue_usd"),
        "weather": data.get("home_weather"),
        "command_queue": data.get("command_queue_len")
    }


def main():
    state = company_state()
    output = {
        "source": "recorded telemetry_pulse",
        "state": state,
        "execution_authorized": False
    }
    if len(sys.argv) > 1:
        with open(sys.argv[1]) as f:
            plan = json.load(f)
        missions = [Mission(**m) for m in plan["missions"]]
        output["decision"] = decide(
            missions,
            state["cash"],
            plan["reserve"],
            state["ticks_left"]
        )
    else:
        output["status"] = "Live state available; mission inputs required"
    print(json.dumps(output, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
