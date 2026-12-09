#!/bin/bash
set -euo pipefail
# Hardened Harbor verifier: pre-wipe reward file and run check.py in isolated Python mode (-I).
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt
if python3 -I /tests/check.py; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi
