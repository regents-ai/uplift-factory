#!/bin/bash
set -euo pipefail
# Hardened Harbor verifier: pinned PATH, fail-closed reward.txt=0, isolated env -i + python3 -I.
export PATH="/usr/local/bin:/usr/bin:/bin"
unset BASH_ENV ENV PYTHONPATH PYTHONSTARTUP
/bin/mkdir -p /logs/verifier
printf '0\n' > /logs/verifier/reward.txt
if /usr/bin/env -i PATH="/usr/local/bin:/usr/bin:/bin" python3 -I /tests/check.py; then
  printf '1\n' > /logs/verifier/reward.txt
else
  printf '0\n' > /logs/verifier/reward.txt
fi
