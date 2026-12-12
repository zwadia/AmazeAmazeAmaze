"""Start the mission control collector and web server together.

    python3 mission_control/run.py

Then open http://127.0.0.1:8790/ . Read-only: nothing here sends an action to
the game.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from collector import Collector  # noqa: E402
from server import HOST, PORT, serve  # noqa: E402


def main() -> None:
    httpd = serve()  # bind first so a second copy fails fast
    collector = Collector()
    collector.start()
    print(f"mission control: http://{HOST}:{PORT}/  (Ctrl-C to stop)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        collector.stop.set()
        httpd.server_close()


if __name__ == "__main__":
    main()
