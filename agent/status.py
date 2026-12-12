"""Read-only status page: http://localhost:8787/ and /status.json."""
import html
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .world import build_state


def collect_status(store, sender, cfg):
    state = build_state(store, cfg, sender.guard_state())
    decisions = store.query("SELECT d.id, d.wake_id, d.tick, d.what, d.why, d.expected, d.auto, d.created_at, "
                            "w.reason AS wake_reason FROM decisions d LEFT JOIN wakes w ON w.id = d.wake_id "
                            "ORDER BY d.id DESC LIMIT 30")
    ledger = store.query("SELECT id, wake_id, tick, mode, status, reason, refusals, actions, idempotency_key, "
                         "created_at FROM ledger ORDER BY id DESC LIMIT 30")
    for row in ledger:
        row["actions"] = json.loads(row["actions"]) if row["actions"] else []
        row["refusals"] = json.loads(row["refusals"]) if row["refusals"] else []
    receipts = store.query("SELECT tick, kind, data FROM packets WHERE kind NOT IN "
                           "('telemetry_pulse', 'assay_discovery') ORDER BY rowid DESC LIMIT 20")
    for row in receipts:
        row["data"] = json.loads(row["data"]) if row["data"] else None
    wakes = store.query("SELECT COUNT(*) AS n, SUM(cost_usd) AS cost, SUM(input_tokens) AS input, "
                        "SUM(cache_read_tokens) AS cache_read, SUM(cache_write_tokens) AS cache_write, "
                        "SUM(output_tokens) AS output, MIN(started_at) AS first, MAX(ended_at) AS last FROM wakes")[0]
    packets = store.scalar("SELECT COUNT(*) FROM packets", default=0)
    return {"agent": {"mode": sender.mode, "model": cfg["model"], "effort": cfg["effort"],
                      "kill_switch_present": sender.stopped(), "packets_recorded": packets,
                      "wakes": wakes, "generated_at": time.strftime("%H:%M:%S")},
            "state": state, "decisions": decisions, "ledger": ledger, "stream_events": receipts}


def _money(v):
    return "—" if v is None else f"${v:,.0f}"


def render(status):
    e = html.escape
    agent, state = status["agent"], status["state"]
    company, score, clock = state.get("company") or {}, state.get("our_score") or {}, state.get("clock") or {}
    rules = state.get("launch_rules") or {}
    guard = state.get("guardrails") or {}
    live = agent["mode"] == "live"
    rows_asm = "".join(
        f"<tr><td>{e(str(a.get('label') or a.get('assembly_id')))}</td><td>{e(str(a.get('node_id')))}</td>"
        f"<td class=n>{(a.get('health') or 0) * 100:.0f}%</td><td class=n>{a.get('fuel_t')}</td>"
        f"<td class=n>{a.get('bus_temp_k')}</td><td>{'fault' if a.get('has_fault') else 'ok'}</td></tr>"
        for a in company.get("assemblies") or []) or "<tr><td colspan=6>none</td></tr>"
    rows_dec = "".join(
        f"<tr><td class=n>{d['tick']}</td><td>{e(str(d.get('wake_reason') or ''))}</td>"
        f"<td><b>{e(d['what'] or '')}</b><br><span class=m>{e(d['why'] or '')}</span><br>"
        f"<span class=x>Expect: {e(d['expected'] or '')}</span></td></tr>"
        for d in status["decisions"]) or "<tr><td colspan=3>no decisions yet</td></tr>"
    rows_led = "".join(
        f"<tr><td class=n>{l['tick']}</td><td>{e(l['mode'])}</td><td><span class='tag {e(l['status'])}'>{e(l['status'])}</span></td>"
        f"<td>{e(', '.join(a.get('kind', '?') for a in l['actions']))}<br><span class=m>{e(l['reason'] or '')}</span>"
        f"{'<br><span class=x>' + e('; '.join(str(r) for r in l['refusals'])) + '</span>' if l['refusals'] else ''}</td></tr>"
        for l in status["ledger"]) or "<tr><td colspan=4>nothing submitted yet</td></tr>"
    risks = " · ".join(f"{k} {v}%" for k, v in (rules.get("collision_risk_pct_info_only") or {}).items())
    served = " · ".join(f"{k} {v}%" for k, v in (rules.get("served_pct_info_only") or {}).items())
    debris = " · ".join(f"{k} {v} t" for k, v in (rules.get("debris_t_by_orbit") or {}).items())
    ranking = state.get("mission_ranking") or {}
    assume = ranking.get("assumptions") or {}

    def mission_row(c, place):
        blockers = c.get("blockers") or []
        status_cell = (f"<span class='tag refused'>blocked</span><br><span class=x>{e('; '.join(blockers))}</span>"
                       if blockers else f"<span class='tag queued'>rank {place}</span>")
        income = c.get("income_per_tick_now")
        income_cell = f"${income:,}" if income is not None else f"margin {_money(c.get('gross_margin_usd'))} per flight"
        return (f"<tr><td><b>{e(c['mission'])}</b><br><span class=m>{c.get('payload_t')} t · outlay "
                f"{_money(c.get('cash_outlay_usd'))}</span></td><td class=n>{income_cell}</td>"
                f"<td class=n>{c.get('payback_ticks') if c.get('payback_ticks') is not None else '—'}</td>"
                f"<td class=n>{_money(c.get('expected_added_value_usd'))}</td><td>{status_cell}</td></tr>")

    rows_rank = "".join(mission_row(c, i + 1) for i, c in enumerate(ranking.get("ranked") or [])) \
        + "".join(mission_row(c, None) for c in ranking.get("blocked") or []) \
        or "<tr><td colspan=5>waiting for market data</td></tr>"
    wear = state.get("hardware_wear") or {}
    wakes = agent["wakes"]
    hours = max(((wakes.get("last") or 0) - (wakes.get("first") or 0)) / 3600, 1e-9)
    cost_line = (f"{wakes['n']} wakes · ${wakes['cost'] or 0:.2f} of Claude usage"
                 + (f" · about ${(wakes['cost'] or 0) / hours:.2f} per hour" if wakes["n"] and wakes["n"] > 1 else ""))
    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="5"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>AmazeAmazeAmaze agent status</title><style>
body{{margin:0;background:#101216;color:#eceae4;font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}}
main{{max-width:1100px;margin:0 auto;padding:28px 20px 60px}} h1{{font-size:26px;margin:0 0 4px}} h2{{font-size:18px;margin:30px 0 8px}}
.m{{color:#a2a8b3}} .x{{color:#e3ae52}} td .m,td .x{{white-space:pre-line}} .grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:16px 0}}
.card{{background:#181b21;border:1px solid #2c313a;border-radius:10px;padding:12px 14px}} .card b{{display:block;font-size:22px}}
table{{width:100%;border-collapse:collapse;background:#181b21;border:1px solid #2c313a;border-radius:10px}}
th,td{{text-align:left;vertical-align:top;padding:8px 10px;border-bottom:1px solid #2c313a;font-size:14px}}
th{{color:#a2a8b3;font-size:12px;text-transform:uppercase;letter-spacing:.04em}} td.n{{text-align:right;white-space:nowrap}}
.tag{{padding:1px 8px;border-radius:999px;font-size:12px;font-weight:600;background:#2c313a}}
.tag.queued,.tag.logged{{background:#16291f;color:#5fc592}} .tag.refused,.tag.rejected,.tag.transport_error{{background:#321a17;color:#f08678}}
.mode{{display:inline-block;padding:3px 12px;border-radius:999px;font-weight:700;background:{'#16291f' if live else '#2d2414'};color:{'#5fc592' if live else '#e3ae52'}}}
@media(max-width:800px){{.grid{{grid-template-columns:1fr 1fr}}}}
</style></head><body><main>
<h1>AmazeAmazeAmaze · autonomous strategist</h1>
<p class=m><span class=mode>{'LIVE' if live else 'DRY RUN'}</span> &nbsp; {e(agent['model'])} at {e(agent['effort'])} effort ·
{agent['packets_recorded']:,} stream packets recorded · {e(cost_line)} · page generated {agent['generated_at']}
{' · <b style="color:#f08678">KILL SWITCH ON</b>' if agent['kill_switch_present'] else ''}
{' · <b style="color:#e3ae52">HOLDING: another controller is flying (' + str(guard.get('other_controller_actions_in_window')) + ' of its actions in the last ' + str(guard.get('shared_control_window_ticks')) + ' ticks)</b>' if guard.get('holding_for_other_controller') else ''}
{' · another controller sent ' + str(guard.get('other_controller_actions_in_window')) + ' actions in the last ' + str(guard.get('shared_control_window_ticks')) + ' ticks' if guard.get('other_controller_actions_in_window') and not guard.get('holding_for_other_controller') else ''}</p>
<div class=grid>
<div class=card><b>{clock.get('tick', '—')}</b><span class=m>tick · {clock.get('ticks_left', '—')} left</span></div>
<div class=card><b>{_money(company.get('cash'))}</b><span class=m>cash · floor {_money(guard.get('cash_floor_usd'))}</span></div>
<div class=card><b>{_money(score.get('net_economic_value'))}</b><span class=m>net value · rank {score.get('rank', '—')} of {score.get('of', '—')}</span></div>
<div class=card><b>{e(str(rules.get('weather_at_home')))}</b><span class=m>weather at home pad</span></div>
</div>
<h2>Assemblies</h2>
<table><tr><th>Assembly</th><th>Node</th><th>Health</th><th>Fuel t</th><th>Bus K</th><th>State</th></tr>{rows_asm}</table>
<h2>Mission ranking, recomputed from live prices</h2>
<table><tr><th>Mission</th><th>Income per tick now</th><th>Payback ticks</th><th>Expected added value</th><th>Status</th></tr>{rows_rank}</table>
<p class=m>{e(str(ranking.get('source') or ''))}. Assumes {assume.get('lead_ticks_to_first_income')} ticks to first income,
{assume.get('survival_chance')} survival chance, future prices at {assume.get('future_price_factor')} of today's, and
{_money(assume.get('flight_cost_not_recovered_usd'))} per flight that does not come back.</p>
<h2>Launch-rule readings</h2>
<table>
<tr><th>Rule</th><th>Reading</th></tr>
<tr><td>Payback must be under</td><td>{rules.get('payback_limit_ticks')} ticks (a quarter of the ticks left)</td></tr>
<tr><td>Target orbit</td><td>{e(str(rules.get('target_orbit')))}: {rules.get('target_orbit_debris_t')} t of debris ·
{'clean' if rules.get('target_orbit_clean') else 'HOLD'} (hold above {rules.get('debris_hold_above_t')} t)</td></tr>
<tr><td>Debris by orbit</td><td>{e(debris)}</td></tr>
<tr><td>Hardware wear measured</td><td>{wear.get('conjunctions_dodged', 0)} conjunctions dodged ·
{wear.get('debris_or_collision_events', 0)} debris or collision events ·
{e('; '.join(f"{a['assembly_id']} health {a.get('health_last')} ({a.get('health_change_per_tick', 0):+.4f} per tick)" for a in wear.get('assemblies') or []) or 'no assemblies observed')}</td></tr>
<tr><td>Collision risk (information only)</td><td>{e(risks)}</td></tr>
<tr><td>Demand served (information only)</td><td>{e(served)}</td></tr>
<tr><td>Assemblies needing attention</td><td>{e(', '.join(rules.get('assemblies_needing_attention') or []) or 'none')}</td></tr>
<tr><td>Guardrail counters</td><td>Earth launches {guard.get('earth_launches_used')} of {guard.get('earth_launches_allowed')} per {guard.get('earth_launch_window_ticks')} ticks ·
contracts proposed {_money(guard.get('p2p_proposed_usd'))} of {_money(guard.get('p2p_cap_total_usd'))} · flight-stand runs {guard.get('flight_stand_runs_used')} of {guard.get('flight_stand_runs_allowed')}</td></tr>
</table>
<h2>Decisions (newest first)</h2>
<table><tr><th>Tick</th><th>Woken by</th><th>Decision, reason, expectation</th></tr>{rows_dec}</table>
<h2>Action ledger (newest first)</h2>
<table><tr><th>Tick</th><th>Mode</th><th>Status</th><th>Actions</th></tr>{rows_led}</table>
<p class=m>Machine-readable copy at <a style="color:#8aa9ff" href="/status.json">/status.json</a>.</p>
</main></body></html>"""


class StatusServer(threading.Thread):
    def __init__(self, store, sender, cfg, log):
        super().__init__(name="status", daemon=True)
        self.store, self.sender, self.cfg, self.log = store, sender, cfg, log
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                try:
                    status = collect_status(outer.store, outer.sender, outer.cfg)
                    if self.path.startswith("/status.json"):
                        body, ctype = json.dumps(status, default=str).encode(), "application/json"
                    elif self.path in ("/", "/index.html"):
                        body, ctype = render(status).encode(), "text/html; charset=utf-8"
                    else:
                        self.send_error(404)
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(len(body)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(body)
                except Exception as e:  # never let a bad row take the page down
                    self.send_error(500, explain=repr(e)[:200])

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", cfg["status_port"]), Handler)

    def run(self):
        self.httpd.serve_forever(poll_interval=0.5)

    def shutdown(self):
        self.httpd.shutdown()
