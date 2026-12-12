"""Guarded action sender: the only path from the strategist to the game.

Every batch is checked against the guardrails in `agent/config.py` before it is
sent (live) or logged (dry-run). A batch is all-or-nothing: one refused action
refuses the batch, so a sequence is never half-sent.
"""
import hashlib
import json
import threading
import time
import urllib.error
from pathlib import Path

from . import config as C
from .api import ApiError

SPENDS_NOTHING_WHEN_SELLING = "spot_trade"


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def make_key(wake_id, call_index, actions):
    """Deterministic idempotency key: same decision + same actions -> same key."""
    digest = hashlib.sha256(f"{wake_id}|{call_index}|{canonical(actions)}".encode()).hexdigest()
    return f"fa-{wake_id}-{call_index}-{digest[:16]}"


def _num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class GuardedSender:
    def __init__(self, api, store, cfg, live=False, log=None, stop_file=None, repo_dir=None):
        self.api, self.store, self.cfg, self.live = api, store, cfg, bool(live)
        self.log = log or (lambda *a, **k: None)
        self.stop_file = Path(stop_file) if stop_file else C.STOP_FILE
        self.repo_dir = Path(repo_dir) if repo_dir else C.REPO_DIR
        self.stand_lock = threading.Lock()

    # ------------------------------------------------------------------ state
    @property
    def mode(self):
        return "live" if self.live else "dry-run"

    def company(self):
        return self.store.get_kv("company") or {}

    def stopped(self):
        return self.stop_file.exists()

    def earth_launches_in_window(self, tick):
        since = (tick or 0) - self.cfg["earth_launch_window_ticks"]
        return int(self.store.scalar(
            "SELECT SUM(earth_launches) FROM ledger WHERE mode=? AND status IN ('queued','logged') AND tick>=?",
            (self.mode, since), default=0))

    def p2p_total(self):
        return float(self.store.scalar(
            "SELECT SUM(p2p_payment) FROM ledger WHERE mode=? AND status IN ('queued','logged')",
            (self.mode,), default=0))

    def stand_runs_used(self):
        return int(self.store.scalar(
            "SELECT COUNT(*) FROM stand_runs WHERE mode=? AND status IN ('completed','unknown','logged')",
            (self.mode,), default=0))

    def foreign_actions(self, tick):
        """Action receipts in the recent window that this agent did not send.

        Receipts carry no idempotency key, so this compares counts: receipts
        recorded in the window against actions this agent queued live in it.
        """
        since = (tick or 0) - self.cfg["shared_control_window_ticks"]
        receipts = int(self.store.scalar(
            "SELECT COUNT(*) FROM packets WHERE kind='action_receipt' AND tick>=?", (since,), default=0))
        rows = self.store.query("SELECT actions FROM ledger WHERE mode='live' AND status='queued' AND tick>=?",
                                (since - 5,))
        ours = sum(len(json.loads(r["actions"]) or []) for r in rows if r["actions"])
        return max(0, receipts - ours)

    def guard_state(self):
        company = self.company()
        tick = company.get("tick")
        foreign = self.foreign_actions(tick)
        return {
            "mode": self.mode,
            "other_controller_actions_in_window": foreign,
            "shared_control_window_ticks": self.cfg["shared_control_window_ticks"],
            "holding_for_other_controller": bool(foreign and self.live and not self.cfg["allow_shared_control"]),
            "kill_switch_present": self.stopped(),
            "cash": company.get("cash"),
            "cash_floor_usd": self.cfg["cash_floor_usd"],
            "earth_launches_used": self.earth_launches_in_window(tick),
            "earth_launches_allowed": self.cfg["max_earth_launches"],
            "earth_launch_window_ticks": self.cfg["earth_launch_window_ticks"],
            "p2p_proposed_usd": self.p2p_total(),
            "p2p_cap_each_usd": self.cfg["max_p2p_payment_each_usd"],
            "p2p_cap_total_usd": self.cfg["max_p2p_payment_total_usd"],
            "flight_stand_runs_used": self.stand_runs_used(),
            "flight_stand_runs_allowed": self.cfg["max_flight_stand_runs"],
            "denied_kinds": self.cfg["denied_kinds"],
            "spot_buy_cap_tonnes_per_batch": self.cfg["max_spot_buy_tonnes_per_batch"],
            "reentry_qualified": self.cfg["reentry_qualified"],
            "factory_inputs_blocked_until_reentry_qualified": self.cfg["factory_input_commodities"],
        }

    # ------------------------------------------------------------- expansion
    def _expand_source(self, action, field_file, field_source, refusals, i):
        """Replace `source_file`/`script_file` with the file's text."""
        if field_file not in action:
            return
        rel = str(action.pop(field_file))
        path = (self.repo_dir / rel).resolve()
        try:
            path.relative_to(self.repo_dir.resolve())
        except ValueError:
            refusals.append(f"action {i}: {field_file} '{rel}' is outside the repository")
            return
        if not path.is_file():
            refusals.append(f"action {i}: {field_file} '{rel}' does not exist")
            return
        action[field_source] = path.read_text()

    # ----------------------------------------------------------------- checks
    def check(self, actions):
        """Return (prepared_actions, refusals, meta). Empty refusals means the batch may go."""
        cfg = self.cfg
        refusals = []
        meta = {"earth_launches": 0, "p2p_payment": 0.0}
        if self.stopped():
            return [], [f"kill switch: {self.stop_file} exists, nothing is sent"], meta
        if not isinstance(actions, list) or not actions:
            return [], ["actions must be a non-empty list of objects"], meta
        if len(actions) > cfg["max_actions_per_batch"]:
            return [], [f"batch has {len(actions)} actions; the cap is {cfg['max_actions_per_batch']}"], meta

        company = self.company()
        cash, tick = company.get("cash"), company.get("tick")
        weather = (company.get("home_weather") or {}).get("clearance")
        nodes = {a.get("assembly_id"): a.get("node_id") for a in company.get("assemblies") or []}
        if cash is None:
            return [], ["no company telemetry recorded yet; cannot check the cash floor"], meta
        if self.live and not cfg["allow_shared_control"]:
            foreign = self.foreign_actions(tick)
            if foreign:
                return [], [f"another controller sent {foreign} action(s) for this company in the last "
                            f"{cfg['shared_control_window_ticks']} ticks; this agent holds so that two controllers "
                            "do not fight over the same hardware. It resumes after a quiet window, or when the "
                            "team sets allow_shared_control"], meta

        prepared, spot_buy_total = [], 0.0
        for i, raw in enumerate(actions):
            if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str):
                refusals.append(f"action {i}: must be an object with a string 'kind'")
                continue
            action = json.loads(json.dumps(raw))  # deep copy
            kind = action["kind"]
            if kind not in C.ALL_ACTION_KINDS:
                refusals.append(f"action {i}: unknown kind '{kind}'")
                continue
            if kind in cfg["denied_kinds"] or kind.startswith("delete_"):
                refusals.append(f"action {i}: '{kind}' is not allowed for the agent")
                continue

            is_sell = kind == SPENDS_NOTHING_WHEN_SELLING and _num(action.get("delta_tonnes")) and action["delta_tonnes"] < 0
            if cash < cfg["cash_floor_usd"] and kind not in cfg["cash_floor_exempt_kinds"] and not is_sell:
                refusals.append(f"action {i}: cash ${cash:,.0f} is below the floor ${cfg['cash_floor_usd']:,.0f}; "
                                f"'{kind}' is refused")
                continue

            if kind in ("transfer_cargo", "transfer_propellant", "transfer_power"):
                target = action.get("to_company_id")
                if kind == "transfer_cargo" and target is None:
                    refusals.append(f"action {i}: transfer_cargo needs to_company_id")
                    continue
                if target is not None and target != cfg["company_id"]:
                    refusals.append(f"action {i}: transfers to another company ({target}) are not allowed")
                    continue

            if kind == "launch_transit":
                if action.get("weather_override"):
                    refusals.append(f"action {i}: weather_override is never allowed")
                    continue
                node = nodes.get(action.get("assembly_id")) or ""
                from_earth = "launch_azimuth_deg" in action or str(node).startswith("earth")
                if from_earth:
                    if weather != "clear":
                        refusals.append(f"action {i}: home weather is '{weather}', Earth launches need 'clear'")
                        continue
                    if cfg["require_payload_on_earth_launch"] and not (action.get("kits") or action.get("cargo")):
                        refusals.append(f"action {i}: an Earth launch must carry a kit or cargo; never fly empty")
                        continue
                    meta["earth_launches"] += 1

            if kind == "spot_trade":
                if action.get("node_id") not in cfg["spot_trade_nodes"]:
                    refusals.append(f"action {i}: spot_trade is only allowed at {cfg['spot_trade_nodes']}")
                    continue
                delta = action.get("delta_tonnes")
                if not _num(delta) or delta == 0 or abs(delta) > 500:
                    refusals.append(f"action {i}: delta_tonnes must be a non-zero number within +/-500")
                    continue
                if delta > 0:
                    spot_buy_total += delta
                    if action.get("commodity") in cfg["factory_input_commodities"] and not cfg["reentry_qualified"]:
                        refusals.append(f"action {i}: buying factory input '{action.get('commodity')}' is refused "
                                        "until a reentry run has passed on the flight stand and the team sets "
                                        "reentry_qualified")
                        continue

            if kind == "propose_p2p_contract":
                payment = action.get("payment")
                if not _num(payment) or payment < 0:
                    refusals.append(f"action {i}: propose_p2p_contract needs a numeric payment")
                    continue
                if payment > cfg["max_p2p_payment_each_usd"]:
                    refusals.append(f"action {i}: payment ${payment:,.0f} exceeds the per-contract cap "
                                    f"${cfg['max_p2p_payment_each_usd']:,.0f}")
                    continue
                meta["p2p_payment"] += float(payment)

            if kind in ("upload_flight_software", "upload_site_autonomy"):
                self._expand_source(action, "source_file", "source", refusals, i)
                source = action.get("source")
                if isinstance(source, str) and len(source.encode()) > cfg["max_source_bytes"]:
                    refusals.append(f"action {i}: source is {len(source.encode())} bytes; the limit is "
                                    f"{cfg['max_source_bytes']}")
                    continue
            prepared.append(action)

        if spot_buy_total > cfg["max_spot_buy_tonnes_per_batch"]:
            refusals.append(f"spot_trade buys total {spot_buy_total:g} t; the cap per batch is "
                            f"{cfg['max_spot_buy_tonnes_per_batch']:g} t")
        if meta["earth_launches"]:
            used = self.earth_launches_in_window(tick)
            if used + meta["earth_launches"] > cfg["max_earth_launches"]:
                refusals.append(f"{used} Earth launch(es) already in the last {cfg['earth_launch_window_ticks']} "
                                f"ticks; this batch would exceed the cap of {cfg['max_earth_launches']}")
        if meta["p2p_payment"]:
            total = self.p2p_total()
            if total + meta["p2p_payment"] > cfg["max_p2p_payment_total_usd"]:
                refusals.append(f"P2P payments would total ${total + meta['p2p_payment']:,.0f}; the cap is "
                                f"${cfg['max_p2p_payment_total_usd']:,.0f}")
        return prepared, refusals, meta

    # ------------------------------------------------------------------- send
    def submit(self, actions, reason="", wake_id=0, call_index=0):
        prepared, refusals, meta = self.check(actions)
        tick = self.company().get("tick")
        key = make_key(wake_id, call_index, prepared if not refusals else actions)
        if refusals:
            self._ledger(wake_id, tick, key, "refused", reason, refusals, actions, None, meta)
            self.log("actions_refused", wake_id=wake_id, refusals=refusals)
            return {"accepted": False, "mode": self.mode, "status": "refused", "refusals": refusals,
                    "note": "Nothing was sent. Fix the listed problems or choose another action."}
        if not self.live:
            self._ledger(wake_id, tick, key, "logged", reason, [], prepared, {"dry_run": True}, meta)
            self.log("actions_dry_run", wake_id=wake_id, key=key, kinds=[a["kind"] for a in prepared])
            return {"accepted": True, "mode": "dry-run", "status": "logged", "idempotency_key": key,
                    "actions": len(prepared),
                    "note": "DRY RUN: passed every guardrail and was logged, but NOT sent to the game. "
                            "No receipt will arrive. Do not assume it took effect."}
        body = {"actions": prepared, "idempotency_key": key}
        response, status, error = None, "queued", None
        for attempt in range(3):  # safe to retry: the idempotency key dedupes on the server
            try:
                response = self.api.post("/v1/company/actions", body, timeout=20)
                error = None
                break
            except ApiError as e:
                status, error = "rejected", f"HTTP {e.status}: {e.body[:600]}"
                break
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                status, error = "transport_error", repr(e)[:200]
                time.sleep(1.5 * (attempt + 1))
        self._ledger(wake_id, tick, key, status, reason, [error] if error else [], prepared, response, meta)
        self.log("actions_sent", wake_id=wake_id, key=key, status=status, error=error,
                 kinds=[a["kind"] for a in prepared])
        if error:
            return {"accepted": False, "mode": "live", "status": status, "idempotency_key": key, "error": error}
        return {"accepted": True, "mode": "live", "status": "queued", "idempotency_key": key,
                "server_response": response,
                "note": "Queued only. Execution is confirmed by action_receipt packets on the stream at the "
                        "next tick; read them before building on this."}

    def _ledger(self, wake_id, tick, key, status, reason, refusals, actions, response, meta):
        slim = []
        for a in actions if isinstance(actions, list) else []:
            if isinstance(a, dict):
                b = dict(a)
                for field in ("source", "script", "code"):
                    if isinstance(b.get(field), str) and len(b[field]) > 200:
                        b[field] = f"<{len(b[field])} chars>"
                slim.append(b)
        counted = status in ("queued", "logged")
        self.store.execute(
            "INSERT INTO ledger (wake_id, tick, idempotency_key, mode, status, reason, refusals, actions, response,"
            " earth_launches, p2p_payment, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (wake_id, tick, key, self.mode, status, reason, json.dumps(refusals), json.dumps(slim),
             json.dumps(response), meta["earth_launches"] if counted else 0,
             meta["p2p_payment"] if counted else 0.0, time.time()))

    # ------------------------------------------------------------ flight stand
    def run_flight_stand(self, request, reason="", wake_id=0):
        cfg = self.cfg
        tick = self.company().get("tick")
        cash = self.company().get("cash")

        def refuse(why):
            self.store.execute("INSERT INTO stand_runs (wake_id, tick, mode, status, request, response, created_at)"
                               " VALUES (?,?,?,?,?,?,?)",
                               (wake_id, tick, self.mode, "refused", json.dumps({"reason": reason}),
                                json.dumps({"refused": why}), time.time()))
            self.log("stand_refused", wake_id=wake_id, why=why)
            return {"accepted": False, "status": "refused", "refusals": [why]}

        if self.stopped():
            return refuse(f"kill switch: {self.stop_file} exists")
        if not isinstance(request, dict) or not request.get("phase") or not request.get("blueprint_id"):
            return refuse("request needs at least blueprint_id and phase")
        if cash is None or cash < cfg["cash_floor_usd"]:
            return refuse("cash is unknown or below the cash floor")
        used = self.stand_runs_used()
        if used >= cfg["max_flight_stand_runs"]:
            return refuse(f"{used} flight-stand runs used; the cap is {cfg['max_flight_stand_runs']}")
        if not self.stand_lock.acquire(blocking=False):
            return refuse("another flight-stand run is in progress; one at a time")
        try:
            req = json.loads(json.dumps(request))
            problems = []
            self._expand_source(req, "script_file", "script", problems, 0)
            self._expand_source(req, "booster_script_file", "booster_script", problems, 0)
            if problems:
                return refuse("; ".join(problems))
            if not (req.get("script") or req.get("program_id") or req.get("booster_script")
                    or req.get("booster_program_id")):
                return refuse("request needs script, script_file or program_id")
            slim = {k: (f"<{len(v)} chars>" if isinstance(v, str) and len(v) > 200 else v) for k, v in req.items()}
            if not self.live:
                self.store.execute("INSERT INTO stand_runs (wake_id, tick, mode, status, request, response,"
                                   " created_at) VALUES (?,?,?,?,?,?,?)",
                                   (wake_id, tick, "dry-run", "logged", json.dumps(slim),
                                    json.dumps({"dry_run": True}), time.time()))
                return {"accepted": True, "status": "logged", "mode": "dry-run",
                        "note": "DRY RUN: the $2,000 flight-stand run was NOT made. No result exists."}
            status, response = "completed", None
            try:  # exactly one attempt: a retry after a transport error could double-charge
                response = self.api.post("/v1/company/test-stand/flight", req, timeout=180)
            except ApiError as e:
                status, response = "rejected", {"http_status": e.status, "body": e.body[:1500]}
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                status, response = "unknown", {"transport_error": repr(e)[:200],
                                               "note": "not retried; the run may have been charged"}
            self.store.execute("INSERT INTO stand_runs (wake_id, tick, mode, status, request, response, created_at)"
                               " VALUES (?,?,?,?,?,?,?)",
                               (wake_id, tick, "live", status, json.dumps(slim), json.dumps(response), time.time()))
            self.log("stand_run", wake_id=wake_id, status=status)
            return {"accepted": status == "completed", "status": status, "mode": "live",
                    "result": summarize(response)}
        finally:
            self.stand_lock.release()


def summarize(value, depth=0):
    """Shrink a large flight-stand response: keep scalars, clip long lists."""
    if isinstance(value, dict):
        return {k: summarize(v, depth + 1) for k, v in list(value.items())[:60]}
    if isinstance(value, list):
        if len(value) > 8:
            return {"count": len(value), "first": [summarize(v, depth + 1) for v in value[:2]],
                    "last": [summarize(v, depth + 1) for v in value[-2:]]}
        return [summarize(v, depth + 1) for v in value]
    if isinstance(value, str) and len(value) > 600:
        return value[:600] + f"... <{len(value)} chars>"
    return value
