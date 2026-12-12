"""Strategist: each wake is one Claude Fable 5.2 tool-use conversation.

The model reads the recorded state, decides, acts only through the guarded
sender, and must leave a logged decision (what, why, expected result).
"""
import json
import threading
import time

import anthropic

from . import config as C
from .db import read_only_query
from .world import build_state

DOC_NAMES = ["SKILL.md", "PROTOCOL_ICD.md", "ACTIONS_REF.md", "PHYSICS_SPEC.md", "FLIGHT_VM_SPEC.md",
             "openapi.json", "schema.json"]

TOOLS = [
    {
        "name": "get_state",
        "description": "Return the current compact state: clock, our company (cash, assemblies with node, fuel, "
                       "health, temperature, faults, home weather), our score and rank, the four export markets, "
                       "debris and collision risk by orbit, home prices, open contracts, listings of interest, "
                       "trends, live readings for the launch rules, and guardrail counters. The wake message "
                       "already contains one copy; call this only to refresh after acting.",
        "input_schema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "query_db",
        "description": "Run one read-only SELECT on the agent's SQLite database (at most 50 rows). Tables: "
                       "packets(epoch, seq, tick, kind, data JSON) holds every stream packet, kinds include "
                       "telemetry_pulse, action_receipt, event, flight_playback, order_fill, dm_received; "
                       "snapshots(id, tick, kind, data JSON, created_at) holds world snapshots (kind='world'); "
                       "decisions(id, wake_id, tick, what, why, expected, auto, created_at); "
                       "ledger(id, wake_id, tick, idempotency_key, mode, status, reason, refusals, actions, "
                       "response, earth_launches, p2p_payment, created_at); "
                       "stand_runs(id, wake_id, tick, mode, status, request, response, created_at); "
                       "wakes(id, tick, reason, rounds, stop_reason, input_tokens, output_tokens, cost_usd). "
                       "Use json_extract(data, '$.field') to read JSON columns.",
        "input_schema": {"type": "object", "properties": {"sql": {"type": "string"}},
                         "required": ["sql"], "additionalProperties": False},
    },
    {
        "name": "read_doc",
        "description": "Read lines from one of the game's rule documents: " + ", ".join(DOC_NAMES) + ". "
                       "At most 220 lines per call. ACTIONS_REF.md is already in your instructions; use this "
                       "for physics, the flight-computer contract, packet schemas and exact field ranges.",
        "input_schema": {"type": "object",
                         "properties": {"name": {"type": "string", "enum": DOC_NAMES},
                                        "start_line": {"type": "integer"}, "end_line": {"type": "integer"}},
                         "required": ["name", "start_line", "end_line"], "additionalProperties": False},
    },
    {
        "name": "read_repo_file",
        "description": "Read a text file from the team repository by relative path, for example "
                       "agent/flight_sw/ascent_leo.py or agent/playbook.md (at most 30,000 characters). "
                       "Give a folder path such as '.' or 'agent' to list what is in it.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}},
                         "required": ["path"], "additionalProperties": False},
    },
    {
        "name": "submit_actions",
        "description": "Submit one batch of typed game actions through the guarded sender. Each action is an "
                       "object with 'kind' plus that kind's fields exactly as in the action reference; unknown "
                       "fields make the server reject the whole batch. The sender checks every guardrail first "
                       "and refuses the whole batch if any action breaks one, telling you why. In upload_flight_"
                       "software and upload_site_autonomy you may give 'source_file' (a repository path) in place "
                       "of 'source'; the sender inserts the file's text. A successful call means queued, not "
                       "executed: execution is confirmed only by action_receipt packets on later ticks.",
        "input_schema": {"type": "object",
                         "properties": {"actions": {"type": "array", "items": {"type": "object"}},
                                        "reason": {"type": "string", "description": "One sentence: why now."}},
                         "required": ["actions", "reason"], "additionalProperties": False},
    },
    {
        "name": "run_flight_stand",
        "description": "Run one metered flight-qualification test ($2,000 of game cash) through the guard: at most "
                       "three in total, one at a time, never retried. 'request' is the body for "
                       "POST /v1/company/test-stand/flight (see FLIGHT_VM_SPEC.md section 4.1): blueprint_id and "
                       "phase are required, plus script or program_id. You may give 'script_file' (a repository "
                       "path) in place of 'script'.",
        "input_schema": {"type": "object",
                         "properties": {"request": {"type": "object"}, "reason": {"type": "string"}},
                         "required": ["request", "reason"], "additionalProperties": False},
    },
    {
        "name": "log_decision",
        "description": "Record this wake's decision for the team and the judges. Call it exactly once, as the "
                       "last thing you do, even when the decision is to wait.",
        "input_schema": {"type": "object",
                         "properties": {"what": {"type": "string", "description": "What you did or decided, plainly."},
                                        "why": {"type": "string", "description": "The evidence and the rule that led there."},
                                        "expected_result": {"type": "string",
                                                            "description": "What should be observable next, and by when."}},
                         "required": ["what", "why", "expected_result"], "additionalProperties": False},
    },
]


def build_system_prompt(cfg, live):
    playbook = C.PLAYBOOK_FILE.read_text()
    actions_ref = (C.docs_dir() / "ACTIONS_REF.md").read_text()
    mode = ("LIVE. Batches that pass the guardrails are really sent to the game and spend real game cash."
            if live else
            "DRY RUN. Batches that pass the guardrails are logged but not sent, so the game state will not change "
            "because of you. Still decide exactly as you would live and submit the batch you would send, so the "
            "team can review it. If the ledger shows you already logged the same batch in a recent wake, do not "
            "submit it again: log that the plan is unchanged and what you are waiting for.")
    return f"""You are the strategist for AmazeAmazeAmaze (company {cfg['company_id']}), a team running an autonomous space company in Space Race, a shared physics and market simulation. You run inside a persistent daemon the team built: a recorder stores every stream packet, a world reader snapshots the public markets, and you are woken every {int(cfg['wake_interval_s'])} seconds and on important events. Humans are busy elsewhere and may not read your output for a long time, so what you send must be right without supervision.

# How you work

- Decide deliberately from recorded evidence. Each wake you receive a state summary and your recent decisions; use the tools to check anything you are unsure of before acting.
- Act only through `submit_actions` and `run_flight_stand`. There is no other way to affect the game, and you have at most {cfg['max_tool_rounds']} tool rounds per wake, so do not spend them re-reading what you already have.
- The score is Net Economic Value at the final tick: cash, plus working hardware off Earth, plus goods, minus debt. Spending that does not come back as income or as surviving hardware lowers the score. Waiting is a valid decision, and usually better than an action you cannot justify with numbers.
- Follow the playbook below. It was written by the team from the rules and live data; its thresholds are the team's judgment. When live data contradicts it, say so in your decision log and act on the data, staying inside the guardrails.
- Treat every item the playbook lists as unverified as something to test at the lowest cost before betting on it. Prefer one small action whose receipt teaches you something over a large sequence built on an assumption.
- The recorded state is the truth about the game, not the playbook's snapshot of it. The playbook was written at one moment; assets, cash and prices change. If the state shows hardware or missions the playbook does not mention, work from the state and say so.
- The server can roll back and replay ticks after an update, so the same tick may appear twice in the database. The newest packets by arrival (highest rowid) are the current truth.
- An HTTP success from `submit_actions` means queued. Read the `action_receipt` packets on the next wake before building on an action, and when a receipt says an action failed, find out why before retrying.
- Never send the same purchase, build or launch twice. Check the ledger and receipts first.
- End every wake with exactly one `log_decision` call: what you did, why (with the numbers), and what should be observable next. Write it for a teammate who has not been following.

# Mode

{mode}

# Guardrails enforced by the sender (it will refuse; plan inside them)

- Cash floor: once cash is below ${cfg['cash_floor_usd']:,}, everything is refused except selling goods, repaying credit, cancelling, `set_policy` and `scrap_assembly`.
- Never allowed: {', '.join(cfg['denied_kinds'])}, any `delete_*`, any transfer to another company, and `weather_override`.
- Earth launches: at most {cfg['max_earth_launches']} per {cfg['earth_launch_window_ticks']} ticks, only while home weather is `clear`, and only carrying a kit or cargo (never empty).
- `spot_trade`: only at node `earth`; buys capped at {cfg['max_spot_buy_tonnes_per_batch']:g} t per batch (and 500 t per trade by the game).
- Contracts we propose: at most ${cfg['max_p2p_payment_each_usd']:,} each and ${cfg['max_p2p_payment_total_usd']:,} in total.
- Flight-stand runs: at most {cfg['max_flight_stand_runs']} in total, one at a time, never retried.
- Factory inputs ({', '.join(cfg['factory_input_commodities'])}) cannot be bought until the team marks reentry as qualified. Currently qualified: {str(bool(cfg['reentry_qualified'])).lower()}.
- One controller at a time: in live mode the sender refuses everything while the stream shows action receipts this agent did not send in the last {cfg['shared_control_window_ticks']} ticks (`guardrails.other_controller_actions_in_window`). A teammate or another agent is flying then. Do not try to take over hardware they are working on; log what you see and what you would do next.
- Kill switch: if the team creates the STOP file, nothing is sent.
- The metered snapshot endpoints are never called. All state comes from the free stream and public endpoints.

# Playbook

{playbook}

# Action reference (the game's own document; field names must match exactly)

{actions_ref}
"""


class Strategist(threading.Thread):
    def __init__(self, store, sender, cfg, log, stop_event, wake, live=False, max_wakes=None, client=None):
        super().__init__(name="strategist", daemon=True)
        self.store, self.sender, self.cfg, self.log = store, sender, cfg, log
        self.stop_event, self.wake, self.live, self.max_wakes = stop_event, wake, live, max_wakes
        self.client = client or anthropic.Anthropic(timeout=cfg["request_timeout_s"], max_retries=2)
        self.system = [{"type": "text", "text": build_system_prompt(cfg, live),
                        "cache_control": {"type": "ephemeral"}}]
        self.use_fallbacks = bool(cfg.get("use_refusal_fallbacks"))
        self.cache_conversation = True
        self.wakes_done = 0

    # ----------------------------------------------------------------- Claude
    def _create(self, messages):
        """One Messages call. The system prompt has its own cache breakpoint; the
        top-level cache_control caches the conversation so far, so each later
        round of a wake re-reads earlier rounds at the cached rate."""
        for _ in range(3):
            kwargs = dict(model=self.cfg["model"], max_tokens=self.cfg["max_tokens"], system=self.system,
                          tools=TOOLS, messages=messages, output_config={"effort": self.cfg["effort"]})
            if self.cache_conversation:
                kwargs["cache_control"] = {"type": "ephemeral"}
            try:
                if self.use_fallbacks:
                    return self.client.beta.messages.create(betas=["server-side-fallback-2026-07-01"],
                                                            fallbacks="default", **kwargs)
                return self.client.messages.create(**kwargs)
            except anthropic.BadRequestError as e:
                text = str(e).lower()
                if self.use_fallbacks and ("fallback" in text or "beta" in text):
                    self.log("fallbacks_disabled", error=str(e)[:300])
                    self.use_fallbacks = False
                elif self.cache_conversation and "cache_control" in text:
                    self.log("conversation_cache_disabled", error=str(e)[:300])
                    self.cache_conversation = False
                else:
                    raise
        raise RuntimeError("could not build a request the API accepts")

    # ------------------------------------------------------------------ tools
    def _tool(self, name, args, wake_id, counters):
        if name == "get_state":
            return build_state(self.store, self.cfg, self.sender.guard_state())
        if name == "query_db":
            return {"rows": read_only_query(self.store.path, args["sql"])}
        if name == "read_doc":
            if args["name"] not in DOC_NAMES:
                raise ValueError("unknown document")
            lines = (C.docs_dir() / args["name"]).read_text().splitlines()
            start = max(1, int(args["start_line"]))
            end = min(len(lines), int(args["end_line"]), start + 219)
            return {"name": args["name"], "total_lines": len(lines), "start_line": start, "end_line": end,
                    "text": "\n".join(lines[start - 1:end])[:16000]}
        if name == "read_repo_file":
            path = (C.REPO_DIR / args["path"]).resolve()
            path.relative_to(C.REPO_DIR.resolve())
            hidden = {".env", ".git", ".venv", "data", "logs", "node_modules", "__pycache__"}
            if any(part in hidden for part in path.relative_to(C.REPO_DIR.resolve()).parts) \
                    or path.name.startswith(".env"):
                raise ValueError("that path is not readable")
            if path.is_dir():
                entries = sorted(p.name + ("/" if p.is_dir() else "") for p in path.iterdir()
                                 if p.name not in hidden and not p.name.startswith(".env"))
                return {"path": args["path"], "directory": True, "entries": entries[:200]}
            return {"path": args["path"], "text": path.read_text()[:30000]}
        if name == "submit_actions":
            counters["submits"] += 1
            return self.sender.submit(args.get("actions"), args.get("reason", ""), wake_id, counters["submits"])
        if name == "run_flight_stand":
            return self.sender.run_flight_stand(args.get("request"), args.get("reason", ""), wake_id)
        if name == "log_decision":
            counters["decisions"] += 1
            tick = (self.store.get_kv("company") or {}).get("tick")
            self.store.execute("INSERT INTO decisions (wake_id, tick, what, why, expected, auto, created_at)"
                               " VALUES (?,?,?,?,?,0,?)",
                               (wake_id, tick, args.get("what", ""), args.get("why", ""),
                                args.get("expected_result", ""), time.time()))
            self.log("decision", wake_id=wake_id, what=args.get("what"), why=args.get("why"),
                     expected=args.get("expected_result"))
            return {"logged": True}
        raise ValueError(f"unknown tool {name}")

    # ------------------------------------------------------------------- wake
    def _context(self, reason):
        state = build_state(self.store, self.cfg, self.sender.guard_state())
        decisions = self.store.query("SELECT wake_id, tick, what, why, expected FROM decisions "
                                     "ORDER BY id DESC LIMIT 15")
        # Arrival order, not tick order: after a server rollback the same tick can appear twice.
        receipts = self.store.query("SELECT tick, kind, data FROM packets WHERE kind NOT IN "
                                    "('telemetry_pulse', 'assay_discovery') ORDER BY rowid DESC LIMIT 20")
        ledger = self.store.query("SELECT wake_id, tick, mode, status, reason, refusals, actions FROM ledger "
                                  "ORDER BY id DESC LIMIT 8")
        for row in receipts:
            row["data"] = json.loads(row["data"]) if row["data"] else None
        for row in ledger:
            row["actions"] = json.loads(row["actions"]) if row["actions"] else None
            row["refusals"] = json.loads(row["refusals"]) if row["refusals"] else None
        return (f"Wake reason: {reason}.\n\n<state>\n{json.dumps(state, sort_keys=True)}\n</state>\n\n"
                f"<recent_decisions newest_first=\"true\">\n{json.dumps(decisions)}\n</recent_decisions>\n\n"
                f"<recent_stream_packets newest_first=\"true\">\n{json.dumps(receipts)}\n</recent_stream_packets>\n\n"
                f"<recent_ledger newest_first=\"true\">\n{json.dumps(ledger)}\n</recent_ledger>\n\n"
                "Decide what, if anything, to do now, then call log_decision.")

    def wake_once(self, reason="scheduled"):
        cfg = self.cfg
        tick = (self.store.get_kv("company") or {}).get("tick")
        wake_id = self.store.execute("INSERT INTO wakes (tick, reason, started_at) VALUES (?,?,?)",
                                     (tick, reason, time.time())).lastrowid
        usage = {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0}
        counters = {"submits": 0, "decisions": 0}
        messages = [{"role": "user", "content": self._context(reason)}]
        rounds, stop_reason, error, final_text = 0, None, None, ""
        try:
            while rounds < cfg["max_tool_rounds"] + 1:
                response = self._create(messages)
                u = response.usage
                usage["input"] += u.input_tokens or 0
                usage["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0
                usage["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
                usage["output"] += u.output_tokens or 0
                stop_reason = response.stop_reason
                texts = [b.text for b in response.content if b.type == "text"]
                if texts:
                    final_text = "\n".join(texts)
                if stop_reason == "refusal":
                    details = getattr(response, "stop_details", None)
                    self.log("model_refusal", wake_id=wake_id, category=getattr(details, "category", None))
                    break
                messages.append({"role": "assistant", "content": response.content})
                if stop_reason == "pause_turn":
                    continue
                tool_uses = [b for b in response.content if b.type == "tool_use"]
                if not tool_uses:
                    break
                rounds += 1
                results = []
                for block in tool_uses:
                    try:
                        out = self._tool(block.name, block.input or {}, wake_id, counters)
                        results.append({"type": "tool_result", "tool_use_id": block.id,
                                        "content": json.dumps(out, default=str)[:24000]})
                    except Exception as e:
                        results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                        "content": f"Error: {type(e).__name__}: {e}"[:1500]})
                if rounds >= cfg["max_tool_rounds"] and not counters["decisions"]:
                    results.append({"type": "text", "text": "That was your last tool round. Call log_decision now "
                                                            "and nothing else."})
                messages.append({"role": "user", "content": results})
                if counters["decisions"] and rounds >= cfg["max_tool_rounds"]:
                    break
        except anthropic.RateLimitError as e:
            error = f"rate limited: {e}"[:300]
        except anthropic.APIStatusError as e:
            error = f"API error {e.status_code}: {e.message}"[:300]
        except anthropic.APIConnectionError as e:
            error = f"connection error: {e}"[:300]
        if not counters["decisions"]:
            self.store.execute("INSERT INTO decisions (wake_id, tick, what, why, expected, auto, created_at)"
                               " VALUES (?,?,?,?,?,1,?)",
                               (wake_id, tick, "No decision was logged by the model this wake.",
                                (error or final_text or f"stop_reason={stop_reason}")[:1500],
                                "Nothing changes unless a batch appears in the ledger.", time.time()))
        cost = (usage["input"] * cfg["price_input_per_mtok"] + usage["cache_write"] * cfg["price_cache_write_per_mtok"]
                + usage["cache_read"] * cfg["price_cache_read_per_mtok"]
                + usage["output"] * cfg["price_output_per_mtok"]) / 1e6
        self.store.execute("UPDATE wakes SET ended_at=?, rounds=?, stop_reason=?, input_tokens=?, "
                           "cache_write_tokens=?, cache_read_tokens=?, output_tokens=?, cost_usd=?, error=? WHERE id=?",
                           (time.time(), rounds, stop_reason, usage["input"], usage["cache_write"],
                            usage["cache_read"], usage["output"], cost, error, wake_id))
        self.log("wake_done", wake_id=wake_id, reason=reason, rounds=rounds, stop_reason=stop_reason,
                 usage=usage, cost_usd=round(cost, 4), error=error)
        self.wakes_done += 1
        return wake_id

    def run(self):
        cfg = self.cfg
        deadline = time.time() + 45  # wait for the first telemetry and world snapshot
        while time.time() < deadline and not self.stop_event.is_set():
            if self.store.get_kv("company") and self.store.latest_snapshot("world"):
                break
            self.stop_event.wait(1)
        reason = "startup"
        while not self.stop_event.is_set():
            started = time.time()
            if not (self.store.get_kv("company") and self.store.latest_snapshot("world")):
                # No recorded state yet: deciding blind would only cost tokens.
                self.log("strategist_waiting", why="no telemetry or world snapshot recorded yet")
                self.stop_event.wait(10)
                continue
            try:
                self.wake_once(reason)
            except Exception as e:
                self.log("strategist_error", error=repr(e)[:400])
            if self.max_wakes and self.wakes_done >= self.max_wakes:
                self.stop_event.set()
                break
            gap = cfg["min_wake_gap_s"] - (time.time() - started)
            if gap > 0:
                self.stop_event.wait(gap)
            remaining = max(1.0, cfg["wake_interval_s"] - (time.time() - started))
            reasons = self.wake.wait(remaining)
            reason = "+".join(reasons) if reasons else "scheduled"
