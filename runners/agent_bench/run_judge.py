"""Standalone entrypoint for `uv run --frozen --offline --project runners/agent_bench -- python run_judge.py ...`."""

from __future__ import annotations

import sys
from pathlib import Path

RUNNERS_DIR = str(Path(__file__).resolve().parent.parent)
if RUNNERS_DIR not in sys.path:
    sys.path.insert(0, RUNNERS_DIR)

from agent_bench.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
