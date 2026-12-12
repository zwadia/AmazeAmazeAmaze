#!/usr/bin/env python3
"""Durable mission state for the FreeHand job. Standard library only.

A FreeHand execution can be stopped at any moment (a deploy, a crash). This keeps what a fresh execution needs to
pick up at a known boundary, in Blob Storage under <MISSION_STATE_URL>/<MISSION_ID>/:

  ledger.jsonl   every action batch (written before it is sent), the server's response, and receipts from the stream
  checkpoint.md  the agent's own note of where it is
  cursor.json    how far the company stream has been read
  work.tgz       the working directory (tools and notes the agent wrote)

The boundary is the idempotency key: a batch whose outcome is unknown is re-sent with the same key, and the server
deduplicates it.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from email.utils import formatdate
from pathlib import Path

MISSION = os.environ.get("MISSION_ID", "default")
STATE = Path(os.environ.get("MISSION_STATE_DIR", Path.home() / "state"))
WORK = Path(os.environ.get("MISSION_WORK_DIR", Path.home() / "work"))
LEDGER, CHECKPOINT, CURSOR = STATE / "ledger.jsonl", STATE / "checkpoint.md", STATE / "cursor.json"
MAX_FILE_BYTES = 2 * 1024 * 1024
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv"}
STREAM_KINDS = ("action_receipt", "command_queued")
_token = (0.0, "")


class StoreError(Exception):
    """The durable store could not be read or written."""


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def token() -> str:
    global _token
    if time.time() - _token[0] > 120:
        out = subprocess.run(["az", "account", "get-access-token", "--resource", "https://storage.azure.com/",
                              "--query", "accessToken", "-o", "tsv"], check=True, capture_output=True, text=True)
        _token = (time.time(), out.stdout.strip())
    return _token[1]


def blob(method: str, name: str, data: bytes | None = None) -> bytes | None:
    """GET returns the blob, or None when it does not exist. PUT replaces it."""
    url = f"{os.environ['MISSION_STATE_URL'].rstrip('/')}/{MISSION}/{name}"
    error: Exception | None = None
    for attempt in range(3):
        if attempt:
            time.sleep(1)
        try:
            headers = {"Authorization": "Bearer " + token(), "x-ms-version": "2023-11-03",
                       "x-ms-date": formatdate(usegmt=True)}
            if data is not None:
                headers["x-ms-blob-type"] = "BlockBlob"
            request = urllib.request.Request(url, data=data, method=method, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as e:
            if e.code == 404 and method == "GET":
                return None
            error = e
        except (OSError, subprocess.CalledProcessError) as e:
            error = e
    raise StoreError(f"durable store unavailable: {error}")


def api(method: str, path: str, body: dict | None = None) -> tuple[int, object]:
    request = urllib.request.Request(
        os.environ["SPACERACE_API_URL"].rstrip("/") + path, method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Authorization": "Bearer " + os.environ["SPACERACE_API_TOKEN"], "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.status, parsed(response.read())


def parsed(raw: bytes) -> object:
    text = raw.decode(errors="replace")
    try:
        return json.loads(text)
    except ValueError:
        return text[:2000]


@contextlib.contextmanager
def locked():
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / ".lock", "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def records() -> list[dict]:
    if not LEDGER.exists():
        return []
    return [json.loads(line) for line in LEDGER.read_text().splitlines() if line.strip()]


def append(*new: dict) -> None:
    """Add records to the ledger: stored first, so a local record always exists in the store. Lock held."""
    content = LEDGER.read_bytes() if LEDGER.exists() else b""
    content += "".join(json.dumps(record, separators=(",", ":")) + "\n" for record in new).encode()
    blob("PUT", LEDGER.name, content)
    LEDGER.write_bytes(content)


def cursor() -> dict:
    return json.loads(CURSOR.read_text()) if CURSOR.exists() else {}


def read_source(source: str) -> str:
    return sys.stdin.read() if source == "-" else Path(source).read_text()


def act(key: str, source: str) -> int:
    actions = json.loads(read_source(source))
    if isinstance(actions, dict):
        actions = actions["actions"]
    with locked():
        sent = [r for r in records() if r["kind"] == "intent" and r["key"] == key]
        if sent and sent[-1]["actions"] != actions:
            raise SystemExit(f"mission: key {key!r} was already used for a different batch; choose a new key")
        if not sent:
            # Write-ahead: the batch is in the durable store before the server can see it.
            append({"kind": "intent", "t": now(), "tick": cursor().get("tick"), "key": key, "actions": actions})
        try:
            status, body = api("POST", "/v1/company/actions", {"idempotency_key": key, "actions": actions})
        except urllib.error.HTTPError as e:
            status, body = e.code, parsed(e.read())
        except OSError as e:
            append({"kind": "response", "t": now(), "key": key, "error": str(e)})
            raise SystemExit(f"mission: no response ({e}). Outcome unknown: run the same command again with the "
                             "same key; the server deduplicates.")
        print(body if isinstance(body, str) else json.dumps(body))
        append({"kind": "response", "t": now(), "key": key, "http": status, "body": body})
    return 0 if 200 <= status < 300 else 1


def checkpoint(source: str) -> None:
    text = read_source(source).strip()
    with locked():
        CHECKPOINT.write_text(f"Written {now()} at tick {cursor().get('tick')}.\n\n{text}\n")
        blob("PUT", CHECKPOINT.name, CHECKPOINT.read_bytes())
    snapshot()
    print("checkpoint saved")


def poll() -> None:
    """Record receipts from the company stream (free endpoint) and advance the cursor."""
    state = cursor()
    after, new = state.get("seq", 0), []
    while True:
        _, page = api("GET", f"/v1/company/stream?after_seq={after}&limit=1000")
        if page["latest_seq"] < after:      # the stream started over
            new.append({"kind": "gap", "t": now(), "after_seq": after, "resumed_at_seq": 0})
            after = 0
            continue
        if after and after < page["min_available_seq"] - 1:
            new.append({"kind": "gap", "t": now(), "after_seq": after, "resumed_at_seq": page["min_available_seq"]})
        for packet in page["packets"]:
            after = max(after, packet["seq"])
            if packet["kind"] in STREAM_KINDS:
                new.append({"kind": "receipt", "seq": packet["seq"], "tick": packet.get("tick"),
                            "packet": packet["kind"], "data": packet.get("data")})
        after = max(after, page["latest_seq"]) if not page.get("has_more") else after
        state.update(seq=after, tick=page["current_tick"])
        if not page.get("has_more") or not page["packets"]:
            break
    with locked():
        if new:
            append(*new)
        if state != cursor():
            CURSOR.write_text(json.dumps(state))
            blob("PUT", CURSOR.name, CURSOR.read_bytes())


def snapshot() -> None:
    """Store the working directory, when it changed. Large files and dependency folders are left out."""
    files = []
    for root, dirs, names in os.walk(WORK):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(names):
            path = Path(root) / name
            try:
                info = path.lstat()
            except OSError:
                continue
            if path.is_file() and not path.is_symlink() and info.st_size <= MAX_FILE_BYTES:
                files.append((path, info.st_size, info.st_mtime_ns))
    signature = hashlib.sha256(repr(files).encode()).hexdigest()
    mark = STATE / ".snapshot"
    if mark.exists() and mark.read_text() == signature:
        return
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for path, _, _ in files:
            with contextlib.suppress(OSError):
                archive.add(path, arcname=str(path.relative_to(WORK)))
    blob("PUT", "work.tgz", buffer.getvalue())
    STATE.mkdir(parents=True, exist_ok=True)
    mark.write_text(signature)


def restore() -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    for path in (LEDGER, CHECKPOINT, CURSOR):
        data = blob("GET", path.name)
        if data is not None:
            path.write_bytes(data)
    work = blob("GET", "work.tgz")
    if work is not None:
        with tarfile.open(fileobj=io.BytesIO(work)) as archive:
            archive.extractall(WORK, filter="data")
    print(f"mission {MISSION}: restored {len(records())} ledger records, "
          f"checkpoint {'yes' if CHECKPOINT.exists() else 'no'}, work files {'yes' if work is not None else 'no'}",
          file=sys.stderr)


def status() -> None:
    ledger = records()
    if not ledger and not CHECKPOINT.exists():
        print(f"No stored state for mission {MISSION!r}: this is its first run.")
        return
    position = cursor()
    print(f"# Stored state of mission {MISSION!r} (earlier runs and this one)")
    print(f"Company stream read up to tick {position.get('tick')}, seq {position.get('seq')}.")
    print("\n## Last checkpoint")
    print(CHECKPOINT.read_text().strip() if CHECKPOINT.exists() else "None written.")

    batches: dict[str, dict] = {}
    receipts: dict[tuple, dict] = {}
    gaps = []
    for record in ledger:
        if record["kind"] == "intent":
            batches[record["key"]] = {**record, "response": None}
        elif record["kind"] == "response" and record["key"] in batches:
            batches[record["key"]]["response"] = record
        elif record["kind"] == "receipt":
            receipts[(record["seq"], record["tick"])] = record
        elif record["kind"] == "gap":
            gaps.append(record)

    # Receipts carry no idempotency key: match them to batches by tick (a batch runs at the next tick) and summary.
    print("\n## Action batches sent with `mission act` (oldest first, last 30)")
    for key, batch in list(batches.items())[-30:]:
        kinds = ", ".join(str(a.get("kind")) if isinstance(a, dict) else "?" for a in batch["actions"])
        response = batch["response"]
        if response is None or "error" in response:
            outcome = "NO RESPONSE RECORDED. Outcome unknown: check live state, then re-send with the same key"
        else:
            outcome = f"HTTP {response['http']} {json.dumps(response['body'])[:200]}"
        print(f"- {key} · {batch['t']} (tick {batch['tick']}) · {kinds} · {outcome}")
    if not batches:
        print("None.")

    print("\n## Receipts recorded from the company stream (every agent of this company; last 40)")
    for record in list(receipts.values())[-40:]:
        print(f"- tick {record['tick']} seq {record['seq']} {record['packet']}: {json.dumps(record['data'])[:400]}")
    if not receipts:
        print("None.")
    for gap in gaps[-3:]:
        print(f"\nStream gap at {gap['t']}: packets after seq {gap['after_seq']} were lost before they were read.")


def sync_loop() -> None:
    snapshot_at = 0.0
    while True:
        try:
            poll()
            if time.time() - snapshot_at >= 60:
                snapshot()
                snapshot_at = time.time()
        except Exception as e:      # keep recording through any single failure
            print(f"mission sync: {e}", file=sys.stderr)
        time.sleep(15)


def probe() -> None:
    stamp = now().encode()
    blob("PUT", "probe.txt", stamp)
    if blob("GET", "probe.txt") != stamp:
        raise StoreError("probe blob read back differently")
    print("read and write ok")


def main() -> int:
    parser = argparse.ArgumentParser(prog="mission", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("act", help="send an action batch, recorded durably before and after")
    p.add_argument("key", help="idempotency key: unique and descriptive")
    p.add_argument("actions", help="JSON file with the actions list (or - for standard input)")
    p = commands.add_parser("checkpoint", help="save a note of where the mission is, and the work directory")
    p.add_argument("note", nargs="?", default="-", help="text file (default: standard input)")
    commands.add_parser("status", help="show the stored checkpoint, batches and receipts")
    commands.add_parser("restore", help="fetch stored state into this container")
    commands.add_parser("sync", help="record new receipts and store the work directory, once")
    commands.add_parser("sync-loop", help="sync every 15 seconds")
    commands.add_parser("probe", help="check that the durable store can be written and read")
    args = parser.parse_args()
    try:
        if args.command == "act":
            return act(args.key, args.actions)
        if args.command == "checkpoint":
            checkpoint(args.note)
        elif args.command == "status":
            status()
        elif args.command == "restore":
            restore()
        elif args.command == "sync":
            poll()
            snapshot()
        elif args.command == "sync-loop":
            sync_loop()
        elif args.command == "probe":
            probe()
    except StoreError as e:
        print(f"mission: {e}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
