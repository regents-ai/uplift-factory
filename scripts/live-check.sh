#!/usr/bin/env bash
# Check a running factory release using a paired agent and this release's checkout.
set -euo pipefail

live_url="${LIVE_URL:-http://localhost:4000}"
while [[ $live_url == */ ]]; do
  live_url="${live_url%/}"
done
[[ $live_url =~ ^https?://[^[:space:]]+$ ]] || {
  echo "LIVE_URL must start with http:// or https://" >&2
  exit 1
}
root="$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
checkout_commit="$(git -C "$root" rev-parse HEAD)"

fail() { echo "$*" >&2; exit 1; }

command -v curl >/dev/null 2>&1 || fail "This check requires curl."
command -v jq >/dev/null 2>&1 || fail "This check requires jq."

read_address() {
  local path="$1" response
  response="$(curl --proto =http,https --globoff --fail --silent --show-error --max-time 20 \
    --header 'Sec-GPC: 1' --write-out '\n%{http_code}' -- "$live_url$path")" || return 1
  [[ ${response##*$'\n'} == 200 ]] || fail "$path returned HTTP ${response##*$'\n'}"
  printf '%s' "${response%$'\n'*}"
}

echo "Checking $live_url"
health="$(read_address /healthz)"
[[ $health == ok ]] || fail "/healthz did not report ok"
read_address /api/v1/health | jq -e '.status == "ok" and .migrations_applied == true' >/dev/null ||
  fail "/api/v1/health did not report a healthy database with all migrations applied"
read_address /capabilities.json |
  jq -e --arg commit "$checkout_commit" '.site == "uplift-factory" and .build.commit == $commit' >/dev/null ||
  fail "/capabilities.json did not identify uplift-factory running $checkout_commit"

: "${SIWA_AGENT_HOME:?Set SIWA_AGENT_HOME to the paired factory agent key folder.}"
[[ -f "$SIWA_AGENT_HOME/key.json" ]] || fail "SIWA_AGENT_HOME holds no key.json"
regents uplift-factory doctor --help >/dev/null 2>&1 ||
  fail "This check requires a regents CLI with the uplift-factory command group."
regents uplift-factory doctor --base-url "$live_url"
regents uplift-factory agents whoami --json --base-url "$live_url" |
  jq -e '.data | .audience == "uplift-factory" and .status == "paired" and .authenticated == true' >/dev/null ||
  fail "agents whoami did not confirm a paired factory agent"

echo "Uplift Factory $checkout_commit is healthy and the agent is paired."
