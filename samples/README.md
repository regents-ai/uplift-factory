# Samples

Public material the factory's tests and examples run on. Nothing here comes
from a customer, and customer material never comes here: it lives in each
project's workspace, outside git (see the root README, "Customer material").

| Folder | What it is | Source and licence |
| --- | --- | --- |
| `skills/release-slug/` | A small Skill that turns a release title into its slug, imperfect on purpose: it leaves out two of the rules the tasks follow ("&" becomes "and"; "a", "an" and "the" are dropped). The quality check passes it (82.0, grade B) with nine findings. | Written for this repository. MIT, under this repository's licence. |
| `skills/unfinished-note/` | A Skill left unfinished on purpose: a name the format does not allow, a four-letter description, links to files it does not have. The quality check does not pass it (67.5, grade D). | Written for this repository. MIT, under this repository's licence. |
| `tasks/release-slug/` | Twenty tasks for `release-slug`, one file each: a made-up release title and its slug. `learning/` holds the ten the improvement may learn from, `unseen/` the ten kept for the final test; no title is in both. Some titles need neither missing rule, so the model solves a few without the Skill. | Written for this repository; each answer worked out by the full set of rules. MIT, under this repository's licence. |
| `evals/support-triage/` | An eval's material: `description.md`, what a support agent does, and twelve cases in `cases/`, one file each: a made-up customer message, asked for one label from a fixed five, and the label the team gave it. The intake check finds it usable. | Written for this repository. MIT, under this repository's licence. |
| `environments/csv-dedupe/` | An environment's material: `skill/`, a Skill for removing duplicate CSV rows, and three tasks in Harbor's format in `tasks/` (exact duplicates, duplicates by a named column, duplicates that differ only by spaces), each with its instruction, its CSV file, the image it runs in named by digest alone (`python@sha256:e48f…ed90`, a release of `python:3.13-slim`), a test that writes the reward, and a known-good solution; no task may reach the network. The source check and Harbor's task loader find it usable, and every task is sound. | Written for this repository. MIT, under this repository's licence. The image, `python:3.13-slim`, is the Docker Official Image, under its own licences. |
