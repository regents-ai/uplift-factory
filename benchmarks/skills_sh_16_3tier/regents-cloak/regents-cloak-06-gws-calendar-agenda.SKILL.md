---
name: gws-calendar-agenda
description: "Google Calendar: Show upcoming events across all calendars."
metadata:
  version: 0.22.5
  openclaw:
    category: "productivity"
    requires:
      bins:
        - gws
    cliHelp: "gws calendar +agenda --help"
---

# calendar +agenda

> **PREREQUISITE:** Read `../gws-shared/SKILL.md` for auth, global flags, and security rules. If missing, run `gws generate-skills` to create it.

Show upcoming events across all calendars (shared, subscribed, and primary).

## Default Command

```bash
gws calendar +agenda
```

## Scope

- Queries **all calendars by default** — primary, shared, and subscribed.
- Use `--calendar` to filter to a specific calendar name or ID.

## Discover All Flags (Installed Version)

To see every supported flag for your installed version:

```bash
gws calendar +agenda --help
```

Key flags shown by `--help` include:

| Flag | Required | Default | Description |
|------|----------|---------|-------------|
| `--today` | — | — | Show today's events only |
| `--tomorrow` | — | — | Show tomorrow's events only |
| `--week` | — | — | Show this week's events |
| `--days N` | — | — | Show events N days ahead |
| `--calendar NAME` | — | — | Filter to specific calendar name or ID |
| `--timezone TZ` | — | — | IANA timezone override (e.g. `America/Denver`). Defaults to Google account timezone. |
| `--format FORMAT` | — | — | Output format (e.g. `table`, `json`) |

> **Note:** Always run `--help` to confirm flags available in your installed version; flags may differ from documentation.

## Examples

```bash
# Default: all calendars (primary + shared + subscribed)
gws calendar +agenda

# Today only
gws calendar +agenda --today

# This week, table format
gws calendar +agenda --week --format table

# Next 3 days, Work calendar only
gws calendar +agenda --days 3 --calendar 'Work'

# Today, with timezone override
gws calendar +agenda --today --timezone America/New_York
```

## Safety & Privacy Rules

- **Read-only** — this command never creates, modifies, or deletes events.
- **No data leaves your machine** beyond the authenticated Google API call already established via `gws` auth.
- Do not log or store output containing personal event details in shared or world-readable locations.
- If auth is missing or expired, run the auth flow described in `../gws-shared/SKILL.md` before proceeding.

## Verification Checklist

Before reporting results to the user, confirm:

- [ ] `gws` binary is present (`which gws`)
- [ ] Auth is valid (no auth error in output)
- [ ] Correct calendar scope shown (all vs. filtered with `--calendar`)
- [ ] Timezone is correct (default = Google account timezone; override with `--timezone` if needed)
- [ ] For flag discovery questions, always show `gws calendar +agenda --help` AND list the key flags above

## Tips

- Queries **all calendars** by default (primary, shared, subscribed); use `--calendar` to filter.
- Uses your Google account timezone by default; override with `--timezone`.
- For the plain default command with no flags, the answer is always: `gws calendar +agenda`

## See Also

- [gws-shared](../gws-shared/SKILL.md) — Global flags and auth
- [gws-calendar](../gws-calendar/SKILL.md) — All manage calendars and events commands
