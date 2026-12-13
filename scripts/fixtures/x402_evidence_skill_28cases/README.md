# Evidence-Qualified Skill Fixture (28 Distinct Cases)

This 28-case fixture (`14` working / `7` selection / `7` final under Techtree's split) is designed for **statistically powered paired binary uplift tests**:
- With `7` independent final cases, `7/7` net improvements with `0` regressions achieves an exact two-sided McNemar p-value of `2 * (1/2)^7 = 0.0156 < 0.05`.
- Every prompt is distinct and exercises a consistent underlying decision table with non-obvious precedence rules (`data_loss_risk=true` overrides maintenance windows -> `P0-PAGE`; valid `CHG-*` maintenance ticket overrides non-data-loss alerts -> `IGNORE-MAINT`; `maintenance_ticket=NONE` is NOT a valid maintenance window; enterprise `error_rate >= 10%` -> `P0-PAGE`; enterprise `error_rate >= 5%` or `latency_p99_ms >= 3000` -> `P1-ONCALL`; self_serve `error_rate >= 10%` -> `P1-ONCALL`; self_serve `< 10%` or `internal_only` -> `P2-TRIAGE`; `customer_impact=none` without data loss -> `P3-BACKLOG`).
- The starting `SKILL.md` deliberately omits these rules so a realistic baseline lands well below saturation and leaves genuine headroom for improvement.
