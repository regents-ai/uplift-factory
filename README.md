# Techtree Uplift Factory

**Verifiable, before-and-after improvement for AI agent Skills, Evals, RL Environments, Fine-Tuned Models, Forecasters, and Weight Climbs.**

Most AI prompt engineering and model tuning is guesswork: someone edits a prompt or trains a LoRA, eyeballs a few outputs, and hopes it helped. **Techtree** turns that into an auditable engineering loop. Every job starts with your real failure cases, holds out a blind test split the optimizer never sees, runs pinned open-source tools, checks for leakage and reward hacking, and ends with a paired statistical verdict plus a standalone deliverable you can re-verify offline on your own machine.

This repository is the full open-source factory behind [Techtree](https://regents.sh/techtree). You can self-host and run every lane locally for free, or pay Techtree to run the GPU harness, statistical gating, and delivery for you.

## Why It Is Worth Paying Techtree

1. **You pay for verified lift, not prompt vibes.** Every Skills uplift is tested on held-out cases the reviser never saw, with exact grading, zero-leak checks, and a paired significance test. Every delivered package includes the original, the revised artifact, a clean `SKILL.md.patch`, the held-out test cases, SHA-256 digests, and a standalone rerun script (`rerun/check.sh`) you can run on your own machine with zero dependency on Techtree.
2. **Outcome-aligned, risk-free Skills pricing.** A managed Skills uplift costs at most **$149** — paid by card or call-less over HTTP via **Base USDC (`x402`)**, **Tempo `USDC.e` (`MPP`)**, or **Arc `USDC`**. If your Skill already scores `>= 90%` on working cases, or if the completed blind test shows no statistically verified improvement, Techtree refunds **$129** and keeps **$20** for the rerunnable diagnostic report. Any failure before a valid report gets a full **$149** refund.
3. **Real, published before-and-after results across all six lanes** (full receipts and hashes on [regents.sh/techtree/results](https://regents.sh/techtree/results)):

| Lane | Public Benchmark | Before → After | Verification |
| :--- | :--- | :--- | :--- |
| **Skills** | `cloudflare/skills` (`agents-sdk`) | `75.68% → 92.79%` on `Qwen3-14B` (`+17.12 pp`, `42.6%` faster); `89.19% → 100.0%` on `Qwen4-35B-A3B` (`-76.1%` output tokens) | Blind `37×3` split, CMH `p = 0.00013` / `p = 0.00039`, `SkillEvaluator 100.0 (A)` across `7/7` harnesses |
| **Evals** | Stripe+GitHub Tool-Schema & Live-PG OWASP RLS | Prompt-injection false accepts cut `16.7% → 0.0%` & `13.9% → 2.8%`; monotonic `4B → 8B → 14B → Qwen4` curve | `688+` GPU checks, XML-hardened `(A,B)/(B,A)` local judge (`κ = 1.000`), `0` `AutoFA` flags |
| **Environments** | Real git-history `encode/httpx` & `tiangolo/fastapi` | Environment soundness `0/4 → 4/4 (100%)` each; `httpx` `Qwen3-14B 41.7%` vs `8B 25.0%` | `.git`-stripped Harbor `0.28.0` offline Docker + HF OpenEnv export, `48/48 (100%)` Docker parity |
| **Models** | `xlangai/spider` Live-SQLite Text-to-SQL (`20` unseen DBs) | `Qwen3-8B` specialist **`72.22%`** beats `Qwen3-8B` (`58.89%`) **and 4× larger `Qwen3-32B-AWQ` (`62.22%`, `+10.0 pp`)** | Live SQLite grading (`p = 0.0044`), `1.68×` faster & `3.72×` cheaper serving, Z3-verified OpenShell policy |
| **Forecasting** | `Salesforce/GiftEval` `electricity/H` (`6,912` held-out steps) | CRPS `45.71` (`SN-24h`) / `43.15` (`AutoETS`) → **`27.02` (`-40.9%`)**; 80% coverage `73.6% → 80.0%` | `Chronos-3-Large` + strictly causal ACI-CQR (`DM-HLN p = 1.28e-6`), bit-for-bit offline rerun |
| **Model Climb** | `NVIDIA-Nemotron-3-Nano-4B` Hybrid Mamba-2 + Attn SQL | `1.80%` (base) / `42.34%` (+Skill) → **`100.0%` (`111/111`) with zero Skill tokens (`6.0×` fewer prompt tokens)** | `0` frozen-layer violations, `0` leakage, offline-verified Ed25519 `techtree.model-climb.proof.v1alpha1` |

4. **Built on best-in-class open-source tools, not proprietary black boxes.** Uplift Factory pins and orchestrates NVIDIA `SkillEvaluator` & OpenShell/NemoClaw, Microsoft `SkillOpt`, Prime Intellect `Verifiers` & `prime-rl` (Muon + IPO + Dr. GRPO), `Harbor` offline Docker & Hugging Face `OpenEnv`, `AutoFA`, Hugging Face `TRL`/`PEFT`, and `Chronos-3` + `StatsForecast`.
5. **No vendor lock-in.** Self-host the entire factory locally for free with `make toys`, or pay Techtree per job when you want managed GPUs, blind statistical sign-off, and packaged delivery without maintaining the stack yourself.

## Buy a Call-Less Skill Uplift (`x402` on Base, `MPP` on Tempo, or `USDC` on Arc)

Any developer or AI agent can purchase a managed **Skills Uplift** directly over HTTP with zero sales call, zero manual quote, and zero Stripe link wait across **three stablecoin rails** — at the **$1 Skills launch promo** (`skills-pilot-x402-v1`, 20-slot cap, backed by a manual `$1` founder refund UI) or standard **$149** pricing:

- **Base Mainnet (`eip155:8453`, `USDC`)** via **x402 v2** (`PAYMENT-REQUIRED` / `PAYMENT-SIGNATURE` / `PAYMENT-RESPONSE`)
- **Tempo Mainnet (`eip155:4217`, `USDC.e`)** via **MPP (`intent="charge"`)** (`WWW-Authenticate: Payment` / `Authorization: Payment` / `Payment-Receipt`)
- **Circle Arc Mainnet (`eip155:5042`, `USDC`)** via **x402 v2** (Arclight facilitator) + **MPP** + direct Arc on-chain transfer proof (ERC-20 `0x3600…0000` 6-decimal or native 18-decimal USDC)

Cross-rail `payment_transaction_hash` uniqueness is enforced in PostgreSQL via partial unique index `job_orders_x402_skills_payment_tx_unique`.

1. **Discover terms (free):**
   ```sh
   curl -s https://regents.sh/api/v1/techtree/skills/uplift | jq
   ```
2. **Pack your Skill archive (`<= 5 MiB` `.tar.gz`):** place `SKILL.md` beside `cases/*.json` (at least 3 distinct cases, each with `prompt`, `answer`, and a distinct `wrong` string), plus optional `references/` or `collateral/` context.
3. **Preflight & fetch payment challenges (`$0` on invalid archives):** `POST https://regents.sh/api/v1/techtree/skills/uplift` (or `/api/v1/techtree/skills/uplift/x402`) with `material_archive_base64`, `preferred_model`, and optional `collateral_urls`. Invalid archives fail `422` before any payment is requested; valid archives return `402 Payment Required` with both `PAYMENT-REQUIRED` (Base + Arc x402 via Arclight) and `WWW-Authenticate: Payment` (Tempo MPP + Arc MPP) at the active offer price (`$1.00` during the 20-slot `skills-pilot-x402-v1` promo, `$149.00` standard).
4. **Pay & submit in one retry:** retry the `POST` with `PAYMENT-SIGNATURE` (Base/Arc x402) or `Authorization: Payment` (Tempo MPP / Arc USDC), or use [`scripts/buy_skill_uplift_x402.py`](scripts/buy_skill_uplift_x402.py) (`--payment-signature`, `--tempo-tx-hash`, or `--arc-tx-hash`, with `--preferred-model` and `--collateral-url`). Settlement creates a `paid` Skills order immediately (`201 Created` + `PAYMENT-RESPONSE` / `Payment-Receipt` + private `status_token` for `GET /api/v1/techtree/skills/uplift/:id`), streams live `OrderBridge` progress heartbeats and live PubSub `AdoptionCard` delivery, publishes end-to-end encrypted Fileverse dDocs (`https://docs.fileverse.io/...`) for initial Skill inputs and final uplift outputs, and exposes a strictly COGS/Stripe-scrubbed paired-agent `techtree_orders_trace` structured JSON API.

Prefer paying by card, using the `regents-cli 2.0.2` MCP/CLI surface (`41` live Techtree MCP tools, zero `--input -`), or running Evals, Environments, Models, Forecasting, or Model Climb? Start at [regents.sh/techtree](https://regents.sh/techtree) or inspect the unified web platform repository at [github.com/regents-ai/regents](https://github.com/regents-ai/regents). Sibling focus product: **Regents Cloak** (`0.9.3 Beta`).

> **Customer privacy & hygiene:** No customer material is ever committed to this repository (see [Customer material](#customer-material)), and no customer package, report, `ADOPTION.md`, or released trace contains internal compute costs, spend caps, CU figures, or Stripe accounting fields.

---

## Operator & Architecture Reference

### Status

Each line moves from "Planned" to "Runs" only when it has run end to end on
public sample material ([Toys](#toys)).

| Line | Step | Status |
| --- | --- | --- |
| Skills | Intake: a Skill is copied into its project's workspace and NVIDIA's SkillEvaluator checks its quality, offline, with the report and findings kept on the job | Runs |
| Skills | Success, scoring check, baseline, two revisions, selection, one final test and report: a person records what success means and one folder of cases, which the job splits once, seeded and with its sha256, into working, selection and final cases; every case's scoring is checked with no model, and a case that fails holds the job until an operator fixes or drops it; Prime Intellect's Verifiers measures the working cases without the Skill and with it, each case asked the agreed number of times; the job's improver rewrites the Skill once, plainly, and proposes the edits of one round of Microsoft's SkillOpt, both from the working cases alone, and a revision that holds a working case's prompt or answer is refused; Verifiers measures the original and the revisions not refused on the selection cases and the agreed rule selects one; the selected Skill and the original are measured once on the final cases, and the job ends with a report that reads the result as improved, not improved or inconclusive by the agreed rule. Measured on a small open model served on the same machine, free and with no key; the improver is that model too unless the job names a hosted one (see [Improver](#improver)) | Runs |
| Skills | Rerun: one command measures a reported Skill job's selected Skill again on the selection cases, on the same model or another one Ollama serves on the same machine, beside the selection's measurement of it; the final cases are never measured again | Runs |
| Skills | Package: one command builds a reported Skills job's package for its customer, one folder and one `.tar.gz` of it, the same byte for byte from the same job: the before-and-after report, the original and the selected Skill, `SKILL.md.patch`, `ADOPTION.md`, the final cases, a manifest of every file with its sha256, and what the customer needs to repeat the final test on their own computer with uv and Ollama alone, without this repository, its database or the factory | Runs |
| Evals | Intake, agreement (`--scorer exact\|local-judge\|brier\|crps`), review, build, baseline and report: an eval's cases are copied into its workspace and checked offline (shape, duplicates, enough cases); a person agrees what a pass is, the pass bar and the scorer (exact match by default, XML-hardened `(A,B)/(B,A)` order-swapped local model-as-judge with structured `RewardLedger` eligibility pre-gates, or strictly proper Brier / quantile CRPS rules with paired sign-flip permutation tests); a person reviews the cases and may reject some, which the build leaves out and the report lists; the remaining cases are packaged as a Prime Intellect Verifiers environment in its documented package shape, checked by Verifiers and built into a wheel, not published; Verifiers runs it against the small open model on the same machine, each case asked the agreed number of times, and the job ends with a report. Free and with no key | Runs (`exact`, `local-judge`, `brier`, and `crps` verified) |
| Evals | Rerun: one command measures a reported eval's package again with Verifiers' own run command, on the same model or another one Ollama serves on the same machine, and prints the score beside the baseline with the chance test | Runs |
| Evals | The full evaluation with `prime-rl` v0.12.0 (`mix uplift_factory.eval_prime_rl <job> --model <hf-repo> (--plan-only \| --gpu L4\|G4\|A100\|H100)`): validates `plan/eval.toml` offline with `EvalConfig` against the built Verifiers environment, or runs `prime-rl` `eval` against co-located vLLM on an ephemeral Google Colab GPU in the `:factory_gpu` Oban queue with structured `summary` (`brier_calibration`) and `autofa` rollout screening | Runs (offline `EvalConfig` verified on `prime-rl v0.12.0`; structured summary & AutoFA verified) |
| Environments | Intake, coverage and supplied tasks: a Skill or repository folder is copied into its workspace (refused first if it holds a file that keeps a secret) and checked offline; a person agrees what the environment must cover, how many tasks, the bar for a sound task and who agreed; an operator supplies tasks in Harbor's format, which Harbor's own loader checks offline | Runs |
| Environments | Generate Harbor 0.28.0 & optional Hugging Face OpenEnv (`hf-openenv.v1`) tasks from any Skill or repository via local Ollama (`--generate`), deterministic CSV examples (`--generate-csv`), git-history `Repo2RLEnv`, or an ephemeral Colab Linux/GPU runtime (`--generate-colab`), normalized to strict `no-network` + digest-only images, then validated through the same Harbor task check and Docker soundness gate as supplied tasks | Runs (`--generate`, `--generate-csv`, `Repo2RLEnv`, and HF OpenEnv export verified) |
| Environments | Soundness, per-attempt baseline and report: each task run with Harbor 0.28.0's own trial runner in a container with no network, from an image already on the machine named by digest, once with its known-good solution and once doing nothing, plus AutoFA (`0.1.0`) non-oracle screening receipt; a task that is not sound is dropped with the reason; with enough sound tasks, each `(task, repeat)` runs as its own AshOban `Attempt` in one-reply or multi-turn mode (supporting both native OpenAI `tools=[...]` schemas for Qwen4 and legacy text mode), scored by the task's own check; the job ends with a report. Every container is read back from Docker with its network off. Free and with no key | Runs (Harbor 0.28.0 verified on Docker + Ollama) |
| Models | Intake and qualification: an eval folder, or a reported eval job's cases less those its review rejected, is copied into the model project's workspace and checked by the Evals line's own check; the qualification then records plain facts (how many cases, exact grading, prompt and answer lengths, distinct answers) and says whether they are fit, with its reasons, against thresholds written in one place. No model is asked | Runs |
| Models | Agreement, baseline, training environment, training plan and report: a person records both questions with their own bars, the small model and its weights, the reference model, the repeats and who agreed, and the cases are split once into training and held-out sets; Verifiers measures the candidate and the reference on the held-out cases on the same machine (a reference Ollama does not serve there is recorded as not measured, never pulled); the training cases alone are packaged as a Verifiers environment and written as `prime-rl` v0.12.0 `plan/sft.toml` (`[[data.source]]`, validated offline with `SFTConfig`) and `plan/rl.toml` (`[[orchestrator.train.source]]`, FP32 LoRA optimizer/reduce defaults via `--rl-optimization-dtype float32`, `--optimizer adamw\|muon` default `adamw`, validated offline with `RLConfig`); the job waits for a person to approve training, with a report that says nothing has trained yet. Free and with no key | Runs |
| Models | Approval, local training, weight verification, final test and report: a person approves training with its learning rate (`--backend local`, default); baseline and pre-training verify source weight digests; Hugging Face's TRL 1.19.0 trains a LoRA adapter with PEFT 0.22.0 on the plan's settings and training rows alone, on this Mac's own GPU; Ollama serves the trained model on the same machine, and Verifiers measures it on the held-out cases with the baseline's repeats; the chance test compares it with the baseline, and the job ends with a report that reads the result as improved, not improved or inconclusive by the training bar, with the adapter, Z3-verified OpenShell/NemoClaw serving bundle, and each file's sha256 as the deliverable. Free and with no key | Runs |
| Models | Training with `prime-rl` v0.12.0 on NVIDIA GPUs (`--backend colab --gpu L4\|G4\|A100\|H100 --mode sft\|rl --optimizer adamw\|muon`): dispatches the training plan (and built Verifiers wheel for RL) to an ephemeral Google Colab GPU via `UpliftFactory.Runner.Colab` in the `:factory_gpu` Oban queue, downloads the trained LoRA adapter, merges and serves locally with source-weight verification, and runs the same held-out final test and customer packaging | Runs (`SFTConfig` / `RLConfig` with `adamw` and `muon` validated offline against `prime-rl v0.12.0`) |
| Forecasting | Intake (`mix uplift_factory.forecast_check`), agreement (`mix uplift_factory.agree`), strict causal walk-forward evaluation (`ForecastEval` + `chronos-forecasting 3.0.0` / `statsforecast 2.1.1` Colab runner), and `uplift-package/2` packaging: validates monotonic ISO-8601 time series and refuses future-leaking columns, enforces a fail-closed commercial license allowlist (`Apache-2.0`, `MIT`, `BSD-3-Clause`; allows `amazon/chronos-3-{tiny,mini,small,base,large}`, refuses TimesFM 3.x / Moirai), builds an immutable temporal split (`train-series.csv` <= cutoff, `held-out.csv` > cutoff) + optional `candidate-predictions.jsonl`, evaluates CRPS / WQL / MASE and 80% coverage across rolling origins with Diebold-Mariano HLN/HAC significance (`lag = horizon - 1`), and emits `scoring` + `chainagent-signal/1` `signal_contract` (`sha256:` `weights_sha256`). Free, offline, and with no key | Runs (`make toy-forecasting` verified end-to-end in 1 s; `19,475`-byte `uplift-package/2` and offline customer rerun verified) |
| Model Climb | Pre-GPU soundness & leakage intake (`mix uplift_factory.model_climb_check`, supporting `deltaleague` and `huggingface` `source_kind`), agreement (`mix uplift_factory.agree --track weights\|architecture --backend local\|colab`), offline paired verification (`ModelClimbLocal`) or capped Colab GPU execution (`ModelClimbGpu` running `train_nullspace_rlvr.py` or `pack_arch_bundle.py` with built-in `runners/model_climb/recipes/` or optional `--recipe-dir`, SHA-256 chunked transfers, and hard stop brakes), dead-end hypothesis ledger (`dead_ends.json`), signed RFC 8785 + Ed25519 `techtree.model-climb.proof.v1alpha1` + `techtree.experiments.v1` emission (`mix uplift_factory.emit_proof`), and `uplift-package/2` packaging | Runs (`make toy-model-climb` verified end-to-end in 1 s; `15,964`-byte `uplift-package/2` and offline customer Ed25519 proof rerun verified) |
| Evals, Environments, Models, Forecasting and Model Climb | Build a customer archive from a reported job, with the report, deliverables, checksums and rerun instructions | Runs (all six lines verified with `mix uplift_factory.package`). See [Package](#package). |

### Managed Bridge, Private Fileverse Delivery & Operator Console

The web console at `/admin/factory` (behind existing admin + `RegentPrivy.Owners` authentication, live-updated via `Oban.Notifier` for pause/resume/cancel/retry/package actions) and the optional env-gated `UpliftFactory.Factory.OrderBridge` Oban worker (inert unless `UPLIFT_FACTORY_SITE_URL` is configured) connect this factory to the public [Techtree](https://regents.sh/techtree) storefront ([github.com/regents-ai/regents](https://github.com/regents-ai/regents)).

- **3-rail fulfillment & `$1` Skills promo parity:** Managed Skills pilots (`skills-pilot-v3`, `skills-pilot-card-v1`, and call-less `skills-pilot-x402-v1`, including the 20-slot `$1` Skills promo with manual `$1` founder refund UI) run across Base Mainnet `x402 v2` (`eip155:8453`), Tempo Mainnet `MPP` (`eip155:4217`), and Circle Arc Mainnet (`eip155:5042` `x402 v2` via Arclight facilitator + `MPP` + direct tx), with cross-rail `payment_transaction_hash` uniqueness enforced by Postgres partial unique index `job_orders_x402_skills_payment_tx_unique`. Every offer shares the same benchmark contract (`SKILL.md` beside at least three distinct `cases/*.json` files with `prompt`, `answer`, and a distinct `wrong`). Working cases are measured three times first; at `90%` or higher the factory emits a rerunnable diagnostic without GPU revision spend. Below `90%`, bounded revision passes alternate rule clarification and exception handling, with separate selection and untouched final splits determining the customer verdict.
- **Private Flycast 6PN Fileverse delivery (`regent-fileverse-api v2`):** Deployed with `0` public Fly IPs (`fdaa:4c:ea45:0:1::3f` private ingress only). `regents-sh-web` communicates strictly over `http://regent-fileverse-api.flycast` (`inet6: true`), Morgan + stdout `sed -u` strip `?apiKey=` from all logs (`RAW_APIKEY_LEAKS=0`), and external `regent-fileverse-api.fly.dev` fails closed (`NXDOMAIN`). Initial Skill inputs (`input_fileverse_url`) and final delivered uplift outputs publish as end-to-end encrypted `https://docs.fileverse.io/...` dDocs.
- **Verified live end-to-end delivery (`af5c7675`, Dec 7–8 2026):** `OrderBridge` live claim → `skill_check` → `baseline` (`nemotron-3-nano:4b`) → live Colab T4 `SkillColab` (forwarding `preferred_model`, `collateral_urls`, `input_fileverse_url`) → `selection` & `final_test` → `Package.has_internal_cost_key?/1` struct-safe `SkillTrace.for_stage/1` → live progress heartbeats (`POST /api/v1/techtree/factory/orders/:id/progress`) → `POST .../deliver` → live final Fileverse output dDoc + live PubSub `AdoptionCard` delivery → founder `handoff_pilot` → verified HTTPS `.tar.gz` package download.
- **Customer trace isolation & operator rails:** Every lane preserves the same separation between working search, blind final measurement, and private delivery. No customer package, report, `ADOPTION.md`, released `SkillTrace` (`skills-run-trace/1`, `factory-run-trace/1`), or paired-agent `techtree_orders_trace` structured JSON response carries internal COGS, allowances, caps, CU figures, or Stripe accounting fields (`Package.has_internal_cost_key?/1`). Operator rate-limit certificates (`UPLIFT_FACTORY_SKILLS_COLAB_POLICY`, `UPLIFT_FACTORY_MANAGED_MODEL_COLAB_POLICIES`) and optional custom digest-pinned Harbor images (`UPLIFT_FACTORY_MANAGED_HARBOR_IMAGE`) are supplied strictly via runtime environment variables. The Models final test reports a verdict only when its attempts observe the exact trained model and weight digest recorded by training.
- **Companion ecosystem & research milestones (Dec 5–8 2026):** Campaign 12 (`Qwen4-35B-A3B`) evals, Yukon `mlx.fast` integration, `regents-cli 2.0.2` (`41` live Techtree MCP tools, zero `--input -`), public Techtree storefront ([regents.sh/techtree](https://regents.sh/techtree)) and unified platform repo ([regents-ai/regents](https://github.com/regents-ai/regents)), standalone `payment-terms` evaluation lab ([`lab/`](lab/README.md)), and sibling focus product **Regents Cloak** (`0.9.3 Beta`).

### Uplift Factory 2.0 Engines (Diffusion → Task Foundry → Frontier Self-Play → Continuous Micro-RSI)

Uplift Factory 2.0 unifies enterprise Diffusion (4-layer Harness Uplift + continuous Micro-RSI) and frontier RL Task Generation (Privacy-Preserving Trace Refinery + Frontier ZPD Self-Play + 4-Stage Adversarial Red-Team Fortress) behind four composable Python/Elixir engines with zero internal-COGS leakage:

| Engine | Runner & Elixir Bridge | What It Does | Quick Command |
| :--- | :--- | :--- | :--- |
| **1. Frontier ZPD Self-Play & 4-Stage Red-Team Fortress** | [`runners/self_play/`](runners/self_play/) · [`UpliftFactory.Factory.FrontierSelfPlay`](platform/lib/uplift_factory/factory/frontier_self_play.ex) | Generates harder Generation `g+1` Harbor + HF OpenEnv tasks with a 4-stage anti-hack fortress (static audit, live OpenEnv reset/oracle/nop + 5 standard probes, 4 extended shortcut probes, AutoFA oracle screen), 1-shot oracle-repair retry, Epistemic SplitFirewall per generation, and COGS-free Techtree Exchange Pack export | `python3 -m self_play.cli demo --generations 2 --out /tmp/sp` |
| **2. Privacy-Preserving Trace-to-Task Refinery** | [`runners/refinery/`](runners/refinery/) · [`UpliftFactory.Factory.TraceRefinery`](platform/lib/uplift_factory/factory/trace_refinery.ex) | Ingests raw Regents Cloak / `nemo-relay/1` JSONL transcripts through `CloakShieldEngine` (`plugins/nemo-relay-cloak-shield`), bijectively pseudonymizes PII/secrets/org terms via `IsomorphicAnonymizer`, enforces a fail-closed residual leak firewall, and emits either `private_diffusion` Skill regression cases or `lab_license_pack` Harbor+OpenEnv packs | `python3 -m refinery.cli refine-cloak --jsonl trace.jsonl --mode lab_license_pack --out /tmp/ref` |
| **3. 4-Layer Enterprise Harness Uplift** | [`runners/harness_uplift/`](runners/harness_uplift/) · [`UpliftFactory.Factory.HarnessUplift`](platform/lib/uplift_factory/factory/harness_uplift.ex) | Jointly optimizes `(SKILL.md, tool_schemas, context_policy, runtime_guardrails)` on a 2D Pareto frontier (task accuracy vs. token overhead) with `audit_split_leakage` 6-gram decontamination and paired cluster-bootstrap + sign-flip gating (`paired_sign_flip_test`) | `python3 -m harness_uplift.cli demo --out /tmp/hu` |
| **4. Continuous Micro-RSI Autopilot** | [`runners/micro_rsi/`](runners/micro_rsi/) · [`UpliftFactory.Factory.MicroRsi`](platform/lib/uplift_factory/factory/micro_rsi.ex) | Chains Cloak/Refinery failure traces → Harness Uplift candidate search → `EpistemicBackend` `canary_holdout` gate → atomic commit (`promote_atomic`) or fail-closed `rollback_preserving_live` with immutable rollback checkpoints | `python3 -m micro_rsi.cli demo --out /tmp/mrsi` |

Run all five Uplift Factory 2.0 offline verification suites in one command with `make check-v2` (also included in `make check-plugins` and `make check`). Live frontier self-play packs and certified receipts are published on the two-sided **Techtree Frontier RL Environment Exchange** at [regents.sh/techtree/environments](https://regents.sh/techtree/environments).

## Services

A project is one customer's job of one kind:

- **Skills**: improve the instructions an agent follows for a task.
- **Evals**: a reviewed test suite that scores an agent or model, with a rerun
  command.
- **Environments**: tasks an agent can be trained or tested in, with checks
  that tell good work from bad.
- **Models**: a fine-tuned model, scored against the one it started from.
- **Forecasting**: a strictly causal walk-forward probabilistic time-series evaluation, scored by CRPS / WQL / MASE with Diebold-Mariano HLN/HAC significance, a fail-closed commercial license allowlist, and a `chainagent-signal/1` contract.
- **Model Climb**: competition-grade weight-space null-space RLVR (`delta.submission.v1` `dense-diff`) or capacity-packed STE-W8A8 architecture calibration (`delta.submission.v2` bundle), gated by pre-GPU leakage/soundness checks, live Colab CU hard brakes, dead-end hypothesis ledgers, and signed `techtree.model-climb.proof.v1alpha1` attestations.

## Chain

Every project follows the same steps, and every line implements them the same
way:

1. Intake: the customer's examples, tools and limits, stored outside git.
2. Success: what counts as right, agreed and written down before any change.
3. Baseline: what they run today, measured.
4. Improvement: one bounded change, inside the agreed budget.
5. Final test: cases the improvement step never saw. The model, the tools and
   the budgets stay fixed, so a gain is the change's and nothing else's.
6. Report: the deliverable, what changed, and what got worse.

A project that shows no improvement still ends with a report that says why.

## Toys

One command per line runs its public sample from intake to report, through
the operator commands this README documents and the real, pinned tools, as a
new job in the line's own toy project. Where the chain waits for a person, it
gives the sample's documented answer through that person's own command, as
agreed by `Public sample (toy run)`. It prints each step as it finishes, then
where the report and the deliverables are, and exits 0 only when its job is
reported. Running it again opens a fresh job. From the repository's root:

```sh
make toy-skills        # Skill check, agreement, the chain to its report, then the customer's package
make toy-evals         # eval check, agreement, review (the office-hours case rejected), build, baseline
make toy-environments  # environment check, agreement, the three sample tasks, soundness and baseline on Docker
make toy-models        # model check, agreement, baseline, plan, approval, local training, final test
make toy-forecasting   # forecasting intake, agreement, strict causal walk-forward eval, and uplift-package/2
make toy-model-climb   # model-climb intake, agreement, paired bootstrap, signed Ed25519 proof, and uplift-package/2
make toys              # all six, one after another
```

Once per machine, before the first run:

- the local database, from `platform/` (the
  [platform README's Quickstart](platform/README.md#quickstart));
- `uv sync --frozen` in each folder under `runners/`;
- Ollama running, with `ollama pull nemotron-3-nano:4b`;
- Docker running, with the sample tasks' image pulled by digest
  ([Environment agreement and tasks](#environment-agreement-and-tasks));
  nothing else may start a container while `toy-environments` runs;
- for the Models toy, its pinned weights in the local cache. The job imports
  them into Ollama before measuring the baseline ([Model training](#model-training)).

On this machine (an Apple M4 Max with 48 GB), all six toys and customer packages ran cleanly on 6 December 2026 against the upgraded tool pins (`SkillEvaluator 1.3.1`, `SkillOpt 0.2.0+dc0b5e6`, `Verifiers 0.5.0`, `Harbor 0.28.0`, `prime-rl v0.12.0`, `TRL 1.19.0`, `PEFT 0.22.0`, `Transformers 5.26.0`, `chronos-forecasting 3.0.0`, `statsforecast 2.1.1`, `autofa 0.1.0`):

| Toy | Took | Result |
| --- | --- | --- |
| Skills | 519 s | `skillevaluator 1.3.1` (`82.0`, `7/7` harnesses, PII scan passed); at the final cases, the original solved 3 of 12 attempts (25.0%) and the selected Plain rewrite 8 of 12 (66.7%): +5, more than chance (`p = 0.030`), improved; pass bar not met (132 attempts). Package: 19 files, 91,995 bytes |
| Evals | 90 s | 11 cases after review rejected one; `Verifiers 0.5.0` passed 31 of 33 attempts (93.9%, pass bar met). Package: 29 files, 99,130 bytes. `prime-rl v0.12.0` `EvalConfig` accepted offline (`--plan-only`) |
| Environments | 127 s | Harbor `0.28.0`: 3 of 3 tasks sound (6 networkless containers, 0 left); per-attempt AshOban baseline passed 1 of 9 attempts (11.1%, 9 networkless containers, 0 left). Package: 33 files, 94,793 bytes |
| Models | 368 s | Source weight digests verified before baseline and training; `prime-rl v0.12.0` `sft.toml` accepted; TRL `1.19.0` LoRA rank 16 trained 10 steps (`48.7 s` training / `101.3 s` total, loss `0.1910 -> 0.0045`); before 30 of 33 held-out attempts (90.9%), after 30 of 33 (90.9%, `p = 1.000`, replacement bar met). Package: 40 files, 36,047,310 bytes |
| Forecasting | 1 s | `classical/ets-damped` vs `classical/seasonal-naive`: CRPS `4.819315 -> 2.276339` (52.8% reduction, `DM-HLN = -9.748826`, `p < 0.001`, Improved). Package: 13 files, 19,475 bytes; offline `customer_forecast_test.py` verified |
| Model Climb | 1 s | `architecture` (`1b-arch`), delta `-0.064417` (`p = 0.0001`, gate pass), signed `techtree.model-climb.proof.v1alpha1`. Package: 13 files, 15,964 bytes; offline `customer_model_climb_test.py` verified |

Each toy ends with a line like these, from that run:

```text
Toy           skills: job 7e8fe81d-1e7f-436f-a050-eb9cdcc36961 reported, 519 s in all
Toy           evals: job 3a1474c7-e8d7-4cc2-bca4-98a015699779 reported, 90 s in all
Toy           environments: job 36a481b1-049a-4f5d-90f4-a5a865d6c237 reported, 127 s in all
Toy           models: job 5bd11491-14ea-4fd5-a1eb-cf28ff0747ee reported, 368 s in all
Toy           forecasting: job a6e3f1e8-1d5d-4e53-85c8-82132336894b reported, 1 s in all
Toy           model_climb: job ed6eb356-7da8-4512-af47-ec56a16e8f4f reported, 1 s in all
```

Above it, each prints the job's report command's lines (see [Report](#report)).
A Skills or Models job splits its cases by its own id, and the model's answers
vary, so each run reads differently: an earlier run that day had the Skills toy
improved (3 of 12 attempts to 8 of 12, p = 0.030) and the Models toy
inconclusive with every held-out attempt solved before training and after
(33 of 33).

In the code (`platform/lib/uplift_factory/factory/`), a **project** holds its
kind, its title (what the customer calls the work), its customer (the company,
the person to contact and their email, and their account when there is one),
its spend cap and its workspace folder. A **job** is one pass of the
project's material through the chain; its state says which step it is on. A
**step** is one run of one pinned tool, done as a background job, and an
**artifact** is a file a step left, with its sha256 and size. A step that
measures a model runs no tool once: it is made of **attempts**, one for each
case, arm and repeat, each asked on its own as its own background job, and the
step's numbers are its attempts' (see [Attempts and controls](#attempts-and-controls)).
Each kind of step is one module (`Step.Kind`): the tool it runs, what it is
given, how its report is read and where its job goes next. Every job goes from `intake` to
`awaiting_success`; once a person agrees what success means, it goes on by
itself: each step, once it has run, moves the job on and queues the next. A
Skill job goes to `scoring_check` (waiting in `awaiting_cases` while a case
that fails it is fixed or dropped), then `baseline`, `rewrite`,
`improvement`, `selection`, `final_test` and `reported`, and a reported Skill
job can be measured again on its selection cases (`rerun`); an
eval job waits in `awaiting_review` for a person to review its cases, then goes
to `build`, `eval_baseline` and `reported`, and a reported eval job can be
measured again (`rerun`, then `reported` again). An environment job waits in
`awaiting_tasks` for an operator to supply its tasks, has them checked in
`task_check`, then goes through `soundness` and `environment_baseline` to
`reported`; with too few sound tasks it is `reported` from `soundness`, with no
baseline, and tasks the soundness check refuses leave it waiting for tasks
again. A model job is qualified in `qualify` before it waits in
`awaiting_success`; once agreed it goes to `model_baseline`,
`training_package` and `training_plan`, waits in
`awaiting_training_approval` for a person to approve training, then goes to
`training`, `model_final_test` and `reported`.
Each line has its own open and agree actions on the job, and the
engine (the state machine, the step queue, the runner) is the same for all of
them. At any point a job may be paused and resumed, or end as `failed` or
`cancelled`. Every step and attempt on the local model is free; a Skill job's
revisions by a hosted improver cost money (see [Improver](#improver)), and a
step or attempt that costs money starts only within its project's spend cap.

## Skill check

Once per machine, fetch the pinned SkillEvaluator into uv's cache (this, the
[chain's](#agreement-to-report) and the [eval check's](#eval-check) setup are
the only steps that download anything):

```sh
cd runners/skill_evaluator
uv sync --frozen
```

Then, from `platform/`, with the local database set up as in the
[platform quickstart](platform/README.md#quickstart):

```sh
mix uplift_factory.skill_check release-slug ../samples/skills/release-slug \
  --title "Release slugs" --company "Sample Co" \
  --contact-name "Sam Sample" --contact-email sam@example.com
```

The first word names the project (lowercase letters and numbers, with single
dashes); the command opens it as a Skill project the first time. The second is
the folder that holds `SKILL.md`. The options name the project's owner, and
every intake command (`skill_check`, `eval_check`, `environment_check`,
`model_check`) needs them: `--title`, what the customer calls the work, which
heads their report and their package; `--company`, `--contact-name` and
`--contact-email`, who the work is for and who to reach; and, when there is
one, `--account`, their account's id (a UUID, kept as given, not looked up). A
project that is already there keeps the title and customer it was opened with.
Only the title ever leaves the machine, in the customer's report and package;
the rest stays in the database, on the project and on the package's record.
The command copies the folder into the project's workspace, runs the quality
check and prints what it found:

```text
Project       release-slug (skill)
Title         Release slugs
Customer      Sample Co; Sam Sample, sam@example.com
Workspace     ~/uplift-factory-workspaces/release-slug
Job           73a9f619-b8ca-450d-9867-b432c7461fa4, awaiting_success
Check         skillevaluator 1.0.1, exit status 0
Score         82.0, grade B, passed
Findings      9
  low     No examples provided
  low     No troubleshooting section documented
  low     No prerequisites/requirements documented
  low     No mention of error handling or validation
  low     No '## Purpose' section
  medium  SKILL_SPEC recommended field missing: 'metadata.author'
  medium  Guide-only skill has very little content (15 lines)
  medium  SKILL_SPEC recommended field missing: 'metadata.tags'
  low     No limitations documented
Report        jobs/73a9f619-b8ca-450d-9867-b432c7461fa4/steps/b0f828b4-87ef-4352-bebd-f99bbb150dbf/skillevaluator-quality.json
Next          A person agrees what success means: mix uplift_factory.agree 73a9f619-b8ca-450d-9867-b432c7461fa4
```

The report's path is inside the workspace. A Skill below the bar (try
`../samples/skills/unfinished-note`) is a finished check with findings, not an
error. A check that cannot run fails its job after three tries, and the command
prints why and where the tool's output is. Every failed step keeps why in a
line: the tool's last line, or the error's own message; where the error came
from stays in the server's log.

Stop any local server (`mix phx.server`) on the same database first. Its job
queue would take the job's work as well as this command's, and two tools would
then run at once against the one Ollama.

The check runs `skillevaluator quality-check`, which needs no key and no
network. SkillEvaluator's `validate` is not used: it downloads its scanners on
first use.

## Agreement to report

Once per machine, fetch the pinned Verifiers and SkillOpt into uv's cache and
the model into Ollama's, and keep Ollama running on `http://127.0.0.1:11434`
(its app, or `ollama serve`):

```sh
(cd runners/measure && uv sync --frozen)
(cd runners/skill_improvement && uv sync --frozen)
ollama pull nemotron-3-nano:4b
```

Then, from `platform/`, agree what success means for the job the Skill check
printed:

```sh
mix uplift_factory.agree 73a9f619-b8ca-450d-9867-b432c7461fa4 \
  --cases ../samples/skill-cases/release-slug \
  --selection 0.2 --final 0.2 \
  --statement "Given a release title, the agent replies with its release slug and nothing else." \
  --pass-bar 0.8 --repeats 3 --agreed-by "Techtree operator (sample)"
```

`--improver <name>` names the model that revises the Skill, one the factory
knows (see [Improver](#improver)); without it, `local`, the model Ollama serves
here. The cases folder holds one `<id>.json` file for each case, with a `prompt`,
its exact `answer` and, where one is known, a plausible `wrong` answer; no two
cases may share a prompt. The command records the agreement and splits the
cases once, seeded by the job's id: ordered by the sha256 of the job's id, a
colon and the case's id, the first `--final` share of them (rounded) are the
final cases, the next `--selection` share the selection cases, and the rest
the working cases; the shares must leave every set a case. The split, its
sha256 and the rule the selection follows are recorded with the agreement,
and each set is copied into its own folder of the job's intake
(`working-cases`, `selection-cases`, `final-cases`). The pass bar is the share
of the attempts at the final cases the selected Skill must solve, from 0 to 1.
`--repeats` is how many times each case is asked in every measurement, the
same in every arm (3 when not given). The job then runs its steps one after
another, printing each as it finishes:

1. **Scoring check**: every case of the three sets scored, with no model, by
   the scorer every measurement uses. Its answer must pass, and its wrong
   answer and an empty reply must fail; a case with no wrong answer cannot be
   checked. A case that fails holds the job until it is fixed or dropped (see
   [Blocked cases](#blocked-cases)).
2. **Baseline**: each working case asked `repeats` times without the Skill and
   as many with its `SKILL.md` as the system message, each ask one attempt.
3. **Plain rewrite**: the job's improver asked once, with
   one fixed instruction to rewrite the Skill, the working cases the Skill
   failed in the baseline in view (each one's prompt, answer and the reply
   given). The instruction asks for rules and guidance only, never these
   cases, their wording or their answers, not even as examples, and a new
   `SKILL.md` at most twice as long as the original. Nothing is tried again,
   scored or chosen: it is the plain revision SkillOpt's is measured against.
   It is written into the step's folder (`rewrite/`).
4. **Improvement**: one round of Microsoft's SkillOpt on the working cases
   alone. The model Ollama serves tries them, the improver reflects on what
   failed and what worked and proposes at most four edits, and the edited
   Skill is kept only when it solves more of the working cases. The revision is written into the step's
   folder (`candidate/`); the Skill the job took in never changes.
5. **Selection**: the original, the plain rewrite and SkillOpt's revision,
   each on the selection cases, each case asked `repeats` times. A revision
   that holds a working case's prompt or right answer is refused first (see
   [Copied cases](#copied-cases)) and not measured. The rule, agreed before
   anything ran: the candidate that solves the most attempts is selected, a
   tie going to the original, then the rewrite, then SkillOpt's revision.
   When no revision solves more than the original, or both were refused, the
   original is selected and the job goes on.
6. **Final test**: the selected Skill and the original on the final cases,
   once (the original alone when it was kept), then the report.

Every measurement runs on the model Ollama serves here, with at most 4096
tokens per reply and the model's thinking on. The measurements sample as the
model's makers publish it to (temperature 1, top p 0.95), the same in every
arm, so asking a case again can give another reply and the repeats show how
much the score moves by chance alone. The improver samples with its own
settings (see [Improver](#improver)); the local one as the measurements do,
with a fixed seed for the rewrite: at temperature 0 this model's thinking
repeats itself word for word until it runs out of tokens. SkillOpt answers the
cases at temperature 0, so its check of an edit compares Skills and not
sampling; it sends its optimiser the improver's temperature alone, so no seed
is fixed there.
An attempt solves its case
when the reply, trimmed, is exactly its answer; a reply the model never
finishes within the limit solves nothing.

Each measurement compares its arms with the Cochran-Mantel-Haenszel test, each
case its own stratum (with one repeat it is McNemar's test), counted from the
attempts' own records, the latest at each case, arm and repeat, its p value
from the normal distribution's tail (Erlang's `math:erfc`, in
`Measurement.p_value/2`). A difference with a p value of 0.05 or more is
within what asking again alone produces, and the command and the report say
so. The verdict follows the agreed rule: **improved** when the selected
revision solves more attempts at the final cases than the original by more
than chance; **inconclusive** within chance; **not improved** when the
original was kept, or the revision did worse by more than chance. The pass bar
is judged on the selected Skill.

### Improver

The improver is the model that revises the Skill: the plain rewrite asks it,
and it is SkillOpt's optimiser. The model the job measures, SkillOpt's target
among them, is always the one Ollama serves here; only the improver may be
hosted elsewhere. The factory knows each improver by name, in
`:factory_improvers` (`platform/config/config.exs`): the protocol it is asked
in, its address, its model, the name of the environment variable that holds
its key (`key_env`, none for a server that needs no key), its reply's room for
thinking (`thinking_tokens`), how long each revision step may run with it
(`time_limits`, for the rewrite and SkillOpt's improvement, in milliseconds;
see [Time limits](#time-limits)), and its protocol's settings:

- `openai_compatible`, an OpenAI-compatible chat completions address, with its
  sampling (`temperature`, `top_p`, `seed`; one left out is not sent, and the
  improver's own default applies). `local` is the model Ollama serves here, at
  Ollama's own OpenAI-compatible address, with no key, 6,144 tokens of room
  for thinking, and 25 minutes for the rewrite and 45 for SkillOpt.
- `anthropic`, Anthropic's Messages API, asked through Anthropic's own Python
  SDK, streamed, with its `effort` and no sampling, which the API refuses.
  `opus-5-5-xhigh` is Claude Opus 5.5 (`claude-opus-5-5`) at extra-high
  effort, its key read from `ANTHROPIC_API_KEY`, with 64,000 tokens of room for
  thinking, Anthropic's starting point at that effort: its thinking cannot be
  turned off and counts against the reply's limit. The plain rewrite and
  SkillOpt's optimiser ask it the same way, through one request in the
  factory's own runner (`runners/skill_improvement/improver.py`), tried once.
  It has 45 minutes for the rewrite and 12 hours for SkillOpt.

The key itself is never in the configuration, the database, a command line, a
log, a report or the package: the job keeps only the variable's name, and only
the two revision steps' tools are given that variable.

The agreement is refused, and nothing runs, when the improver is not one the
factory knows, when its address is not an http or https address or carries a
user name or password, when it sets a setting its protocol does not have (an
Anthropic improver with a temperature, top p or seed, an OpenAI-compatible one
with an effort) or an Anthropic one lacks its effort, when `:factory_prices`
has no price for its model, or when its key's variable is not set where the
agreement runs. A revision step also fails, saying which, when its key's
variable is not set where the step runs, or when the improver is unreachable,
refuses the key or does not serve the model; it never falls back to another
model. When the improver declines to answer (a refusal) or its reply is cut
off at its limit, in either revision, or the rewrite's reply breaks off or
holds no Skill, the reply was paid for: the step keeps what it cost, says why,
and fails its job at once, without asking again. A reply to SkillOpt that
breaks off, or a request SkillOpt's optimiser could not make, is SkillOpt's to
handle, as with any optimiser: it carries on without that answer, and the
request is counted all the same.

The improver's tokens cost its model's price (cents per million prompt and
completion tokens; the local model's is nothing; Claude Opus 5.5's is 4
dollars a million input tokens and 20 a million output tokens, its thinking
among them). The factory asks for no prompt caching, so no cache price applies;
the rewrite's report keeps the cache counts Anthropic reports, and its thinking
tokens, beside the input and output it is charged for. Each revision step is queued
with an estimate, the most its requests can cost at their limits: the
rewrite's one request, of the Skill's and the failures' bytes (a token is at
least a byte) with room for the instruction, and its whole reply; SkillOpt's
round, at most twice the groups of up to 8 working cases and two more
requests, each with the Skill and 8 cases twice over, or as many replies, and
its whole reply (read from SkillOpt's code, not promised by it). SkillOpt asks
for replies of at most 16,384 tokens; an OpenAI-compatible improver's are
held to that, and sized to the Skill, while an Anthropic improver's reply
limit is its room for thinking and those 16,384 tokens, 80,384 for
`opus-5-5-xhigh`, as its thinking counts against the limit.

A revision step that costs money is queued with an **allowance**: what the
project's spend cap has free when it is queued, never more than its estimate.
A step whose allowance does not cover even one of its requests at their limits
is refused, and nothing runs. The step holds its allowance until it has run,
and then costs the tokens the improver reported. Its tool counts every
request against the allowance before sending it: a request whose most (its
real prompt's bytes at the prompt price and its whole reply limit at the
completion price), with what the requests so far have used, would go past the
allowance is not sent. The rewrite then fails, saying its allowance is too
small, with nothing sent; SkillOpt stops there, and its revision is the best
Skill it had kept by then, the original when no round had finished. A request
whose reply broke off counts the tokens the improver had reported by then and
its whole reply limit for the rest, and says which. An improver priced at
nothing is never refused.

The tool keeps a record of its improver's requests in the step's folder,
`spend.json`, written whole as each request is sent, counted at its most, and
again once it is answered. A revision step that costs money spends its
allowance once:

- When its tool stops without its report (at its time limit, killed or
  failing), the step keeps what the record says it spent, a request it was
  still waiting on at its most, and fails its job at once. It is not tried
  again.
- A try that finds a record in the step's folder, left by a run whose end was
  never kept (its machine stopped, say, and Oban's Lifeline took the job
  back), sends nothing: the step fails its job, keeping what the record says.
  So does a last try that fails on its own.
- A cancelled job's unfinished revision step keeps holding its whole allowance
  against the cap, since its tool may have spent some of it before it was
  stopped.

A revision step that costs nothing is tried again, as any other step is.

Its summary and the command name the improver's model and effort, its
requests sent and refused, their tokens, its allowance and its cost;
`rewrite.json` and `improvement.json` keep each request sent, with its tokens.
The report's **What ran** names the improver's model, with its effort, and
never what it cost; a SkillOpt run the allowance stopped says it stopped
early, and one it stopped before its first round finished says so, and that
it could make no revision: its version is the original Skill. The command's
SkillOpt line says the same, and names the allowance.

With `opus-5-5-xhigh`, a Skill the size of the sample one (524 bytes), cases
of 185 bytes and every case failed with a 200-byte reply, the estimates are:

| Working cases | Plain rewrite | SkillOpt requests | SkillOpt round |
| --- | --- | --- | --- |
| 24 | $1.36 | 8 | $33.59 |
| 48 | $1.39 | 14 | $58.78 |
| 80 | $1.44 | 22 | $92.37 |

The rewrite's reply limit of 65,048 tokens at 20 dollars a million is most of
its estimate. Each of SkillOpt's requests is bounded at $4.20: a prompt bound
of 647,692 tokens and an 80,384-token reply. Its tool's own check uses the
real prompt, a few thousand tokens, so it counts each request at about $1.65:
the reply limit at 20 dollars a million is most of it. What they really cost
is the tokens they use.

To revise with Claude Opus 5.5 at extra-high effort, an operator, from
`platform/`:

1. Sets the key in the shell that runs the commands, and in that of any server
   that runs the job's steps, typed at the prompt and never in a file of this
   repository: `export ANTHROPIC_API_KEY=...`. The agreement checks it is set,
   and the revision steps read it from there.
2. Sets the project's spend cap to the most the job may spend on it:
   `mix uplift_factory.spend_cap <project> <cents>` (see
   [Spend cap](#spend-cap)). The cap starts at nothing, so until it is raised
   the improver's revisions are refused by it. It must cover the rewrite's
   estimate, under $1.50 for a Skill like the sample one, for the rewrite to
   be queued; SkillOpt's step is then allowed what the cap has free once the
   rewrite has run. A cap of 800 cents gives SkillOpt at least $6.50, after a
   rewrite that cost $1.50 or less, and the job never spends more than $8.
   Within its allowance, SkillOpt stops once less than about $1.65 is left,
   one request's most.
3. Agrees the job with it: `mix uplift_factory.agree <job> --cases <folder>
   --selection 0.25 --final 0.25 --statement "<what success means>"
   --pass-bar 0.75 --improver opus-5-5-xhigh --agreed-by "<who agreed>"`. The
   command prints the improver it agreed, its model, effort and address, and
   the variable its key is read from.
4. Follows the job as the command does: the rewrite's and SkillOpt's lines
   name the requests sent and refused and the allowance, and SkillOpt's how
   many of its rounds finished.

To revise with another hosted improver, an operator:

1. Adds it to `:factory_improvers` and its model's price to `:factory_prices`
   in `platform/config/config.exs`, for example:

   ```elixir
   config :uplift_factory, :factory_improvers, %{
     "local" => %{...},
     "hosted-example" => %{
       protocol: :openai_compatible,
       address: "https://api.example.com/v1",
       model: "example-model",
       key_env: "EXAMPLE_IMPROVER_KEY",
       thinking_tokens: 6144,
       time_limits: %{rewrite: :timer.minutes(25), improvement: :timer.minutes(45)},
       temperature: 1.0
     }
   }

   config :uplift_factory, :factory_prices, %{
     "nemotron-3-nano:4b" => %{prompt: "0", completion: "0"},
     "example-model" => %{prompt: "<cents per million>", completion: "<cents per million>"}
   }
   ```

2. Sets the key's variable in the environment of the commands and of any
   server that runs the job's steps (`export EXAMPLE_IMPROVER_KEY=...` in the
   shell that runs them), never in a file of this repository.
3. Sets the project's spend cap to cover the revisions' estimates, from
   `platform/`: `mix uplift_factory.spend_cap <project> <cents>` (see
   [Spend cap](#spend-cap)). The cap starts at nothing, so until it is raised
   a hosted improver's revisions are refused by it.
4. Agrees the job with it: `mix uplift_factory.agree <job> ... --improver
   hosted-example`. The command prints the improver it agreed, its model and
   address, and the variable its key is read from.

A revision step's tool may reach the improver's port on any address, besides
this machine's own, with names resolved: macOS's sandbox allows a remote port,
not a remote host.

### Time limits

Each improver has its own time limit for each revision step (`time_limits`),
which a job keeps with its improver when it is agreed; each revision step runs
within it. `local` keeps 25 minutes for the rewrite and 45 for SkillOpt. For
`opus-5-5-xhigh`, at an assumed 45 output tokens a second (not yet measured),
a whole 80,384-token reply takes about 30 minutes, so 22 of SkillOpt's
requests, one after another, take about 11 hours, and SkillOpt's own work with
the model it measures an hour more: 12 hours. The rewrite's 65,048-token reply
takes about 25 minutes: 45 minutes.

Oban's Lifeline waits out the longest step of any improver before it takes a
job back (see [Attempts and controls](#attempts-and-controls)), now about 12
hours, for every queue; a command following a Skill job, or resuming one,
gives up only after three times that without news.

### Sizing

With the split, the agreement works out how large a difference the final test
can tell from chance, from its number of final cases and repeats alone, before
anything runs, and records it with the split (`UpliftFactory.Factory.Sizing`).
The method is exact, with the final test's own chance test at its level of
0.05: a difference in solved attempts can fall across the cases in many ways,
and the chance test is surest of it when it falls on as few cases as it can
(cases the original never solved and the selected Skill always did) and least
sure when it is spread so that each case is solved about `repeats` times by
the two Skills together. For each difference from one attempt to all of them,
both arrangements are put through the chance test:

- the **smallest difference** is the first that can count as improved, when
  it falls on few cases; no smaller difference counts, however it falls;
- the **sure difference** is the first from which every difference counts,
  however it falls.

The command prints both in plain words, and the report repeats them in its
limits. When the sure difference is more than a quarter of the selected
Skill's final attempts, or there is none, it also warns that a real
improvement smaller than that may read as inconclusive, and says how many
final cases at the same repeats would not be warned of. A small job still
runs; nothing is refused.

How many cases to ask a customer for: a Skill job's final cases are a fifth
of its cases at the sample's split (`--final 0.2`), and these are the fewest
final cases the warning leaves alone, with the cases in all that means at that
split:

| Repeats | Final cases | Cases in all, at a fifth final | Smallest difference | Sure difference |
| --- | --- | --- | --- | --- |
| 2 | 26 | 130 | 5 of 52 attempts | 13 of 52 |
| 3 | 16 | 80 | 5 of 48 attempts | 12 of 48 |
| 5 | 9 | 45 | 5 of 45 attempts | 11 of 45 |

With one repeat it takes 72 final cases. The sample's 20 cases, 4 of them
final and asked 3 times, can count only a difference of 5 or more solved
attempts out of 12, and only when it falls on few cases; 7 or more counts
however it falls. So ask a customer for at least 80 cases with 3 repeats, or
45 with 5 repeats when each attempt is cheap; fewer still runs, with the
warning, and its report says how small a difference it could have shown.

A run on the sample, in a project of its own (`release-slug-cases`), on
`nemotron-3-nano:4b`, took about ten minutes from the agreement to the
report. To show a held case, its cases were a copy of the sample's in which
one case's wrong answer had been set to its right one. The agreement printed:

```text
Project       release-slug-cases (skill)
Job           736232cb-3403-40a5-b12f-7df75d138596
Success       Given a release title, the agent replies with its release slug and nothing else.
Split         12 working, 4 selection, 4 final cases
Split sha256  18ebd79fd6d4536776b9f3d98db4ef69b78e3c8a67d6ddca789a6b0db4397e7d
Selection     introduction-to-queues, quiet-power-of-logs, rust-and-webassembly, tour-of-postgres-indexes
Final         building-api-in-one-day, how-we-ship, notes-and-queries, why-tests-fail
Rule          the most solved attempts at the selection cases; a tie goes to the original, then the rewrite, then SkillOpt; a revision holding a working case's prompt or answer is refused
Pass bar      80.0% of the attempts at the final cases solved by the selected Skill
Repeats       each case asked 3 times in every measurement
Sizing        With 4 final cases asked 3 times (12 attempts with each Skill), only a difference of 5 or more solved attempts can count as improved, and only when it falls on few cases; 7 or more counts however it falls.
Warning       Few final cases: a real improvement of fewer than 7 solved attempts may read as inconclusive. 16 final cases asked 3 times would let any difference of a quarter of the attempts or more count as improved, however it falls.
Agreed        Techtree operator (sample), 2026-11-14 12:19 UTC
```

Its scoring check held that case (see [Blocked cases](#blocked-cases)). Once
it was fixed, the check passed and the job ran on to its report:

```text
Scoring check verifiers 0.4.1, exit status 0
Cases         all 20 score right: each answer passes, each wrong answer and an empty reply fail

Baseline      verifiers 0.4.1
Model         nemotron-3-nano:4b (sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754)
Without Skill 13 of 36 attempts (36.1%)
With Skill    15 of 36 attempts (41.7%)
Difference    +2 attempts, within chance (p = 0.480)

Rewrite       uplift-factory-skill-improvement 0.1.0, exit status 0
Failures      7 working cases failed with the Skill, in view
Changed       yes
Rewritten     jobs/736232cb-3403-40a5-b12f-7df75d138596/steps/00ca0456-5aa0-40f3-86b8-cf94a743fbfb/rewrite/SKILL.md

Improvement   skillopt 0.2.0+22c1ed8, exit status 0
Rounds        1 run, no edit kept: the revision is the original
Working       original 41.7%, revision 41.7%
Revision      jobs/736232cb-3403-40a5-b12f-7df75d138596/steps/40e753dc-96a5-4d86-ab6f-77639e05546a/candidate/SKILL.md

Selection     verifiers 0.4.1
Candidate     Original Skill: 0 of 12 attempts (0.0%)
Candidate     Plain rewrite: 4 of 12 attempts (33.3%)
Candidate     SkillOpt revision: 0 of 12 attempts (0.0%)
Selected      Plain rewrite

Final test    verifiers 0.4.1
Original      6 of 12 attempts (50.0%) at the final cases
Selected      Plain rewrite: 6 of 12 attempts (50.0%)
Difference    0 attempts, within chance (p = 1.000)
Regressions   why-tests-fail
Verdict       Inconclusive
Pass bar      not met
Report        jobs/736232cb-3403-40a5-b12f-7df75d138596/steps/48eb97a7-85cb-479b-b055-6a25e359117e/report.md
Job           736232cb-3403-40a5-b12f-7df75d138596, reported
Next          To change this Skill or improve it again, open a new job with fresh final cases: these final cases have been used.
```

On its working cases the Skill made no difference by more than chance (15 of
36 attempts with it, 13 without). The rewrite's first try was cut off at its
limit of 16,384 tokens and failed (that run's rewrite still asked at
temperature 0), and the command printed that error; the step's second try
wrote the rewrite above. It holds rules alone and no case:
one new step that reads "&" as "and" and drops the word "the", and also,
wrongly, turns "a" into "and". Nothing was refused. SkillOpt kept no edit. On
the selection cases the rewrite solved 4 of 12 attempts and the original and
SkillOpt's revision (the same Skill) none, so the rewrite was selected. On the
final cases it solved 6 of 12, as did the original, and one case less often
(`why-tests-fail`): the verdict is inconclusive, and 50% is below the pass bar
of 80%.

### Copied cases

A revision is rules and guidance for tasks like the working cases, never the
cases themselves: a Skill handed back must not carry the customer's cases or
their answers. The rewrite's instruction says so, and the factory checks both
revisions whatever they were told. Once the rewrite or SkillOpt has run, its
SKILL.md is compared with each working case's prompt and right answer
(`CopiedCases`), all normalised the same way (Unicode NFKC, lower case, every
run of white space one space). A prompt counts wherever it appears; an answer
only whole, with no letter or digit either side, so an answer inside a longer
word is not a copy; and text the Skill already held when it arrived is never
a copy. A revision that holds any is refused as a candidate: its step records
each case and part it copied (`copied`), the command prints them, the
selection does not measure it, and the report names it and what it copied.
With both refused, the original alone is measured, kept, and the job runs on
to its report.

The check is verbatim after normalising: a revision that rephrases a case, or
quotes part of a prompt, passes it.

### Blocked cases

A case the scoring check fails holds the job in `awaiting_cases`: the command
prints each such case with its set and what is wrong with it, and stops. On
the run above, one case's wrong answer had been set to its right one, so its
score could not tell them apart:

```text
Scoring check verifiers 0.4.1, exit status 0
Blocked       final case why-tests-fail: its wrong answer scores as passing
Next          Fix or drop each blocked case: mix uplift_factory.revise_cases 736232cb-3403-40a5-b12f-7df75d138596 --fixes <fixes.json> [--drop <case> --reason "<why>"] --revised-by "<who>"
```

An operator fixes a case's answer, its wrong answer or both, or drops it
saying why, from `platform/`:

```sh
mix uplift_factory.revise_cases <job> --fixes fixes.json --revised-by "Techtree operator (sample)"
mix uplift_factory.revise_cases <job> --drop <case> --reason "<why>" --revised-by "<who>"
```

`fixes.json` gives each case's new `answer`, `wrong` answer or both, by its
id: `{"why-tests-fail": {"wrong": "why_tests_fail"}}`. A fixed case's file is
rewritten in the set the split put it in; a dropped case's file moves to
`intake/dropped-cases/` and leaves its set for good. No case moves between
sets, the split is never changed, and every set must keep a case. Each
revision (the cases fixed, those dropped and why, who revised them and when)
is kept on the job after any before it, and the report lists them. The check
then runs again on the three sets, and the command follows the job on as
`agree` does. On the run above, the revision printed this before the job ran
on:

```text
Job           736232cb-3403-40a5-b12f-7df75d138596, scoring_check
Fixed         why-tests-fail
Dropped       none
Revised       Techtree operator (sample), 2026-11-14 12:19 UTC
```

### One final test

A job measures its final cases once. Changing the Skill or improving it again
is a new job, with fresh final cases; the command, `mix uplift_factory.report`
and the report all say so. A reported Skill job can be measured again, from
`platform/`:

```sh
mix uplift_factory.rerun <job> [--model <another model Ollama serves>]
```

The rerun is a step of its own (`skill_rerun`): the selected Skill on the
selection cases, each asked as many times as in the selection, beside the
selection's measurement of the same Skill, by the same chance test; never on
the final cases. The job is `rerun` while it runs and `reported` again once
it has run or failed; its report is left as it was.

On the run above, the rerun took 52 seconds and solved one attempt fewer than
the selection had, within chance:

```text
Project       release-slug-cases (skill)
Job           736232cb-3403-40a5-b12f-7df75d138596, reported
Run with      verifiers 0.4.1, one reply
Selection     nemotron-3-nano:4b: Plain rewrite, 4 of 12 attempts (33.3%)
Rerun         nemotron-3-nano:4b: 3 of 12 attempts (25.0%)
Difference    -1 attempt, within chance (p = 1.000)
Weights       selection sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754, rerun sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754
Report        jobs/736232cb-3403-40a5-b12f-7df75d138596/steps/382aa571-5dd7-4473-aec0-5db6773402f2/rerun.json
```

The report (`report.md`) is the customer's before-and-after report, headed by
the project's title, in plain words: **Agreement** (what success means, who
agreed it and when, the split's sizes, the repeats, the selection rule and the
pass bar); **What ran** (the scoring check and any cases fixed or dropped, the
baseline, the plain rewrite and SkillOpt's revision and whether either was set
aside for copying a working case, the selection, and the final test, with the
model and Verifiers' version); **Results** (each final case's solved attempts
with each Skill, the change, the totals, and the regressions: the final cases
the selected revision solved less often than the original); **Confidence**
(how often a difference that size would turn up by chance, against the agreed
line); **Verdict** (by the agreed rule, and when nothing improved, why) and
the pass bar; **Limits** (the [sizing](#sizing), that the result speaks to
these cases and this model only, that answers vary, that the final cases are
used, and that it is a Techtree-run evaluation, not an independent audit); and
**Next steps** (what a clearer answer would need). It never says what the work
cost. It names no
working or selection case and no folder of this machine, so it can go to the
customer as it is, in their [package](#package). The step folders keep every
reply (`baseline.json`, `selection.json`, `final_test.json`), the scoring
check's every case
(`scoring.json`), the rewrite's message and reply (`prompt.md`, `reply.json`)
and everything SkillOpt wrote (`skillopt/`: each try, the proposed edits and
every Skill version); each attempt's own folder, `attempts/<attempt>/` inside
its step's, keeps its result (`attempt.json`), every message (`traces.jsonl`)
and what its tool printed (`output.log`).

An agreement is made once: a second one is refused, and a changed agreement is
a new job. Without Ollama running, or without its model, a step fails naming
what is missing; no other model is tried. As with the Skill check, stop any
local server on the same database first.

The measurements use Verifiers 0.5.0, with the cases, a scorer and a harness
that asks the model once (`runners/measure/`); the scoring check uses the same
scorer (`score_check.py`), with no network. NVIDIA SkillEvaluator
1.3.1 runs offline via `runners/skill_evaluator/run_check.py` (`quality-check`,
`harness-check`, and `pii-scan` without `--llm-verify`), whereas SkillEvaluator's
`evaluate` runs a coding agent in Docker containers through Harbor and asks for a
model provider's key. Verifiers runs the same comparison from one pinned, offline
environment and keeps every message.

The improvement uses SkillOpt as a library (`runners/skill_improvement/`): its
trainer, reflection, edit merging, selection and gate unchanged, with the
working cases plugged in through its documented environment adapter (with
configurable `--rounds` and `--edit-budget` agreed on the job). It is
pinned to a commit of its main branch (`dc0b5e6`, 23 November 2026), which still
calls itself 0.2.0: the 0.2.0 release on PyPI, still its latest, leaves out the
prompt files its optimiser reads (fixed on main in July 2026), and its backend
for a local, OpenAI-compatible server such as Ollama came after that release
too. SkillOpt's end-of-round "slow update" and its meta-Skill are off, as they
change the Skill outside the gate. The plain rewrite is the factory's own small runner in the
same environment (`rewrite.py`): one request to the improver (`improver.py`,
its key read from the variable it names), a chat completion with the
improver's sampling (the local one's: temperature 1, top p 0.95 and a fixed
seed) or, for an Anthropic improver, one streamed message through Anthropic's
own SDK (`anthropic` 2.13.0, pinned in `uv.lock`) with its effort, its
instruction's sha256 recorded. The reply may use the improver's room for
thinking (6,144 tokens for the local one, 64,000 for Claude Opus 5.5 at
extra-high effort) and two tokens for each byte of the original `SKILL.md` (a
token is at least a byte), room for a Skill twice the original's length.

SkillOpt's optimiser, the part that reflects on the attempts and proposes the
edits, is the improver too. SkillOpt offers no way to add an optimiser
backend, so the factory replaces, at run time and in one place
(`optimiser.py`), the function SkillOpt's OpenAI-compatible backend asks its
optimiser with; every one of SkillOpt's optimiser requests (its reflection on
the failed and the solved cases, its merges of their proposals and its choice
among the edits) goes through it, and through the step's allowance
(`allowance.py`). SkillOpt's target, which answers the cases, is untouched.
Moving the SkillOpt pin means reading that function, its signature and its
callers again in the new commit. An OpenAI-compatible improver is then
asked by SkillOpt's own backend, with its own optimiser settings (its address,
model and key, apart from its target's), the improver's temperature and the
same limit sized to the Skill (`Improver.reply_tokens/2`), never above
SkillOpt's 16,384. An Anthropic improver is asked with the plain rewrite's own
request, SkillOpt's system prompt beside its message, at its effort, with a
reply limit of its room for thinking and 16,384 tokens.
With the local improver: temperature 1. At temperature 0,
on the sample, its thinking repeated one sentence until all 16,384 tokens ran
out on 4 of 39 requests, and the round then ended with no edit. SkillOpt's
backend sends a request's temperature and token limit and nothing more, so
Ollama applies the model's own top p (0.95) and no seed is fixed; the
optimiser's proposals differ from run to run. The part that answers the cases
stays at temperature 0 with 4096 tokens. `improvement.json` records both
parts' settings.

## Eval check

Once per machine, fetch the pinned check, Verifiers and Hatchling into uv's
cache:

```sh
cd runners/eval_build
uv sync --frozen
```

Then, from `platform/`:

```sh
mix uplift_factory.eval_check support-triage ../samples/evals/support-triage \
  --title "Support triage" --company "Sample Co" \
  --contact-name "Sam Sample" --contact-email sam@example.com
```

The first word names the project; the command opens it as an eval project the
first time. The folder holds `description.md`, what the customer's agent does,
and `cases/`, one `<id>.json` file per case with a `prompt` and its known-good
`answer`. The command copies the folder into the project's workspace and checks,
offline, that each case has that shape with neither field empty, that no answer
has whitespace around it (no trimmed reply could match it), that no prompt is in
two cases, and that there are at least ten usable cases:

```text
Project       support-triage (eval)
Title         Support triage
Customer      Sample Co; Sam Sample, sam@example.com
Workspace     ~/uplift-factory-workspaces/support-triage
Job           27185d20-a550-4472-9880-29f8643b0389, awaiting_success
Check         uplift-factory-eval-build 0.1.0, exit status 0
Cases         12, at least 10 needed
Usable        yes
Findings      0
Report        jobs/27185d20-a550-4472-9880-29f8643b0389/steps/5e6ea7ce-0917-494c-a310-f8202c1512ee/intake.json
Next          A person agrees what a pass is: mix uplift_factory.agree 27185d20-a550-4472-9880-29f8643b0389
```

Material with findings is a finished check that lists each finding and the
cases it names; its success cannot be agreed, and the fixed material is taken
in as a new job.

## Eval agreement and review

With Verifiers and the model set up as for the [Skills
line](#agreement-to-report), agree what a pass is for the job the check
printed:

```sh
mix uplift_factory.agree 27185d20-a550-4472-9880-29f8643b0389 \
  --statement "The reply is exactly the label the team gave the message, and nothing else." \
  --pass-bar 0.9 --repeats 3 --agreed-by "Techtree operator (sample)"
```

The pass bar is the share of the model's attempts at the cases that must pass.
The job then waits for a person to review its cases:

```text
Project       support-triage (eval)
Job           27185d20-a550-4472-9880-29f8643b0389
A pass        The reply is exactly the label the team gave the message, and nothing else.
Pass bar      90.0% of the attempts at the cases passed
Repeats       each case asked 3 times
Agreed        Techtree operator (sample), 2026-11-13 20:55 UTC
Next          A person reviews the cases: mix uplift_factory.review 27185d20-a550-4472-9880-29f8643b0389
```

The review records who reviewed the cases, when, their notes if any, and each
case they reject, by its id (the case file's name without `.json`). At least ten
cases must be left. Once recorded, the review does not change:

```sh
mix uplift_factory.review 27185d20-a550-4472-9880-29f8643b0389 \
  --reviewed-by "Techtree operator (sample)" \
  --notes "The office-hours question could fairly be account or feature." \
  --reject office-hours
```

The job then runs its two steps one after another:

1. **Build**: the cases the review kept, packaged as a Verifiers environment,
   `<project>-eval`, in the package shape Verifiers documents and its
   Environments Hub takes (`pyproject.toml` with Hatchling as its build
   backend, a README, and `src/<module>/` exporting the taskset with its
   cases). An attempt passes when its reply, trimmed, is exactly the case's
   answer; no judge model scores anything. Verifiers' own model-free check
   (`vf-validate`) must pass on every case: the known-good answer passes and an
   empty attempt fails. Hatchling builds the wheel. Nothing is published: the
   Hub's `prime env push` needs a Prime Intellect account and is not run.
2. **Baseline**: the package, loaded by its name as an installed environment
   would be, run through the same measuring tool as the Skills line, each case
   asked `repeats` times; then the report.

```text
Project       support-triage (eval)
Job           27185d20-a550-4472-9880-29f8643b0389
Reviewed      Techtree operator (sample), 2026-11-13 20:55 UTC
Rejected      1: office-hours
Notes         The office-hours question could fairly be account or feature.

Build         verifiers 0.4.1, exit status 0
Package       support-triage-eval 0.1.0, 11 cases
Validation    11 of 11 cases: known-good answer passes, empty attempt fails
Environment   jobs/27185d20-a550-4472-9880-29f8643b0389/steps/26102bd3-3cbf-4935-9056-8057b2e52b12/environment
Wheel         jobs/27185d20-a550-4472-9880-29f8643b0389/steps/26102bd3-3cbf-4935-9056-8057b2e52b12/dist/support_triage_eval-0.1.0-py3-none-any.whl

Baseline      verifiers 0.4.1
Model         nemotron-3-nano:4b (sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754)
Passed        31 of 33 attempts (93.9%)
Pass bar      met
Report        jobs/27185d20-a550-4472-9880-29f8643b0389/steps/1ed2ba59-7baa-4d04-badd-2a89226a2551/report.md
Job           27185d20-a550-4472-9880-29f8643b0389, reported
```

The whole run took under a minute. The report (`report.md`) is written for the
customer: the work, what a pass was agreed to be, the review with its notes and
the rejected cases, the suite and its scoring, the baseline, each case that did
not pass every time with one of its replies, the versions and settings, and
that it is a Techtree-run evaluation, not an independent audit.

## Eval rerun

A reported eval job's package can be measured again, from `platform/`:

```sh
mix uplift_factory.rerun 27185d20-a550-4472-9880-29f8643b0389
mix uplift_factory.rerun 27185d20-a550-4472-9880-29f8643b0389 --model <another model Ollama serves>
```

The rerun is a step of its own (`eval_rerun`), with its own files: each case
asked as many times as in the baseline, with the settings every measurement
shares, each ask one attempt through Verifiers 0.5.0's own run command
(`vf-run`, run in the tool's process inside the sandbox, which lets it reach
only this machine). It was checked against Verifiers' installed source before
use: it loads the package by its name, picks the one case by its key
(`--select.include.keys`), takes the one-reply harness and the sampling
settings as options, needs no key, and writes the attempt with its reward to
`runs/rerun/traces.jsonl` in the attempt's folder, which the tool reads back
with Verifiers' own reader. The rerun is compared with the baseline by the
same chance test as every other comparison. The job is `rerun` while it runs and `reported` again
once it has run or failed; its report is left as it was.

```text
Project       support-triage (eval)
Job           27185d20-a550-4472-9880-29f8643b0389, reported
Run with      verifiers 0.4.1, vf-run
Baseline      nemotron-3-nano:4b: 31 of 33 attempts (93.9%)
Rerun         nemotron-3-nano:4b: 30 of 33 attempts (90.9%)
Difference    -1 attempt, within chance (p = 1.000)
Weights       baseline sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754, rerun sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754
Report        jobs/27185d20-a550-4472-9880-29f8643b0389/steps/7eb801eb-44e5-4d40-a89d-0c6f1f49cbf6/rerun.json
```

`--model` names any model Ollama serves on this machine; one it does not have
fails the step with Ollama's answer and leaves the job reported. Only
`nemotron-3-nano:4b` has been run so far.

Not done yet: the public Evals page also promises the full evaluation with
prime-rl, which needs an NVIDIA GPU and does not run on this Mac. The Evals
line does not use Harbor, for cases that need a working software environment,
nor the optional NeMo Fabric and NeMo Relay.

## Environment check

Once per machine, fetch the pinned checks and Harbor into uv's cache:

```sh
cd runners/environment_check
uv sync --frozen
```

Then, from `platform/`:

```sh
mix uplift_factory.environment_check csv-dedupe ../samples/environments/csv-dedupe/skill \
  --title "CSV duplicates" --company "Sample Co" \
  --contact-name "Sam Sample" --contact-email sam@example.com
```

The folder is a Skill folder (one that holds SKILL.md) or a repository folder.
A folder holding a file whose name says it keeps a secret (`.env` and its
variants other than templates such as `.env.example`, `.envrc`, `.netrc`, a
private key or certificate) is refused before anything is copied. The command
copies the folder into the project's workspace and checks, offline, that it has
something in it, that no link leads out of it, that it has no submodules and no
large-file pointers (content fetched over the network):

```text
Project       csv-dedupe (environment)
Title         CSV duplicates
Customer      Sample Co; Sam Sample, sam@example.com
Workspace     ~/uplift-factory-workspaces/csv-dedupe
Job           bab54756-d5c3-484c-b255-fd0a1adda598, awaiting_success
Check         uplift-factory-environment-check 0.1.0, exit status 0
Material      skill, 1 file
Usable        yes
Findings      0
Report        jobs/bab54756-d5c3-484c-b255-fd0a1adda598/steps/97abf191-5caa-4254-9dc6-9750eff714a5/source.json
Next          A person agrees what the environment must cover: mix uplift_factory.agree bab54756-d5c3-484c-b255-fd0a1adda598
```

## Environment agreement and tasks

Agree what the environment must cover:

```sh
mix uplift_factory.agree bab54756-d5c3-484c-b255-fd0a1adda598 \
  --statement "Removing duplicate CSV rows: exact duplicates, duplicates by a named column, and duplicates that differ only by spaces." \
  --task-count 3 --sound-bar 1.0 --repeats 3 --agreed-by "Uplift Factory sample"
```

`--task-count` is how many tasks the environment holds; `--sound-bar` the
reward a task's known-good solution must reach, which an empty or wrong attempt
must not; `--repeats` how many times each task is asked in its baseline.

```text
Project       csv-dedupe (environment)
Job           bab54756-d5c3-484c-b255-fd0a1adda598
Coverage      Removing duplicate CSV rows: exact duplicates, duplicates by a named column, and duplicates that differ only by spaces.
Tasks         3
Sound bar     a known-good solution scores at least 1.0, an empty or wrong attempt less
Repeats       each task asked 3 times in its baseline
Agreed        Uplift Factory sample, 2026-11-13 22:31 UTC
Next          An operator supplies the tasks in Harbor's format: mix uplift_factory.supply_tasks bab54756-d5c3-484c-b255-fd0a1adda598 <tasks folder>
```

The operator can generate tasks from supported inputs or supply existing tasks,
one folder per task in [Harbor's task
format](https://harborframework.com) (Harbor 0.28.0, task schema 1.4), each one
step, checked in its own container: `instruction.md`; `task.toml`, with every
network mode `"no-network"` and, under `[environment]`, `docker_image` naming
an image by digest alone, with no tag (`"name@sha256:..."`); `environment/`,
files copied into the task's container, with no `Dockerfile` and no
`docker-compose.yaml`, since nothing is built during a job; `tests/test.sh`,
which writes the task's reward to `/logs/verifier/reward.txt`; and
`solution/solve.sh`, a known-good solution.
`samples/environments/csv-dedupe/tasks/` holds three, written for this
repository, on Python's official slim image.

Nothing is pulled during a job either, so pull each task's image once, by
digest, before supplying the tasks, and have Ollama running with the model:

```sh
docker pull python@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90
ollama pull nemotron-3-nano:4b
```

```sh
mix uplift_factory.supply_tasks bab54756-d5c3-484c-b255-fd0a1adda598 ../samples/environments/csv-dedupe/tasks
```

Each supply is copied into its own folder in the job's workspace and loaded,
task by task, with Harbor's own task loader, offline. A task Harbor refuses,
one that asks nothing, one with no `solution/solve.sh`, one with steps or a
check in a container of its own, one that may reach the network, one whose
image is not named by digest alone or would be built, and fewer usable tasks
than agreed are findings; tasks with findings leave the job waiting for its
tasks again. With none, the command follows the job through its soundness
check and baseline to its report, printing each step as it ends (about two
minutes for the sample on this Mac).

```text
Project       csv-dedupe (environment)
Job           bab54756-d5c3-484c-b255-fd0a1adda598
Check         harbor 0.26.0, exit status 0
Tasks         3 supplied, 3 agreed
Usable        dedupe-by-key, dedupe-exact, dedupe-trimmed
Findings      0
Copied to     jobs/bab54756-d5c3-484c-b255-fd0a1adda598/intake/tasks-1
Report        jobs/bab54756-d5c3-484c-b255-fd0a1adda598/steps/e19a65df-bcb1-45b7-ab2f-4a9820ae4cb6/tasks.json
Soundness     harbor 0.26.0, exit status 0
Containers    6 started, every one with network none, 0 left
Sound         3 of 3 tasks sound, 3 agreed: dedupe-by-key, dedupe-exact, dedupe-trimmed
Report        jobs/bab54756-d5c3-484c-b255-fd0a1adda598/steps/b231a3c1-da3e-4074-979f-d2e626137b82/soundness.json
Baseline      harbor 0.26.0, exit status 0
Model         nemotron-3-nano:4b (sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754)
Attempts      one reply each, not an agent run; each sound task 3 times
Containers    9 started, every one with network none, 0 left
Passed        1 of 9 attempts (11.1%)
  dedupe-by-key: 0 of 3
  dedupe-exact: 1 of 3
  dedupe-trimmed: 0 of 3
Report        jobs/bab54756-d5c3-484c-b255-fd0a1adda598/steps/d5bb3260-ee93-463d-9f13-4d7f2ff46ece/report.md
Job           bab54756-d5c3-484c-b255-fd0a1adda598, reported
```

To generate tasks, take in [the generated CSV example](samples/environments/generated-csv/)
or a source with an `environment-cases.json` manifest of format `csv-dedupe/1`
and CSV files in its `examples/` folder. List the agreed number of cases, each
with a unique `id`, the CSV `file` and an `operation` of `exact`, `trimmed` or
`by-column`. The last also needs a `column`. Then use:

```sh
mix uplift_factory.supply_tasks <job> --generate-csv <image@sha256:digest>
```

The generator computes the expected rows, writes Harbor tasks and queues their
normal checks. Its input is data. Other workflows use the supplied-task path.
To have the local model act on feedback from its trial container, agree the
job with `--baseline-mode multi-turn`. Without that option the default is
`one-reply`, including existing jobs.

## Environment soundness and baseline

Both steps run Harbor's own trials (`runners/environment_check/soundness.py`
and `baseline.py`): Harbor's trial runner, its agents and each task's own
check, each trial in a fresh container of the task.

- **Soundness.** Each task runs twice: with Harbor's oracle agent, which runs
  the task's known-good solution, and with its no-op agent, which does nothing.
  A task is sound when its known-good solution reaches the agreed sound bar and
  doing nothing does not; any other task is dropped, with the reason. With at
  least as many sound tasks as were agreed, the job goes on to the baseline;
  with fewer, it ends `reported`, with a report and no baseline.
- **Baseline.** The model Ollama serves here attempts each sound task the
  agreed number of times. In one-reply mode it provides one script per attempt.
  In multi-turn mode it can request up to six actions, with the exit status and
  bounded output passed back after each script. Each attempt keeps one
  networkless container throughout. The task's own verifier scores its final
  state. An attempt passes when it reaches the sound bar. The candidate and
  verifier share a container, so use these scores for supervised evaluation.
  Run only operator-reviewed tasks and images.
- **Report.** `report.md`, for the customer: the agreement, whether the tasks
  came from a supplied folder or the CSV generator, the soundness table and
  each dropped task's reason, the baseline with its repeats and each task's
  scores, the containers, and the versions of Harbor, Docker, the image, the
  model and its weights, with the settings.

How the network stays off:

- **The tool's own process.** It runs inside macOS's sandbox with the network
  rule `:containers`: it may reach this machine's own addresses (Ollama) and
  Docker Desktop's socket, `~/.docker/run/docker.sock` (from `docker context
  inspect`, context `desktop-linux`; `:factory_docker` in
  `platform/config/config.exs`), and no other socket or address. Its
  `DOCKER_HOST` is that socket.
- **Every container.** Harbor's trials run in the factory's own environment,
  plugged into Harbor's plug-in point for environments
  (`runners/environment_check/no_network_docker.py`): Harbor's local Docker
  environment with four of its internals replaced. It never starts Harbor's
  probe or network helper containers; it lays Harbor's own
  `docker-compose-no-network.yaml` (`network_mode: none`) and a
  `pull_policy: never` file over Harbor's compose files; it refuses any network
  mode but `no-network`; and it accepts only an image already on this machine,
  named by digest alone, with nothing to build. Each Harbor version must be read
  again before it is used: `uv run --frozen --offline python internals.py` in
  `runners/environment_check` fails when the installed Harbor is not the one
  that file was read against, or a member it replaces has changed.
- **Refusals, before anything starts.** Harbor builds every trial before any
  runs. A task asking for another network mode, or whose image is not on this
  machine by digest, is refused then, with its reason, and the job waits for
  its tasks again. The task check already finds a task asking for a network,
  and an image that is not named by digest alone or would be built. A tag
  beside the digest is refused: Docker ignores it, and while Docker Desktop
  rests its engine, its stand-in answers that an image named by tag and digest
  is not there.
- **Proof.** While the trials run, the tool reads every container Docker
  starts from Docker's own event stream and asks Docker for its network mode
  while it runs. The step fails unless each trial had exactly one container,
  every one with network mode `none`, and none was left. The step's
  `soundness.json` or `baseline.json` lists each container with its id, name,
  image and network mode; its summary and the report give the counts. Docker
  counts every container started on the machine, so a container another program
  starts while a step runs fails the step.
- A step stopped at its time limit, or whose job is cancelled, is asked to stop;
  Harbor then stops and removes the trial's container, and the tool is killed
  only if it has not finished within 30 seconds.

## Model check

Once per machine, fetch the pinned tools into uv's cache:

```sh
cd runners/eval_build && uv sync --frozen
cd ../measure && uv sync --frozen
cd ../training_plan && uv sync --frozen
```

Then, from `platform/`, take in an eval folder, or a reported eval job's cases
(`--eval-job <job>`, less the cases its review rejected):

```sh
mix uplift_factory.model_check expense-categories ../samples/models/expense-categories \
  --title "Expense categories" --company "Sample Co" \
  --contact-name "Sam Sample" --contact-email sam@example.com
```

The first word names the project; the command opens it as a model project the
first time. The Evals line's own check reads the cases, then the qualification
records plain facts about them and says whether they are fit, with its reasons.
No model is asked. The thresholds are written once, in
`UpliftFactory.Factory.Qualify`: at least 20 cases to train on and 10 to hold
out, no prompt over 8000 characters, every answer on one line and at most 400
characters.

```text
Project       expense-categories (model)
Title         Expense categories
Customer      Sample Co; Sam Sample, sam@example.com
Workspace     ~/uplift-factory-workspaces/expense-categories
Job           cdb43f19-6a0e-4766-ae45-a4de0548543e, awaiting_success
Check         uplift-factory-eval-build 0.1.0, exit status 0
Cases         36, usable: yes
Report        jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/0e7635be-e1dd-43de-b326-72a92e8bc91a/intake.json
Qualify       uplift-factory-eval-build 0.1.0, exit status 0
Grading       exact match: the reply, trimmed, is the answer; no judge model
Prompts       207 to 238 characters (median 221), 30 to 36 words
Answers       5 to 8 characters (median 6), 1 word each
Distinct      6 answers
  usable      yes: The intake check found the cases usable
  enough      yes: 36 cases; training needs at least 20 and the held-out measurement at least 10, 30 in all
  prompts     yes: 0 of 36 prompts are longer than 8000 characters
  answers     yes: 0 of 36 answers run over one line or 400 characters; exact grading needs short, one-line answers
Fit           yes
Report        jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/599315b2-8f6f-4f12-8a64-8ae62c99697a/qualify.json
Next          A person agrees what success means and how many cases to hold out (at least 10): mix uplift_factory.agree cdb43f19-6a0e-4766-ae45-a4de0548543e
```

Cases that are not fit are a finished step that says why; their success cannot
be agreed, and the fixed cases are taken in as a new job.

## Model agreement to training approval

A person agrees both questions with their own bars, the small model (as Ollama
serves it here, and the Hugging Face weights training would start from), the
model it would replace, how many cases to hold out, the repeats and who agreed:

```sh
mix uplift_factory.agree cdb43f19-6a0e-4766-ae45-a4de0548543e \
  --statement "The small model files each expense line under the same category our finance team gives it, as often as the hosted model does." \
  --candidate-model nemotron-3-nano:4b --candidate-weights nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16 \
  --reference-model gpt-oss:120b --training-bar 0.1 --replacement-bar 0.9 --held-out 0.3 \
  --repeats 3 --agreed-by "Sample finance team (public sample)"
```

The cases are split once, by the sha256 of the job's and each case's ids, into
training cases and held-out cases, and the job runs on by itself:

1. **Baseline.** The candidate and the reference, each asked every held-out
   case the agreed number of times through Verifiers, one attempt each ask, as
   every measurement is (`runners/measure/measure.py`), and compared with the
   chance test when both are measured. Only models Ollama already serves here
   are measured (it is asked first, `runners/measure/served.py`); nothing is
   pulled. This machine does not serve `gpt-oss:120b`, so the reference is
   recorded as "not measured: no reference model on this machine", with no
   number and no comparison.
2. **Training environment.** The training cases alone, packaged by the Evals
   line's build as the Verifiers environment `<project>-train`, checked and
   built into a wheel, not published.
3. **Training plan.** From the training cases alone
   (`runners/training_plan/plan.py`): prime-rl's settings for its `sft`
   command (`plan/sft.toml`: LoRA rank 16, alpha 32, 8 cases a step, up to 4096
   tokens, three passes over the cases, no validation or evaluation section)
   and the cases as its prompt and completion rows (`plan/dataset/train.jsonl`).
   prime-rl's own loader, which `sft` runs first, parses the settings; the rows
   are read back with Hugging Face datasets as its trainer reads them. Nothing
   trains.
4. **Report.** `report.md`, for the customer: the qualification, what was
   agreed, the split, the baseline, the training environment and plan, that a
   person approves training and sets its learning rate, what a full GPU run
   with prime-rl would still need decided (GPU type and count, hours, who
   approves the spend; no price), and what is still to do. It says that no
   training has run and answers neither question.

The job then waits in `awaiting_training_approval` for a person to approve
its training (see [Model training](#model-training)). A step that costs money
queued for it is refused by the spend cap.

```text
Project       expense-categories (model)
Job           cdb43f19-6a0e-4766-ae45-a4de0548543e
Success       The small model files each expense line under the same category our finance team gives it, as often as the hosted model does.
Candidate     nemotron-3-nano:4b, from the weights nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16
Reference     gpt-oss:120b
Training bar  10.0% more of the held-out attempts solved after training, by more than chance
Replace bar   90.0% of the held-out attempts solved
Split         25 training cases, 11 held out
Held out      expense-02, expense-04, expense-11, expense-14, expense-16, expense-18, expense-19, expense-21, expense-22, expense-25, expense-32
Repeats       each case asked 3 times in every measurement
Agreed        Sample finance team (public sample), 2026-11-13 23:19 UTC

Baseline      verifiers 0.4.1
Candidate     29 of 33 attempts (87.9%) at the held-out cases
Reference     not measured: no reference model on this machine

Training env  verifiers 0.4.1, exit status 0
Package       expense-categories-train 0.1.0, 25 training cases
Wheel         jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/bab55963-ce04-44aa-a24d-45e73e0707e6/dist/expense_categories_train-0.1.0-py3-none-any.whl

Training plan prime-rl 0.10.0, exit status 0
Settings      jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/d24dbdc2-7ce2-4a7a-9a2c-4ab1533c2697/plan/sft.toml
Data          jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/d24dbdc2-7ce2-4a7a-9a2c-4ab1533c2697/plan/dataset/train.jsonl, 25 rows
Loader        prime-rl's own loader accepts the settings
Steps         10 planned; nothing has trained
Report        jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/d24dbdc2-7ce2-4a7a-9a2c-4ab1533c2697/report.md
Job           cdb43f19-6a0e-4766-ae45-a4de0548543e, awaiting training approval
```

The held-out cases reach only the baseline and the final test: the training
environment and the plan are given the training folder alone, and the training
the plan alone.

### prime-rl

prime-rl v0.12.0 (release commit `0c846e03b025a65b3c9a62a439f547a48ecc938a`,
Apache-2.0) is not on PyPI. Its slim package `packages/prime-rl-configs` holds
the settings classes and the `cli` loader its `sft`, `rl`, and `eval` commands parse
settings with; it needs no GPU. `runners/training_plan` takes it from GitHub's
archive of that commit, pinned by sha256 in `uv.lock`, with each companion at
its latest release: Verifiers 0.5.0, transformers 5.26.0, renderers 0.3.0,
prime-pydantic-config 0.4.3, pydantic 2.14.4 and datasets 5.2.0. The training
plan (`plan.py`) validates `SFTConfig` (v0.12.0 `[[data.source]]` schema) and
reads the training rows back through Hugging Face datasets; `eval_plan.py`
validates `EvalConfig` offline against a reported eval job's built Verifiers
taskset (`mix uplift_factory.eval_prime_rl <job> --model <model> --plan-only`).
Both `plan.py` and `train_prime_rl.py` support `--optimizer adamw|muon` (default `adamw`).
With `--gpu L4|G4|A100|H100`, `eval_prime_rl` runs vLLM + `prime-rl eval` on
an ephemeral Google Colab NVIDIA GPU via `runners/colab_gpu/run_prime_rl_eval.py`,
returning structured `summary` (with optional `brier_calibration`) and `autofa`
rollout screening receipts.

prime-rl refuses a model without a renderer matching its chat template.
renderers 0.3.0 / Nemotron-3-Nano 4B uses the `nemotron-3` chat template (sha256
`ab7813c3abdd9cb655905a410728b26c7884eca45ddfab8d9f931553485a7862`), so the plan names that renderer and the report says why.
Weights with no match are recorded as refused by the loader, with its message.

## Model training

Once per machine, fetch the pinned training tools (about 1 GB) and the
weights (7.4 GiB in the local Hugging Face cache). Start Ollama on the same
machine before agreeing a Models job. The baseline imports the pinned files
for that job. See [Known limits](#known-limits) for disk use.

```sh
cd runners/model_training
uv sync --frozen
uv run --frozen hf download nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16 --revision dfaf35de3e30f1867dd8dbc38a7fc9fb52d3914f
```

The agreed candidate name labels and prices the run. The baseline imports
its exact pinned Hugging Face snapshot into `uplift/baseline:<job>` and records
the source hashes and the digest Ollama reports. The measured digest must
match that import. Training checks the source files again before loading them
for GPU work and refuses a changed snapshot or a baseline with no recorded
provenance. Start a new job to test and train an older agreement with no
provenance record.

A person then approves the training of a job waiting in
`awaiting_training_approval`, from `platform/`, with its learning rate (above
0), which the plan leaves to prime-rl's default, and who approved (pass
`--backend colab --gpu L4|G4|A100|H100 --mode sft|rl` to run `prime-rl` on an
ephemeral Google Colab GPU instead of local Mac TRL/PEFT):

```sh
mix uplift_factory.approve_training 3bcf2ffa-5841-459d-9217-b48590b74723 \
  --learning-rate 0.0001 --approved-by "Public sample (toy run)"
```

prime-rl's default learning rate, 1e-6, moves a LoRA adapter very little in
ten steps. The approval is recorded once and never changes; training again is
a new job. The job runs on by itself:

1. **Training** (`runners/model_training/train.py`, Hugging Face's TRL
   1.19.0 and PEFT 0.22.0 for `--backend local`; or
   `runners/colab_gpu/train_prime_rl.py` with `prime-rl v0.12.0` on `:factory_gpu`
   for `--backend colab`, supporting `--optimizer adamw|muon`). Locally, TRL trains a LoRA adapter with PEFT, on
   Apple's GPU (MPS), from the
   plan's `sft.toml` and its training rows alone: the plan's weights, read
   from this machine's Hugging Face cache, its rank (16) and alpha (32), its
   10 steps of 8 rows, taken in turn from seeded passes over the training
   rows, up to 4096 tokens a row. What the plan leaves to prime-rl takes
   prime-rl v0.12.0's defaults: LoRA dropout 0 on its default modules, AdamW
   (weight decay 0.01, betas 0.9 and 0.999), gradients clipped at 1.0, a
   constant learning rate, and the loss on the answer alone. The adapter,
   merged into the weights, is served through Ollama's own API as
   `uplift/<project>:<job>` (`serve.py`). The step keeps each step's loss,
   how long loading, training, merging and serving took, the machine, the
   versions, the trained model's weights' digest and each adapter file's
   sha256 and size. On Colab (`--backend colab`), `train_prime_rl.py` runs
   `prime-rl` SFT or RL on the selected GPU tier, guarantees `colab stop` on
   exit/SIGTERM, measures compute-unit delta via `colab usage`, pulls the LoRA
   adapter back locally, and serves the merged weights through Ollama.
2. **Final test** (`UpliftFactory.Factory.ModelFinalTest`). Verifiers measures
   the trained model on the held-out cases, each asked the agreed number of
   times, as the baseline measured the candidate, and the chance test compares
   the two case by case. The verdict on the training bar is improved, not
   improved or inconclusive, and the replacement bar is met or not.
3. **Report.** `report.md`, for the customer: what was agreed, what ran, each
   held-out case before and after, the confidence, the verdict, the adapter
   with each file's size and sha256, the limits (a small run on a Mac, not a
   GPU run with prime-rl), the next steps and the versions.

Like every tool, the training runs with `uv run --frozen --offline` in the
sandbox, reaching only this machine's own addresses (for Ollama), within 30
minutes. Nothing is downloaded and nothing leaves the machine. The step has no
improver, so it costs nothing and the spend cap lets it through at a cap of
nothing; the trained model is priced as its candidate, at nothing. When the
weights are not on the machine, Apple's GPU is not there or Ollama is not
running, the training says which on its last line and writes nothing, and the
step fails as any step without its report does.

The command prints each step as it finishes and returns once the job is
reported or stops. From the Models toy (see [Toys](#toys)):

```text
Project       toy-expense-categories (model)
Job           3bcf2ffa-5841-459d-9217-b48590b74723
Learning rate 0.0001
Approved      Public sample (toy run), 2026-11-18 22:11 UTC

Training      trl 1.18.1, exit status 0
Trained       10 steps of 8 rows on 25 training cases, LoRA rank 16, on Apple M4 Max
Loss          0.1998 at the first step, 0.0045 at the last
Took          52.3 s training, 134.1 s in all
Served        uplift/toy-expense-categories:3bcf2ffa-5841-459d-9217-b48590b74723 (sha256:b25fc1561d6c941801adc044c2f6c53ee39923e29202296aa1d9a3086fa7b214)
Adapter       jobs/3bcf2ffa-5841-459d-9217-b48590b74723/steps/cb06b35a-78b0-424b-9aa6-9d3e450488fc/adapter

Final test    verifiers 0.4.1
Before        27 of 33 attempts (81.8%) at the held-out cases
After         32 of 33 attempts (97.0%) at the held-out cases
Difference    +5 attempts, within chance (p = 0.074)
Verdict       Inconclusive
Replace bar   90.0%, met
Report        jobs/3bcf2ffa-5841-459d-9217-b48590b74723/steps/92809be3-bc0d-4fcb-9e23-352256ac49df/report.md
Job           3bcf2ffa-5841-459d-9217-b48590b74723, reported
Took          283 s
```

The baseline and trained model stay in Ollama under `uplift/baseline:<job>`
and `uplift/<project>:<job>`. Each can be removed by name with `ollama rm`.
[Known limits](#known-limits) describes their disk use.

## What does not run

The factory supports CSV generation and multi-turn evaluation through the
bounded local paths above. The following upstream execution paths remain open.

- **NVIDIA Skill2Env** (0.3.0, Apache-2.0, main at 78a8d25) needs a Linux host
  with Docker, a Codex login (`~/.codex/auth.json`; it stops without one), its
  default model `gpt-5.6-sol` through the Codex CLI, and the internet while it
  generates: its containers run with web search and network access on. It
  cannot run free, local or offline.
- **Hugging Face Repo2RLEnv** (0.9.6, Apache-2.0 and MIT, main at 4bbee55) can
  take a local repository and a local model with no key, but it needs Docker
  for its set-up, its validation and every task, and it starts its containers
  on Docker's default network, pulling their base images. The factory's network
  rule cannot hold for the containers it starts. Its pull-request grading also
  needs a paid judge model.
- **Harbor Terminus-2** installs tmux over the network when the task image lacks
  it. The local multi-turn path uses Harbor's agent interface with a bounded
  Ollama conversation and requires no package install in the container.
- **Harbor's own local Docker runner, as it is** (Harbor 0.28.0,
  `harbor/environments/docker/docker.py`): for a task whose network mode is
  `no-network`, as it builds the trial's environment, it runs a probe
  container (`alpine:3.23.4`, by digest) on Docker's default network, then, as
  the trial starts, builds a helper image on `gogost/gost` (a 3.2.7 nightly,
  by digest) and starts the helper on the run's own Docker network, with the
  task's container sharing the helper's network; either image is pulled from
  Docker Hub during the run when it is not on the machine. "No network" is then
  firewall rules inside the helper, which refuse outgoing TCP but let DNS
  queries to its name servers (which Docker's resolver passes on off the
  machine) and ICMP through. A task that names no prebuilt image has its image
  built with `docker compose build`, its network on. Harbor's own setting that
  turns a container's network off (`docker-compose-no-network.yaml`,
  `network_mode: none`) is used only by its remote and hosted providers
  (Daytona, Vercel, EC2, GKE and others), never by its local Docker runner.
  The factory therefore runs Harbor's trials in an environment of its own,
  through Harbor's plug-in point for environments, which never starts the
  probe or the helper and uses that setting for every container.

## Known limits

- **Prompt tokens.** An attempt keeps the prompt tokens Ollama reports
  (`prompt_eval_count`), and Ollama counts only the part of a prompt it had
  not already cached. A prompt asked again records 1 token, and a prompt that
  begins with a Skill already asked records only what follows it: on the run
  above, the 36 baseline attempts with the Skill recorded 224 prompt tokens in
  all, at most 25 each. The prompt tokens on record are so less than each
  attempt sent; completion tokens are whole. The local model is priced at
  nothing, so no cost is wrong, and the spend cap's hold goes by the prompt's
  bytes, not these counts.
- **Copied cases.** The check is verbatim after normalising (see [Copied
  cases](#copied-cases)): a revision that rephrases a working case passes it,
  and a short answer that is also an ordinary word, newly written into a
  revision, is refused.
- **Trained models' disk.** Each model job's training leaves two things in
  Ollama's folder (`~/.ollama/models/blobs`). The trained model, which Ollama
  lists at 8.0 GB, shares the tensors training left unchanged with
  `uplift/nemotron-3-nano-4b:bf16`: 2.78 GiB of its 7.42 GiB is its own, and
  `ollama rm uplift/<project>:<job>` removes that. The merged weights it was
  made from, 7.4 GiB uploaded through Ollama's API, stay behind as a file no
  model names, which `ollama rm` leaves; the set-up's serving of the weights
  leaves one too. On this machine, the day's set-up, toys and tests left 8
  such files, 59.2 GiB in all. Ollama's own help (`ollama serve --help`) says it
  removes files no model names when it starts, unless `OLLAMA_NOPRUNE` is set;
  that was not tried here, as Ollama was not restarted.

## Offline tournament reports

You can compare recorded attempts without calling a model. The published
tools do not reconstruct the Frontier, Cloak and Mobile evaluation from
saved replies or a three-tier summary.

### Compare saved attempts

From the repository root, set `report` to the path of a complete
`tournament_report.json`. Use `jq` to read the baseline and winner IDs
and copy the held-out attempts to a fresh temporary directory.

```sh
report=/path/to/tournament_report.json
jq '{baseline_id, winner_id, top_challenger_id}' "$report"
work=$(mktemp -d)
jq '.stage2_held_out_abba.attempts' "$report" > "$work/attempts.json"
```

If `top_challenger_id` is `null`, there is no measured challenger to compare
against the baseline. Otherwise replace `base` and `measured` below with the
reported `baseline_id` and `top_challenger_id` respectively. Both Python 3.13
commands read the same JSON array and print results without changing the report.

```sh
python3 runners/measure/eval_rigor.py --attempts "$work/attempts.json" \
  --baseline-arm base --candidate-arm measured
python3 runners/measure/failure_autopsy.py --episodes "$work/attempts.json" \
  --baseline-arm base --candidate-arm measured
```

The [tournament runner](runners/tournament/runner.py) separates
`top_challenger_id` from `winner_id`. `top_challenger_id` is the
highest-ranked non-baseline challenger with at least one error-free held-out
attempt (or `null` when no challenger completed an error-free attempt); the
overall and category comparisons and paired failure analysis compare
`top_challenger_id` against `baseline_id`. `winner_id` is chosen from all
ranked finalists with at least one error-free held-out attempt, including the
baseline (preferring the baseline on ties, and returning `null` if every
attempt records an error), so a losing challenger is never crowned over a
higher-scoring baseline. Older reports without `top_challenger_id` may name
a challenger as `winner_id` even when it scored below the baseline or failed;
check that the arm has an error-free attempt before using an older report.

The commands compare the supplied IDs without selecting a new winner.
In the first result, `evaluation.overall.n_cases` counts shared cases.
Zero means there is no paired evidence. In the second, `regressions`
compares those two arms while `failures` covers all supplied attempts.

### Start or restart a local tournament

From the repository root, run the built-in racing simulation offline on
the CPU. The command prints the path to the new report.

```sh
cd runners
python3 -m tournament.cli race --adapter vrc --backend local \
  --workers 1 --repeats 1 --out-dir "$(mktemp -d)"
```

After an interruption, run the Python command again with a fresh output
directory. Each invocation starts both stages from scratch. Reusing a
directory can leave an older report visible until a new run overwrites it.
Neither the report nor `dead_ends.json` is a resume checkpoint.

## Report

Once a job is reported, or a model job waits for training approval, from
`platform/`:

```sh
mix uplift_factory.report 0cac79eb-fa62-41b4-8d93-85b1b9c93e0e
```

It reads the job's records, runs nothing, and needs neither the job queue nor
Ollama. It prints the project's title and customer, where the report is, as a
full path, the headline numbers, and, for every job, how many attempts its
measurements made, how many of them were retries, and what it cost, from its
attempts' and steps' own records. For a Skill job, also the split, how many
times its cases were revised, the verdict, where the selected Skill is and,
once it is built, where the customer's [package](#package) is, with the
archive's size and sha256. A run on the sample (`release-slug`, its workspaces
in a folder under `/tmp`):

```text
Project       release-slug (skill)
Title         Release slugs
Customer      Sample Co; Sam Sample, sam@example.com
Job           0cac79eb-fa62-41b4-8d93-85b1b9c93e0e, reported
Success       Given a release title, the agent replies with its release slug and nothing else.
Repeats       each case asked 3 times in every measurement
Split         12 working, 4 selection, 4 final cases, sha256 dad8f858c8f5aa7e1711cb8ab04c72cfea07f7cc52bbcb19e9cc43d73168c964
Revisions     0
Original      6 of 12 attempts (50.0%) at the final cases
Selected      Plain rewrite: 6 of 12 attempts (50.0%)
Difference    0 attempts, within chance (p = 1.000)
Regressions   none
Verdict       Inconclusive
Pass bar      80.0%, not met
Report        /private/tmp/tt-factory-1114/workspaces/release-slug/jobs/0cac79eb-fa62-41b4-8d93-85b1b9c93e0e/steps/88148afc-e216-4396-a1d6-c2669574fbe1/report.md
Skill         /private/tmp/tt-factory-1114/workspaces/release-slug/jobs/0cac79eb-fa62-41b4-8d93-85b1b9c93e0e/steps/fdf8ed77-ed81-4de4-9470-ae4f9114c527/rewrite/SKILL.md
Package       /private/tmp/tt-factory-1114/workspaces/release-slug/jobs/0cac79eb-fa62-41b4-8d93-85b1b9c93e0e/package/release-slug-0cac79eb.tar.gz
Archive       80076 bytes, sha256 e3dc050c1e7e2b681c1427a83b085bb2850848d556576009ca854e8f6cb0f154
Next          To change this Skill or improve it again, open a new job with fresh final cases: these final cases have been used.
Attempts      132, no retries
Cost          0 cents
```

For an eval job, where the report, the package and its wheel are:

```text
Project       support-triage (eval)
Title         Support triage
Customer      Sample Co; Sam Sample, sam@example.com
Job           27185d20-a550-4472-9880-29f8643b0389, reported
A pass        The reply is exactly the label the team gave the message, and nothing else.
Repeats       each case asked 3 times
Passed        31 of 33 attempts (93.9%)
Pass bar      90.0%, met
Report        ~/uplift-factory-workspaces/support-triage/jobs/27185d20-a550-4472-9880-29f8643b0389/steps/1ed2ba59-7baa-4d04-badd-2a89226a2551/report.md
Environment   ~/uplift-factory-workspaces/support-triage/jobs/27185d20-a550-4472-9880-29f8643b0389/steps/26102bd3-3cbf-4935-9056-8057b2e52b12/environment
Wheel         ~/uplift-factory-workspaces/support-triage/jobs/27185d20-a550-4472-9880-29f8643b0389/steps/26102bd3-3cbf-4935-9056-8057b2e52b12/dist/support_triage_eval-0.1.0-py3-none-any.whl
Attempts      33, no retries
Cost          0 cents
```

For an environment job, how many tasks are sound and how the baseline did, or
that no baseline ran because too few tasks are sound:

```text
Project       csv-dedupe (environment)
Title         CSV duplicates
Customer      Sample Co; Sam Sample, sam@example.com
Job           bab54756-d5c3-484c-b255-fd0a1adda598, reported
Coverage      Removing duplicate CSV rows: exact duplicates, duplicates by a named column, and duplicates that differ only by spaces.
Sound bar     a known-good solution scores at least 1.0, doing nothing less
Sound         3 of 3 tasks sound, 3 agreed
Repeats       each sound task attempted 3 times in its baseline
Baseline      1 of 9 attempts (11.1%) passed, one reply each, not an agent run
Report        ~/uplift-factory-workspaces/csv-dedupe/jobs/bab54756-d5c3-484c-b255-fd0a1adda598/steps/d5bb3260-ee93-463d-9f13-4d7f2ff46ece/report.md
Attempts      0, no retries
Cost          0 cents
```

For a model job, at its training approval stop:

```text
Project       expense-categories (model)
Title         Expense categories
Customer      Sample Co; Sam Sample, sam@example.com
Job           cdb43f19-6a0e-4766-ae45-a4de0548543e, awaiting training approval
Success       The small model files each expense line under the same category our finance team gives it, as often as the hosted model does.
Candidate     nemotron-3-nano:4b, from the weights nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16
Training bar  10.0% more, not yet measured
Replace bar   90.0%, not yet measured
Split         25 training cases, 11 held out
Before        29 of 33 attempts (87.9%) at the held-out cases
Reference     gpt-oss:120b, not measured: no reference model on this machine
Training      none has run; it waits for a person's approval
Report        ~/uplift-factory-workspaces/expense-categories/jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/d24dbdc2-7ce2-4a7a-9a2c-4ab1533c2697/report.md
Environment   ~/uplift-factory-workspaces/expense-categories/jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/bab55963-ce04-44aa-a24d-45e73e0707e6/environment
Settings      ~/uplift-factory-workspaces/expense-categories/jobs/cdb43f19-6a0e-4766-ae45-a4de0548543e/steps/d24dbdc2-7ce2-4a7a-9a2c-4ab1533c2697/plan/sft.toml
Loader        prime-rl's own loader accepts the settings
Attempts      33, no retries
Cost          0 cents
```

And once it is reported, the result after training and the adapter's files,
each with its size and sha256 (the Models toy's job):

```text
Project       toy-expense-categories (model)
Title         Expense categories
Customer      Sample Co; Sam Sample, sam@example.com
Job           3bcf2ffa-5841-459d-9217-b48590b74723, reported
Success       The small model files each expense line under the same category our finance team gives it, as often as the hosted model does.
Candidate     uplift/nemotron-3-nano-4b:bf16, from the weights nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16
Split         25 training cases, 11 held out
Before        27 of 33 attempts (81.8%) at the held-out cases
After         32 of 33 attempts (97.0%) at the held-out cases
Difference    +5 attempts, within chance (p = 0.074)
Training bar  10.0% more
Verdict       Inconclusive
Replace bar   90.0%, met
Training      10 steps on Apple M4 Max, 134.1 s; a local toy run, not a GPU run with prime-rl
Report        ~/uplift-factory-workspaces/toy-expense-categories/jobs/3bcf2ffa-5841-459d-9217-b48590b74723/steps/92809be3-bc0d-4fcb-9e23-352256ac49df/report.md
Adapter       ~/uplift-factory-workspaces/toy-expense-categories/jobs/3bcf2ffa-5841-459d-9217-b48590b74723/steps/cb06b35a-78b0-424b-9aa6-9d3e450488fc/adapter
File          adapter_config.json, 1293 bytes, sha256 b72f1883a28d82f9892c396980bc94401fc6bffcc6ec5da3332642d92960ccbf
File          adapter_model.safetensors, 40489912 bytes, sha256 82fab8032eb85d7156d2642069e4ccc993c2ef2ce80f24181af04e9ecb39062e
Attempts      66, no retries
Cost          0 cents
```

Any other job that is not reported yet is refused, saying which state it is in.
An environment job's soundness check runs Harbor's oracle and no-op trials as a
single step, while its baseline runs each `(task, repeat)` trial as its own
`Attempt` (see [Attempts and controls](#attempts-and-controls)).

## Package

Once a job in any of the six lines is reported, from `platform/`:

```sh
mix uplift_factory.package 0cac79eb-fa62-41b4-8d93-85b1b9c93e0e
```

It builds the job's package for its customer: one folder, and one `.tar.gz` of
it, in the job's own `package/` folder of the project's workspace, and records
the archive on the job's reporting step with its sha256, its size and the
project's customer as they are then. It needs neither the job queue nor
Ollama, runs no model, and sends nothing anywhere: handing the archive over is
a person's job. It prints where both are, the archive's sha256 and size, and
how many files it holds:

```text
Package       /private/tmp/tt-factory-1114/workspaces/release-slug/jobs/0cac79eb-fa62-41b4-8d93-85b1b9c93e0e/package/release-slug-0cac79eb.tar.gz
Folder        /private/tmp/tt-factory-1114/workspaces/release-slug/jobs/0cac79eb-fa62-41b4-8d93-85b1b9c93e0e/package/release-slug-0cac79eb
Sha256        e3dc050c1e7e2b681c1427a83b085bb2850848d556576009ca854e8f6cb0f154
Size          80076 bytes
Files         16
```

The archive unpacks into one folder and nothing else, named as the archive
without its extension (`<project>-<the job's id, first 8 characters>/`), so a
customer's Downloads folder gains one folder. Inside it, as the manifest's
schema fixes it:

```text
manifest.json      what the package holds and the result (uplift-package/1)
report.md          the customer's before-and-after report, as the final test wrote it
original/          the Skill as the customer gave it
selected/          the Skill the job selected; the original again when it was kept
cases/final/       the final cases with their right answers
rerun/README.md    how to repeat the final test, with its one command
rerun/...          the pinned measuring tool (runners/measure): measure.py,
                   one_reply.py, skill_tasks.py, pyproject.toml, uv.lock,
                   .python-version, and final_test.py
```

`manifest.json` holds, in this order: `schema` (`uplift-package/1`), `line`
(`skills`), the project's `title`, `job_id`, `created_at` (when the final test
finished), the agreed `success`, the `verdict` (`improved`, `inconclusive` or
`not_improved`), the final test's `summary` (the repeats, how many final cases,
both Skills' solved attempts, the difference, the p value, null when only the
original ran, the pass bar and whether it was met, how many regressions, and
the attempts and retries), each candidate at the
`selection` (its solved attempts, and whether it was refused or selected),
each final case's solved attempts in `cases`, the `setup` (the model, each tool
with its maker and version, the limits every attempt ran within with the
chance level, and the split's sizes and digest), and every other file's path,
sha256 and size in `files`, each path relative to the package's folder.

A package holds only the customer's own Skill, their final cases, their report
and public tools. Of the working and selection cases it holds only how many
there were and the split's digest; of the project's customer, only the title;
nothing of another customer, nothing of what the work cost this service, no
path, host or secret of this machine, and nothing of this service's own name
or code. The rerun's files are the
measuring tool's own sources, written so that their words fit both its uses,
the factory's measurements and the customer's rerun: its project is
`techtree-final-test`, and none of them names this service, its folders or
its modules. A package is refused, with the reason and leaving nothing
behind, when:

- the job has not reached its report;
- its package is already built: a job has one;
- any of its files names the workspaces folder, the runners folder or this
  user's home folder, as a Skill that quotes a path would;
- any of its files names this service: `uplift-factory`, `uplift_factory`,
  `UpliftFactory` or `Uplift Factory`, in any case;
- its files exceed the package limit. The Models limit is 64 MiB. Other lines use 5 MB.

The archive is the same, byte for byte, each time it is built from the same
job: its entries in order of path, each dated at the final test's finish,
owned by no one, with the same permissions, and the gzip header carries no
time. Its sha256 names the package.

Evals, Environments and Models use `uplift-package/2`. Each package carries
`report.md`, `rerun/README.md`, `rerun/test.json` and a manifest listing the
relative paths, sizes and hashes. The Evals package includes the reviewed
Verifiers source and wheel. The Environments package includes the sound
Harbor tasks and the pinned rerun for its recorded mode. If too few tasks
were sound, it explains the result and carries any tasks that passed.
The package checks the task files against the recorded soundness and
baseline fingerprints. Jobs without that proof need a new soundness check.
The Models package includes the trained adapter, training recipe and rows,
the held-out cases, and the scripts and settings for preparing both versions
and rerunning the test. Follow the package's rerun README for the required
local model files and tools. Models archives above the site's 5 MiB limit
need direct handover to the customer.

### What the Skills customer needs

The customer repeats the final test on their own computer with two programs
and nothing of ours but the package:

- Ollama, running on that computer, with the model the test used pulled
  (`ollama pull nemotron-3-nano:4b`);
- uv, which on its first run fetches Python 3.13 (uv's own build of it) and
  the 93 packages the lock pins for this computer (from PyPI), about 325 MB in
  uv's own folders;
- an internet connection for that first run only.

From the folder they unpacked it in, `cd <the package's folder>/rerun`, then
`uv run --frozen python final_test.py` (with `--ollama <its address>` when
Ollama is elsewhere), as its `rerun/README.md` says with the folder's name.
It asks the model once per final case, Skill and repeat, each within the
test's time limit and up to three tries, prints each case
beside ours, the totals, the chance test and the verdict by the agreed rule,
and writes every reply to `rerun/result.json`. It exits with 2 when Ollama is
not running or does not have the model, and with 1 when an attempt has no
result after three tries.

The handover was rehearsed by hand: the sample's package was unpacked into an
empty folder under `/tmp`, outside this repository and the workspaces, where it
made one folder, `release-slug-0cac79eb`, and nothing else; the command was run
in its `rerun/` with nothing of this machine's settings but a `PATH` holding uv
and the system's basic tools, and an empty home folder: uv fetched Python
3.13.16 and the 93 packages, and the 24 attempts took 31 seconds. The model's
answers vary, so the numbers moved a little, and the verdict held: the
original solved 4 of 12 attempts and the plain rewrite 6 of 12, Inconclusive,
as the job's own final test had read (6 and 6 of 12):

```text
Asking the model ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━ 24/24 0:00:31
Attempts solved at each final case
┏━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┓
┃               ┃               ┃               ┃        Plain ┃         Plain ┃
┃               ┃     Original, ┃     Original, ┃     rewrite, ┃      rewrite, ┃
┃ Case          ┃          ours ┃         yours ┃         ours ┃         yours ┃
┡━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━┩
│ bread-butter… │        0 of 3 │        0 of 3 │       0 of 3 │        0 of 3 │
│ getting-star… │        3 of 3 │        2 of 3 │       3 of 3 │        3 of 3 │
│ notes-and-qu… │        0 of 3 │        0 of 3 │       0 of 3 │        0 of 3 │
│ why-tests-fa… │        3 of 3 │        2 of 3 │       3 of 3 │        3 of 3 │
├───────────────┼───────────────┼───────────────┼──────────────┼───────────────┤
│ All           │       6 of 12 │       4 of 12 │      6 of 12 │       6 of 12 │
└───────────────┴───────────────┴───────────────┴──────────────┴───────────────┘
╭─────────────────────────────────── Result ───────────────────────────────────╮
│ Inconclusive on your computer; ours was inconclusive.                        │
│                                                                              │
│ A difference of 2 attempts or more, either way, would turn up by chance      │
│ about 48 in 100 times if the two Skills were equally good.                   │
│                                                                              │
│ Model nemotron-3-nano:4b, weights                                            │
│ sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754.     │
│ Every reply is in result.json.                                               │
╰──────────────────────────────────────────────────────────────────────────────╯
```

## Attempts and controls

A measuring step (the Skills line's baseline, selection, final test and
rerun, an eval's baseline and rerun, a model job's baseline) is made of
attempts: one for each
case, arm and repeat, each asked on its own by the pinned tool in its own
folder, as its own background job. Each attempt keeps its case set, case, arm
and repeat, what went in and how it was asked (each with its sha256), its
state (`queued`, `running`, `finished`, `cancelled`) and, once finished, its
outcome (`passed`, `failed` or `error`, with why), its reply, the model's
weights, the tokens the model reported, what it cost and when it started and
finished. A finished attempt never changes. The step's numbers, its chance
test and its report come from the attempts' records alone.

From `platform/`:

```sh
mix uplift_factory.attempts <job>   # every attempt, its state, outcome, score and cost, and the job's totals
mix uplift_factory.pause <job>      # what is running finishes; nothing new starts
mix uplift_factory.resume <job>     # queues what is still to run, and runs the job on
mix uplift_factory.cancel <job>     # stops the job for good, its running tool and every process it started with it
mix uplift_factory.retry <attempt>  # asks an attempt that ended in an error again
```

`pause`, `cancel` and `retry` only record, and can be given from another
terminal while a command follows the job. That command hears of it: after a
pause, it stops once what was running has finished and prints what to do next;
after a cancel, the running tool is stopped at once and the command says so.
`resume` follows the job again, as `agree` does, until it is paused, fails, is
cancelled or reaches its report.

A command killed while its tool runs, or a machine that shuts down then, leaves
that background job marked as running. Oban's Lifeline takes it
back and runs it again, but it can only go by time, across every queue: it
waits out the longest any factory job may run (SkillOpt's 12 hours with
`opus-5-5-xhigh`, the 30 seconds a stopped tool has to stop, and a minute
more), so it never runs a step twice at once. Until then `resume` keeps the
job waiting rather than starting a second copy of it. A revision step that
costs money and had begun asking its improver is not run again: it fails its
job, keeping what its record says it spent (see [Improver](#improver)).

An attempt whose tool fails three times (Oban's tries, with its backoff)
finishes with an `error` outcome, and its job pauses. The command following
it prints the attempt, why, and the two ways on:

```text
Paused        Nothing new starts until the job is resumed.
Error         working art-of-debugging, without_skill, repeat 1: verifiers wrote no report and printed nothing
Retry         mix uplift_factory.retry fe85dab7-8a77-46e4-a7dd-d38dba7ba47d
Next          mix uplift_factory.resume 9c57e973-6aeb-4450-b3d7-ec35d83b0a06
```

A retry is a new attempt at the same case, arm and repeat, with the same inputs
and settings, that names the one it replaces (`retry_of`); the step counts the
latest attempt there alone. Only the latest attempt, and only one that ended in
an error, can be retried: an attempt that passed or failed stands, so a retry
can never pick a measurement's results. Resuming without a retry leaves the
error in place, and the measurement cannot stand: the step fails, and its job
with it. Resuming never runs or pays for a finished attempt again.

Each attempt costs its prompt and completion tokens, as the model reported
them, at its model's price (`:factory_prices` in `platform/config/config.exs`,
cents per million tokens; the local model is priced at nothing, and a model
with no price stops the measurement before any attempt is made). Before it
starts, an attempt
holds the most it could cost (its prompt's bytes and 1,024 more at the prompt
price, and its whole token limit at the completion price) against its
project's spend cap, under a lock on the project's row, so attempts starting at
once, retries among them, never take more than the cap; when it finishes, its
cost takes the place of what it held.

A try that ends in an error after the model has answered spent its tokens all
the same: the tool writes its result with the tokens and the error, and the
attempt keeps them and their cost before Oban tries again. An attempt's tokens
and cost are so every try's together, an attempt that ends in an `error`
included, and its project's spend is what was spent. Each try runs only while
the cap still covers what the project has committed, this attempt's earlier
tries among it; otherwise the try fails without asking the model. A try stopped
at its time limit has no token counts to keep; the local model costs nothing.

The environment soundness check stays one step, running Harbor's oracle and
no-op trials across all tasks with every container read back from Docker; the
environment baseline runs each `(task, repeat)` trial as its own `Attempt`
(`runners/environment_check/attempt.py`), proving one networkless Docker
container per attempt with full pause, cancel and retry support.

### Spend cap

A project's spend cap is the most its steps and attempts may cost together, in
cents. It starts at nothing. An operator sets it, from `platform/`:

```sh
mix uplift_factory.spend_cap <project> <cents>
```

`<cents>` is a whole number of cents, zero or more. Setting the cap spends
nothing; it is only a limit. It is refused, and stays as it was, when it would
be below what the project has already committed: what its steps and attempts
have cost and what its unfinished steps (their allowances, a cancelled job's
among them) and running attempts hold, read under the lock on the project's
row that a costly step or
attempt takes as it starts. The command prints the project, the cap
before and after, and what is committed:

```text
Project       cap-check (skill)
Cap before    0 cents
Cap now       2500 cents
Committed     0 cents
```

Set the cap before agreeing a job whose revisions cost money. A revision is
queued with what the cap has free, up to its estimate (see
[Improver](#improver)); one whose allowance would not cover even one of its
requests is refused. A rewrite the cap refuses when the baseline finishes
holds the job at its baseline: the baseline's completion is tried again, three
times in all, and the rewrite goes ahead at the first try the cap covers.
Still refused at the last try, the job fails, its baseline saying the spend
cap does not cover even one of the step's requests, and the work needs a new
job.

## Layout

```text
platform/      The Phoenix/Ash application (platform/README.md)
  lib/uplift_factory/factory/                   Projects, jobs, steps, attempts, artifacts, and all six lines' steps (Skills, Evals, Environments, Models, Forecasting, Model Climb) plus OrderBridge, SkillTrace, Package, CustomerPackage
  lib/uplift_factory/runner/                    Runs a pinned tool as an operating-system process
  lib/mix/tasks/uplift_factory.skill_check.ex   The operator commands
  lib/mix/tasks/uplift_factory.eval_check.ex
  lib/mix/tasks/uplift_factory.environment_check.ex
  lib/mix/tasks/uplift_factory.model_check.ex
  lib/mix/tasks/uplift_factory.forecast_check.ex
  lib/mix/tasks/uplift_factory.model_climb_check.ex
  lib/mix/tasks/uplift_factory.emit_proof.ex
  lib/mix/tasks/uplift_factory.spend_cap.ex
  lib/mix/tasks/uplift_factory.agree.ex
  lib/mix/tasks/uplift_factory.approve_training.ex
  lib/mix/tasks/uplift_factory.revise_cases.ex
  lib/mix/tasks/uplift_factory.review.ex
  lib/mix/tasks/uplift_factory.supply_tasks.ex
  lib/mix/tasks/uplift_factory.eval_prime_rl.ex
  lib/mix/tasks/uplift_factory.rerun.ex
  lib/mix/tasks/uplift_factory.report.ex
  lib/mix/tasks/uplift_factory.package.ex
  lib/mix/tasks/uplift_factory.attempts.ex
  lib/mix/tasks/uplift_factory.pause.ex
  lib/mix/tasks/uplift_factory.resume.ex
  lib/mix/tasks/uplift_factory.cancel.ex
  lib/mix/tasks/uplift_factory.retry.ex
  lib/mix/tasks/uplift_factory.toy.ex           Each line's public sample, from its intake to its report
runners/       One pinned uv environment for each tool
  skill_evaluator/                              SkillEvaluator 1.3.1 (`run_check.py`: offline quality-check, harness-check, pii-scan)
  measure/                                      Verifiers 0.5.0, with the cases, scorer and harness every measurement shares: which models Ollama serves, a Skill job's scoring check, one attempt at one case, one attempt of an eval's rerun through Verifiers' own run command, and the final test a Skills package's customer repeats (`final_test.py`, with Rich)
  skill_improvement/                            SkillOpt (main, dc0b5e6) and Anthropic SDK 2.13.0, with the working cases as its environment, and the plain rewrite
  eval_build/                                   Verifiers 0.5.0 and Hatchling 1.33.0: an eval's case check and its package build, and a model job's qualification
  environment_check/                            Harbor 0.28.0 + AutoFA 0.1.0: an environment's source check, the check of its supplied tasks, its soundness check and its per-attempt baseline, in the no-network Docker environment
  training_plan/                                prime-rl v0.12.0's configuration package (prime-rl-configs, commit 0c846e03), Verifiers 0.5.0, Transformers 5.26.0, renderers 0.3.0 and Hugging Face datasets: offline `SFTConfig`, `RLConfig`, and `EvalConfig` checks
  model_training/                               TRL 1.19.0, PEFT 0.22.0, Transformers 5.26.0 and PyTorch 2.15.0: a model job's local training on this Mac's GPU, and serving its weights and trained model through Ollama, with the weights' pinned revision
  forecasting/                                  Commercial license gate (`chronos-3-*`, `statsforecast-*`, `classical/*`), anti-leakage intake check, causal walk-forward CRPS / WQL / MASE & DM-HLN/HAC evaluator, offline customer rerun
  model_climb/                                  Pre-GPU soundness & leakage preflight (`deltaleague` / `huggingface`), built-in `recipes/`, paired bootstrap & RFC 8785 + Ed25519 proof/catalog emitter (`techtree.model-climb.proof.v1alpha1`)
  colab_gpu/                                    Google Colab CLI GPU lifecycle runner: ephemeral `L4`/`G4`/`A100`/`H100` `prime-rl v0.12.0` SFT/RL (`adamw`/`muon`) training and vLLM evals (with `autofa`), `chronos-forecasting 3.0.0` + `statsforecast 2.1.1` conformal forecasting, and Model-Climb GPU runners with guaranteed `colab stop` and measured CU usage
samples/       Public sample material the toys run on (samples/README.md)
cli/           The `regents uplift-factory` command descriptions (cli/README.md)
contracts/     An optional Foundry workspace, empty
plugins/       Standalone runtime plugin packages (`nemo-relay-cloak-shield/`)
skills/        Every agent skill Regent writes; regent-workflow is the entry point
security/      The shared libraries and the security fixes every Regent site carries
scripts/       Release, deploy and check helpers
docs/          Plans and references from ash-template
```

The other lines' code is added with the first step that needs it.

## Libraries

Off the shelf wherever one exists. This repository never rebuilds an
evaluator, a trainer, a task format, an agent runtime, a job queue or a
process supervisor.

[docs/tools.md](docs/tools.md) lists every third-party open tool and library
the factory runs or names, with its maker, license, the version pinned, where
the pin lives, the service it serves and whether it runs here.

| Library | Maker | Job here | In use |
| --- | --- | --- | --- |
| [Ash](https://hexdocs.pm/ash) and [AshPostgres](https://hexdocs.pm/ash_postgres) | Ash Framework | Projects, jobs, steps, attempts and artifacts, who may change them, a job's totals and the spend cap check under a row lock | Yes |
| [AshStateMachine](https://hexdocs.pm/ash_state_machine) | Ash Framework | Which step a job may move to next, and an attempt's state | Yes |
| [AshOban](https://hexdocs.pm/ash_oban) and [Oban](https://hexdocs.pm/oban) | Ash Framework, Oban | Runs each step and each attempt as a background job: one at a time, three tries, never queued twice, held back while its job is paused, cancelled with its job; tells a following command, on any machine, when its job moves on | Yes |
| [MuonTrap](https://hexdocs.pm/muontrap) | Frank Hunleth | Runs each tool with a time limit and stops it when the job running it stops | Yes |
| `sandbox-exec` | Apple (macOS) | Keeps each tool off the network, or on this machine's own addresses only, and inside the workspaces to its own folder and the files its step names | Yes |
| [uv](https://docs.astral.sh/uv/) | Astral | Installs each tool's pinned Python environment and runs it offline | Yes |
| [SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) | NVIDIA | Checks a Skill's quality, harness compatibility, and offline PII safety before any run (`run_check.py`) | Yes, 1.3.1 (Apache-2.0) |
| [SkillOpt](https://github.com/microsoft/SkillOpt) | Microsoft | Proposes changes to a Skill's instructions from scored attempts, and keeps a change only when it scores better: the Skill's improvement | Yes, main at dc0b5e6 (MIT) |
| [Verifiers](https://github.com/PrimeIntellect-ai/verifiers) | Prime Intellect | Defines tasks, runs them and scores them: the Skill's scoring check, baseline, selection, final test and rerun; an eval's environment package, its model-free check, its baseline and, with its own run command, its rerun | Yes, 0.5.0 |
| [Rich](https://github.com/Textualize/rich) | Textualize | Prints the progress, the table and the verdict of the final test a Skills package's customer repeats | Yes, 15.0.0 (MIT) |
| [Hatchling](https://hatch.pypa.io) | PyPA | Builds an eval's environment package into a wheel, as the package's own build backend | Yes, 1.33.0 |
| [Ollama](https://ollama.com) | Ollama | Serves the model on the same machine, free and with no key | Yes |
| [Nemotron 3 Nano 4B](https://ollama.com/library/nemotron-3-nano) | NVIDIA | The small open model every Skill step and eval baseline runs on, for both of SkillOpt's parts too (NVIDIA Open Model License); its weights' digest is kept with each step. Its Hugging Face weights, `nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16`, are what a training plan names and the local training starts from, fetched once at a pinned revision and served here as they are, as `uplift/nemotron-3-nano-4b:bf16`: the Models toy's candidate | Yes |
| [prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) | Prime Intellect | Its configuration package (`prime-rl-configs`, from the v0.12.0 release commit 0c846e03, Apache-2.0) checks training (`SFTConfig`, `RLConfig`) and eval (`EvalConfig`) plans offline; `runners/colab_gpu/` runs `prime-rl` SFT/RL training (`adamw` / `muon`) and vLLM evals on ephemeral Google Colab NVIDIA GPUs | Yes, v0.12.0 (configs offline + Colab GPU runner) |
| [TRL](https://github.com/huggingface/trl) and [PEFT](https://github.com/huggingface/peft) | Hugging Face | A model job's local training: supervised fine-tuning of a LoRA adapter on the plan's settings and training rows, on this Mac's GPU, with Transformers 5.26.0, Accelerate 1.16.0 and PyTorch 2.15.0 under them ([Model training](#model-training)) | Yes, TRL 1.19.0 and PEFT 0.22.0 (Apache-2.0) |
| [renderers](https://pypi.org/project/renderers/) | Prime Intellect | The chat formats prime-rl's settings name; its newest release, which prime-rl v0.12.0's loader accepts | Yes, 0.3.0 (Apache-2.0) |
| [Hugging Face datasets](https://github.com/huggingface/datasets) | Hugging Face | Reads a training plan's rows back as prime-rl's trainer does | Yes, 5.2.0 (Apache-2.0) |
| [Harbor](https://github.com/harbor-framework/harbor) | The makers of Terminal-Bench | The task format of the Environments line, its loader, its trial runner, its oracle and no-op agents and each task's own check, with its local Docker environment through its plug-in point for environments, every container's network off ([why](#what-does-not-run)) (Apache-2.0) | Yes, 0.28.0 |
| [chronos-forecasting](https://github.com/amazon-science/chronos-forecasting) and [statsforecast](https://github.com/Nixtla/statsforecast) | Amazon Science, Nixtla | Commercial-licensed foundation and statistical forecasting runners (`amazon/chronos-3-*`, `nixtla/statsforecast-*`) with causal split-conformal calibration on Colab GPUs | Yes, `chronos-forecasting 3.0.0`, `statsforecast 2.1.1` (Apache-2.0) |
| [AutoFA](https://github.com/NVIDIA) | NVIDIA | Non-oracle cheating and rollout anomaly screening across environment soundness and `prime-rl` eval rollouts (`autofa 0.1.0`) | Yes, 0.1.0 |
| [Docker Desktop](https://docs.docker.com/desktop/) | Docker | Runs each task's container, with no network, from an image already on the machine | Yes, Engine 29.9.2 |
| [Skill2Env](https://github.com/NVlabs/Skill2Env) | NVIDIA | Generates tasks from a Skill | No: needs Linux, a Codex login and the internet ([why](#what-does-not-run)) |
| [Repo2RLEnv](https://github.com/huggingface/Repo2RLEnv) | Hugging Face | Generates tasks from a repository and its past fixes | No: its containers run on Docker's default network ([why](#what-does-not-run)) |

## Customer material

- Customer examples, repositories, traces, keys and results never enter git.
  Each project keeps them in its own workspace folder outside this checkout:
  `UPLIFT_FACTORY_WORKSPACES/<project>`, which is `~/uplift-factory-workspaces`
  when the setting is unset. `.gitignore` also leaves out `projects/`, `runs/`
  and `uplift-factory-workspaces/`, should one be made in here.
- The toys run only on the public material under `samples/`.
- A tool sees `PATH`, `HOME` and the settings its step names, nothing else of
  the server's environment. No step names a key yet.
- A tool runs inside macOS's sandbox, which refuses it the network. A step that
  talks to the model on the same machine may reach only this machine's own
  addresses; a step that runs tasks, those and Docker's own socket, and every
  container it starts has no network. Inside the workspaces it reads and
  writes its own folder and reads only what its step names (an attempt, its
  case set and its Skill); the sandbox refuses it everything else there,
  another job's material, another step's output and the cases it is not
  given among it. Nothing a tool does leaves the machine, and the factory's
  steps run only on macOS.
- An agreement on what success means, once recorded, never changes, and the
  cases it names are copied into the job's workspace. An eval's cases are
  copied in when its job opens, and its package is built in the job's
  workspace and never published. An environment's Skill or repository folder,
  and each supply of its tasks, is copied in the same way; a folder holding a
  file that keeps a secret is refused before anything is copied. A Skill job's
  cases are split once, when its success is agreed: the baseline, the plain
  rewrite and SkillOpt are given the working cases alone, the selection the
  selection cases, and the final cases reach only the one final test. A model job's cases are split once, when its success is
  agreed; the training environment and the training plan are given the
  training cases alone, the training the plan alone, and the held-out cases
  reach only the baseline and the final test.
- Reports are kept with every path relative to the workspace, so a report can
  leave the machine without naming its folders.
- A Skills job's [package](#package) is what is built to leave the machine:
  only the customer's own Skill, their final cases, their report and public
  tools, never a working or selection case or another customer's material. A
  package whose files name the workspaces, the runners or this user's home
  folder is refused. Of the project's customer, only the title goes into it;
  the company, contact, email and account stay in the database.
- A step that costs money must say what it expects to cost, and is queued
  with an allowance: what its project's spend cap has free beyond what the
  project has spent and what its unfinished steps and running attempts may
  still spend, never more than its estimate, and only when that covers one of
  its requests; its tool sends no request that could take it past the
  allowance. An attempt starts only while the cap covers the most it could
  cost, at its model's price. The cap starts at nothing, and an operator sets it
  (`mix uplift_factory.spend_cap`), never below what the project has
  committed. Only a Skill job's revisions by a hosted improver cost money (the
  local model, and a model trained from it here, are priced at nothing); a
  model job trains on this Mac, at no cost, and a costly step queued for it is
  refused.

## Rules

- Python, managed with `uv`, each tool pinned to exact wheels by sha256.
- One changed thing per comparison. Everything else is pinned and recorded.
- No step before the final test reads a final case, no improvement reads a
  selection case, a job's final cases are measured once, and nothing that
  prepares or runs training reads a model job's held-out cases.
- Results from our own runs are a Techtree-run evaluation, not an independent
  audit, and every report says so.

## Checks

`make check` runs every component's check in turn, ending with the plugin and runner
checks (`make check-plugins`); the [platform README](platform/README.md#checks) explains
the platform's. It needs `gh auth login` once, `uv` and ripgrep (`rg`).

The runner checks run offline against two Python environments, so a fresh checkout
syncs them once: `uv sync --frozen --project runners/environment_check` and
`uv sync --frozen --project runners/skill_evaluator`. Two of them read a sibling
repository, found in the nearest enclosing `repos/` folder: the Cloak conformance check
is skipped, and says so, without a `cloak` checkout there, and
`platform/scripts/verify_invariants.exs` stops without a `regents-cli` checkout there.

`make toys` runs each line's public sample from its intake to its report with
the real tools ([Toys](#toys)).

`make release` runs the checks on the committed tree, then builds and starts
the release image; see [Release](platform/README.md#release). Nothing of the
factory is deployed.

## Shared dependencies

The platform takes its shared libraries from three Regent repositories, each
pinned to one commit in `platform/mix.exs`: `design-system` (the shared UI),
`elixir-utils` (Privy verification, agent access, formatting and lint checks)
and `regents/identity` (the shared profile domain served at `/api/v1/profile`).
`security/required-fixes.json` lists the shared libraries, where each must come
from, and the security fixes every Regent site must carry. `make check` fails when
a library is not pinned to an inspectable commit of its repository or lacks a fix. The
[platform README](platform/README.md#shared-dependencies) explains both.

## License

MIT, see [LICENSE](LICENSE). Vendored dependencies retain their own licenses.
