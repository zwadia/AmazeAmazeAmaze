"""Write the launch action batches to actions/ (does NOT send anything).

    python tools/build_flight_actions.py gnc/ascent_leo.py

Send each batch only after approval, in order, waiting for every action_receipt (ok: true):
    python ground.py send actions/01_buy_propellant_and_upload.json <idempotency-key>
    python ground.py send actions/02_refuel_and_bind.json <idempotency-key>
    python ground.py send actions/03_launch.json <idempotency-key>   # only when weather is clear
"""
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASM = "asm_starter_lifter_1"
HUB = "earth_cornwall"
PROGRAM = "ascent_leo_v2"
AZIMUTH = 77.0
# Stoichiometric split from /docs/physics: methalox 78% lox, hydrolox 85.7% lox.
S1_PROP, S2_PROP = 410.0, 110.0
LOX = round(S1_PROP * 0.78 + S2_PROP * 0.857, 2)   # 414.07
LCH4 = round(S1_PROP * 0.22, 2)                    # 90.20
LH2 = round(S2_PROP * 0.143, 2)                    # 15.73


def main():
    src_path = sys.argv[1] if len(sys.argv) > 1 else "gnc/ascent_leo.py"
    with open(os.path.join(ROOT, src_path)) as f:
        source = f.read()
    batches = {
        "01_buy_propellant_and_upload.json": [
            {"kind": "spot_trade", "node_id": HUB, "commodity": "lox", "delta_tonnes": LOX},
            {"kind": "spot_trade", "node_id": HUB, "commodity": "lch4", "delta_tonnes": LCH4},
            {"kind": "spot_trade", "node_id": HUB, "commodity": "lh2", "delta_tonnes": LH2},
            {"kind": "upload_flight_software", "name": PROGRAM, "phase": "ascent", "source": source},
        ],
        "02_refuel_and_bind.json": [
            {"kind": "refuel_assembly", "assembly_id": ASM,
             "lox_tonnes": LOX, "lch4_tonnes": LCH4, "lh2_tonnes": LH2},
            {"kind": "bind_flight_software", "assembly_id": ASM, "phase": "ascent", "program_id": PROGRAM},
        ],
        "03_launch.json": [
            {"kind": "launch_transit", "assembly_id": ASM, "destination_node": "leo_return",
             "launch_azimuth_deg": AZIMUTH, "weather_override": False},
        ],
    }
    out_dir = os.path.join(ROOT, "actions")
    os.makedirs(out_dir, exist_ok=True)
    for name, actions in batches.items():
        with open(os.path.join(out_dir, name), "w") as f:
            json.dump({"actions": actions}, f, indent=1)
        print("wrote actions/" + name, f"({len(actions)} actions)")
    print("source sha256", hashlib.sha256(source.encode()).hexdigest()[:16], f"{len(source.encode())} bytes")


if __name__ == "__main__":
    main()
