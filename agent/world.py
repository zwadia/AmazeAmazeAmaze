"""World reader: free public endpoints -> compact snapshots -> one state summary."""
import json
import threading
import time

SHELLS = ["leo_return", "leo_freeflyer", "leo_equatorial", "sso_polar", "meo_ring", "geo_ring",
          "lunar_gateway", "llo_depot"]
PRICE_KEYS = ["lox", "lch4", "lh2", "refined_rare", "silicon", "water_ice", "structural_parts", "avionics",
              "zero_g_biopharma", "zblan_fiber", "zero_g_semiconductors"]
LISTING_WORDS = ("reentry", "capsule", "heavy", "biopharma", "factory", "zero-g", "zero_g", "site",
                 "step_site", "solar", "controller", "landing")
PRIORITY_WORDS = ("reentry", "capsule", "heavy", "biopharma", "factory", "zero-g", "zero_g")


def collect(api, cfg):
    """One pass over the free endpoints. Returns a compact dict (a few KB)."""
    out = {}
    event = api.get("/v1/event", auth=False)
    tick = event.get("tick")
    out["clock"] = {"tick": tick, "paused": event.get("paused"), "tick_ms": event.get("tick_ms"),
                    "match_ticks": event.get("default_match_ticks"),
                    "ticks_left": (event.get("default_match_ticks") or 0) - (tick or 0),
                    "teams": event.get("enrolled_teams")}

    macro = api.get("/v1/market/macro", auth=False)
    out["markets"] = {k: {"price": round(v["clearing_price_usd"], 1), "base_price": v["base_price_usd"],
                          "served_pct": round(100 * v["saturation_ratio"], 1),
                          "world_supply": round(v["tick_world_supply"], 2),
                          "demand_capacity": round(v["demand_capacity"], 1), "unit": v.get("unit_label")}
                      for k, v in (macro.get("sectors") or {}).items()}

    board = api.get("/v1/leaderboard")
    rows = board.get("leaderboard") or []
    nev = {r["score"]["company_id"]: round(r["score"].get("net_economic_value") or 0) for r in rows}
    out["nev_by_company"] = nev
    out["leaderboard_top"] = [{"rank": r["rank"], "name": r["score"].get("name"),
                               "company_id": r["score"]["company_id"],
                               "nev": round(r["score"].get("net_economic_value") or 0),
                               "off_earth_assets": round(r["score"].get("physical_off_earth_assets_value") or 0)}
                              for r in rows[:6]]
    mine = [r for r in rows if r["score"]["company_id"] == cfg["company_id"]]
    if mine:
        s = mine[0]["score"]
        keep = ["net_economic_value", "cash", "credit_debt", "fleet_value", "physical_off_earth_assets_value",
                "infrastructure_value", "inventory_value", "depot_inventory_value", "escrowed_cash",
                "dsn_downlink_cost", "earth_orbit_achieved", "vacuum_shipyard_deployed", "assembly_count",
                "beamed_power_revenue_usd", "orbital_compute_revenue_usd", "utility_revenue",
                "contracts_completed", "rfp_wins", "rud_count", "brownout_ticks", "overheat_ticks", "penalties"]
        out["our_score"] = {"rank": mine[0]["rank"], "of": len(rows),
                            **{k: (round(s[k], 2) if isinstance(s.get(k), float) else s.get(k)) for k in keep}}
    out["field"] = {"teams": len(rows), "in_orbit": sum(1 for r in rows if r["score"].get("earth_orbit_achieved")),
                    "above_4_2m": sum(1 for r in rows if (r["score"].get("net_economic_value") or 0) > 4.2e6)}

    rfps = api.get("/v1/rfps")
    out["rfps"] = [{"id": x["id"], "title": x.get("title"), "kind": x.get("kind"), "commodity": x.get("commodity"),
                    "quantity": x.get("quantity"), "payout": x.get("payout"), "target_node": x.get("target_node"),
                    "bid_deadline_tick": x.get("bid_deadline_tick"), "deadline_tick": x.get("deadline_tick"),
                    "bid_count": x.get("bid_count"), "max_winners": x.get("max_winners"),
                    "open_for_bids": (x.get("bid_deadline_tick") or 0) > (tick or 0)}
                   for x in (rfps.get("rfps") or [])]

    listings = api.get("/v1/p2p/listings")
    picked = []
    for x in (listings.get("listings") or []):
        text = (x.get("description") or "")
        low = text.lower()
        if any(w in low for w in LISTING_WORDS):
            # Things Track A needs (a way down, a bigger rocket, a factory) sort first.
            rank = 0 if any(w in low for w in PRIORITY_WORDS) else 1
            picked.append((rank, {"id": x.get("id") or x.get("listing_id"), "company_id": x.get("company_id"),
                                  "service_kind": x.get("service_kind"), "unit_price": x.get("unit_price"),
                                  "node_id": x.get("node_id"), "description": text[:240]}))
    picked.sort(key=lambda item: item[0])
    out["listings_total"] = len(listings.get("listings") or [])
    out["listings_of_interest"] = [item[1] for item in picked[:30]]

    catalog = api.get("/v1/catalog", auth=False)
    nodes = {n["id"]: n for n in catalog.get("nodes") or []}
    out["orbits"] = {sid: {"debris_t": round(nodes[sid]["orbital_debris_t"], 2),
                           "collision_risk_pct": round(nodes[sid]["collision_risk_pct"], 1)}
                     for sid in SHELLS if sid in nodes}
    out["recent_impacts"] = [{"id": x.get("id"), "tick": x.get("tick"), "kind": x.get("kind"),
                              "node_id": x.get("node_id"), "debris_added_t": x.get("debris_added_t"),
                              "hit_an_assembly": x.get("affected_assembly_id") is not None,
                              "rel_vel_kms": x.get("rel_vel_kms")}
                             for x in (catalog.get("recent_impacts") or [])][:12]
    prices = (catalog.get("spot_prices_by_hub") or {}).get(cfg["home_spaceport_id"]) or {}
    out["home_prices_per_t"] = {k: round(prices[k]) for k in PRICE_KEYS if k in prices}
    return tick, out


class WorldReader(threading.Thread):
    def __init__(self, api, store, cfg, log, stop_event, wake):
        super().__init__(name="world", daemon=True)
        self.api, self.store, self.cfg, self.log = api, store, cfg, log
        self.stop_event, self.wake = stop_event, wake

    def poll_once(self):
        tick, snap = collect(self.api, self.cfg)
        seen = set(self.store.get_kv("rfp_ids_seen", []))
        current = {x["id"] for x in snap["rfps"]}
        fresh = [x for x in snap["rfps"] if x["id"] not in seen and x["open_for_bids"]]
        if seen and fresh:
            self.log("new_rfp", ids=[x["id"] for x in fresh])
            self.wake.trigger("new_rfp")
        self.store.set_kv("rfp_ids_seen", sorted(seen | current))
        self.store.add_snapshot(tick, "world", snap)
        return snap

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.poll_once()
            except Exception as e:
                self.log("world_error", error=repr(e)[:300])
            self.stop_event.wait(self.cfg["world_poll_s"])


def _trend(store, snap, back=10):
    """Change in market prices and in each top team's value versus an older snapshot."""
    old = store.latest_snapshot("world", offset=back) or store.latest_snapshot("world", offset=1)
    if not old or old["tick"] is None or snap.get("clock", {}).get("tick") in (None, old["tick"]):
        return None
    dt = snap["clock"]["tick"] - old["tick"]
    if dt <= 0:
        return None
    out = {"over_ticks": dt, "market_price_change": {}, "nev_per_tick": {}}
    for k, v in snap.get("markets", {}).items():
        prev = (old["data"].get("markets") or {}).get(k)
        if prev:
            out["market_price_change"][k] = {"price_from": prev["price"], "price_to": v["price"],
                                             "served_pct_from": prev["served_pct"], "served_pct_to": v["served_pct"]}
    prev_nev = old["data"].get("nev_by_company") or {}
    for row in snap.get("leaderboard_top", []):
        if row["company_id"] in prev_nev:
            out["nev_per_tick"][row["name"]] = round((row["nev"] - prev_nev[row["company_id"]]) / dt)
    return out


def build_state(store, cfg, guard_state=None):
    """The compact state the strategist and the status page read."""
    latest = store.latest_snapshot("world")
    snap = dict(latest["data"]) if latest else {}
    snap.pop("nev_by_company", None)
    company = store.get_kv("company") or {}
    assemblies = [{k: a.get(k) for k in ("assembly_id", "label", "node_id", "in_transit", "link_tier", "health",
                                         "fuel_t", "battery_kwh", "power_ratio", "bus_temp_k", "has_fault")}
                  for a in company.get("assemblies") or []]
    weather = company.get("home_weather") or {}
    state = {
        "as_of": {"stream_tick": company.get("tick"), "world_tick": (snap.get("clock") or {}).get("tick"),
                  "local_time": time.strftime("%H:%M:%S")},
        "clock": snap.get("clock"),
        "company": {"cash": company.get("cash"), "credit_debt": company.get("credit_debt"),
                    "beamed_power_revenue_usd": company.get("beamed_power_revenue_usd"),
                    "orbital_compute_revenue_usd": company.get("orbital_compute_revenue_usd"),
                    "in_transit_count": company.get("in_transit_count"),
                    "command_queue_len": company.get("command_queue_len"),
                    "home_spaceport_id": company.get("home_spaceport_id"),
                    "home_weather": {k: weather.get(k) for k in ("clearance", "wind_shear_ms", "lightning_risk",
                                                                 "next_clear_eta_ticks")},
                    "assemblies": assemblies},
        "our_score": snap.get("our_score"),
        "markets": snap.get("markets"),
        "orbits": snap.get("orbits"),
        "home_prices_per_t": snap.get("home_prices_per_t"),
        "field": snap.get("field"),
        "leaderboard_top": snap.get("leaderboard_top"),
        "recent_impacts": snap.get("recent_impacts"),
        "rfps": snap.get("rfps"),
        "listings_total": snap.get("listings_total"),
        "listings_of_interest": snap.get("listings_of_interest"),
    }
    if latest:
        state["trend"] = _trend(store, latest["data"])
    state["launch_rules"] = launch_rule_readings(state, cfg)
    state["mission_ranking"] = mission_ranking(state, cfg)
    state["hardware_wear"] = wear_summary(store)
    from_file = read_mission_ranking(cfg)
    if from_file is not None:
        state["mission_ranking_from_file"] = from_file
    if guard_state is not None:
        state["guardrails"] = guard_state
    return state


def read_mission_ranking(cfg, repo_dir=None):
    """HOOK for the team's decision engine: return its ranked mission list, if it has written one.

    The engine (branch `catalina/logistics-optimization`) only needs to write a JSON
    file at one of `mission_ranking_files`; nothing else in the agent has to change.
    """
    from . import config as C
    root = repo_dir or C.REPO_DIR
    for rel in cfg.get("mission_ranking_files") or []:
        path = root / rel
        if path.is_file():
            text = path.read_text()[:8000]
            try:
                return {"source": rel, "age_s": round(time.time() - path.stat().st_mtime), "ranking": json.loads(text)}
            except ValueError:
                return {"source": rel, "age_s": round(time.time() - path.stat().st_mtime), "ranking_text": text}
    return None


def launch_rule_readings(state, cfg=None):
    """Live readings for the playbook's rules-before-every-launch table (strategy v4)."""
    from . import config as C
    cfg = cfg or C.DEFAULTS
    clock = state.get("clock") or {}
    markets = state.get("markets") or {}
    orbits = state.get("orbits") or {}
    ticks_left = clock.get("ticks_left")
    weather = ((state.get("company") or {}).get("home_weather") or {}).get("clearance")
    unmanaged = [a["assembly_id"] for a in (state.get("company") or {}).get("assemblies") or []
                 if a.get("has_fault") or (a.get("health") is not None and a["health"] < 0.6)]
    target = cfg["target_orbit"]
    debris = {k: v["debris_t"] for k, v in orbits.items()}
    target_debris = debris.get(target)
    return {
        "payback_limit_ticks": round(ticks_left / 4) if ticks_left else None,
        "weather_at_home": weather,
        "target_orbit": target,
        "target_orbit_debris_t": target_debris,
        "debris_hold_above_t": cfg["debris_hold_above_t"],
        "target_orbit_clean": target_debris is not None and target_debris <= cfg["debris_hold_above_t"],
        "debris_t_by_orbit": debris,
        "collision_risk_pct_info_only": {k: v["collision_risk_pct"] for k, v in orbits.items()},
        "served_pct_info_only": {k: v["served_pct"] for k, v in markets.items()},
        "assemblies_needing_attention": unmanaged,
    }


def _batch_input_cost_per_t(prices):
    """Cost per tonne of zero-g biopharma inputs at the home pad (ask is 7% over mid)."""
    batch = 0.25 * prices.get("refined_rare", 58500) + 0.2 * prices.get("silicon", 1584) \
        + 0.8 * prices.get("water_ice", 105)
    return 1.07 * batch / 1.25


def mission_ranking(state, cfg):
    """Rank candidate missions by expected added value by the end of the match (strategy v4).

    expected added value = income per tick x ticks it will earn x chance it survives
                           - the flight cost that does not come back (rocket and propellant)

    The ranking and the blockers come from the team's decision engine,
    `logistics/optimizer.py` by Catalina Buttz, fed with live prices. If that
    module cannot be imported the same arithmetic runs here.
    """
    clock = state.get("clock") or {}
    markets = state.get("markets") or {}
    prices = state.get("home_prices_per_t") or {}
    cash = (state.get("company") or {}).get("cash")
    ticks_left = clock.get("ticks_left")
    if not ticks_left or cash is None or not markets:
        return None
    lead, survive = cfg["mission_lead_ticks"], cfg["mission_survival_chance"]
    price_factor, flight_cost = cfg["future_price_factor"], cfg["flight_cost_not_recovered_usd"]
    limit_t, floor = cfg["rocket_payload_limit_t"], cfg["cash_floor_usd"]
    earning = max(0, ticks_left - lead)
    payback_limit = ticks_left / 4

    candidates = []
    for m in cfg["satellite_missions"]:
        price = (markets.get(m["market"]) or {}).get("price")
        if price is None:
            continue
        income = m["units_per_tick"] * price
        payback = flight_cost / income if income > 0 else None
        extra = []
        if payback is None or payback >= payback_limit:
            extra.append(f"fails the payback rule: {'no income' if payback is None else round(payback)} ticks "
                         f"against a limit of {round(payback_limit)}")
        candidates.append({
            "mission": m["name"], "payload_t": m["payload_t"], "frame": m["frame"], "modules": m["modules"],
            "satellite_cost_usd": m["satellite_cost_usd"], "market": m["market"], "price_now": price,
            "income_per_tick_now": round(income), "payback_ticks": None if payback is None else round(payback),
            "cash_outlay_usd": flight_cost + m["satellite_cost_usd"],
            "_cost": flight_cost, "_revenue": income * earning * price_factor, "_p": survive, "_qualified": True,
            "_extra": extra})

    # Zero-g factory flight: does not decay with time, gated on a qualified return.
    capsule, back_limit = cfg["zero_g_capsule_t"], cfg["zero_g_return_limit_t"]
    bio_price = prices.get("zero_g_biopharma", 241800)
    input_cost = _batch_input_cost_per_t(prices)
    yield_fraction = 0.45 / 1.25
    inputs_t = max(0.0, min(limit_t - capsule, (back_limit - capsule) / yield_fraction))
    product_t = inputs_t * yield_fraction
    candidates.append({
        "mission": "zero_g_factory_flight", "payload_t": round(capsule + inputs_t, 2),
        "inputs_t": round(inputs_t, 2), "product_t": round(product_t, 2), "market": "zero_g_manufacturing",
        "price_now": bio_price, "gross_margin_usd": round(product_t * bio_price - inputs_t * input_cost - flight_cost),
        "cash_outlay_usd": round(flight_cost + inputs_t * input_cost),
        "_cost": flight_cost + inputs_t * input_cost, "_revenue": product_t * bio_price, "_p": survive,
        "_qualified": bool(cfg["reentry_qualified"]),
        "_extra": [] if cfg["reentry_qualified"] else
        ["return not yet qualified on the flight stand (reentry_qualified is false)"]})

    try:
        from logistics.optimizer import Mission  # the team's decision engine
        source = "logistics/optimizer.py (team decision engine) over live prices"
    except Exception:
        Mission = None
        source = "built-in arithmetic over live prices (logistics/optimizer.py not importable)"

    ranked, blocked = [], []
    for c in candidates:
        cost, revenue, p = c.pop("_cost"), c.pop("_revenue"), c.pop("_p")
        qualified, blockers = c.pop("_qualified"), c.pop("_extra")
        if Mission is not None:
            mission = Mission(name=c["mission"], cost=cost, revenue=revenue, success_probability=p,
                              duration_ticks=lead, payload_t=c["payload_t"], payload_limit_t=limit_t,
                              qualified=True)  # qualification is reported by our own blocker text
            value = mission.expected_value
            blockers = blockers + [b for b in mission.blockers(cash, floor, ticks_left)]
        else:
            value = p * revenue - cost
            if c["payload_t"] > limit_t:
                blockers.append("Payload exceeds capacity")
            if lead > ticks_left:
                blockers.append("Insufficient mission time")
            if value <= 0:
                blockers.append("Nonpositive expected return")
        if cash - c["cash_outlay_usd"] < floor:
            blockers.append(f"cash after this mission (${cash - c['cash_outlay_usd']:,.0f}) would be under the "
                            f"${floor:,.0f} floor")
        c["expected_added_value_usd"] = round(value)
        if blockers or not qualified:
            c["blockers"] = blockers
            blocked.append(c)
        else:
            ranked.append(c)
    ranked.sort(key=lambda c: -c["expected_added_value_usd"])
    blocked.sort(key=lambda c: -c["expected_added_value_usd"])
    return {
        "source": source,
        "formula": "expected added value = income per tick x ticks earning x future price factor x survival chance "
                   "- flight cost not recovered; zero-g = survival chance x landed revenue - inputs - flight cost",
        "assumptions": {"ticks_left": ticks_left, "lead_ticks_to_first_income": lead, "ticks_earning": earning,
                        "survival_chance": survive, "future_price_factor": price_factor,
                        "flight_cost_not_recovered_usd": flight_cost, "payback_limit_ticks": round(payback_limit),
                        "note": "lead, survival and price factor are team assumptions; replace them with "
                                "measurements as receipts and telemetry come in"},
        "ranked": ranked,
        "blocked": blocked,
    }


def wear_summary(store, window=400):
    """Health per tick and debris events for our assemblies, from recorded packets.

    This is the measurement the team asked for: how fast hardware wears in an
    orbit, and how often conjunctions are dodged or do damage.
    """
    rows = store.query("SELECT tick, data FROM packets WHERE kind='telemetry_pulse' ORDER BY rowid DESC LIMIT ?",
                       (window,))
    per, previous_tick = {}, None
    for row in reversed(rows):
        if previous_tick is not None and row["tick"] is not None and row["tick"] < previous_tick:
            per = {}  # the server rolled back and replayed: measure only from the replay onward
        previous_tick = row["tick"]
        data = json.loads(row["data"]) if row["data"] else {}
        for a in data.get("assemblies") or []:
            e = per.setdefault(a.get("assembly_id"), {"assembly_id": a.get("assembly_id"),
                                                      "first_tick": row["tick"], "health_first": a.get("health")})
            e.update({"node_id": a.get("node_id"), "last_tick": row["tick"], "health_last": a.get("health"),
                      "bus_temp_k_last": a.get("bus_temp_k"), "has_fault": a.get("has_fault")})
    assemblies = []
    for e in per.values():
        span = (e["last_tick"] or 0) - (e["first_tick"] or 0)
        if span > 0 and e.get("health_first") is not None and e.get("health_last") is not None:
            e["health_change_per_tick"] = round((e["health_last"] - e["health_first"]) / span, 5)
        e["ticks_observed"] = span
        assemblies.append(e)
    events = store.query("SELECT tick, data FROM packets WHERE kind='event' ORDER BY rowid DESC LIMIT 200")
    dodged = damaged = 0
    recent = []
    for row in events:
        data = json.loads(row["data"]) if row["data"] else {}
        text = str(data.get("message") or "")
        low = text.lower()
        if "conjunction avoided" in low:
            dodged += 1
        elif any(w in low for w in ("collision", "debris", "strike", "shattered", "damage")):
            damaged += 1
        else:
            continue
        if len(recent) < 5:
            recent.append({"tick": row["tick"], "message": text[:200]})
    return {"assemblies": assemblies, "conjunctions_dodged": dodged, "debris_or_collision_events": damaged,
            "recent_events": recent}
