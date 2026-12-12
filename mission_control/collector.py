"""Read-only collector for the mission control dashboard.

Polls free GET endpoints of the Space Race server and the Azure control plane
for the FreeHand job, and stores everything in SQLite (WAL) under
mission_control/data/. It never sends an action to the game: every request to
the game server is a GET, and the paid snapshot endpoints
(/v1/company/telemetry, /v1/company/state) are never called.

HTTPS goes through `curl -sS -m 20` because Python's own TLS verification
fails against this server on this machine. The bearer header is passed to curl
on stdin (`-H @-`), never in argv, a URL or a log line.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
DB_PATH = DATA_DIR / "mission_control.db"
ENV_PATH = Path("/Users/zubinwadia/AmazeAmazeAmaze/.env")
HISTORY_DIR = Path("/Users/zubinwadia/.claude/jobs/21bd7d63/tmp/watch")

COMPANY_ID = "co-36922"
AZ_SUBSCRIPTION = "SOP1"
AZ_RG = "hack-rg"
AZ_JOB = "sol-aaa-freehand"
AZ_API = "2024-10-02-preview"
AZ_LOG_HOST = "https://westus3.azurecontainerapps.dev"

STREAM_EVERY_S = 5
SLOW_EVERY_S = 30
AGENT_EVERY_S = 20


# --------------------------------------------------------------------------
# Secrets


def load_env(path: Path = ENV_PATH) -> dict[str, str]:
    env: dict[str, str] = {}
    try:
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    except OSError:
        pass
    for k in ("SPACERACE_API_URL", "SPACERACE_API_TOKEN"):
        if not env.get(k) and os.environ.get(k):
            env[k] = os.environ[k]
    return env


_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"\bsr-[A-Za-z0-9_\-]{6,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-~+/=]{12,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]*"),
    re.compile(r"(?i)((?:token|api[_-]?key|secret|password|authorization)[\"']?\s*[:=]\s*[\"']?)[^\s\"',}]{8,}"),
    re.compile(r"\b[A-Za-z0-9_\-]{48,}\b"),
]
_LITERAL_SECRETS: list[str] = []


def mask(text: str) -> str:
    for s in _LITERAL_SECRETS:
        if s:
            text = text.replace(s, "[masked]")
    for pat in _SECRET_PATTERNS:
        if pat.groups:
            text = pat.sub(lambda m: m.group(1) + "[masked]", text)
        else:
            text = pat.sub("[masked]", text)
    return text


# --------------------------------------------------------------------------
# HTTP via curl


class FetchError(RuntimeError):
    pass


def curl_get(url: str, bearer: str | None = None, timeout: int = 20) -> str:
    """GET a URL with curl. The bearer token, if any, goes on stdin."""
    cmd = ["curl", "-sS", "-m", str(timeout), "--fail-with-body"]
    stdin = None
    if bearer:
        cmd += ["-H", "@-"]
        stdin = f"Authorization: Bearer {bearer}\n"
    cmd.append(url)
    r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout + 10)
    if r.returncode != 0:
        raise FetchError(mask(f"curl exit {r.returncode}: {(r.stderr or r.stdout)[:300]}"))
    return r.stdout


def curl_json(url: str, bearer: str | None = None) -> dict:
    out = curl_get(url, bearer)
    try:
        return json.loads(out)
    except json.JSONDecodeError as e:
        raise FetchError(f"bad JSON from {url.split('?')[0]}: {e}") from e


def az_json(*args: str, timeout: int = 60) -> dict:
    r = subprocess.run(["az", *args, "-o", "json"], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise FetchError(mask(f"az failed: {r.stderr.strip()[:300]}"))
    return json.loads(r.stdout or "null")


# --------------------------------------------------------------------------
# Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS packets (
    key  TEXT PRIMARY KEY,
    seq  INTEGER,
    tick INTEGER,
    kind TEXT,
    data TEXT,
    src  TEXT
);
CREATE INDEX IF NOT EXISTS packets_tick ON packets(tick);
CREATE INDEX IF NOT EXISTS packets_kind ON packets(kind, tick);
CREATE TABLE IF NOT EXISTS pulses (
    tick INTEGER PRIMARY KEY,
    cash REAL,
    beamed REAL,
    compute REAL,
    debt REAL,
    in_transit INTEGER,
    queue INTEGER,
    clearance TEXT,
    wind REAL,
    assemblies TEXT,
    src TEXT
);
CREATE TABLE IF NOT EXISTS leaderboard (
    ts REAL PRIMARY KEY,
    tick INTEGER,
    rank INTEGER,
    nev REAL,
    cash REAL,
    fleet_value REAL,
    offearth REAL,
    us TEXT,
    top TEXT
);
CREATE TABLE IF NOT EXISTS macro (
    ts REAL PRIMARY KEY,
    tick INTEGER,
    power_price REAL,
    power_sat REAL,
    power_supply REAL,
    power_demand REAL,
    compute_price REAL,
    compute_sat REAL,
    compute_supply REAL,
    compute_demand REAL
);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT,
    ts REAL
);
"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=30, isolation_level=None, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


def kv_set(conn: sqlite3.Connection, key: str, value) -> None:
    conn.execute(
        "INSERT INTO kv(key, value, ts) VALUES(?,?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, ts=excluded.ts",
        (key, json.dumps(value), time.time()),
    )


def kv_get(conn: sqlite3.Connection, key: str, default=None):
    row = conn.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def packet_key(kind: str, tick, data) -> str:
    blob = json.dumps([kind, tick, data], sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(blob.encode()).hexdigest()


def store_packet(conn, seq, tick, kind, data, src) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO packets(key, seq, tick, kind, data, src) VALUES(?,?,?,?,?,?)",
        (packet_key(kind, tick, data), seq, tick, kind, json.dumps(data), src),
    )
    if kind == "telemetry_pulse" and isinstance(data, dict):
        store_pulse(conn, tick, data, src)


def store_pulse(conn, tick, d: dict, src: str) -> None:
    w = d.get("home_weather") or {}
    conn.execute(
        "INSERT OR REPLACE INTO pulses(tick, cash, beamed, compute, debt, in_transit, queue, "
        "clearance, wind, assemblies, src) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (
            tick,
            d.get("cash"),
            d.get("beamed_power_revenue_usd"),
            d.get("orbital_compute_revenue_usd"),
            d.get("credit_debt"),
            d.get("in_transit_count"),
            d.get("command_queue_len"),
            w.get("clearance"),
            w.get("wind_shear_ms"),
            json.dumps(d.get("assemblies") or []),
            src,
        ),
    )


# --------------------------------------------------------------------------
# History import


def import_history(conn: sqlite3.Connection, hist_dir: Path = HISTORY_DIR) -> dict:
    counts = {"events": 0, "pulses": 0}
    ev = hist_dir / "events.jsonl"
    if ev.exists():
        conn.execute("BEGIN")
        for line in ev.read_text().splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            store_packet(conn, None, rec.get("tick"), rec.get("kind"), rec.get("data"), "history")
            counts["events"] += 1
        conn.execute("COMMIT")
    pl = hist_dir / "pulse.jsonl"
    if pl.exists():
        conn.execute("BEGIN")
        for line in pl.read_text().splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            tick = rec.get("tick")
            # Do not overwrite a full live pulse with a thinner history one.
            if conn.execute("SELECT 1 FROM pulses WHERE tick=?", (tick,)).fetchone():
                continue
            asm = [
                {"label": a[0], "node_id": a[1], "fuel_t": a[2], "health": a[3], "in_transit": a[4]}
                for a in rec.get("asm") or []
                if isinstance(a, list) and len(a) >= 5
            ]
            store_pulse(
                conn,
                tick,
                {
                    "cash": rec.get("cash"),
                    "beamed_power_revenue_usd": rec.get("beamed"),
                    "home_weather": {"clearance": rec.get("weather")},
                    "assemblies": asm,
                },
                "history",
            )
            counts["pulses"] += 1
        conn.execute("COMMIT")
    return counts


# --------------------------------------------------------------------------
# Pollers


class Collector:
    def __init__(self, db_path: Path = DB_PATH):
        self.db_path = db_path
        env = load_env()
        self.base = (env.get("SPACERACE_API_URL") or "https://space-race.durableintel.com").rstrip("/")
        self.token = env.get("SPACERACE_API_TOKEN") or ""
        _LITERAL_SECRETS.append(self.token)
        if env.get("ANTHROPIC_API_KEY"):
            _LITERAL_SECRETS.append(env["ANTHROPIC_API_KEY"])
        self.stop = threading.Event()
        self._sub: str | None = None

    # -- helpers --
    def _err(self, conn, name: str, exc: Exception | None) -> None:
        if exc is None:
            kv_set(conn, f"err:{name}", None)
            kv_set(conn, f"ok:{name}", time.time())
        else:
            kv_set(conn, f"err:{name}", mask(str(exc))[:300])

    def _loop(self, name: str, every: float, fn) -> None:
        conn = connect(self.db_path)
        while not self.stop.is_set():
            t0 = time.time()
            try:
                fn(conn)
                self._err(conn, name, None)
            except Exception as e:  # keep every loop alive
                try:
                    self._err(conn, name, e)
                except Exception:
                    pass
            self.stop.wait(max(0.5, every - (time.time() - t0)))

    # -- game: company stream (GET, free) --
    def poll_stream(self, conn) -> None:
        if not self.token:
            raise FetchError("no SPACERACE_API_TOKEN in .env")
        after = kv_get(conn, "stream_after_seq", 0) or 0
        for _ in range(20):  # drain up to 20 pages per cycle
            url = f"{self.base}/v1/company/stream?after_seq={int(after)}&limit=1000"
            d = curl_json(url, self.token)
            packets = d.get("packets") or []
            latest = d.get("latest_seq")
            if isinstance(latest, int) and latest < after and not packets:
                # Server sequence was reset; start over from its window.
                after = 0
                continue
            conn.execute("BEGIN")
            for p in packets:
                store_packet(conn, p.get("seq"), p.get("tick"), p.get("kind"), p.get("data"), "live")
                if isinstance(p.get("seq"), int):
                    after = max(after, p["seq"])
            kv_set(conn, "stream_after_seq", after)
            kv_set(conn, "stream_current_tick", d.get("current_tick"))
            kv_set(conn, "stream_latest_seq", latest)
            conn.execute("COMMIT")
            if len(packets) < 1000:
                break

    # -- game: leaderboard, macro, event info (GET, free) --
    def poll_slow(self, conn) -> None:
        errors = []
        tick = None
        try:
            ev = curl_json(f"{self.base}/v1/event")
            tick = ev.get("tick")
            kv_set(
                conn,
                "event",
                {k: ev.get(k) for k in ("tick", "default_match_ticks", "tick_ms", "paused", "title", "world_name")},
            )
        except Exception as e:
            errors.append(f"event: {e}")
        try:
            lb = curl_json(f"{self.base}/v1/leaderboard", self.token)
            rows = lb.get("leaderboard") or []
            tick = lb.get("tick") or tick
            us = None
            top = []
            for r in rows:
                s = r.get("score") or {}
                slim = {
                    "rank": r.get("rank"),
                    "company_id": s.get("company_id"),
                    "name": s.get("name"),
                    "nev": s.get("net_economic_value"),
                    "cash": s.get("cash"),
                    "fleet_value": s.get("fleet_value"),
                    "offearth": s.get("physical_off_earth_assets_value"),
                    "orbit": s.get("earth_orbit_achieved"),
                    "beamed": s.get("beamed_power_revenue_usd"),
                }
                if s.get("company_id") == COMPANY_ID:
                    us = slim
                if len(top) < 8:
                    top.append(slim)
            conn.execute(
                "INSERT OR REPLACE INTO leaderboard(ts, tick, rank, nev, cash, fleet_value, offearth, us, top) "
                "VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    time.time(),
                    tick,
                    us and us["rank"],
                    us and us["nev"],
                    us and us["cash"],
                    us and us["fleet_value"],
                    us and us["offearth"],
                    json.dumps(us),
                    json.dumps(top),
                ),
            )
            kv_set(conn, "leaderboard_size", len(rows))
        except Exception as e:
            errors.append(f"leaderboard: {e}")
        try:
            m = curl_json(f"{self.base}/v1/market/macro")
            sectors = (m.get("macro_economy") or {}).get("sectors") or m.get("sectors") or {}
            be = sectors.get("beamed_energy") or {}
            oc = sectors.get("orbital_compute") or {}
            conn.execute(
                "INSERT OR REPLACE INTO macro VALUES(?,?,?,?,?,?,?,?,?,?)",
                (
                    time.time(),
                    tick or kv_get(conn, "stream_current_tick"),
                    be.get("clearing_price_usd"),
                    be.get("saturation_ratio"),
                    be.get("tick_world_supply"),
                    be.get("demand_capacity"),
                    oc.get("clearing_price_usd"),
                    oc.get("saturation_ratio"),
                    oc.get("tick_world_supply"),
                    oc.get("demand_capacity"),
                ),
            )
        except Exception as e:
            errors.append(f"macro: {e}")
        if errors:
            raise FetchError("; ".join(errors))

    # -- agent: Azure Container Apps Job (read-only queries) --
    def _job_url(self) -> str:
        if not self._sub:
            r = subprocess.run(
                ["az", "account", "show", "--subscription", AZ_SUBSCRIPTION, "--query", "id", "-o", "tsv"],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if r.returncode != 0 or not r.stdout.strip():
                raise FetchError("az account show failed")
            self._sub = r.stdout.strip()
        return (
            f"https://management.azure.com/subscriptions/{self._sub}/resourceGroups/{AZ_RG}"
            f"/providers/Microsoft.App/jobs/{AZ_JOB}"
        )

    def poll_agent(self, conn) -> None:
        try:
            job = self._job_url()
            ex = az_json("rest", "--method", "get", "--url", f"{job}/executions?api-version={AZ_API}")
        except Exception as e:
            kv_set(conn, "agent", {"available": False, "error": mask(str(e))[:200], "ts": time.time()})
            raise
        execs = []
        for e in (ex or {}).get("value") or []:
            p = e.get("properties") or {}
            execs.append(
                {"name": e.get("name"), "status": p.get("status"), "start": p.get("startTime"), "end": p.get("endTime")}
            )
        execs.sort(key=lambda x: x.get("start") or "", reverse=True)
        running = next((e for e in execs if e.get("status") == "Running"), None)
        current = running or (execs[0] if execs else None)
        kv_set(
            conn,
            "agent",
            {
                "available": True,
                "running": running is not None,
                "running_count": sum(e.get("status") == "Running" for e in execs),
                "current": current,
                "recent": execs[:6],
                "ts": time.time(),
            },
        )
        if not running:
            return
        # Log tail of a running execution, newest first; fall back to older ones.
        last_err: Exception | None = None
        for cand in [e for e in execs if e.get("status") == "Running"]:
            try:
                self._fetch_log(conn, job, cand["name"])
                kv_set(conn, "err:agent_log", None)
                return
            except Exception as e:
                last_err = e
        if last_err:
            kv_set(conn, "err:agent_log", mask(str(last_err))[:200])

    def _fetch_log(self, conn, job: str, name: str) -> None:
        reps = az_json(
            "rest", "--method", "get", "--url", f"{job}/executions/{name}/replicas?api-version={AZ_API}"
        )
        replica = ((reps or {}).get("value") or [{}])[0].get("name")
        if not replica:
            raise FetchError("no replica yet")
        tok = az_json("rest", "--method", "post", "--url", f"{job}/getAuthToken?api-version={AZ_API}")
        bearer = ((tok or {}).get("properties") or {}).get("token")
        if not bearer:
            raise FetchError("no log token")
        log_url = (
            f"{AZ_LOG_HOST}/subscriptions/{self._sub}/resourceGroups/{AZ_RG}/jobs/{AZ_JOB}"
            f"/executions/{name}/replicas/{replica}/containers/freehand/logstream"
            "?follow=false&output=text&tailLines=300"
        )
        raw = curl_get(log_url, bearer, timeout=20)
        lines = clean_log(raw)
        if not lines:
            raise FetchError(f"empty log for {name}")
        kv_set(conn, "agent_log", {"execution": name, "replica": replica, "lines": lines[-300:], "ts": time.time()})

    # -- lifecycle --
    def start(self) -> list[threading.Thread]:
        conn = connect(self.db_path)
        init_db(conn)
        if not kv_get(conn, "history_imported"):
            try:
                counts = import_history(conn)
                kv_set(conn, "history_imported", counts)
            except Exception as e:
                kv_set(conn, "err:history", str(e)[:200])
        conn.close()
        threads = []
        for name, every, fn in (
            ("stream", STREAM_EVERY_S, self.poll_stream),
            ("slow", SLOW_EVERY_S, self.poll_slow),
            ("agent", AGENT_EVERY_S, self.poll_agent),
        ):
            t = threading.Thread(target=self._loop, args=(name, every, fn), name=f"poll-{name}", daemon=True)
            t.start()
            threads.append(t)
        return threads


_LOG_PREFIX = re.compile(r"^\S+\s+(?:stdout|stderr)\s+[FP]\s?")
_TS_PREFIX = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z?\s+")


def clean_log(raw: str) -> list[str]:
    out = []
    for line in raw.splitlines():
        line = line.rstrip()
        if not line:
            continue
        m = _LOG_PREFIX.match(line)
        if m:
            line = line[m.end():]
        else:
            line = _TS_PREFIX.sub("", line)
        line = mask(line)
        if line.strip():
            out.append(line[:400])
    return out


if __name__ == "__main__":
    c = Collector()
    c.start()
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        c.stop.set()
