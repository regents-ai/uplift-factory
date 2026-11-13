# Working in Techtree Factory

Read `/Users/sean/Documents/regent/AGENTS.md` and the workspace
`regent-workflow` skill first; they apply here in full. This file adds what is
particular to this repository.

- This repository is private. Never copy its code, or a customer's material,
  into the public `regents-ai/techtree` repository.
- Never commit customer examples, repositories, traces, keys or results. Tests
  use only the public material under `samples/`.
- Use the named off-the-shelf library for each job (see README.md). Do not
  build an evaluator, trainer, task format or agent runtime here.
- Python with `uv`. Command-line output follows the workspace
  `rich-terminal-output` skill.
- A line's status in README.md changes to "Runs" only after it has run end to
  end on sample material and its test is committed.
- Nothing that spends money on models or compute runs without a written,
  approved budget.
- Hard cutover only: no fallbacks, aliases or compatibility branches.
- Follow-ups go in `/Users/sean/Documents/regent/docs/backlogs/techtree.md`.
