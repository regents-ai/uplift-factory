# Techtree Swarm Verify

Sean's business plan, given to the Techtree chief on 18 Nov 2026, kept here as written. Private: the prices
below are hypotheses and are not published on techtree.sh. The public page is `/services/swarm-verify`.

## A business plan for an Everystate fork serving 100+ agent swarms

**Build a verification product for the coordination systems behind large agent fleets.** Sell engineering teams a way to find duplicate work, conflicting ownership, budget overruns, and incomplete shutdowns before those failures reach production.

Everystate provides a useful foundation: a Rust TLA+ model checker, structured results, reproducible simulations, and checks that compare execution logs against a model. Its MIT license permits a commercial fork with the required notices retained. [README](https://github.com/mattzcarey/everystate/blob/main/README.md) · [License](https://github.com/mattzcarey/everystate/blob/main/LICENSE)

### 1. First customer and problem

Target **agent platform companies and engineering teams operating 100–500 agents that share tasks, resources, or spending limits**. The buyer is the engineering lead responsible for reliability and inference costs.

Start with one workflow: **claim a task → reserve budget → execute → commit a result → release resources.**

A concrete failure worth paying to prevent: an agent’s lease expires, another agent takes over, and the original agent returns late and overwrites the new result. Similar problems arise around retries, duplicate external actions, and cancellation.

### 2. What the fork adds

Maintain a focused fork with four additions:

| Addition | Customer value |
|---|---|
| **Reusable swarm models** | Check task ownership, stale workers, retries, shared budgets, and parent/child completion without writing every specification from scratch. |
| **Execution adapters** | Connect the model to actual task queues, budget services, and agent lifecycle events. Begin with one customer stack. |
| **Scalable trace checking** | Process ordered events with checkpoints, bounded memory, and explicit detection of missing evidence. |
| **Reproducible failure reports** | Show the first invalid transition, affected agents, and a replay that a coding agent can use to propose a fix. |

The customer’s loop becomes: **change the harness → run checks → reproduce a failure → repair → rerun before release.**

Retain the Rust engine and connect it to Techtree’s Ash/Phoenix application through a service or CLI boundary. Keep general engine improvements suitable for contribution upstream.

### 3. What “100+ agents” means

**Make 100–500 agents the supported operational workload, with measured limits.**

Everystate currently performs exhaustive checking with a single worker and keeps states in memory; its README identifies a few million distinct states as a practical limit. Its trace checker also processes observations in batches. These constraints make a blanket promise of exhaustive whole-swarm verification unjustified. [README limitations](https://github.com/mattzcarey/everystate/blob/main/README.md#not-supported) · [Trace checker](https://github.com/mattzcarey/everystate/blob/main/src/conform.rs)

Use three complementary methods:

- **Bounded model checking:** explore all reachable states within an explicitly defined protocol model.
- **Large swarm experiments:** inject crashes, delays, retries, expired leases, and dropped cancellation messages.
- **Execution conformance:** check whether recorded runs follow the specified rules.

A small model does not automatically establish correctness for 100 agents. Reports must state bounds, assumptions, and missing telemetry. Enforcement belongs in the authoritative queue, budget, or tool service.

### 4. Revenue model

**Start with services, then turn repeated work into a subscription.** These are pricing hypotheses to test:

| Offer | Proposed price | Deliverable |
|---|---:|---|
| Open-source edition | Free | Fork, basic models, local CLI, and examples. |
| Swarm reliability pilot | **$5,000** | One workflow, instrumentation, fault injection, findings, and reproducible regression checks. |
| Continuous verification | **$1,000–$3,000/month/team** | Checks on harness changes, scheduled replay, private reports, and support, with explicit compute and retention allowances. |

Customers supply agent inference. Meter expensive verification workloads separately. Price around supported workflows and usage; agent count alone poorly represents cost or value.

Ten customers averaging $1,500/month would produce **$15,000 MRR**, before pilot revenue. The key margin risk is custom modeling and integration labor.

### 5. Distribution and differentiation

Use **Keyfleet as the first demonstration environment** and sell through Techtree. Publish a concrete case study: a coordination bug, its failing trace, the repair, and the successful rerun.

Distribute a free CLI/Skill that finds one useful failure locally, then offer the paid integration. Recruit three design partners with existing shared-state agent workloads.

The durable advantage should be **reviewed swarm models, reliable integrations, and a growing regression corpus**. Customers can already obtain the underlying checker; they pay for connecting it correctly to their systems and keeping those checks useful.

### 6. Sixty-day validation plan

1. **Days 1–15:** Model task ownership and budget reservations. Demonstrate injected failures in a 128-worker integration workload. Cross-check customer-critical models with TLC.
2. **Days 16–35:** Deliver two paid pilots using real agent workloads. Measure integration effort, actionable findings, replay reliability, and verification cost.
3. **Days 36–60:** Package the common integration, add recurring release checks, and convert at least one pilot to a subscription.

Everystate documents compatibility differences with TLC, so checker validation should remain part of the product’s engineering discipline. [Conformance report](https://github.com/mattzcarey/everystate/blob/main/CONFORMANCE.md)

**Investment decision:** fund a small, paid-pilot-led effort within Techtree. Continue if two customers pay, one renews, and the second integration takes materially less work. The business becomes attractive when a reviewed coordination model can protect many customers’ workflows with modest adaptation.
