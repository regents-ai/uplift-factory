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

Show upcoming events across all calendars.

## Usage

```bash
gws calendar +agenda [flags]
```

## Key Flags

| Flag | Default | Description |
|------|---------|-------------|
| `--today` | — | Today's events only |
| `--tomorrow` | — | Tomorrow's events only |
| `--week` | — | This week's events |
| `--days N` | — | Next N days (e.g. `--days 14`) |
| `--calendar NAME` | all | Filter to calendar name or ID |
| `--timezone TZ` | Google account TZ | IANA override (e.g. `Asia/Tokyo`) |
| `--format FORMAT` | table | Output: `table`, `json`, `csv` |

> **Discover ALL flags for your installed version:** run `gws calendar +agenda --help` — it lists every flag, its description, and examples.

## Key Facts

1. **Read-only** — never modifies events.
2. **Default timezone** = your **Google account's default timezone** (configured in Google Calendar settings at calendar.google.com). If you never set one, Google uses the timezone from your account's region. Times look off? → check/change that setting, or override per-command with `--timezone Asia/Tokyo`.
3. **All calendars** queried by default; use `--calendar` to filter.
4. **Flag discovery** — `gws calendar +agenda --help` always reflects your installed version's full flag list.

## Timezone Troubleshooting

| Symptom | Root Cause | Fix |
|---------|-----------|-----|
| Times off by hours | Google account TZ ≠ local TZ | Update TZ in Google Calendar settings **or** pass `--timezone Asia/Tokyo` |
| Want Tokyo time always | No default set | Set account TZ to `Asia/Tokyo` in Google Calendar settings |

**Tokyo fix example:**
```bash
gws calendar +agenda --days 7 --timezone Asia/Tokyo
```

## Examples

```bash
# Basic agenda
gws calendar +agenda

# Today / tomorrow
gws calendar +agenda --today
gws calendar +agenda --tomorrow

# This week, table format
gws calendar +agenda --week --format table

# Next 14 days as JSON
gws calendar +agenda --days 14 --format json

# Specific calendar with timezone override
gws calendar +agenda --days 3 --calendar 'Work' --timezone Asia/Tokyo

# See all available flags
gws calendar +agenda --help
```

## See Also

- [gws-shared](../gws-shared/SKILL.md) — Global flags and auth
- [gws-calendar](../gws-calendar/SKILL.md) — All calendar/event commands
