# Workflow Smoke Fixture (12 Cases — NOT Statistically Powered Proof)

This 12-case fixture (`4` working / `4` selection / `4` final) is a **workflow smoke fixture** for verifying:
- `$0` preflight validation and HTTP `402` challenge generation,
- Base x402 v2 and Tempo MPP pull-mode settlement,
- Split creation, Colab search execution, packaging, and delivery,
- Honest `inconclusive` verdict + manual `$1.00` refund-due accounting.

**Statistical note:** With only `4` independent binary final cases, even `4/4` net improvements with `0` regressions yields an exact two-sided McNemar p-value of `2 * (1/2)^4 = 0.125 > 0.05`. For statistically powered uplift proof, use `scripts/fixtures/x402_evidence_skill_28cases/` (`28` distinct cases -> `14` working / `7` selection / `7` final; `7/7` exact two-sided McNemar `p = 0.0156 < 0.05`).
