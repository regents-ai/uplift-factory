#!/bin/sh
set -eu
dir="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
if [ ! -x "$dir/node_modules/.bin/everystate" ] && [ -z "${EVERYSTATE_BIN:-}" ]; then
  (cd "$dir" && npm ci --ignore-scripts --no-audit --no-fund --loglevel=error)
fi
PYTHONDONTWRITEBYTECODE=1 python3 "$dir/check.py" "$@"
