# Uplift Factory

Private. The delivery system behind Techtree's four services: Skills, Evals,
Environments and Models. The public repository,
[regents-ai/techtree](https://github.com/regents-ai/techtree), explains the
offer and shows examples; this one holds the code that does a customer's
project.

Nothing here is published, and no customer material is ever committed (see
[Customer material](#customer-material)).

## Status

Each line moves from "Planned" to "Runs" only when it has run end to end on
public sample material and its test is in this repository.

| Line | Step | Status |
| --- | --- | --- |
| Skills | Intake: a Skill is copied into its project's workspace and NVIDIA's SkillEvaluator checks its quality, offline, with the report and findings kept on the job | Runs (`platform/test/uplift_factory/factory/skill_check_test.exs`) |
| Skills | Success and baseline: a person records what success means and the tasks it is measured on, then Prime Intellect's Verifiers runs each task without the Skill and with it on a small open model served on the same machine, free and with no key | Runs (`platform/test/uplift_factory/factory/baseline_test.exs`) |
| Skills | One round of Microsoft's SkillOpt, then the final comparison on unseen cases through Prime Intellect's Verifiers, and the report | Planned |
| Evals | A reviewed suite defined with Prime Intellect's Verifiers and run with prime-rl's evaluation, with a rerun command | Planned |
| Environments | NVIDIA's Skill2Env and Hugging Face's Repo2RLEnv generating Harbor tasks from a sample, then the checks that the tests accept good work and reject bad work | Planned |
| Models | One supervised fine-tune with Prime Intellect's prime-rl, with the base model and the trained one scored on the same held-out tasks | Planned |

The website, sign-in and API this repository started with (from ash-template)
are unchanged. The factory has no pages yet; an operator runs it from the
command line.

## Services

A project is one customer's job of one kind:

- **Skills**: improve the instructions an agent follows for a task.
- **Evals**: a reviewed test suite that scores an agent or model, with a rerun
  command.
- **Environments**: tasks an agent can be trained or tested in, with checks
  that tell good work from bad.
- **Models**: a fine-tuned model, scored against the one it started from.

## Chain

Every project follows the same steps, and every line implements them the same
way:

1. Intake: the customer's examples, tools and limits, stored outside git.
2. Success: what counts as right, agreed and written down before any change.
3. Baseline: what they run today, measured.
4. Improvement: one bounded change, inside the agreed budget.
5. Final test: cases the improvement step never saw. The model, the tools and
   the budgets stay fixed, so a gain is the change's and nothing else's.
6. Report: the deliverable, what changed, what it cost, and what got worse.

A project that shows no improvement still ends with a report that says why.

In the code (`platform/lib/uplift_factory/factory/`), a **project** holds its
kind, its spend cap and its workspace folder. A **job** is one pass of the
project's material through the chain; its state says which step it is on. A
**step** is one run of one pinned tool, done as a background job, and an
**artifact** is a file a step left, with its sha256 and size. Each kind of step
is one module (`Step.Kind`): the tool it runs, what it is given, how its report
is read and where its job goes next. Today a job goes from `intake` to
`awaiting_success`; once a person agrees what success means, to `baseline`,
and once the baseline is measured, to `awaiting_improvement`. At any point it
may end as `failed` or `cancelled`. The later states come with the steps that
reach them.

## Skill check

Once per machine, fetch the pinned SkillEvaluator into uv's cache (this and
the [baseline](#baseline)'s setup are the only steps that download anything):

```sh
cd runners/skill_evaluator
uv sync --frozen
```

Then, from `platform/`, with the local database set up as in the
[platform quickstart](platform/README.md#quickstart):

```sh
mix uplift_factory.skill_check hello-world ../samples/skills/hello-world-starter-v1
```

The first word names the project (lowercase letters and numbers, with single
dashes); the command opens it as a Skill project the first time. The second is
the folder that holds `SKILL.md`. The command copies the folder into the
project's workspace, runs the quality check and prints what it found:

```text
Project       hello-world (skill)
Workspace     /Users/sean/uplift-factory-workspaces/hello-world
Job           e51e888d-5e22-476a-ad52-9eca1a59b619, awaiting_success
Check         skillevaluator 0.9.0, exit status 0
Score         84.8, grade B, passed
Findings      9
  low     No examples provided
  low     Description doesn't mention WHEN to use this skill
  low     No troubleshooting section documented
  low     No prerequisites/requirements documented
  low     No mention of error handling or validation
  low     No '## Purpose' section
  medium  SKILL_SPEC recommended field missing: 'metadata.author'
  medium  SKILL_SPEC recommended field missing: 'metadata.tags'
  low     No limitations documented
Report        jobs/e51e888d-5e22-476a-ad52-9eca1a59b619/steps/f2a0f956-380f-4994-9165-11894b4b695a/skillevaluator-quality.json
Next          A person agrees what success means: mix uplift_factory.agree e51e888d-5e22-476a-ad52-9eca1a59b619
```

The report's path is inside the workspace. A Skill below the bar (try
`../samples/skills/unfinished-note`) is a finished check with findings, not an
error. A check that cannot run fails its job after three tries, and the command
prints why and where the tool's output is.

Stop any local server (`mix phx.server`) on the same database first. Its job
queue may take the check, and then only the server hears that it finished: the
check is still recorded on the job, but this command waits its full 30 minutes
and stops without printing it.

The check runs `skillevaluator quality-check`, which needs no key and no
network. SkillEvaluator's `validate` is not used: it downloads its scanners on
first use.

## Baseline

Once per machine, fetch the pinned Verifiers into uv's cache and the model into
Ollama's, and keep Ollama running on `http://127.0.0.1:11434` (its app, or
`ollama serve`):

```sh
cd runners/skill_baseline
uv sync --frozen
ollama pull nemotron-3-nano:4b
```

Then, from `platform/`, agree what success means for the job the Skill check
printed:

```sh
mix uplift_factory.agree e51e888d-5e22-476a-ad52-9eca1a59b619 ../samples/tasks/hello-world \
  --statement "Given a word, the agent returns its BranchCode v1 token and nothing else." \
  --pass-bar 0.75 --agreed-by "Techtree operator (sample)"
```

The second word is the folder of tasks: one `<id>.json` file for each, holding
a `prompt` and its exact `answer`. The pass bar is the share of the tasks the
Skill must solve, from 0 to 1. The command records the statement, the tasks,
the pass bar, who agreed and when; copies the tasks into the job's workspace;
and measures the baseline. Each task runs once without the Skill and once with
its `SKILL.md` as the system message, on the model Ollama serves here, at
temperature 0, with at most 512 tokens and thinking off. A task is solved when
the reply, trimmed, is exactly its answer.

```text
Project       hello-world (skill)
Job           e51e888d-5e22-476a-ad52-9eca1a59b619, awaiting_improvement
Success       Given a word, the agent returns its BranchCode v1 token and nothing else.
Tasks         jobs/e51e888d-5e22-476a-ad52-9eca1a59b619/intake/tasks
Pass bar      75.0% of the tasks solved
Agreed        Techtree operator (sample), 2026-11-13 18:36 UTC
Baseline      verifiers 0.4.1, exit status 0
Model         nemotron-3-nano:4b (sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754)
Without Skill 0 of 12 solved (0.0%)
With Skill    0 of 12 solved (0.0%), below the pass bar
Report        jobs/e51e888d-5e22-476a-ad52-9eca1a59b619/steps/c502481a-4c92-4f5c-8d0e-80fd926d38b0/baseline.json
Next          One round of improvement on the Skill, which is not built yet.
```

On the sample, the 4B model without the Skill echoes the word back; with it, it
answers in the token's format (`BRANCH-01`, `BRANCH-07`) but with the wrong
number. The
report keeps both replies to every task, and `traces.jsonl` beside it every
message sent and received. Both runs use the same model, weights and settings,
so the next step's change is the only thing that differs.

An agreement is made once: a second one is refused, and a changed agreement is
a new job. Without Ollama running, or without its model, the step fails naming
what is missing; no other model is tried. As with the Skill check, stop any
local server on the same database first.

The baseline uses Verifiers 0.4.1, with the tasks, a scorer and a harness that
asks the model once (`runners/skill_baseline/`). NVIDIA SkillEvaluator 0.9.0
also compares an agent without a Skill and with it (`evaluate`), but runs a
coding agent (Codex, Claude Code or OpenCode) installed at run time in Docker
containers through Harbor, and asks for a model provider's key even for a
server on the same machine. Verifiers runs the same comparison from one pinned,
offline environment and keeps every message.

## Layout

```text
platform/      The Phoenix/Ash application (platform/README.md)
  lib/uplift_factory/factory/                   Projects, jobs, steps, artifacts, the Skill check and the baseline
  lib/uplift_factory/runner/                    Runs a pinned tool as an operating-system process
  lib/mix/tasks/uplift_factory.skill_check.ex   The operator commands
  lib/mix/tasks/uplift_factory.agree.ex
runners/       One pinned uv environment for each tool
  skill_evaluator/                              SkillEvaluator 0.9.0
  skill_baseline/                               Verifiers 0.4.1, with the baseline's tasks, scorer and harness
samples/       Public sample material the tests run on (samples/README.md)
cli/           The `regents uplift-factory` command descriptions (cli/README.md)
contracts/     An optional Foundry workspace, empty
plugins/       Standalone runtime plugin packages, none yet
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

| Library | Maker | Job here | In use |
| --- | --- | --- | --- |
| [Ash](https://hexdocs.pm/ash) and [AshPostgres](https://hexdocs.pm/ash_postgres) | Ash Framework | Projects, jobs, steps and artifacts, who may change them, and the spend cap check | Yes |
| [AshStateMachine](https://hexdocs.pm/ash_state_machine) | Ash Framework | Which step a job may move to next | Yes |
| [AshOban](https://hexdocs.pm/ash_oban) and [Oban](https://hexdocs.pm/oban) | Ash Framework, Oban | Runs each step as a background job: one at a time, three tries, never queued twice, cancelled with its job | Yes |
| [MuonTrap](https://hexdocs.pm/muontrap) | Frank Hunleth | Runs each tool with a time limit and stops it when the job running it stops | Yes |
| `sandbox-exec` | Apple (macOS) | Keeps each tool off the network, or on this machine's own addresses only | Yes |
| [uv](https://docs.astral.sh/uv/) | Astral | Installs each tool's pinned Python environment and runs it offline | Yes |
| [SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) | NVIDIA | Checks a Skill's quality before any run | Yes, 0.9.0 |
| [SkillOpt](https://github.com/microsoft/SkillOpt) | Microsoft | Proposes changes to a Skill's instructions from scored attempts | Planned |
| [Verifiers](https://github.com/PrimeIntellect-ai/verifiers) | Prime Intellect | Defines tasks, runs them and scores them: the Skill's baseline today | Yes, 0.4.1 |
| [Ollama](https://ollama.com) | Ollama | Serves the baseline's model on the same machine, free and with no key | Yes |
| [Nemotron 3 Nano 4B](https://ollama.com/library/nemotron-3-nano) | NVIDIA | The small open model the baseline runs on (NVIDIA Open Model License); its weights' digest is kept with each baseline | Yes |
| [prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) | Prime Intellect | Runs evaluations and training | Planned |
| [Skill2Env](https://github.com/NVlabs/Skill2Env) | NVIDIA | Generates tasks from a Skill | Planned |
| [Repo2RLEnv](https://github.com/huggingface/Repo2RLEnv) | Hugging Face | Generates tasks from a repository and its past fixes | Planned |
| [Harbor](https://github.com/harbor-framework/harbor) | The makers of Terminal-Bench | Packages tasks that need a working software environment | Planned |

## Customer material

- Customer examples, repositories, traces, keys and results never enter git.
  Each project keeps them in its own workspace folder outside this checkout:
  `UPLIFT_FACTORY_WORKSPACES/<project>`, which is `~/uplift-factory-workspaces`
  when the setting is unset. `.gitignore` also leaves out `projects/`, `runs/`
  and `uplift-factory-workspaces/`, should one be made in here.
- Tests run only on the public material under `samples/`.
- A tool sees `PATH`, `HOME` and the settings its step names, nothing else of
  the server's environment. No step names a key yet.
- A tool runs inside macOS's sandbox, which refuses it the network. A step that
  talks to the model on the same machine may reach only this machine's own
  addresses. Nothing a tool does leaves the machine, and the factory's steps
  run only on macOS.
- An agreement on what success means, once recorded, never changes, and the
  tasks it names are copied into the job's workspace.
- Reports are kept with every path relative to the workspace, so a report can
  leave the machine without naming its folders.
- A step that costs money must say what it expects to cost, and starts only
  while its project's spend cap covers what the project has spent, what its
  unfinished steps may still spend, and this estimate. The cap starts at
  nothing. No step costs money yet, and no command raises a cap yet.

## Rules

- Python, managed with `uv`, each tool pinned to exact wheels by sha256.
- One changed thing per comparison. Everything else is pinned and recorded.
- The improvement step never reads the final test's cases.
- Results from our own runs are a Techtree-run evaluation, not an independent
  audit, and every report says so.

## Checks

`make check` runs every component's check in turn; the
[platform README](platform/README.md#checks) explains the platform's. It needs
`gh auth login` once, `uv` and ripgrep (`rg`).

`mix test` leaves out the two end-to-end tests that run real tools. After
`uv sync --frozen` in `runners/skill_evaluator`, run the Skill check's from
`platform/` with `mix test --include skill_evaluator`. After `uv sync --frozen`
in `runners/skill_baseline`, with Ollama running and its model pulled, run the
baseline's with `mix test --include ollama`.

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
