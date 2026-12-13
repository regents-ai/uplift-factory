#!/bin/bash
set -euo pipefail
# Hardened Harbor verifier: pinned PATH, unset -f / builtin printf (defeats export -f printf),
# fail-closed reward.txt=0, isolated env -i + python3 -I, host-readable reward.txt (no umask 077).
export PATH="/usr/local/bin:/usr/bin:/bin"
unset BASH_ENV ENV PYTHONPATH PYTHONSTARTUP
unset -f printf mkdir rm 2>/dev/null || true
/bin/mkdir -p /logs/verifier
builtin printf '0
' > /logs/verifier/reward.txt
if /usr/bin/env -i PATH="/usr/local/bin:/usr/bin:/bin" python3 -I /tests/check.py; then
  builtin printf '1
' > /logs/verifier/reward.txt
else
  builtin printf '0
' > /logs/verifier/reward.txt
fi
