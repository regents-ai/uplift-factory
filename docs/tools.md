# Tools

Every third-party open tool and library the factory runs or names, verified
against the pinned `runners/*/pyproject.toml`, `uv.lock`, and `platform/mix.lock`
files through 8 December 2026. Each tool the factory runs is pinned in its own
uv project under `runners/`, every wheel by sha256 in that project's `uv.lock`,
and runs with `uv run --frozen --offline`. A row that says a tool does not run
gives the reason in a line; [What does not run](../README.md#what-does-not-run)
in the README has the evidence. Claude Code, which SkillEvaluator's `evaluate`
can also install, and macOS's `sandbox-exec`, which keeps every tool off the
network, are not open source and are not listed.

## Lines

| Tool | Maker | Source | License | Version | Pin location | Service | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SkillEvaluator | NVIDIA | [NVIDIA/SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) | Apache-2.0 | 1.3.1 | `runners/skill_evaluator/pyproject.toml` and `uv.lock`; `runners/skill_evaluator/run_check.py`; `platform/lib/uplift_factory/factory/skill_check.ex` | Skills | Runs: offline `quality-check`, `harness-check`, and `pii-scan` (`--no-llm-verify`) with `network: :none`. Its `evaluate` and `validate` do not run |
| SkillOpt | Microsoft | [microsoft/SkillOpt](https://github.com/microsoft/SkillOpt) | MIT | main at `dc0b5e6` (23 Nov 2026), which calls itself 0.2.0 | `runners/skill_improvement/pyproject.toml` (the commit's source archive) and `uv.lock` (its sha256); the label `0.2.0+dc0b5e6` in `platform/lib/uplift_factory/factory/improvement.ex` | Skills | Runs. Its 0.2.0 release leaves out the prompt files its optimiser reads |
| Anthropic Python SDK | Anthropic | [anthropics/anthropic-sdk-python](https://github.com/anthropics/anthropic-sdk-python) | Apache-2.0 | 2.13.0 | `runners/skill_improvement/pyproject.toml` and `uv.lock` | Skills | Runs only for a job whose improver is Anthropic's, a hosted model that costs money |
| Verifiers | Prime Intellect | [PrimeIntellect-ai/verifiers](https://github.com/PrimeIntellect-ai/verifiers) | MIT | 0.5.0 | `runners/measure`, `runners/eval_build` and `runners/training_plan`, each `pyproject.toml` and `uv.lock` | Skills, Evals, Models | Runs across all measurement, build, and `prime-rl v0.12.0` config checks |
| Rich | Textualize | [Textualize/rich](https://github.com/Textualize/rich) | MIT | 15.0.0 | `runners/measure/pyproject.toml` and `uv.lock` | Skills | Runs: prints the final test a package's customer repeats |
| Hatchling | PyPA | [pypa/hatch](https://github.com/pypa/hatch) | MIT | 1.33.0 | `runners/eval_build/pyproject.toml` and `uv.lock` | Evals | Runs: builds an eval's package into a wheel |
| prime-rl settings (`prime-rl-configs`) | Prime Intellect | [PrimeIntellect-ai/prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) | Apache-2.0 | v0.12.0, release commit `0c846e03` | `runners/training_plan/pyproject.toml` (the commit's source archive) and `uv.lock`; `PRIME_RL` in `runners/training_plan/plan.py` and `eval_plan.py` | Models, Evals | Runs: its `SFTConfig`, `RLConfig` (`adamw`/`muon`, FP32 LoRA defaults), and `EvalConfig` loaders check training and eval plans offline |
| prime-rl training, eval & Skills loop (Colab GPU) | Prime Intellect / Techtree | [PrimeIntellect-ai/prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) | Apache-2.0 | v0.12.0 (`0c846e03`) | `runners/colab_gpu/` (`train_prime_rl.py`, `run_prime_rl_eval.py`, `skills_loop.py`, `generate_env.py`, `train_nullspace_rlvr.py`, `pack_arch_bundle.py`, `session.py`, `_dns_shim/sitecustomize.py`); `UpliftFactory.Runner.Colab`, `SkillColab`, `TrainingGpu`, `EvalPrimeRl`, `TaskGeneration`, `ModelClimbGpu` | Skills, Models, Evals, Environments, Forecasting, Model Climb | Runs: verified live on ephemeral Google Colab GPUs in the `:factory_gpu` Oban queue, including live T4 `SkillColab` end-to-end delivery (`af5c7675`), L4 `prime-rl` eval & SFT, and Model-Climb CU hard-brake runs; local Mac training with TRL/PEFT remains the free default |
| renderers | Prime Intellect | [PrimeIntellect-ai/renderers](https://github.com/PrimeIntellect-ai/renderers) | Apache-2.0 | 0.3.0 | `runners/training_plan/pyproject.toml` and `uv.lock` | Models | Runs: the chat format a training plan names |
| prime-pydantic-config | Prime Intellect | [PrimeIntellect-ai/pydantic-config](https://github.com/PrimeIntellect-ai/pydantic-config) | Apache-2.0 | 0.4.3 | `runners/training_plan/pyproject.toml` and `uv.lock` | Models, Evals | Runs: prime-rl's loader parses the settings with it |
| Pydantic | Pydantic | [pydantic/pydantic](https://github.com/pydantic/pydantic) | MIT | 2.14.4 | `runners/training_plan/pyproject.toml` and `uv.lock` | Models, Evals | Runs |
| Transformers | Hugging Face | [huggingface/transformers](https://github.com/huggingface/transformers) | Apache-2.0 | 5.26.0 | `runners/training_plan` and `runners/model_training`, each `pyproject.toml` and `uv.lock` | Models | Runs across both `runners/training_plan` and local `runners/model_training` |
| Hugging Face datasets | Hugging Face | [huggingface/datasets](https://github.com/huggingface/datasets) | Apache-2.0 | 5.2.0 | `runners/training_plan` and `runners/model_training`, each `pyproject.toml` and `uv.lock` | Models | Runs: reads a plan's rows back as prime-rl's trainer does, and holds the local training's rows |
| TRL | Hugging Face | [huggingface/trl](https://github.com/huggingface/trl) | Apache-2.0 | 1.19.0 | `runners/model_training/pyproject.toml` and `uv.lock`; `platform/lib/uplift_factory/factory/training.ex` | Models | Runs: local supervised fine-tuning on the Mac's own GPU |
| PEFT | Hugging Face | [huggingface/peft](https://github.com/huggingface/peft) | Apache-2.0 | 0.22.0 | `runners/model_training/pyproject.toml` and `uv.lock` | Models | Runs: the LoRA adapter the local training trains, the job's deliverable |
| Accelerate | Hugging Face | [huggingface/accelerate](https://github.com/huggingface/accelerate) | Apache-2.0 | 1.16.0 | `runners/model_training/pyproject.toml` and `uv.lock` | Models | Runs: TRL's trainer places the local training on the Mac's GPU with it |
| huggingface_hub | Hugging Face | [huggingface/huggingface_hub](https://github.com/huggingface/huggingface_hub) | Apache-2.0 | 2.4.0 | `runners/model_training/pyproject.toml` and `uv.lock`; the weights' revision in `runners/model_training/weights.py` | Models | Runs: `hf download` fetches the pinned weights once, in the set-up, and a job finds them in this machine's cache, offline |
| Harbor | Harbor Framework, the makers of Terminal-Bench | [harbor-framework/harbor](https://github.com/harbor-framework/harbor) | Apache-2.0 | 0.28.0 | `runners/environment_check/pyproject.toml` and `uv.lock`; `HARBOR` in `runners/environment_check/no_network_docker.py`; `task_check.ex`, `soundness.ex`, `environment_baseline.ex` | Environments | Runs: task loader, trial runner, oracle/no-op soundness, per-attempt AshOban baselines (native OpenAI `tools=[...]` for `Qwen4` and legacy text mode), and HF `OpenEnv` export in the factory's own no-network Docker environment |
| AutoFA | NVIDIA | [NVIDIA](https://github.com/NVIDIA) | Apache-2.0 | 0.1.0 | `runners/environment_check/autofa_preflight.py`, `runners/colab_gpu/run_prime_rl_eval.py` | Environments, Evals | Runs: non-oracle cheating and rollout anomaly screening receipts |
| chronos-forecasting & statsforecast | Amazon Science, Nixtla | [amazon-science/chronos-forecasting](https://github.com/amazon-science/chronos-forecasting), [Nixtla/statsforecast](https://github.com/Nixtla/statsforecast) | Apache-2.0 | `chronos-forecasting 3.0.0`, `statsforecast 2.1.1` | `runners/forecasting/`, `runners/colab_gpu/` | Forecasting | Runs: fail-closed commercial-licensed foundation & statistical walk-forward forecasting (`amazon/chronos-3-*`, `classical/*`) with causal split-conformal calibration and DM-HLN/HAC significance |
| Terminus-2 | Harbor Framework | [harbor-framework/harbor](https://github.com/harbor-framework/harbor) | Apache-2.0 | part of Harbor 0.28.0 | none | Environments | Does not run: installs tmux in the task's container over the network |
| Skill2Env | NVIDIA (NVlabs) | [NVlabs/Skill2Env](https://github.com/NVlabs/Skill2Env) | Apache-2.0 | none (read at 0.3.0, main `78a8d25`) | none | Environments | Does not run: needs Linux, a Codex login and the internet |
| Repo2RLEnv (upstream container runner) | Hugging Face | [huggingface/Repo2RLEnv](https://github.com/huggingface/Repo2RLEnv) | Apache-2.0 | none (read at 0.9.6, main `4bbee55`) | none (deterministic git-history commit mining with `.git` stripping implemented offline in `runners/colab_gpu/generate_env.py`) | Environments | Upstream Docker runner does not run (uses default network & pulls images); offline `.git`-stripped commit mining into no-network Harbor tasks runs |
| OpenShell / NemoClaw policy serving | NVIDIA | [NVIDIA/NemoClaw](https://github.com/NVIDIA/NemoClaw) | Apache-2.0 | `serve/openshell_policy.yaml` + `serve/nemoclaw_run.sh` | `platform/lib/uplift_factory/factory/model_serving.ex` | Models | Runs: emits Z3-verified Landlock/loopback/deny-egress OpenShell serving policy and hardened launch script in `uplift-package/2` `:model` packages |
| Codex CLI | OpenAI | [openai/codex](https://github.com/openai/codex) | Apache-2.0 | none | none | Skills, Environments | Does not run: requires hosted login/key at runtime |
| OpenCode | Anomaly (the SST team) | [anomalyco/opencode](https://github.com/anomalyco/opencode) | MIT | none | none | Skills | Does not run: requires hosted model provider key at runtime |
| PyTorch | PyTorch Foundation | [pytorch/pytorch](https://github.com/pytorch/pytorch) | BSD-3-Clause | 2.15.0 | `runners/model_training/pyproject.toml` and `uv.lock` | Models | Runs: local training on Apple Silicon MPS |

## Models & Ecosystem Companions

| Tool | Maker | Source | License | Version | Pin location | Service | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Ollama | Ollama | [ollama/ollama](https://github.com/ollama/ollama) | MIT | 0.40.16 on this machine; not pinned | this machine; `platform/config/config.exs` (`:factory_ollama`) | Skills, Evals, Environments, Models | Runs: serves local open models free with no key and builds trained models via `runners/model_training/serve.py` |
| Nemotron 3 Nano 4B | NVIDIA | [nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16](https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16) | NVIDIA Open Model License | `nemotron-3-nano:4b` on Ollama; HF revision `dfaf35de3e30f1867dd8dbc38a7fc9fb52d3914f` | `platform/config/config.exs`; `runners/model_training/weights.py` | Skills, Evals, Environments, Models, Model Climb | Runs: local baseline/final-test measurement (verified live in `af5c7675`) and Models toy starting weights |
| Qwen4-35B-A3B | Qwen | Hugging Face / Campaign 12 evals | Apache-2.0 | Campaign 12 evals & native OpenAI tool calling | `runners/environment_check/multi_turn.py`, Techtree Campaign 12 evals | Skills, Evals, Environments | Verified in Campaign 12 (`Qwen4-35B-A3B`) evals and native OpenAI `tools=[...]` environment harness (`fdd1ec33`) |
| Yukon (`mlx.fast`) | Regents / Techtree | Companion benchmark solver | — | Yukon `mlx.fast` integration | Companion Yukon solver ecosystem | Model Climb / Evals | Verified companion integration (`mlx.fast`) |
| Fileverse (`regent-fileverse-api v2`) | Fileverse / Regents | Private Flycast 6PN sidecar (`http://regent-fileverse-api.flycast`, `fdaa:4c:ea45:0:1::3f`) | — | `v2` (`0` public Fly IPs, `RAW_APIKEY_LEAKS=0`, external `NXDOMAIN`) | `regents-sh-web` private Flycast 6PN delivery | Skills / Techtree delivery | Verified live: publishes initial Skill inputs and final uplift outputs as end-to-end encrypted `https://docs.fileverse.io/...` dDocs |
| `regents-cli` | Regents | [regents-ai/regents-cli](https://github.com/regents-ai/regents-cli) | MIT | `2.0.2` (`41` live Techtree MCP tools, zero `--input -`) | PyPI `regents-cli` | All Regent sites / Techtree | Published; see [cli/README.md](../cli/README.md) |
| Regents Cloak | Regents | Sibling focus product | — | `0.9.3 Beta` | Companion product ([regents.sh/techtree](https://regents.sh/techtree)) | Privacy / Cloak-Shield ecosystem | Sibling focus product alongside `plugins/nemo-relay-cloak-shield/` |

## Machine

| Tool | Maker | Source | License | Version | Pin location | Service | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| uv | Astral | [astral-sh/uv](https://github.com/astral-sh/uv) | MIT or Apache-2.0 | 0.13.4 on this machine; not pinned | this machine | All six lines | Runs: installs each runner's pinned environment and runs it offline |
| Docker Engine | Docker (the Moby project) | [moby/moby](https://github.com/moby/moby) | Apache-2.0 | 29.9.2 on this machine, through Docker Desktop; not pinned | this machine | Environments | Runs: each task's container, with no network |
| `python:3.13-slim` | Docker Official Images | [docker-library/python](https://github.com/docker-library/python) | MIT for the packaging; the image's contents under their own licenses | `python@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90` | `samples/environments/csv-dedupe/tasks/*/task.toml` | Environments | Runs: the sample tasks' image, pulled once by digest before a job |

## Engine

The factory's own engine. These follow the shared package baseline that
ash-template owns ([dependency-baseline.md](dependency-baseline.md)), so they
move with it, never on their own here.

| Tool | Maker | Source | License | Version | Pin location | Service | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Ash | Ash Framework | [ash-project/ash](https://github.com/ash-project/ash) | MIT | 3.39.2 | `platform/mix.lock` | All six lines | Runs: projects, jobs, steps, attempts and artifacts |
| AshPostgres | Ash Framework | [ash-project/ash_postgres](https://github.com/ash-project/ash_postgres) | MIT | `v2.16.0` (`e36aa20`) | `platform/mix.exs` and `platform/mix.lock` | All six lines | Runs |
| AshSql | Ash Framework | [ash-project/ash_sql](https://github.com/ash-project/ash_sql) | MIT | 0.9.1 | `platform/mix.lock` | All six lines | Runs |
| AshStateMachine | Ash Framework | [ash-project/ash_state_machine](https://github.com/ash-project/ash_state_machine) | MIT | 0.3.1 | `platform/mix.lock` | All six lines | Runs: a job's and an attempt's states |
| AshOban | Ash Framework | [ash-project/ash_oban](https://github.com/ash-project/ash_oban) | MIT | 0.10.3 | `platform/mix.lock` | All six lines | Runs: each step and attempt as a background job |
| Oban | Oban | [oban-bg/oban](https://github.com/oban-bg/oban) | Apache-2.0 | 2.24.2 | `platform/mix.lock` | All six lines | Runs |
| MuonTrap | Frank Hunleth | [fhunleth/muontrap](https://github.com/fhunleth/muontrap) | Apache-2.0 | 2.0.1 | `platform/mix.lock` | All six lines | Runs: each tool's time limit and stopping |
