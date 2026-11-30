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

Run `LIVE_URL=<factory URL> SIWA_AGENT_HOME=<paired agent folder> make live-check`
from the checkout of the running release. The default address is
`http://localhost:4000`. The check requires a Regents CLI that includes the
`uplift-factory` command group.

| What | Check |
| --- | --- |
| The database answers and all release migrations are applied | `/healthz` and `/api/v1/health` |
| The factory runs this checkout's commit | `/capabilities.json` |
| The CLI can reach the factory and the agent is paired | `regents uplift-factory doctor` and `regents uplift-factory agents whoami` |
