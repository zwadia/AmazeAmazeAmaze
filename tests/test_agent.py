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
                  "launch_azimuth_deg": 77}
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
        r = launch_rule_readings(state)
        self.assertEqual(r["payback_limit_ticks"], 1500)
        self.assertEqual(r["markets_over_200pct"], ["orbital_compute"])
        self.assertEqual(r["assemblies_needing_attention"], ["a"])


if __name__ == "__main__":
    unittest.main()
