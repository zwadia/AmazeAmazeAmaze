"""Send ONE action batch via `ground.py send`, then wait for its action receipts.

    python tools/send_and_confirm.py actions/01_buy_propellant_and_upload.json <idempotency-key>

Exits 0 only if every action in the batch gets an `action_receipt` with ok: true.
Exits 1 on any failed receipt, on a timeout, or if the batch was deduplicated.
Receipts are read from the free GET /v1/company/stream cursor.
"""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)
import ground  # noqa: E402


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # receipts contain non-ASCII (e.g. "Δv")
    path, key = sys.argv[1], sys.argv[2]
    timeout_s = float(sys.argv[3]) if len(sys.argv) > 3 else 120.0
    with open(path) as f:
        n = len(json.load(f)["actions"])
    after = ground.api("GET", "/v1/company/stream", params={"after_seq": 0, "limit": 1})["latest_seq"]
    out = subprocess.run([sys.executable, "ground.py", "send", path, key], capture_output=True, text=True)
    print("send:", out.stdout.strip() or out.stderr.strip()[-500:])
    if out.returncode != 0 or "'queued': %d" % n not in out.stdout:
        print(f"STOP: expected queued={n}")
        sys.exit(1)
    receipts = []
    t0 = time.time()
    while len(receipts) < n and time.time() - t0 < timeout_s:
        time.sleep(2.0)
        page = ground.api("GET", "/v1/company/stream", params={"after_seq": after, "limit": 1000})
        for p in page["packets"]:
            after = max(after, p["seq"])
            if p["kind"] == "action_receipt":
                receipts.append(p)
                d = p["data"]
                print(f"  receipt seq {p['seq']} tick {p['tick']} ok={d.get('ok')} "
                      f"created={d.get('created_id')} :: {d.get('summary')}")
            elif p["kind"] == "event":
                print(f"  event tick {p['tick']}: {json.dumps(p['data'])[:300]}")
    if len(receipts) < n:
        print(f"STOP: only {len(receipts)}/{n} receipts after {timeout_s:.0f}s")
        sys.exit(1)
    if not all(r["data"].get("ok") for r in receipts):
        print("STOP: a receipt reported failure")
        sys.exit(1)
    print(f"OK: {n}/{n} receipts ok")


if __name__ == "__main__":
    main()
