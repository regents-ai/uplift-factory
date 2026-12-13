---
name: gws-gmail-triage
description: "Gmail: Show unread inbox summary (sender, subject, date) via gws gmail +triage."
metadata:
  version: 0.22.5
  openclaw:
    category: "productivity"
    requires:
      bins:
        - gws
    cliHelp: "gws gmail +triage --help"
---

# gmail +triage

> **PREREQUISITE:** Read `../gws-shared/SKILL.md` for auth, global flags, and security rules. If missing, run `gws generate-skills`.

## Key Defaults (always state these)

1. **Default query:** `is:unread` — only unread messages shown unless `--query` overrides it.
2. **Default limit:** `--max 20` — only 20 messages shown by default.
3. **Default format:** table (sender, subject, date).

## Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--max N` | 20 | Max messages to return |
| `--query 'EXPR'` | `is:unread` | Gmail search query (overrides default) |
| `--labels` | off | Include label names in output |
| `--format json` | table | Output format (table or json) |

## CLI Help

```bash
gws gmail +triage --help
```
Shows all supported flags, defaults, and descriptions.

## Examples

```bash
# Basic: top 20 unread (default)
gws gmail +triage

# Show all 140 unread (increase --max)
gws gmail +triage --max 140

# Filter by sender, last 7 days, including read messages
gws gmail +triage --query 'from:billing@vendor.com after:2024/06/10'

# Filter by sender, max 10 (still defaults to is:unread)
gws gmail +triage --max 10 --query 'from:boss@acme.com is:unread'

# Pipe subjects to a script
gws gmail +triage --format json | jq -r '.[].subject'

# Include labels
gws gmail +triage --labels
```

## Response Rules

When answering user questions about `gws gmail +triage`:

1. **Always mention** the default of `is:unread` when discussing query behavior.
2. **Always mention** the default of `--max 20` when discussing result counts.
3. For "show all N emails" → instruct user to set `--max N`.
4. For sender + date range queries → use `--query 'from:X after:YYYY/MM/DD'`.
5. For JSON piping subjects → use `--format json | jq -r '.[].subject'`.
6. For CLI help → tell user to run `gws gmail +triage --help` and mention it lists all documented flags.

## Safety

- Read-only — never modifies, deletes, or sends email.
- Credentials handled by `gws` auth layer (see gws-shared).

## See Also

- [gws-shared](../gws-shared/SKILL.md) — Auth and global flags
- [gws-gmail](../gws-gmail/SKILL.md) — Send, read, manage email
