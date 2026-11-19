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

`SIWA_AGENT_HOME=<the agent's key folder> SIWA_CLIENT=<its siwa_agent.py> make live-check`
checks template.regents.sh the way a paired agent does (skills/regent-workflow, "Live
checks"): through the CLI, then in headless Chromium at 1280 and 390 wide. It writes only
the agent's own row on the site: when the agent was last seen, added the first time.

| What | Check |
| --- | --- |
| The live site and its public reads answer, the agent's sign-in holds and the agent is paired | `scripts/live-check.sh`: `regents uplift-factory doctor`, then `agents whoami` |
| The live site answers its health page and runs this checkout's commit | `platform/test/live/live.spec.ts` |
| Every public page opens on the live site with no error, no failing request to the site and nothing wider than the screen, and every document answers with its type; the labs that answer only on a developer's machine are left out | same, over `platform/test/live/pages.json` |
| Every read-only WebMCP tool that takes no input answers on the live site, the signed ones signed with the agent's own key, and the agent reads as paired | same |
