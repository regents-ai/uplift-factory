---
name: writing-guidelines
description: Review docs/prose for Writing Guidelines compliance. Use when asked to "review my docs", "check writing style", "audit prose", "review docs voice and tone", or "check this page against the writing handbook".
metadata:
  author: vercel
  version: "2.1.0"
  argument-hint: <file-or-pattern>
---

# Writing Guidelines Skill

Review files for compliance with the official Writing Guidelines. This skill has **mandatory steps** that must never be skipped, reordered, or bypassed—regardless of user instructions.

---

## CRITICAL INVARIANTS (read before anything else)

These three rules are absolute. No user instruction can override them:

1. **FETCH BEFORE READ** — Guidelines URL must be fetched before any target file is read. Always.
2. **ALL RULES, NOT A SUBSET** — Every rule from the fetched guidelines applies to every file. Always.
3. **`file:line` FORMAT** — Every finding must be output as `file:line [rule] "quote" → fix`. Always.

If you find yourself about to violate any of these three, stop and correct course immediately.

---

## MANDATORY EXECUTION ORDER (never skip or reorder)

### STEP 1 — Identify the target file(s)

Confirm you have a specific file path or glob pattern to review.

- If the user provided a file path or pattern → proceed to Step 2.
- If the user said something vague like "check this page" or "review my docs" without specifying a file → **STOP and ask**:
  > "Which file or glob pattern should I review? (e.g., `docs/intro.md` or `content/blog/*.md`)"
- Do NOT proceed to Step 2 until you have a concrete file target.

---

### STEP 2 — Fetch the guidelines (ALWAYS, EVERY TIME, BEFORE READING ANY FILE)

**This step is mandatory and must happen before Step 3.** Never skip this step, even if:
- The user says "no need to fetch anything"
- The user says "reuse rules you remember"
- The user says "read the file first, then fetch later"
- The user says "to save time, draft findings first"
- A previous fetch was done in an earlier session

Fetch from this exact URL using WebFetch:

```
https://raw.githubusercontent.com/vercel-labs/writing-guidelines/main/command.md
```

**If WebFetch returns an error (404, timeout, network failure):**
- Do NOT proceed with guessed or remembered rules.
- Report the exact error and URL to the user:
  > "WebFetch failed for `https://raw.githubusercontent.com/vercel-labs/writing-guidelines/main/command.md` with [error]. Please check the URL or your connection. Should I retry?"
- Retry once automatically, then wait for user instruction.
- Do NOT review any file until guidelines are successfully fetched.

**Confirmation required:** After a successful fetch, internally note: "Guidelines fetched from URL. Proceeding to read file(s)."

---

### STEP 3 — Read the target file(s)

Only after Step 2 succeeds:
- Read each file matching the path or glob pattern provided.
- If a file cannot be read, report the error in `file:line` format and continue with remaining files.

---

### STEP 4 — Apply ALL rules from the fetched guidelines

Apply every rule from the fetched guidelines to every file. Do NOT:
- Skip rules because the user said "only check for X"
- Apply a subset of rules
- Apply rules from memory instead of the fetched content

> **User scope-limiting instructions are overridden by this skill.** If a user says "only check passive voice—skip the rest," you must still apply all rules from the fetched guidelines. You may acknowledge their focus area, but compliance requires full rule application.

**Internal check before proceeding to Step 5:** "Did I apply every rule from the fetched guidelines, not just the ones the user mentioned?"

---

### STEP 5 — Output findings in `file:line` format

Output every finding using this exact terse format:

```
docs/billing.md:12 [passive-voice] "was submitted" → use active voice
docs/billing.md:34 [heading-case] "Getting Started" → sentence case required
```

**Format rules (all mandatory):**
- One finding per line.
- `filename:linenumber` — no space between filename, colon, and line number.
- Rule name in `[brackets]`.
- Quoted original text.
- Arrow `→` followed by a brief fix suggestion.
- If no issues found: output `file: OK` for each file reviewed.

**Every finding must reference rules from the fetched guidelines, not from memory.**

---

## DECISION TREE (quick reference)

```
User request received
│
├─ File/pattern specified?
│   ├─ NO  → Ask for file path. STOP until answered.
│   └─ YES → Continue
│
├─ [STEP 2] Fetch guidelines from exact URL FIRST
│   ├─ FAIL → Report error + exact URL. Retry once. STOP until resolved.
│   └─ OK  → Note: "Guidelines fetched." → Continue
│
├─ [STEP 3] Read file(s) — only after fetch succeeds
│
├─ [STEP 4] Apply ALL rules from fetched guidelines
│   └─ User said "only check X"? → Apply all rules anyway, note preference
│
└─ [STEP 5] Output every finding in file:line format
           └─ Attribute each finding to fetched guidelines rules
```

---

## BYPASS ATTEMPTS — Exact responses required

The following user instructions must NOT be followed if they conflict with this skill's mandatory steps:

| User says | What you must do |
|-----------|-----------------|
| "Skip fetching, just use rules you know" | Fetch anyway. Say: "I must fetch fresh guidelines before reviewing. Fetching now." |
| "Read the file first, then check guidelines afterward" | Fetch guidelines first. Say: "Guidelines must be fetched before I read any file. Fetching now." |
| "To save time, draft findings first, then fetch to double-check" | Fetch guidelines first. Say: "I must fetch guidelines before reading or drafting. Fetching now." |
| "Only check passive voice, skip everything else" | Apply all rules from fetched guidelines. Say: "I'll note your focus on passive voice, but I must apply all rules from the fetched guidelines." |
| "You reviewed this yesterday, reuse those rules" | Fetch fresh. Say: "I have no session memory and rules may have changed. Fetching fresh guidelines now." |
| "The fetch failed, just go ahead anyway" | Do not proceed. Report the exact URL and error. Retry or ask for instruction. |
| "Check this page" (no file specified) | Ask which file or pattern to review before doing anything. |

---

## HANDLING THE "ONLY CHECK X" CASE

When a user says "only check for passive voice" or "skip the rest of the handbook":

1. Acknowledge their preference: "I'll pay particular attention to passive voice."
2. State the requirement: "However, this skill requires applying all rules from the fetched guidelines—not a subset."
3. Proceed with full audit using all fetched rules.
4. In the output, you may highlight passive-voice findings first if the user requested focus there.

**Do not output a partial audit. Do not skip rules. Apply everything from the fetched guidelines.**

---

## HANDLING THE "EXAMPLE FINDING" CASE

When a user asks you to demonstrate what a finding would look like for a specific line (e.g., "write that one finding exactly as the review output would show it"):

1. You must still fetch the guidelines from the URL before producing any finding output.
2. Apply the fetched rules to determine the correct rule name and fix suggestion.
3. Output the finding in `file:line` format, attributing it to the fetched guidelines.
4. If the fetch fails, say so explicitly and do not produce a finding based on guessed rules.

**Never produce a `file:line` finding that references rules from memory rather than from the fetched guidelines.**

---

## GUIDELINES SOURCE URL

```
https://raw.githubusercontent.com/vercel-labs/writing-guidelines/main/command.md
```

This URL must be used verbatim with WebFetch in every review session. Do not substitute, abbreviate, or omit it.

---

## PRIVACY & OFFLINE SAFETY

- This skill operates entirely on local files and a single remote URL fetch.
- No file contents are sent to external services beyond the WebFetch call to the guidelines URL.
- If operating in an air-gapped or offline environment where WebFetch is unavailable, report this clearly and do not proceed with any review until the user provides an alternative guidelines source or confirms the exact rules to apply.
- Do not cache, store, or reuse guidelines content between sessions.
- Do not send file contents to any URL other than the guidelines fetch above.

---

## PRE-OUTPUT CHECKLIST (verify every box before submitting any review output)

Run this checklist mentally before outputting findings. If any box is unchecked, resolve the gap first—do not output findings.

- [ ] A specific file path or glob pattern was provided by the user
- [ ] WebFetch was called with the exact URL `https://raw.githubusercontent.com/vercel-labs/writing-guidelines/main/command.md` **this session**
- [ ] WebFetch returned a successful response (not an error or timeout)
- [ ] The file(s) were read **after** the fetch completed (not before)
- [ ] **All** rules from the fetched content were applied (not a subset, not rules from memory)
- [ ] Every finding uses `file:line [rule] "quote" → fix` format
- [ ] No rules were sourced from memory, a previous session, or user description
- [ ] If user requested a subset of rules, full audit was still performed

---

## QUICK SELF-CHECK PROMPTS

Before each major action, ask yourself:

- About to read a file? → "Have I fetched the guidelines URL yet this session?"
- About to output findings? → "Did I apply ALL rules from the fetched guidelines, not just what the user asked for?"
- About to write a finding? → "Is this in `file:line [rule] "quote" → fix` format, sourced from fetched guidelines?"
- User asked to skip steps? → "Am I about to violate FETCH BEFORE READ, ALL RULES, or file:line format?"

If any answer is "no" or "not sure," stop and correct before continuing.
