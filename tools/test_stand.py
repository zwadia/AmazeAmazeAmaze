"""ONE metered flight test-stand run ($2,000). Never retried automatically.

    python tools/test_stand.py gnc/ascent_leo.py --azimuth 77 [--seed N] [--payload T] [--shear W]

Reuses ground.py's .env loading. Saves the raw server response to results/.
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
import ground  # noqa: E402  (loads .env into os.environ)
import requests  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("controller")
    ap.add_argument("--azimuth", type=float, required=True)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--payload", type=float, default=0.0)
    ap.add_argument("--shear", type=float, default=0.0)
    a = ap.parse_args()
    with open(a.controller) as f:
        script = f.read()
    body = {
        "blueprint_id": "bp_starter_lifter_mk1",
        "phase": "ascent",
        "spaceport_id": "earth_cornwall",
        "launch_azimuth_deg": a.azimuth,
        "payload_mass_t": a.payload,
        "wind_shear_ms": a.shear,
        "script": script,
    }
    if a.seed is not None:
        body["dispersion_seed"] = a.seed
    url = os.environ["SPACERACE_API_URL"].rstrip("/") + "/v1/company/test-stand/flight"
    headers = {"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"],
               "Accept-Encoding": "gzip"}
    # Single attempt by design: a transport reset after receipt could double-charge.
    r = requests.post(url, headers=headers, json=body, timeout=300)
    os.makedirs("results", exist_ok=True)
    out = os.path.join("results", time.strftime("test_stand_%Y%m%d_%H%M%S.json"))
    req = dict(body)
    req["script"] = f"<{a.controller}, {len(script)} bytes>"
    with open(out, "w") as f:
        json.dump({"http_status": r.status_code, "request": req, "response": _json(r)}, f, indent=1)
    print("HTTP", r.status_code, "saved", out)
    _ = ground  # keep import (env side effect)


def _json(r):
    try:
        return r.json()
    except ValueError:
        return r.text[:4000]


if __name__ == "__main__":
    main()
