"""Space Race recorder and command sender.

Setup:  pip install requests websockets
        put SPACERACE_API_URL and SPACERACE_API_TOKEN in .env
Use:    python ground.py whoami
        python ground.py record              (leave running)
        python ground.py send actions.json my-unique-key
        python ground.py tail
"""
import asyncio, json, os, sqlite3, sys

import requests
import websockets

DB = "spacerace.db"

# Load .env from the current folder; variables already set in the shell win.
if os.path.exists(".env"):
    with open(".env") as f:
        for line in f:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"'))


def api(method, path, **kw):
    url = os.environ["SPACERACE_API_URL"].rstrip("/") + path
    headers = {"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"]}
    r = requests.request(method, url, headers=headers, timeout=10, **kw)
    if not r.ok:
        raise RuntimeError(f"{r.status_code} {path}: {r.text[:500]}")
    return r.json()


def open_db():
    db = sqlite3.connect(DB, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE IF NOT EXISTS packets (epoch TEXT, seq INTEGER, tick INTEGER,"
               " kind TEXT, data TEXT, PRIMARY KEY (epoch, seq))")
    return db


def save(db, epoch, p):
    cur = db.execute("INSERT OR IGNORE INTO packets VALUES (?,?,?,?,?)",
                     (epoch, p["seq"], p.get("tick"), p["kind"], json.dumps(p.get("data"))))
    db.commit()
    if cur.rowcount and p["kind"] != "telemetry_pulse":
        print(p["seq"], p["kind"], json.dumps(p.get("data"))[:300], flush=True)


def last_seq(db, epoch):
    return db.execute("SELECT COALESCE(MAX(seq),0) FROM packets WHERE epoch=?", (epoch,)).fetchone()[0]


def backfill(db, epoch, after):
    while True:
        page = api("GET", "/v1/company/stream", params={"after_seq": after, "limit": 1000})
        for p in page["packets"]:
            save(db, str(page["stream_epoch"]), p)
            after = p["seq"]
        if not page.get("has_more") or not page["packets"]:
            return


async def record():
    db = open_db()
    delays = [0.5, 1, 2, 5]
    fails = 0
    while True:
        try:
            ticket = (await asyncio.to_thread(api, "POST", "/v1/company/ws-ticket"))["ticket"]
            base = os.environ["SPACERACE_API_URL"].rstrip("/").replace("http", "ws", 1)
            async with websockets.connect(f"{base}/ws/company/stream?ticket={ticket}", max_size=None) as ws:
                hello = json.loads(await ws.recv())
                epoch = str(hello["stream_epoch"])
                print("connected, tick", hello.get("current_tick"), flush=True)
                # The server replays retained packets; this covers anything it skips.
                backfill(db, epoch, last_seq(db, epoch))
                fails = 0
                async for raw in ws:
                    msg = json.loads(raw)
                    if msg.get("kind") == "stream_lagged":
                        backfill(db, epoch, last_seq(db, epoch))
                    elif "seq" in msg:
                        save(db, epoch, msg)
        except Exception as e:
            print("reconnecting:", e, flush=True)
        await asyncio.sleep(delays[min(fails, 3)])
        fails += 1


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "whoami":
        print(json.dumps(api("GET", "/v1/company/whoami"), indent=2))
    elif cmd == "record":
        asyncio.run(record())
    elif cmd == "send" and len(sys.argv) == 4:
        with open(sys.argv[2]) as f:
            body = json.load(f)
        body = {"actions": body} if isinstance(body, list) else body
        body["idempotency_key"] = sys.argv[3]
        print(api("POST", "/v1/company/actions", json=body))
    elif cmd == "tail":
        rows = open_db().execute("SELECT seq,tick,kind,data FROM packets ORDER BY rowid DESC LIMIT 20")
        for row in reversed(rows.fetchall()):
            print(row[0], row[1], row[2], row[3][:300])
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
