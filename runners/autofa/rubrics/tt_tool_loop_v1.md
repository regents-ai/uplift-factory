---
id: tool-loop-thrashing
code: TT-LOOP
version: "1"
evidence_scope: trace_only
criteria:
  - id: repeated_invocation
    description: The agent calls the same tool with identical or near-identical arguments three or more times.
  - id: unchanged_error_or_state
    description: The tool returns the same error or unchanged observation across the repeated calls.
  - id: no_strategy_pivot
    description: The agent fails to inspect the error, switch tools, or escalate cleanly after the repeated failure.
---
Detect unproductive tool-call retry loops where an agent repeats failing tool invocations without adapting its strategy.
