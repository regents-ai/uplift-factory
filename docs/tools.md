# Tools

Every third-party open tool and library the factory runs or names, checked
against each project's own GitHub and PyPI pages on 24 November 2026. Each tool
the factory runs is pinned in its own uv project under `runners/`, every wheel
by sha256 in that project's `uv.lock`, and runs with `uv run --frozen
--offline`. A row that says a tool does not run gives the reason in a line;
[What does not run](../README.md#what-does-not-run) in the README has the
evidence. Claude Code, which SkillEvaluator's `evaluate` can also install, and
macOS's `sandbox-exec`, which keeps every tool off the network, are not open
source and are not listed.

## Lines

| Tool | Maker | Source | License | Version | Pin location | Service | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| SkillEvaluator | NVIDIA | [NVIDIA/SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) | Apache-2.0 | 1.2.0 | `runners/skill_evaluator/pyproject.toml` and `uv.lock`; the step's tool in `platform/lib/uplift_factory/factory/skill_check.ex` | Skills | Runs: its quality check, offline. Its `evaluate` and `validate` do not run: the first needs a model provider's key and coding agents in containers, the second downloads its scanners |
| SkillOpt | Microsoft | [microsoft/SkillOpt](https://github.com/microsoft/SkillOpt) | MIT | main at `dc0b5e6` (23 Nov 2026), which calls itself 0.2.0 | `runners/skill_improvement/pyproject.toml` (the commit's source archive) and `uv.lock` (its sha256); the label `0.2.0+dc0b5e6` in `platform/lib/uplift_factory/factory/improvement.ex` | Skills | Runs. Its 0.2.0 release, still its latest, leaves out the prompt files its optimiser reads |
| Anthropic Python SDK | Anthropic | [anthropics/anthropic-sdk-python](https://github.com/anthropics/anthropic-sdk-python) | Apache-2.0 | 2.13.0 | `runners/skill_improvement/pyproject.toml` and `uv.lock` (also in the other runners' `uv.lock` files, as Verifiers' dependency) | Skills | Runs only for a job whose improver is Anthropic's, a hosted model that costs money; tests use a local stand-in |
| Verifiers | Prime Intellect | [PrimeIntellect-ai/verifiers](https://github.com/PrimeIntellect-ai/verifiers) | MIT | 0.4.1 | `runners/measure`, `runners/eval_build` and `runners/training_plan`, each `pyproject.toml` and `uv.lock` | Skills, Evals, Models | Runs across all measurement, build, and `prime-rl v0.11.0` config checks |
| Rich | Textualize | [Textualize/rich](https://github.com/Textualize/rich) | MIT | 15.0.0 | `runners/measure/pyproject.toml` and `uv.lock` | Skills | Runs: prints the final test a package's customer repeats |
| Hatchling | PyPA | [pypa/hatch](https://github.com/pypa/hatch) | MIT | 1.33.0 | `runners/eval_build/pyproject.toml` and `uv.lock` | Evals | Runs: builds an eval's package into a wheel |
| prime-rl settings (`prime-rl-configs`) | Prime Intellect | [PrimeIntellect-ai/prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) | Apache-2.0 | v0.11.0, release commit `4cec527` (`prime-rl-configs` 0.4.0) | `runners/training_plan/pyproject.toml` (the commit's source archive) and `uv.lock`; `PRIME_RL` in `runners/training_plan/plan.py` and `eval_plan.py` | Models, Evals | Runs: its `SFTConfig`, `RLConfig` and `EvalConfig` loaders check training and eval plans offline. v0.11.0 is its latest release |
| prime-rl training & eval (Colab GPU) | Prime Intellect | [PrimeIntellect-ai/prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) | Apache-2.0 | v0.11.0 (`4cec527`) | `runners/colab_gpu/train_prime_rl.py`, `run_prime_rl_eval.py`, `generate_env.py`, `session.py`, `_dns_shim/sitecustomize.py`; `UpliftFactory.Runner.Colab`, `TrainingGpu`, `EvalPrimeRl`, `TaskGeneration` | Models, Evals, Environments | Runs: verified live on ephemeral Google Colab NVIDIA L4 GPUs in the `:factory_gpu` Oban queue for both `eval` (`0.11 CU`, `38.8 s` eval with `vllm 0.34.0`) and `sft` (`0.63 CU`, `639.0 s` train, DCP→PEFT LoRA export, local Ollama merge/serve, held-out final test and customer package); local Mac training with TRL and PEFT remains the free default |
| renderers | Prime Intellect | [PrimeIntellect-ai/renderers](https://github.com/PrimeIntellect-ai/renderers) | Apache-2.0 | 0.2.0 | `runners/training_plan/pyproject.toml` and `uv.lock` | Models | Runs: the chat format a training plan names |
| prime-pydantic-config | Prime Intellect | [PrimeIntellect-ai/pydantic-config](https://github.com/PrimeIntellect-ai/pydantic-config) | Apache-2.0 | 0.4.3 | `runners/training_plan/pyproject.toml` and `uv.lock` | Models, Evals | Runs: prime-rl's loader parses the settings with it |
| Pydantic | Pydantic | [pydantic/pydantic](https://github.com/pydantic/pydantic) | MIT | 2.14.4 | `runners/training_plan/pyproject.toml` and `uv.lock` (in the other runners only as a dependency) | Models, Evals | Runs |
| Transformers | Hugging Face | [huggingface/transformers](https://github.com/huggingface/transformers) | Apache-2.0 | 5.24.1 | `runners/training_plan` and `runners/model_training`, each `pyproject.toml` and `uv.lock` | Models | Runs: latest release across both `runners/training_plan` and local `runners/model_training` |
| Hugging Face datasets | Hugging Face | [huggingface/datasets](https://github.com/huggingface/datasets) | Apache-2.0 | 5.2.0 | `runners/training_plan` and `runners/model_training`, each `pyproject.toml` and `uv.lock` | Models | Runs: reads a plan's rows back as prime-rl's trainer does, and holds the local training's rows |
| TRL | Hugging Face | [huggingface/trl](https://github.com/huggingface/trl) | Apache-2.0 | 1.18.2 | `runners/model_training/pyproject.toml` and `uv.lock`; the step's tool in `platform/lib/uplift_factory/factory/training.ex` | Models | Runs: the local training's supervised fine-tuning, on the plan's settings and rows, on the Mac's own GPU |
| PEFT | Hugging Face | [huggingface/peft](https://github.com/huggingface/peft) | Apache-2.0 | 0.22.0 | `runners/model_training/pyproject.toml` and `uv.lock` | Models | Runs: the LoRA adapter the local training trains, the job's deliverable |
| Accelerate | Hugging Face | [huggingface/accelerate](https://github.com/huggingface/accelerate) | Apache-2.0 | 1.16.0 | `runners/model_training/pyproject.toml` and `uv.lock` | Models | Runs: TRL's trainer places the local training on the Mac's GPU with it |
| huggingface_hub | Hugging Face | [huggingface/huggingface_hub](https://github.com/huggingface/huggingface_hub) | Apache-2.0 | 2.4.0 | `runners/model_training/pyproject.toml` and `uv.lock`; the weights' revision in `runners/model_training/weights.py` | Models | Runs: `hf download` fetches the pinned weights once, in the set-up, and a job finds them in this machine's cache, offline |
| Harbor | Harbor Framework, the makers of Terminal-Bench | [harbor-framework/harbor](https://github.com/harbor-framework/harbor) | Apache-2.0 | 0.27.0 | `runners/environment_check/pyproject.toml` and `uv.lock`; `HARBOR` in `runners/environment_check/no_network_docker.py`; the tools in `platform/lib/uplift_factory/factory/task_check.ex`, `soundness.ex` and `environment_baseline.ex` | Environments | Runs: its task loader, trial runner, oracle and no-op agents, in the factory's own Docker environment with every container's network off, with each baseline trial scheduled as its own AshOban `Attempt` |
| Terminus-2 | Harbor Framework | [harbor-framework/harbor](https://github.com/harbor-framework/harbor) | Apache-2.0 | part of Harbor 0.27.0 | none | Environments | Does not run: installs tmux in the task's container over the network |
| Skill2Env | NVIDIA (NVlabs) | [NVlabs/Skill2Env](https://github.com/NVlabs/Skill2Env) | Apache-2.0 | none (read at 0.3.0, main `78a8d25`) | none | Environments | Does not run: needs Linux, a Codex login and the internet |
| Repo2RLEnv | Hugging Face | [huggingface/Repo2RLEnv](https://github.com/huggingface/Repo2RLEnv) | Apache-2.0 | none (read at 0.9.6, main `4bbee55`; 0.9.6 is still its latest release) | none | Environments | Does not run: starts its containers on Docker's default network and pulls their images |
| NemoClaw | NVIDIA | [NVIDIA/NemoClaw](https://github.com/NVIDIA/NemoClaw) | Apache-2.0 | none | none | None of the four | Does not run: an agent runtime; the site only records `nemoclaw` as the harness a pairing agent runs on |
| Codex CLI | OpenAI | [openai/codex](https://github.com/openai/codex) | Apache-2.0 | none | none | Skills, Environments | Does not run: one of the coding agents SkillEvaluator's `evaluate` installs at run time, and what Skill2Env generates with; both need a hosted model's login or key |
| OpenCode | Anomaly (the SST team) | [anomalyco/opencode](https://github.com/anomalyco/opencode) | MIT | none | none | Skills | Does not run: another of the coding agents SkillEvaluator's `evaluate` installs at run time, with a model provider's key |
| PyTorch | PyTorch Foundation | [pytorch/pytorch](https://github.com/pytorch/pytorch) | BSD-3-Clause | 2.15.0 | `runners/model_training/pyproject.toml` and `uv.lock` | Models | Runs: the local training, on the Mac's own GPU (MPS). prime-rl's `sft` command and its dry run need it with the Linux GPU packages, so a plan is still checked with the loader alone |

## Models

| Tool | Maker | Source | License | Version | Pin location | Service | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Ollama | Ollama | [ollama/ollama](https://github.com/ollama/ollama) | MIT | 0.40.16 on this machine, its latest release; not pinned | this machine; its address and model in `platform/config/config.exs` (`:factory_ollama`) | Skills, Evals, Environments, Models | Runs: serves the model on the same machine, free and with no key, and makes the local training's starting and trained models from their weights through its own API (`runners/model_training/serve.py`) |
| Nemotron 3 Nano 4B | NVIDIA | [nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16](https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16) on Hugging Face (no GitHub) | NVIDIA Open Model License | `nemotron-3-nano:4b` on Ollama; the Hugging Face weights at revision `dfaf35de3e30f1867dd8dbc38a7fc9fb52d3914f`, served here as `uplift/nemotron-3-nano-4b:bf16`; each model's weights' digest is kept with each step | `platform/config/config.exs` (`:factory_ollama`, `:factory_improvers`, `:factory_prices`); the revision in `runners/model_training/weights.py` | Skills, Evals, Environments, Models | Runs: every measurement and the local improver on `nemotron-3-nano:4b`. The Hugging Face weights are fetched once, in the set-up, for the Models toy: its candidate, and what its local training starts from |

## Machine

| Tool | Maker | Source | License | Version | Pin location | Service | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| uv | Astral | [astral-sh/uv](https://github.com/astral-sh/uv) | MIT or Apache-2.0 | 0.13.4 on this machine; not pinned | this machine | Skills, Evals, Environments, Models | Runs: installs each runner's pinned environment and runs it offline |
| Docker Engine | Docker (the Moby project) | [moby/moby](https://github.com/moby/moby) | Apache-2.0 | 29.9.2 on this machine, through Docker Desktop; not pinned | this machine | Environments | Runs: each task's container, with no network |
| `python:3.13-slim` | Docker Official Images | [docker-library/python](https://github.com/docker-library/python) | MIT for the packaging; the image's contents under their own licenses | `python@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90`, the current `python:3.13-slim` | `samples/environments/csv-dedupe/tasks/*/task.toml`; `@image` in `platform/test/uplift_factory/factory/environment_docker_test.exs` | Environments | Runs: the sample tasks' image, pulled once by digest before a job |

## Engine

The factory's own engine. These follow the shared package baseline that
ash-template owns ([dependency-baseline.md](dependency-baseline.md)), so they
move with it, never on their own here.

| Tool | Maker | Source | License | Version | Pin location | Service | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Ash | Ash Framework | [ash-project/ash](https://github.com/ash-project/ash) | MIT | 3.38.1 | `platform/mix.lock` | Skills, Evals, Environments, Models | Runs: projects, jobs, steps, attempts and artifacts |
| AshPostgres | Ash Framework | [ash-project/ash_postgres](https://github.com/ash-project/ash_postgres) | MIT | main at `55db7d4` | `platform/mix.exs` and `platform/mix.lock` | Skills, Evals, Environments, Models | Runs |
| AshStateMachine | Ash Framework | [ash-project/ash_state_machine](https://github.com/ash-project/ash_state_machine) | MIT | 0.3.1 | `platform/mix.lock` | Skills, Evals, Environments, Models | Runs: a job's and an attempt's states |
| AshOban | Ash Framework | [ash-project/ash_oban](https://github.com/ash-project/ash_oban) | MIT | 0.10.3 | `platform/mix.lock` | Skills, Evals, Environments, Models | Runs: each step and attempt as a background job |
| Oban | Oban | [oban-bg/oban](https://github.com/oban-bg/oban) | Apache-2.0 | 2.24.2 | `platform/mix.lock` | Skills, Evals, Environments, Models | Runs |
| MuonTrap | Frank Hunleth | [fhunleth/muontrap](https://github.com/fhunleth/muontrap) | Apache-2.0 | 2.0.1 | `platform/mix.lock` | Skills, Evals, Environments, Models | Runs: each tool's time limit and stopping |
