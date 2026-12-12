"""Mission control web server: one HTML page and /api/state (JSON).

Reads only from the local SQLite database the collector writes. It makes no
network calls of its own.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from collector import COMPANY_ID, DB_PATH, connect, init_db, kv_get

HERE = Path(__file__).resolve().parent
INDEX = HERE / "static" / "index.html"
HOST, PORT = "127.0.0.1", 8790

TEAM = "AmazeAmazeAmaze"
MATCH_TICKS_DEFAULT = 10080
TICK_S_DEFAULT = 2.5
FLIGHT_COST_USD = 290_000
INCOME_WINDOW = 20


def _downsample(points: list, n: int = 360) -> list:
    if len(points) <= n:
        return points
    step = len(points) / n
    out = [points[int(i * step)] for i in range(n)]
    if out[-1] is not points[-1]:
        out.append(points[-1])
    return out


def is_satellite(a: dict) -> bool:
    label = (a.get("label") or "").lower()
    return "sat" in label


_NUM = re.compile(r"\d+(?:\.\d+)?")


def _norm_msg(msg: str) -> str:
    return _NUM.sub("#", msg)


_ORBIT_RE = re.compile(
    r"ORBIT ACHIEVED \((?P<flt>[^)]+)\).*?T\+(?P<t>[\d.]+)s:\s*(?P<peri>[\d.]+)\s*x\s*(?P<apo>[\d.]+)\s*km"
    r"(?:.*?inc=(?P<inc>[\d.]+))?(?:.*?payload (?P<payload>[\d.]+)t)?(?:.*?fuel rem (?P<fuel>[\d.]+)t)?"
)
_LAMBERT_RE = re.compile(
    r"Lambert departure (?P<asm>\S+): (?P<src>\S+) -> (?P<dst>\S+) \(.*?v (?P<dv>[\d.]+) m/s"
    r"(?:, payload (?P<payload>[\d.]+)t)?(?:, cruise prop (?P<prop>[\d.]+)t)?(?:, ETA T(?P<eta>\d+))?"
)
_BUILT_RE = re.compile(r"built '(?P<label>[^']+)' \((?P<id>[^)]+)\)")
_KIT_RE = re.compile(r"packed payload kit '(?P<label>[^']+)' \((?P<id>[^,)]+)")


def _summarise(kind: str, d) -> str:
    """One readable line for packet kinds without a summary field."""
    if not isinstance(d, dict):
        return f"{kind}: {str(d)[:200]}"
    for key in ("summary", "message", "body", "text"):
        if isinstance(d.get(key), str):
            return f"{kind.replace('_', ' ')}: {d[key]}"[:300]
    parts = []
    for k, v in d.items():
        if k in ("company_id", "tick") or v is None or isinstance(v, (dict, list)):
            continue
        parts.append(f"{k}={v}")
    return (kind.replace("_", " ") + ": " + ", ".join(parts))[:300]


def build_state(conn: sqlite3.Connection) -> dict:
    now = time.time()
    ev = kv_get(conn, "event", {}) or {}
    match_ticks = ev.get("default_match_ticks") or MATCH_TICKS_DEFAULT
    tick_s = (ev.get("tick_ms") or TICK_S_DEFAULT * 1000) / 1000.0
    stream_tick = kv_get(conn, "stream_current_tick")
    tick = max([t for t in (ev.get("tick"), stream_tick) if isinstance(t, int)] or [0])

    # ---- pulses -------------------------------------------------------------
    rows = conn.execute(
        "SELECT tick, cash, beamed, clearance, wind, assemblies, queue, in_transit, debt, src "
        "FROM pulses ORDER BY tick"
    ).fetchall()
    latest = rows[-1] if rows else None
    live_latest = next((r for r in reversed(rows) if r[9] == "live"), latest)
    assemblies = json.loads(live_latest[5]) if live_latest else []

    # income per tick over time: change in cumulative beamed revenue over the
    # last INCOME_WINDOW ticks, per tick.
    beamed_pts = [(r[0], r[2]) for r in rows if r[2] is not None]
    income_series = []
    j = 0
    for i, (t, b) in enumerate(beamed_pts):
        while beamed_pts[j][0] < t - INCOME_WINDOW:
            j += 1
        k = j if j < i else i - 1
        if k < 0:
            continue
        t0, b0 = beamed_pts[k]
        if 0 < t - t0 <= 3 * INCOME_WINDOW:
            income_series.append([t, (b - b0) / (t - t0)])
    income_now = income_series[-1][1] if income_series else None

    cash_series = [[r[0], r[1]] for r in rows if r[1] is not None]

    at_geo = [a for a in assemblies if a.get("node_id") == "geo_ring" and not a.get("in_transit")]
    geo_sats = [a for a in at_geo if is_satellite(a)] or at_geo
    leo_return = [a for a in assemblies if a.get("node_id") == "leo_return" and not a.get("in_transit")]
    n_earning = len(geo_sats)

    ticks_left = max(0, match_ticks - tick)
    per_sat = (income_now / n_earning) if (income_now is not None and n_earning) else None
    payback = per_sat * ticks_left / 3 if per_sat is not None else None
    go = None if payback is None else payback > FLIGHT_COST_USD

    # ---- leaderboard ----------------------------------------------------------
    lb_rows = conn.execute(
        "SELECT ts, tick, rank, nev, cash, us, top FROM leaderboard ORDER BY ts"
    ).fetchall()
    lb_latest = lb_rows[-1] if lb_rows else None
    us = json.loads(lb_latest[5]) if lb_latest and lb_latest[5] else None
    top = json.loads(lb_latest[6]) if lb_latest and lb_latest[6] else []
    nev_series = [[r[1], r[3]] for r in lb_rows if r[3] is not None and r[1] is not None]
    lb_size = kv_get(conn, "leaderboard_size")

    # ---- macro ----------------------------------------------------------------
    mrows = conn.execute(
        "SELECT ts, tick, power_price, power_sat, power_supply, power_demand, compute_price, compute_sat "
        "FROM macro ORDER BY ts"
    ).fetchall()
    m = mrows[-1] if mrows else None
    price_series = [[r[1], r[2]] for r in mrows if r[2] is not None and r[1] is not None]

    # ---- packets: flight log and event feed -----------------------------------
    prow = conn.execute(
        "SELECT seq, tick, kind, data FROM packets WHERE kind != 'telemetry_pulse' "
        "ORDER BY tick, COALESCE(seq, 0)"
    ).fetchall()
    id_to_label = {a.get("assembly_id"): a.get("label") for a in assemblies if a.get("assembly_id")}
    id_to_asm = {a.get("assembly_id"): a for a in assemblies if a.get("assembly_id")}
    flights: list[dict] = []
    last_kit = None
    last_built = None
    feed_raw = []
    for seq, ptick, kind, data_s in prow:
        try:
            d = json.loads(data_s)
        except Exception:
            d = {"raw": data_s}
        if kind == "action_receipt":
            summ = d.get("summary") or ""
            mk = _KIT_RE.search(summ)
            if mk:
                last_kit = mk.group("label")
                id_to_label.setdefault(mk.group("id"), mk.group("label"))
            mb = _BUILT_RE.search(summ)
            if mb:
                last_built = mb.group("label")
                id_to_label.setdefault(mb.group("id"), mb.group("label"))
            mo = _ORBIT_RE.search(summ)
            if mo:
                flights.append(
                    {
                        "tick": ptick,
                        "flight": mo.group("flt"),
                        "vehicle": last_built,
                        "payload_name": last_kit,
                        "orbit": f"{float(mo.group('peri')):.0f} x {float(mo.group('apo')):.0f} km",
                        "inc": mo.group("inc"),
                        "payload_t": mo.group("payload"),
                        "fuel_rem_t": mo.group("fuel"),
                        "transfers": [],
                    }
                )
                last_kit = None
            ml = _LAMBERT_RE.search(summ)
            if ml:
                tr = {
                    "tick": ptick,
                    "asm": ml.group("asm"),
                    "src": ml.group("src"),
                    "dst": ml.group("dst"),
                    "dv": ml.group("dv"),
                    "prop_t": ml.group("prop"),
                    "eta": int(ml.group("eta")) if ml.group("eta") else None,
                }
                if flights:
                    flights[-1]["transfers"].append(tr)
                else:
                    flights.append({"tick": ptick, "flight": None, "orbit": None, "transfers": [tr]})
            feed_raw.append(
                {
                    "tick": ptick,
                    "type": "receipt",
                    "ok": bool(d.get("ok")),
                    "text": summ or json.dumps(d)[:200],
                }
            )
        elif kind == "event":
            cat = d.get("category") or ""
            feed_raw.append(
                {
                    "tick": ptick,
                    "type": "anomaly" if cat == "subsystem_fault" or "ANOMALY" in (d.get("message") or "") else "event",
                    "severity": d.get("severity"),
                    "category": cat,
                    "text": d.get("message") or json.dumps(d)[:200],
                }
            )
        elif kind == "dm_received":
            feed_raw.append({"tick": ptick, "type": "message", "text": str(d.get("body") or d)[:300]})
        elif kind == "flight_playback":
            continue
        else:
            feed_raw.append({"tick": ptick, "type": "event", "category": kind, "text": _summarise(kind, d)})

    for f in flights:
        for tr in f["transfers"]:
            a = id_to_asm.get(tr["asm"])
            tr["label"] = id_to_label.get(tr["asm"]) or tr["asm"]
            if a and a.get("node_id") == tr["dst"] and not a.get("in_transit"):
                tr["status"] = "arrived"
            elif tr.get("eta") is not None and tick < tr["eta"]:
                tr["status"] = "en route"
            elif a and a.get("in_transit"):
                tr["status"] = "en route"
            else:
                tr["status"] = "unknown"

    # Collapse identical repeating anomalies: one line per normalised message,
    # at the position of its latest occurrence, with a count.
    groups: dict[str, dict] = {}
    feed: list[dict] = []
    for item in feed_raw:
        if item["type"] == "anomaly":
            key = _norm_msg(item["text"])
            g = groups.get(key)
            if g is None:
                g = dict(item, count=1, first_tick=item["tick"])
                groups[key] = g
            else:
                g.update(item)
                g["count"] += 1
                g["first_tick"] = min(g["first_tick"], item["tick"])
        else:
            feed.append(item)
    feed.extend(groups.values())
    feed.sort(key=lambda x: (x.get("tick") or 0), reverse=True)
    feed = feed[:80]

    # ---- agent ----------------------------------------------------------------
    agent = kv_get(conn, "agent") or {"available": False}
    if agent.get("ts") and now - agent["ts"] > 120:
        agent = dict(agent, available=False, stale=True)
    cur = agent.get("current") or {}
    if cur.get("start"):
        try:
            st = datetime.fromisoformat(cur["start"].replace("Z", "+00:00"))
            end = cur.get("end")
            et = datetime.fromisoformat(end.replace("Z", "+00:00")) if end else datetime.now(timezone.utc)
            agent["runtime_s"] = (et - st).total_seconds()
        except Exception:
            pass
    alog = kv_get(conn, "agent_log") or {}

    # ---- fleet ----------------------------------------------------------------
    def fleet_row(a):
        return {
            "label": a.get("label"),
            "id": a.get("assembly_id"),
            "node": a.get("node_id"),
            "in_transit": bool(a.get("in_transit")),
            "health": a.get("health"),
            "fuel_t": a.get("fuel_t"),
            "fault": bool(a.get("has_fault")),
            "battery_kwh": a.get("battery_kwh"),
            "power_ratio": a.get("power_ratio"),
            "temp_k": a.get("bus_temp_k"),
            "link": a.get("link_tier"),
            "sat": is_satellite(a),
        }

    fleet = [fleet_row(a) for a in assemblies]
    fleet.sort(key=lambda r: (not r["sat"], r["node"] != "geo_ring", r["label"] or ""))

    errors = {
        k[4:]: json.loads(v)
        for k, v in conn.execute("SELECT key, value FROM kv WHERE key LIKE 'err:%'").fetchall()
        if v and json.loads(v)
    }
    last_ok = {
        k[3:]: json.loads(v) for k, v in conn.execute("SELECT key, value FROM kv WHERE key LIKE 'ok:%'").fetchall()
    }

    return {
        "generated_at": now,
        "team": TEAM,
        "company_id": COMPANY_ID,
        "company_name": (us or {}).get("name"),
        "tick": tick,
        "match_ticks": match_ticks,
        "tick_s": tick_s,
        "ticks_left": ticks_left,
        "seconds_left": ticks_left * tick_s,
        "paused": ev.get("paused"),
        "pulse_tick": live_latest[0] if live_latest else None,
        "weather": {"clearance": live_latest[3], "wind_ms": live_latest[4]} if live_latest else None,
        "cash": live_latest[1] if live_latest else None,
        "beamed_total": live_latest[2] if live_latest else None,
        "queue_len": live_latest[6] if live_latest else None,
        "in_transit": live_latest[7] if live_latest else None,
        "debt": live_latest[8] if live_latest else None,
        "income_per_tick": income_now,
        "income_window": INCOME_WINDOW,
        "sats_geo": n_earning,
        "sats_leo_return": len(leo_return),
        "rank": (us or {}).get("rank"),
        "nev": (us or {}).get("nev"),
        "lb_size": lb_size,
        "lb_tick": lb_latest[1] if lb_latest else None,
        "power": {
            "price": m[2],
            "saturation": m[3],
            "supply": m[4],
            "demand": m[5],
            "compute_price": m[6],
            "compute_saturation": m[7],
        }
        if m
        else None,
        "gonogo": {
            "per_sat_income": per_sat,
            "ticks_left": ticks_left,
            "payback": payback,
            "cost": FLIGHT_COST_USD,
            "go": go,
        },
        "series": {
            "cash": _downsample(cash_series),
            "nev": _downsample(nev_series),
            "income": _downsample(income_series),
            "price": _downsample(price_series),
        },
        "fleet": fleet,
        "flights": flights[-12:][::-1],
        "feed": feed,
        "agent": agent,
        "agent_log": {"execution": alog.get("execution"), "lines": (alog.get("lines") or [])[-30:], "ts": alog.get("ts")},
        "leaderboard": {"top": top, "us": us},
        "errors": errors,
        "last_ok": last_ok,
    }


class Handler(BaseHTTPRequestHandler):
    server_version = "MissionControl/1.0"

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, INDEX.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/state":
            try:
                conn = connect(self.server.db_path)  # type: ignore[attr-defined]
                try:
                    state = build_state(conn)
                finally:
                    conn.close()
                self._send(200, json.dumps(state, default=str).encode(), "application/json")
            except Exception as e:
                self._send(500, json.dumps({"error": str(e)}).encode(), "application/json")
        else:
            self._send(404, b"not found", "text/plain")


def serve(db_path: Path = DB_PATH, host: str = HOST, port: int = PORT) -> ThreadingHTTPServer:
    conn = connect(db_path)
    init_db(conn)
    conn.close()
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.db_path = db_path  # type: ignore[attr-defined]
    return httpd


if __name__ == "__main__":
    s = serve()
    print(f"serving http://{HOST}:{PORT}/")
    s.serve_forever()
