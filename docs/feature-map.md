# Feature map

What a person or an agent can do on this site and factory that a standing check or
verified live end-to-end run proves. The platform keeps no ExUnit/Vitest suite
(Sean, 19 Nov 2026: "Delete all tests from all repos, the code works now and it will
work in the future."), so the standing checks are the six-lane `make toys` runs on
public samples, static & invariant checks, the live site check, and verified live
Techtree fulfillment runs.

## Factory operator commands (all six lines)

The factory runs on the operator's machine (with optional ephemeral Colab GPU lanes).

| What | Check |
| --- | --- |
| Run all six lines (`skills`, `evals`, `environments`, `models`, `forecasting`, `model_climb`) on public samples through customer packaging | The dated `make toys` run in [README.md](../README.md#toys) |
| Static style, Elixir precommit, required fixes, CLI schema, SIWA parity, and runner/plugin invariants | `make check`, `make check-plugins`, `cd runners/environment_check && uv run --frozen --offline python internals.py`, and `runners/verify_adversarial_invariants.py` |
| Campaign 12 (`Qwen4-35B-A3B`) evals & Yukon `mlx.fast` integration | Verified across Techtree eval benchmarks and `Qwen4` native OpenAI tool calling (`fdd1ec33`) |

## Verified live end-to-end Techtree fulfillment (`af5c7675`, Dec 5–8 2026)

| What | Verified Proof / Architecture |
| --- | --- |
| 3-rail call-less Skills purchase & `$1` promo (`skills-pilot-x402-v1`, 20-slot cap) | Base Mainnet `x402 v2` (`eip155:8453`), Tempo Mainnet `MPP` (`eip155:4217`), and Circle Arc Mainnet (`eip155:5042` `x402 v2` via Arclight facilitator + `MPP` + direct tx); cross-rail `payment_transaction_hash` uniqueness via Postgres partial unique index `job_orders_x402_skills_payment_tx_unique`; manual `$1` founder refund UI |
| Live `OrderBridge` → `SkillColab` → `deliver` → `handoff_pilot` pipeline | Verified end-to-end on `af5c7675`: `OrderBridge` live claim → `skill_check` → `baseline` (`nemotron-3-nano:4b`) → live Colab T4 `SkillColab` (`preferred_model`, `collateral_urls`, `input_fileverse_url`) → `selection` & `final_test` → struct-safe `Package.has_internal_cost_key?/1` `SkillTrace.for_stage/1` → live progress heartbeats (`POST /api/v1/techtree/factory/orders/:id/progress`) → `POST .../deliver` → live final Fileverse output dDoc + live PubSub `AdoptionCard` delivery → founder `handoff_pilot` → verified HTTPS `.tar.gz` package download |
| Private Flycast 6PN Fileverse delivery (`regent-fileverse-api v2`) | `0` public Fly IPs (`fdaa:4c:ea45:0:1::3f` private ingress only); `regents-sh-web` communicates strictly over `http://regent-fileverse-api.flycast` (`inet6: true`); Morgan + stdout `sed -u` strip `?apiKey=` (`RAW_APIKEY_LEAKS=0`); external `regent-fileverse-api.fly.dev` fails closed (`NXDOMAIN`); initial Skill inputs and final uplift outputs publish as encrypted `https://docs.fileverse.io/...` dDocs |
| Customer trace isolation & paired-agent JSON API | Strictly COGS/Stripe-scrubbed `SkillTrace` (`skills-run-trace/1`, `factory-run-trace/1`) and paired-agent `techtree_orders_trace` structured JSON API |
| Public storefront, CLI, & companion ecosystem | [regents.sh/techtree](https://regents.sh/techtree), [github.com/regents-ai/techtree](https://github.com/regents-ai/techtree), `regents-cli 2.0.2` (`41` live Techtree MCP tools, zero `--input -`), and sibling focus product **Regents Cloak** (`0.9.3 Beta`) |

## Live site

Run `LIVE_URL=<factory URL> SIWA_AGENT_HOME=<paired agent folder> make live-check`
from the checkout of the running release. The default address is
`http://localhost:4000`. The check requires a Regents CLI (`regents-cli 2.0.2`) that
includes the `uplift-factory` command group.

| What | Check |
| --- | --- |
| The database answers and all release migrations are applied | `/healthz` and `/api/v1/health` |
| The factory runs this checkout's commit | `/capabilities.json` |
| The CLI can reach the factory and the agent is paired | `regents uplift-factory doctor` and `regents uplift-factory agents whoami` |
