"""Guardrail, idempotency and plumbing tests. Run: python -m unittest"""
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from agent import config as C
from agent.api import ApiError, SpaceRaceApi
from agent.db import Store, read_only_query
from agent.recorder import Recorder, Wake
from agent.sender import GuardedSender, make_key
from agent.world import launch_rule_readings


class FakeApi:
    """Records calls; never touches the network."""

    def __init__(self, fail=None):
        self.calls, self.fail = [], fail

    def post(self, path, body, timeout=None):
        self.calls.append((path, body))
        if self.fail:
            raise self.fail
        return {"ok": True, "queued": len(body.get("actions", [])) if isinstance(body, dict) else 0}


def company(cash=3_800_000, weather="clear", tick=4000, assemblies=None):
    return {"cash": cash, "tick": tick, "home_weather": {"clearance": weather},
            "assemblies": assemblies if assemblies is not None else
            [{"assembly_id": "asm_rocket_2", "node_id": "earth_cornwall"},
             {"assembly_id": "asm_starter_lifter_1", "node_id": "leo_return"}]}


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.store = Store(self.dir / "t.db")
        self.store.set_kv("company", company())
        self.api = FakeApi()
        self.cfg = C.load_config()

    def tearDown(self):
        self.store.conn.close()
        self.tmp.cleanup()

    def sender(self, live=False, **over):
        cfg = dict(self.cfg, **over)
        return GuardedSender(self.api, self.store, cfg, live=live, stop_file=self.dir / "STOP", repo_dir=self.dir)

    def refused(self, actions, needle, **kw):
        out = self.sender(**kw).submit(actions, "test", wake_id=1, call_index=1)
        self.assertFalse(out["accepted"], out)
        self.assertEqual(out["status"], "refused")
        self.assertTrue(any(needle in r for r in out["refusals"]), out["refusals"])
        self.assertEqual(self.api.calls, [], "a refused batch must never reach the API")
        return out


class TestRefusals(GuardCase):
    def test_kill_switch(self):
        (self.dir / "STOP").write_text("")
        self.refused([{"kind": "set_policy", "assembly_id": "a"}], "kill switch", live=True)

    def test_empty_and_malformed(self):
        self.refused([], "non-empty")
        self.refused([{"no_kind": 1}], "string 'kind'")
        self.refused([{"kind": "warp_drive"}], "unknown kind")

    def test_batch_size_cap(self):
        self.refused([{"kind": "set_policy", "assembly_id": "a"}] * 65, "cap is 64")

    def test_denied_kinds(self):
        for kind in ("draw_credit", "send_comms", "set_trusted_peers",
                     "delete_blueprint", "delete_flight_software", "delete_site_autonomy"):
            self.refused([{"kind": kind}], "not allowed")

    def test_cash_floor_blocks_spending(self):
        self.store.set_kv("company", company(cash=2_400_000))
        self.refused([{"kind": "build_assembly", "blueprint_id": "bp", "node_id": "earth_cornwall"}], "below the floor")
        self.refused([{"kind": "spot_trade", "node_id": "earth", "commodity": "lox", "delta_tonnes": 10}],
                     "below the floor")

    def test_cash_floor_still_allows_selling_and_scrapping(self):
        self.store.set_kv("company", company(cash=2_400_000))
        out = self.sender().submit([{"kind": "spot_trade", "node_id": "earth", "commodity": "zero_g_biopharma",
                                     "delta_tonnes": -4.8},
                                    {"kind": "scrap_assembly", "assembly_id": "asm_starter_lifter_1"}], "sell", 1, 1)
        self.assertTrue(out["accepted"], out)

    def test_no_telemetry_means_no_sending(self):
        self.store.set_kv("company", {})
        self.refused([{"kind": "set_policy", "assembly_id": "a"}], "no company telemetry")

    def test_transfers_to_other_companies(self):
        self.refused([{"kind": "transfer_cargo", "node_id": "leo_return", "to_company_id": "co-1",
                       "cargo": {"lox": 1}}], "another company")
        self.refused([{"kind": "transfer_propellant", "from_assembly_id": "a", "to_assembly_id": "b",
                       "to_company_id": "co-1"}], "another company")
        self.refused([{"kind": "transfer_power", "from_assembly_id": "a", "to_assembly_id": "b", "kwh": 5,
                       "to_company_id": "co-1"}], "another company")

    def test_weather_override_never(self):
        self.refused([{"kind": "launch_transit", "assembly_id": "asm_rocket_2", "destination_node": "leo_return",
                       "launch_azimuth_deg": 77, "weather_override": True}], "weather_override")

    def test_earth_launch_needs_clear_weather(self):
        self.store.set_kv("company", company(weather="scrub"))
        self.refused([{"kind": "launch_transit", "assembly_id": "asm_rocket_2", "destination_node": "leo_return",
                       "launch_azimuth_deg": 77}], "need 'clear'")

    def test_earth_launch_detected_from_node_without_azimuth(self):
        self.store.set_kv("company", company(weather="caution"))
        self.refused([{"kind": "launch_transit", "assembly_id": "asm_rocket_2", "destination_node": "leo_return"}],
                     "need 'clear'")

    def test_earth_launch_rate_limit(self):
        launch = {"kind": "launch_transit", "assembly_id": "asm_rocket_2", "destination_node": "leo_return",
                  "launch_azimuth_deg": 77, "kits": ["compute_sat_1"]}
        s = self.sender()
        self.assertTrue(s.submit([launch], "1", 1, 1)["accepted"])
        self.assertTrue(s.submit([launch], "2", 2, 1)["accepted"])
        out = s.submit([launch], "3", 3, 1)
        self.assertFalse(out["accepted"])
        self.assertTrue(any("exceed the cap of 2" in r for r in out["refusals"]), out)
        # Three in one batch is also refused, and the window slides.
        self.assertFalse(self.sender().submit([launch] * 3, "x", 4, 1)["accepted"])
        self.store.set_kv("company", company(tick=4000 + 601))
        self.assertTrue(self.sender().submit([launch], "later", 5, 1)["accepted"])

    def test_never_fly_empty(self):
        base = {"kind": "launch_transit", "assembly_id": "asm_rocket_2", "destination_node": "leo_return",
                "launch_azimuth_deg": 77}
        self.refused([base], "never fly empty")
        self.refused([dict(base, kits=[], cargo={})], "never fly empty")
        self.assertTrue(self.sender().submit([dict(base, kits=["compute_sat_1"])], "kit", 1, 1)["accepted"])
        self.assertTrue(self.sender().submit([dict(base, cargo={"lox": 5.0})], "cargo", 2, 1)["accepted"])

    def test_orbital_transfer_is_not_an_earth_launch(self):
        self.store.set_kv("company", company(weather="scrub"))
        out = self.sender().submit([{"kind": "launch_transit", "assembly_id": "asm_starter_lifter_1",
                                     "destination_node": "lunar_gateway", "tof_hours": 100}], "transfer", 1, 1)
        self.assertTrue(out["accepted"], out)

    def test_spot_trade_only_at_earth(self):
        self.refused([{"kind": "spot_trade", "node_id": "leo_return", "commodity": "lox", "delta_tonnes": 5}],
                     "only allowed at")

    def test_spot_trade_quantity_rules(self):
        self.refused([{"kind": "spot_trade", "node_id": "earth", "commodity": "lox", "delta_tonnes": 501}], "+/-500")
        self.refused([{"kind": "spot_trade", "node_id": "earth", "commodity": "lox", "delta_tonnes": "ten"}], "+/-500")
        self.refused([{"kind": "spot_trade", "node_id": "earth", "commodity": "lox", "delta_tonnes": 415},
                      {"kind": "spot_trade", "node_id": "earth", "commodity": "lch4", "delta_tonnes": 186}],
                     "cap per batch is 600")

    def test_full_fuel_order_fits(self):
        out = self.sender().submit([{"kind": "spot_trade", "node_id": "earth", "commodity": c, "delta_tonnes": t}
                                    for c, t in (("lox", 415), ("lch4", 91), ("lh2", 16))], "fuel", 1, 1)
        self.assertTrue(out["accepted"], out)

    def test_p2p_caps(self):
        base = {"kind": "propose_p2p_contract", "counterparty_id": "co-36906",
                "terms": {"kind": "software_license", "program_id": "gnc-38216"}, "duration_ticks": 200}
        self.refused([dict(base, payment=15_001)], "per-contract cap")
        self.refused([dict(base, payment="9000")], "numeric payment")
        s = self.sender()
        for i in range(2):
            self.assertTrue(s.submit([dict(base, payment=15_000)], "buy", 10 + i, 1)["accepted"])
        out = s.submit([dict(base, payment=10_001)], "buy", 13, 1)
        self.assertFalse(out["accepted"])
        self.assertTrue(any("cap is $40,000" in r for r in out["refusals"]), out)
        self.assertTrue(s.submit([dict(base, payment=10_000)], "buy", 14, 1)["accepted"])

    def test_source_size_and_path(self):
        (self.dir / "big.py").write_text("x = 1\n" * 5000)
        self.refused([{"kind": "upload_flight_software", "name": "a", "phase": "ascent", "source_file": "big.py"}],
                     "limit is 24576")
        self.refused([{"kind": "upload_flight_software", "name": "a", "phase": "ascent",
                       "source_file": "../outside.py"}], "outside the repository")
        self.refused([{"kind": "upload_site_autonomy", "name": "a", "source_file": "missing.py"}], "does not exist")

    def test_factory_inputs_blocked_until_reentry_qualified(self):
        for commodity in ("refined_rare", "silicon", "water_ice"):
            self.refused([{"kind": "spot_trade", "node_id": "earth", "commodity": commodity, "delta_tonnes": 2.0}],
                         "until a reentry run has passed")
        out = self.sender(reentry_qualified=True).submit(
            [{"kind": "spot_trade", "node_id": "earth", "commodity": "refined_rare", "delta_tonnes": 2.7}], "q", 1, 1)
        self.assertTrue(out["accepted"], out)

    def test_one_bad_action_refuses_the_whole_batch(self):
        self.refused([{"kind": "set_policy", "assembly_id": "a"}, {"kind": "draw_credit", "amount": 1}], "not allowed")


class TestSending(GuardCase):
    def test_dry_run_never_calls_api(self):
        out = self.sender(live=False).submit([{"kind": "scrap_assembly", "assembly_id": "asm_starter_lifter_1"}],
                                             "scrap", 7, 1)
        self.assertEqual((out["accepted"], out["status"], out["mode"]), (True, "logged", "dry-run"))
        self.assertEqual(self.api.calls, [])
        self.assertEqual(self.store.scalar("SELECT COUNT(*) FROM ledger WHERE status='logged'"), 1)

    def test_live_sends_with_key_and_expanded_source(self):
        (self.dir / "gnc.py").write_text("def step(telem, mem):\n    return {}\n" + "# padding\n" * 40)
        out = self.sender(live=True).submit([{"kind": "upload_flight_software", "name": "a", "phase": "ascent",
                                              "source_file": "gnc.py"}], "upload", 7, 2)
        self.assertEqual(out["status"], "queued")
        path, body = self.api.calls[0]
        self.assertEqual(path, "/v1/company/actions")
        self.assertEqual(body["idempotency_key"], out["idempotency_key"])
        self.assertIn("def step", body["actions"][0]["source"])
        self.assertNotIn("source_file", body["actions"][0])
        stored = json.loads(self.store.query("SELECT actions FROM ledger")[0]["actions"])
        self.assertTrue(stored[0]["source"].startswith("<"), "ledger stores a placeholder, not the source")

    def test_live_http_error_is_reported_not_retried(self):
        self.api.fail = ApiError(400, "/v1/company/actions", "unknown field")
        out = self.sender(live=True).submit([{"kind": "set_policy", "assembly_id": "a"}], "x", 1, 1)
        self.assertEqual((out["accepted"], out["status"]), (False, "rejected"))
        self.assertEqual(len(self.api.calls), 1)

    def test_live_transport_error_retries_with_same_key(self):
        self.api.fail = urllib.error.URLError("down")
        import agent.sender as S
        real_sleep, S.time.sleep = S.time.sleep, lambda s: None
        try:
            out = self.sender(live=True).submit([{"kind": "set_policy", "assembly_id": "a"}], "x", 1, 1)
        finally:
            S.time.sleep = real_sleep
        self.assertEqual(out["status"], "transport_error")
        self.assertEqual(len(self.api.calls), 3)
        self.assertEqual(len({body["idempotency_key"] for _, body in self.api.calls}), 1)


class TestSharedControl(GuardCase):
    ACTION = [{"kind": "set_policy", "assembly_id": "a", "enabled": True}]

    def receipt(self, seq, tick):
        self.store.save_packet("e", {"seq": seq, "tick": tick, "kind": "action_receipt",
                                     "data": {"ok": True, "summary": "built something"}})

    def test_live_holds_while_another_controller_is_active(self):
        self.receipt(1, 3990)  # inside the 60-tick window before tick 4000, and not ours
        out = self.sender(live=True).submit(self.ACTION, "x", 1, 1)
        self.assertFalse(out["accepted"])
        self.assertIn("another controller", out["refusals"][0])
        self.assertEqual(self.api.calls, [])
        self.assertTrue(self.sender(live=True).guard_state()["holding_for_other_controller"])

    def test_resumes_after_a_quiet_window(self):
        self.receipt(1, 3900)  # 100 ticks ago: outside the window
        self.assertTrue(self.sender(live=True).submit(self.ACTION, "x", 1, 1)["accepted"])

    def test_own_receipts_do_not_trigger_the_hold(self):
        s = self.sender(live=True)
        self.assertTrue(s.submit(self.ACTION, "x", 1, 1)["accepted"])
        self.receipt(1, 4001)  # the receipt for the action this agent just sent
        self.store.set_kv("company", company(tick=4002))
        self.assertTrue(s.submit(self.ACTION, "y", 2, 1)["accepted"])
        self.receipt(2, 4003)
        self.receipt(3, 4003)  # one more receipt than this agent sent: someone else is acting
        self.store.set_kv("company", company(tick=4004))
        self.assertFalse(s.submit(self.ACTION, "z", 3, 1)["accepted"])

    def test_override_and_dry_run(self):
        self.receipt(1, 3990)
        out = self.sender(live=False).submit(self.ACTION, "x", 2, 1)
        self.assertEqual(out["status"], "logged", "dry run still shows what it would do")
        state = self.sender(live=False).guard_state()
        self.assertEqual(state["other_controller_actions_in_window"], 1)
        self.assertFalse(state["holding_for_other_controller"], "only live mode holds")
        self.assertTrue(self.sender(live=True, allow_shared_control=True).submit(self.ACTION, "x", 1, 1)["accepted"])


class TestKeys(unittest.TestCase):
    def test_deterministic_and_order_insensitive_to_dict_order(self):
        a = [{"kind": "spot_trade", "node_id": "earth", "commodity": "lox", "delta_tonnes": 415}]
        b = [{"delta_tonnes": 415, "commodity": "lox", "node_id": "earth", "kind": "spot_trade"}]
        self.assertEqual(make_key(5, 1, a), make_key(5, 1, b))
        self.assertTrue(make_key(5, 1, a).startswith("fa-5-1-"))

    def test_changes_with_decision_call_and_content(self):
        a = [{"kind": "scrap_assembly", "assembly_id": "x"}]
        keys = {make_key(5, 1, a), make_key(6, 1, a), make_key(5, 2, a),
                make_key(5, 1, [{"kind": "scrap_assembly", "assembly_id": "y"}])}
        self.assertEqual(len(keys), 4)


class TestFlightStand(GuardCase):
    REQ = {"blueprint_id": "bp_starter_lifter_mk1", "phase": "ascent", "script": "def step(telem, mem):\n    return {}"}

    def test_dry_run_does_not_call(self):
        out = self.sender().run_flight_stand(self.REQ, "qualify", 1)
        self.assertEqual((out["accepted"], out["status"]), (True, "logged"))
        self.assertEqual(self.api.calls, [])

    def test_cap_of_three(self):
        s = self.sender(live=True)
        for _ in range(3):
            self.assertTrue(s.run_flight_stand(self.REQ, "q", 1)["accepted"])
        out = s.run_flight_stand(self.REQ, "q", 1)
        self.assertFalse(out["accepted"])
        self.assertIn("cap is 3", out["refusals"][0])
        self.assertEqual(len(self.api.calls), 3)

    def test_never_retried_and_counted_on_transport_error(self):
        self.api.fail = urllib.error.URLError("reset")
        s = self.sender(live=True)
        out = s.run_flight_stand(self.REQ, "q", 1)
        self.assertEqual(out["status"], "unknown")
        self.assertEqual(len(self.api.calls), 1, "exactly one attempt")
        self.assertEqual(s.stand_runs_used(), 1, "an uncertain run counts against the cap")

    def test_one_at_a_time(self):
        s = self.sender(live=True)
        s.stand_lock.acquire()
        try:
            out = s.run_flight_stand(self.REQ, "q", 1)
        finally:
            s.stand_lock.release()
        self.assertIn("one at a time", out["refusals"][0])

    def test_refusals(self):
        (self.dir / "STOP").write_text("")
        self.assertIn("kill switch", self.sender(live=True).run_flight_stand(self.REQ, "q", 1)["refusals"][0])
        (self.dir / "STOP").unlink()
        self.assertIn("blueprint_id and phase", self.sender().run_flight_stand({"phase": "ascent"}, "q", 1)["refusals"][0])
        self.assertIn("script", self.sender().run_flight_stand({"blueprint_id": "b", "phase": "ascent"}, "q", 1)["refusals"][0])
        self.store.set_kv("company", company(cash=1_000_000))
        self.assertIn("cash", self.sender().run_flight_stand(self.REQ, "q", 1)["refusals"][0])


class TestPlumbing(unittest.TestCase):
    def test_metered_snapshot_endpoints_are_unreachable(self):
        api = SpaceRaceApi(base_url="http://127.0.0.1:9", token="x")
        for path in ("/v1/company/telemetry", "/v1/company/telemetry?compact=0", "/v1/company/state"):
            with self.assertRaises(PermissionError):
                api.get(path)

    def test_read_only_query(self):
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "t.db")
            store.set_kv("k", {"a": 1})
            self.assertEqual(len(read_only_query(store.path, "SELECT key FROM kv")), 1)
            for bad in ("DELETE FROM kv", "SELECT 1; DROP TABLE kv", "UPDATE kv SET value='x'"):
                with self.assertRaises(Exception):
                    read_only_query(store.path, bad)
            store.conn.close()

    def test_recorder_stores_packets_handles_epoch_reset_and_wakes(self):
        class StreamApi:
            def __init__(self):
                self.pages = []

            def get(self, path, params=None, auth=True):
                assert path == "/v1/company/stream"
                page = self.pages.pop(0)
                self.last_after = params["after_seq"]
                return page

        def page(epoch, packets):
            return {"stream_epoch": epoch, "current_tick": 1, "latest_seq": 0, "min_available_seq": 1,
                    "has_more": False, "packets": packets}

        with tempfile.TemporaryDirectory() as d:
            store, api, wake = Store(Path(d) / "t.db"), StreamApi(), Wake()
            rec = Recorder(api, store, C.load_config(), lambda *a, **k: None, None, wake)
            pulse = {"seq": 1, "tick": 10, "kind": "telemetry_pulse", "data": {"cash": 5.0, "tick": 10}}
            api.pages = [page(6, [pulse, {"seq": 2, "tick": 10, "kind": "action_receipt", "data": {"ok": True}}])]
            self.assertEqual(rec.poll_once(), 2)
            self.assertEqual(store.get_kv("company")["cash"], 5.0)
            self.assertEqual(wake.wait(0), [], "replayed history must not wake the strategist")
            api.pages = [page(6, [{"seq": 3, "tick": 11, "kind": "action_receipt", "data": {"ok": False}}])]
            rec.poll_once()
            self.assertEqual(api.last_after, 2)
            self.assertEqual(wake.wait(0), ["action_failed"])
            # New epoch: sequence numbers restart, cursor must restart too.
            api.pages = [page(7, []), page(7, [{"seq": 1, "tick": 12, "kind": "event", "data": {}}])]
            rec.poll_once()
            self.assertEqual(api.last_after, 0)
            self.assertEqual(store.scalar("SELECT COUNT(*) FROM packets"), 4)
            store.conn.close()

    def test_recorder_without_server_epoch_detects_reset(self):
        class StreamApi:
            def __init__(self):
                self.pages, self.afters = [], []

            def get(self, path, params=None, auth=True):
                self.afters.append(params["after_seq"])
                return self.pages.pop(0)

        def page(latest, packets):  # no stream_epoch field, as the live server answers
            return {"current_tick": 1, "latest_seq": latest, "min_available_seq": 1, "has_more": False,
                    "packets": packets}

        with tempfile.TemporaryDirectory() as d:
            store, api = Store(Path(d) / "t.db"), StreamApi()
            rec = Recorder(api, store, C.load_config(), lambda *a, **k: None, None, Wake())
            api.pages = [page(500, [{"seq": 500, "tick": 9, "kind": "telemetry_pulse", "data": {"cash": 1.0}}])]
            rec.poll_once()
            self.assertEqual(store.get_kv("stream_epoch"), "local-0")
            # The server restarts its numbering: newest seq (3) is behind our cursor (500).
            api.pages = [page(3, []), page(3, [{"seq": 3, "tick": 10, "kind": "telemetry_pulse", "data": {"cash": 2.0}}])]
            rec.poll_once()
            self.assertEqual(api.afters, [0, 500, 0])
            self.assertEqual(store.get_kv("stream_epoch"), "local-1")
            self.assertEqual(store.get_kv("company")["cash"], 2.0)
            self.assertEqual(store.scalar("SELECT COUNT(*) FROM packets"), 2)
            store.conn.close()

    def test_mission_ranking_hook(self):
        from agent.world import read_mission_ranking
        cfg = C.load_config()
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertIsNone(read_mission_ranking(cfg, root))
            (root / "decision").mkdir()
            (root / "decision" / "ranked_missions.json").write_text('[{"mission": "reentry_qual", "ev_usd": 1}]')
            got = read_mission_ranking(cfg, root)
            self.assertEqual(got["source"], "decision/ranked_missions.json")
            self.assertEqual(got["ranking"][0]["mission"], "reentry_qual")

    def test_launch_rule_readings(self):
        state = {"clock": {"ticks_left": 6000},
                 "markets": {"orbital_compute": {"served_pct": 538.0}, "beamed_energy": {"served_pct": 90.0}},
                 "orbits": {"leo_return": {"collision_risk_pct": 86.0}},
                 "company": {"home_weather": {"clearance": "clear"},
                             "assemblies": [{"assembly_id": "a", "health": 0.18, "has_fault": True}]}}
        state["orbits"] = {"leo_return": {"collision_risk_pct": 86.0, "debris_t": 0.01},
                           "sso_polar": {"collision_risk_pct": 100.0, "debris_t": 126.0}}
        r = launch_rule_readings(state)
        self.assertEqual(r["payback_limit_ticks"], 1500)
        self.assertEqual((r["target_orbit"], r["target_orbit_debris_t"], r["target_orbit_clean"]),
                         ("leo_return", 0.01, True))
        self.assertEqual(r["debris_t_by_orbit"]["sso_polar"], 126.0)
        self.assertNotIn("markets_over_200pct", r, "the crowding rule was dropped in strategy v4")
        self.assertEqual(r["assemblies_needing_attention"], ["a"])
        state["orbits"]["leo_return"]["debris_t"] = 13.8
        self.assertFalse(launch_rule_readings(state)["target_orbit_clean"])


class TestMissionRanking(unittest.TestCase):
    def state(self, ticks_left=5800, compute=97.0, power=192.0, cash=3_877_747.0):
        return {"clock": {"ticks_left": ticks_left},
                "markets": {"orbital_compute": {"price": compute}, "beamed_energy": {"price": power}},
                "home_prices_per_t": {"refined_rare": 58500, "silicon": 1584, "water_ice": 105,
                                      "zero_g_biopharma": 241800},
                "company": {"cash": cash}}

    def rank(self, cfg_over=None, **kw):
        from agent.world import mission_ranking
        cfg = dict(C.load_config(), flight_cost_not_recovered_usd=300_000, mission_lead_ticks=300)
        return mission_ranking(self.state(**kw), dict(cfg, **(cfg_over or {})))

    def test_formula_and_order(self):
        r = self.rank()
        names = [c["mission"] for c in r["ranked"]]
        self.assertEqual(names, ["compute_satellite", "power_satellite"])
        compute = r["ranked"][0]
        self.assertEqual(compute["income_per_tick_now"], round(4.5 * 97.0))
        self.assertEqual(compute["payback_ticks"], round(300_000 / (4.5 * 97.0)))
        # income x ticks earning x price factor x survival - flight cost not recovered
        expected = 4.5 * 97.0 * (5800 - 300) * 0.6 * 0.7 - 300_000
        self.assertEqual(compute["expected_added_value_usd"], round(expected))
        self.assertEqual(compute["modules"].count("solar_array"), 3)
        self.assertIn("team decision engine", r["source"])

    def test_zero_g_is_gated_then_ranked(self):
        r = self.rank()
        blocked = {c["mission"]: c for c in r["blocked"]}
        self.assertIn("zero_g_factory_flight", blocked)
        self.assertTrue(any("not yet qualified" in b for b in blocked["zero_g_factory_flight"]["blockers"]))
        self.assertEqual(blocked["zero_g_factory_flight"]["inputs_t"], 7.5)
        r = self.rank({"reentry_qualified": True})
        self.assertIn("zero_g_factory_flight", [c["mission"] for c in r["ranked"]])

    def test_payback_rule_blocks_late_or_cheap_missions(self):
        r = self.rank(ticks_left=3000)  # limit 750 ticks: compute pays back in 687, power in 1,042
        self.assertEqual([c["mission"] for c in r["ranked"]], ["compute_satellite"])
        power = [c for c in r["blocked"] if c["mission"] == "power_satellite"][0]
        self.assertTrue(any("payback rule" in b for b in power["blockers"]))
        r = self.rank(compute=20.0)  # price collapse: 90 dollars per tick never pays back
        self.assertNotIn("compute_satellite", [c["mission"] for c in r["ranked"]])

    def test_cash_floor_blocks(self):
        r = self.rank(cash=2_900_000.0)  # 2.9M - 505k outlay is under the 2.5M floor
        compute = [c for c in r["blocked"] if c["mission"] == "compute_satellite"][0]
        self.assertTrue(any("floor" in b for b in compute["blockers"]))

    def test_no_data_no_ranking(self):
        from agent.world import mission_ranking
        self.assertIsNone(mission_ranking({"clock": {}, "markets": {}, "company": {}}, C.load_config()))


class TestWear(unittest.TestCase):
    def test_health_slope_and_event_counts(self):
        from agent.world import wear_summary
        with tempfile.TemporaryDirectory() as d:
            store = Store(Path(d) / "t.db")
            for i, health in enumerate((1.0, 0.99, 0.98)):
                store.save_packet("e", {"seq": i + 1, "tick": 100 + i, "kind": "telemetry_pulse",
                                        "data": {"assemblies": [{"assembly_id": "sat1", "node_id": "leo_return",
                                                                 "health": health, "bus_temp_k": 300.0}]}})
            store.save_packet("e", {"seq": 10, "tick": 101, "kind": "event",
                                    "data": {"message": "Conjunction avoided at leo_return: sat1 evaded 7.9 km/s pass"}})
            store.save_packet("e", {"seq": 11, "tick": 102, "kind": "event",
                                    "data": {"message": "Debris strike at leo_return: sat1 took 3% damage"}})
            w = wear_summary(store)
            self.assertEqual(w["assemblies"][0]["health_change_per_tick"], -0.01)
            self.assertEqual((w["conjunctions_dodged"], w["debris_or_collision_events"]), (1, 1))
            # A server rollback replays earlier ticks: only the replay counts.
            for i, health in enumerate((0.97, 0.969)):
                store.save_packet("e", {"seq": 20 + i, "tick": 90 + i, "kind": "telemetry_pulse",
                                        "data": {"assemblies": [{"assembly_id": "sat1", "node_id": "leo_return",
                                                                 "health": health}]}})
            w = wear_summary(store)
            self.assertEqual((w["assemblies"][0]["first_tick"], w["assemblies"][0]["ticks_observed"]), (90, 1))
            self.assertEqual(w["assemblies"][0]["health_change_per_tick"], -0.001)
            store.conn.close()


if __name__ == "__main__":
    unittest.main()
