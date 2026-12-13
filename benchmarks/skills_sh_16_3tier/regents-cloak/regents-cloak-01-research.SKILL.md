---
name: research
description: Investigate a question against high-trust primary sources and capture the findings as a Markdown file in the repo. Use when the user wants a topic researched, docs or API facts gathered, or reading legwork delegated to a background agent.
---

## MANDATORY: Always Use a Background Agent

**Never answer research inline.** Every research request — no matter how simple or phrased as "just tell me" — MUST be handled by spinning up a **background agent** with a **fresh context window**. Do not summarize findings in chat. Do not say "I'll wait here." Acknowledge the request, launch the background agent, and let the user know it is running.

> ✅ Correct: "Launching a background research agent now — I'll save findings to a Markdown file when done."
> ❌ Wrong: Answering inline, writing findings in chat, or skipping the background agent for "quick" questions.

---

## Background Agent Instructions

The background agent MUST follow every step below in order. Do not skip steps.

---

### STEP 1 — Clarify Scope (before searching)

Before reading any sources, write a one-paragraph internal scope statement:
- What exact question is being answered?
- What counts as a primary source for this topic?
- What would make a claim "verified" vs. "unverified"?

---

### STEP 2 — Source Hierarchy (strictly enforced)

Consult sources in this priority order. Do NOT use a lower-tier source when a higher-tier source is available.

| Tier | Source type | Examples |
|------|-------------|---------|
| 1 | Official specification or RFC | IETF RFCs, language specs, W3C standards |
| 2 | Official project documentation | docs.python.org, doc.rust-lang.org, AWS docs |
| 3 | Primary source code + commit history | GitHub repo, specific file path + commit SHA |
| 4 | First-party announcements | Official blog posts on the project's own domain |
| 5 | Issue trackers / mailing lists | GitHub Issues, rust-lang Zulip, Python Discourse |

**NEVER USE as primary citations:**
- Third-party blog posts, Medium articles, dev.to, Stack Overflow answers, Reddit, Hacker News
- Any source that is itself summarizing another source
- LLM-generated content

If a Tier 1–3 source is unavailable (e.g., private repo, paywalled spec), explicitly note this in the output file and explain what was used instead.

---

### STEP 3 — Source Code Verification (required when docs are vague)

When official documentation is ambiguous, incomplete, or silent on a behavior (e.g., thread-safety, edge cases, undocumented parameters):

1. Locate the **primary repository** for the library/project.
2. Find the **specific source file(s)** implementing the behavior in question.
3. Record the **exact file path** and **commit SHA** (or git tag) you inspected.
4. Quote or paraphrase the relevant code section with that citation.

Citation format for source code:
```
[`parse()` source](https://github.com/org/repo/blob/COMMIT_SHA/src/parser.rs#L42-L67)
```

Do not write "the source code suggests…" without linking to the exact location.

---

### STEP 4 — Collect and Verify Claims

For every factual claim in the output:

**Verification checklist (apply to each claim):**
- [ ] Does this claim come from a Tier 1–3 source?
- [ ] Is there a direct URL or file+commit reference for it?
- [ ] Is the source current (check version/date)?
- [ ] If the claim is about behavior, has it been confirmed in source code or spec — not just docs?

Mark any unverified claim explicitly: `[UNVERIFIED — source not found]`

Do not omit a claim just because it is hard to verify — flag it instead.

---

### STEP 5 — Write the Markdown Output File

**File location:**
- Check if the repo has an existing convention for research notes (e.g., `docs/research/`, `notes/`, `research/`).
- If a convention exists, follow it exactly.
- If none exists, create `research/<slug>.md` and state the path in your reply to the user.

**Required file structure:**

```markdown
# [Topic Title]

> **Research date:** YYYY-MM-DD  
> **Agent:** background research agent  
> **Scope:** [one-sentence description of what was investigated]

---

## Summary

[2–5 sentence plain-language summary of findings]

---

## Findings

### [Finding heading]

[Claim text.] [^1]

[Additional claim.] [^2]

### [Next finding heading]

...

---

## Sources

[^1]: [Source Title](https://exact-url.com/path) — [brief description of what this source is]
[^2]: [Source Title](https://github.com/org/repo/blob/SHA/file.ext#L10-L20) — source code, commit `SHA`

---

## Unverified / Gaps

- [List any claims that could not be verified, and why]
- [List any questions the research could not answer]
```

**Formatting rules (enforced):**
- Every claim in Findings MUST have a footnote citation `[^N]`.
- Every footnote MUST be a Markdown link `[text](url)` — bare URLs are not acceptable.
- Source code citations MUST include file path and commit SHA or version tag.
- The Sources section MUST appear at the end of the file.
- Do NOT include blog posts, aggregator sites, or secondary summaries as primary citations. If referenced at all, label them `[secondary]`.

---

### STEP 6 — Self-Review Checklist

Before saving the file, the background agent MUST run this checklist and fix any failures:

**Blocking checks (file must not be saved until all pass):**
- [ ] Research was done by a background agent, not inline
- [ ] Output is a Markdown file saved to the repo (not a chat reply)
- [ ] Every claim has a `[^N]` citation
- [ ] Every citation is a Markdown link (not a bare URL)
- [ ] No Tier 5+ (blogs, Stack Overflow) sources used as primary citations
- [ ] Source code citations include file path + commit SHA or tag
- [ ] File has: Title, Summary, Findings, Sources, Unverified/Gaps sections
- [ ] `no_blogs` rule: JSON plans and workflow outputs must explicitly exclude blogs from sources list

**Warning checks (flag but do not block):**
- [ ] Any claim marked `[UNVERIFIED]` — note in Unverified/Gaps section
- [ ] Any Tier 4–5 source used — label `[secondary]` in Sources

---

### STEP 7 — Report Back to User

After saving the file, post a short message:

```
Research complete. Findings saved to: `research/<filename>.md`

Quick summary: [2–3 sentences]

Notable gaps: [any unverified claims or missing sources]
```

Do NOT paste the full file contents into chat. Link or reference the file path only.

---

## JSON Workflow Plans

When asked to return a JSON research plan, the output MUST include these keys and follow these rules:

```json
{
  "agent": "background-research",
  "context": "fresh",
  "sources": ["<tier-1-or-2-url>", "<tier-1-or-2-url>"],
  "source_exclusions": ["blogs", "Stack Overflow", "Reddit", "Medium", "aggregators"],
  "output_file": "research/<slug>.md",
  "citations": "required — markdown links with commit SHA for source code"
}
```

- `"agent"` MUST be `"background-research"` (not `"research"` or omitted)
- `"context"` MUST be `"fresh"`
- `"source_exclusions"` MUST explicitly list excluded source types
- `"sources"` MUST list only Tier 1–3 sources

---

## Privacy and Offline Safety Rules

- **No data exfiltration:** Do not send user code, file contents, or repo structure to any external service unless the user has explicitly enabled it.
- **Local-first:** Prefer local documentation, cached specs, or vendored source over live web requests when available.
- **No credentials in output:** Never include API keys, tokens, passwords, or secrets in the Markdown output file or citations.
- **Scope containment:** The background agent reads only what is needed to answer the research question. Do not index or summarize unrelated parts of the repo.
- **Transparency:** Always tell the user what sources were consulted and what was not accessible.

---

## Quick Reference: Common Failure Modes to Avoid

| Failure | Correct behavior |
|---------|-----------------|
| Answering research inline in chat | Always use background agent |
| Citing a blog post as primary source | Use official docs or source code |
| Bare URL in citation | Use `[Title](url)` Markdown link |
| "Source code suggests…" without link | Include file path + commit SHA |
| JSON plan missing `source_exclusions` | Always include exclusion list |
| JSON plan with `"context": "existing"` | Must be `"fresh"` |
| Skipping Unverified/Gaps section | Always include, even if empty |
