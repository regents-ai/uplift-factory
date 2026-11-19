# Uplift Factory

Private: the delivery system behind Techtree's Skills, Evals, Environments and
Models. [README.md](README.md) says what it does, the chain every project
follows, what runs and what is planned. Read it first.

## Factory

- The code: the `UpliftFactory.Factory` domain in
  `platform/lib/uplift_factory/factory/` (Project; Job, whose states are an
  AshStateMachine; Step, run by its AshOban trigger; Artifact), the tool runner
  in `platform/lib/uplift_factory/runner/`, and the operator commands
  `mix uplift_factory.skill_check`, `mix uplift_factory.eval_check`,
  `mix uplift_factory.environment_check`, `mix uplift_factory.model_check`,
  `mix uplift_factory.agree`, `mix uplift_factory.revise_cases`,
  `mix uplift_factory.review`, `mix uplift_factory.supply_tasks`,
  `mix uplift_factory.approve_training`, `mix uplift_factory.rerun`,
  `mix uplift_factory.report` and `mix uplift_factory.package`, and
  `mix uplift_factory.toy`, which runs one line's public sample through them
  (`make toys`). Only operators (`RegentAgents.Checks.Admin`)
  and the machine (`UpliftFactory.Actors.System`) reach any of it.
- Each kind of step is one module implementing `Step.Kind` (what it takes from
  its job, its tool, its arguments, how its report is read, where its job goes
  next), named in `Step`'s `kind` attribute and mapped to its module in
  `Step.Kind`; `Step.Start` runs a measuring kind's step through attempts
  (`Step.Plan`) and every other through `Step.Run`. Read the kind when the step
  starts, never in `Step`'s definition: a compile-time read would recompile the
  domain whenever any kind changes. The `Job` action that moves a job to a
  step queues it (`Job.QueueStep`), so a job runs from its agreement to its
  report on its own. Add a step the same way.
- Each line is its own chain of `Job` states and actions on the one engine: the
  Skills line `open_skill`, `agree_skill`, `finish_scoring_check`,
  `refuse_cases` and `revise_cases` (a case that fails the scoring check holds
  the job in `awaiting_cases` until an operator fixes or drops it),
  `finish_baseline`, `finish_rewrite`, `finish_improvement`,
  `finish_selection`, `finish_final_test` and, on a reported job,
  `rerun_skill`, through the states `scoring_check`, `baseline`, `rewrite`,
  `improvement`, `selection`, `final_test` and `reported`; the Evals line `open_eval`, `agree_eval`, `review_cases`,
  `build`, `eval_baseline` and, on a reported job, `rerun`; the Environments
  line `open_environment`, `agree_environment`, `supply_tasks`, `accept_tasks`,
  `refuse_tasks` (from the task check or the soundness check),
  `finish_soundness`, `stop_soundness` (too few sound tasks: reported, no
  baseline) and `finish_environment_baseline`, through the states
  `awaiting_tasks`, `task_check`, `soundness`, `environment_baseline` and
  `reported`; the Models line `open_model` (an eval folder) or
  `open_model_from_eval` (a reported eval job's cases, less those its review
  rejected; `Job.EvalSource`), `finish_model_intake`, `finish_qualify`,
  `agree_model`, `finish_model_baseline`, `finish_training_package`,
  `finish_training_plan`, `approve_training` (a person's, once:
  `TrainingApproval`, the learning rate and who approved), `finish_training`
  and `finish_model_final_test`, through the states `qualify`,
  `model_baseline`, `training_package`, `training_plan`,
  `awaiting_training_approval`, `training`, `model_final_test` and
  `reported`. `Job.Material` and
  `Job.Line` keep each action to its own
  line's projects and jobs. Add a line the same way: its own states, actions and
  step kinds, never a branch inside another line's.
- What success means is agreed once per job (`Job` action `agree`, an embedded
  `Success`: statement, pass bar, repeats, who agreed) and never changes; a
  changed agreement is a new job. An eval's is agreed only on cases its intake
  found usable (`Job.UsableCases`), and its cases are reviewed once
  (`Review`: who, when, notes, rejected case ids); the build leaves the
  rejected cases out and the report lists them. An environment's coverage
  (`Coverage`) is agreed only on material its source check found usable
  (`Job.UsableSource`). A Skill job agrees one folder of cases with it
  (`Job.CaseFiles`), split once by the agreement (`SkillTerms`: seeded by the
  job's id, with the split's sha256 and the selection rule) into
  `intake/working-cases`, `intake/selection-cases` and `intake/final-cases`.
  The baseline, the plain rewrite and SkillOpt's improvement are given the
  working cases alone, the selection the selection cases alone, and only the
  one final test reads the final cases; a Skills rerun measures the selection
  cases again, never the final ones. Each step's `reads/1` names what its tool
  may read, and the sandbox refuses it the rest
  (`unseen_cases_test.exs`). Keep it so: never pass a selection or final case
  to an improvement tool, nor a final case to the selection. A case revision
  (`CaseRevision`) fixes or drops a case where the split put it; it never moves
  a case between sets. A revision whose SKILL.md holds a working case's prompt
  or right answer, normalised, that the original did not is refused as a
  candidate (`CopiedCases`, the step's `copied`) and the selection never
  measures it (`copied_cases_test.exs`); with both refused the original is
  kept. Keep the check verbatim and in code, not a model's judgement.
  A model job's agreement (`ModelSuccess`: two questions with their own bars,
  the candidate model and its Hugging Face weights, the reference model,
  repeats, who agreed) is made only on cases its qualification found fit and
  with a split leaving enough on both sides (`Job.ModelTerms`). It splits the
  cases once (`Job.AgreeModel`: ordered by the sha256 of the job's and the
  case's ids) into `intake/training` and `intake/held-out`; the training
  environment and the training plan are given the training folder alone, the
  training the plan's folder alone, and only the baseline and the final test
  read the held-out cases. Keep it so.
- A project has an owner from its first intake: its `title` and its
  `customer` (`Customer`: company, contact name and email, an optional account
  UUID that is kept, never looked up), both required, given by every intake
  command's options (`Mix.UpliftFactory.Command.owner/1`). Only the title
  reaches a customer's report or package; the rest stays in the database.
- A Skill job's agreement records how large a difference its final test can
  tell from chance (`Sizing`, on `SkillTerms`), worked out exactly with the
  final test's own chance test; `sizing_test.exs` checks it against every way
  the attempts can fall. Keep it exact: never replace it with a rule of thumb.
  A small job is warned of, never refused.
- A reported Skills job's package for its customer (`Package`, built and
  recorded by the `Artifact` action `package`, `mix uplift_factory.package`)
  holds only the customer's own Skill, final cases and report, and public
  tools: never a working or selection case, another customer's material, or a
  path, host or secret of this machine, and nothing of this service's own
  name or code: a package whose files name `uplift-factory`, `uplift_factory`,
  `UpliftFactory` or `Uplift Factory`, in any case, is refused. Its layout and
  `manifest.json` (`uplift-package/1`) are fixed: change them only with a new
  schema. Its archive unpacks into one folder named as the archive, and is
  deterministic (entries in order, one mtime, no owner, no time in the gzip
  header). Its rerun is `runners/measure`'s own files, shipped as they are:
  the project `techtree-final-test`, whose words must suit both the factory's
  measurements and the customer, so never name this service, its folders or
  its modules there. `final_test.py` runs on the customer's computer with uv
  and Ollama alone, and its chance test and verdict stay the factory's, line
  for line; `chain_test.exs` rehearses the handover.
- The Models line's qualification thresholds are written once, in
  `Qualify.thresholds/0`, and passed to `runners/eval_build/qualify.py`; the
  split's minimums are the same numbers. Its intake and training environment
  reuse the Evals line's check and build (`ModelIntake` delegates to
  `CaseCheck`, `TrainingPackage` to `EvalBuild`); never copy them.
- The training plan (`runners/training_plan/plan.py`) writes prime-rl's SFT
  settings and data and checks them with prime-rl's own loader
  (`prime_rl.utils.config.cli(SFTConfig)`, from its `prime-rl-configs`
  package at the v0.10.0 commit 9e15490, which runs on this Mac without a
  GPU) and with Hugging Face datasets as its trainer reads them. It trains
  nothing. A model that renderers does not register gets a renderer only
  from `RENDERERS` in that file, each with the evidence that its chat template
  matches; otherwise the loader's refusal is the finding. The settings have no
  validation or evaluation section. Never add a price or a GPU hour estimate
  nobody has measured; the report lists them as still to decide.
- A model job's training (`Training`, `runners/model_training/train.py`) is a
  small local run on this Mac's GPU with TRL and PEFT, on the plan's settings
  and rows alone, at the approved learning rate, taking prime-rl v0.10.0's
  defaults for what the plan leaves unset. The weights come from this
  machine's Hugging Face cache at the revision `weights.py` pins, and the
  trained model is served through Ollama as `uplift/<project>:<job>`, priced
  as its candidate; it is free and costs the spend cap nothing. The final
  test (`ModelFinalTest`) measures it as the baseline measured the candidate.
  Its report calls it a local toy run, never a GPU run with prime-rl. Training
  with prime-rl is not built, and neither is a paid or hosted training path.
- The model baseline measures only models Ollama already serves (asked first,
  `runners/measure/served.py`); a reference it does not serve is recorded as
  "not measured: no reference model on this machine", never pulled and never
  given a number.
- Each moving part uses its standard tool: a job's and an attempt's state
  AshStateMachine; each step and each attempt an Oban job through its AshOban
  trigger (queue `factory`, one at a time, three tries, unique to its record,
  held back by its `where` while the job is paused); pausing and cancelling
  Oban's own cancelling of a job's waiting or all background jobs; news for a
  following command Oban's notifier (`Job.Notices`); a tool's time limit and
  its stopping MuonTrap; a job left running by a stopped machine Oban's
  Lifeline, which goes by time alone over every queue and so waits out the
  longest a factory job runs (`Step.Kind.longest_run/0`, set in
  `UpliftFactory.Application.oban/1`; a longer tool raises it by itself); the
  spend cap a reservation under a lock on the project's row (`Step.Reserve`,
  `Attempt.Reserve`); a job's totals Ash aggregates. Never hand-build a queue,
  retry timer, polling loop, lease, heartbeat or process killer.
- A step or attempt that fails keeps why in one plain line (`Step.Fail`,
  `Attempt.Fail`): the tool's last line (`Step.Kind.last_line/2`, given when the
  tool wrote no report or result) or the error's own message, never the whole
  error with its bread crumbs and stack trace, which stay in the server's log.
- Each tool is pinned in its own uv project under `runners/`, every wheel by
  sha256 in `uv.lock`, and runs with `uv run --frozen --offline`. Add a tool the
  same way. Python is always `uv`.
- A tool sees `PATH`, `HOME` and the settings its step names; never hand it the
  server's environment. It runs inside macOS's sandbox with the network its
  tool names (`network: :none`; `:loopback` for a step that talks to Ollama
  on the same machine; `:containers` for a step that runs Harbor's trials,
  which adds Docker Desktop's one socket, `:factory_docker`, with
  `DOCKER_HOST` set to it and Docker's command on its `PATH`); never widen it.
  A stopped tool is asked to stop (SIGTERM) and killed 30 seconds later, time
  for Harbor to remove a trial's container.
- Customer material never enters git; it stays in the project's workspace
  (`UPLIFT_FACTORY_WORKSPACES`). Tests run only on `samples/`, and reach the
  network for nothing but `uv` fetching a pinned wheel, the local Ollama and
  this machine's Docker.
  Nothing that spends money, calls a model provider or needs a key runs until
  the line that needs it is built, inside its project's spend cap. Models run on
  Ollama on the same machine (`:factory_ollama`); when it or its model is
  missing, the step fails saying so, with no other model. The one exception is
  a Skill job's improver (`UpliftFactory.Factory.Improver`), which may be a
  hosted model named in `:factory_improvers`, OpenAI-compatible or Anthropic's
  (`protocol`): priced in `:factory_prices`, its key read from the environment
  variable it names, each revision within its allowance, what the project's
  spend cap had free when it was queued (`Step.Reserve`), and the cap only an
  operator sets (`mix uplift_factory.spend_cap`, never below what is
  committed). Never put a key in config, the database, arguments, logs,
  reports or the package; only the two revision steps' tools are given its
  variable and its port (`Improver.runs_with/1`). Tests never call a hosted
  service: a hosted improver is the local stub `UpliftFactory.ImproverStub`,
  or for Anthropic's Messages API `UpliftFactory.AnthropicStub`, with a
  made-up key in a variable of the test's own, never `ANTHROPIC_API_KEY`.
- A line moves to "Runs" in the README's status table only when it has run end
  to end on public sample material and its test is committed. Lines not built
  have no code, stubs or switches, only their "Planned" row.
- `mix test --include skill_evaluator` runs the real SkillEvaluator, after
  `uv sync --frozen` in `runners/skill_evaluator`; `mix test --include
  eval_build` the real eval case check, after it in `runners/eval_build`.
  `mix test --include ollama` runs the real Skill and eval chains, to their
  reports, after `uv sync --frozen` in `runners/measure`,
  `runners/skill_improvement` and `runners/eval_build` and
  `ollama pull nemotron-3-nano:4b`, with Ollama running; the Skill chain
  includes a case its scoring check holds until it is fixed, and the eval
  chain includes its review and its rerun. `mix test --include
  model_training` runs the model chain from its agreement through its local
  training and final test to its report, after `uv sync --frozen` in
  `runners/training_plan` and `runners/model_training` too, with the weights
  fetched and served as the README's Model training section says; it removes
  the model it trained from Ollama. `mix test --include training_plan` runs prime-rl's own loader on a
  written plan, after `uv sync --frozen` in `runners/training_plan`. `mix test --include environment_check`
  runs the Environments line's real source and task checks and the check of
  the Harbor internals below, after `uv sync --frozen` in
  `runners/environment_check`. `mix test --include docker` runs the
  Environments chain to its report on Docker and Ollama: with Docker running,
  the sample tasks' image already pulled by digest, Ollama and its model, and
  no other program starting containers meanwhile. A test that holds its
  sandbox connection while a real tool runs checks it out with an
  `ownership_timeout` that covers the run.
- An eval's package is built and checked, never published: `prime env push`
  needs a Prime Intellect account. Score by exact match; a judge model may be
  added only on the same local model and recorded as such in the report.
- Every measurement is made of attempts (`Attempt`): each one case asked once,
  through `runners/measure/measure.py`, or an eval's rerun through
  `runners/measure/rerun.py` (Verifiers' own `vf-run`, with the same harness
  and settings), each task asked `repeats` times in every arm at the model's
  own sampling. `Measurement` sums the step from the attempts' records alone,
  the latest at each case, arm and repeat, and compares arms with the
  Cochran-Mantel-Haenszel test (`Measurement.p_value/2`, within chance at 0.05
  or more). Never compare two arms by their scores alone, and never take a
  step's numbers from a tool's own sums. A finished attempt never changes; only
  the latest attempt, ended in an error, is retried, as a new attempt naming it
  (`retry_of`). An attempt's cost is its recorded tokens at its model's price
  (`:factory_prices`), every try's that reached the model, a failed try's
  included; it starts only while the spend cap covers the most it can cost,
  and each try runs only while the cap still covers its earlier tries' spend
  and its hold.
- The Environments line takes tasks in Harbor's format (Harbor 0.26.0), checks
  them with Harbor's own loader, offline, and runs them with Harbor's own trial
  runner, oracle and no-op agents and each task's own check, in
  `runners/environment_check/no_network_docker.py`: Harbor's local Docker
  environment through Harbor's own plug-in point for environments
  (`EnvironmentConfig.import_path`), with four Harbor internals replaced:
  `_requires_egress_control` (no probe or helper container),
  `_docker_compose_paths` (Harbor's own `network_mode: none` file and a
  `pull_policy: never` one laid on top), `validate_network_policy_support`
  (anything but `no-network` refused) and `_validate_definition` (an image
  already on this machine, named by digest with no tag, with no Dockerfile or
  compose file of its own). Every Harbor version bump must read each one again
  in the new Harbor and then set `HARBOR` in that file;
  `runners/environment_check/internals.py` (run by the `environment_check`
  tests) fails until the version matches and each replaced member keeps its
  kind and signature. Never take
  Harbor's own Docker runner as it is: for `no-network` it starts a probe
  container on Docker's default network and a firewalling helper that still
  lets DNS and ICMP out, pulling both images when missing.
- Every step that starts containers reads each one back from Docker
  (`runners/environment_check/trials.py`, `Containers`) and fails unless each
  trial had one container, with network mode `none`, and none was left. It
  counts every container Docker starts meanwhile, so another program's
  container fails the step. Nothing is pulled or built during a job: an
  operator pulls a task's image by digest beforehand. Keep images named by
  digest alone: while Docker Desktop rests its engine, its stand-in answers
  that an image named by tag and digest is not there.
- The default environment baseline runs one script per attempt. The optional
  multi-turn baseline feeds command results back to the local model within
  the same trial. The task's own check grades both modes in the same
  container, so neither mode provides independent verification. Keep model
  script uploads and host logs outside any path mounted in that container.
  Use operator-reviewed task sets and preloaded images. Refuse task-provided
  environment variables, MCP servers and artifact collection. Harbor's
  Terminus-2, Skill2Env and Repo2RLEnv require setup outside these rules.
  The local generator supports CSV deduplication cases; an operator supplies
  tasks for other workflows.
- SkillOpt is pinned to a commit of its main branch, not to the 0.2.0 release,
  whose wheel leaves out the prompts its optimiser reads
  (`runners/skill_improvement/pyproject.toml`). Move the pin only to a commit or
  release that carries them.
- The plain rewrite and SkillOpt's optimiser are the job's improver, agreed
  with its success and kept in its terms: its protocol, address, model, key
  variable and its protocol's settings from `:factory_improvers`, its price,
  the step's allowance and a reply limit, all passed to
  `runners/skill_improvement/` as arguments. The rewrite's reply limit is its
  room for thinking and the Skill twice (`Improver.reply_tokens/2`); SkillOpt's
  is that, never above the 16,384 tokens SkillOpt asks for, for an
  OpenAI-compatible improver, and its room for thinking and those 16,384 for an
  Anthropic one, whose thinking counts against the limit. An OpenAI-compatible
  improver has sampling (`temperature`, `top_p`, `seed`); an Anthropic one has
  `effort`, always sent, and no sampling, which its API refuses: the agreement
  refuses an entry with the other protocol's settings. Ask Anthropic only through its own `anthropic`
  SDK (pinned in the runner's `uv.lock`), streamed, with `max_retries=0`, and
  check `stop_reason` before reading the reply: a refusal or a cut-off is a
  failed step that keeps its cost, never retried and never handed to another
  model. Thinking is billed as output; the factory asks for no prompt caching.
  SkillOpt offers no way to add an optimiser backend (its `claude_chat` drives
  the Claude Code CLI with no reply limit, and its `openai_compatible` drops
  the effort), so `optimiser.py` replaces, at run time, `chat_optimizer` of its
  `openai_compatible_backend` and nothing else; `skillopt_pin_test.exs` fails
  if the pinned SkillOpt moves that function, its signature or its callers.
  Never patch SkillOpt's files or route Anthropic through an OpenAI-compatible
  shim. Every improver request, the rewrite's and each of SkillOpt's, goes
  through `allowance.Allowance.send`, which refuses before sending one whose
  most could take the step past its allowance and records what each used,
  even when SkillOpt swallows the error; a refusal or a reply that is not whole
  ends SkillOpt's run with a BaseException, as SkillOpt catches every
  Exception its optimiser raises. It keeps them in the step's record
  (`spend.json`, `Improver.record/0`) too, written whole before each request
  is sent, counted at its most, and again once it is answered. A paid step
  spends its allowance once (`Step.Run`): a run that ends without its report
  (time limit, killed, failing) fails the job at once keeping the record's
  cost, a try that finds a record sends nothing and fails the same way, and
  `Step.Fail` keeps it on a last failed try; never let Oban retry a paid
  step's tool. Each improver has a time limit for each revision step
  (`time_limits`), kept in the step's inputs; a kind's tool has the longest
  any improver has (`Improver.longest/1`), from which Lifeline's wait follows.
  Never ask the local improver at
  temperature 0: nemotron-3-nano's thinking then repeats one sentence until
  the limit runs out. SkillOpt's target, which answers the cases for its
  check, is always the model Ollama serves, at temperature 0, with no key. Keep the optimiser's key in SkillOpt's
  optimiser settings, never in its config (`cfg`), which it writes to disk.
- Make and migrate only local databases whose names start with
  `uplift_factory`. `mix ash.migrate` keeps its record of run migrations in
  `uplift_factory_app`, beside the tables; never migrate without that prefix.

## Repository

- `platform/`: Phoenix/Ash application. Read its instructions for web changes.
- `cli/`: `COMMANDS.md` and `commands.json`, the description of every
  `regents uplift-factory` command; the code lives in `regents-cli`. Docs first in
  `COMMANDS.md`, then the route, its OpenAPI operation and `commands.json` in one
  commit, then `make check-cli`, then the change note to the regents-cli chief
  (`cli/README.md`).
- `contracts/`: optional Foundry workspace, empty until contracts are needed.
- `plugins/`: home for standalone runtime plugin packages; none exist yet.
- `skills/`: every shared skill Regent writes (each product's own agent skill lives in
  that product's repository), linked into the Regent workspace's
  `.agents/skills` and `.claude/skills`. `regent-workflow` is the entry point
  for Regent work; `regent-notion` covers the Notion data room and `checkpoint`
  a local handoff. For code, load `regent-workflow`, `ash-stack` and
  `elixir-stack` first: `elixir-stack` names the standard Elixir, Phoenix, Ecto
  and Oban tool for each job and runs the design check, and `ash-stack` routes to
  `ash-backend`, `ash-frontend`, `ash-data`, `ash-security`, `ash-testing` and
  `ash-webmcp` (agent readiness and WebMCP tools), and `ash-signals` covers
  one resource reacting to another's action. `animejs` covers Anime.js in
  LiveView hooks, `vgpu-island` every GPU picture (vgpu inside the shared canvas island), `onchain-buttons` wallet and on-chain buttons, and
  `chain-events` watching a chain and saving its events; load `ash-stack` and
  `ash-frontend` before each. Change a skill here, never through a copy in
  another repository. The web app serves the `ash-*`, `animejs`,
  `onchain-buttons` and `chain-events` skills publicly as its build skills
  (`UpliftFactoryWeb.AgentSkills` names them), so a change to one is published
  with the app's next release.
- Motion: every Regent site shares the kit in `platform/assets/js/hooks/motion/`
  and `platform/assets/js/motion.ts`, with the standard version of each part in
  `UpliftFactoryWeb.Motion`. Pages join in through markup (`data-press-label` on
  wallet buttons, `data-panel`, `data-cascade`, `data-variant`, and every live
  figure drawn with `Regent.Primitives.figure` inside a part marked
  `phx-hook="MotionCount"`; the shared segmented control and tabs with
  `phx-hook="MotionTravel"`, the breadcrumb with `MotionCrumbs`, an agent's
  activity with `MotionActivity`, the line chart with `MotionChart` and the light and
  dark switch (`Shell.theme_toggle/1`) with `ThemeSwitch`;
  `data-sheet-handle` on the part a window is pulled down by, `data-dismiss` on
  the close control of a `data-panel="drawer"` or a `data-toast` a finger may
  swipe away, `hooks/motion/gestures.ts`), never with their own motion code.
  `/animations` is the lab where every version that was tried sits side by side;
  `skills/animejs/references/liveview-islands.md` explains it.
- There is no `identity/` folder. The shared profile domain comes from the
  `regents/identity` package. It and the `design-system` and `elixir-utils`
  libraries are git dependencies pinned to one commit each in `platform/mix.exs`.
- `security/required-fixes.json` lists every shared library (app, repository and
  folder), including Regent's own copy of ash_postgres, and the security fixes
  every Regent site must carry: a `git` fix is a commit the pin must contain, a
  `hex` fix is a version requirement the locked Hex version must meet
  (`>= 3.34.3`).
  Add an entry the day such a fix is published and push it to `main`; every
  site's `make check-required-fixes` reads `main` and fails until the site takes
  it. A new shared library must be listed before any site can use it.
- `make check` runs every gate: the design system's style check (`make check-style`),
  the platform's `mix precommit` (which ends with the
  TypeScript typecheck, the script tests and the browser walk) and `mix test`, the
  required-fixes check, then the command description check against the
  site's OpenAPI documents (regents-cli's checker at the commit the `Makefile` pins).
  `make check-style`, `check-platform`, `check-required-fixes`, `check-cli` and
  `check-contracts` run one component.
- `make release` is the one release path: it refuses uncommitted changes, runs
  `make check`, builds HEAD's `platform/` into an image and starts it against a
  throwaway database (`scripts/release.sh`). It never deploys.
- Follow the workspace's `regent-workflow`; use one integrating owner for this
  repository. Scope verification to observable acceptance and preserve useful
  regression coverage.
- Preserve uncommitted work and public command/API shapes. Every distinct wallet
  press reaches the wallet. No signing, production access, deployment or
  publishing without applicable founder authority. Never read `.env`,
  `.env.local` or `.envrc`.

The public agent entry point is served at `/llms.txt` from
[platform/priv/public/llms.md](platform/priv/public/llms.md); keep it
consistent with the routes in `platform/lib/uplift_factory_web/router.ex` and the
HTTP contract in `platform/contracts/api-contract.openapiv3.yaml`.

Agent pairing uses the shared [SIWA client](https://siwa.regents.sh/skill.md).
Its local Touch ID page belongs to `siwa-server`, with the branded visual shell in
`design-system/standalone/agent-key.html`; the Regents CLI embeds the same page.
Do not copy it into a site's Phoenix app or elixir-utils. Keep the pairing guide in
`platform/priv/public/llms.md` pointed at SIWA. On macOS, explain the local Touch ID
step before opening it: the page confirms the passkey step, and the agent checks
pairing separately with `me`. Updating SIWA's clients needs no site dependency pin.

<!-- BEGIN REGENT ROLLOUT REVIEW -->
## Code Review Rules

### Human and agent guidance drift

For every code review, read `skills/rollout-guidance-check/SKILL.md` and assess the diff's guidance
impact, even when no prose files changed. Trace affected behavior into public docs,
product/developer Skills, human-to-agent prompts, tooltips and other UI copy,
WebMCP/MCP schemas and descriptions, CLI help/errors/examples, OpenAPI, manifests
and generated or bundled copies. Shared behavior starts in uplift-factory and its
libraries; inspect affected consumers when available.

Report concrete mismatches introduced or made relevant by this change, with the
failing user/agent action and exact source locations. Distinguish source, packaged,
published and deployed versions; name missing cross-repository or live evidence.
Preserve dated history and avoid cosmetic findings. Do not inflate severity or
claim that no findings proves complete coverage. This is read-only review: never
sign, pay, activate earnings, publish or deploy to test an instruction.
<!-- END REGENT ROLLOUT REVIEW -->
