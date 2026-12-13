# Uplift Factory commands

`COMMANDS.md` describes every command first; `commands.json` is the same list in the form
the command line reads, whose code lives in `regents-cli`. Change the docs, then the route,
its OpenAPI operation and `commands.json` in one commit, verify with `make check-cli` from
the repository root, then send the change note. `README.md` explains each step and what
does not belong here.

## Current CLI & Ecosystem Alignment

- **Current `regents-cli` release:** `regents-cli 2.0.2` (`41` live Techtree MCP tools, zero `--input -` usage — pass structured JSON via stdin piping or explicit flags as documented, never `--input -`).
- **Companion surfaces:** Public Techtree storefront at [regents.sh/techtree](https://regents.sh/techtree), unified platform repo at [github.com/regents-ai/regents](https://github.com/regents-ai/regents), and sibling focus product **Regents Cloak** (`0.9.3 Beta`).
- **Customer trace API hygiene:** Paired-agent `techtree_orders_trace` structured JSON responses and customer-downloadable traces are strictly scrubbed of internal COGS, CU, spend-cap, and Stripe accounting fields (`Package.has_internal_cost_key?/1`, `SkillTrace.for_stage/1`).

## Operational Rules

- **Isolated worktrees:** Use dedicated `git worktree` checkouts for parallel CLI/doc work; never edit concurrently in the primary checkout.
- **Zero `.env` reads or secret logging:** Never read `.env`, `.env.local`, or `.envrc`, and never log tokens, API keys, pairing codes, or `?apiKey=` query strings in CLI examples, docs, or command output.
- **Private 6PN/Flycast `regent-fileverse-api` invariant:** `regent-fileverse-api v2` keeps `0` public Fly IPs (`fdaa:4c:ea45:0:1::3f` private ingress only), `regents-sh-web` reaches it strictly via `http://regent-fileverse-api.flycast` (`inet6: true`), external `regent-fileverse-api.fly.dev` fails closed (`NXDOMAIN`), and Morgan + stdout `sed -u` strip `?apiKey=` from all logs (`RAW_APIKEY_LEAKS=0`).
- **Strict COGS/Stripe cost-scrubbing invariant:** Never expose internal COGS, spend caps, CU counts, or Stripe billing/cost internals in customer-facing CLI outputs, traces, reports, or packages.
- **Zero tight `gh run watch` loops:** Never run tight `gh run watch` or polling loops when checking CI or releases.
