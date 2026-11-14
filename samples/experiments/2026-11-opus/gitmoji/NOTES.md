# gitmoji

## Source

- Skill: `gitmoji`, from https://github.com/github/awesome-copilot, folder `skills/gitmoji`.
- Commit: `541d8f04995bdd454bbaea0c215c2a8ef7f21935` (the last commit touching the folder, 2026-07-27T04:23:20Z), downloaded 2026-11-14.
- Licence: MIT. The repository's LICENSE is the MIT licence, "Copyright GitHub, Inc."; the Skill's own front matter says `license: MIT`.
- Changes: none. `skill/` holds the folder byte for byte: `SKILL.md` and `references/gitmoji-reference.md`. Their sha256 values are in /tmp/tt-experiment-1114/sources/provenance.json.
- What the evaluated agent sees: only `SKILL.md`, sent whole as the system message (the backend's `measure.ask`). It never sees `references/gitmoji-reference.md`, the full list of 75 gitmojis.

## Task

Each case describes one change in plain words and asks which gitmoji the commit should use, as a bare shortcode (for example `:bug:`). This is the Skill's own "which gitmoji should I use?" use, listed under "When to Use This Skill".

## Scoring and why it is fair

- The scorer is the backend's own: the reply, trimmed, must equal the answer exactly (`skill_tasks.reward`).
- Every answer is one of the 16 shortcodes in the table that `SKILL.md` itself prints ("Step 2: Identify the Dominant Intent"), so the agent can know every answer from what it is shown.
- Answers are shortcodes, not Unicode emoji. Several gitmoji emoji carry an invisible variation selector (U+FE0F) that a model may or may not reproduce, which would make exact matching unfair. The prompts ask for the shortcode, which `SKILL.md` names as a supported notation.
- Each description was checked against the full list of 75 in `references/gitmoji-reference.md`, so that no more specific gitmoji fits better ("Specific beats generic"). Themes that have their own gitmoji were avoided: typos, file moves, dead code, adding dependencies, database, CI, logs, secrets, validation, accessibility, responsive design, animation, business logic, user experience.
- The tie rules in `SKILL.md` decide the close calls: a security bug is `:lock:`, an urgent production fix is `:ambulance:`, a breaking change is `:boom:` even when it removes code, formatting-only code changes are `:art:` and style-file changes `:lipstick:`.
- There are no trick cases. Each description says plainly what changed; the ones that look like two intents are settled by the rule quoted above.

## Cases

- 87 cases in /tmp/tt-experiment-1114/gitmoji/cases/, all written for this experiment by /tmp/tt-experiment-1114/scripts/cases_gitmoji.py. No case text comes from the Skill or its references.
- Answers by shortcode: `:lock:`, `:rotating_light:`, `:bug:`, `:ambulance:`, `:zap:`, `:art:`, `:boom:` 6 each; `:wrench:`, `:white_check_mark:`, `:arrow_up:`, `:sparkles:`, `:globe_with_meridians:`, `:recycle:`, `:lipstick:`, `:memo:`, `:fire:` 5 each.
- Three question wordings take turns, so no single phrasing dominates. Case ids are neutral (for example `session-cookie-flags`) and do not name the answer.
- `wrong` is the most plausible mistake for each case (for example `:bug:` for a security fix).
- The answers all appear in the original `SKILL.md`, so the backend's copied-cases check (`CopiedCases`) will not refuse a revision for listing them. It will refuse a revision that quotes a working case's prompt.

## Calibration

- First pass: 92 cases, one repeat, 57 solved (62.0%), just under the 65% ceiling. File: /tmp/tt-experiment-1114/gitmoji/measure/pilot-with-skill.jsonl.
- Change: to leave room under the ceiling, one case was dropped from each of the five shortcodes the model found easiest (`:sparkles:`, `:bug:`, `:lock:`, `:lipstick:`, `:recycle:`). The shortcodes were chosen by result; the case within each was the last one written, not the one the model solved. 87 cases remain. No case was edited.

## Baseline

- Model: `nemotron-3-nano:4b` on the local Ollama (weights `sha256:af872b2f…`), the backend's settings (temperature 1.0, top_p 0.95, 4,096 tokens, thinking on). Two repeats of all 87 cases, with `SKILL.md` as the system message. File: /tmp/tt-experiment-1114/gitmoji/measure/with-skill.jsonl.
- Repeat 1: 46 of 87 (52.9%). Repeat 2: 51 of 87 (58.6%). Both repeats together: 97 of 174 (55.7%). No errors.
- 35 cases were solved both times, 25 neither time, 27 once.
- By answer, both repeats: `:sparkles:` 10/10, `:recycle:` 10/10, `:lock:` 9/12, `:white_check_mark:` 8/10, `:zap:` 8/12, `:bug:` 8/12, `:memo:` 7/10, `:ambulance:` 7/12, `:art:` 7/12, `:lipstick:` 6/10, `:wrench:` 5/10, `:fire:` 5/10, `:boom:` 4/12, `:globe_with_meridians:` 2/10, `:arrow_up:` 1/10, `:rotating_light:` 0/12.
- Of the 77 failures, 63 were another shortcode from the Skill's table (mostly `:bug:` or `:sparkles:` for something more specific), 12 were not a listed shortcode (`bug` without colons, made-up codes such as `:box_tool:`, a Unicode emoji), and 2 were spaced-out shortcodes (`: memo :`).
- Without the Skill (no system message), one repeat, for information: 1 of 87 (1.1%). File: /tmp/tt-experiment-1114/gitmoji/measure/without-skill.jsonl. 79 of the 86 failures were not one of the 16 shortcodes in the Skill's table (`:docs:`, `:code:`, `rocket`, `:package:`), so nearly everything the model gets right comes from `SKILL.md`.
- Model work: 174 attempts, 5.5 minutes of model time, 40,040 completion tokens and 14,526 prompt tokens as Ollama reports them. Ollama counts only the prompt tokens it has not cached from the previous request, so most attempts report about 50 prompt tokens; an attempt that starts cold reports about 1,950, which is the real prompt size (`SKILL.md` plus the question). The backend records the same counts the same way.

## Doubts

- The Skill's own output step asks for a whole commit message in a code block plus a one-line reason; the cases ask for the shortcode alone. The prompt's instruction is explicit, but a model following the Skill to the letter writes a message and fails. A revised Skill could fairly fix this.
- A few failures in the first pass were formatting slips (`: mmeo:`, `: wrench :`, a Unicode emoji instead of a shortcode). They count as failures under exact matching, as they would for the backend.
