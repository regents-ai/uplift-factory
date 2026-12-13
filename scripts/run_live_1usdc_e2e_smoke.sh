#!/usr/bin/env bash
# End-to-end verification harness for Techtree's $1.00 USDC Skill Uplift
# across BOTH Base Mainnet x402 v2 and Tempo Mainnet MPP.
#
# Safety: defaults to $0 preflight + balance check ONLY.
# Pass `--execute-live-2usdc` explicitly (with PAYER_PRIVATE_KEY exported) to
# execute one $1.00 Base x402 order + one $1.00 Tempo MPP order ($2.00 total).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FIXTURE_KIND="workflow"
ORIGIN="${TECHTREE_ORIGIN:-https://regents.sh}"
MODEL="${PREFERRED_MODEL:-qwen3-8b}"
OUT_DIR="${E2E_OUT_DIR:-/tmp/techtree-1usdc-e2e-$(date +%Y%m%d-%H%M%S)}"
EXECUTE_LIVE="false"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --execute-live-2usdc) EXECUTE_LIVE="true"; shift ;;
    --fixture) FIXTURE_KIND="${2:-workflow}"; shift 2 ;;
    *) echo "Unknown arg: $1 (supported: --execute-live-2usdc, --fixture workflow|evidence)" >&2; exit 2 ;;
  esac
done

if [[ "$FIXTURE_KIND" == "evidence" ]]; then
  FIXTURE_DIR="${SCRIPT_DIR}/fixtures/x402_evidence_skill_28cases"
  CASE_DESC="28 cases — statistically powered 14/7/7 evidence fixture"
else
  FIXTURE_DIR="${SCRIPT_DIR}/fixtures/x402_e2e_skill_12cases"
  CASE_DESC="12 cases — workflow smoke fixture"
fi

mkdir -p "$OUT_DIR"
echo "=== Output directory: $OUT_DIR ==="
echo "=== Fixture: $FIXTURE_DIR ($CASE_DESC, model=$MODEL) ==="

echo "--- [1/4] \$0 Preflight: Base x402 v2 ---"
uv run "${SCRIPT_DIR}/buy_skill_uplift_x402.py" \
  --origin "$ORIGIN" --rail x402 preflight \
  --skill-md "${FIXTURE_DIR}/SKILL.md" \
  --cases-json "${FIXTURE_DIR}/cases.json" \
  --preferred-model "$MODEL" \
  --title "E2E Smoke (Base x402)" > "${OUT_DIR}/preflight_x402.json"
echo "Base x402 preflight OK (HTTP 402 captured in ${OUT_DIR}/preflight_x402.json)"

echo "--- [2/4] \$0 Preflight: Tempo MPP ---"
uv run "${SCRIPT_DIR}/buy_skill_uplift_x402.py" \
  --origin "$ORIGIN" --rail mpp preflight \
  --skill-md "${FIXTURE_DIR}/SKILL.md" \
  --cases-json "${FIXTURE_DIR}/cases.json" \
  --preferred-model "$MODEL" \
  --title "E2E Smoke (Tempo MPP)" > "${OUT_DIR}/preflight_mpp.json"
echo "Tempo MPP preflight OK (HTTP 402 captured in ${OUT_DIR}/preflight_mpp.json)"

if [[ "$EXECUTE_LIVE" != "true" ]]; then
  echo ""
  echo "DRY-RUN COMPLETE (\$0.00 spent). Both Base x402 and Tempo MPP 402 challenges verified."
  echo "To execute live \$1.00 Base x402 + \$1.00 Tempo MPP orders (\$2.00 USDC + bounded Colab GPU compute):"
  echo "  export PAYER_PRIVATE_KEY=0x..."
  echo "  bash $0 --fixture ${FIXTURE_KIND} --execute-live-2usdc"
  exit 0
fi

if [[ -z "${PAYER_PRIVATE_KEY:-}" ]]; then
  echo "ERROR: export PAYER_PRIVATE_KEY=0x... before running --execute-live-2usdc" >&2
  exit 1
fi

echo "--- [3/4] Live \$1.00 Base x402 v2 Order + Pre-Submit Journal + Auto-Wait + Verified Download ---"
uv run "${SCRIPT_DIR}/buy_skill_uplift_x402.py" \
  --origin "$ORIGIN" --rail x402 pay \
  --skill-md "${FIXTURE_DIR}/SKILL.md" \
  --cases-json "${FIXTURE_DIR}/cases.json" \
  --preferred-model "$MODEL" \
  --title "E2E Live (${FIXTURE_KIND}, Base x402)" \
  --max-price-usdc "1.00" \
  --journal "${OUT_DIR}/journal_x402.json" \
  --wait --poll-interval 15 --wait-timeout 3600 \
  --receipt-out "${OUT_DIR}/receipt_x402.json" \
  -o "${OUT_DIR}/package_x402.tar.gz"

echo "--- [4/4] Live \$1.00 Tempo MPP Pull Order + Pre-Submit Journal + Auto-Wait + Verified Download ---"
uv run "${SCRIPT_DIR}/buy_skill_uplift_x402.py" \
  --origin "$ORIGIN" --rail mpp pay \
  --skill-md "${FIXTURE_DIR}/SKILL.md" \
  --cases-json "${FIXTURE_DIR}/cases.json" \
  --preferred-model "$MODEL" \
  --title "E2E Live (${FIXTURE_KIND}, Tempo MPP)" \
  --max-price-usdc "1.00" \
  --journal "${OUT_DIR}/journal_mpp.json" \
  --wait --poll-interval 15 --wait-timeout 3600 \
  --receipt-out "${OUT_DIR}/receipt_mpp.json" \
  -o "${OUT_DIR}/package_mpp.tar.gz"

echo "=== LIVE \$2.00 E2E COMPLETE ==="
ls -lh "${OUT_DIR}"
