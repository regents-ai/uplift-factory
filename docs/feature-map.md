# Feature map

What a person or an agent can do on this site that a standing check proves, and that
check. The site keeps no tests (Sean, 19 Nov 2026: "Delete all tests from all repos,
the code works now and it will work in the future."), so the checks are the toys' runs
on the public samples and the live check of the released site.

## Factory operator commands

The factory runs on the operator's machine.

| What | Check |
| --- | --- |
| Run each line on its public sample and get a report. | The dated `make toys` run in [README.md](../README.md#toys). |

## Live site

`SIWA_AGENT_HOME=<the agent's key folder> make live-check` checks template.regents.sh
after a release (skills/regent-workflow, "Live checks"): through the CLI as the paired
agent, then in plain signed-out requests. Nothing is rendered, so no page's scripts,
errors, layout or WebMCP tools are looked at. It writes only the agent's own row on the
site: when the agent was last seen, added the first time.

| What | Check |
| --- | --- |
| The live site and its public reads answer, the agent's sign-in holds and the agent is paired | `scripts/live-check.sh`: `regents uplift-factory doctor`, then `agents whoami` |
| The live site runs this checkout's commit | same: `/capabilities.json` |
| Every public page answers 200 with an HTML page, and every public document answers 200 | same, over its page and document lists |
