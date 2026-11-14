# dependabot

## Source

- Skill: `dependabot`, from https://github.com/github/awesome-copilot, folder `skills/dependabot`.
- Commit: `9fd4597c60d7ca3c290fe8d142797e96f1d306f8` (the last commit touching the folder, 2026-11-04T19:06:04Z), downloaded 2026-11-14.
- Licence: MIT. The repository's LICENSE is the MIT licence, "Copyright GitHub, Inc."; the Skill's front matter has no licence line, so the repository licence applies.
- Changes: none. `skill/` holds the folder byte for byte: `SKILL.md` and `references/dependabot-yml-reference.md`, `references/example-configs.md`, `references/pr-commands.md`. Their sha256 values are in /tmp/tt-experiment-1114/sources/provenance.json.
- What the evaluated agent sees: only `SKILL.md`, sent whole as the system message. It never sees the three reference files.

## Task

Each case lists every file of a made-up repository and asks which `package-ecosystem` values its `.github/dependabot.yml` needs so that every dependency manifest is covered, as an alphabetical, comma-separated list with no spaces (for example `docker,github-actions,npm`). This is step 1 of the Skill's own configuration workflow, "Detect All Ecosystems".

## Scoring and why it is fair

- The scorer is the backend's own: the reply, trimmed, must equal the answer exactly (`skill_tasks.reward`). The prompt fixes the order and the separator, so there is one right string per case.
- Answers are computed, not typed: /tmp/tt-experiment-1114/scripts/cases_dependabot.py maps every manifest in the listing to its value by the table in `SKILL.md` ("Step 1: Detect All Ecosystems") and its two notes (pnpm and yarn use `npm`; `uv` when `uv.lock` is present, otherwise `pip`), then sorts and joins the distinct values. So every answer follows from what the agent is shown.
- Three places where the table itself gives two answers are left out of every case: `*.tf` files (listed under both `terraform` and `opentofu`), `bun.lockb` (a Bun project's `package.json` would also match `npm`), and repositories that mix uv and pip projects.
- The other files in each listing (README, licence, editor settings, source files, `.github/CODEOWNERS` and the like) are never manifests in the table. None is named to look like one.
- There are no trick cases.

## Cases

- 84 cases in /tmp/tt-experiment-1114/dependabot/cases/, all generated for this experiment by /tmp/tt-experiment-1114/scripts/cases_dependabot.py from small repository parts written for it. No case text comes from the Skill.
- Mix by number of ecosystems in the answer: 34 cases with one, 35 with two, 12 with three, 3 with four.
- Every value in the table appears in some answer except the three left out above (`terraform`, `opentofu`, `bun`).
- Two question wordings take turns. Case ids are neutral.
- `wrong` is the most plausible mistake: a tool's own name where the table gives another value (`go` for `gomod`, `dart` for `pub`, `hex` for `mix`, `dotnet` for `nuget`), or a missed ecosystem.

## Calibration

- First set: 86 repositories of realistic size, one to seven ecosystems each (most had three to five). One repeat solved 4 of 86 (4.7%), far below the 25–65% target. The local model left out `github-actions` in all 57 cases with workflow files and `docker-compose` in all 18 with a compose file, and often wrote a tool's name (`go`, `dart`, `erlang`, `dotnet`) instead of the table's value. Every case with two or more ecosystems failed. File: /tmp/tt-experiment-1114/dependabot/measure/pilot-with-skill.jsonl.
- Change: the mix moved to smaller repositories (the 84 above), keeping the same kinds of parts, answers and wording, with no tricks added. One repeat then solved 32 of 84 (38.1%): 24 of 34 one-ecosystem cases, 7 of 35 two-ecosystem cases, 1 of 12 three-ecosystem cases, none of the 3 four-ecosystem cases. File: /tmp/tt-experiment-1114/dependabot/measure/pilot2-with-skill.jsonl.
- What the Skill could teach: the model still left out `github-actions` in 19 of 22 cases, `docker-compose` in 7 of 7, `devcontainers` in 4 of 4, `gitsubmodule` in 3 of 3 and `pre-commit` in 4 of 5. All of these are rows of the Skill's own table, which is the room a better `SKILL.md` has.
- Two cases had a noise file changed, not their answers: `devcontainer-template`'s `Dockerfile.notes.md`, which could be misread as a Dockerfile, became `scripts/post-create.sh`, and `poetry-library`'s extra files were changed so it no longer read almost the same as `python-lib-precommit`. The new case files were written while the second pass was running; the runner reads each case when it asks it, so by the recorded attempt times that pass asked `devcontainer-template` in its old form and `poetry-library` in its new form. The final baseline below used only the current files.

## Baseline

- Model: `nemotron-3-nano:4b` on the local Ollama (weights `sha256:af872b2f…`, 32,768-token context), the backend's settings (temperature 1.0, top_p 0.95, 4,096 tokens, thinking on). Two repeats of all 84 cases, with `SKILL.md` as the system message. File: /tmp/tt-experiment-1114/dependabot/measure/with-skill.jsonl.
- Repeat 1: 21 of 84 (25.0%). Repeat 2: 19 of 84 (22.6%). Both repeats together: 40 of 168 (23.8%), just under the 25% floor. No errors and no retries.
- 13 cases were solved both times, 57 neither time, 14 once.
- By number of ecosystems in the answer, both repeats: one 33/68, two 7/70, three 0/24, four 0/6.
- Values left out or written wrongly, both repeats: `docker-compose` 14 of 14, `github-actions` 42 of 44, `pre-commit` 9 of 10, `devcontainers` 7 of 8, `gomod` 12 of 14 (the model wrote `go` instead, 12 times), `gitsubmodule` 5 of 6, `nuget` 7 of 10, `mix` 7 of 10, `helm` 5 of 8. `npm`, `swift` and `composer` were never missed. 10 replies were empty: the model finished thinking and gave no answer.
- Why this is lower than the 38.1% calibration pass on nearly the same cases: the server, weights and context were the same, no reply reached the 4,096-token limit (the longest was 2,310) and reply lengths matched. 11 cases solved in the calibration pass were never solved in the final, and 6 went the other way; three of the eleven are Go cases where the model wrote `go`. That is the spread of sampling at temperature 1.0 over one repeat. The three runs together solved 72 of 252 (28.6%). I did not adjust the mix again: the 23.8% is about the floor, and tuning to a noisy result would pick cases by outcome.
- Without the Skill (no system message), one repeat, for information: 7 of 84 (8.3%), six of them one-ecosystem cases. File: /tmp/tt-experiment-1114/dependabot/measure/without-skill.jsonl. Without the table the model writes tool names (`yarn`, `go`, `python`, `pnpm`, `poetry`, `pypi`), so the Skill roughly triples the score.
- Model work: 168 attempts, 8.8 minutes of model time, 64,731 completion tokens and 24,151 prompt tokens as Ollama reports them. Ollama counts only the prompt tokens it has not cached from the previous request, so most attempts report about 100; an attempt that starts cold reports about 3,690, which is the real prompt size (`SKILL.md` plus the question). The backend records the same counts the same way.

## Doubts

- The backend's copied-cases check refuses a revised `SKILL.md` that holds a working case's answer as a whole word when the original does not. Single values (`npm`, `github-actions`) are in the original, so they are safe, but a list such as `github-actions,npm` is not. A revision that writes a worked example ending in exactly such a list would be refused. The improver should be told to give rules, not example answer lists.
- The task asks for one piece of the Skill's workflow, not a whole `dependabot.yml`. The whole file has many right forms and cannot be scored exactly; the list of ecosystem values can.
