"""Disjoint multi-family prompt bank for drafter distillation & sealed evaluation.

Splits prompts strictly by deterministic hash across four realistic local-agent
task families:
  - `coding`: Python, Rust, Elixir, TypeScript algorithms & debugging
  - `reasoning`: math, combinatorics, logic, invariants
  - `structured_agent`: JSON tool calls, schemas, SQL, config diffs
  - `technical_writing`: explanations, architecture reviews, checklists

Every split (`train`, `cal`, `eval`) is verified disjoint by normalized SHA-256.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

_WS_RE = re.compile(r"\s+")


def _norm_hash(text: str) -> str:
    norm = _WS_RE.sub(" ", text.strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


# Sealed held-out evaluation prompts (32 prompts: 8 per family, NEVER used in training or cal)
SEALED_EVAL_PROMPTS: list[dict[str, str]] = [
    # --- coding (8) ---
    {
        "id": "eval_code_01",
        "family": "coding",
        "prompt": "Write a clean Python implementation of an LRU cache with O(1) get and put using a doubly linked list and dictionary, without using OrderedDict. Include edge-case handling for capacity=0 and key updates, plus a brief usage example.",
    },
    {
        "id": "eval_code_02",
        "family": "coding",
        "prompt": "Implement topological sort with cycle detection (Kahn's algorithm) in Rust using a Vec<Vec<usize>> adjacency list. Return Result<Vec<usize>, Vec<usize>> where Err contains nodes remaining in a cycle.",
    },
    {
        "id": "eval_code_03",
        "family": "coding",
        "prompt": "Write a Python function `merge_intervals_with_weights(intervals)` where each interval is `(start, end, weight)` and overlapping intervals are split into atomic non-overlapping segments whose weights are summed. Explain the sweep-line complexity.",
    },
    {
        "id": "eval_code_04",
        "family": "coding",
        "prompt": "Implement a rate limiter in TypeScript using the token bucket algorithm with monotonic clock injection for deterministic testing. Support `tryConsume(tokens)` and `msUntilAvailable(tokens)`.",
    },
    {
        "id": "eval_code_05",
        "family": "coding",
        "prompt": "Write an Elixir GenServer that batches incoming telemetry events and flushes them either when the batch reaches `max_batch_size` or after `flush_interval_ms`, whichever happens first, without leaking stale timers.",
    },
    {
        "id": "eval_code_06",
        "family": "coding",
        "prompt": "Given a Python function that parses nested INI-like config blocks with `[section]` headers, `key = value` pairs, `#` comments, and quoted strings containing `#` or `=`, write a clean single-pass parser with line-numbered syntax errors.",
    },
    {
        "id": "eval_code_07",
        "family": "coding",
        "prompt": "Implement Myers' O(ND) diff algorithm in Python for two lists of strings, outputting unified edit operations (`equal`, `delete`, `insert`). Keep it concise and self-contained.",
    },
    {
        "id": "eval_code_08",
        "family": "coding",
        "prompt": "Write a lock-free single-producer single-consumer ring buffer in C++20 using std::atomic with explicit acquire/release memory ordering and cache-line padding to avoid false sharing.",
    },
    # --- reasoning (8) ---
    {
        "id": "eval_math_01",
        "family": "reasoning",
        "prompt": "How many positive integers less than or equal to 1000 are divisible by 3 or 5, but not by 7? Show each inclusion-exclusion term clearly and state the final integer.",
    },
    {
        "id": "eval_math_02",
        "family": "reasoning",
        "prompt": "A fair 6-sided die is rolled repeatedly until a 6 appears. What is the expected number of rolls conditioned on the event that all rolls before the first 6 are even numbers? Derive the exact fraction carefully.",
    },
    {
        "id": "eval_math_03",
        "family": "reasoning",
        "prompt": "Prove that for every positive integer n, 7^n - 2^n is divisible by 5, and also find the remainder when 7^2026 + 3^2026 is divided by 10.",
    },
    {
        "id": "eval_math_04",
        "family": "reasoning",
        "prompt": "In a speculative decoding loop, a target model takes 18.0 ms per step for batch sizes 1 through 8, and a parallel drafter takes 1.6 ms to propose 7 tokens. What minimum mean accepted draft length E[a] is required to achieve a 2.5x wall-clock speedup over stock decoding? Show the exact inequality.",
    },
    {
        "id": "eval_math_05",
        "family": "reasoning",
        "prompt": "Three servers have independent request failure probabilities 0.02, 0.05, and 0.10. A request is hedged to all three simultaneously and succeeds if at least one responds without error, except a shared load balancer fails with probability 0.005 independently. Compute the exact overall success probability.",
    },
    {
        "id": "eval_math_06",
        "family": "reasoning",
        "prompt": "How many distinct 6-character strings can be formed from the letters of the word 'BANANA', and how many of those have no two 'A's adjacent? Show every step.",
    },
    {
        "id": "eval_math_07",
        "family": "reasoning",
        "prompt": "Solve the recurrence a_n = 3 a_{n-1} - 2 a_{n-2} + 4 for n >= 2 with initial conditions a_0 = 1 and a_1 = 5. Verify your closed form for n = 0, 1, 2, 3, 4.",
    },
    {
        "id": "eval_math_08",
        "family": "reasoning",
        "prompt": "A binary tree has 19 internal nodes, each with either 1 or 2 children, and 12 leaves. How many internal nodes have exactly 1 child, and how many have exactly 2 children? Prove your answer.",
    },
    # --- structured_agent (8) ---
    {
        "id": "eval_agent_01",
        "family": "structured_agent",
        "prompt": "Convert this incident note into a strict JSON object with keys `incident_id`, `severity` (P0-P3), `affected_services` (list), `root_cause`, `immediate_actions` (list of objects with `owner` and `action`), and `data_loss_risk` (boolean): 'At 04:12 UTC billing-worker stopped draining webhook_jobs after a TLS cert expired on pg-primary-02. Payments queued safely in Redis with zero dropped charges; on-call SRE Alice rotated the cert at 04:29 UTC and engineer Bob replayed 412 queued jobs.'",
    },
    {
        "id": "eval_agent_02",
        "family": "structured_agent",
        "prompt": "Write a PostgreSQL migration and companion query to add an idempotent `payment_intents` table keyed by `(rail, purchase_id)` with a partial unique index for active settlements, plus a query computing daily settled USDC volume by rail over the last 14 days.",
    },
    {
        "id": "eval_agent_03",
        "family": "structured_agent",
        "prompt": "Given an MCP tool schema `run_sql(database: str, query: str, read_only: bool)` and `post_alert(channel: str, severity: str, summary: str)`, output a JSON plan of 3 sequential tool calls to diagnose a spike in HTTP 502 errors on the `checkout` service without mutating production tables.",
    },
    {
        "id": "eval_agent_04",
        "family": "structured_agent",
        "prompt": "Draft an OpenAPI 3.1 YAML snippet for `POST /v1/drafters/synthesize` accepting `model_id`, `max_vram_overhead_gb`, and `lossless_parity_required`, returning `202 Accepted` with `job_id`, `plan_sha256`, and `status_url`, plus a `422` validation error schema.",
    },
    {
        "id": "eval_agent_05",
        "family": "structured_agent",
        "prompt": "Rewrite this messy shell deployment script into a safe, idempotent Makefile with `.PHONY` targets (`build`, `verify`, `deploy`, `rollback`), strict error checking (`set -euo pipefail`), and SHA-256 artifact pinning.",
    },
    {
        "id": "eval_agent_06",
        "family": "structured_agent",
        "prompt": "Produce a JSON Schema (Draft 2020-12) validating a speculative decoding benchmark receipt with required fields `schema_version`, `model_id`, `hardware`, `arms` (map of arm objects containing `speedup`, `tok_per_s`, `lossless_gate_passed`, `exact_match_prompts`), forbidding any keys matching `cost_*` or `compute_units*`.",
    },
    {
        "id": "eval_agent_07",
        "family": "structured_agent",
        "prompt": "Triage these 4 GitHub issues into a JSON array sorted by priority (`critical`, `high`, `medium`, `low`) with `issue_id`, `category`, `needs_repro`, and `next_step`: #101 KV cache rollback corrupts sliding-window attention past 2048 tokens; #102 README typo in badge link; #103 OOM on 24GB GPU when vision tower stays loaded for text-only inference; #104 Add dark mode toggle to benchmark chart.",
    },
    {
        "id": "eval_agent_08",
        "family": "structured_agent",
        "prompt": "Write a minimal GitHub Actions workflow YAML that runs Ruff lint, Python offline unit checks, and Elixir `mix compile --warnings-as-errors` + `mix credo --strict` in parallel jobs with dependency caching.",
    },
    # --- technical_writing (8) ---
    {
        "id": "eval_write_01",
        "family": "technical_writing",
        "prompt": "Explain clearly why bf16 matrix multiplication batching can cause occasional greedy argmax tie flips during speculative verification even when the speculative decoder is mathematically exact, and describe how to audit near-ties properly.",
    },
    {
        "id": "eval_write_02",
        "family": "technical_writing",
        "prompt": "Compare autoregressive early-exit speculative decoding against single-pass parallel block-diffusion drafting on a 30B dense transformer with a 202k-token vocabulary. Focus on memory bandwidth, lm_head cost, and VRAM footprint.",
    },
    {
        "id": "eval_write_03",
        "family": "technical_writing",
        "prompt": "Write a concise engineering RFC section explaining why repeating a deterministic benchmark prompt 5 times does not create 5 independent statistical samples, and how to separate prompt-level variance from cross-prompt generalization.",
    },
    {
        "id": "eval_write_04",
        "family": "technical_writing",
        "prompt": "Summarize the practical tradeoffs between Hybrid Sliding-Window + Global Attention (3:1 ratio, window 2048) and all-global attention for long-context local inference on consumer hardware.",
    },
    {
        "id": "eval_write_05",
        "family": "technical_writing",
        "prompt": "Draft a sharp, jargon-free release note for developers announcing zero-extra-model speculative decoding for local models, highlighting exact output parity, VRAM savings, and measured latency improvements.",
    },
    {
        "id": "eval_write_06",
        "family": "technical_writing",
        "prompt": "Explain the key pitfalls when rolling back KV caches during speculative rejection in hybrid sliding-window / recurrent models, and list a 4-point checklist to prove zero KV-state drift.",
    },
    {
        "id": "eval_write_07",
        "family": "technical_writing",
        "prompt": "Write an onboarding guide explaining how forward KL distillation (50% KL + 50% CE) teaches a lightweight drafter to match a frozen teacher's confidence calibration rather than just hard top-1 labels.",
    },
    {
        "id": "eval_write_08",
        "family": "technical_writing",
        "prompt": "Contrast prompt-lookup n-gram speculative decoding with learned neural drafters: when does n-gram lookup dominate, when does it stall, and why does combining both strictly improve wall-clock latency?",
    },
]

# Calibration split (8 prompts: 2 per family, used ONLY for selecting (L, K, tau, block_size))
CALIBRATION_PROMPTS: list[dict[str, str]] = [
    {
        "id": "cal_code_01",
        "family": "coding",
        "prompt": "Implement a min-heap priority queue with decrease-key support in Python using an index map, and use it to write Dijkstra's shortest path algorithm.",
    },
    {
        "id": "cal_code_02",
        "family": "coding",
        "prompt": "Write a Rust iterator adapter that yields sliding windows of size `k` over any `Iterator<Item = T>` where `T: Clone`, using a `VecDeque`.",
    },
    {
        "id": "cal_math_01",
        "family": "reasoning",
        "prompt": "Find the sum of all positive integers n such that n^2 + 19n + 99 is a perfect square. Show your algebraic factorization.",
    },
    {
        "id": "cal_math_02",
        "family": "reasoning",
        "prompt": "Two players alternate tossing a fair coin; the first to get Heads wins. What is the probability the first player wins, and what is the expected number of total tosses?",
    },
    {
        "id": "cal_agent_01",
        "family": "structured_agent",
        "prompt": "Produce a JSON deployment checklist with fields `service`, `preflight_checks`, `canary_metrics`, and `rollback_triggers` for rolling out a new CUDA kernel.",
    },
    {
        "id": "cal_agent_02",
        "family": "structured_agent",
        "prompt": "Write a SQL query using window functions to compute a 7-day rolling median and p95 latency per API endpoint from an `http_requests(ts, endpoint, latency_ms, status)` table.",
    },
    {
        "id": "cal_write_01",
        "family": "technical_writing",
        "prompt": "Explain why alternating arm execution order and using a single outer CUDA-synchronized timer prevent thermal throttling bias in GPU inference benchmarks.",
    },
    {
        "id": "cal_write_02",
        "family": "technical_writing",
        "prompt": "Describe how Grouped-Query Attention (32 Q heads, 2 KV heads) shrinks KV-cache memory bandwidth during autoregressive decoding.",
    },
]


def build_training_prompts() -> list[dict[str, str]]:
    """Build 120 diverse training prompts across the 4 families, guaranteed disjoint from cal/eval."""
    templates: list[tuple[str, str]] = [
        # Coding (30)
        ("coding", "Write a Python trie supporting prefix search, wildcard '.' matching, and deletion with node pruning."),
        ("coding", "Implement an iterative post-order traversal of a binary tree in Python using a single stack, and prove O(n) time."),
        ("coding", "Write a Rust function that parses RFC 3339 timestamps into Unix epoch milliseconds without external crates."),
        ("coding", "Implement a disjoint-set union (Union-Find) data structure with path compression and union by rank in Python, then solve Kruskal's MST."),
        ("coding", "Write a TypeScript async semaphore with FIFO queuing and AbortSignal cancellation support."),
        ("coding", "Implement a consistent hashing ring with virtual nodes in Python supporting `add_node`, `remove_node`, and `get_node(key)`."),
        ("coding", "Write an Elixir module using ETS and a GenServer supervisor to implement a TTL cache with background expiration sweeps."),
        ("coding", "Implement the KMP string-matching algorithm in Python, explaining how the failure function avoids redundant comparisons."),
        ("coding", "Write a C++20 `SmallVector<T, N>` class sketch supporting inline storage up to N elements and seamless heap promotion."),
        ("coding", "Implement a Fenwick tree (Binary Indexed Tree) in Python supporting point updates, prefix sums, and order-statistic binary lifting."),
        ("coding", "Write a streaming JSON lines validator in Python that reports malformed records, duplicate IDs, and schema violations without loading the file into RAM."),
        ("coding", "Implement a radix sort for signed 64-bit integers in Rust, handling sign-bit flipping cleanly."),
        ("coding", "Write a Python context manager that atomically writes files via temp-file + fsync + os.replace on POSIX filesystems."),
        ("coding", "Implement a weighted reservoir sampler (Algorithm A-Res) in Python for a single pass over an unknown-length stream."),
        ("coding", "Write a TypeScript recursive-descent parser for arithmetic expressions with `+ - * / ^`, parentheses, and unary minus."),
        ("coding", "Implement a Bloom filter in Python using double hashing (Kirsch-Mitzenmacher) and compute optimal bit-array size and hash count."),
        ("coding", "Write a Python decorator for exponential backoff with full jitter, max elapsed time, and selective exception retry predicates."),
        ("coding", "Implement Tarjan's strongly connected components algorithm in Python on a directed graph represented as a dict of lists."),
        ("coding", "Write a Rust bounded MPMC channel sketch using `Mutex<VecDeque<T>>` and two `Condvar`s with graceful close semantics."),
        ("coding", "Implement a sparse matrix CSR multiplication (`A @ x`) in Python and explain cache-locality advantages over COO."),
        ("coding", "Write an Elixir NimbleParsec-free recursive parser for simple S-expressions supporting integers, symbols, and nested lists."),
        ("coding", "Implement an immutable persistent stack and queue (two-list amortized O(1)) in TypeScript."),
        ("coding", "Write a Python implementation of BPE (Byte-Pair Encoding) merge training on a small corpus with deterministic tie-breaking."),
        ("coding", "Implement a memory-mapped ring log writer in Python that rotates segments at 64 MB and validates CRC32 frame headers."),
        ("coding", "Write a Python utility to compute exact SHA-256 directory manifests ignoring `.git` and `__pycache__`, sorted canonically."),
        ("coding", "Implement a segment tree with lazy propagation supporting range addition and range minimum queries in Python."),
        ("coding", "Write a Rust state machine for parsing chunked HTTP/1.1 transfer encoding across arbitrary TCP buffer boundaries."),
        ("coding", "Implement a topological task scheduler in Python with `asyncio` that enforces max concurrency and fails fast on first error."),
        ("coding", "Write a Python function that finds all articulation points (cut vertices) in an undirected graph in O(V + E) time."),
        ("coding", "Implement a deterministic Fisher-Yates shuffle and stratified train/val/test splitter in Python using only the standard library."),
        # Reasoning (30)
        ("reasoning", "How many trailing zeros are in 250! (250 factorial)? Derive using Legendre's formula."),
        ("reasoning", "Compute the exact probability of drawing a full house from a standard 52-card deck in a 5-card hand."),
        ("reasoning", "Find all integer solutions to 17x + 23y = 1 using the extended Euclidean algorithm, and identify the solution with smallest |x| + |y|."),
        ("reasoning", "A random walk on the integers starts at 0 and moves +1 with probability 2/3 and -1 with probability 1/3. What is the probability it ever reaches -1?"),
        ("reasoning", "Prove by induction that the sum of the first n odd cubes 1^3 + 3^3 + ... + (2n-1)^3 equals n^2(2n^2 - 1)."),
        ("reasoning", "In a tournament of 16 teams, single-elimination requires how many games, and what is the probability two specific top teams meet only in the final under uniform random seeding?"),
        ("reasoning", "Calculate the eigenvalues and eigenvectors of the 2x2 matrix [[4, 2], [1, 3]], then use diagonalization to compute A^5."),
        ("reasoning", "A cache has 92% hit rate with 1 ms hit latency and 45 ms miss penalty. How much must the hit rate improve to cut average latency in half?"),
        ("reasoning", "Find the number of ways to tile a 2x10 rectangle with 1x2 dominoes, showing the Fibonacci recurrence."),
        ("reasoning", "Given a GPU with 3350 GB/s HBM bandwidth and 989 TFLOP/s BF16 tensor throughput, compute the arithmetic intensity ridge point in FLOPs/byte and explain what batch size saturates BF16 GEMMs."),
        ("reasoning", "Prove that the square root of 6 is irrational, and show why the proof fails if 6 is replaced by 9."),
        ("reasoning", "Suppose X ~ Poisson(lambda=4). Compute P(X <= 2) in exact form with e^-4 and approximate to 4 decimal places."),
        ("reasoning", "How many subsets of {1, 2, ..., 12} contain at least one even number and at least one odd number?"),
        ("reasoning", "A box contains 5 red, 4 blue, and 3 green balls. Three balls are drawn without replacement. What is the probability all three have different colors?"),
        ("reasoning", "Use Fermat's Little Theorem to find 3^1000 mod 13 step by step."),
        ("reasoning", "Show that any connected graph with n vertices and n edges contains exactly one simple cycle."),
        ("reasoning", "Compute the integral of x * e^(-2x) from 0 to infinity using integration by parts."),
        ("reasoning", "If a model accepts each independent draft token with probability p = 0.75 up to a block of K = 6 tokens, compute the exact expected number of accepted draft tokens E[a] and total emitted tokens 1 + E[a]."),
        ("reasoning", "Solve the system of congruences x ≡ 2 (mod 5), x ≡ 3 (mod 7), x ≡ 4 (mod 9) via the Chinese Remainder Theorem."),
        ("reasoning", "What is the minimum number of comparisons needed to find both the minimum and maximum of an array of 100 elements? Prove the bound."),
        ("reasoning", "Find the maximum area of a rectangle inscribed inside a semicircle of radius R = 10."),
        ("reasoning", "In a group of 25 people, derive the exact expression for the probability that at least two share a birthday (ignoring leap years)."),
        ("reasoning", "A transformer layer has hidden_size=6656, intermediate_size=19968, 32 Q heads, 2 KV heads, head_dim=128. Compute its exact parameter count (excluding norms) and BF16 size in megabytes."),
        ("reasoning", "Show how McNemar's exact binomial p-value behaves when a candidate improves 6 out of 6 discordant cases versus 3 out of 3 discordant cases."),
        ("reasoning", "Find the closed-form sum of k * 2^k for k = 1 to n."),
        ("reasoning", "Two independent exponential random variables T1 ~ Exp(lambda1) and T2 ~ Exp(lambda2) race. Derive P(T1 < T2) and the distribution of min(T1, T2)."),
        ("reasoning", "How many non-negative integer solutions exist for x1 + x2 + x3 + x4 = 15 with x1 >= 2 and x2 <= 5?"),
        ("reasoning", "Compute the determinant of the 3x3 matrix [[2, -1, 3], [0, 4, 5], [1, 2, -2]] via cofactor expansion and verify with row reduction."),
        ("reasoning", "Prove that among any n+1 integers chosen from {1, 2, ..., 2n}, there are always two such that one divides the other."),
        ("reasoning", "A streaming KV cache uses 52 layers, 2 KV heads, head_dim=128, BF16 (2 bytes), with 39 sliding-window layers capped at 2048 tokens and 13 global layers. Compute exact KV cache memory in MB at context length 32,768."),
        # Structured Agent (30)
        ("structured_agent", "Generate a valid JSON configuration for a Kubernetes HorizontalPodAutoscaler targeting 70% GPU utilization, min 2 replicas, max 12 replicas, with conservative scale-down stabilization."),
        ("structured_agent", "Write a PostgreSQL query using CTEs to detect duplicate webhook deliveries within a 5-minute window and return the offending `event_id`s and lag seconds."),
        ("structured_agent", "Emit a JSON tool-call sequence for an autonomous coding agent fixing a flaky integration test: reproduce, inspect git blame, isolate race condition, patch, and re-run 10x."),
        ("structured_agent", "Convert these API requirements into a strict Pydantic v2 model definition with field validators: `DrafterJobRequest` with `model_id`, `strategy`, `max_budget_usd`, `eval_prompts`, and `seed`."),
        ("structured_agent", "Write a JSON-RPC 2.0 request and response pair for an MCP tool `verify_artifact_digest` including structured error code `-32602` for invalid SHA-256 hex."),
        ("structured_agent", "Design a normalized SQLite schema for storing experiment campaigns, candidate artifacts, per-prompt paired timings, and cryptographic proof receipts."),
        ("structured_agent", "Produce a structured JSON root-cause report for a CUDA OOM during speculative training caused by unchunked `lm_head` KL logits over a 202k vocabulary, with exact remediation steps."),
        ("structured_agent", "Write a concise Dockerfile (multi-stage) for a Python 3.12 + PyTorch inference worker that runs as a non-root user and verifies pinned wheel hashes."),
        ("structured_agent", "Format a strict JSON diff policy specifying protected rules that an automated Skill optimizer may never delete without explicit regression evidence."),
        ("structured_agent", "Write a Prometheus PromQL query and Alertmanager rule YAML to page when p99 decode latency exceeds 45 ms/token for 5 consecutive minutes."),
        ("structured_agent", "Convert a benchmark summary into a GitHub-flavored Markdown comparison table with columns Arm, Extra VRAM, Tok/s, Speedup, 95% CI, Tokens/Round, and Lossless Parity."),
        ("structured_agent", "Emit a JSON state-machine transition table for an x402 paid job lifecycle: `quoted -> challenged -> settling -> queued -> running -> verified -> delivered | refunded`."),
        ("structured_agent", "Write a `pyproject.toml` with Ruff, Pyright, and pytest settings configured for strict typing and zero external runtime dependencies."),
        ("structured_agent", "Create a jq filter expression that reads a JSONL file of per-prompt benchmark records, groups by `family`, and computes mean `tok_per_s` and speedup."),
        ("structured_agent", "Draft a structured JSON evaluation rubric with 5 weighted criteria for grading a Python concurrency bug fix, ensuring weights sum to 1.0."),
        ("structured_agent", "Write a Terraform HCL snippet declaring an S3-compatible artifact bucket with versioning, lifecycle expiration for staging prefixes, and strict private ACL."),
        ("structured_agent", "Produce a JSON manifest format for a LoRA/adapter safetensors bundle including `base_model_id`, `base_revision`, `adapter_sha256`, `exit_layer`, and `compat_runtime`."),
        ("structured_agent", "Write a SQL migration adding a `UNIQUE (project_id, version_tag)` constraint and backfill query deduplicating historical rows by keeping the latest `created_at`."),
        ("structured_agent", "Generate a structured incident handoff JSON summarizing remaining GPU budget, active worker PIDs, checkpoint paths, and exact teardown commands."),
        ("structured_agent", "Write an Nginx reverse-proxy config snippet supporting Server-Sent Events (SSE) token streaming with disabled proxy buffering and 300s read timeout."),
        ("structured_agent", "Create a structured JSON test matrix covering 4 model families (looped, dense, hybrid-SWA, sparse-MoE) and expected routed drafter strategies."),
        ("structured_agent", "Write a systemd user unit file and timer to prune stale build artifacts older than 7 days while preserving warm release caches."),
        ("structured_agent", "Emit a strict JSON schema for a `paired_trial` record enforcing finite numeric `baseline` and `candidate` timings and non-empty `prompt_id` and `family`."),
        ("structured_agent", "Draft a clean CHANGELOG.md entry (Keep a Changelog format) summarizing a new Architecture-Aware Drafter Synthesis lane."),
        ("structured_agent", "Write an `awk` + `sort` one-liner (explained step by step) to parse access logs and output the top 10 endpoints by 95th-percentile latency."),
        ("structured_agent", "Produce a JSON checklist of pre-merge invariants for a PR touching shared serialization structs across Python and Elixir."),
        ("structured_agent", "Write a GraphQL schema snippet for querying Techtree uplift jobs, artifact digests, and per-family benchmark metrics."),
        ("structured_agent", "Create a structured JSON response mapping 5 common CUDA/Transformers errors to deterministic automated recovery actions."),
        ("structured_agent", "Write a concise bash script that verifies every file listed in `SHA256SUMS` exists, matches its digest, and contains zero unexpected extra files."),
        ("structured_agent", "Format a structured JSON benchmark pre-registration document fixing hypothesis, arms, primary metric, minimum speedup bar, alpha, and stopping rule."),
        # Technical Writing (30)
        ("technical_writing", "Explain how speculative decoding guarantees exact sampling parity with the target distribution using rejection sampling and residual probability correction."),
        ("technical_writing", "Describe why small-batch LLM decoding is memory-bandwidth bound rather than compute bound on modern GPUs, and how speculative verification exploits that idle compute."),
        ("technical_writing", "Explain the mechanics of RoPE (Rotary Position Embeddings) versus NoPE (No Positional Encoding) on global attention layers in hybrid long-context transformers."),
        ("technical_writing", "Write a clear explanation of why forward KL divergence is preferred over reverse KL when distilling a speculative drafter to imitate a teacher's output distribution."),
        ("technical_writing", "Summarize the architectural differences between Medusa heads, EAGLE-3 feature-fused drafters, DFlash-2 block diffusion, and self-speculative early exit."),
        ("technical_writing", "Explain how dynamic confidence-margin early stopping (stopping draft generation when `top1 - top2 < tau`) eliminates wasted draft compute on high-entropy tokens."),
        ("technical_writing", "Describe why evaluating a trained drafter on the same prompts used to generate its teacher traces overestimates acceptance rates, and how to design a leak-free split."),
        ("technical_writing", "Explain the tradeoff between 4-bit quantization-aware distillation (QAD) and post-training quantization (PTQ) for local 30B-class models."),
        ("technical_writing", "Write a concise architectural note explaining how shared-prefix KV caching lets an early-exit verifier skip layers 0..L-1 during speculative verification."),
        ("technical_writing", "Explain why chunked cross-entropy / KL computation is essential when training over a 200k-token vocabulary in PyTorch."),
        ("technical_writing", "Describe how paired bootstrap confidence intervals stratified by task family handle heterogeneous prompt lengths and acceptance rates."),
        ("technical_writing", "Explain the difference between wall-clock throughput speedup and token acceptance rate, and give an example where higher acceptance rate yields slower wall-clock time."),
        ("technical_writing", "Write a brief guide on separating internal compute-cost telemetry from customer-facing verification receipts."),
        ("technical_writing", "Explain why freezing the target model's weights guarantees zero capability regression when deploying an external or early-exit speculative drafter."),
        ("technical_writing", "Summarize how looped transformers (weight-tied recurrent depth) naturally enable Pass-1 self-speculation without an auxiliary model."),
        ("technical_writing", "Explain why sparse Mixture-of-Experts (MoE) models can draft cheaply by temporarily reducing active experts per token during speculation."),
        ("technical_writing", "Describe how non-causal block-diffusion attention drafts multiple masked future tokens in a single parallel forward pass."),
        ("technical_writing", "Write a concise troubleshooting guide for diagnosing KV-cache length drift after speculative token rejection."),
        ("technical_writing", "Explain the role of RMSNorm and output logit softcapping (`tanh(x / cap) * cap`) in stabilizing deep transformer activations and logits."),
        ("technical_writing", "Describe how teacher-forcing hidden-state caching accelerates drafter distillation by 5-10x compared to online target forward passes."),
        ("technical_writing", "Explain why greedy decoding parity checks are stricter than stochastic distribution tests and why both are useful in a verification pipeline."),
        ("technical_writing", "Write a short architecture decision record (ADR) choosing safetensors + canonical SHA-256 manifests over pickle checkpoints."),
        ("technical_writing", "Explain how prefix-tree / n-gram prompt lookup exploits code refactoring, JSON schema echoing, and multi-turn editing patterns."),
        ("technical_writing", "Describe the failure modes of naive hill-climbing in prompt/skill optimization and how Pareto frontier retention mitigates catastrophic forgetting."),
        ("technical_writing", "Explain why GPU warm-up passes before timing are mandatory in PyTorch/CUDA benchmarks due to cuBLAS workspace allocation and clock ramp."),
        ("technical_writing", "Write a short guide on diagnosing whether a speculative decoder is bottlenecked by draft model latency, lm_head projection, or Python host overhead."),
        ("technical_writing", "Explain how CUDA graphs reduce kernel-launch overhead during low-latency batch-1 speculative decoding."),
        ("technical_writing", "Describe the practical differences between exact McNemar's test and a paired sign-flip permutation test when comparing continuous wall-clock latencies."),
        ("technical_writing", "Explain why evaluating a drafter across diverse prompt families (code, math, JSON, prose) matters more than evaluating on a single repetitive domain."),
        ("technical_writing", "Write a crisp executive overview explaining how Techtree + Uplift Factory turns any open-weight model into a faster, identically accurate deployment package."),
    ]
    out: list[dict[str, str]] = []
    for idx, (fam, text) in enumerate(templates, 1):
        out.append({"id": f"train_{fam[:4]}_{idx:03d}", "family": fam, "prompt": text})
    return out


def verify_disjoint_splits() -> dict[str, Any]:
    """Assert zero prompt overlap across train, calibration, and sealed eval splits."""
    train = build_training_prompts()
    cal = CALIBRATION_PROMPTS
    ev = SEALED_EVAL_PROMPTS
    h_train = {_norm_hash(x["prompt"]) for x in train}
    h_cal = {_norm_hash(x["prompt"]) for x in cal}
    h_eval = {_norm_hash(x["prompt"]) for x in ev}
    overlap_tc = h_train & h_cal
    overlap_te = h_train & h_eval
    overlap_ce = h_cal & h_eval
    if overlap_tc or overlap_te or overlap_ce:
        raise AssertionError(
            f"Split leakage detected: train∩cal={len(overlap_tc)}, train∩eval={len(overlap_te)}, cal∩eval={len(overlap_ce)}"
        )
    return {
        "train_count": len(train),
        "cal_count": len(cal),
        "eval_count": len(ev),
        "disjoint_verified": True,
        "eval_manifest_sha256": hashlib.sha256(
            "".join(sorted(h_eval)).encode("utf-8")
        ).hexdigest(),
    }
