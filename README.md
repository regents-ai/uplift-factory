# Techtree Factory

Private. The delivery system behind Techtree's four services: Skills, Evals,
Environments and Models. The public repository,
[regents-ai/techtree](https://github.com/regents-ai/techtree), explains the
offer and shows examples; this one holds the code that does a customer's
project.

Nothing here is published, and no customer material is ever committed (see
[Customer material](#customer-material)).

## Status

13 Nov 2026: this repository is a plan and a layout. No line runs yet. Each
line below moves from "Planned" to "Runs" only when it has run end to end on
public sample material and its test is in this repository.

| Line | First step to build | Status |
| --- | --- | --- |
| Skills | NVIDIA's SkillEvaluator offline validate step on a Skill, then one round of Microsoft's SkillOpt, then the final comparison on unseen cases through Prime Intellect's Verifiers | Planned |
| Evals | A reviewed suite defined with Prime Intellect's Verifiers and run with prime-rl's evaluation, with a rerun command | Planned |
| Environments | NVIDIA's Skill2Env and Hugging Face's Repo2RLEnv generating Harbor tasks from a sample, then the checks that the tests accept good work and reject bad work | Planned |
| Models | One supervised fine-tune with Prime Intellect's prime-rl, with the base model and the trained one scored on the same held-out tasks | Planned |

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

## Layout

```text
chain/          the six steps, shared by every line
skills/         SkillEvaluator, SkillOpt, the final comparison
evals/          suites, graders, baselines, the rerun command
environments/   Skill2Env, Repo2RLEnv, Harbor packaging, task checks
models/         prime-rl training, the two comparisons, the handover
reports/        the report every project ends with
samples/        public sample material the tests run on
```

Folders are added with the first code that needs them.

## Libraries

Off the shelf wherever one exists. This repository never rebuilds an
evaluator, a trainer, a task format or an agent runtime.

| Library | Maker | Job here |
| --- | --- | --- |
| [SkillEvaluator](https://github.com/NVIDIA/SkillEvaluator) | NVIDIA | Checks a Skill's quality before any run |
| [SkillOpt](https://github.com/microsoft/SkillOpt) | Microsoft | Proposes changes to a Skill's instructions from scored attempts |
| [Verifiers](https://github.com/PrimeIntellect-ai/verifiers) | Prime Intellect | Defines tasks, runs them and scores them |
| [prime-rl](https://github.com/PrimeIntellect-ai/prime-rl) | Prime Intellect | Runs evaluations and training |
| [Skill2Env](https://github.com/NVlabs/Skill2Env) | NVIDIA | Generates tasks from a Skill |
| [Repo2RLEnv](https://github.com/huggingface/Repo2RLEnv) | Hugging Face | Generates tasks from a repository and its past fixes |
| [Harbor](https://github.com/harbor-framework/harbor) | The makers of Terminal-Bench | Packages tasks that need a working software environment |

## Customer material

- Customer examples, repositories, traces, keys and results never enter git.
  They live in a project folder outside this checkout, named in that project's
  own settings.
- Tests run only on the public material under `samples/`.
- A model or compute run that costs money needs the budget the customer
  approved, written in the project's settings, before it starts.

## Rules

- Python, managed with `uv`.
- One changed thing per comparison. Everything else is pinned and recorded.
- The improvement step never reads the final test's cases.
- Results from our own runs are a Techtree-run evaluation, not an independent
  audit, and every report says so.
