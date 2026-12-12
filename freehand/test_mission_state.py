"""Tests of mission_state.py against a stub blob store and a stub match server. Standard library only."""
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

TOOL = Path(__file__).with_name("mission_state.py")


class Stub(ThreadingHTTPServer):
    """Blob store under /store/, match API under /v1/. `events` is the order requests arrived in."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.blobs, self.events, self.batches, self.packets = {}, [], {}, []
        self.store_down = self.drop_actions = False


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.server.store_down:
            return self.reply(503)
        self.server.blobs[self.path] = body
        self.server.events.append(("PUT", self.path, body))
        self.reply(201)

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/v1/company/stream":
            after = int(parse_qs(url.query)["after_seq"][0])
            packets = [p for p in self.server.packets if p["seq"] > after]
            latest = self.server.packets[-1]["seq"] if self.server.packets else 0
            first = self.server.packets[0]["seq"] if self.server.packets else 0
            return self.reply(200, json.dumps({"current_tick": 7, "min_available_seq": first, "latest_seq": latest,
                                               "has_more": False, "packets": packets}).encode())
        if self.server.store_down:
            return self.reply(503)
        blob = self.server.blobs.get(self.path)
        self.reply(404) if blob is None else self.reply(200, blob)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.events.append(("POST", self.path, body))
        if self.server.drop_actions:
            self.connection.close()     # the request arrived; the response never does
            return
        seen = body["idempotency_key"] in self.server.batches
        self.server.batches.setdefault(body["idempotency_key"], body["actions"])
        self.reply(200, json.dumps({"ok": True, "queued": len(body["actions"]), "deduplicated": seen}).encode())


class MissionStateTest(unittest.TestCase):
    def setUp(self):
        self.stub = Stub()
        threading.Thread(target=self.stub.serve_forever, daemon=True).start()
        self.addCleanup(self.stub.server_close)
        self.addCleanup(self.stub.shutdown)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        az = self.tmp / "bin" / "az"
        az.parent.mkdir()
        az.write_text("#!/bin/sh\necho test-token\n")
        az.chmod(az.stat().st_mode | stat.S_IEXEC)
        self.container = self.container_dirs("first")

    def container_dirs(self, name):
        """A container's own state and work directories: a new name is a fresh execution."""
        return {"MISSION_STATE_DIR": str(self.tmp / name / "state"), "MISSION_WORK_DIR": str(self.tmp / name / "work")}

    def mission(self, *args, container=None, stdin=None):
        base = f"http://127.0.0.1:{self.stub.server_address[1]}"
        env = {"PATH": f"{self.tmp / 'bin'}:{os.environ['PATH']}", "HOME": str(self.tmp),
               "MISSION_STATE_URL": base + "/store", "SPACERACE_API_URL": base, "SPACERACE_API_TOKEN": "sr-test",
               **(container or self.container)}
        return subprocess.run([sys.executable, str(TOOL), *args], env=env, input=stdin, capture_output=True,
                              text=True, timeout=60)

    def actions_file(self, actions):
        path = self.tmp / "actions.json"
        path.write_text(json.dumps(actions))
        return str(path)

    def test_batch_is_stored_before_it_is_sent(self):
        actions = [{"kind": "spot_trade", "commodity": "lox", "delta_tonnes": 1.0}]
        result = self.mission("act", "buy-lox-1", self.actions_file(actions))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["queued"], 1)
        order = [(method, path) for method, path, _ in self.stub.events]
        self.assertEqual(order, [("PUT", "/store/default/ledger.jsonl"), ("POST", "/v1/company/actions"),
                                 ("PUT", "/store/default/ledger.jsonl")])
        stored_before_send = self.stub.events[0][2].decode()
        self.assertIn('"kind":"intent"', stored_before_send)
        self.assertIn("buy-lox-1", stored_before_send)

    def test_fresh_run_sees_unknown_outcome_and_resends_with_the_same_key(self):
        actions = [{"kind": "launch_transit", "assembly_id": "asm_1"}]
        self.stub.drop_actions = True
        lost = self.mission("act", "launch-1", self.actions_file(actions))
        self.assertNotEqual(lost.returncode, 0)
        self.assertIn("Outcome unknown", lost.stderr)

        fresh = self.container_dirs("second")
        self.assertEqual(self.mission("restore", container=fresh).returncode, 0)
        status = self.mission("status", container=fresh).stdout
        self.assertRegex(status, r"launch-1 .*launch_transit .*NO RESPONSE RECORDED")

        self.stub.drop_actions = False
        different = self.mission("act", "launch-1", self.actions_file([{"kind": "scrap"}]), container=fresh)
        self.assertNotEqual(different.returncode, 0)
        self.assertIn("different batch", different.stderr)
        self.assertEqual(self.stub.batches, {})

        again = self.mission("act", "launch-1", self.actions_file(actions), container=fresh)
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(self.stub.batches, {"launch-1": actions})
        self.assertRegex(self.mission("status", container=fresh).stdout, r"launch-1 .*HTTP 200")

    def test_nothing_is_sent_while_the_store_is_down(self):
        self.stub.store_down = True
        result = self.mission("act", "buy-1", self.actions_file([{"kind": "spot_trade"}]))
        self.assertEqual(result.returncode, 3)
        self.assertIn("durable store unavailable", result.stderr)
        self.stub.store_down = False
        self.assertEqual([e for e in self.stub.events if e[0] == "POST"], [])
        # The retry still stores the batch first: the failed attempt left no local record behind.
        self.assertEqual(self.mission("act", "buy-1", self.actions_file([{"kind": "spot_trade"}])).returncode, 0)
        self.assertEqual([method for method, _, _ in self.stub.events], ["PUT", "POST", "PUT"])

    def test_receipts_are_recorded_once_and_survive_a_restart(self):
        self.stub.packets = [
            {"seq": 11, "tick": 6, "kind": "telemetry_pulse", "data": {}},
            {"seq": 12, "tick": 6, "kind": "action_receipt", "data": {"ok": True, "summary": "bought 1 t lox"}},
        ]
        self.assertEqual(self.mission("sync").returncode, 0)
        self.stub.packets.append({"seq": 13, "tick": 7, "kind": "action_receipt",
                                  "data": {"ok": False, "summary": "pad busy"}})
        self.assertEqual(self.mission("sync").returncode, 0)

        fresh = self.container_dirs("second")
        self.mission("restore", container=fresh)
        status = self.mission("status", container=fresh).stdout
        self.assertEqual(status.count("bought 1 t lox"), 1)
        self.assertEqual(status.count("pad busy"), 1)
        self.assertIn("tick 7, seq 13", status)
        self.assertEqual(self.mission("sync", container=fresh).returncode, 0)
        self.assertEqual(self.mission("status", container=fresh).stdout.count("pad busy"), 1)

    def test_checkpoint_and_work_files_reach_a_fresh_run(self):
        work = Path(self.container["MISSION_WORK_DIR"])
        (work / "tools").mkdir(parents=True)
        (work / "tools" / "plan.py").write_text("print('plan')\n")
        (work / "big.bin").write_bytes(b"0" * (3 * 1024 * 1024))
        saved = self.mission("checkpoint", stdin="Factory bp-1 built. Next: launch kit.\n")
        self.assertEqual(saved.returncode, 0, saved.stderr)

        fresh = self.container_dirs("second")
        first_run = self.mission("status", container=fresh).stdout
        self.assertIn("first run", first_run)
        self.mission("restore", container=fresh)
        self.assertIn("Factory bp-1 built. Next: launch kit.", self.mission("status", container=fresh).stdout)
        restored = Path(fresh["MISSION_WORK_DIR"])
        self.assertEqual((restored / "tools" / "plan.py").read_text(), "print('plan')\n")
        self.assertFalse((restored / "big.bin").exists())


if __name__ == "__main__":
    unittest.main()
