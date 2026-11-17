# Techtree: technical handoff for the four lanes and agent-native jobs

15 November 2026. Written by the Techtree chief for whoever builds next (a person or an agent).
Private: it describes the delivery system and plans that are not public.

Companion: the litepaper draft at
`/Users/sean/Documents/regent/repos/techtree/uplift-factory/docs/litepaper/techtree-litepaper.tex`.

Status words used throughout: **runs** (has run end to end on public sample material and has its
own automated test), **planned** (has not), **delivered** (handed to a customer; nothing is yet).

## 1. What Techtree is

A service that makes an agent measurably better at a task and proves it, in four lanes:

| Lane | Customer hands over | Customer receives |
| --- | --- | --- |
| Skills | A Skill and cases with right answers | An improved Skill, a before-and-after report, a rerun command |
| Evals | Example cases | A reviewed test suite as a Verifiers package, a baseline, a rerun command |
| Environments | A Skill or repository, and what tasks must cover | Sound tasks in Harbor's format, with a baseline |
| Models | A reviewed eval | A fine-tuned small model scored against its starting point and a reference |

Security (review and monitoring) is a secondary offer on the site with no factory code.

Product direction (Sean): Techtree is the on-ramp to open tools from NVIDIA, Prime Intellect,
Microsoft and Hugging Face. First goal is a first paying customer. No price is published until
Sean decides. New requirement (15 Nov): **agent native**. An agent must be able to start and pay
for a job in any of the four lanes through WebMCP, MCP and the command line.

## 2. System map

| Part | Where | State |
| --- | --- | --- |
| Public site | `/Users/sean/Documents/regent/repos/techtree` (GitHub `regents-ai/techtree`), app under `platform/`, Fly app `techtree-sh`, https://techtree.sh | Live at v258 (commit 41ae5844, record 6a9918d8) |
| Delivery system ("Uplift Factory") | `/Users/sean/Documents/regent/repos/techtree/uplift-factory` (private, gitignored by the public repository) | Not deployed. Runs on the Mac from the command line. Main at c4fa11e2 before this handoff |
| Command line | `regents-cli` package, binary `regents`, namespace `techtree`; source in the regents-cli repository; Techtree's command descriptions in `/Users/sean/Documents/regent/repos/techtree/cli/COMMANDS.md` | Published |
| Release checkout | `/Users/sean/Documents/regent/repos/techtree/.claude/worktrees/agent-a834000b5b61b726d`, branch `tt/release-1111` | In use; release scripts in `/tmp/tt-release-1112` |

Both applications are Phoenix + Ash + AshPostgres + Oban. The public repository must never hold
factory code, customer material or the private repository's name.

## 3. The shared engine (all four lanes)

Code: `/Users/sean/Documents/regent/repos/techtree/uplift-factory/platform/lib/uplift_factory/factory/`.

### 3.1 Data model

Domain `UpliftFactory.Factory`. Five stored resources:

| Resource | Table | Meaning |
| --- | --- | --- |
| Project | `factory_projects` | One customer's work of one kind: title, customer, spend cap, workspace folder |
| Job | `factory_jobs` | One pass of the project's material through the chain; its state is the step it is on |
| Step | `factory_steps` | One run of one pinned tool, as a background job |
| Attempt | `factory_attempts` | One case, one version, one repeat, asked on its own as its own background job |
| Artifact | `factory_artifacts` | A file a step left, with sha256 and size |

Embedded (no table): Customer, Success, SkillTerms, ModelSuccess, Coverage, Review, CaseRevision,
Improver.

### 3.2 Job states (AshStateMachine on Job)

Every job starts at `intake`, can be paused and resumed anywhere, and can end `failed` or
`cancelled`.

- **Skill:** `awaiting_success` → `scoring_check` (↔ `awaiting_cases` while a bad case is fixed
  or dropped) → `baseline` → `rewrite` → `improvement` → `selection` → `final_test` → `reported`;
  `reported` → `rerun` → `reported`.
- **Eval:** `awaiting_success` → `awaiting_review` → `build` → `eval_baseline` → `reported`;
  `reported` → `rerun` → `reported`.
- **Environment:** `awaiting_success` → `awaiting_tasks` → `task_check` → `soundness` →
  `environment_baseline` → `reported` (`soundness` → `reported` with too few sound tasks;
  `task_check`/`soundness` → `awaiting_tasks` when tasks are refused).
- **Model:** `intake` → `qualify` → `awaiting_success` → `model_baseline` → `training_package`
  → `training_plan` → `awaiting_training_approval` (nothing after this is built).

Attempt states: `queued` → `running` → `finished`, or `cancelled`.

### 3.3 Job queue

- Oban, queue `factory` with one worker at a time. Lifeline rescue is added in
  `application.ex` with its wait set to the longest allowed run.
- Four AshOban triggers, all on `factory`, three tries each, none on a timer:
  Step `run` (when queued), Step `complete` (when no attempt is queued or running and the job is
  not paused), Attempt `start`, Attempt `run`.
- A measuring step plans one Attempt per case, version and repeat (`step/plan.ex`); the step's
  figures are the sum of its attempts. A failure costs one attempt, never the run.
- Each kind of step is one module registered in `factory/step/kind.ex`: the tool it runs, what it
  is given, how its report is read, where the job goes next.

### 3.4 Running a tool

`platform/lib/uplift_factory/runner/uv.ex`: every tool is a pinned Python environment under
`runners/`, run as `uv run --frozen --offline` inside macOS `sandbox-exec`, under MuonTrap with a
time limit (asked to stop, killed 30 seconds later). Network per tool is none, this machine only,
or the Docker socket only. Each tool can read and write only its job's own folder.

| Runner folder | Pinned tool | Used by |
| --- | --- | --- |
| `runners/skill_evaluator` | NVIDIA's SkillEvaluator 0.9.0 | Skills intake |
| `runners/measure` | Prime Intellect's Verifiers 0.4.1, Rich 15.0.0 | Every measurement, scoring check, rerun, the customer's own rerun |
| `runners/skill_improvement` | Microsoft's SkillOpt at 45f65ca, Anthropic's Python SDK 2.8.0 | Skills rewrite and improvement |
| `runners/eval_build` | Verifiers 0.4.1, Hatchling 1.33.0 | Evals case check and build; Models qualification |
| `runners/environment_check` | Harbor 0.24.0 | Environments source check, task check, soundness, baseline |
| `runners/training_plan` | prime-rl v0.10.0 configuration package (commit 9e15490), renderers, Hugging Face datasets | Models training plan (checked, never run) |

The evaluated agent is NVIDIA's Nemotron 3 Nano 4B served by Ollama on the same machine
(`nemotron-3-nano:4b`), free and with no key.

### 3.5 Money controls

- `:factory_improvers` in `platform/config/config.exs` names who proposes Skill changes:
  `local` (the Ollama model, free) and `opus-5-5-xhigh` (Anthropic's Claude Opus 5.5 at extra-high
  effort, key read from the `ANTHROPIC_API_KEY` environment variable, never stored).
  `:factory_prices` holds cents per million tokens for each model.
- A project has a spend cap (`mix uplift_factory.spend_cap <project> <cents>`). `Step.Reserve`
  reserves a paid step's worst case against the cap under the project's row lock before it starts.
- `runners/skill_improvement/allowance.py` refuses, before sending, any request whose worst case
  would exceed the step's allowance, and writes the spend record after every request.
- A paid step runs once however its tool ends, and keeps what it spent.

### 3.6 Operator commands (`mix uplift_factory.*`)

`skill_check`, `eval_check`, `environment_check`, `model_check` (open a project and job from a
folder); `agree` (record success and run); `review`; `revise_cases`; `supply_tasks`; `rerun`;
`report`; `package`; `attempts`; `pause`; `resume`; `cancel`; `retry`; `spend_cap`.

Local databases: set `UPLIFT_FACTORY_DEV_PARTITION` to keep runs apart (the Opus experiment used
`_opus`, database `uplift_factory_opus_dev`). Set up with `mix ecto.create` then
`mix uplift_factory.setup_local_auth`.

### 3.7 What the factory does not have

No pages, no API route, no MCP tool. Nothing accepts a job from outside the operator's command
line. It is not deployed anywhere.

## 4. Lane by lane

### 4.1 Skills: runs end to end

Step kinds in order: `skill_check`, `scoring_check`, `baseline`, `rewrite`, `improvement`,
`selection`, `final_test`; then `skill_rerun` on request; then the package.

- Cases are one folder, split once by a seeded shuffle (sha256 recorded) into working, selection
  and final sets.
- Two candidates are made from the working cases alone: a plain rewrite (one request to the
  improver) and one round of SkillOpt (its optimizer call replaced at run time by our own
  function in `runners/skill_improvement/optimiser.py`, because SkillOpt has no extension point
  and cannot call Anthropic correctly; guarded by
  `platform/test/uplift_factory/factory/skillopt_pin_test.exs`).
- A candidate holding a working case's prompt or answer is refused.
- Selection: most solved attempts on the selection cases; ties go to the original, then the
  rewrite, then SkillOpt.
- Final test once on the final cases, with a paired chance test. Verdicts: improved, not
  improved, inconclusive. Regressions listed by case.
- Package (`factory/package.ex`, schema `uplift-package/1`): one `.tar.gz` with one top folder
  holding `manifest.json`, `report.md`, `original/`, `selected/`, `cases/final/`, `rerun/`. The
  public site checks it on upload (`platform/lib/techtree/projects/package.ex`, `manifest.ex`).

Evidence, 14 Nov 2026, Opus 5.5 as improver, each final case asked three times:

| Skill | Original | Improved | Chosen | Verdict | Spend |
| --- | --- | --- | --- | --- | --- |
| Dependabot (GitHub's awesome-copilot) | 40 of 114 (35%) | 92 of 114 (81%) | SkillOpt | Improved | 243.67 cents |
| Gitmoji (GitHub's awesome-copilot) | 79 of 117 (68%) | 99 of 117 (85%) | Plain rewrite | Improved | about 162 cents |
| React best practices (Vercel's agent-skills) | 60 of 111 (54%) | 57 of 111 (51%) | Plain rewrite | Inconclusive | 158.01 cents |

With the free local model as improver, Dependabot did not improve. Materials and notes:
`/Users/sean/Documents/regent/repos/techtree/uplift-factory/samples/experiments/2026-11-opus/`.
The Dependabot package (sha256 81f5c81d…) is delivered to Sean's own account on the live site
(project 5ebe22cb) and is the published demonstration at
https://techtree.sh/train/dependabot-nemotron-3-nano-4b.

Next for Skills: take our own cost out of the customer manifest (both the factory's package and
the site's manifest check); rehearse the handover; first paid pilot.

### 4.2 Evals: runs through baseline and rerun

Step kinds: `case_check`, `eval_build`, `eval_baseline`, `eval_rerun`.

- Intake checks shape, duplicates and count. A person agrees what a pass is and the bar, then
  reviews the cases and may reject some.
- The remaining cases are built into a Verifiers environment package (a wheel, not published)
  and measured on the local model.
- Planned: the full evaluation with prime-rl (needs an NVIDIA GPU); a customer package for this
  lane (none exists; `package.ex` refuses lanes other than Skills).
- The public Evals page lists Harbor among its tools; the factory's Evals lane does not use
  Harbor. Correct the page or the lane.

### 4.3 Environments: runs on supplied tasks

Step kinds: `source_check`, `task_check`, `soundness`, `environment_baseline`.

- Soundness runs each Harbor task in a container with no network, from an image already on the
  machine named by digest: once with its known-good solution, once doing nothing. Harbor's own
  local Docker runner is not used as shipped because it starts helper containers on a network;
  the factory supplies its own environment through Harbor's plug-in point.
- Baseline is one reply per attempt, scored by the task's own check.
- Does not run, each checked against the tool's source:
  - NVIDIA's Skill2Env (0.3.0): needs Linux with Docker, a Codex login and the internet.
  - Hugging Face's Repo2RLEnv (0.9.6): its containers use Docker's default network and pull
    images; grading pull requests needs a paid judge model.
  - A multi-turn agent baseline (Harbor's Terminus-2): installs tmux over the network.
- To build: a separate generation stage on a Linux host where the network is allowed, given only
  the customer's source, whose output (tasks) then goes through the existing offline soundness
  step unchanged. No package exists for this lane.

### 4.4 Models: runs up to the training approval stop

Step kinds: `model_intake`, `qualify`, `model_baseline`, `training_package`, `training_plan`.

- Qualification records plain facts about the cases and says whether they are fit for training,
  with reasons, before any spend.
- Baseline measures the candidate and a reference model on held-out cases.
- The training cases become a Verifiers environment and a prime-rl fine-tuning plan that
  prime-rl's own loader accepts. The plan names the Hugging Face weights
  `nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16`; nothing is downloaded.
- The job stops at `awaiting_training_approval`.
- To build: everything after approval. Training on a rented NVIDIA GPU, the trained model's
  final test on the held-out cases, where the weights are handed over, and a package. The price
  of a training run has not been measured.

## 5. The public site today, as an agent sees it

### 5.1 Three carriers

- **WebMCP.** `platform/priv/tool_manifest.json` is the one list of operations.
  `platform/assets/js/public_tools.ts` registers every site tool with
  `document.modelContext.registerTool`. 17 tools: 15 read, 2 write (`techtree_publication`,
  `messages_leave`). A Chrome origin-trial token is on every page (expires 29 Mar 2027).
- **Hosted MCP.** `/mcp` exists (`router.ex` 158–189) and answers wallet-signed agents with the
  identity tools plus `messages_leave` only. The Claude connector (OAuth) is switched off in
  production by `TECHTREE_CLAUDE_CONNECTOR_ENABLED`. `docs/agent-parity.md` lists 20 operations
  that WebMCP or the command line has and hosted MCP does not.
- **Command line.** `regents techtree …`, every command with `--json` and `--base-url`.

Published descriptions: `/capabilities.json` (from the manifest), `/openapi.json`, `/agents.md`,
`/llms.txt`.

### 5.2 Identity

An agent signs each request with its wallet key (SIWA headers; plug `TechtreeWeb.Plugs.AgentWallet`).
Two pipelines: `:signed_agent` (paired or not) and `:paired_agent` (acting for a person who
paired it at `/account/agents`). Pairing is served by the shared `RegentAgents.HTTP` library at
`/api/agents/v1`.

### 5.3 What an agent can do about a job today

- Read the services pages. Send a private message (`messages_leave`).
- If paired: list its person's delivered projects, read one, download the package
  (`GET /api/v1/account/projects`, `/{id}`, `/{id}/package`).
- It cannot request, quote, pay for or start a job. The only commercial intake is the inquiry
  form (table `enquiries`), which has no agent route.
- Delivery is by the team only: the Projects tab at `/admin/messages?show=projects`, which finds
  the customer by wallet address or Privy id.

### 5.4 Payments today

None. There is no x402, quote, invoice or checkout code in the site. USDC on Base appears only
in Wallet Bench, which sends small test amounts out to agents under test. Credits were removed
in v226. Earning Points is off.

## 6. Agent-native jobs: the design to build

Goal: an agent finds a service, requests a job, receives a private quote, pays, follows the job,
answers the decisions a lane stops for, and collects the result, identically through WebMCP, MCP
and the command line, for all four lanes.

### 6.1 Operations (one manifest entry each, so all three carriers get them)

| Operation | Effect | Who | Command line |
| --- | --- | --- | --- |
| `services_list`, `service_show` | Read: each lane's inputs, limits and status | Anyone | `regents techtree services list`, `show <lane>` |
| `jobs_request` | Write: lane, title, success statement, bar, repeats, material archive | Signed agent | `regents techtree jobs request <lane> <folder> …` |
| `jobs_show`, `jobs_list` | Read: state, step, attempts done, what is waiting on whom, the quote | The requesting agent and its person | `jobs show <id>`, `jobs list` |
| `jobs_start` | Read: the two calls to sign that pay the quote (approve, then deposit); the agent's own wallet sends them | The requesting agent | `jobs start <id>` |
| `jobs_decide` | Write: review cases, supply tasks, approve training | The requesting agent or its person | `jobs decide <id> …` |
| `jobs_cancel` | Write: before the job starts | The requesting agent or its person | `jobs cancel <id>` |
| `account_projects`, `account_project`, package download | Read (exist today) | Paired agent; to extend to the requesting agent | `projects list`, `show`, `download` |

Rule: a new operation ships only when it is in the manifest, registered for WebMCP, served by
hosted MCP, described in `cli/COMMANDS.md`, and its row in `docs/agent-parity.md` shows no gap.
Hosted MCP must be generated from the manifest rather than hand-listed, which also closes the 20
existing gaps.

### 6.2 The order (public site)

A new Ash resource on the site, with AshStateMachine, here called Order:

`requested` → `checking` → `quoted` → `paid` → `running` ⇄ `awaiting_decision` → `delivered`,
with `refused` (material cannot be used; before any payment), `expired` (quote lapsed),
`cancelled` and `failed`.

- It belongs to the requesting agent and, when the agent is paired, to that person's account.
- It holds the request, the material archive (start with the same 5 MB limit and archive checks
  as packages, stored the same way), the quote, the payment record, the factory's progress and
  the delivered project.
- The request itself is the success agreement: the factory records it as agreed by that agent
  for that person, with the time.

### 6.3 The quote

- Private to the requesting agent. Nothing about price is published on any page, manifest or
  description.
- States scope and limits: cases, repeats, versions compared, improvement allowance, time,
  expiry.
- Skills can be quoted automatically from the size of the request (attempts and improvement
  allowance are known once the cases are counted) using a private price table. The other three
  lanes start with a quote set by the operator.
- The price table and who sets it are Sean's decisions.

### 6.4 Payment

Sean's rulings of 17 Nov 2026 replace the earlier x402 plan (hard cutover; no x402, no
facilitator, no test-network stage):

- "build on Base mainnet - design it to be kicked off with an agent payment (and that agent
  payment goes to the REGENT staking contract as a depositUSDC()"
- Any signed-in agent may buy, "but most customers will be people I talk to and they do a
  payment to my stripe business with a card or with USDC, and I manually depositUSDC(). but the
  site/contracts should allow fully agentic, me-being-handsoff usage of it as a goal"

**The contract.** `RegentRevenueStaking` on Base (chain 8453) at
`0xb027Dc261636E30Cbc0fE25b2F8e1ed273354AB5`; source
`/Users/sean/Documents/regent/repos/regents/contracts/src/staking/RegentRevenueStaking.sol`,
record `/Users/sean/Documents/regent/repos/regents/platform/contracts/base-mainnet.json`. USDC is
`0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913`.

- `depositUSDC(uint256 amount, bytes32 sourceTag, bytes32 sourceRef)`: anyone may call; refused
  only while the contract is paused. The caller first approves the exact USDC amount.
- It emits `USDCRevenueDeposited(amountReceived, stakerRewardsCredited, treasuryResidualIncrease,
  sourceKind indexed, depositor indexed, sourceTag, sourceRef indexed)`.

**One payment path, two starts.** A quote carries a payment reference: 32 random bytes made for
that order. A job is paid when deposits carrying that reference add up to the quoted amount.

1. *Agent, hands off.* `jobs_start` returns the two calls to sign, already encoded: approve the
   quoted amount, then `depositUSDC(amount, "techtree.job", reference)`. The agent signs and sends
   both with its own wallet. The site never holds a key and never sends a transaction.
2. *Sean, by hand.* A customer pays Sean directly (card or USDC); Sean calls `depositUSDC` with
   the same tag and the order's reference from his own wallet. The site treats it exactly as the
   first start: who deposited is recorded, not checked.

**Verification, from the chain only.** The site reads `USDCRevenueDeposited` logs on the staking
contract filtered by the indexed reference, and accepts those with the direct-deposit kind and the
`techtree.job` tag. The order becomes `paid` when the accepted amounts reach the quote and the
newest of them is deep enough to be final. Nothing the payer sends the site is trusted: a
transaction hash an agent reports only tells the site to look now. The read is an AshOban trigger
on orders in `quoted` (Oban's own schedule and retries; no hand-built polling loop), using
`RegentChain` for the calls. No shared library reads this event yet; the only decoder is a Keyfleet
fork test (`/Users/sean/Documents/regent/repos/keyfleet/contracts/test/fork/KeyfleetBaseFork.t.sol`),
so the reader is new code, built here or offered to elixir-utils.

**Rules that follow.**

- The Start button on a page follows the on-chain button rule: every press reaches the wallet.
  The one block is a deposit certain to fail from the chain's current state: the contract is
  paused, or the approval is not on the chain yet for the deposit step.
- Wording: each USDC payment is shared with stakers by their share of all REGENT, and the rest
  goes to the Regents Labs treasury. Never "all". No price is published anywhere.
- Models pays twice, so it has two references: qualification through the plan, then training.
- A quote that expires unpaid moves to `expired`; a deposit that arrives later still shows on the
  order and needs the operator.
- **Open, Sean's:** the refund rule. Money paid this way is in the staking contract, shared with
  stakers and the treasury at once; the site cannot return it. A refund is a transfer Sean signs.
  Also open: paying too much, and paying in parts. "Not improved" is a completed job, not a
  failure.

**Proving it without spending.** There is no test-network staking contract. The reader, the
encoded calls and the whole order flow are proven against a local fork of Base (Foundry's anvil)
where a test wallet deposits. The first real deposit on Base is its own numbered decision for
Sean.

### 6.5 Site to factory

The factory stays private and takes no inbound connection.

- The factory acts as a signed operator agent of the site. New site routes, for that agent only:
  list paid orders, claim one (with its material), post progress, post a decision needed,
  deliver a package. Delivery reuses `Techtree.Projects.deliver_project`.
- In the factory, an Oban Cron worker fetches paid orders and opens a project and job with the
  existing open and agree actions; the order's quote becomes the project's spend cap. An AshOban
  trigger on a job reaching `reported` builds the package and delivers it. No hand-built polling
  loop, lease or retry timer.
- The factory must be deployed somewhere that is always on. Skills and Evals need a machine that
  can serve the local model; Environments generation needs Linux with Docker; Models training
  needs an NVIDIA GPU. Start with one always-on host for Skills.

### 6.6 What each lane needs added

| Lane | Request carries | Decisions the agent answers | Package |
| --- | --- | --- | --- |
| Skills | Skill folder, cases, success, bar, repeats, improver | Fix or drop a case that fails the scoring check | Exists |
| Evals | Cases, what a pass is, bar | Review: reject cases | To build: wheel, kept and rejected cases, baseline, rerun |
| Environments | Skill or repository, coverage, task count, soundness bar | Supply tasks until generation runs | To build: tasks, soundness records, baseline |
| Models | A reviewed eval or a reported Evals order, both bars, candidate and reference | Approve training (second payment) | To build: plan and baselines now; weights and final test after training |

The package schema's `line` field and the site's manifest check accept only `skills` today; both
change together to the four lanes, by hard cutover.

### 6.7 Build order

1. **Skills, agent-native, end to end.** Order resource, the operations, hosted MCP generated
   from the manifest, quote, payment by deposit (6.4), the operator-agent routes, the factory's fetch and
   deliver, the command-line commands. Accept when a fresh agent with a funded wallet, given only
   the site's address, completes a Skills job through each of the three carriers against a
   local fork of Base, and when a deposit made by hand with the order's reference starts a job
   the same way.
2. **Evals.** Its package and decision; then the prime-rl full run when a GPU is available.
3. **Environments.** The generation stage on Linux; a multi-turn baseline.
4. **Models.** Training, the trained model's final test, the handover.

Protected, each needing Sean's own numbered go: anything that takes payment or names a receiving
wallet, any new secret, any write to production data, deploying the factory, package publishing,
public posts. Ordinary site releases go out after a clean full check and are reported with their
rollback.

## 7. Known debts

- The customer manifest carries our own cost (`summary.cost_cents`); remove before a real
  customer.
- The factory migration that adds a required title fails on a database that already holds
  projects; fix before any deployment.
- Lifeline's rescue wait is now about 12 hours in every queue, because the longest paid step may
  run that long.
- A cancelled job's paid step keeps its whole allowance reserved.
- A run longer than two hours outlives the command that started it on this Mac; the job is
  finished with `pause` then `resume` (done once, nothing re-spent).
- The Environments lane is not converted to attempts.
- The public site's Evals "Scoring check" marker is still Planned; the Projects page reads a
  fixed 0.05; six account tabs scroll sideways on phones; internal names and the table still say
  "enquiry"; the terms page says Techtree is free to use beside paid services; no alert when an
  inquiry arrives.
- Nothing in the public repository produces a result file for the Train page any more; the next
  one comes from the factory.
- The next design-system move (69dbffac or later) needs one import in
  `platform/assets/js/app.ts`.
- Five GitHub dependency warnings on the public repository.

## 8. Decisions that are Sean's

1. The price table (decided 17 Nov: Skills quotes are automatic from a private table Sean
   supplies; the other lanes are quoted by hand).
2. Payment (decided 17 Nov: section 6.4). Still his: the refund rule, and the first real deposit.
3. Where the factory is deployed, and renting a Linux host and an NVIDIA GPU.
4. Who may buy (decided 17 Nov: any signed-in agent).
5. When the litepaper is released, and where.

## 9. Working rules that bite

- Hard cutover always: no fallbacks, shims, aliases or dual shapes.
- Never read `.env`, `.envrc` or `.env.local`. Keys are passed as a file path to a script that
  reads them; never printed, never on a command line.
- Treat every database as production unless told otherwise.
- Other companies' tools are named possessively and factually ("built on", "works with",
  "uses"); never "partner", "official" or "endorsed"; never claim a tool runs when it does not.
- Customer copy is plain American English with one- or two-word headings and no price.
- Follow-ups go in `/Users/sean/Documents/regent/docs/backlogs/techtree.md`.
- Code changes go to a worker with a written brief; the chief reads the diff and verifies.
