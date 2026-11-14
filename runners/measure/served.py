"""Says which of the models a measurement asks Ollama serves on this machine, by their weights.

    python served.py --ollama ADDRESS --report FILE MODEL [MODEL ...]

Writes, into the working folder, FILE: each MODEL and the `sha256:` digest of its
weights as Ollama at ADDRESS reports them, or null when Ollama does not have it.
Nothing is pulled. When Ollama is not running, it says so on its last line and exits
with status 2, writing nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from measure import NoModel, NotRunning, weights


def served(ollama: str, model: str) -> str | None:
    try:
        return weights(ollama, model)
    except NoModel:
        return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("models", nargs="+")
    args = parser.parse_args()

    try:
        report = {"models": {model: served(args.ollama, model) for model in args.models}}
    except NotRunning as not_running:
        print(not_running, file=sys.stderr)
        return 2

    Path(args.report).write_text(json.dumps(report, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
