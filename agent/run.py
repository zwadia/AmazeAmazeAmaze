"""Runner: `python -m agent.run` (dry-run) or `python -m agent.run --live`."""
import argparse
import json
import signal
import sys
import threading
import time

from . import config as C
from .api import SpaceRaceApi
from .db import Store
from .recorder import Recorder, Wake
from .sender import GuardedSender
from .status import StatusServer
from .world import WorldReader


def make_logger():
    C.LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = C.LOG_DIR / f"agent-{time.strftime('%Y%m%d')}.jsonl"
    lock = threading.Lock()

    def log(event, **fields):
        line = json.dumps({"t": time.strftime("%H:%M:%S"), "event": event, **fields}, default=str)
        with lock:
            with open(path, "a") as f:
                f.write(line + "\n")
        if event not in ("packet",):
            print(line[:400], flush=True)

    return log, path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fable-led Space Race agent")
    parser.add_argument("--live", action="store_true", help="really send actions (default: dry-run)")
    parser.add_argument("--no-strategist", action="store_true", help="record and serve status only")
    parser.add_argument("--wakes", type=int, default=None, help="stop after this many strategist wakes")
    parser.add_argument("--port", type=int, default=None, help="status page port (default 8787)")
    parser.add_argument("--effort", default=None, help="Claude effort: low, medium, high, xhigh or max")
    args = parser.parse_args(argv)

    env_file = C.load_env()
    overrides = {}
    if args.port:
        overrides["status_port"] = args.port
    if args.effort:
        overrides["effort"] = args.effort
    cfg = C.load_config(overrides)
    log, log_path = make_logger()
    store = Store(C.DB_PATH)
    api = SpaceRaceApi()
    if not api.base_url or not api.token:
        sys.exit("SPACERACE_API_URL and SPACERACE_API_TOKEN are not set (looked in the environment and .env)")
    stop_event, wake = threading.Event(), Wake()
    sender = GuardedSender(api, store, cfg, live=args.live, log=log)
    log("start", mode=sender.mode, model=cfg["model"], env_file=env_file, db=str(C.DB_PATH), log_file=str(log_path),
        kill_switch=str(C.STOP_FILE))

    threads = [Recorder(api, store, cfg, log, stop_event, wake), WorldReader(api, store, cfg, log, stop_event, wake)]
    status = StatusServer(store, sender, cfg, log)
    threads.append(status)
    if not args.no_strategist:
        from .strategist import Strategist  # imported late so recording works without the SDK
        threads.append(Strategist(store, sender, cfg, log, stop_event, wake, live=args.live, max_wakes=args.wakes))
    for t in threads:
        t.start()
    print(f"status page: http://localhost:{cfg['status_port']}/   mode: {sender.mode}   "
          f"kill switch: touch {C.STOP_FILE}", flush=True)

    signal.signal(signal.SIGINT, lambda *a: stop_event.set())
    signal.signal(signal.SIGTERM, lambda *a: stop_event.set())
    while not stop_event.is_set():
        stop_event.wait(0.5)
    status.shutdown()
    log("stop")


if __name__ == "__main__":
    main()
