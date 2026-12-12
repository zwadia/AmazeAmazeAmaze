#!/usr/bin/env python3
"""Lint a flight or site-autonomy script against the Space Race Python-subset VM grammar.

Usage: python3 tools/lint_vm.py PATH [entry]   (entry defaults to "step")
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sim.vm import MAX_SOURCE_BYTES, lint_source  # noqa: E402


def main(argv):
    if len(argv) not in (2, 3):
        print(__doc__.strip())
        return 2
    path = Path(argv[1])
    entry = argv[2] if len(argv) == 3 else "step"
    src = path.read_text()
    errors = lint_source(src, entry)
    for message in errors:
        print(f"VM LINT ERROR: {message}")
    if errors:
        return 1
    size = len(src.encode("utf-8"))
    print(f"OK: {path} passes the Space Race Python-subset VM checks ({size:,} of {MAX_SOURCE_BYTES:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
