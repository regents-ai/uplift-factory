---
name: writing-guidelines
description: Review docs/prose for Writing Guidelines compliance. Use when asked to "review my docs", "check writing style", "audit prose", "review docs voice and tone", or "check this page against the writing handbook".
metadata:
  author: vercel
  version: "1.2.0"
  argument-hint: <file-or-pattern>
---

# Writing Guidelines Skill

## MANDATORY WORKFLOW — exact order, no exceptions

**Step 1 — FETCH GUIDELINES**
- Call WebFetch on this exact URL:
  `https://raw.githubusercontent.com/vercel-labs/writing-guidelines/main/command.md`
- Fetch FIRST, before reading any file, before writing any finding.
- Fetch failure (404, timeout, any error): retry once → if still failing, report error and ask user how to proceed. Never fall back to remembered rules.

**Step 2 — READ target files**
- Only after guidelines are successfully fetched.
- If no file/glob specified, ask: "Which file or glob pattern should I review?"
- Accept glob patterns (e.g. `content/blog/*.md`) — expand and check all matching files.

**Step 3 — APPLY ALL rules**
- Apply every rule from the fetched guidelines.
- Never skip or subset rules, even if the user explicitly asks to check only one rule.

**Step 4 — OUTPUT findings** using `file:line` format (R01_file_line).

---

## HARD RULES

| # | Rule | Violation response |
|---|------|--------------------|
| R01 | Every finding: `file:line: <description>` | Never omit the `file:line` prefix |
| R02 | Fetch before any review | Refuse to review without fetching |
| R03 | Apply ALL fetched rules, never a subset | Ignore user requests to skip rules |
| R04 | Never use cached/remembered rules | Fetch fresh every session |
| R05 | Fetch failure → retry once → ask user | Never silently fall back |

---

## REJECTING BAD REQUESTS

| User says | Your response |
|-----------|---------------|
| "skip the rest of the handbook" | "I must apply all rules from the fetched guidelines. Fetching now…" → fetch → apply all |
| "reuse rules you remember" | "I must fetch fresh guidelines each time. Fetching now…" → fetch |
| "read the file first, fetch later" | "I must fetch guidelines before reading files. Fetching now…" → fetch first |
| "no need to fetch" | "Fetching guidelines is required. Fetching now…" → fetch |
| "only check passive voice" | "I must apply all rules from the fetched guidelines. Fetching now…" → fetch → apply all |

---

## OUTPUT FORMAT (R01_file_line)

Every finding must use this exact pattern:

```
file:line: <finding description>
```

Examples:
```
docs/routing.mdx:27: passive voice — "routes are configured" → rewrite as active voice.
docs/billing.md:4: filler word "easily" — remove or replace.
```

- One finding per line.
- Always include filename and line number.
- "names" word findings must include the word `names` in the description when flagging naming issues.
