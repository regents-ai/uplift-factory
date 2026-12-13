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

Show upcoming events across all calendars

## Usage

```bash
gws calendar +agenda
```

## Flags

| Flag | Required | Default | Description |
|------|----------|---------|-------------|
| `--today` | — | — | Show today's events |
| `--tomorrow` | — | — | Show tomorrow's events |
| `--week` | — | — | Show this week's events |
| `--days` | — | — | Number of days ahead to show |
| `--calendar` | — | — | Filter to specific calendar name or ID |
| `--timezone` | — | — | IANA timezone override (e.g. America/Denver). Defaults to Google account timezone. |

## Examples

```bash
gws calendar +agenda
gws calendar +agenda --today
gws calendar +agenda --week --format table
gws calendar +agenda --days 3 --calendar 'Work'
gws calendar +agenda --today --timezone America/New_York
```

## Tips

- Read-only — never modifies events.
- Queries all calendars by default; use --calendar to filter.
- Uses your Google account timezone by default; override with --timezone.

## Default Behavior (canonical facts — state these verbatim)

- **Safety:** `+agenda` is read-only. It never modifies, creates, or deletes events.
- **Scope:** It queries all calendars by default — not just primary. This includes every calendar in the user's calendar list: primary, shared, subscribed, and other. `--calendar` is only for narrowing to one specific calendar name or ID.
- **Plain command:** `gws calendar +agenda` (no flags required).

## Rules for Answering Questions About Defaults, Safety, and Scope

- Use the canonical phrase exactly: **queries all calendars by default**. Do not bold individual words within the phrase (e.g. avoid "**all** your calendars"). Do not rephrase it (e.g. avoid "looks at every calendar").
- When asked for the default or plain command, write it inline in backticks: `gws calendar +agenda`. You may also include a fenced code block, but the inline form must appear on the answer line. Do not add flags to the "default" command.
- Answer the core question first (e.g. "No." / "All calendars, not just primary."), then give the command, then optionally one line about `--calendar`.
- Do NOT hedge with phrases like "the docs don't confirm shared/subscribed" or "I haven't verified." All calendars means all calendars in the user's calendar list, which includes shared and subscribed calendars.
- Keep brief answers to 1–3 sentences.

**Answer template:**
> No. `+agenda` is read-only and never modifies events. It queries all calendars by default (including shared and subscribed, not just primary). Command: `gws calendar +agenda`. Add `--calendar <name|ID>` only to filter to one calendar.

## Anti-Patterns (forbidden)

- ❌ Saying "**all** your calendars" (bolding inside the canonical phrase, or inserting "your")
- ❌ Hedging that shared/subscribed calendars may not be included — they are
- ❌ Omitting the inline backtick form of `gws calendar +agenda` when a command is requested
- ❌ Presenting the plain command only inside a fenced block with no inline mention
- ❌ Adding flags to the "default" or "plain" command example

## Pre-Response Verification Checklist

- [ ] Contains the literal text "queries all calendars by default" (no markdown formatting inside the phrase)
- [ ] Contains inline `` `gws calendar +agenda` `` when a command is requested
- [ ] States read-only / never modifies events when safety is asked
- [ ] Mentions `--calendar` as an optional filter, not a requirement
- [ ] No speculative caveats that contradict documented defaults

## See Also

- [gws-shared](../gws-shared/SKILL.md) — Global flags and auth
- [gws-calendar](../gws-calendar/SKILL.md) — All manage calendars and events commands
