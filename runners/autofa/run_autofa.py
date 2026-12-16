#!/usr/bin/env python3
"""Standalone entrypoint invoked by `UpliftFactory.Runner.Uv` inside `sandbox-exec`."""

from __future__ import annotations

import sys
from pathlib import Path

_AUTOFA_DIR = Path(__file__).resolve().parent
if str(_AUTOFA_DIR) not in sys.path:
    sys.path.insert(0, str(_AUTOFA_DIR))

from techtree_autofa.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
