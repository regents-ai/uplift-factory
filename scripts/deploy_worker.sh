#!/usr/bin/env bash
# Deploy an always-on Uplift Factory OrderBridge cloud worker to Fly.io.
#
# Usage:
#   scripts/deploy_worker.sh [fly-app-name]   # default: uplift-factory-worker
#
# Required Fly secrets on the target app before first deploy:
#   fly secrets set -a uplift-factory-worker \
#     SECRET_KEY_BASE="$(openssl rand -hex 48)" \
#     DATABASE_URL="postgres://..." \
#     UPLIFT_FACTORY_OPERATOR_TOKEN="<matching TECHTREE_FACTORY_OPERATOR_TOKEN on regents-sh-web>" \
#     ANTHROPIC_API_KEY="sk-ant-..." \
#     GEMINI_API_KEY="AIza..." \
#     OPENAI_API_KEY="sk-..."
set -euo pipefail

app="${1:-uplift-factory-worker}"
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

if [[ -n "$(git status --porcelain)" ]]; then
  echo "Refusing to deploy: commit or clean working tree first." >&2
  exit 1
fi

commit="$(git rev-parse HEAD)"
label="${commit:0:7}"
image="registry.fly.io/$app:worker-$label"

echo "==> Checking required secrets on $app"
secrets_out="$(fly secrets list -a "$app" 2>/dev/null || true)"
for req in SECRET_KEY_BASE DATABASE_URL UPLIFT_FACTORY_OPERATOR_TOKEN; do
  if ! grep -q "$req" <<<"$secrets_out"; then
    echo "Missing required Fly secret $req on $app. Set it with 'fly secrets set -a $app ...' first." >&2
    exit 1
  fi
done

echo "==> Building $image from $commit"
fly deploy . \
  --config platform/fly.worker.toml \
  --app "$app" \
  --build-only \
  --push \
  --remote-only \
  --build-arg SOURCE_COMMIT="$commit" \
  --image-label "worker-$label"

echo "==> Releasing $image to $app (always-on min_machines_running=1)"
fly deploy \
  --config platform/fly.worker.toml \
  --app "$app" \
  --image "$image" \
  --ha=false
