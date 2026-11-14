# vercel-react-best-practices

## Source

- Skill: `vercel-react-best-practices`, from https://github.com/vercel-labs/agent-skills, folder `skills/react-best-practices` (the folder name differs from the Skill's `name`; this experiment uses the name).
- Commit: `dc8367e6f91c022d83361f03c3313fa05e848ee5` (the last commit touching the folder, 2026-04-14T11:37:17Z), downloaded 2026-11-14.
- Licence: MIT. The repository README has a "License" section that says MIT, and the Skill's front matter says `license: MIT` (author `vercel`, version 1.0.0). The repository has no LICENSE file at its root (a request for it returned 404), so the licence rests on those two statements.
- Changes: none. `skill/` holds all 76 files of the folder byte for byte: `SKILL.md`, `AGENTS.md` (the compiled guide), `README.md`, `metadata.json` and `rules/*.md`, one file per rule. Their sha256 values are in /tmp/tt-experiment-1114/sources/provenance.json.
- What the evaluated agent sees: only `SKILL.md`, sent whole as the system message. That is the list of 70 rule ids with a one-line description each; the agent never sees the rule files.

## Task

Each case shows a short piece of React, Next.js or TypeScript code that breaks exactly one of the Skill's rules, lists five of the Skill's rule ids, and asks which of them the code breaks; the reply is that rule's id (for example `async-parallel`). This is the Skill's stated use, reviewing code against its rules, narrowed to five candidates so that the local model's result lands in the target range (see Calibration).

## Scoring and why it is fair

- The scorer is the backend's own: the reply, trimmed, must equal the answer exactly (`skill_tasks.reward`).
- Every answer is a rule id printed in `SKILL.md` and listed among the question's five choices, so the agent can know every answer from what it is shown. The choices are bare ids; what each rule means is only in `SKILL.md`.
- Each snippet follows the "incorrect" pattern of its rule's own file (`skill/rules/<id>.md`), in my own code, and was checked against the other rules so that it does not also break one of them by accident. For example, no snippet outside the data-fetching case fetches inside `useEffect`, no snippet outside the immutability cases calls `.sort()`, no snippet outside the conditional-render cases uses `&&` with a number, and route handlers never await two independent things in a row.
- Eleven rules are never answers, because their one-line descriptions overlap another rule too closely to give one right answer: `async-cheap-condition-before-await` (its file calls it a special case of `async-defer-await`), `async-api-routes`, `async-dependencies`, `server-parallel-nested-fetching`, `server-cache-lru`, `client-event-listeners`, `rerender-transitions`, `rendering-activity`, `rendering-resource-hints`, `advanced-event-handler-refs`, `advanced-use-latest`. Snippets were written so that none of these fits them either.
- Where a snippet alone would not show the problem, the question says the fact that matters, in plain words and without naming a rule: that a component appears three times on one page, that a list usually holds over 2,000 entries, that people wait about a second after a click while code downloads.
- There are no trick cases.

## Cases

- 83 cases over 56 different rules in /tmp/tt-experiment-1114/vercel-react-best-practices/cases/, all written for this experiment by /tmp/tt-experiment-1114/scripts/cases_vercel.py. No code is copied from the rule files or `AGENTS.md`.
- Cases per category: server 21, rerender 14, bundle 13, js 11, rendering 9, async 7, client 6, advanced 2. 37 rules have one case, 11 have two, 8 have three.
- Three question wordings take turns; each gives the kind of file and any fact the rule depends on, then the code, then five choices. Case ids are neutral and do not name the rule.
- `wrong` is the closest-looking other rule id, and is always one of the five choices; for most cases it is the choice that takes `SKILL.md` to rule out.
- The other three choices are picked by a hash of the case id from the 59 rules that can be answers, never from the eleven overlapping rules above, and the five are put in an order set by the same hash. Nothing about the answer decides the order.
- Every answer appears in the original `SKILL.md`, so the backend's copied-cases check will not refuse a revision for listing rule ids. It will refuse a revision that quotes a working case's prompt.

## Calibration

- First set: 87 cases over 59 rules, more than half of them in the three lowest-impact categories (`rerender-`, `rendering-`, `js-`). One repeat solved 20 of 87 (23.0%), just under the 25–65% target. File: /tmp/tt-experiment-1114/vercel-react-best-practices/measure/pilot-with-skill.jsonl. By category: `async-` 4/7, `server-` 4/15, `bundle-` 3/9, `client-` 3/5, `advanced-` 1/2, `rerender-` 3/19, `js-` 2/19, `rendering-` 0/11. In 23 of the 67 failures the reply was not one of the Skill's ids at all: 4 were empty (the model spent its 4,096 tokens thinking) and 19 were made-up ids such as `rerender-conditional-render` or `js-loop-const`.
- Changes, all made at once:
  1. Fairness: one of the three question wordings had left out the case's context, which for some cases held the fact the rule depends on (for example that a module's state is set and read in the same render). All three wordings now carry it.
  2. Fairness: four cases were dropped whose rules `SKILL.md`'s one-line descriptions cannot tell apart or describe as something else: `js-index-maps` ("Build Map for repeated lookups") against `js-set-map-lookups` ("Use Set/Map for O(1) lookups"), three cases, and `js-batch-dom-css`, whose line says "Group CSS changes via classes or cssText" while its rule file is about interleaving style writes with layout reads.
  3. Mix: the Skill ranks its categories by impact. The second case of every rule that had two in the three lowest-impact categories was dropped (11 cases, chosen by rule, not by result), and 11 new cases were written for the four highest-impact categories (`bundle-` 4, `server-` 6, `client-` 1). This weights the set toward the Skill's own priorities. It was chosen knowing the first pass did better in those categories, and is reported as such.
- Second pass, same open questions after those changes: 17 of 83 (20.5%), still under the floor. File: /tmp/tt-experiment-1114/vercel-react-best-practices/measure/pilot2-with-skill.jsonl. By category: `async-` 3/7, `bundle-` 2/13, `client-` 3/6, `js-` 2/11, `rendering-` 1/9, `rerender-` 2/14, `server-` 3/21, `advanced-` 1/2. The 11 new cases solved 3. Of the 72 cases in both passes, 58 had the same result; the rebalance did not raise the rate.
- Change 4: open recall of one id among 70 was too hard for this model, and no fair change of case mix fixed it, so every question now lists five choices (above). The code, the context and the answers did not change.
- Third pass, the five-choice questions, one repeat: 45 of 83 (54.2%), inside the range. File: /tmp/tt-experiment-1114/vercel-react-best-practices/measure/pilot3-with-skill.jsonl. Every reply was a rule id from `SKILL.md`; of the 38 failures, 22 picked the recorded close rule (`wrong`), 13 another listed choice and 3 an id that was not listed. The three wordings scored alike (14/28, 16/28, 15/27). No case was changed after this pass.

## Baseline

- Model: `nemotron-3-nano:4b` on the local Ollama (weights `sha256:af872b2f…`, 32,768-token context), the backend's settings (temperature 1.0, top_p 0.95, 4,096 tokens, thinking on). Two repeats of all 83 five-choice cases, with `SKILL.md` as the system message. File: /tmp/tt-experiment-1114/vercel-react-best-practices/measure/with-skill.jsonl.
- Repeat 1: 45 of 83 (54.2%). Repeat 2: 51 of 83 (61.4%). Both repeats together: 96 of 166 (57.8%). No errors and no retries.
- 36 cases were solved both times, 23 neither time, 24 once.
- By category, both repeats: `js-` 19/22, `client-` 10/12, `async-` 10/14, `advanced-` 3/4, `server-` 22/42, `bundle-` 12/26, `rerender-` 12/28, `rendering-` 8/18. The Skill's highest-impact categories are not the easiest here, so the improver has room in `bundle-`, `server-`, `rerender-` and `rendering-`.
- Of the 70 failures, 44 picked the recorded close rule (`wrong`), 19 another listed choice, 3 an id that was not listed, and 4 were empty (one reached the 4,096-token limit while thinking).
- Without the Skill (no system message), one repeat, for information: 40 of 83 (48.2%). File: /tmp/tt-experiment-1114/vercel-react-best-practices/measure/without-skill.jsonl. With five descriptive ids to choose from, the model's own React knowledge gets about half right, so the original `SKILL.md` adds about 10 points here, against about 55 for gitmoji and 15 for Dependabot. It helps most with the `js-` rules (5 of 11 without, 19 of 22 over two repeats with). 26 cases were never solved without the Skill but were solved at least once with it; 6 went the other way.
- Model work: 166 attempts, 16.0 minutes of model time, 103,077 completion tokens and 27,588 prompt tokens as Ollama reports them. Ollama counts only the prompt tokens it has not cached from the previous request, so most attempts report about 150; an attempt that starts cold (seen in the calibration passes) reports about 2,000, which is the real prompt size (`SKILL.md` plus the question). The backend records the same counts the same way.

## Doubts

- `rendering-content-visibility` could also be met by list virtualisation, which no rule names; within this Skill the rule is the only fit.
- The bundle cases rest on stated sizes ("about 400 KB") and on knowing which libraries are barrel-heavy (`lucide-react`, `@mui/material`, `@tabler/icons-react`, which the rule file names). `SKILL.md` names none of these libraries, so the barrel cases need the model's own knowledge of them.
- Mix change 3 above used what the first pass showed about categories. The cases themselves were not picked by result, but the share of easy and hard categories was.
- Five choices make the task easier than a real review, where the reviewer must recall the rule unprompted. A blind guess scores 20%, and the ids are descriptive (`js-tosorted-immutable`, `bundle-barrel-imports`), so a model can often rule choices out from the id alone. Without the Skill the model solved 48.2%, against 57.8% with it (Baseline above), so this set measures the model's own React knowledge more than the other two sets do. What an improved `SKILL.md` can still win is the 42% the model misses with the original, mostly the close call between the answer and `wrong`.
- The listed choices put the answer in every prompt by design. /tmp/tt-experiment-1114/check.py leaves the choice lines out of its leak search and checks instead that each question lists five different choices with the answer and `wrong` among them.
