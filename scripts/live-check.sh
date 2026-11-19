#!/usr/bin/env bash
# The live check (skills/regent-workflow, "Live checks"), after a release:
# template.regents.sh read the way an agent reads it through the regents CLI, then
# in plain requests.
#
#   SIWA_AGENT_HOME=<the agent's key folder> make live-check
#
# SIWA_AGENT_HOME is the folder holding the agent's key.json, as the regents CLI
# reads it. Give its full path.
# 1. The CLI as the paired agent: regents uplift-factory doctor, then agents whoami;
#    the agent must be paired.
# 2. Plain requests with curl, signed out, each address once: no cookie is sent and
#    none is kept, and every request sends Global Privacy Control, so none starts a
#    visit. /capabilities.json must answer 200 and name this checkout's commit as the
#    one the site runs; every public page listed below must answer 200 with an HTML
#    page; every public document listed below must answer 200. Each address prints
#    one pass or fail line, and every one is read before a failure stops the check.
# Nothing is rendered (Sean, 19 Nov 2026, "delete all tests": the browser walk went
# with them). A page's scripts and errors, the part each page should show, the
# requests a page makes, its fit at 1280 and 390 wide, the WebMCP tools the home page
# offers and their reads, signed or not, and a document's type are not looked at.
# /too-many-pages, which answers 429 by design, is not read; nor is any signed-in
# page, or any lab that answers only on a developer's machine.
# It runs from a checkout of the live commit. It writes only the agent's own row on
# the site, when the agent was last seen (added the first time). The CLI signs the
# agent in again when its sign-in is about to end, as it does for any command. Needs
# regents, python3, curl and jq. A site copying this script sets its own address, CLI
# group and lists below and keeps every check the same.
set -euo pipefail

live_url="https://template.regents.sh"
cli_site="uplift-factory"

# Every signed-out page that answers 200 on the live site.
pages=(/ /privacy /terms /docs /about /changelog /skills /agents
  /agents/other /agents/codex /agents/grok-bot /agents/muse /agents/hermes
  /agents/dots /agents/ironclaw /agents/openclaw /agents/claude-code /agents/pi
  /showcase /showcase/preview /showcase/privy /showcase/wallet /showcase/payments
  /showcase/funds /showcase/discussion /showcase/figures /showcase/grammar
  /showcase/grammar/verbs /showcase/grammar/layers
  /animations /animations/crown /animations/cube /animations/foil
  /animations/buttons /animations/twin-cube /animations/keyfleet
  /animations/harbour /animations/harbour/inn /animations/harbour/forge
  /animations/harbour/castle /animations/wonders /animations/swarm-city
  /animations/swarm-city/inn /animations/swarm-city/forge
  /animations/swarm-city/castle /animations/datascape /animations/frosted-glass
  /animations/menu /animations/parts /animations/value /animations/ask
  /animations/glow /animations/ink /animations/grain /animations/cards
  /animations/particles /animations/cells /animations/header-footer
  /animations/header-footer/long)

# The public documents beside them.
documents=(/healthz /openapi.json /api-contract.openapiv3.yaml /sitemap.xml
  /robots.txt /llms.txt /agents.md /skill.md
  /agents/other/skill.md /agents/codex/skill.md /agents/grok-bot/skill.md
  /agents/muse/skill.md /agents/hermes/skill.md /agents/dots/skill.md
  /agents/ironclaw/skill.md /agents/openclaw/skill.md /agents/claude-code/skill.md
  /agents/pi/skill.md /.well-known/security.txt /indexnow-key.txt
  /.well-known/api-catalog /build/skill.md /.well-known/agent-skills/index.json
  /showcase/catalog /showcase/style.css)

: "${SIWA_AGENT_HOME:?Set SIWA_AGENT_HOME to the folder holding the key of the agent this check runs as.}"
[ -f "$SIWA_AGENT_HOME/key.json" ] || { echo "$SIWA_AGENT_HOME holds no key.json. Give its full path." >&2; exit 1; }
root="$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)"
checkout_commit="$(git -C "$root" rev-parse HEAD)"

echo "==> CLI: regents $cli_site doctor"
regents "$cli_site" doctor --base-url "$live_url"

echo "==> CLI: regents $cli_site agents whoami"
answer="$(regents "$cli_site" agents whoami --json --base-url "$live_url")" || { echo "$answer" >&2; exit 1; }
status="$(printf '%s' "$answer" | python3 -c 'import json, sys; d = json.load(sys.stdin)["data"]; print(d["status"], d["agent"]["wallet"])')"
echo "$status"
case "$status" in
  "paired "*) ;;
  *) echo "The agent with the key in $SIWA_AGENT_HOME is not paired on $live_url." >&2; exit 1 ;;
esac

checked=0
failed=0

pass() {
  echo "  ✓ $1"
}

fail() {
  echo "  ✗ $1: $2"
  failed=$((failed + 1))
}

# One plain request: the address, then what its answer must be (capabilities,
# page or document). curl prints the body, then a last line with the status and
# the content type; when it fails, it says why on the line above.
read_address() {
  local path="$1" kind="$2" accept="*/*" answer last status type body live_commit
  checked=$((checked + 1))
  if [[ $kind == page ]]; then
    accept="text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
  fi
  if ! answer="$(curl --fail --silent --show-error --max-time 20 \
    --header "Accept: $accept" --header "Sec-GPC: 1" \
    --write-out '\n%{http_code} %{content_type}' "$live_url$path")"; then
    last="${answer##*$'\n'}"
    fail "$path" "status ${last%% *}"
    return
  fi
  last="${answer##*$'\n'}"
  status="${last%% *}"
  type="${last#* }"
  body="${answer%$'\n'*}"

  if [[ $status != 200 ]]; then
    fail "$path" "status $status"
  elif [[ $kind == page && ($type != text/html* || $body != *"</html>"*) ]]; then
    fail "$path" "status 200 without an HTML page ($type)"
  elif [[ $kind == capabilities ]]; then
    if ! live_commit="$(jq -er '.build.commit | strings' <<<"$body")"; then
      fail "$path" "names no build commit"
    elif [[ $live_commit != "$checkout_commit" ]]; then
      fail "$path" "the site runs $live_commit, not $checkout_commit; run the live check from a checkout of the live commit"
    else
      pass "$path runs $live_commit"
    fi
  else
    pass "$path"
  fi
}

echo "==> Plain requests to $live_url, signed out"
read_address /capabilities.json capabilities
for path in "${pages[@]}"; do
  read_address "$path" page
done
for path in "${documents[@]}"; do
  read_address "$path" document
done

if ((failed > 0)); then
  echo "  ✗ $failed of $checked addresses failed."
  exit 1
fi
echo "  ✓ $checked of $checked addresses answered."
