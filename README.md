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
| Skills | Success, baseline, improvement, final test and report: a person records what success means, the tasks the improvement may learn from and the unseen tasks kept for the final test; Prime Intellect's Verifiers measures both sets without the Skill and with it, each task asked the agreed number of times; one round of Microsoft's SkillOpt proposes a candidate Skill from the learning tasks alone; Verifiers then measures the original and the candidate on the unseen tasks, and the job ends with a report that says whether the difference is more than asking again alone produces. All on a small open model served on the same machine, free and with no key | Runs (`platform/test/uplift_factory/factory/chain_test.exs`) |
| Evals | Intake, agreement, build, baseline and report: an eval's cases are copied into its workspace and checked offline (shape, duplicates, enough cases); a person agrees what a pass is and the pass bar; the cases are packaged as a Prime Intellect Verifiers environment in its documented package shape, checked by Verifiers and built into a wheel, not published; Verifiers runs it against the small open model on the same machine, each case asked the agreed number of times, and the job ends with a report. Free and with no key | Runs (`platform/test/uplift_factory/factory/eval_chain_test.exs`) |
| Evals | The full evaluation with prime-rl, and the one command that reruns the suite | Planned |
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
is read and where its job goes next. Every job goes from `intake` to
`awaiting_success`; once a person agrees what success means, it goes on by
itself: each step, once it has run, moves the job on and queues the next. A
Skill job goes to `baseline`, `improvement`, `final_test` and `reported`; an
eval job to `build`, `eval_baseline` and `reported`. Each line has its own open
and agree actions on the job, and the engine (the state machine, the step
queue, the runner) is the same for both. At any point a job may end as
`failed` or `cancelled`. Every step so far is free; a step that costs money
would start only within its project's spend cap.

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
mix uplift_factory.skill_check release-slug ../samples/skills/release-slug
```

The first word names the project (lowercase letters and numbers, with single
dashes); the command opens it as a Skill project the first time. The second is
the folder that holds `SKILL.md`. The command copies the folder into the
project's workspace, runs the quality check and prints what it found:

```text
Project       release-slug (skill)
Workspace     /Users/sean/uplift-factory-workspaces/release-slug
Job           73a9f619-b8ca-450d-9867-b432c7461fa4, awaiting_success
Check         skillevaluator 0.9.0, exit status 0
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
prints why and where the tool's output is.

Stop any local server (`mix phx.server`) on the same database first. Its job
queue may take the check, and then only the server hears that it finished: the
check is still recorded on the job, but this command waits its full 30 minutes
and stops without printing it.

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
  --learning-tasks ../samples/tasks/release-slug/learning \
  --unseen-tasks ../samples/tasks/release-slug/unseen \
  --statement "Given a release title, the agent replies with its release slug and nothing else." \
  --pass-bar 0.8 --repeats 3 --agreed-by "Techtree operator (sample)"
```

Each task folder holds one `<id>.json` file for each task, with a `prompt` and
its exact `answer`. The learning tasks are the only ones the improvement may
learn from; the unseen tasks are kept for the final test, and no prompt may be
in both. The pass bar is the share of the attempts at the unseen tasks the
Skill must solve, from 0 to 1. `--repeats` is how many times each task is asked
in every measurement, the same in every arm (3 when not given). The command
records the agreement, copies both folders into the job's workspace, and the
job runs its three steps one after another, printing each as it finishes:

1. **Baseline**: each learning and unseen task asked `repeats` times without
   the Skill and as many with its `SKILL.md` as the system message.
2. **Improvement**: one round of Microsoft's SkillOpt on the learning tasks
   alone. The model tries the tasks, reflects on what failed and what worked,
   proposes at most four edits, and the edited Skill is kept only when it solves
   more of the learning tasks. The candidate is written into the step's folder;
   the Skill the job took in never changes.
3. **Final test**: the original Skill and the candidate on the unseen tasks,
   each asked `repeats` times, then the report.

Every step runs on the model Ollama serves here, with at most 4096 tokens per
reply and the model's thinking on. The measurements sample as the model's makers
publish it to (temperature 1, top p 0.95), the same in every arm, so asking a
task again can give another reply and the repeats show how much the score moves
by chance alone. SkillOpt runs at temperature 0, so its check of an edit
compares Skills and not sampling. An attempt solves its task when the reply,
trimmed, is exactly its answer; a reply the model never finishes within the
limit solves nothing.

Each measurement compares its two arms on each task set with the
Cochran-Mantel-Haenszel test, each task its own stratum (with one repeat it is
McNemar's test), its p value from the Python standard library's
`statistics.NormalDist`. A difference with a p value of 0.05 or more is within
what asking again alone produces, and the command and the report say so.

```text
Project       release-slug (skill)
Job           234caad4-fbb1-4b4d-8c54-dd3184043735
Success       Given a release title, the agent replies with its release slug and nothing else.
Learning      jobs/234caad4-fbb1-4b4d-8c54-dd3184043735/intake/learning-tasks
Unseen        jobs/234caad4-fbb1-4b4d-8c54-dd3184043735/intake/unseen-tasks
Pass bar      80.0% of the attempts at the unseen tasks solved
Repeats       each task asked 3 times in every measurement
Agreed        Techtree operator (sample), 2026-11-13 19:54 UTC

Baseline      verifiers 0.4.1, exit status 0
Model         nemotron-3-nano:4b (sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754)
Without Skill learning 8 of 30 attempts (26.7%), unseen 12 of 30 attempts (40.0%)
With Skill    learning 8 of 30 attempts (26.7%), unseen 11 of 30 attempts (36.7%)
Difference    learning 0 attempts, within chance (p = 1.000), unseen -1 attempt, within chance (p = 1.000)

Improvement   skillopt 0.2.0+45f65ca, exit status 0
Rounds        1 of 1 kept its edits
Learning      original 30.0%, candidate 50.0%
Candidate     jobs/234caad4-fbb1-4b4d-8c54-dd3184043735/steps/f7953187-1909-4493-910d-22144a23c599/candidate/SKILL.md

Final test    verifiers 0.4.1, exit status 0
Original      11 of 30 attempts (36.7%) at the unseen tasks
Candidate     12 of 30 attempts (40.0%) at the unseen tasks
Difference    unseen +1 attempt, within chance (p = 1.000)
Pass bar      not met
Report        jobs/234caad4-fbb1-4b4d-8c54-dd3184043735/steps/3bf250d0-1cd9-41eb-876d-9ce7e748a48f/report.md
Job           234caad4-fbb1-4b4d-8c54-dd3184043735, reported
```

The whole run took under four minutes on an Apple M4 Max. On the sample, the
Skill as it arrives leaves out two rules ("&" becomes "and"; "a", "an" and
"the" are dropped), and with it the 4B model does no better than without it.
On this run SkillOpt's edit lifted the learning tasks from 3 to 5 of 10, asked
once each at temperature 0, but on the unseen tasks, asked three times each at
the model's own sampling, the candidate solved 12 of 30 attempts against the
original's 11: within what asking again alone produces, so the report reads it
as no improvement, and the pass bar of 80% is not met. Another run can differ:
the model's thinking runs long on some tasks, and SkillOpt's analyst does not
always return an edit it can read, in which case the round keeps nothing and the
report says "no improvement".

The report (`report.md`) is written for the customer: the agreement, the
baseline, the improvement, the final test in solved attempts, whether the pass
bar was met, whether each difference is more than chance and how that was
tested, the tools' and the model's versions and settings, and a plain reading
of the result. The step
folders keep every reply (`baseline.json`, `final_test.json`), every message
(`traces.jsonl`), and everything SkillOpt wrote (`skillopt/`: each attempt, the
proposed edits and every Skill version).

An agreement is made once: a second one is refused, and a changed agreement is
a new job. Without Ollama running, or without its model, a step fails naming
what is missing; no other model is tried. As with the Skill check, stop any
local server on the same database first.

The measurements use Verifiers 0.4.1, with the tasks, a scorer and a harness
that asks the model once (`runners/measure/`). NVIDIA SkillEvaluator
0.9.0 also compares an agent without a Skill and with it (`evaluate`), but runs
a coding agent (Codex, Claude Code or OpenCode) installed at run time in Docker
containers through Harbor, and asks for a model provider's key even for a
server on the same machine. Verifiers runs the same comparison from one pinned,
offline environment and keeps every message.

The improvement uses SkillOpt as a library (`runners/skill_improvement/`): its
trainer, reflection, edit merging, selection and gate unchanged, with the
learning tasks plugged in through its documented environment adapter. It is
pinned to a commit of its main branch (45f65ca, 10 November 2026), which still
calls itself 0.2.0: the 0.2.0 release on PyPI leaves out the prompt files its
optimiser reads (fixed on main in July 2026), and its backend for a local,
OpenAI-compatible server such as Ollama came after that release too. SkillOpt's
end-of-round "slow update" and its meta-Skill are off, as they change the Skill
outside the gate.

## Eval check

Once per machine, fetch the pinned check, Verifiers and Hatchling into uv's
cache:

```sh
cd runners/eval_build
uv sync --frozen
```

Then, from `platform/`:

```sh
mix uplift_factory.eval_check support-triage ../samples/evals/support-triage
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
Workspace     /Users/sean/uplift-factory-workspaces/support-triage
Job           0b23dcc6-7965-4296-b87c-da5335d6c48e, awaiting_success
Check         uplift-factory-eval-build 0.1.0, exit status 0
Cases         12, at least 10 needed
Usable        yes
Findings      0
Report        jobs/0b23dcc6-7965-4296-b87c-da5335d6c48e/steps/5aa61fd3-344f-4d26-89f4-ac505e098854/intake.json
Next          A person agrees what a pass is: mix uplift_factory.agree 0b23dcc6-7965-4296-b87c-da5335d6c48e
```

Material with findings is a finished check that lists each finding and the
cases it names; its success cannot be agreed, and the fixed material is taken
in as a new job.

## Eval agreement to report

With Verifiers and the model set up as for the [Skills
line](#agreement-to-report), agree what a pass is for the job the check
printed:

```sh
mix uplift_factory.agree 0b23dcc6-7965-4296-b87c-da5335d6c48e \
  --statement "The reply is exactly the label the team gave the message, and nothing else." \
  --pass-bar 0.9 --repeats 3 --agreed-by "Techtree operator (sample)"
```

The pass bar is the share of the model's attempts at the cases that must pass.
The job then runs its two steps one after another:

1. **Build**: the cases packaged as a Verifiers environment, `<project>-eval`,
   in the package shape Verifiers documents and its Environments Hub takes
   (`pyproject.toml` with Hatchling as its build backend, a README, and
   `src/<module>/` exporting the taskset with its cases). An attempt passes when
   its reply, trimmed, is exactly the case's answer; no judge model scores
   anything. Verifiers' own model-free check (`vf-validate`) must pass on every
   case: the known-good answer passes and an empty attempt fails. Hatchling
   builds the wheel. Nothing is published: the Hub's `prime env push` needs a
   Prime Intellect account and is not run.
2. **Baseline**: the package, loaded by its name as an installed environment
   would be, run through the same measuring tool as the Skills line, each case
   asked `repeats` times; then the report.

```text
Project       support-triage (eval)
Job           0b23dcc6-7965-4296-b87c-da5335d6c48e
A pass        The reply is exactly the label the team gave the message, and nothing else.
Pass bar      90.0% of the attempts at the cases passed
Repeats       each case asked 3 times
Agreed        Techtree operator (sample), 2026-11-13 20:05 UTC

Build         verifiers 0.4.1, exit status 0
Package       support-triage-eval 0.1.0, 12 cases
Validation    12 of 12 cases: known-good answer passes, empty attempt fails
Environment   jobs/0b23dcc6-7965-4296-b87c-da5335d6c48e/steps/c6811ad7-3ae3-4372-a688-01e6143904b6/environment
Wheel         jobs/0b23dcc6-7965-4296-b87c-da5335d6c48e/steps/c6811ad7-3ae3-4372-a688-01e6143904b6/dist/support_triage_eval-0.1.0-py3-none-any.whl

Baseline      verifiers 0.4.1, exit status 0
Model         nemotron-3-nano:4b (sha256:af872b2f353c6aee1bf9fd15e7dca62a3e23f9df17907f4c803129729f02b754)
Passed        33 of 36 attempts (91.7%)
Pass bar      met
Report        jobs/0b23dcc6-7965-4296-b87c-da5335d6c48e/steps/00fa4c3b-06bf-47e1-a759-1fd6bd0e074f/report.md
Job           0b23dcc6-7965-4296-b87c-da5335d6c48e, reported
```

The whole run took under a minute. The report (`report.md`) is written for the
customer: the work, what a pass was agreed to be, the suite and its scoring,
the baseline, each case that did not pass every time with one of its replies
(here the model once labelled the office-hours question "feature", an expired
reset link "bug" and a VAT receipt "account"), the versions and settings, and
that it is a Techtree-run evaluation, not an independent audit.

Not done yet: the public Evals page also promises the full evaluation with
prime-rl, which needs an NVIDIA GPU and does not run on this Mac, and one
command that reruns the suite. Harbor, for cases that need a working software
environment, and the optional NeMo Fabric and NeMo Relay are not used.

## Report

Once a job is reported, from `platform/`:

```sh
mix uplift_factory.report 234caad4-fbb1-4b4d-8c54-dd3184043735
```

It reads the job's records, runs nothing, and needs neither the job queue nor
Ollama. It prints where the report and the candidate Skill are, as full paths,
and the headline numbers. For a Skill job:

```text
Project       release-slug (skill)
Job           234caad4-fbb1-4b4d-8c54-dd3184043735, reported
Success       Given a release title, the agent replies with its release slug and nothing else.
Repeats       each task asked 3 times in every measurement
Original      11 of 30 attempts (36.7%) at the unseen tasks
Candidate     12 of 30 attempts (40.0%) at the unseen tasks
Difference    +1 attempt, within chance (p = 1.000)
Pass bar      80.0%, not met
Report        /Users/sean/uplift-factory-workspaces/release-slug/jobs/234caad4-fbb1-4b4d-8c54-dd3184043735/steps/3bf250d0-1cd9-41eb-876d-9ce7e748a48f/report.md
Skill         /Users/sean/uplift-factory-workspaces/release-slug/jobs/234caad4-fbb1-4b4d-8c54-dd3184043735/steps/f7953187-1909-4493-910d-22144a23c599/candidate/SKILL.md
```

For an eval job, where the report, the package and its wheel are:

```text
Project       support-triage (eval)
Job           0b23dcc6-7965-4296-b87c-da5335d6c48e, reported
A pass        The reply is exactly the label the team gave the message, and nothing else.
Repeats       each case asked 3 times
Passed        33 of 36 attempts (91.7%)
Pass bar      90.0%, met
Report        /Users/sean/uplift-factory-workspaces/support-triage/jobs/0b23dcc6-7965-4296-b87c-da5335d6c48e/steps/00fa4c3b-06bf-47e1-a759-1fd6bd0e074f/report.md
Environment   /Users/sean/uplift-factory-workspaces/support-triage/jobs/0b23dcc6-7965-4296-b87c-da5335d6c48e/steps/c6811ad7-3ae3-4372-a688-01e6143904b6/environment
Wheel         /Users/sean/uplift-factory-workspaces/support-triage/jobs/0b23dcc6-7965-4296-b87c-da5335d6c48e/steps/c6811ad7-3ae3-4372-a688-01e6143904b6/dist/support_triage_eval-0.1.0-py3-none-any.whl
```

A job that is not reported yet is refused, saying which state it is in.

## Layout

```text
platform/      The Phoenix/Ash application (platform/README.md)
  lib/uplift_factory/factory/                   Projects, jobs, steps, artifacts, and the Skills and Evals lines' steps
  lib/uplift_factory/runner/                    Runs a pinned tool as an operating-system process
  lib/mix/tasks/uplift_factory.skill_check.ex   The operator commands
  lib/mix/tasks/uplift_factory.eval_check.ex
  lib/mix/tasks/uplift_factory.agree.ex
  lib/mix/tasks/uplift_factory.report.ex
runners/       One pinned uv environment for each tool
  skill_evaluator/                              SkillEvaluator 0.9.0
  measure/                                      Verifiers 0.4.1, with the tasks, scorer and harness every measurement shares, and the comparison
  skill_improvement/                            SkillOpt (main, 45f65ca), with the learning tasks as its environment
  eval_build/                                   Verifiers 0.4.1 and Hatchling 1.33.0: an eval's case check, and its package build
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
| [SkillOpt](https://github.com/microsoft/SkillOpt) | Microsoft | Proposes changes to a Skill's instructions from scored attempts, and keeps a change only when it scores better: the Skill's improvement | Yes, main at 45f65ca (MIT) |
| [Verifiers](https://github.com/PrimeIntellect-ai/verifiers) | Prime Intellect | Defines tasks, runs them and scores them: the Skill's baseline and final test; an eval's environment package, its model-free check and its baseline | Yes, 0.4.1 |
| [Hatchling](https://hatch.pypa.io) | PyPA | Builds an eval's environment package into a wheel, as the package's own build backend | Yes, 1.33.0 |
| [Ollama](https://ollama.com) | Ollama | Serves the model on the same machine, free and with no key | Yes |
| [Nemotron 3 Nano 4B](https://ollama.com/library/nemotron-3-nano) | NVIDIA | The small open model every Skill step and eval baseline runs on, for both of SkillOpt's parts too (NVIDIA Open Model License); its weights' digest is kept with each step | Yes |
| [prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) | Prime Intellect | Runs evaluations and training; needs an NVIDIA GPU | Planned |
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
  tasks it names are copied into the job's workspace. An eval's cases are
  copied in when its job opens, and its package is built in the job's
  workspace and never published. The improvement step is
  given the learning tasks alone; the unseen tasks reach only the baseline and
  the final test.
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

`mix test` leaves out the end-to-end tests that run real tools. After
`uv sync --frozen` in `runners/skill_evaluator`, run the Skill check's from
`platform/` with `mix test --include skill_evaluator`; after it in
`runners/eval_build`, the eval case check's with `mix test --include
eval_build`. After `uv sync --frozen` in `runners/measure`,
`runners/skill_improvement` and `runners/eval_build`, with Ollama running and
its model pulled, run both chains' with `mix test --include ollama`.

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
