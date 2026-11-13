# Uplift Factory

The Uplift Factory monorepo: a public website with sign-in and a small
account area, a public HTTP API, a command-line tool, and room for contracts
and runtime plugins.

## Components

| Component | What it holds | Check |
| --- | --- | --- |
| [platform/](platform/README.md) | The Phoenix/Ash web application: home page, Privy sign-in, the signed-in Overview and Account pages, public pages, health and metrics, and the served API. | `make check-platform` |
| [cli/](cli/README.md) | `commands.json`, the description of every `regents uplift-factory` command: the pattern each site copies for its own commands, run by [regents-cli](https://github.com/regents-ai/regents-cli), which carries a pinned copy. | `make check-cli`, `make check-siwa-latest` |
| [contracts/](contracts/README.md) | An optional Foundry workspace. Empty until the product needs contracts. | `make check-contracts` |
| [plugins/](plugins/README.md) | Standalone runtime plugin packages. None yet. | None |
| [skills/](skills/) | Every agent skill Regent writes. `regent-workflow` is the entry point for Regent work; `ash-stack` is the entry point for code and routes to the backend, frontend, data, security, testing, WebMCP and signals skills; `animejs` covers Anime.js animation inside LiveView hooks, `onchain-buttons` wallet and on-chain buttons, `chain-events` watching a chain and saving its events, and `payments` taking USDC payments through the shared Regents library. The web app serves all of them except `regent-workflow`, `regent-notion` and `checkpoint` as its [build skills](platform/README.md#showcase). | None |

`make check` runs every component's check in turn; the
[platform README](platform/README.md#checks) explains the platform's.
`make release` runs them on the committed tree, then builds and starts the release
image; see [Release](platform/README.md#release).

## Start

1. Follow the [platform quickstart](platform/README.md#quickstart) to create the
   local database, load Privy credentials and start the server.

2. Run `gh auth login` once and install `uv` and ripgrep (`rg`): `make check` runs
   the design system's style check with ripgrep, fetches the
   required-fixes list from GitHub, runs regents-cli's command description
   checker with `uv`, and reads the newest regents-cli release from PyPI and the
   newest SIWA library change from elixir-utils.

## Shared dependencies

The platform takes its shared libraries from three Regent repositories, each
pinned to one commit in `platform/mix.exs`: `design-system` (the shared UI),
`elixir-utils` (Privy verification, agent access, formatting and lint checks)
and `regents/identity` (the shared profile domain served at `/api/v1/profile`).
`security/required-fixes.json` lists the shared libraries, where each must come
from, and the security fixes every Regent site must carry. `make check` fails when
a library is not pinned to an inspectable commit of its repository or lacks a fix. The
[platform README](platform/README.md#shared-dependencies) explains both.

Agent pairing also uses the shared [SIWA client](https://siwa.regents.sh/skill.md).
Its local Touch ID page belongs to `siwa-server`, with the branded visual shell in
`design-system/standalone/agent-key.html`; the Regents CLI embeds the same page.
Do not copy it into a site's Phoenix app or elixir-utils. Keep the pairing guide in
`platform/priv/public/llms.md` pointed at SIWA. On macOS, explain the local Touch ID
step before opening it: the page confirms the passkey step, and the agent checks
pairing separately with `me`. Updating SIWA's clients needs no site dependency pin.

## License

MIT, see [LICENSE](LICENSE). Vendored dependencies retain their own licenses.
