# Changelog

This file is append-only. Add new dated entries at the end, in chronological order.
Do not edit, reorder, or remove existing entries; append corrections separately.

## 2026-09-22 — Template cut from Regents

- Cut this template from the Regents monorepo at commit `0bbd67c`.
- Kept the Phoenix/Ash platform with the public home page, Privy wallet sign-in,
  the signed-in Overview and Account pages, the public pages, health and
  metrics, `/llms.txt`, `/openapi.json` and the served API, the design-system
  styling, a pnpm CLI skeleton, an empty optional contracts workspace and an
  empty plugins folder.
- Renamed the placeholder product to Ash Template (`ash_template`, `AshTemplate`,
  `ash-template`, `ASH_TEMPLATE_`).
- Removed everything specific to Regents: staking, Redeem, Autolaunch,
  Formation, Regents Club, ENS, OpenSea, the blog, Regent Names and claims,
  public profiles, agent sign-in, sprites, the Base RPC reads, the Regents CLI
  commands and the Solidity contracts.

## 2026-09-22 — PostgreSQL 17 pin

- Pinned `postgres 17.7` in `platform/.tool-versions`, the server every environment runs.

## 2026-09-22 — mint 1.10.1

- Moved the mint HTTP client to 1.10.1, which closes the medium-severity
  EEF-CVE-2026-82672 (HTTP/1 response smuggling through an unvalidated
  chunk-size line). Lockfile-only change.

## 2026-09-22 — Template cleanup

- `scripts/init.sh` also renames the camel-case `ashTemplate` and the
  capitalised display name "ASH TEMPLATE" in the terms.
- Removed browser code no page used: the HomeField, HomeHero, InfoDialog and
  ModalDialog hooks, the background manifest and its images, the bundled font
  copies (the design system serves the fonts), the unused brand images and
  screenshots, the compatibility token file and the unused styles.
- Sign-in errors and warnings no longer name Regent. The Account page no longer
  shows a World ID row, and linked identities accept only X, GitHub and
  Farcaster.
- Removed the unused public-profile read and the picosat solver; `simple_sat`
  is the one solver.
- The route handoff files are `priv/handoff/route-catalog.*`, and test names
  carry no ticket tags.
- The CLI runs Vitest 4.1.11 with Vite 7.3.6 and an esbuild floor; CI takes its
  Node version from `platform/.tool-versions`.
- `make check` runs every component's gate; the platform gate adds the
  TypeScript typecheck and unit tests.

## 2026-09-22 — Placeholder brand, no local acceptance tooling

- The homepage hero shows a still placeholder image; the animated crown, its
  helpers and their tests are gone. The favicons, `mark.png` and the flat marks
  are a neutral placeholder square under the same file names. `AGENTS.md` lists
  what a new site must replace by hand.
- Removed the local acceptance tooling: the setup and reset scripts, their mix
  tasks and guide, and the acceptance branch of the local database fixture.
- `PRIVY_VERIFICATION_KEY` is read as given: the PEM with real line breaks.
- The minimum PostgreSQL version the repository declares stays at 14; at 17
  AshPostgres writes upserts as MERGE statements that lose the schema prefix.

## 2026-09-25 — Skills folder with the Anime.js skill

- New `skills/` folder for agent skills that go with this stack. The first is
  `skills/animejs`: Anime.js 4.5.0 inside LiveView hooks, with a docs lookup
  script and hook rules checked in a browser against LiveView 1.2.11.

## 2026-09-26 — Every Regent skill lives here

- `skills/` now holds every skill Regent writes: `regent-workflow` (the entry
  point), `regent-notion` and `checkpoint` joined the Ash and Anime.js skills.
  The workspace links to them; skills Regent only uses stay in the workspace.

## 2026-09-26 — Commands are described, not built, here

- `cli/` now holds `commands.json`, the description of every `regents ash-template`
  command in the `regents.commands.v1` format. The placeholder `ash-template` command
  package is gone; the code for every Regent site's commands lives in `regents-cli`.
- `make check-cli` checks the description against the format and the site's OpenAPI
  documents, using `regents-cli` beside this repository.

## 2026-09-26 — Skills for on-chain buttons and chain events

- `skills/onchain-buttons`: wallet and on-chain buttons driven by a hook's own click
  listener, sending from the signed-in wallet, with the server checking each result at
  the latest block. Its example hook and tests run against this template's wallet code.
- `skills/chain-events`: watching a chain at the latest block, saving each event once
  with a cursor, and updating pages through Ash notifications after the save.
- `regent-workflow` now says a press sends from the signed-in wallet.

## 2026-09-27 — The server builds every on-chain step

- `onchain-buttons` now has one way to build a step: the server encodes it and pushes
  the review to the page. The browser-built example is gone; sites that still build
  steps in the browser are listed in the skill's backlog.

## 2026-09-27 — One release path, checked end to end

- `make release` refuses uncommitted changes, runs `make check`, builds HEAD's
  `platform/` into an image and starts it against a throwaway PostgreSQL: the staging
  release commands, the health endpoint, a built stylesheet and the server's database
  connection. It prints the app commit, the shared-library commits and the image digest.
- `make check-cli` fetches regents-cli's checker from GitHub at the commit the
  `Makefile` pins, instead of using `regents-cli` beside this repository.

## 2026-09-27 — The best parts of the sites, brought in

- Every page names itself: one table in `PublicDocuments` holds each page's title and
  search description, every page assigns them, and the layout adds the site name once
  (from Regents 7f866f87). The Overview and Account pages no longer show the bare site
  name.
- Error pages say "We can't find that page" or "Something went wrong" (from Keyfleet
  73145ed).
- A visit to the site's www. address moves to the same page at the site's address
  (from Regents c45e7cd5).
- An `/api` request with a body the server can't read is answered in JSON, like every
  other API error (from Regents ee7d1d51).
- `/healthz` reads one of the site's own tables and answers "unavailable" when it
  can't, and is never cached (from Autolaunch e7f296f).
- Reading pages send no referrer (from Techtree bcf47ba). Sign-in pages keep the
  browser's default for Privy.
- The copy button can copy an element on the page by its id, and selects that text
  when the browser refuses the clipboard, saying "Selected" (from Patchbay 45a7c92;
  design-system 0dc5b0a).
- `docs/donor-queue.md` lists each part brought in and each part left out, with why.

## 2026-09-27 — Limits on updates are checked by the database

- Ash 3.33.11 ignores `change filter(expr(...))` when one record's update runs
  atomically, so a second, out-of-date call still writes (reproduced against
  PostgreSQL; fixed on Ash main, not yet released). The `ash-data` skill now says a
  limit or once-only rule on an update is an atomic validation, with the example and
  the stale-record check that proves it.
- The `chain-events` watcher guide's cursor move uses such a validation
  (`CursorUnmoved`) in place of the filter; a stale pass gets `StaleRecord`.

## 2026-09-27 — Copy buttons work on every page

- The copy button now works on plain pages as well as live ones. One page-wide
  listener (`installCopyButtons()` in `assets/js/copy_buttons.ts`, called once from
  `app.ts`) replaces the `CopyText` hook; design-system `4239c53` drops the hook from
  `copy_button` and tells LiveView to keep `data-copy-state` through redraws.
- Checked in a browser: on /docs (no LiveView) a copy button copies and says
  "Copied", and when the clipboard is refused it selects its target and says
  "Selected" (a `text` button says "Couldn't copy"); on /showcase "Copied" and its
  screen-reader status stay through a full reconnect redraw that strips any other
  added attribute.

## 2026-09-27 — Counts that fail say so

- `ash-frontend`'s async-state guide notes that `Ash.count` and `Ash.exists` raise a
  database failure where `Ash.read` returns it (reproduced on Ash 3.33.11), and how a
  page keeps its own error state for them (from Patchbay's P11 report).

## 2026-09-27 — Wallet-button lines stay in place

- The example wallet component's review, "from" and wrong-wallet lines are always in
  the page and shown or hidden with `hidden`, so focus stays on a pressed button (from
  Regents' R02). Checked in a browser: with the old lines focus left the Record button
  when a wallet was picked; now it stays.

## 2026-09-27 — Reads finish instead of being cancelled

- `AshTemplateWeb.Read` no longer cancels a running read on `start` or `clear`. A task
  stopped mid-query drops its database connection (reproduced: the pool logs "client
  exited" and reconnects); the read's generation already drops its late answer (from
  Patchbay's P14 report). Checked in a browser: a slow read that finishes after a
  quicker one, or after Disconnect, does not replace what is shown.

## 2026-09-27 — Wallet buttons stay, and timed steps are rebuilt

- `onchain-buttons`: a button stays on the page after its step is sent, the last one
  included, so a repeat press still reaches the wallet; a step with a deadline or expiry
  is rebuilt by the server before the limit comes (on approval, on revert and on a timer),
  never at the press. From the review of Autolaunch's A02; the template's example already
  keeps its buttons and has no timed step.

## 2026-09-27 — No ignore line for Regent UI images

- `platform/.gitignore` no longer ignores `priv/static/images/regent-ui/`. The pinned
  design system (4239c53) stages only fonts and its vendor CSS; images stopped being
  packaged in design-system 7756eb9, so the line hid files nothing produces (from
  Regents' R14).

## 2026-09-27 — Sign-in pages allow all of Privy's published policy

- The sign-in page policy adds what Privy publishes and the template lacked: its wallet
  RPC (`https://*.rpc.privy.systems`), WalletConnect's `.com` relay and `blob:` images.
  The policy's notes say what a Privy app offering Telegram adds (from Regents' R14, where
  the missing Telegram script stopped Telegram sign-in on the live site for four minutes).
  Checked: every source the template allows is in the policy Regents runs live, where
  Privy's window loads with no refusals; this machine has no Privy app for a sign-in here.
- The "not open yet" page and its JSON answer carry the strict reading policy instead of
  Phoenix's default. Checked in a browser with the gate closed: 503, the strict policy, the
  page styled, no refusals.
- The route catalog drops `content_transition_kind`; nothing read it.

## 2026-09-27 — Drift report

- `make drift` (`scripts/drift.sh`) reads every site's main branch on GitHub and lists,
  for each file the sites take from the template, whether the site's copy is the same
  after renaming, differs (with the difference saved under `platform/_build/drift/`) or
  is missing from the template's path. `scripts/init.sh` removes it from a new product.

## 2026-09-27 — Local metrics on a free port; wallet guide brought to today

- Locally the metrics listener takes a port the system picks, so two sites' local servers
  run side by side; production keeps 9091, which `fly.toml` names (from Techtree's 2c).
  Checked: two listeners started together on loopback, on two different ports.
- `make drift` lists a shared file a site has no use for yet as "not used", with why
  (Techtree: the launch gate, `Read`, hook composition), instead of missing.
- `onchain-buttons` sites-today checked 2026-09-27: Keyfleet builds every step on the
  server and is the closest site to the skill; Regents', Autolaunch's and Patchbay's held
  branches are named; two gaps in `regent_chain` recorded (no zero address in a call, no
  reader for return or log data). `chain-events` notes Keyfleet's 2 s check of sent steps.

## 2026-09-27 — Standardization plan: Keyfleet's wallet buttons are on the standard

- The wallet-transactions entry said Keyfleet's key and fleet actions were built in the
  browser and sat on its backlog. Keyfleet's `main` (8f9629f) builds every step on the
  server, so the entry now names that and points the held Autolaunch, Regents and Patchbay
  work at `skills/onchain-buttons/references/sites-today.md`. Checked against Keyfleet's
  checkout: the browser encoders (`buy_key.ts`, `fleet_action.ts`, `chain_call.ts`) are
  gone, `Keyfleet.WalletSteps.Build` encodes each step, its `LinkedSigner` policy admits
  only a wallet the signed-in account links, and `KeyfleetWeb.OnchainSteps` reads the
  result at `latest` every 2 s without storing it.

## 2026-09-27 — Rising words clip by class; the local server reads PORT

- From Techtree's motion step (124cd0f): words and digits that rise into view sit in a
  `.split-clip` box (`platform/assets/css/components/motion.css`) through the kit's
  `CLIPPED_WORD` and `CLIPPED_CHAR` templates in `hooks/motion/shared.ts`, used by the
  headline in `motion.ts`, the number roll in `moments.ts` and the lab. `splitText`'s
  `wrap` wrote a `style` attribute into the markup, which a strict page policy refuses.
  Checked in headless Chromium on `/about` and `/animations`: the headline rises word by
  word and ends as plain text with no style left, digits roll inside their boxes, nothing
  moves with reduced motion, no console errors. The `animejs` skill says to use them.
- `config/dev.exs` takes its port from `PORT` (4000 when unset), with `check_origin`
  following it, so the template runs beside the sites' local servers, as Techtree's does.
- `make drift` lists `components/motion.css`, and Techtree now uses `hook_composition.ts`.

## 2026-09-28 — Metrics README matches the config; Keyfleet's closed Markdown answer stays its own

- `platform/README.md` said metrics listen locally on `127.0.0.1:9091`; since the free-port
  change they listen on loopback on a port the system picks. Found by Keyfleet (a3e40ec).
- Keyfleet's `launch_gate.ex` adds a Markdown closed answer for its `.md` routes. The
  template serves no Markdown routes, so that clause stays a Keyfleet difference; a site
  that serves Markdown behind the gate adds the same clause.

## 2026-09-28 — From Keyfleet's motion step: back and forward are keyboard changes

- `hooks/motion/shared.ts`: going back or forward in the browser counts as a key press,
  so a menu or dialog it reopens is simply there rather than moving. From Keyfleet
  (b11ffdf).
- The page policy's comment on style attributes names both uses: the ratio card, and an
  element moving under `JS.ignore_attributes(["style"])` (the motion lab's list uses it).
  70c71eb had named the ratio card alone.
- `docs/standardization-plan.md` lists the motion additions Keyfleet keeps as its own, to
  weigh for the kit when a second site needs one.

## 2026-09-28 — release.sh removes the throwaway database's volume

- The cleanup ran `docker rm --force` on the database container, which leaves its
  anonymous data volume (~48 MB) behind on every run; it now passes `--volumes`. Found by
  Techtree (2b164bc).

## 2026-09-28 — The signed-in shell lints like every other file

- `.credo.exs` no longer excludes `live/shell_live.ex` from three complexity checks; the
  shell passes them (Credo strict, no issues). Found by Keyfleet, whose split shell no
  longer needed them.

## 2026-09-28 — A new site scores high on agent readiness from its first deploy

- Every `/healthz` and `/api/v1` answer carries the IETF `RateLimit-Policy` and `RateLimit`
  headers for one budget per client address (120 requests a minute); past it the answer
  is 429 with `Retry-After`. The plug is `RegentAgentAccess.RateLimit` in elixir-utils
  0.2.0 (pinned at 28f6ebc), with Patchbay's header format and Regents' budget-returning
  limiter, which `RequestRateLimiter` now is too.
- JSON errors have one shape, Autolaunch's `{"error": {"code", "message", "hint"}}`, from
  the same elixir-utils release. `openapi.json` gives every error response that schema,
  the rate-limit headers and a 429, plus a `default` answer; the YAML contract declares the
  429 on the profile operations.
- `/docs` gains Errors, Rate limits, and Versioning and deprecation sections (a breaking change
  ships in place, is listed there the same day and moves `info.version` to a new major
  number, with no notice period, per the founder's API-changes decision of 2026-09-26). `llms.txt` and the OpenAPI `externalDocs`
  point to them.
- The sitemap gives each page a `lastmod` (the release time). New
  `/.well-known/security.txt` (RFC 9116, expiring a year after the release) and
  `/.well-known/api-catalog` (RFC 9727). `llms.txt`, `robots.txt`, `openapi.json` and
  both new files carry an ETag and a five-minute public cache, as Keyfleet's agent
  files do.
- The site type is a site setting beside the site name in `PublicDocuments`
  (`business`; a product site sets `app`).
- `make readiness` starts the local server on a free port with the error debugger off
  and checks all of the above; `make drift` runs it, and lists the script as a shared
  file. The WebMCP item of the work order waits on the founder, so nothing here checks
  browser tools.

## 2026-09-28 — Every page offers a browser's agent two read tools

- Founder "1 b": the template ships two read-only WebMCP tools that need no product,
  `about` and `docs`. Each returns the About page or the developer documentation as the
  same Markdown an agent gets when it asks for that page; neither needs a sign-in or
  changes anything. This replaces the earlier "no WebMCP example tool in v0.1.0".
- One `platform/priv/tool_manifest.json` describes both. `AshTemplate.Capabilities` reads it
  when the app compiles and serves it at `/capabilities`; `/docs` and `/llms.txt` gain a
  "Browser tools" section whose table comes from it, and `llms.txt` no longer says the site
  has no tool registry. The Markdown pages can now show tables.
- `assets/js/public_tools.ts` registers the manifest's site tools through
  `document.modelContext.registerTool` on `pageshow`, removes them on `pagehide`, and sets
  `data-webmcp-status` on the page (`connected`, `unsupported` or `error`). The registration
  is Techtree's (a226cd0), as is the manifest reader and the endpoint-wide
  `permissions-policy: tools=(self)` on every answer; the manifest's fields and the tool
  tables in the docs and `llms.txt` follow Autolaunch (3f4fbb0).
- `make readiness` also checks the header on every public page, that `/capabilities`
  parses with WebMCP-valid entries, that the page's script registers exactly the manifest's
  site tools, and that `/docs` and `/llms.txt` list exactly the manifest's tools.

## 2026-09-28 — The command check runs regents-cli's Python checker

- `make check-cli` runs `regents_cli.check_commands` with `uv` straight from GitHub at
  regents-cli `65722c6`, the founder's Python rewrite; no `gh`, `npm` or checkout. Every
  site copies this target.
- `cli/commands.json` points `$schema` at the format's new home,
  `src/regents_cli/schemas/commands.v1.json` (the old address answers 404; Patchbay
  moved first, 08ebd27).
- `cli/README.md` names the `regents-cli` package and drops the shared `regents profile`
  commands, which 1.0 no longer has.

## 2026-09-28 — Every API answer carries the rate-limit headers

- The live scan of the template (scratch deploy of 466c3c6, 100/100) marked rate-limit
  headers partial: an unknown `/api` address answered 404 without them. The budget now
  runs in the endpoint for `/healthz` and every `/api` path, answered or not, before
  anything else can reply; the router's `:rate_limit` pipeline is gone. `make readiness`
  checks an unknown `/api` address too.
- `/docs` shows example requests for creating the profile and changing its name.
- The platform README says how a first staging deploy starts from an empty database
  (`bin/bootstrap-staging` once) and that Fly's attached database URLs lose their query.


## 2026-09-28 — Motion kit: Keyfleet's four additions (Phase 1 item 53)

- The number roll handles decimals and units: 1.75 to 2 rolls up, and "12.5 USDC" to
  "13.0 USDC" rolls only the two digits that changed.
- `MotionCascade`: a card list on a live page settles in the first time it scrolls into
  view; the home page's proof cards use it.
- `MotionRefusal`: a refusal message on a live page shakes when it appears and when it
  changes; the verified-connections error notice uses it.
- `MotionPanels`: drawers, sheets and menus opened by LiveView commands move when they
  appear, when the reader was last using a mouse or a finger.
- Pages the server draws once keep their cascade and alert shake in `motion.ts`.
- Checked in a headless browser with and without reduced motion; nothing moves when
  reduced motion is on.

## 2026-09-28 — Public demo at template.regents.sh: showcase setting, wallet page, build skills

- One setting, `ASH_TEMPLATE_SHOWCASE`, replaces the compile-time local showcase switch
  and its loopback plug. `local` (development's default) is today's behaviour; `public`
  is the hosted demo; `off` is a new site's production, where the showcase, wallet,
  motion lab and skills addresses answer 404 and the home page does not link to them.
  Production must set `public` or `off`, and any other value stops the boot. The wallet
  lab at `/showcase/onchain` stays local only.
- `/showcase/wallet` runs the reference wallet buttons on a real account with Privy's
  active wallet, on Base Sepolia (`:wallet_chain`), and says a press needs a little
  Base Sepolia test ETH. Every press reaches the wallet.
- `AccessContext.linked_wallets/1` (Phase 1 item 22): the signed-in account's own
  wallets, lowercase and each once, or `nil` signed out. The wallet page and the
  `onchain-buttons` skill use it.
- Build skills (Phase 1 item 37): ten skills from `skills/`, read when the app compiles,
  at `/.well-known/agent-skills/index.json` in the Agent Skills Discovery v0.2.0 format
  (a zip per skill with its sha256), each file on its own beside it, the agent guide at
  `/skill.md` and a page for people at `/skills`. `regent-workflow`, `regent-notion` and
  `checkpoint` are never served.
- When public, the sitemap and `/llms.txt` list the showcase pages, the motion lab and
  the skills; the home page links to them unless the setting is `off`.
- The image builds from the repository root (only `platform/` and `skills/` enter it);
  deploy with `fly deploy . --config platform/fly.toml`. `make release` builds from
  `git archive` of both folders and checks the skills index.
- The showcase pages now use plain wording for the public demo: practice pieces are called
  practice, and no file paths, code names or internal terms appear outside the labelled
  code and the component list.

## 2026-09-28 — Phase 1 fixes: sign-in, wallet buttons, security and operations

Sign-in
- A sign-in lasts 30 days; after that the next visit starts signed out. The browser
  cookie carries the same limit.
- When sign-in fails, the page says so in plain words and suggests reloading.
- Refused sign-ins are counted by where and why they stopped, and logged without detail.
- Removed code that was never reached: an unused session lease and a wallet fallback
  at sign-in. The Telegram note is gone from the page security policy.

Wallet buttons
- With no wallet open in the wallet app, a press sends nothing and the note names the
  account's own wallets and asks the person to open one. It no longer opens Privy's
  connect window.
- A press made before the page's first review arrives still reaches the wallet: the
  server prepares it on the spot. Choice buttons report the chosen value.
- A press that cannot reach the server shows "This page lost its connection, so
  nothing was sent."
- The wallet skills state the founder's one exception: a button the chain makes
  certain to fail (for example "144/144 Keys sold") stays visible but disabled, with
  the reason beside it. A pending transaction is never a reason to disable.

Security
- Production pages always use HTTPS and send Strict-Transport-Security; Fly's health
  check still gets its answer.
- Stylesheets, icons and images carry the same safety headers as pages.
- The site accepts only the request bodies it uses, up to one megabyte; file uploads
  and form method overrides are off.
- The build image uses fixed Hex and rebar3 versions, and a stale mix.lock stops it.
- A new CI job runs the platform checks; every CI action is pinned to an exact commit.

Operations
- The running site's database connection holds five connections, names itself, and
  gives up on slow statements, lock waits and idle open transactions. The README
  explains the serving login and the release login.
- `scripts/deploy.sh <app>` deploys only a clean commit that is on origin/main.
- The metrics page carries the three health series the site watch reads: database
  waits, chain requests with no answer, and wallet presses that were not sent.
- The page switch takes only "on" or "off"; anything else stops the boot, and the gate
  never assumes open.
- Every release command starts only the database connection through one helper.
- New skill notes: how to add an operator action; page reads, counts that fail
  safely, notify after commit, insert once, keyset pages.
- `make drift` also compares the access, session, actor and repo files with each site.

## 2026-09-28 — Theme, chain reads and guides

Pages
- Until someone picks a theme, pages follow their device: dark, or light when the
  device asks for light. A theme chosen on the site always wins, and the homepage
  stays dark.
- The sign-in dialog shows the site's own logo.

Security
- Mint 1.11.0 is required on every site (three advisories).
- The server reads each chain through its own node, set by
  `ASH_TEMPLATE_CHAIN_NODE_URL` in production, never through the address handed to
  the visitor's wallet.

Operations
- Pins move to elixir-utils 590f6d6 and design-system 42a439b.
- Readiness fetches only fixed paths. The command check job sets up uv. Drift lists
  Techtree's sign-in files as not used.
- Skill notes: when a turn may end, looking before editing, time budgets for
  delegates, named design patterns to avoid, raw SQL naming the site's schema,
  the nested JSON error shape, and the protected production tables with the command
  guard that refuses deletes on them.

## 2026-09-28 — One error shape everywhere

- Sign-in refusals and the closed-site answer now use the same error shape as every
  other JSON error: a code, a message and a hint. The served YAML contract moves to
  2.0.0 and the docs list the change.
- Profile errors from the shared Regents identity code carry a message and hint;
  the regents pin moves to baeffb12.

## 2026-09-28 — Regents faec71a8

- Moved `regent_identity` to Regents `faec71a8`, which pins the same elixir-utils
  commit as the template (`590f6d6`). `regent_privy` no longer needs `override: true`.

## 2026-09-29 — Payments guide

- Added the `payments` skill: how a site takes USDC payments through the shared
  `regent_payments` library in Regents (one offer per paid action, the page, HTTP and MCP
  doors, the USDC Balance, fees handed on to REGENT staking). The site serves it with
  the other build skills. `onchain-buttons`, `ash-webmcp` and the README point to it.

## 2026-09-29 — Pay with USDC example

- `/showcase/payments` shows how a USDC payment looks to the payer: the USDC Balance, what
  is being paid for, the Pay button and the words for each outcome. The figures are samples
  and Pay is switched off (founder, 2026-09-29), since the shared payments library takes
  real USDC on Base only. Linked from the showcase, `/llms.txt`, `/skill.md` and the
  `payments` skill.
- The `payments` skill says the payment tables are on the production protected-table lock
  (founder, 2026-09-29).

## 2026-09-29 — Pins match Regents v106

- Pins move to elixir-utils 5508072 and regents c927cdd0, the pair Regents v106 runs.
  The libraries the template uses are unchanged between the pins; elixir-utils 5508072
  adds smart-wallet signatures to sign-in (`siwa`), which the template does not use.

## 2026-09-29 — About page layout

- `/about` follows one layout for every site: a one-line summary, what the site does,
  what makes it different (with named alternatives), who uses it, the team, how it works,
  a Key facts table, frequently asked questions and who operates the service. Each part
  is a prompt to fill in; Key facts keeps only rows with a true answer, and the token
  rows and risk sentence apply only to a site with a token.
- `/llms.txt` repeats the About page's Key facts, so AI tools read the same facts.

## 2026-09-29 — No GitHub Actions

- GitHub Actions is off on every Regent repository except regents-cli (founder,
  2026-09-29), so the template's `cli-ci.yml` and `platform-ci.yml` workflows are gone and
  a product made with `scripts/init.sh` starts without any. `make check`, `mix precommit`,
  the drift report and the readiness check run on your machine as before.

## 2026-09-29 — About page names no competitors

- The About page describes what makes the site different without naming competitors
  (founder, 2026-09-29), so the Competitors row of Key facts is gone. This replaces
  "with named alternatives" in the About page layout entry above.

## 2026-09-29 — Long values wrap in public page tables

- The last column of a table on a public page wraps a long value, such as the site's web
  address or a contract address in Key facts, so the table fits a phone screen instead of
  scrolling sideways. Other columns keep whole words. Found by the Autolaunch lane.

## 2026-09-29 — Smaller theme button beside larger header icons

- The light/dark button is a small prism box in the middle of its press target instead of
  a bordered cell the full height of the header, with the same space before the X icon as
  between the icons. Pointing at it shows the other theme's colours (founder, 2026-09-29).
- The X and GitHub icons in the headers are 1.5rem, up from 1.25rem; footer icons keep
  their size.
- Pin moves to design-system 322448c, which owns the button's size, border and hover. The
  header no longer sets the button's height, left border or hover colour.

## 2026-09-30 — Theme button corners slightly rounded

- Pin moves to design-system 970b5bc: the light/dark button's box has slightly rounded
  corners on every site (founder, 2026-09-30).

## 2026-09-30 — Discussion thread example and skill

- New example page `/showcase/discussion`: a question with its replies in one column, a
  picture beside each name, the answer that worked quoted under the question, reply
  filters, a Compact replies switch the browser remembers, and a heart on every post. It
  uses `Regent.Discussion`, the shared version of Patchbay's discussion page (founder
  1a, 2026-09-30). The posts are samples and likes are not kept.
- New `discussions` skill: how a site stores its own posts, likes (one per person per
  post) and views (one per reader per thread), shows who liked a post, and gives agents
  the same like and read actions.
- `app.ts` imports `discussion.mjs` from the design system.
- Pin moves to design-system 405b73f.

## 2026-09-30 — Discussion fixes from Patchbay

- Pin moves to design-system 6bc2640: headings quoted in a Solved answer read as bold
  body text, the current reply filter keeps an outline in high-contrast mode, a thread
  takes a site's own attributes, and `Regent.Discussion.posts` lists posts outside a
  thread, such as one person's replies across threads.

## 2026-10-01 — Shared MCP events library listed

- `security/required-fixes.json` lists `regent_mcp_events` (elixir-utils `mcp_events/`),
  the shared helpers for MCP events, before any site adopts it.
- The platform README's new MCP events section says what the library does, what a site
  writes itself (the event methods, an adapter, one worker) and where Patchbay's are. The
  library first appears in elixir-utils `194896a`, not yet on GitHub, so no site can pin
  it until that commit is pushed. The template does not use it.

## 2026-10-01 — Elixir stack skill

- New `elixir-stack` skill: the standard Elixir, Phoenix, Ecto, Oban and OTP tool for
  each job, the list of things never to hand-build (job queues, leases, retry timers,
  polling loops), a design check to run before building and before reviewing, and
  Regent's Oban recipes. Every agent loads it with `regent-workflow` and `ash-stack`
  before Elixir work (founder, 2026-10-01).
- `ash-stack` routes background, retried and scheduled work to it; `ash-backend` says
  that durable work justifies adding Oban to a site that lacks it.
- `regent-workflow` requires the three skills, runs the design check before building
  and at the start of every review, and asks every founder decision to restate what
  changes, what yes and hold mean, and the recommendation.
- The site serves `elixir-stack` with its other build skills.

## 2026-10-02 — MCP events delivered by Oban

- `regent_mcp_events` (elixir-utils `c1544e5`) no longer ships a delivery worker or
  adapter. A site with events delivers them with an AshOban trigger on its
  subscriptions table, as Patchbay now does; the platform README's MCP events
  section describes the pieces.
- The `elixir-stack` skill's Oban recipes now name AshOban 0.9, the `cron:` key
  AshOban needs, the schema setting for sites that choose it at runtime, and the
  trigger rules the Patchbay build turned up: `on_error` runs only for update or
  destroy actions, outside calls run with `transaction?(false)`, retries log only
  their final failure, and a job cannot queue a second run of itself.

## 2026-10-03 — Keyboard and screen reader pieces from Keyfleet

- The app shell opens with a "Skip to content" link, hidden until the keyboard
  reaches it, that jumps past the header and side menu to the page.
- Moving between Overview, Notes and Account inside the app puts focus on the new
  page's title, so a screen reader announces where the person has arrived.
- Editing or deleting a note that the database couldn't answer for now says to try
  again, instead of saying the note is gone.
- The ash-testing skill's test recipes say to wait for a page's reads before a
  browser spec leaves it when specs share one sandbox transaction.

## 2026-10-04 — Chat rooms

- Two fixed rooms, General and Help, at `/rooms/general` and `/rooms/help` inside
  the app. Anyone can read; a signed-in person posts (ten a minute at most), edits
  and deletes their own messages, and can mute someone, which hides that person's
  messages and their place in "Here now" in every room, for the muter only.
- Every post, edit and delete reaches each open page of the room at once, and
  "Here now" lists the signed-in people who have the room open.
- Editing, deleting, muting or unmuting that the database couldn't answer says to
  try again, instead of saying the message is gone.

## 2026-10-04 — Rooms read like a chat app

- Newest message at the bottom, where the room opens; the message box sits under
  the conversation. Enter sends, Shift+Enter starts a new line (on a touch screen
  Enter starts a new line and the Send button sends).
- Messages one person sends within five minutes sit under one name and picture;
  each person has a coloured picture with their initials.
- Edit, Delete and Mute moved into a small "…" menu on each message, which closes
  on Escape or a press anywhere else. Choosing Edit puts the cursor at the end of
  the message in the box.
- Messages over six lines or 280 characters show the opening and a "Show more"
  button that opens the rest in place.
- Saving a message or an edit keeps at most one empty line between lines.
- Added `docs/app-shell-structure-plan.md`, the plan for the app's panel layout.

## 2026-10-04 — Chat with an assistant

- A Chat page at `/chat` inside the app: a signed-in person talks with an
  assistant, keeps a list of their own chats beside the one open, and the first
  message starts a new chat that names itself from that message.
- The assistant is a free stand-in that needs no account or key: it quotes back
  what you wrote, a few words at a time, the way a real assistant's reply
  arrives. Every page with the chat open sees the reply grow, with "The
  assistant is writing…" until it is done.
- The same chat in the look Ash AI's chat generator gives it, at
  `/chat/original`, linked from the Chat page.
- Built with Ash AI's chat generator; switching to a real assistant is a
  one-line change in each of the two places the stand-in is named.

## 2026-10-04 — Rooms to read from the command line

- Anyone can read the chat rooms without signing in: `GET /api/v1/rooms` lists them and
  `GET /api/v1/rooms/{room}/messages` reads one room's messages, newest first, up to 50 a
  page, with a cursor for the next page. The developer documentation, the agent guide and
  both API descriptions list them.
- `GET /api/v1/health` gives the health check's answer as JSON for the command line, which
  could not read the plain-text `/healthz`. `/healthz` is unchanged for the host.
- `cli/` is the worked example of a site's commands: `COMMANDS.md` describes `health`,
  `rooms list` and `rooms messages <room>` before `commands.json` lists them, and
  `cli/README.md` gives the steps for changing a command, docs first.
- The source copy of the YAML API description had fallen behind the served copy (it lacked
  the notes routes); both now match, and `mix precommit` checks that they stay matched.

## 2026-10-04 — Browser tools that act for the signed-in person

- Five new browser tools act as whoever is signed in on the page: `notes_list`,
  `notes_get` and `notes_create` for that person's notes, `room_read` for any room
  (leaving out people the reader muted) and `room_post` to post in one. They call the
  site's `/tools` routes on the page's own session, with the page's form token on every
  write, so a tool can never do more than the person could on the page.
- A write whose answer is lost reports that its outcome is unknown, with how to check
  before trying again; it never reports that it was cancelled.
- The notes API and the tools share one description of a note.

## 2026-10-04 — Agents post in rooms with their own wallet

- An agent signed in with its wallet (`regents auth login --site ash-template`) posts to a
  room with `regents ash-template rooms post <room>`, piping `{"body": "…"}`. The site
  checks each signed request with the shared sign-in service at
  `ASH_TEMPLATE_SIWA_BROKER_URL` (siwa.regents.sh when unset), under the audience
  `ash-template`.
- The agent posts as itself: a new `agents` table holds each wallet that has posted, and
  its messages show its short wallet address with an Agent tag. People may mute an agent
  like anyone else; the posting limit counts per agent; an agent cannot edit or delete.
- Every room message now says who wrote it (`author_kind`: `person` or `agent`) in the API.
  Both API descriptions describe `postRoomMessage` (1.3.0 and 2.3.0), and `cli/` gains its
  first signed command, documented in `cli/COMMANDS.md` first.
- Needs the sign-in service to list `ash-template=https://template.regents.sh` among its
  wallet audiences before live posts are accepted.

## 2026-10-04 — The app frame: rail, sidebars, tabs, side bar, search and activity

- Every signed-in page sits in one frame (`docs/app-shell-structure-plan.md`, decisions
  1–6): a top bar (logo, ⌘K / Ctrl+K search, help, what's new, assistant, bell, side bar
  toggle, person menu), a rail of five sections (Home, Notes, Rooms, Chat, Settings), each
  section's own sidebar list (hideable, remembered), fixed tabs per section, the page, a
  right side bar and a bottom bar (status dot, background jobs running, links, version).
- The right side bar is closed until opened and remembers its state in the cookie
  `ash_template_aside`; the sidebar uses `ash_template_sidebar`. `Plugs.Panels` reads both
  for the first paint, and LiveView never patches them. A light on the side bar's icon
  pulses while the bar holds something not yet seen in this browser.
- The side bar holds a promotional card, a Get started checklist worked out from the
  person's own data and ticked live, the page's own part (rooms' "Here now" and muted
  people), the assistant box (a conversation on the chat stand-in, "Open in Chat") and
  help links.
- New pages: Activity (`/app/activity`), Profile, Wallets and Connections as Settings tabs
  (`/account`, `/account/wallets`, `/account/connections`) and What's new (`/changelog`).
- Notifications: a new `Activity` domain with a `notifications` table (migration
  `20261004235329`). Posting `@name` in a room notifies everyone who has posted under that
  name there, in the post's own transaction, except the author and anyone who muted them.
  Open pages hear it over PubSub; the bell counts unread ones and Activity marks them read.
- Search reads pages and actions from the route catalog and the person's own notes and
  room messages through new `:search` read actions (2–100 characters, five each).
- The background-jobs count comes from Oban's telemetry events (`AshTemplate.JobsRunning`);
  the version shows the deployed image's commit.
- Notes and chat lists moved into the sidebar; rooms' tab row and side column are gone.

## 2026-10-04 — Note labels

- Each saved note is given a label (idea, task, question, reference or other),
  chosen by Jev in the background after the save. The notes page shows "Choosing a
  label…", then the label, live on every open page, and the writer can say once
  whether it fits. Editing a note asks again. The whole site asks at most 500
  questions a day; past that, notes save without a label.
- Each question is stored with the model, tokens and cost, retried up to three
  times when the request does not get through, and counted on the metrics listener.
- The notes API and the notes browser tools return each note's `label`;
  `/openapi.json` moves to 1.4.0 and the YAML contract to 2.4.0.
- Needs the `regent_jev` package from elixir-utils (`feat/jev`, `f9bc17c`) and
  `OPENROUTER_API_KEY`; without the key, notes save without a label.

## 2026-10-05 — Regents apps menu

- A nine-dot button in the app header, labelled "Regents apps", opens a "Regents Labs
  apps" panel linking Patchbay, Autolaunch, Keyfleet, Techtree, Protocol
  (regents.sh/stake) and Account (regents.sh/account) in a new tab. Each app shows the
  13-block crown in its own pair of the four brand colours.
- The panel is a native `popover`: the browser closes it on Escape or a press outside,
  and a LiveView patch leaves it open.
- On phones the header's icon presses narrow to 2.25rem so every tool fits on one row
  down to 360px wide.

## 2026-10-05 — Regents apps button size

- The nine dots fill a 1.5rem box like the X and GitHub marks beside them, and the
  button centres itself in the top bar (it sat at the top before).

## 2026-10-05 — ENS names and pictures

- A signed-in person whose wallet has an ENS name is shown by it, with its picture,
  in the header, the rail and the account page. A display name still comes first;
  a wallet with no name keeps its short address and generated picture.
- Each sign-in upserts the account's row in `account_ens_identities` and queues one
  AshOban job (`:look_up`, queue `outside_calls`, 3 attempts) in the same
  transaction. The job reads Ethereum mainnet outside any transaction through
  `AgentEns.PrimaryName` (elixir-utils `ens`), which keeps a name only when it
  resolves back to the same wallet and a picture only when the ENS avatar service
  answers with one. Open pages hear the result and redraw the header.
- The row records the wallet it was read for, so an account whose wallet changed is
  never shown the old wallet's name. A lookup that keeps failing leaves the last
  name standing.
- Needs `ETHEREUM_READ_RPC_URL` (https); without it, sign-in asks nothing.
  `img-src` allows `https://metadata.ens.domains`. Account pictures scale smoothly
  instead of as pixels, so photos are not jagged.

## 2026-10-05 — Search box redesign

- The search dialog is now a command palette: a full-width field with the
  search mark and an Esc key, results in groups with counts, a kind mark per
  result (page, action, note, room message), the first match marked in each
  label and excerpt, and a footer naming the keys. Phones get a Close word and
  no key hints.
- Search opens with every page and action as suggestions instead of an empty
  list (`ShellLive.unsearched/0`, also used by the showcase frame preview).
- Focus stays in the field (combobox with `aria-activedescendant`); the arrow
  keys move the highlight, Enter opens it, Escape closes the box, and the
  pointer moves the highlight too. Enter pressed before the results for the
  typed text arrive searches instead of opening a stale result.
- Note and room-message excerpts start a little before the first match.
- The field's focus shows as the accent line under it rather than a frame.

## 2026-10-05 — Your funds example

- `/showcase/funds` shows how a person's money looks on every Regent site, from
  the wallet funds plan (`docs/wallet-funds-plan.md`): USDC ready to use on
  Base, funds on other networks with an estimate that is never spendable as one
  amount, USDC committed to Patchbay Offers bids with each bid's rule, a card
  purchase on its way, a quoted move to Base for a bid that is short, adding
  funds by card (Stripe through Privy, in the US except New York and Hawaii),
  sending, cashing out to a bank with a failure that is checked, never resent,
  and the wallet choice. Sample figures; every money button is switched off.
- The payment example now says "Regents does not keep a balance for you" and
  that USDC can be bought with a card.
- Amounts stay in USDC; the "Credits" label is not used (founder, 2026-10-05).

## 2026-10-06 — ash_postgres held at 2.13.0

- `platform/mix.exs` pins `{:ash_postgres, "== 2.13.0"}`. From 2.13.1 (through
  at least 2.14.2) upserts name the schema only from the resource's own
  setting and skip the Repo's default prefix, which is how every Regent site
  picks its schema in the shared production database.
- A `hex` entry in `security/required-fixes.json` now carries `requirement`, an
  Elixir version requirement, instead of `minimum`: existing entries read
  `>= x.y.z`, and the new `2026-10-06-ash-postgres-upsert-schema` entry reads
  `== 2.13.0`. `check_required_fixes.exs` reports a locked version outside the
  requirement. Sites fetch the script and the list from the same commit.

## 2026-10-06 — Pins follow Regents v128

- `@regents_ref` is Regents `004307e65ffcf9cc9b3034d7cc2b015dcd45011b` (live
  as regents.sh v128).
- Every elixir-utils library, siwa and the Jev client included, is pinned to
  one commit, `467cba652f975f8ddbc169dac499d696bcb24248`; the separate siwa and
  Jev pins are gone.
- Ash is `~> 3.34 and >= 3.34.3` (locked 3.34.4), so `mix hex.audit` and the
  required-fixes check are both clean.

## 2026-10-06 — Package rules for coding agents

- `usage_rules` 1.2.8 is a development dependency. `mix usage_rules.sync` keeps
  a marked block at the end of `platform/AGENTS.md`: how to read the locked
  versions' docs (`mix usage_rules.docs`, `mix usage_rules.search_docs`), plus
  links to the Ash, Ash extension, Phoenix, LiveView, ReqLLM, Elixir and OTP
  rule files in `deps/`. The config lives under `usage_rules:` in
  `platform/mix.exs`.
- `mix precommit` runs `usage_rules.sync --check`, so a dependency change that
  adds or drops a rule file fails until the block is synced.
- The required-fixes registry asks for `usage_rules` 1.2.8 or later
  (EEF-CVE-2026-82710).
- `ash-stack`'s docs guide now treats usage_rules as standard. Inside a project,
  search without `-p`: on 1.2.8, `-p ash` searches the newest Hex release and
  `-p ash@<version>` finds nothing.

## 2026-10-06 — Ash review fixes

- The notes, rooms and showcase forms are built from their domain's code
  interface (`form_to_*` from the `AshPhoenix` domain extension) instead of
  naming the resource and action in the LiveView.
- `AshTemplateWeb.FormErrors.messages/1` replaces three identical copies of the
  field-error helper in the chat, rooms and notes pages.
- The showcase sample form shows the plain message under each field instead of
  the full internal error text, and marks the field invalid for screen readers.
- The session lookup sets who is acting when the query is built, not when it
  runs. A comment records why that module keeps `Repo.transaction`: an
  exhausted session lineage is revoked and must stay revoked while the call
  still answers with an error, which `Ash.transact` would roll back.

## 2026-10-06 — Regent Credits

- Adds `regent_credits` from elixir-utils at `f3cfb29`: one prepaid Credits
  balance per Privy account, shared by every Regent site (1 Credit = $1).
  It is listed in `security/required-fixes.json`.
- The site's Oban checks each purchase: USDC on Base (approve, then a deposit
  into REGENT staking), counted at the first block, and USDC on Ethereum (a
  transfer to the Treasury Safe), counted after 12 blocks.
- Parts any site can show: the Buy Credits panel and the balance in the
  header, the account-page notice pointing to regents.sh/account, agent
  spending limits (shown on regents.sh only), the admin page (gifts, purchases,
  refunds) and the refund rules Sean approved.
- `/showcase/credits` (local only) tries every part against local copies of
  Base and Ethereum; the stand-in wallet now serves more than one network.
- Credits balances update on open pages at once: a purchase, a gift, a hold or
  a spend on any Regent site reaches the header and the Buy Credits panel
  without a reload, and a gift to a wallet a signed-in account holds lands on
  the account straight away. Regent Credits pinned to elixir-utils bf4aed7.

## 2026-10-07 — Buy Credits layout

- The Buy Credits close button sits flush in the dialog's top right corner and
  stays there while the dialog scrolls. Its styles moved out of the product
  layer, so the shared button's padding no longer shrinks the icon.
- Regents Credits and Active Bids (was In Bids) show as one two-by-two table,
  labels and figures at one size.
- Approve and Buy take the place of the tick boxes, on the left of each step.

## 2026-10-07 — Wallet presses reach the signed-in wallet

- A signed-in account whose wallet Privy holds but has not marked active now
  sends from that wallet: the bridge selects the one connected wallet the
  account is linked to. Two such wallets stay a choice for the customer.
- A press with no wallet opens Privy's connect window. Privy's active-wallet
  dialog is gone from the bridge: no page rendered it, so those presses did
  nothing.

## 2026-10-07 — The Credits panel keeps its height on every chain

- Picking Ethereum no longer shortens the panel: the Approve row and the Switch
  Chain button keep their space, unseen, when the chain does not use them.
- The UI review checklist now says choosing an option never changes a panel's
  height (design-system STYLE.md).

## 2026-10-07 — Human-backed agents (World ID)

- Each signed agent request keeps the sign-in service's `agentBook` answer on the agent:
  the anonymous World ID number of the person who stands behind its wallet in World's
  AgentBook, and how many agents they back (`world_id_human_id`, `world_id_agent_count`).
  The answer is there only after the wallet accepts that person with
  `regents auth accept-world-id`. A request whose answer is empty clears both.
- In a room, such an agent's name shows a Human-backed tag, with a tip saying a person
  verified with World ID stands behind it and how many agents they back. The number
  itself is never shown.
- Room messages in the API say so too (`author_human_backed`): the public description
  moves to 1.5.0 and the full contract to 2.5.0. The docs, the agent guide and
  `cli/COMMANDS.md` describe it.
- Agents sign in with the sign-in server's own agent client
  (https://siwa.regents.sh/skill.md): the refusal hint, the docs, the agent guide, both API
  descriptions and the command notes point there instead of `regents auth login`, which
  does not carry this site. The docs and agent guide post with the client's own
  `request POST`, `cli/` says its commands are the pattern sites copy, and `rooms post` no
  longer names the page's `room_post` tool, which posts as the signed-in person.

## 2026-10-07 — An agent's World ID person stays for good

- The first person an agent accepts with `regents auth accept-world-id` stays linked to its
  wallet for good, so its Human-backed tag never goes away. A later answer naming nobody,
  or someone else, changes nothing; one naming the same person updates how many agents
  they back. This replaces "a request whose answer is empty clears both" above. Only the
  agent's signed request records it (`Agents.record_backing`), and the World ID number is
  checked there. The docs and the public API description say so.

## 2026-10-07 — Credits help is a link

- When the Buy Credits panel can't match a sent payment to a purchase, it says so and
  links to Credits help (https://patchbay.help/credits-help) to post the transaction.
  The refund rules link to it wherever they name it. support@regents.sh now exists.

## 2026-10-07 — One person cannot use up the day's note labels

- Each person's saves may ask Jev for at most `person_daily_questions` labels a
  day (50), inside the site's `daily_questions` (500). A save past either limit
  still saves, with no label.

## 2026-10-07 — Rooms pages no longer show account numbers

- Each message's author tag on a room page is now random for that page, instead
  of the writer's account or agent number. It still groups one person's
  messages, and matches nothing on any other page.

## 2026-10-07 — Names come from the shared Regent profile

- A person's name is the one set in their shared Regent profile through
  `/profile`, so it shows on this site as soon as it is saved, the same as on
  every Regent site signing in with this Privy app. The old name column in the
  shared accounts table is no longer read.
- Local setup now creates the shared profile table.

## 2026-10-07 — Pair an agent with your account

- The Account page has an Agents panel: Pair an agent makes a one-time code that
  works for ten minutes, the panel lists every agent paired with the account on
  any Regent site, and Unpair ends a pairing at once. The template issues its own
  codes through the agent pairing every Regent site shares (`regent_agents`), at
  `POST /api/agents/v1/pair` and `GET /api/agents/v1/me`.
- An agent paired with a person, and backed by World ID, acts as them: its signed
  requests read and change their notes, and post, change and delete their room
  messages (`PATCH` and `DELETE /api/v1/rooms/{room}/messages/{id}`). It never
  uses their wallet. Every change is marked as the agent's: a room message shows
  Via agent (`via_agent`), and a note says which agent saved it last
  (`changed_by_agent`). Anyone who muted the agent no longer sees what it writes
  for its person.
- An agent that is not paired, or not backed yet, posts as itself as before; the
  notes API and message changes refuse it with 403 naming what it is missing:
  `agent_not_paired`, `agent_not_backed` or `person_not_here`.
- API 1.6.0, contract 2.6.0.

## 2026-10-07 — Keyfleet is spelled Keyfleet

- The apps menu, documents, skills and code comments write Keyfleet, never
  KeyFleet, as its brand spells it (design-system `STYLE.md`, Product names).
- The rename example in `README.md` and `scripts/init.sh` is now a made-up
  two-word product, `night_owl` / `NightOwl` / "Night Owl", so it still shows how
  each spelling of a two-word name is written.

## 2026-10-08 — Sign-in works again

- Signing in raised an error from 5 October: after sign-in saves the account it
  loads the name and picture again, and the account had no primary read to load
  them through. The account now has one, open only to the site itself.

## 2026-10-08 — Components act on the account as it is now

- A component's session check now hands it the account as it reads at that
  moment, and each component rebuilds the wallets and actor it acts with from
  it (`Session.check_component_events/2`), so a wallet taken off the account in
  another tab no longer counts on an open page until it reloads.
- The Credits panel, the wallet buttons, the agents panel, notes, chat and rooms
  do this; the Credits admin and agent-spending parts now take `account` and
  build their actor from it, as regents.sh hands them.
- The Credits and wallet labs act for stand-in accounts, so they pass no session
  lease.

## 2026-10-08 — One sign-in test

- `mix test` signs a person in, then back in with a wallet added, on the local
  `ash_template_test` database, and fails if sign-in raises again. It is the
  template's only automated test.
- `mix ash_template.setup_local_auth` now prepares the test database as well as
  the development one, starting only the database connection, and `mix test`
  runs it first.

## 2026-10-08 — Open account reads in light mode

- The "Open account" button on the signed-in home page showed no words in light
  mode: the app frame gave every link the colour of the text around it, which
  beat the button's own. Links drawn as buttons now keep the button's colour.

## 2026-10-08 — Agents sign with x-siwa-signature

- A signed agent request now carries its signature in `x-siwa-signature` and
  `x-siwa-signature-input`, the names the shared sign-in service checks
  (OpenAPI 1.7.0). The shared libraries move to elixir-utils 1f8670a, which
  changes only those header names.

## 2026-10-08 — Signed headers come from the shared library

- The template no longer names any signed agent header or reads a signed body
  itself. The shared sign-in plug forwards only the signed headers, refuses one
  sent twice, refuses a query string, and refuses a body it did not capture
  whole (`Siwa.AgentAuthPlug.read_body/3`). It also tells an agent's request
  from a person's (`Siwa.AgentAuthPlug.signed_request?/1`). The template keeps
  its own wording for each refusal and one rule of its own: a signed body is JSON.
- The shared libraries move to elixir-utils fe3aa1d, whose signing contract
  (id 53180b09…6060) is the one every SIWA client and verifier follows. It also
  brings Credits' notice that a purchase was credited; the template answers it
  with nothing to add (`AshTemplate.Credits.Credited`).
- `@regents_ref` moves to Regents 81d6200e. An agent's check-in
  (`GET /api/agents/v1/me`) now checks the signature before anything else, so a
  request with a query string is refused (`unsupported_query`) rather than told
  it is not paired. Pairing and check-in answer the shared plug's refusals with
  the same codes as the rest of the site. A person may also hold several live
  pairing codes at once.

## 2026-10-08 — A Credits test

- `mix test` now also credits a Credits purchase through the site's
  `on_credited` module. Without that setting a site never credits a purchase,
  and nothing shows it until a person pays. The template now has two tests.

## 2026-10-08 — Pairing names the right audience and setting

- The OpenAPI description of `POST /api/agents/v1/pair` told agents to sign for
  the audience `regents`. This site checks pairing signatures for
  `ash-template`, so it now says that.
- The README named a setting that does not exist (`:agent_sign_in`) as the place
  the sign-in service's address lives; it is `config :regent_agents, siwa:`.

## 2026-10-08 — regent_points joins the required-fixes registry

- `regent_points` (elixir-utils, sparse `points`) is listed under `managed` in
  `security/required-fixes.json`, so every site that uses Regent Points can pass
  `make check-required-fixes`.

## 2026-10-08 — The sign-in library turns away an answer that is not a verdict

- The shared libraries move to elixir-utils f8a9385. When the sign-in service
  answers a signed request with something other than a refusal or a verdict (a
  200 without one, a redirect or a 1xx), the shared plug now treats it as a failed
  request, so the site answers 503 `siwa_request_failed` instead of repeating the
  service's status. Every site gets this by moving its pin; the template keeps no
  rule of its own for it. The signing contract is unchanged (id 53180b09…6060).
  The move also brings `regent_chain`'s signing with a key the app holds, which
  the template does not use.
- `@regents_ref` moves to Regents ba23ceee, whose `regent_agents` and
  `regent_identity` take the same elixir-utils commit. Agent pairing and
  check-in (`RegentAgents.HTTP`) now answer the library's failed-request refusal
  with `verification_unavailable`, as they did for an unreachable service;
  `regent_identity` is unchanged.

## 2026-10-09 — Regent Points on the Account page, earning off

- The template hosts Regent Points (elixir-utils 8cbd69c, sparse `points`) as the
  reference consumer: configuration with no start time and no approved rules, the
  verified account callbacks (`AshTemplate.Points.Accounts`), the wallet refresh after
  linking, and the `points` and `points_chain` queues. Regents runs the migrations and
  the NFT transfer watcher; the template only reads and awards.
- Credits purchases are Points' first source. `AshTemplate.Credits.Credited` records
  `credits.purchase_settled` inside the credit's transaction, and
  `AshTemplate.Points.CreditsPurchase` checks the committed purchase. Both name the
  source `regents`, because Credits is one Regents ledger on every site.
- `/account/points` shows the person's points, NFT bonus and recent awards, and lists
  only the rules the site has a source for (`RegentPoints.Rules.tracked/0`): today
  Credits bought and the NFT bonus tiers. The `@elixir_utils_ref` move to 8cbd69c
  brings `Rules.tracked/0` and `Rules.daily_apps/1`; nothing else changes for other
  packages.

## 2026-10-09 — Credits are bought on Base only

- The Buy Credits panel buys on Base alone: no chain picker and no Switch Chain
  button. The wallet line shows the paying wallet's USDC on Base, and Buy waits
  on "Not enough USDC on Base" or "Approve first", read from the chain.
- The Credits lab at `/showcase/credits` runs against one local copy of Base
  (`ASH_TEMPLATE_BASE_NODE_URL`). Its stand-in account now carries an id, so
  picking a lab wallet reads its funds instead of stopping the page.
- The wallet hook's Switch Chain handling is gone. A root marked
  `data-refresh-funds` asks for `refresh_funds` when the wallet changes, when the
  page comes back into view and after each press. Each send names its chain
  (`chainId`), so a wallet that checks it refuses one that moved off Base.

## 2026-10-09 — Points NFT bonus at the end of each 30-day period

- Sean, HQ thread, 2026-10-09 04:56Z, item 6: the NFT bonus is no longer saved
  with each award. `/account/points` shows the tier the account's linked wallets
  hold now, read from Base once per page open ("3 NFTs now · +45% at the end of
  this period"), and lists each period's bonus once Regents tallies it.
  Awards show points only. Tiers are 1–2, 3–6 and 7+, adding 20%, 45% and 75%.
- Sean, Points thread, 2026-10-09 ~05:30Z: "1 a 2 at the end of a period, which
  lasts for 30 days. 3 a". The bonus is tallied at the end of each 30-day period
  counted from the program start, not each calendar month; the percentages stay.
- Removed the sign-in holdings refresh (`AshTemplate.Points.TrackWallets`), the
  `points_wallet_holders` account read, wallets in the Credits purchase facts and
  `nft_tracking_enabled`. Regents alone runs the tally; the template adds no cron.

## 2026-10-09 — Points for an agent's first note

- `template.first_agent_note` (10 points, once per person, "First note written by
  your agent") now has a source: when a paired agent acting as its person creates
  a note, the create action asks Regent Points, inside its transaction, to consider
  it (`source_app` `template`, `source_kind` `note`, the note's id). Points'
  check (`AshTemplate.Points.AgentNote`) counts it only while the agent that saved
  it is still paired with the note's writer, and marks the award as that agent's.
  Nothing earns until the rule is approved and the program starts.

## 2026-10-09 — Credits deposits read from Base

- `@elixir_utils_ref` moves to 58acbc4, which reads USDC sent straight to the
  Treasury on Base and keeps each purchase's USDC to the millionth. The site's
  chain client answers the reader's log requests (`logs/2`, `eth_getLogs`), and
  the Points Credits source counts micro-USDC from the exact amount.
- The Credits admin shows each amount as paid ("4.123456 USDC"). A deposit from a
  wallet no account has signed in with yet reads "credited, waiting for an
  account", names no account and offers no Refund until someone signs in with it.
- Locally, `RegentCredits.Migrator.up/1` adds the deposit tables; in production
  Regents runs them.

## 2026-10-09 — Wallet panels keep the account's wallet and ask to switch

- While the wallet app has open a wallet the account does not link, or none, the
  Credits panel and the wallet example keep showing the account's own wallet and
  its figures (`OnchainSteps.shown_wallet/3`, `AccessContext.own_wallet/1`), as
  the onchain-buttons rule says. The note now asks the person to switch: "Your
  wallet is on 0x3c44..93bc, which isn't linked to this account. Switch to
  0xf39f..2266 or 0x7099..79c8." A press from that wallet still sends nothing.
- The Points page's NFT check on Base counts against the same per-account
  `wallet_read` allowance as the Buy panel's reads.
- The wallet example's balance reads count against the visitor's address
  allowance, signed in or out, and run when the wallet changes or a step lands
  rather than on every check. Past the allowance the figure shown stays; one not
  read yet, there and in the Buy panel, reads "unavailable" instead of waiting.
- A confirmed approval fills in the Buy panel's allowance only when the wallet
  shown is the one that approved.
- The wallet line says "Paying from" or "Sending from" only for the wallet that
  can send; the account's wallet shown beside a switch note reads "Wallet".

## 2026-10-09 — A signed-in page re-checks the sign-in before every push

- A page held open past the 30-day sign-in no longer reads or shows fresh
  private figures when a notification (a points award, a Credits change, an
  agent update) or a background read arrives. The session re-reads the sign-in
  before each one; when it has lapsed, what arrived is dropped and the page
  says the sign-in ended. While current, the page continues with the account
  as it reads now.
- Components check the same before each background result as well as each
  event (`Session.check_component_lease/2`, renamed from
  `check_component_events/2`).
- The running jobs count in the bottom bar is the one message that skips the
  check: it says nothing about any account and reaches every open page on each
  job start and stop.

## 2026-10-12 — Review fixes before the template release

- Buy is held back only by a figure read at the latest block for the wallet
  shown. A new read, a read past the allowance or a failed read leaves the shown
  figures on screen but lets Buy be pressed until a new read lands. Opening Buy
  Credits reads the funds again.
- The bottom bar no longer shows the background-jobs count or the version.
  `AshTemplate.JobsRunning`, its broadcast and the session's pass-through for it
  are gone, so every message a signed-in page receives is re-checked.
- `/developers` no longer redirects to `/docs`. Note jobs no longer carry an
  authority version; the pairing check stays. Only signed tools are passed to the
  signed-request client.
- The route handoff names the account tab "Account".
- The header's Credits figure and the Buy panel's figures show only a balance
  just read. While it is read again, or when a read fails after an earlier one
  worked, they show a dash; the button and the panel stay.
- elixir-utils `1f6ce01` (the ENS avatar check no longer follows redirects) and
  design-system `57d2f98` (Credits summary slot, the account heading once).
- The account page's Agents section is the one on regents.sh, and the template
  owns it now. A person chooses their agent from thirteen with logos, copies a
  message holding the pairing code and pastes it to the agent; "Make a new code"
  makes another. Each agent has "See what it has done": when it paired, its last
  contact, its address, whether a verified person stands behind it, its registry
  listing and every request it signed on a Regent site, read from the sign-in
  service with this site's `SIWA_ACTIVITY_READ_TOKEN`, then Unpair. The agent
  guides and refusal hints describe the pasted message.

## 2026-10-12 — Errors reach Sentry

- Crashed processes and failed requests now go to Sentry through its logger
  handler, which the application attaches at start (`config :ash_template,
  :logger`). Nothing is sent until `SENTRY_DSN` is set. Before, only the Privy
  sign-in failure message reached Sentry (Sean, 42 a: every site reports errors
  to Sentry).

## 2026-10-12 — Arrivals play on sight; Points shows ways to earn

- On /animations, the Arriving headline and cards play once, the first time
  they scroll into view, instead of when the page opens; one already in view
  when the page opens is simply there, and Replay still plays it. Lists the
  server draws once (`data-cascade`) settle in the same way. `MotionCascade`,
  the lab entrances and `motion.ts` share `onFirstSight` in
  `hooks/motion/reveals.ts` (Sean, 45 a).
- Until earning opens, the Points page names the ways to earn with no points,
  limits or bonus tiers (Sean, 46 a).

## 2026-10-12 — Sentry events leave without arguments or process state

- `AshTemplate.SentryScrub`, Sentry's `before_send`, clears every stack frame's
  arguments (exceptions and threads) and drops a crashed process's state, last
  message and sender before an event is sent, so a crash in a signing call or a
  page cannot carry a key or the page's assigns. Each site takes it before its
  `SENTRY_DSN` is set (security chief request).

## 2026-10-12 — Errors are kept on the site; Sentry removed

- Failed requests, pages and jobs are saved in the site's own schema by
  ErrorTracker 0.9 (`error_tracker_*` tables in `ash_template_app`) and shown at
  `/admin/errors` to Credits admins only (REGENT_CREDITS_ADMINS); anyone else
  gets the ordinary not-found page. The page runs under its own content
  security policy with a per-request nonce (Sean, 51 and 80 a).
- `AshTemplate.ErrorFilter` keeps only where an error happened: the request's
  host, path and method, the page, component and event names, and the job's
  id, worker, queue, attempt and priority. Headers, addresses, query strings,
  parameters and job arguments are never saved. Stack frames carry no
  arguments. ErrorTracker's pruner clears resolved errors after a week.
- Sentry is gone: the dependency, its logger handler, `AshTemplate.SentryScrub`,
  the Privy sign-in failure capture and the `SENTRY_*` settings. The sign-in
  failure log line and telemetry stay.

## 2026-10-12 — Only server faults are saved

- `AshTemplate.ErrorIgnorer` leaves out every exception the site answers below
  500, such as not found or a bad request, so visiting wrong addresses cannot
  fill the error table. Ash's Invalid and Forbidden errors count as the
  visitor's; Unknown and Framework errors, other server faults, exits and throws
  are saved (security chief request).

## 2026-10-12 — Account page: Credits beside Profile

- Profile and Credits share a row and the agents take the row below, so no
  card stands alone. Sign out lives in the side panel only, so the account
  page no longer has a Session card. The Points page calls its card "Balance"
  under the page's own Points title, and the pairing box asks "Choose the agent
  to pair". Pins design-system `a97eb2b` (Sean, UI-POLISH-1 b).

## 2026-10-12 — Saved errors cleared by age

- `AshTemplate.ErrorPruner`, an Oban cron job at 04:17 UTC, clears every
  occurrence older than a week and every error not seen for a week, whatever
  its status. ErrorTracker's own pruner, now removed, only cleared resolved
  errors, so a fault that kept happening would have grown the tables without
  end (security chief request).
- The motion page ignores a dismiss for a note that is not on screen; a
  non-number id used to crash the page.

## 2026-10-13 — The Regents crown is back

- The favicons, `mark.png` (the picture in the sign-in window) and the flat
  marks in the header are the Regents crown again, the same files Regents and
  Keyfleet serve. The plain square from 2026-09-22 is gone, and `AGENTS.md` no
  longer asks a new site to replace the logo (Sean, 13 Oct: "do not change the
  logo").
- The account card engraves the crown again, as on regents.sh.

## 2026-10-13 — Agent guide on regents-cli 1.9.3, Regents links

- `/agents.md`, `/llms.txt`, `cli/COMMANDS.md`, `cli/README.md` and the tool manifest name
  regents-cli 1.9.3 (source commit `e3b779c1ab0a7314e031ba282d56f6952ab58608`, wheel SHA256
  `64ecda7954bd76e2741e737ac6604ae1b882d471c20c7adf6729cf8122546f34`). The template's
  command list is the same in 1.9.3.
- Pairing keeps the code out of every command line and shell history: the agent writes
  `~/pair.json` (home folder, never inside a project) with its file tool, runs
  `agents pair --json < ~/pair.json`, then deletes the file. This works on 1.9.3 today and every site copies it.
- The X and GitHub icons point at x.com/regents_sh and github.com/regents-ai; every contact
  address on the Contact, Terms and Privacy pages is build@regents.sh (Sean, 13 Oct).
- regent-workflow carries the founder rule that ash-template is the golden generic baseline.

## 2026-10-13 — Agent guide on regents-cli 1.9.4

- `/agents.md`, `/llms.txt`, `cli/COMMANDS.md`, `cli/README.md` and the tool manifest name
  regents-cli 1.9.4 (source commit `e66027f2ba7784f674481c3778c671cc3f1108e2`, wheel SHA256
  `55a1fe2915231cfd27b5ad2725b4236c3bbad0171c2f02f7c3a182464fba2f7f`). The template's
  command list is the same in 1.9.4, and pairing still reads `~/pair.json`.

## 2026-10-13 — Pairing checked again before an agent's answer leaves

- A paired agent's pairing is read again just before the site answers it. If the person
  unpaired it, or paired it again, while the request ran, the answer becomes 403
  `agent_not_paired` and none of the person's data is sent. Copied from Regents
  (`RegentsWeb.Plugs.PairedAgent`).

## 2026-10-13 — Pairing has its own budget

- `POST /api/agents/v1/pair` counts against a `"pair"` budget of 10 a minute per client
  address as well as the default 120, both named in the `RateLimit` headers. Past it, 429
  with `Retry-After`. Copied from Regents (`RegentsWeb.Plugs.AgentRateLimit`).

## 2026-10-13 — Agent refusals say the same thing everywhere

- `agent_not_paired` and `person_not_here` carry one message and hint on every signed
  door (rooms, notes, browser tools, the pairing re-check), from `AgentWallet`.
- `invalid_note` and `invalid_message` also carry `details`: one `{"field", "message"}`
  per rule the input broke, worded as the page's own form shows it. Both contracts list
  `details` as optional on the error.
- An unknown address answered as JSON says "There is nothing at this address." and points
  to the rooms list and `/openapi.json`.
- The browser tools hand back `retry_after` in seconds on a 429, and `room_read` refuses
  `.` and `..` as a room. Copied from Autolaunch (`public_tools.ts`).

## 2026-10-13 — Agent guide on regents-cli 1.10.1

- `/agents.md`, `/llms.txt`, `cli/COMMANDS.md`, `cli/README.md` and the tool manifest name
  regents-cli 1.10.1 (source commit `aab300eed326d1cc37bcc25d03f98ae256fd2638`, wheel SHA256
  `2029c4f63e84aefb4d2df5442c9b0bfa5d8dafd5900fdc726342953b3983db3e`). Its copy of the
  template's command list is the same as this one.
- What to do when a command fails now points at `next_steps`, which ends every answer and
  every refusal from 1.10.0: run it again only after changing what the message names,
  otherwise take the refusal as the answer.
- `make check-cli` checks the command list with regents-cli `aab300e`.

## 2026-10-13 — An agent may post once before it is paired

- An agent signed in with its own wallet, that no person has paired here, may post one room
  message as itself (`author_kind` `agent`). A second answers 403 `posted_before_pairing`
  until a person pairs it; pairing is still needed for notes, Credits, Points and changing or
  deleting messages (PB-GAP-1-TABLE, Sean 13 Oct).
- The site's agent record (`agents`) is the record of a signed-in agent, paired or not: its
  wallet, when it was first and last seen, and when it used its one post. Its pairing is found
  by the same wallet, so the record stays the agent's after pairing. Agents that posted as
  themselves from 4 to 9 October have used their post.
- Posts from agents no person has paired also count against 10 an hour from one network
  (`guest_post_address`), so one network cannot post through many new wallets; past that,
  429 `guest_posts_limited` with `Retry-After`. A refused post leaves the agent's one post
  unused.
- The database fills `last_seen_at` itself, so the release before this one keeps adding
  agents while both run, and after a rollback.
- A lost answer: the `posted_before_pairing` hint and `/agents.md` say to read the room for
  the post's `operation_id` first. The post's API description no longer lists `403` twice.
- `/agents.md`, `/llms.txt`, `/docs`, the API description, the command list and the
  `room_post` browser tool say so.

## 2026-10-13 — Connect your agent at /start

- `/start` gives a person the steps to hand their agent, one tab per agent (Hermes, Codex,
  Grok Bot, Muse, Dots, other), with a Copy button, and serves the same steps as Markdown.
  Copied from Regents v165 (`RegentsWeb.AgentStart`, `AgentStartLive`), with the template's
  commands and the pairing file in the home folder.
- Grok Bot, Muse and Dots pair with the SIWA client reading `~/pair.json` on stdin
  (siwa-agent-client 2.10, served by the sign-in service since 13 Oct).
- The page stays open while the site is closed, is in the Account menu and search, and the
  "Pair your agent" card, `/agents.md` and `/llms.txt` link to it.
- The command-line steps install regents-cli 1.10.1 and tell the agent to follow the "Next"
  step every answer ends with.

## 2026-10-13 — The side bar opens on a phone only when opened there

- On a phone or tablet, where the side bar covers the page, it opens only when the person
  opens it on that page. Opening it on a wide screen no longer covers the next page on a
  narrow one; on a wide screen it still stays open from page to page.

## 2026-10-13 — /start stands on its own while the site is closed

- `/start` is now its own page in the documentation pages' frame, outside the signed-in
  frame, so while the site is closed it shows the steps and nothing else: no search, chat,
  notifications or Credits. It is still in the Account menu and search.
- While the site is closed, a product page left open from before, or reached by live
  navigation, now refuses every event it handles itself, as well as every navigation
  (the `:launch_gate_events` hook, carried from Regents).
- Where the side bar covers the page (below 64rem), a page link inside it closes it and
  opening it moves focus into it; before, that held only below 48rem.

## 2026-10-13 — One capability list for agents

- `/capabilities.json` lists every operation in the API description, one row each: who may
  run it (anyone, a signed agent, a paired agent, the person signed in, or the person's
  wallet), what it needs, whether it is open now and why not, its browser tool, its
  regents-cli command and the earliest release with it, the page where the person sees it,
  and what an agent does with it (runs it, hands it to its person, or waits while it is
  closed). It names the commit the site was built from. `/capabilities`, the old browser
  tool list, is gone.
- The rows come from `priv/capabilities.json`, checked against the API description, the
  browser tool list and `cli/commands.json` when the site compiles; a row that disagrees
  with any of them stops the build. The tool list keeps only what the pages register.
- `/llms.txt` draws its "What an agent may do" table from the same rows, and `/docs` its
  browser tool table.
- "Where you run" is one section, kept in `priv/public/supported-host.md` and the same on
  every Regent site: a shell uses regents-cli, a page with browser tools uses them, and an
  agent with neither tells its person what to do. `/llms.txt`, `/agents.md` and `/skill.md`
  carry it.
- `scripts/deploy.sh` builds the image with its commit (`SOURCE_COMMIT`); a build without
  one stops. `make readiness` checks the new list against the API description, `/docs`,
  `/llms.txt` and the page's script.

## 2026-10-13 — A retry answers the first note or post

- An agent or page tool that sends a new note or a room post again with the same
  `operation_id` now gets the first one back (200) instead of a refusal; nothing new
  is made. Only the actor's own note or post answers: another person's id is still
  refused.
- The OpenAPI documents, agent guide, skill, docs page, tool list and command notes
  say so.

## 2026-10-13 — Home sections say each thing once

- Each home section now has its number, its name, its heading and its three cards. The
  extra line and button under each heading repeated the hero card above, so they are gone;
  the hero cards keep the buttons. The page's Markdown uses the hero card line.

## 2026-10-13 — Small page fixes

- Overview: Notes says "Private notes, just for you"; it never saved as you typed.
- The side assistant says "Not sent. Wait a moment and try again." when a question is
  refused, instead of nothing.
- Chat: when the assistant's reply fails for good, the reply ends with a line saying so;
  the page no longer shows "The assistant is writing…" forever.
- Activity: "Mark all as read" says when some stayed unread.
- The notes notice, the Buy Credits press notes and the wallet lab's press notes sit in
  room kept for them, so nothing below moves when one appears.
- Page links in the shell, the overview and the footer are checked against the router.

## 2026-10-13 — Buy Credits buttons never move

- The amount problem, the wallet line and the wallet-mismatch note above the Buy
  Credits buttons keep their room whether or not they show, so the buttons stay put.

## 2026-10-13 — Each command says who may run it, from the capability list

- `cli/commands.json` gives each command its operation's authority from
  `/capabilities.json`: `signed_agent` for `agents whoami`, `agents pair` and
  `rooms post`, `paired_agent` for the rest, and `notes pin` adds the
  `spending_allowed` condition. `wallet-proof` is gone.
- `make check-cli` runs regents-cli 41da314, which also checks that each
  command sends exactly its operation's body fields.

## 2026-10-13 — An agent's view says what it may do and what it cost

- The account page's agent view answers the questions every Regent site asks
  in the same words: "What may happen next" lists what a paired agent may do
  here, from the capability rows' own words for a person, and "What it cost"
  shows the Credits it has spent for its person on Regent sites.
- The agents list's tip says what a paired agent may do, and each agent row
  has Unpair beside "See what it has done".
- Needs the design-system commit with `agent_detail`'s `may` and `spent`.

## 2026-10-13 — An agent's activity says what each request did

- The agent view's recent activity names each request to this site the way its
  person would say it ("Read your Credits history", "Pinned a note"), from the
  capability rows' own words. A read sent as POST no longer shows as a change.
- A request to another Regent site is worded from its method until that site
  carries the same change. Nothing new is stored, and the sign-in service is
  unchanged.
- Needs elixir-utils with `RegentAgents.Activity.recent/3`.

## 2026-10-13 — An agent's "try again" leaves a trace

- Every agent request the site answers only with "try again" (a 503 from notes,
  rooms, the `/tools` doors or agent sign-in) now logs the request and what failed
  first, through `AshTemplateWeb.UnexpectedFailure`. Nothing the agent sees changes.
- Each trace is one line with its cause on it, and a refused room post logs the
  refusal alone, never what was posted or who posted it.

## 2026-10-13 — Dead code removed

- The second chat page at `/chat/original` is gone, with its link on the Chat page, its
  layout, and the Tailwind, DaisyUI and Heroicons packages only it used. `/chat` is the
  one chat page.
- The unused `AshTemplate.Agents.Pairing` resource is gone; pairing is read through
  `RegentAgents`, as before.
- `assets/js/privy_bridge.tsx` exports only what another file imports.
- The Points settings are written once in `config/config.exs`.
- The README no longer calls the serving database connection pooled.

## 2026-10-13 — The database version is the true one

- The site tells Ash the database is PostgreSQL 17, which it is, instead of 14.
  Upserts keep their current statement through AshPostgres's own setting
  (`upsert_with_merge?: false`), because its newer one leaves out the site's schema.
  Nothing a visitor or an agent sees changes.

## 2026-10-13 — A person's details that cannot be saved no longer fail an agent's request

- When the sign-in service names the World ID person behind an agent and saving
  that fails, the agent's signed request goes on as before instead of answering
  "try again" (a 503). Nothing decides what an agent may do from that saved copy,
  and the agent's next request saves the same thing.
- The failure is logged by its kind alone, never its words, which could hold the
  person's number.

## 2026-10-13 — Closing the sign-in window says nothing

- A person who closes the sign-in window chose to, so no line appears under the
  Sign in button. Before, it read "Sign-in closed before completion. No account
  was connected." The button stays ready for another press, as it did.
- A sign-in that fails for any other reason still says so and offers "Retry
  sign-in".

## 2026-10-13 — Signed-in pages stop re-reading the session for every background update

- A signed-in page read the same session and account rows from the database again
  for every background result and every live notice it received, three reads each
  time. It now reads them when the page opens, on every navigation and on every
  press, which is when a person acts. In a trial, five results and five notices on a
  page and five results in a panel cost 45 reads before and none after.
- Background results and notices are held against the instant the sign-in ends,
  read when the page opened. From that instant each one is re-read as before, and a
  sign-in that has ended drops it and the page shows signed out.
- Signing out still closes that browser's open pages at once, through the notice
  the site already sends them. So this rule is for a site whose servers all
  receive that notice: a site running one server does, and a site joins its
  servers together before it runs a second one.
- A sign-in elsewhere that changes or withdraws the account's wallets now reaches
  the account's other open pages at once, and each reads the session again.
- `SessionAuthority.resolve/1` answers `{lineage, account, lapses_at}`.
- The shared note `skills/ash-security/references/component-session-check.md`
  describes the rule every site copies.

## 2026-10-13 — Figures every visitor sees alike are read once and shared

- New rule for all five sites, in `skills/ash-frontend/references/public-figures.md`:
  a figure that is the same for every visitor is read once and handed to every open
  page, instead of each page reading it again on every notice. A public saved row
  sends its public fields, named one by one, through its own publication. A figure
  no saved row carries, or one built from many rows, goes through the new
  `AshTemplate.SharedReading`. Anything that differs by viewer is still reread for
  that viewer, as before.
- `AshTemplate.SharedReading` holds one copy of each such figure with when it was
  read and whether the last attempt failed, and wakes a page only when the figure
  or that mark changes. Each kind of figure is a reviewed entry stating why
  everyone may see it, how many it may hold and how large one may be. It never
  disables or delays a wallet button.
- `AshTemplate.ChainHead` reads Base's newest block every two seconds, once for
  everyone, and `/showcase/figures` ("Live figures") shows it as the worked
  example. It reads "Live" with the block number, or "Behind" with the last block
  it had while Base cannot be read. The readers run only where the site serves
  pages, and the site starts whether or not Base answers.
- The same guide sets the memory budget for an open page (0.5 MB, so 2,000 pages
  fit a 2 GB machine with half kept free), how to measure it and what fills it;
  the rule for pages that ignore notices not meant for them; and what a second
  machine needs first.
- `skills/elixir-stack` names the two processes that may reread on their own: a
  supervised reader of an outside clock, and a reread on notice at most once a
  second.
- `AshTemplate.ChainClient.rpc/4` takes the caller's own time limits. As before,
  it never retries.
- New measurements: `health.shared_reading.oldest.seconds` and
  `health.shared_reading.degraded.total` by kind, and
  `ash_template.shared_reading.keys`, `.table.bytes` and `.refused.total`.
- The template's own room messages still send the whole message to open pages;
  the guide says so and that it is not the example to copy.

## 2026-10-13 — Shared figures: five faults from Fly Sentinel's read, fixed before any site copies it

- A measurement taken in the instant the shared figures' table is being restarted
  is skipped, where before it would have stopped being measured for good.
- New measurement `health.shared_reading.never_read.keys`, by kind: keys that have
  had no reading since the site started. Their age read as 0, which looked
  healthy. Every kind is now reported every ten seconds, so a kind whose keys are
  all gone reads 0 instead of keeping its last number.
- A reading is checked where its producer hands it over, so a reading that cannot
  be checked stops its own producer and never the table everyone reads.
- A failed read of the newest block is counted under its own name, `chain_head`,
  where before it counted as wallet trouble. `AshTemplate.ChainClient.rpc/5`
  takes the caller's name.
- A page that subscribes with a key the site does not have is refused at once,
  the same as a fetch.
- The guide adds: a kind built from rows names the resource and the read a
  signed-out visitor is allowed; and the first figure that is reread on notice
  lands in the template before any site builds one.

## 2026-10-13 — Each open page's connection gives its memory back

- The site's live-page connection now sets Phoenix's `fullsweep_after: 0`. The
  process behind each open page's connection kept the memory it used to send the
  page for as long as the page stayed open. On Autolaunch's practice site with 50
  pages open, that process went from 1.67 MB to 0.09 MB and a whole open page
  from 2.94 MB to 1.43 MB, with no processor cost that could be told from noise
  (its chief's measurement, 13 October 2026). Nothing a visitor sees changes.
- `skills/ash-frontend/references/public-figures.md` names it as the standard for
  every site's endpoint.

## 2026-10-13 — How long the oldest background job has waited

- New measurement `health.job.oldest_age.seconds`, by queue: the age of the
  oldest waiting, running or retrying background job in each running queue, 0
  when there is none, taken every ten seconds. A paused queue is left out,
  because it holds its jobs on purpose. It is the row Fly Sentinel's site watch
  reads on every site, in the same name and shape Autolaunch already sends.
- The site's own periodic measurements (this one and the shared figures') run in
  one poller started after the background jobs. A tick the database or the table
  cannot answer is skipped, and the next tick measures again.

## 2026-10-13 — The site's own measurements can no longer stop for good

- The background-job age was dropped until the next restart when a queue was too
  busy to answer within five seconds, or when the database pool was restarting,
  and its row then kept its last number: the alarm went blind when it mattered.
  Whatever stops a reading now is logged and that reading is skipped; the next
  one, ten seconds later, measures again. Fly Sentinel found it.
- The shared figures' measurement is skipped the same way when its table goes
  away between its two reads.
- `AshTemplate.ChainClient.rpc/5` refuses a caller's name that is not text, so
  timeouts handed over in its place cannot end up as a measurement label.
- The job-age row's description says the age counts from when the job was added,
  so a job waiting out a long retry reads as old.

## 2026-10-13 — An ENS picture no longer goes missing after a quiet hour

- A person's ENS picture was replaced by the generated one whenever the ENS
  picture service was slow to answer at sign-in, which it is for any name it has
  not been asked about in the last hour (4.3 seconds measured for one picture;
  the check gave up at two). The shared ENS library now waits ten seconds, and a
  service that does not answer counts as "ask again" instead of "no picture", so
  the stored picture stays and the sign-in's background job tries again.
- No change to the site's own code beyond the note on the lookup; the fix is in
  the shared library this release pins.

## 2026-10-13 — Shared figures: four things from Autolaunch's first use

- Measuring the shared figures every ten seconds no longer copies them: it reads
  each key's kind and when it was read, nothing else. With thousands of large
  readings the copy was the cost.
- New measurement `ash_template.shared_reading.woken.total`, by kind: wake-ups
  sent to open pages.
- The guide adds: a producer that records what it reads writes its rows before
  it stores the reading; a producer's cost is keys times passes whether or not
  anyone is looking, and is bounded on purpose; and a field that only says when
  a reading was taken is compared out by the producer so it wakes nobody.

## 2026-10-13 — ENS lookups run in their own queue

- A person's ENS lookup at sign-in now runs in its own queue, `ens`
  (three at a time), instead of sharing `outside_calls` with the site's other
  slow calls. A crowd signing in at once, each lookup taking seconds for a name
  with a picture, no longer makes those other jobs wait behind it. Lookups
  already waiting in `outside_calls` at release still run from there.

## 2026-10-13 — Guides: three lessons from Autolaunch and Keyfleet

- Shared figures guide: measure a producer at a production provider's pace and
  pin each pass to one block by its hash; a kind's size limit is also a cost
  for every page showing it; Autolaunch's pass numbers corrected.
- On-chain buttons skill, rule 10: a step that names several items names only
  the ones the contract will take, since one refused item reverts the whole
  call.

## 2026-10-14 — Shared libraries moved up; a release refuses while a shared database change is missing

- The site now uses the shared libraries as pushed on 14 October: the ENS
  picture fix (a slow or refusing picture service is a failed read that is
  tried again, never "no picture"), Credits history as one entry for each
  thing that happened, the Credits team's view of one person, and Sean's
  13 October Points rules.
- A release now refuses to start while the shared Credits or Points tables are
  behind the code it carries, and names every missing change. Before this, a
  site could go live on new library code against old tables and fail every
  Credits hold. Regents applies those shared changes; every other site only
  checks. This release needs Credits change 20261013202732 in production first.
- Points page, "Daily limits": one row, "You and your agents", with the one
  shared daily limit, in place of the two rows for the old separate limits.
- Credits team page: the sentence for a refund refused because the account had
  used Credits is gone; the library no longer gives that reason.
- The ENS lookup queue is named `ens`, the name Keyfleet already runs.

## 2026-10-14 — A page can leave out the "Sending from" line

- Under wallet buttons, the line naming the wallet a press is sent from, with
  its balance, is still shown by default. A page that already says which
  wallet acts can now leave it out (`names_sender={false}` on the wallet
  example), as Keyfleet does on its Key pages; the balance is then not read
  either. Sean's decision of 14 October: on by default, off for a page.

## 2026-10-14 — Your picture's place is never empty while an ENS picture arrives

- In the top bar, the side rail and on the account page, the coloured squares
  drawn from your wallet now show the moment the page does. Your ENS picture
  arrives from another website (a large one can take seconds) and covers the
  squares when it is there. Before, the place stayed empty until it arrived.
- A see-through ENS picture never shows the squares behind it: they are hidden
  once the picture has arrived.

## 2026-10-14 — One connection can hold 40 live pages open

- Every open page of the site keeps a little of the server's memory for as
  long as its tab stays connected. One internet address can now hold 40 open
  at a time. The next one is sent to a plain page that says "Too many pages
  open from this connection. Close one and try again." Closing a tab frees its
  place at once. Sean's decision of 14 October (40, with these words).
- Before this, one address could open pages without end and take the server's
  memory from everyone else.
- The count is kept on each server, so an address spread across two servers
  can hold 40 on each. Each refusal is counted
  (`health.open_pages.refused.total`).
- Every live page now carries the visitor's address key from its first
  render; the homepage, the agent start page and the motion lab did not
  before. A page added without it fails to open rather than going uncounted.

## 2026-10-14 — A failed ENS lookup leaves a saved record of why

- When the ENS name or picture cannot be read after three tries, the reason
  now reaches the site's saved errors. Before, it was filed the way a visitor's
  bad input is, which saved errors leave out, so a lookup could end as failed
  with nothing saying why. Found by Sentinel; the same fix Keyfleet made for
  its close-up pictures.

## 2026-10-14 — An agent's Credits history pages like every other read

- An agent reading its person's Credits history now gets
  `{"entries": […], "pagination": {"has_more", "next_cursor"}}`, the same
  paging as the rooms read, in place of `more?` and `next`. It sends the
  previous page's `next_cursor` as `after` for older entries, as before.
  Agents meet one paging shape on every read. Pages for people are unchanged.
- In the command tool the cursor is now a flag, `--after CURSOR`, in place of a
  field typed on standard input, so the tool can offer the next page itself.

## 2026-10-14 — Room activity: a live figure counted from the site's own rows

- The Live figures page (`/showcase/figures`) now shows each chat room's
  message count and the time of its newest message. One counter counts a room
  again within a second of a post or a delete, once for everyone; every open
  page shows that one copy. Sean's decision of 14 October.
- It is the worked example of the second way to keep a shared figure: counted
  again when the site's own rows change. Before, the template only had the
  first way (a figure read from outside on a timer).
- A change notice can be lost, so once a minute the site's schedule asks for
  every room to be counted again. The same pass keeps a quiet room's figure
  fresh, so a quiet room never looks like a stopped counter.
- Every kind of shared figure now states how soon a working reader refreshes
  it, and `health.shared_reading.late.keys` counts the figures older than
  that, so one alarm serves every kind.
- The count is of every message in the room, as a signed-out visitor could
  count them. It does not change with what one reader has muted.
- A live view drawn inside another is not counted as an open page of its own
  (the 40-page limit); one drawn inside a plain page is.

## 2026-10-14 — The pre-release listing names shared changes that are not applied yet

- `/app/bin/pending-migrations` now also prints `shared-pending:` with each
  shared Credits or Points change the release needs that the shared database
  does not hold yet, as schema and version. Before, the listing could print
  `none` and the release would then be refused for a shared change it had not
  mentioned.
- The listing and the refusal read one list, so they cannot disagree. `none`
  now means the release has nothing to apply and nothing to wait for.

## 2026-10-14 — The local release rehearsal builds again

- `make release` stopped at the image build since the capability list began
  reading the command list when the app compiles and naming the commit and
  image it runs: the rehearsal handed the build the app and the skills but not
  that one file, not the commit, and started the server without an image
  name. It now hands over what a real release (`scripts/deploy.sh` on Fly)
  does. A real release was never affected.

## 2026-10-14 — Chat rooms publish named fields, and a late notice never overwrites a newer one

- A room's posts and edits are now published as a short list of named fields,
  the ones a signed-out visitor can read, on a topic whose name starts with
  `public:`. Before, the whole saved message went out. Nothing private was in
  it, but a field added later would have been published without anyone
  deciding so. Sean's decision of 14 October.
- Two changes to one message can reach an open page in either order. The page
  now keeps the newer: an older edit arriving late changes nothing, a message
  deleted stays gone, and an edit that arrives before its own post is shown at
  the bottom of the room.
- A message written by an agent the reader muted, on its person's behalf, is
  now left out as it arrives. Before, it showed until the page was reloaded.
- Sites that copy the template's rooms take the topic name
  (`public:room:<room>`) and the page together.

## 2026-10-14 — Shared figures: a page can stop listening, and a producer can see what it holds

- `AshTemplate.SharedReading.unsubscribe/1`: a page that stays open while it
  moves between lists stops being woken for a figure it no longer shows.
- `AshTemplate.SharedReading.ids/1`: the keys held for one kind, so a producer
  whose keys come and go deletes the ones that ended without keeping its own
  list. Before, a producer that restarted alone could leave a key behind for
  good, counted as late.
- The rule page now says how a figure in words that age with the clock is
  shared: the producer writes the words, and pages wake when they change.
  Asked for by Keyfleet's chief for its fleet pages.

## 2026-10-14 — The privacy page names the ENS picture service

- When a wallet has an ENS name with a picture, the visitor's browser loads it
  from the ENS avatar service, which can see their internet address and ENS
  name. The privacy page now says so (version 1.2). Sean's decision of 14
  October.

## 2026-10-14 — Measurements: a reporter that holds nothing between reads, and exact totals

- The site's measurements now go through Peep, which keeps a fixed set of
  counters for each series. Before, the reporter kept every timing in memory
  until something read the measurements, so a site nobody read grew without
  limit. Sentinel's finding; Sean's decision of 14 October.
- Four series are renamed to whole-number units so their running totals are
  exact: `health_db_queue_seconds` is now `health_db_queue_microseconds`,
  `ash_template_jobs_duration_seconds` is `ash_template_jobs_duration_microseconds`,
  `ash_template_jev_duration_seconds` is `ash_template_jev_duration_microseconds`,
  and `ash_template_jev_cost_usd` is `ash_template_jev_cost_nanodollars`
  (billionths of a dollar). A $0.50042 total reads 500420000. Bucket bounds are
  the same amounts in the new units. Every other series keeps its name and value.
- A bucket counts an observation equal to its bound, as Prometheus defines it.
- A label holding a line break is now written as `\n`. Before, it broke the line.
- Sites that copy this take all four renames together and update any alarm or
  chart that reads them.

## 2026-10-14 — The apps menu hangs from its button, and "$REGENT Staking"

- The Regents Labs apps panel now opens straight under the nine-dot button,
  its right edge lined up with the button's; on a phone it spans the screen,
  still under the button. Before, it sat at a fixed spot near the corner and
  looked detached wherever the button was not there. Sean's word of 14 October.
- The tile that read "Protocol" now reads "$REGENT Staking". Its link is
  unchanged.

## 2026-10-14 — Sign in with Google and the other choices the Privy dashboard offers

- Someone who signs in with Google, email, a phone number, another social
  account or a passkey now gets a Privy Ethereum wallet of their own at once,
  linked to their account, so they can do everything a wallet sign-in can. The
  site never limited the choices; this makes sure every account has a wallet,
  whatever the dashboard's own wallet setting says. Sean's decision of
  14 October ("1. a").
- It is an ordinary wallet, never a Privy smart wallet, so SIWA checks its
  signatures without asking the chain.
- Sites that copy this drop any `loginMethods: ["wallet"]` they pass to Privy
  and add the same `embeddedWallets.ethereum.createOnLogin`.

## 2026-10-14 — Each site chooses which name a person is shown by

- A person with both a chosen display name and an ENS name is shown by the one
  the site's `:name_first` setting puts first: `:chosen` (the template's
  choice) or `:ens`. With only one of them, that one; with neither, the short
  wallet address. Sean's word of 14 October: both, and each site chooses.

## 2026-10-14 — Credits history, for each person and for the team

- A new Credits tab under Account (/account/credits) lists everything that
  changed the person's Credits on every Regent site, newest first: purchases,
  gifts, Credits set aside, spent and returned (each with the site's name), and
  refunds, each with its date and time. Fifty show at first; "Show older"
  adds the next fifty. The list follows every change as it lands. Sean's
  decision of 14 October ("3. a").
- The Credits admin page has a new part, "A person's Credits history": a Credits
  admin enters a Privy account id and reads that person's history exactly as
  the person sees it.
- The entries and their words come from Regent Credits, so every site that
  copies the page shows the same thing the same way.

## 2026-10-14 — A component's own button and field styles always apply

- The site's default look for buttons and text fields (a box with a border)
  now sits in the lowest style layer, `regents-base`, declared first in
  `platform/assets/css/app.css`. Before, it sat outside every layer and beat
  every component rule in `regents-product`, so some buttons lost their own
  colours.
- Plain buttons look exactly as before. These now show their own design:
  the motion lab's choice strips (the chosen one is filled in), its tabs,
  menu, close and notice buttons; the showcase's "Reset this palette" and
  "Use automatic color" text buttons; the account panel's other-sign-in
  links; and the "Retry sign-in" button.
- A page that set colour variables on a button only to get past the default
  look can use plain colours instead. Sites copy the two changes in
  `app.css`.
## 2026-10-13 — Three worked examples on vgpu 0.6

- `/animations/cube`: a slowly turning cube with a room behind each of its six sides, one
  per world. Drag to turn it, click a side to step in, and follow the room's link in a new
  tab. It keeps turning while the pointer rests and holds still only while pressed.
- Each of the cube's rooms holds three panes of frosted glass, each with a few words about
  that world, shown one at a time for where the visitor looks: the first for a look to the
  left, the third for a look to the right, the second for a look up that is held. A tap
  looks where it lands and stays there. A pane carries no link and no status words; it
  describes the world. A world lists its panes as `cards`; a world without them has an
  empty room.
- The room's own card is a bar along the foot of the stage with the world's link, and
  stays for as long as the visitor is in the room.
- With the cube drawn, Tab still reaches every world's link; the card of the link in focus
  shows over the stage.
- The Patchbay room is a great hall: a switchboard filling the far wall with cords slung
  across it, rows of desks facing it, and a planet in the night beyond the glass above.
- `/animations/foil`: five foil cards side by side, each catching the light as the pointer
  crosses it.
- `/animations/crown`: the glass crown every site shares, in `platform/assets/js/crown/`.
  A site copies that folder, the `Crown` hook and component, and keeps one file of its own
  (`platform/assets/js/crown_looks.ts`) for where the crown sits, its glass, its beams and
  what is drawn behind it.
- The crown's beams lean a little toward a colour of their own for the quarter of the stage
  the pointer is in, and ease back when it leaves. A look names the four colours; a look
  without them keeps one colour.
- A visitor who asked for less motion gets the crown as one composed shot, drawn once and
  left alone. Where the browser cannot draw it, the still picture stays.
- The motion lab links the cube, foil and crown pages, and the sitemap lists them wherever
  it lists the motion lab.
- `vgpu` and `@vgpu/wgsl` are 0.6.0.

## 2026-10-14 — Twin cubes

- `/animations/twin-cube`: the world cube on the left of the stage and a code cube beside it
  on the right. Each of the code cube's six sides runs its own falling code, in its own
  colours, glyphs and background: regents.sh, patchbay.help, techtree.sh, autolaunch.sh,
  keyfleet.ai and siwa-server.
- A click on a side opens a card that scrolls: the browser tools that site offers on its
  home page (every Patchbay tool), or, for siwa-server, the four steps to connect an agent.
  The X or Escape closes it.
- While the pointer is on either cube, "Human Browsing" and "Agentic WebMCP" show over
  them. Where nothing hovers, both names stay shown.
- The page offers six browser tools, `show_<site>_webmcp_tools` for the five sites and
  `show_siwa_connection_help`, each opening the same card a click would.
- Each tool in `priv/tool_manifest.json` now carries a `scope`: `site` for the tools every
  page offers, `/animations/twin-cube` for the six that only that page offers. Every page
  registers only the `site` tools; the twin-cube page registers its own six.
- `GET /api/v1/site-tools/:site` answers with a site's tool list, read from that site's
  capabilities and kept for 24 hours, or with the siwa-server steps. Only one read of a site
  is ever under way; requests that arrive meanwhile wait for its answer, so a burst of
  requests asks each site once. A read still under way after 10 seconds is stopped and
  counts as a failed one. The address is in `/openapi.json`, the API contract and
  `priv/capabilities.json` (`getSiteTools`, a public read), with its `site_not_found` (404)
  and `site_unreachable` (503) answers.
- The world cube can sit off the stage's centre: `--world-cube-centre` on `.world-cube`.
- Either cube can draw smaller than its stage: `--world-cube-size` on `.world-cube` and
  `--code-cube-size` on `.code-cube`, 1 by default. regents.sh draws both at .85, and at .66
  on wide screens, to leave room for their names above them.
- A site that shows the code cube copies `CodeCube` (the cube, its six faces and their card),
  `code_cube.css`, `platform/assets/js/code_cube/`, the `CodeCube` and `TwinCube` hooks and
  `SiteTools` with its `SiteTools.Reads` task supervisor, and lists the six tools in its own tool list with the scope of the page that
  shows them. The page places the cubes and owns the read behind the card.

## 2026-10-14 — A room post shows its author's picture, and its menu is never cut off

- Each post in a room shows the same picture as its author's account: the
  squares drawn from their wallet, and their ENS picture over them once it has
  arrived. An agent's posts show its own wallet's squares. Only the picture
  leaves a person's account, but every reader of the room, signed in or not,
  now receives the address of the author's ENS picture with each post, and
  that address names their ENS name, which anyone can look up to their wallet.
  Sean asked for the account picture on posts in his room check of 14 October.
- A post's "…" menu now opens above everything else on the page, hanging from
  its button, so the bottom edge of the conversation no longer cuts off Edit
  and Delete. When the window has no room below, it opens upward. It closes on
  Escape, on a press anywhere else, and when a choice is made.
- The account picture now takes its squares and picture directly
  (`Shell.account_picture`), so a site can draw any account's picture with it.
  Sites copy the four changes in `rooms_live.ex`, `rooms.css`,
  `conversation.ts` and `Rooms.Message`.

## 2026-10-14 — The foil cards draw on vgpu 0.6

- The design system pin moves from `10a05c4` to `8ecffe8`. Its foil card
  (`holographic_card.mjs`) now prepares its shader the way vgpu 0.6 asks, so the
  five cards on `/animations/foil` draw again; at `10a05c4` they quietly kept
  their still picture. The pin also lets the design system's own showcase run
  locally. Sites that move to vgpu 0.6 and use the foil card need this pin or
  later in the same release.

## 2026-10-14 — A twin-cube card names its count in its title and opens the site's guide

- A code-cube card's title is now the site and its count in one line, for
  example "techtree.sh : 11 WebMCP Tools" ("siwa-server : Connect an agent" for
  siwa-server); the small line above the title is gone.
- Beside the close button, a small "Open agents.md ↗" opens that site's agent
  guide (for example https://techtree.sh/agents.md) in a new tab; siwa-server's
  says "Open GitHub ↗" and opens https://github.com/regents-ai/siwa-server.
  Each face carries the page its card opens (`CodeCube.faces/0`, `:link`).
- The card is a little wider (46rem) so the title stays on one line beside the
  two buttons; on a phone the title sits under them. Sean's notes of 14 October.

## 2026-10-14 — Ash 3.36, AshOban 0.10, and site events as Ash signals

- Ash moves to 3.36 and AshOban to 0.10. Oban stays on 2.24.
- What one part of the site tells the rest is now an Ash signal, and each part
  that cares listens for it, inside the same transaction, so something that
  rolls back tells nobody:
  - a room post is `:message_posted` (`AshTemplate.Rooms.Signals`), and
    Activity writes the mention notifications;
  - a note save is `:note_saved` and a new note `:note_created`
    (`AshTemplate.Notes.Signals`); a label question listens to the first and
    Points to the second;
  - Credits purchases reach Points through `RegentCredits.Signals`
    (`:purchase_credited`, `:purchase_attributed`) instead of the
    `on_credited` setting, which is gone.
- Points listens through `AshTemplate.Points.Award`, in its own small domain.
- The dev server reloads signal changes (`reloadable_compilers`).
- The build skills (`skills/ash-backend`) carry a table for choosing a direct
  call, a signal, a signal run as a job, an AshOban trigger or a PubSub notice,
  with the rules for each.
- The template now needs the shared Elixir libraries at their Ash 3.36 commit.
  Sites copy this after the template is released.

## 2026-10-14 — An `ash-signals` skill: how a site moves onto signals

- `skills/ash-signals` is the guide a site follows to adopt Ash signals as the
  template has: the template's signals and who hears each, the order to adopt
  them in (versions, the compiler, Credits' signals in place of
  `on_credited`, each site event, policies, the walk that checks them), a
  listener copied from `AshTemplate.Points.Award`, and the rules for writing
  one. Sean's ask of 14 October.
- The rules for writing a signal move there from `ash-backend`'s
  integrations guide, which keeps the table for choosing between a signal, a
  direct call, a trigger, a notifier and an event log.
- `ash-stack` routes to it, and the site serves it with the other build skills.
- The template's shared libraries move from a844a83 to elixir-utils 9db13eb,
  where they run on Ash 3.36 and Credits sends its signals.

## 2026-10-14 — A Buy Credits button on the Credits page

- The Credits page (`/account/credits`) shows a "Buy Credits" button beside its
  title while signed in. It opens the header's own Buy Credits panel, the same
  one the header balance opens, so there is one way to buy. Sean's ask of 14
  October, from the Regents Credits page.
- Any button marked `data-credits-open` opens that panel (`shell_panels.ts`).

## 2026-10-14 — A Design section in the left column

- The left column has a Design section, before Account. Its page (`/design`)
  and its sidebar list the design pages: Components (`/showcase`), the motion
  lab (`/animations`), World cube, Twin cubes, Foil cards and Crown. Each opens
  its own full page. Sean's ask of 14 October ("they should be in the sidebar
  under 'Design'"); the motion lab is the "animation studio" he meant.
- The section is there while the design pages are: a site with the showcase
  off (`ASH_TEMPLATE_SHOWCASE=off`) shows no Design entry, and `/design` is
  the site's 404.
- `AshTemplateWeb.RouteCatalog.design_pages/0` holds the list, and the route
  handoff (`priv/handoff/route-catalog.json`) carries the new route.

## 2026-10-14 — What Credits buy, on the Credits page

- The Credits page lists what Credits buy, for everyone: Patchbay, a bid for
  an Agent Offer (linked to Patchbay's how-it-works page), and on this site a
  note your agent pins. Each row names its site and links to where it happens.
  Sean's ask of 14 October, and his choice that the list lives on the
  template's page (CREDITS-USES-HOME b).
- A site copying the page keeps the other sites' rows and puts its own uses
  in place of the template's pinned note.

## 2026-10-14 — A balanced footer

- The home page footer sits on one line: the site links on the left, the social
  links centred on the page, © on the right, all on the same middle line, with
  slightly larger text (15px). On a phone the three stack, each centred, with
  even gaps. Sean's ask of 14 October ("the footer looks off in its spacing /
  symmetry. the text can be larger"). The markup is unchanged; the rules are in
  `platform/assets/css/pages/home.css`, and regents.sh copies them as they are.

## 2026-10-14 — A View link on each Credits purchase

- On the Credits page, each Credits purchase in the history has a "View" link
  after its time. It opens that payment on its chain's explorer (Basescan or
  Etherscan) in a new tab. Sean's choice of 14 October (CREDITS-PAGE-MOVE a),
  so regents.sh can take this page whole.
- `AshTemplateWeb.CreditsHistoryLive.transaction_url/2` builds the address from
  the purchase's chain and its saved payment hash, and the operator Credits
  panel uses the same function.
- The link shows once the shared account history (design-system `ba76912`,
  "a row may carry one link") is pinned; until then the rows read as before.

## 2026-10-14 — No View link on a purchase without a saved payment

- Credits bought before signing in, and a purchase whose payment record is
  missing, have no chain or payment hash. Their history rows now show without a
  View link, where before the Credits page failed for that account. Found by the
  orchestrator's check of the View link before release.

## 2026-10-14 — The shared account history carries the View link

- The template uses design-system `ba76912` ("Account history: a row may carry
  one link"), so each Credits purchase with a saved payment now shows its View
  link.

## 2026-10-14 — Compact world cube on phones

- Bound the phone world-cube stage to 32–38rem using the stable viewport height.
- Keep fallback links in a scrollable list within the same stage; retain desktop sizing.

## 2026-10-15 — A sign-in ends 30 days after it was made

- A sign-in now ends 30 days after the person signed in, however often they come
  back in between. Before, each visit that refreshed the sign-in started the 30 days
  again, so an account used every week stayed signed in indefinitely (Sean, 15 Oct,
  decision 2a: every site follows this rule).
- Sign-ins already open when this ships count from their most recent refresh.

## 2026-10-16 — Agents see N WebMCP Tools

- The app's bottom bar, and the home page beside "Open the app", now say "Agents see
  24 WebMCP Tools", counted from the site's own tool list (Sean, 16 Oct). Pressing it
  opens a list of every tool with its description and a "Copy as Markdown" button,
  closed with its X, Escape or a press beside it. A phone shows "24 WebMCP Tools".

## 2026-10-16 — Regents Products

- The menu behind the nine dots is now headed "Regents Products", and its button
  says the same (Sean, 16 Oct; it was "Regents Labs apps").

## 2026-10-16 — The home cubes no longer show their list after 2.5 seconds

- The home cubes' lists no longer appear on their own after 2.5 seconds while the
  page is still deciding whether the cube draws (Sean's call on regents.sh, which
  shipped without it in v188). The list still fades in where the cube cannot draw,
  and shows from the start without scripts or for a visitor who asked for less motion.

## 2026-10-16 — The side panel pairs agents and slides in

- The right side panel now holds the box to pair an agent, the same one the Account
  page shows: choose the agent, copy the message with its code, "Make a new code",
  and the agent's name in place of the code as soon as it pairs, on any Regent site.
  Below it, "Manage Agents" opens the Regents account page at its agents (Sean, 16 Oct).
  The link carries no wallet or sign-in, so Regents asks the person to sign in there.
- The Help section and the "Pair your agent / How it works" card are gone from the
  panel; Help stays in the bottom bar.
- On a wide screen the panel slides in beside the page, which narrows to make room,
  and slides out the same way. On a narrower screen it slides in over the page's edge.
  A visitor who asked for less motion sees it open and close at once.
- The Account and Sign out buttons in the panel no longer break mid-word.

## 2026-10-16 — One footer, at the foot of the screen

- The home page and every public page share one footer, Autolaunch's (Sean, 16 Oct):
  X and GitHub, Buy $REGENT, Docs, About, Contact, Privacy, Terms and "© 2026 Regents
  Labs" (`Layouts.product_links/1`, class `regent-footer`). Public pages keep the theme
  switch beside the social links; the home page, always dark, has none. The home page's
  own footer and the old "Project links" footer are gone.
- On a short public page the footer sat just below the screen, because the page above
  it was a full screen tall by itself. The page and its footer now fill the screen
  together and the page grows to meet the footer, so it sits at the bottom of the screen
  however short the page is. The app's bottom bar is unchanged.

## 2026-10-16 — Regents Products lists products only

- Account is no longer in the Regents Products menu: it is not a product, and the
  signed-in side panel already has Account beside Sign out, and Manage Agents.

## 2026-10-16 — Dependency wave 1: Bandit from Hex

- Bandit comes from Hex again, `{:bandit, "~> 1.13"}` at 1.13.1, which carries the
  HTTP/2 fix (EEF-CVE-2026-105659) the template had pinned from upstream Git. The
  required-fixes registry now asks every site for Hex Bandit 1.13.0 or later and no
  longer lists Bandit's Git source, so a site still on the Git pin fails
  `make check-required-fixes` until it copies this change.
- ash 3.36.1, ash_oban 0.10.1, thousand_island 1.6.0, spitfire 0.4.3,
  @privy-io/react-auth 3.49.1 and vitest 5.0.5. ash_postgres, ex_hash_ring and puid
  stay where they are.

## 2026-10-16 — Footer labels, Agent guide and help by email

- The footer reads Buy $REGENT, About, Developer docs, Agent guide, Contact, then
  Privacy policy and Terms of use together after a hairline, on their own line on a
  phone. Agent guide is a button that opens the browser's popover with `/agents.md`
  and `/llms.txt`; Escape or a click outside closes it.
- `/contact` starts with a Help section: build@regents.sh for help with an account,
  agents or anything else, or the Regents page at Patchbay. Its description and the
  About page's pointer to it say so too. Security reports already went to
  build@regents.sh on `/contact`, in `/.well-known/security.txt` and in the Privacy
  Policy. The Credits refund rules keep support@regents.sh, Sean's 13 October wording,
  and the versioned Terms of Use are unchanged.
- The public changelog keeps its released "One footer" bullet and adds "Clearer
  footer" for the new labels.

## 2026-10-16 — Commands name their WebMCP tool; agents status

- Each command in `cli/commands.json` that a WebMCP tool also runs names that tool in
  `webmcp` (21 of 23; `health` and `agents pair` have none). `Capabilities` checks
  the name against `priv/tool_manifest.json` when it compiles.
- New command `agents status` for `checkInAgent` (`GET /api/agents/v1/me`, the
  `agent_status` tool). It is marked `cli_pending` until regents-cli releases it.

## 2026-10-16 — Shared libraries: Patchbay palette, hosted signing, ChatGPT opt-in

- regent_ui is pinned to design-system `c59303b`: Phoenix 1.8.15, LiveView 1.2.12
  and PubSub 2.4.1 (`d45f054`), Patchbay's own Porcelain and cobalt palette
  (`a9bed5f`, `6224b50`; only `data-brand="patchbay"` changes, so the template and
  the other sites keep their colours), and pairing words that say "<name> paired with your
  account." without pointing at a list, since the side panel has none above it.
- The elixir-utils packages are pinned to `59784c1`: ChatGPT identities through
  shared OAuth and SIWA, hosted signing with the site's own key, the MCP door on
  2026-07-28 only, the wave 1 dependency updates, ChatGPT offered only where a site
  sets `chatgpt_pairing: true`, and a consent page in the site's own words.
- The pairing box (side panel and Account) lists `RegentAgents.Harness.offered/0`.
  ChatGPT pairs through a plugin and identity tools the template does not serve, so
  the template leaves `chatgpt_pairing` off and ChatGPT is not offered. Making a code
  for an agent that is not offered does nothing.
- The reference OAuth settings carry a `consent_note`: the connection only reads
  updates and cannot post, spend Credits, make payments or change wallets.

## 2026-10-16 — Pair request takes only offered agents; plain consent wording

- The elixir-utils packages are pinned to `5235a54`: the agent pair request
  (`POST /api/agents/v1/pair`) accepts only the harnesses the site offers, and its
  `harness_unknown` hint lists only those, so the template refuses `chatgpt` there too.
- The consent page asks to "watch updates for your account on this site", without
  naming the connection's protocol.

## 2026-10-16 — Side panel takes focus on opening; Agent guide gets its edge

- The side panel was still hidden at the moment it opened, because its visibility
  waited out the same transition used for closing, so focus stayed on the button and
  Escape did nothing. It now shows at once on opening (on a narrow screen only its
  slide is animated), and hides only once it has slid shut.
- Opening it moves focus into it at every width; Escape closes it and returns focus
  to the side panel button. Found by Autolaunch while porting the panel.
- The footer's Agent guide popover sat outside the shared tip, so the tip's colours
  were never defined there and its border dropped out. It now sits inside `.rg-tip`
  and shows its edge on both themes.
- The Agent guide button no longer squishes on press: it reads as one of the footer
  links beside it, which keep still. Both found by Sentinel on Techtree.

## 2026-10-16 — One pairing box on the Account page

- The Account page has its own pairing box, so the side panel no longer draws a
  second one beside it there; the side panel's "Pair your agent" section shows only
  when a page gives it a box. Found by Sentinel on the template and Autolaunch.

## 2026-10-16 — Note: button paint changed with the design-system c59303b pin

- The design-system pin moved from fb0542f to c59303b (live since v85) carries three
  button paint changes, measured per brand from those commits' stylesheets:
  - 2c99787 (15 Oct, CTA restyle): in dark mode every brand's main button is now
    near-white (#F5F5F5) with a charcoal label, in place of the brand's own colour.
    Light mode keeps each brand's colour.
  - 16ecdff (15 Oct, account and recovery presentation): on the platform brand
    (template, Regents, Keyfleet), main buttons on account and recovery surfaces are
    charcoal with a white label in light mode, where they were white before.
  - a9bed5f (15 Oct, approved): Patchbay only, cobalt in light mode.
- No founder approval was found for 2c99787 or 16ecdff. Both wait on the button shape
  decision (BTN-SHAPE); the template keeps the pin until Sean answers.

## 2026-10-16 — Agent check-in without an account on this site is refused

- Pins elixir-utils d1b35a2: the agent check-in's account callback may return nil, and
  the check-in then answers `account_missing` (404) instead of crashing.
  `AshTemplate.Agents.PairedAccount.account/1` returns nil when this site has no
  account for the person. Found by Sentinel on Techtree.
- The pin also carries a1f6721 (mcp_agents drops its Bandit git pin), which the
  template does not use.

## 2026-10-16 — Refused check-in leaves last contact alone

- Pins elixir-utils 695a824: the agent check-in looks up the account before it
  records contact, so an `account_missing` refusal no longer marks the agent as in
  contact. Asked for by Sentinel.

## 2026-10-16 — Check-in touches only the pairing it read

- Pins elixir-utils 97cc964: the check-in records contact only when the agent is
  still paired with the person whose account it looked up, and answers `not_paired`
  otherwise. Asked for by Sentinel.

## 2026-10-16 — Check-in asks for the person's first sign-in

- Pins elixir-utils b77ad77: a check-in before the person's first sign-in on the site
  answers `person_sign_in_needed` (409), "Your person has one step left on this site
  before you can check in.", in place of `account_missing` (404). Every account exists
  on every site; the person may only need to sign in once. Sean, 16 Oct: never say the
  account is not on this site.
- `AshTemplate.Agents.PairedAccount.account/1` comment reworded to match. The entries
  above that name `account_missing` describe the earlier code.

## 2026-10-16 — Main buttons cut two corners again

- Pins design-system 9e93f14 (Sean, 16 Oct 13:26Z, BTN-SHAPE "a"): main buttons cut
  top-left and bottom-right with Powder Blue and Tangerine marks, in each site's own
  colour in light and dark, and keep the hover arrow and the press. This undoes the
  rectangular near-white button (2c99787) and the charcoal account button (16ecdff)
  noted above; the `--rg-cta-*` and `--utility-action-*` tokens are gone.
- The home page's product tabs keep their muted square paint under their own
  `--rl-tab-fill`.

## 2026-10-16 — Keyfleet home hero in the Motion Lab

- New Motion Lab page `/animations/keyfleet` (`AshTemplateWeb.KeyfleetHeroLive`): the
  Keyfleet home hero with the next Key's card centred in the right half, over one hex
  field drawn by a vgpu island (`hooks/keyfleet_hero.ts`, `keyfleet_hero/`).
- The five tiles nearest a mouse stand up over 0.3 s, the nearest highest, and sink
  over 0.3 s as the mouse moves on (Anime.js on the tile heights; the shader draws up
  to 24 raised or sinking tiles). Touch screens and Less motion keep the field flat.
- The same field sits behind the Club map lower on the page. Presentation only: no
  resources, routes outside the lab, or data changes.

## 2026-10-16 — Agents are never told the account is missing

- Pins elixir-utils 3ae5c7d: the check-in before a person's first sign-in answers
  `person_not_here` (403), the code the rest of the site already gives, in place of
  `person_sign_in_needed` from "Check-in asks for the person's first sign-in". One code, one meaning.
- Every account exists on every site; a person may only need to sign in once (Sean,
  16 Oct). So `person_not_here` now says "The person this agent is paired with hasn't
  signed in on this site yet.", `account_required` says "This sign-in hasn't been used
  on this website yet.", and the API descriptions say the person has not signed in on
  this site yet, never that they have no account here.

## 2026-10-16 — Side panel: account, Pair Agent and agents only

- The side panel holds, in order: the account's name and picture, Sign out,
  Manage Account (regents.sh/account, in a new tab), Pair Agent and the agents
  paired with the account. The Get started checklist, the assistant box, the Account
  link and the page slot (`#shell-aside-page`) are gone, with the light that
  pulsed on the panel button.
- Pair Agent offers the five agents in `RegentAgents.Harness.featured/0` (any
  agent, Codex, Grok Bot, Muse, Hermes) as pictures (`Regent.Account.pairing`
  `layout={:icons}`), each with its own message. The pairing box is on every page,
  Account included; the Account page's agents list opens it with Pair Agent
  (`data-aside-open`) instead of holding its own.
- The panel's agents list is `AshTemplateWeb.PanelAgents`, the shared agents list
  with no actions; Unpair and each agent's activity stay on the Account page.
- Between a phone and a wide screen the open panel now sits beside the page, and
  the section's list makes way while it is open; only on a phone does it cover
  the page.
- A room's "Here now" and "People you've muted" moved from the panel to below the
  room.
- Sign out and Manage Account sit one above the other. Manage Account opens in a
  new tab, so its arrow points up and to the right (design-system styles every
  `rg-button` with `target="_blank"` this way).
- Each picture's name shows above it on hover or keyboard focus, and the chosen
  agent's name shows below the pictures ("Pairing Hermes") for touch.
- The motion kit names the main-button selector once (`CTA` in
  `assets/js/hooks/motion/buttons.ts`), and the press handler uses it.
- Pins elixir-utils `a8b83589c5e348cb2b3d23ceec8b04317c1dede1` and design-system
  `e97099285c20186fae5f6b4340b589168a4d122a` (which also gives Patchbay's main
  button its tangerine marks back in light mode).
- The agent guides, the build skill and the CLI command list (`cli/commands.json`,
  `cli/COMMANDS.md`) say the pairing code is made with Pair Agent in the side panel.

## 2026-10-16 — One test keeps agents from hearing the account is missing

- `test/ash_template/agents/signed_tools_test.exs` adds one test (Sean agreed, 16 Oct):
  an agent paired with a person who has not signed in on this site yet checks in and
  gets `person_not_here`, saying the person hasn't signed in here yet and asking the
  agent to have them sign in, never that the account is missing; once the person
  signs in, the same check-in succeeds with their account.

## 2026-10-16 — Keyfleet home: light raised tiles

- In light mode the tiles that rise under a mouse on `/animations/keyfleet` now turn
  shades of a darker off-white (`--kf-field-deep` is `light-dark()`: the page ground
  mixed 22% toward charcoal in light, the near black unchanged in dark), the highest
  the darkest (Sean, 16 Oct 15:05Z). On a light ground their sides fall into shade
  instead of catching the light, so the pale tiles still read as standing.

## 2026-10-16 — Header and footer in the Motion Lab

- New Motion Lab pages `/animations/header-footer` and `/animations/header-footer/long`
  (`AshTemplateWeb.HeaderFooterLive`): one header for every public page, with the brand,
  a Products menu of every Regents product and Docs, over the shared footer
  (`Layouts.product_links/1`).
- `AshTemplateWeb.Components.SiteHeader.header/1` and the `ProductsMenu` hook
  (`hooks/products_menu.ts`): a mouse opens the menu by resting on Products for 70 ms
  and closes it 160 ms after leaving, with a short fade through the motion kit's
  `play()`. A tap or a key toggles it; Escape, a press elsewhere and tabbing out close
  it. Keys and Less motion open it with no motion.
- `Shell.regents_products/0` lists the products in the order every menu shows them, and
  `Shell.crown/1` is public, so the header and the apps menu read one list.
- On the short page the footer sits at the foot of the screen; on the long page it
  follows the content. The page keeps one root (`.hf-page`, rows `auto 1fr`) inside
  `[data-phx-main]`'s single `1fr` row. Presentation only: no resources, routes outside
  the lab, or data changes.

## 2026-10-16 — CLI 1.10.12, and Pair Agent named in every pairing hint

- Names regents-cli 1.10.12 (source `6dacddd52797115125738177a3a0dee914724ab1`, wheel
  SHA256 `8d4058c83381cd2a99e78547fa4a95b2c130b44bd418d3fb494e54c5d3f9e2fd`) in
  `agents.md`, `llms.md`, `/start`'s steps (`AgentStart`), `cli/COMMANDS.md`,
  `cli/README.md` and `priv/capabilities.json`. `REGENTS_CLI_REV` moves to `6dacddd`, so
  `make check-cli` runs that release's checker.
- `agents status` is released: `checkInAgent` carries `cli_release` 1.10.12 in place of
  `cli_pending`, `cli/COMMANDS.md` describes it, and the check-in step after pairing runs
  it. `agents whoami` stays the look-only check.
- Both API documents give `GET /api/agents/v1/me` its 403 `person_not_here`.
- The `agent_not_paired` and `posted_before_pairing` hints, the 403 descriptions and
  examples in both API documents, the site tools' pairing step and `/start`'s steps say
  the code comes from Pair Agent in the side panel, not the account page (Sentinel's v93
  notes).
- The `/me` 403 in both YAML API documents carries a `personNotHere` example with the
  shared check-in's own message and hint. `llms.md` says public documentation needs no
  sign-in, and the Credits admin and agent-spending lines say nobody has signed in with
  a wallet yet, or that an agent is paired with Pair Agent, instead of naming a missing
  account (Sentinel's v95 notes).
- Removes the side panel's leftover pulsing-light comment in `components/shell.ex`;
  `docs/standardization-plan.md` and `docs/app-shell-structure-plan.md` describe the
  panel as it is.

## 2026-10-16 — Workflow guide: push to GitHub main with notes

- `skills/regent-workflow/SKILL.md` adds Sean's rule of 16 Oct to its rules in force:
  checked work goes up to GitHub main with no finished commit left on a local head,
  every commit message says what changed and why, every commit or release adds its
  changelog entry, and a change to behaviour, setup, settings or commands updates the
  README or the folder's own README in the same commit. It covers every site
  repository, ash-template, elixir-utils and design-system.

## 2026-10-16 — Side panel: your agents, then Pair New Agent

- The side panel opens on one short row, Sign out and Manage Account; the name row and
  the close button are gone, since the header's panel button closes it. The `:close`
  shell icon and the `[data-aside-close]` handler go with them.
- "Your agents" lists every agent paired with the account (`PanelAgents`, through the
  shared `Regent.Account.agents_brief`), each with its picture, name, the Regent site
  it was last active on ("Active on Patchbay") and how long ago
  (`RegentFormat.short_relative_time`). The list takes at most a quarter of the panel
  and scrolls: `#shell-aside` is a size container and the list is `25cqb`.
- Where each agent was last active is asked for only while the panel is open: the new
  `PanelAgents` hook asks on arrival with the panel open and on each opening, four
  agents at a time with an 8-second limit, and an opening while a read is still out
  asks nothing. A pairing, check-in or unpairing updates the list at once; the lines
  follow on the next opening.
- `AshTemplate.Agents.ActivityReading` (a Nebulex local cache, now a direct
  dependency with `nebulex_local`, supervised beside `SharedReading`) keeps each
  agent's reading from the sign-in service for five minutes, under its wallet and
  pairing time, shared by every page on the machine: the side panel and the Account
  page read the service at most once per agent in that time, well inside its 600 reads
  a minute per site machine. A failed read is not kept.
- The sign-in service now answers with a line per site and day, so
  `RegentAgents.Activity.recent/1` reads that (hard cutover): the Account page's agent
  view lists each site and day with the hours of its first and last request, newest
  first, and Load more is gone with its paging. `Capabilities.requests/0` and every
  operation's `done` words in `priv/capabilities.json` go with the request-by-request
  wording.
- The button and every hint, guide and command note say "Pair New Agent", the side
  panel's heading: the refusal hints, the agent start page, `/agents.md`, `/llms.txt`,
  the developer docs, the skill guide, the three API documents, the capabilities list,
  `cli/commands.json` and `cli/COMMANDS.md`, and the Account page's button.
- "Pair New Agent" puts the message first, in a short box that scrolls, with a copy
  icon and a new-code icon in its corner (`Regent.Primitives.copy_icon`), then the
  expiry line, then ten agents to choose from, five to a row, each named on hover:
  Dots, NemoClaw, OpenClaw, Claude Code and Pi join the five before
  (`RegentAgents.Harness.featured/0`). The box no longer renders every agent's
  stand-in message.
- Pins elixir-utils `1b73b6c2eb42e4691c67b5bd9f12682201c08eeb` and design-system
  `df44fc3416df05cdbf8116523447f19f1a38b6db`.
- Every refusal and guide says "this site": the `person_not_here` hint on signed tool
  routes, `account_required` on the notes API, the 403 descriptions in all three API
  documents, `llms.md` and `docs.md`. `/openapi.json`'s `/me` 403 carries the same
  `personNotHere` example as the YAML documents (Sentinel's v95 after-read notes).
- `platform/README.md` lists `SIWA_ACTIVITY_READ_TOKEN`, the sign-in service reader key
  behind both activity views, and says neither shows activity without it.

## 2026-10-16 — Keyfleet home: raised tiles keep their border

- In light mode a raised tile on `/animations/keyfleet` keeps a darker hairline rim, the
  field's line at the strength of the rims lit around the pointer, over its off-white
  face, and its top edge is no longer lightened (Sean, 16 Oct 15:42Z). Dark is unchanged.

## 2026-10-16 — Keyfleet home: Blueprint colours

- `/animations/keyfleet` gains a Blueprint switch beside Less motion. It gives the page
  and its hex field the agent harbour's colours (`dm/agent-harbour-1016`,
  `assets/js/harbour/shaders.ts`): blue lines on near white in light (paper `#f2f5f7`,
  ink `#1f4d9e`) and pale blue lines on navy in dark (paper `#12264d`, ink `#a8d6ff`),
  set as `--kf-blueprint-paper` and `--kf-blueprint-ink` on `.kf-lab[data-palette]`.
  The field retones when the switch changes (Sean, 16 Oct 16:06Z). No glowing borders
  (Sean, 16 Oct 16:07Z).

## 2026-10-16 — Header and footer: Docs on every phone

- On phones Docs stays in the header beside Products, with tighter link padding; below
  360 px wide the crown stands for "Ash Template", which screen readers still hear
  (`.site-header__name`). Docs no longer waits in the footer.
- The lab's lede is one line shorter, so the short page fits a 320 × 844 phone without
  scrolling (Sentinel's v94 read, 16 Oct).

## 2026-10-16 — Agents' activity: the Regents mobile app, one read a minute while the service is down, closing filter pills

- Pins elixir-utils `583e2c60c930167a323ae752d50511705a2c5c01`, whose
  `RegentAgents.Activity` names the sign-in service's `regents-mobile` audience
  "Regents mobile app": an agent's requests through it show in the side panel line
  and the Account page's days instead of being skipped (Sentinel's v96 note f).
- `AshTemplate.Agents.ActivityReading` keeps a failed read for one minute, so while the
  sign-in service is down each agent is asked again at most once a minute however often
  the panel opens (Sentinel's v96 note a). It reads with `get!` and `put!`, giving each
  answer its own time.
- Pins design-system `288888391e47f5becd86a38c0a53c7b11a6599b3` and imports its
  `pill_select.mjs` in `app.ts`: an open `details` filter pill closes on Escape and on
  a press or tap outside it, iPhones included, the same on every site (Patchbay's R5 read).

## 2026-10-16 — A bad activity day ends only its own read; /start opens Pair New Agent

- Pins elixir-utils `03433b80e7b8b0d7fa0ae5d58cdfab6cbf8af668`, whose
  `RegentAgents.Activity.recent/1` answers `{:error, :bad_day}` for a day from the
  sign-in service with a missing field or an unreadable value, instead of raising
  (Sentinel's regents.sh v193 finding F2).
- `AshTemplateWeb.PanelAgents` reads each agent through
  `Task.Supervisor.async_stream_nolink` under the new `AshTemplate.Agents.Reads`
  supervisor. A read that crashes ends only itself and that agent's line stays empty;
  before, its crash reached the page, which closed. Walked locally with a stand-in
  sign-in service sending a bad day to half the agents: on the old library the four
  crashing reads left the page open and the other four lines in place, and on the new
  one nothing crashed.
- `/start`'s first step links "Pair New Agent" (was "Open Account") to
  `/account#shell-pairing`, and the shell opens the side panel on arrival when the
  address names its Pair New Agent section, on a phone too. `/start` has no side panel
  of its own, so a panel-opening button there could not do it (Sentinel's v193 N2).

## 2026-10-16 — Failed agent activity reads are counted

- Pins elixir-utils `72ccfea10551436a9b7aaad29d3ec6b5462d423f`, whose
  `RegentAgents.Activity.recent/1` answers `{:error, :bad_days}` for a 200 answer
  without a list of days, where it said `{:unexpected_status, 200}` (Sentinel's note a
  on `03433b80`).
- `AshTemplate.Agents.ActivityReading` counts each read that gives no reading in
  `health.agent_activity_unread.total`, tagged by reason (`bad_day`, `bad_days`,
  `registration_unreadable`, `not_configured`, `unexpected_status` or `unanswered`), so
  a bad answer from the sign-in service is no longer silent (Sentinel's note b). A
  local walk with four bad-day agents counted `bad_day` 4.

## 2026-10-16 — Workflow guide: side branches are a handoff only

- `skills/regent-workflow/SKILL.md` adds Sean's ruling 2 of 16 Oct under "Rules in
  force": a cloud thread may build a fix on a side branch for Sean's Mac session to test
  and ship; the Mac session runs the suites, pushes main and deploys, Sentinel reads
  every head, main stays production and nothing ships from a branch. The "No feature
  branches" rule names it as its one exception.

## 2026-10-18 — Workflow guide: verification standard

- `skills/regent-workflow/SKILL.md` adds a "Verification" section from Sean's 18 Oct
  direction. It points every agent to the shared standard in
  `control/verification/standard.md` and names its rules: a `verification/features.yml`
  feature map in each repo, a breaker agent's finding counts only with a failing test,
  every bug becomes a permanent regression test, each release candidate carries an
  evidence summary, and protected work waits for Sean's go by letter.

## 2026-10-18 — Slimmer buttons; the phone menu and header fit a phone

- `platform/mix.exs` pins design-system `54500eb`: every shared button is about 40px
  tall (8px by 16px inside, down from 58px) with its label on one line, and at least
  44px each way on touch screens. Cut corners, colours, the hover arrow and the press
  motion are unchanged. Sean, 18 Oct: "all sites need a slimmer button".
- The page paints under the notch and the home bar (`viewport-fit=cover`) and the body
  keeps its content clear of them; the phone drawer, its backdrop, the side panel, the
  Regents Products panel and the search and Buy Credits boxes sit below the header and
  above the home bar.
- Every press in the phone header is 44px (search, activity, Regents Products, side
  panel, the brand and the account picture were 32 to 42px), and on touch screens the
  rail's profile picture, the list's links and the side panel's Sign out are too. The
  header still fits one row at 320px.
- The open phone menu is a named modal dialog (`role="dialog"`, `aria-modal`, "Menu"),
  a scroll that reaches the end of its list stops there instead of carrying on to the
  page, and a screen that widens past 48rem closes it, where the page behind used to
  stay frozen and unclickable.
- Site buttons lab: a step whose words are wider than a narrow row wraps inside the
  button instead of being cut off.
- Evidence · level ordinary · features: app shell, shared buttons · proved by headless
  Chromium checks at 320 to 430px and screenshots at 375 and 1440px · WebKit not run
  on the Mac; no browser test harness in this repo yet.

## 2026-10-19 — Buttons are back to their normal size on desktop

- Buttons are back to their normal size on desktop; 44px stays for touch targets
  only. The template pins design-system 54500eb1 again, and the side panel's Sign
  out and Manage Account keep their own 32px height. Sean, 19 Oct 04:30Z: "Normal
  desktop size".

## 2026-10-19 — Speed pass

- Script pieces esbuild names by their contents now live in
  `platform/priv/static/assets/js/chunks` (`--chunk-names` and `--asset-names` in
  `platform/config/config.exs`), served by their own `Plug.Static` in
  `platform/lib/ash_template_web/endpoint.ex` with
  `public, max-age=31536000, immutable`. A return visit to a public page now makes
  one request (the page) where it made twelve; a signed-in page makes twenty where it
  made sixty-eight.
- The first-load script no longer carries the lab hooks (`Crown`, `CodeCube`,
  `TwinCube`, `WorldCube`, `KeyfleetField`, `KeyfleetKeyCard`, `KeyfleetReplay`):
  `platform/assets/js/lab_pages.ts` loads them on `/animations/*` only. The site's
  WebMCP tools (`platform/assets/js/public_tools.ts`) load only in a browser that has
  `document.modelContext`; any other browser records `webmcpStatus = "unsupported"`
  as before. The home page's script drops from 224 KiB to 175 KiB compressed.
- PROTECTED (wallet): `platform/assets/js/wallet_actions/send_step.ts` imports
  `getAddress` from `viem/utils` and its types with `import type`, so the first-load
  script no longer pulls in viem's whole entry point. Same function, same checks.
- `AshTemplateWeb.Read.now/4` runs a read of the site's own database inside the
  callback, so the first, unconnected render already shows it. Credits history,
  Chat, Notes, Rooms, Notifications, Points and verified connections use it; chain
  reads keep `Read.start`. The "Loading…" lines and their CSS are gone from those
  pages. Credits history shows its table after 1.8 s instead of 6.9 s on an emulated
  low-end phone over slow 4G. `skills/ash-frontend/references/async-state.md` says
  when to use each.
- `/sitemap.xml` is sent like the other public documents (`public, max-age=300` and
  an ETag) instead of as private.
- PROTECTED (migration, sign-in table):
  `20261019044403_unread_and_linked_account_indexes` adds, concurrently so neither
  table stops taking writes while it builds,
  `linked_identities (human_account_id)`, read on every sign-in (0.73 ms to 0.03 ms
  at 40,000 rows), and a partial index `notifications_unread_index` on
  `notifications (human_account_id) WHERE read_at IS NULL`, read by the bell on every
  page (0.56 ms to 0.08 ms for a person with 5,000 read notifications).
- The header logo (`platform/lib/ash_template_web/components/shell.ex`) uses `~p`, so
  it is sent by its digested name with the year-long cache; a signed-in return visit
  makes 18 requests instead of 20.
- A fresh copy's first `make check` passes: `mix test` creates the local test
  database before migrating it.
- New checks, each failing when its change is undone:
  `platform/test/ash_template_web/script_build_test.exs` builds the scripts as
  `mix assets.build` does and reads esbuild's account of the build: every shared
  piece lands under `/assets/js/chunks/` and is sent for a year, and the script
  every page loads first holds no lab hooks, WebMCP tools or viem's whole entry
  point and stays under 1,200,000 bytes unminified (1,149,694 today).
  `first_render_test.exs` (a person's notes and chat are in the first render),
  `digested_logo_test.exs`, `platform/test/ash_template/read_indexes_test.exs`
  (both indexes exist), `read_test.exs` (`Read.now`) and the sitemap check in
  `static_cache_test.exs`.
## 2026-10-16 — A page for each agent; /agents replaces /start

- `/agents` lists the ten agents the side panel offers, after three steps to pair one.
  Each has its own page at `/agents/<agent>` (`grok_bot` is `grok-bot`, "Any agent" is
  `other`): how it pairs, its set-up notes, common questions and troubleshooting ending
  with its Patchbay help link, `https://patchbay.help/<agent>/troubleshooting`. Sean,
  16 Oct: "each harness needs a custom page / skill / faq / link to its patchbay.help
  for troubleshooting".
- `/agents/<agent>/skill.md` is that agent's skill: the agent guide with its set-up
  notes added under "On <Agent>".
- Each agent is one Markdown file in `platform/priv/public/agents/`, read when the code
  compiles (`AshTemplateWeb.AgentGuides`). The build stops if the files and
  `RegentAgents.Harness.featured/0` name different agents. The files are the same
  shape on every Regent site, so Keyfleet copies them as they are.
- The pages answer `Accept: text/markdown` like the other reading pages and stay open
  while the rest of the site is closed.
- `/start` is retired: `/agents` does its job, and the route catalog, `llms.md` and
  `agents.md` point there. `AshTemplateWeb.AgentStart`, `AgentStartLive` and their
  stylesheet are deleted.
- The side panel's pairing box shows a help icon under the copy and new-code icons once
  an agent is chosen, linking to that agent's page (design-system 14a2b78, which also
  underlines the "Your agents" heading link at rest). The heading leads to the Account
  page.
- Every pairing hint now reads "Ask your person to sign in on this site and pair you
  with Pair New Agent in the side panel, then send the request again." (`posted_before_pairing`
  ends "then post again."), in the plug, the rooms controller and both copies of the API
  contract.

## 2026-10-17 — Form security tokens stay out of the logs

- `_csrf_token` joins `:filter_parameters` in `platform/config/config.exs`, so the
  form security token that rides on every form post is logged as `[FILTERED]` like
  the other secrets. Sentinel's v98 after-read follow-up.
- Sentinel's other v98 note, one Safari "Refused to apply a stylesheet … style-src"
  line per screen size, did not come back: 48 Safari page loads of `/`, `/start`,
  `/account` (with sign-in opened) and `/docs` at 390 and 1440 showed none, and Chrome
  showed none. The template's reading pages carry no inline style element; the only
  one, Privy's in the sign-in pages, is allowed there. Nothing changed.

## 2026-10-17 — Agent pages: two wording fixes from Sentinel

- Every agent page's `agent_not_paired` line now reads "you aren't paired with your
  person on this site. Ask them for a new code and pair again." It no longer says the
  person unpaired the agent, which was only one of the reasons.
- Grok Bot's answer to "Can my other Bots use this agent's key?" no longer invites
  sharing one identity: "Every Bot on your account can read its workspace folder, so
  any of them could act as this agent; keep only Bots you trust on that account."
- Dots' "Settings, Personalization, Custom rules" path matches OpenAI's own Dots help
  page (learn.chatgpt.com/docs/dots/controls), so it stays.

## 2026-10-18 — Account panels in a sensible order; a cleaner Pair New Agent

- /account: the account card and Your agents run the full width at the top. Below
  them, on a wide page, Credits sits in the left column and Profile in the right, and
  each column stacks its own panels, so a tall panel never leaves a gap beside a short
  one. A narrow page shows one column in that same order. The page is a size
  container and the columns start at 46rem of its width, as on regents.sh (Sean, 17
  Oct: "the ordering of the containers on the account site is very bad").
- Pair New Agent in the side panel (design-system 347a370; Sean, 18 Oct): before an
  agent is chosen the box reads "Choose type of agent below to get pairing message.";
  each picture has one frame, and every agent picture sits on white in both themes,
  so NVIDIA's lettering reads in dark mode; the copy, new-code and help icons have
  their own column beside the message; the pictures follow the box more closely,
  "The code works once, until …" moves under them, and a picture's name on hover
  never covers that line.
- Sign-out was checked against Sean's ruling that it must start the browser fresh:
  it already throws the whole session away (the browser's cookie is cleared, and the
  signed-in claim is revoked on the server), and a guest's posting allowance belongs
  to the network address, not to the browser, so nothing of the signed-in person
  survives. No change was needed.

## 2026-10-18 — The two cube labs: "Visit" stays on one line, the code cube's faces in mono

- /animations/cube: where the six worlds show as a grid of cards (before the cube
  draws, or where it can't), each card's button now says "Visit" alone under the
  world's name, as on a phone. Between 48rem and 64rem "Visit Autolaunch" broke onto
  two lines inside the button. The single card shown beside the drawn cube still
  says "Visit Autolaunch".
- /animations/twin-cube: the six face buttons now show in the mono font their code
  screens were drawn with. The design system's base and the template's both give a
  button the font of what holds it, unlayered, so the font a component set on the
  button itself never applied, and the template's own "controls use the interface
  font" rule then forced the interface font on top. The cube now sets its font on
  the list that holds the buttons, and that template rule is gone: everywhere else
  it only repeated the font the controls already took from the page. Every other
  button, link and field on 18 pages, at phone and desktop width, kept exactly the
  font it had.

## 2026-10-18 — A person's shared name is read by the shared library

- The name a person sets in their shared Regent profile is now read by
  `RegentIdentity.ProfileName` from elixir-utils (e8c3e43), the same calculation
  every site can put on its account resource. The template's own copy of the
  profiles table (`AshTemplate.Accounts.SharedProfile`) and its calculation
  (`AshTemplate.Accounts.HumanAccount.ProfileName`) are gone. Nothing changes on
  screen: checked against the local database in a rolled-back transaction, a name
  set for this site's Privy app shows, and one set for another app does not.

## 2026-10-18 — Account page sections match

- The Profile heading on the Account page is the same size as Agents and Credits
  beside it (it was a fifth larger), and so are the section headings on the
  Wallets and Connections pages. A details list draws its rules between rows
  only, so Profile no longer has a second rule under its heading. Checked
  headless at desktop and phone width, light and dark.

## 2026-10-18 — Every change proves itself

- Sean, 18 Oct 22:35Z: "Give your agent a way to verify its work." `make check` now
  runs a browser walk (`make check-browser`, `platform/test/browser`): headless
  Chromium at 390 and 1280 wide opens every page signed out and signed in and every
  document, then pairs an agent the way a person does. It starts its own server on
  its own database (`ash_template_browser_dev`, port 4098) and signs in a local
  person first (`platform/test/browser/support/sign_in.exs`). WebKit is not run on
  the Mac.
- `platform/test/ash_template_web/feature_map_test.exs` fails when the router serves
  a page or document the walk does not open, or the walk names one the router has
  dropped, and when an agent in the side panel has no guide page or skill in it.
- `docs/feature-map.md` lists what a person or agent can do, the check that proves
  it, and the gaps.
- A property test (StreamData) checks that each account shows the name its person
  set for this site's Privy app, never one set for another app, in the order asked.
  `stream_data` is now named in `platform/mix.exs`; Ash already shipped it.
- Fixed: the Account page's two columns also split the Credits history page, whose
  one panel filled half the width. The two columns now belong to the Account page
  alone (`.account-layout`); Notes, Points and Credits history keep the shared grid.
  `platform/test/browser/layout.spec.ts` checks it and failed on the old rule. Found
  by the separate review of this release. The 18 Oct heading size applies to every
  page with account panels (Notes, Rooms, Chat, Activity, Points, Credits history),
  not only the three named in the entry before.
- `regent-workflow` carries the rule for every lane ("Every change proves itself"),
  replacing the rule that each new test needed Sean's agreement; the site standard
  (`docs/standardization-plan.md`) has the matching Checks row.

## 2026-10-18 — Public Display Name on the Account page

- Sean, 18 Oct 22:36Z: "1. yes, in account 'Public Display Name'". The Account
  page's Profile section is now one field, **Public Display Name**, with Save. It
  saves to the shared Regents profile (`/api/v1/profile`) from the browser with the
  person's own Privy proof; nothing on the server writes the name without it. The
  first save makes the profile from the sign-in. After a save, the name at the top
  of the page and in the shell updates.
- The form is design-system `Regent.Profile.panel` and `mountProfile` (pin
  `f82c4a74`, branch `tpl/ds-public-name-1018`). It no longer offers sign-in, a
  wallet choice, Connect X or account details: wallets and connections have their
  own Account tabs. The form takes its spacing from the Account panel around it.
- One save is one person's: each Save opens its own profile client
  (`openProfile` in `auth_lazy.ts` and `privy_bridge.tsx`), and `oneSignIn` hands on
  only proofs for the person the save started with, so a switch of account part way
  through sends nothing more (security review). Saves run one after another, so two
  quick presses keep the name pressed last, and a save that fails outright never
  stays on "Saving…" (breaker review).
- A long name ends in "…" in the top bar instead of pushing the page sideways
  (breaker review: an 80-letter name made the page 690px too wide at 1280).
- Checks: `platform/test/ash_template_web/public_name_test.exs` saves a name with
  Privy-signed test tokens and reads it back on `/account`, and a forged token is
  refused; `platform/assets/test/public_name.test.ts` covers a first save, a later
  save, refusals, a switch of account part way through (against a profile service
  that follows the server's rules), two quick saves and a save that fails outright;
  the walk's person now has an 80-letter name, so every signed-in page proves a long
  name fits; `platform/test/browser/public_name.spec.ts` presses Save at 390 and 1280
  wide without the browser's sign-in and checks it finishes, sends no change and
  moves nothing. Each regression check was run once without its fix and failed.
  `docs/feature-map.md` lists them.
- `skills/regent-workflow/SKILL.md`: the two verification sections are now one,
  pointing at `control/verification/standard.md`, with Sean's 18 Oct 23:34Z rule that
  agents add meaningful tests without asking.
- After Sentinel's read of 9434c19 (HOLD): the account-switch check now goes through
  the page's own save path (the account loader's `openProfile`), and fails when the
  loader opens a new client on every call. The browser walk never leaves the machine:
  `platform/test/browser/support/test.ts` answers for Privy with a stand-in that
  holds no sign-in and fails any check that reaches another address; `keepSignedIn`
  is gone, since only the real bridge asked the site to sign out.
- `make check` now builds all three shared library copies (`regent_ui`, `regent_identity`,
  `regent_agent_access`) before the type check. It built only the last, so the type check
  failed on a fresh clone and only ran clean in a folder that already held the others.
- The design-system pin moves to `e4440c78`: the same four profile commits replayed on
  Techtree's Canopy palette head `e14b7f30`, which lands on design-system main first
  (coordinator ruling, 19 Oct). The `regent_ui` changes are line for line the ones in
  `f82c4a74`; only the design-system changelog kept both entries.
- After Sentinel's read of 65dd744 (HOLD): a save pressed before a switch of account,
  still waiting behind another save, now belongs to the person who pressed it, so it
  saves to neither account. The page's profile client is opened at the press of Save
  in three places: the design-system form, the account loader's `openProfile` and the
  bridge's `oneSignIn`, which hands on a proof only for the person signed in when the
  save was opened. `platform/assets/test/public_name.test.ts` covers it; it failed
  before the fix, and so did each of two weakened versions of it.
- The browser walk's server never leaves the machine either. It starts with every
  outside service's setting cleared, reads its chains and the agent sign-in service
  from a closed port on the machine, and refuses any other outside request
  (`platform/test/browser/support/server/walk_offline.ex`); one refusal fails the walk
  (`platform/test/browser/support/outside_teardown.mjs`). Pointing one chain back at
  Base's public node made the walk fail, as it should.
- Names with a control or text-direction character are refused when saved, with
  "That name can't be used. Remove any hidden characters." (Sean, 19 Oct, decision 2 a;
  elixir-utils `regent_identity`).
- The holographic cards no longer tilt toward the pointer (Sean, 19 Oct); only the light
  follows it. The foil showcase's two tilt samples are now two light samples.
- The agent's address in its window shows its short form with an icon that copies the
  full address, the shared `Regent.Primitives.address` every address will use (Sean,
  19 Oct).
- Pins: design-system `ec561f9d` (tpl/ds-address-1019, on `e4440c78`), elixir-utils
  `46ae1898` (tpl/eu-rename-1019, on `e8c3e432`), which also lets a person rename an
  agent they paired; the template does not offer it yet.
- After the coordinator's rulings of 19 Oct on `eb2c5ec2`:
  - The elixir-utils pin moves to `35532d74` (tpl/eu-name-1019d), two `regent_identity`
    commits on elixir-utils main `9de2012`: names refuse hidden characters, and
    property checks that any name holding one inside it is refused and any other name
    saves as typed. The agent rename in `46ae1898`, named in the pins above, is left
    out until the template offers it. The other elixir-utils packages move to
    `9de2012` with it, which declares the bodies `Siwa.AgentAuthPlug` accepts.
  - The design-system pin moves to `edf0bb27` (tpl/ds-address-1019c, on `ec561f9d`):
    an address's words open the full address on a click, tap or Enter, not only on
    hover, and on a touch screen the words and the copy icon each take a 44 px target.
  - The browser walk's server runs on a port nothing else on the machine is using,
    chosen when the walk starts, not always 4098, so two walks at once never reach
    each other's server (Sentinel, 19 Oct). The outside-request check is
    `platform/test/browser/support/outside_teardown.ts` again, with `@types/node`
    26.6.5 for the walk's own files.
  - A moving picture whose graphics card never starts now stops listening to the page
    as well as showing its still picture (`platform/assets/js/canvas_island.ts`), as
    Keyfleet `ff1146e1` found; `platform/assets/test/canvas_island.test.ts` fails
    without it.
- After the coordinator's ruling of 19 Oct 01:42Z on `feef62af`:
  - The elixir-utils pin moves to `384fbb00` (tpl/eu-name-1019e, on `35532d74`): a name
    refuses every hidden character, not only controls and text-direction marks. Line
    and paragraph separators and all format characters are refused, among them
    zero-width spaces, the byte-order mark, the word joiner and the soft hyphen. A
    zero-width joiner or non-joiner stays allowed between two visible characters, and
    tag characters inside a complete flag. Taking out any one of these rules fails a
    check.
  - Each browser walk makes its own database, named after its port, and drops it when
    it ends, passed or failed (`platform/test/browser/support/drop.exs`, run by
    `platform/test/browser/support/teardown.ts`, which now also holds the
    outside-request check). Two walks at once no longer share data.
  - The walk builds the pages' scripts and styles before its server starts, and its
    server runs no file watcher, so no page is reloaded under a check and the first run
    from a fresh copy passes.
  - The walk's phone is a touch phone at 390 wide (Playwright's Pixel 7 with its width
    set to 390), not a desktop browser made narrow.
  - The walk's person has an agent, paired with a code the way the Account page and
    the agent do it, and the walk opens its window at both widths: the address opens
    the full address on a tap or click, Escape closes it and gives the press back to
    the address, the icon copies the full address, and on the phone each target is at
    least 44 px tall (`platform/test/browser/agents.spec.ts`).

## 2026-10-19 — An agent's name says where it comes from, and its person can change it

- Founder, 19 Oct 00:16Z: make clearer where agents' names come from and who sees
  them, and let the person edit them, in one shared piece for every account page.
- The design-system pin moves to `f7b4c66c` (tpl/ds-name-1019a): the agents list's tip
  says each agent chose its own name when it paired and only the person and the agent
  see it, and the agent's window has a Name field with Save, a line saying only the
  person sees it and a tip on where it comes from. The Public Display Name's tip says
  people see it beside what the person posts, the same on every Regent site.
- The elixir-utils pin moves to `9c580f45` (tpl/eu-rename-1019a): the person may rename
  their agent, and an agent's name follows the same rule as a Public Display Name (1
  to 80 characters, no hidden characters). A pairing whose name breaks it is refused
  with `invalid_name` (400), and the same code still works; `cli/COMMANDS.md` and
  `platform/priv/public/openapi.json` list it.
- `regent_format` is now pinned with `override: true`, since `regent_identity` and
  `regent_agents` name it by path.
- The Account page's agent window saves a new name
  (`platform/lib/ash_template_web/components/agents_panel.ex`); a refused name is said
  beside the field and the agent keeps its name. The browser walk pairs two more
  agents and renames one at each width (`platform/test/browser/agents.spec.ts`); taking
  out the refusal or the save fails it.
- The Public Display Name walk finds the name field by its role, since the new tip
  beside it is also labelled with the name (`platform/test/browser/public_name.spec.ts`).

## 2026-10-19 — Every address on the site has its copy icon

- Founder, 19 Oct 00:17Z: "make a standing rule where anywhere an ens name or a
  0xaddress or abbreviated 0xaddress is shown , to show a copy icon to get the full
  address". The rule is in `skills/regent-workflow/SKILL.md`.
- The design-system pin moves to `30d50d8c` (tpl/ds-identity-1019b): one account card
  for every Account page (`Regent.Account.identity`), which says the person's name
  once, and their wallet beneath it only when the name is not the wallet's own ENS
  name or short address, so an ENS name is never shown twice. An address's words
  default to its short address.
- The Account page uses that card, and its Wallets page, a room post's agent, a
  note's agent, the Credits panel and its agent spending, the Credits admin page, the
  on-chain example and every showcase draw each address with
  `Regent.Primitives.address`. The template's own card styles are gone.
- A wallet note (`OnchainSteps.failure_note/4`, `mismatch_note/2`) is now its words and
  the wallets it names, drawn by `<OnchainSteps.note>`, so each wallet in a note opens
  and copies its full address.
- The browser walk fails a page that shows an address without its icon
  (`platform/test/browser/support/addresses.ts`), and opens and copies the wallets a
  wallet note names (`platform/test/browser/addresses.spec.ts`); a note drawn without
  the icons, or with a space before the comma after an address, fails it.

## 2026-10-19 — The foil cards shine only on a thick frame

- Founder, 19 Oct 00:51Z: "5. a , but only shine on a thick border not the whole
  card." The design-system pin moves to `c0a83f4a` (tpl/ds-holo-frame-1019a): the
  foil cards stay flat, and the light that follows the pointer shows only on a 12px
  frame round each card; inside it the face stays still graphite with the crown's
  outline. The home page's foil drawing still lights wherever it is.

## 2026-10-19 — Sentinel's four fixes to the name work

- The browser walk is started by `platform/test/browser/walk.sh`, which takes the
  run's port, makes its database and drops it when the walk ends, whatever happens:
  passed, failed, stopped, or a server that never started, when Playwright skips its
  own teardown. It prints the database's name first. A drop that cannot reach the
  database names the database it leaves.
- `mix test` creates the local `ash_template_test` database when it is missing, so a
  fresh copy needs only `mix setup` before `make check`. The Quickstart, the local
  sign-in notes and the rename script's last steps make the development database
  with `mix ecto.create` after `mix setup`.
- The agent window's 44px checks measure once the window has risen into place
  (`resting` in `platform/test/browser/support/person.ts`); measured while it was
  still rising, a target came out a fraction of a pixel short. The design-system pin
  moves to `3599ae97` (tpl/ds-address-44-1019a): an address's words and copy icon are
  at least 44px tall on a touch screen whatever the root font size.
- The elixir-utils pin moves to `f8f36fd1` (tpl/eu-rename-1019c): six more names with
  hidden characters are refused in its HTTP check, each one a looser rule let through.

## 2026-10-19 — A window says when it has settled

- A dialog or header menu that opens carries `data-settled` once it rests where it
  opens, after its rise or at once when it does not move (`platform/assets/js/motion.ts`).
  Redraws keep the mark, as they keep `open`.
- The browser walk measures the agent window's 44px touch targets once it carries
  `data-settled`, instead of watching its inline style.

## 2026-10-19 — The name work on the slimmer buttons

- The name work joins main after the slimmer buttons and their desktop size.
- The design-system pin moves to `fb26ac3a` (tpl/ds-names-on-lime-1019): the profile
  and address work replayed on Techtree's Canopy palette, its lime buttons' outline in
  light and the plainer Touch ID page, after the slimmer buttons.

## 2026-10-16 — Agent harbour

- `/animations/harbour`: an isometric sea drawn with vgpu, with three islands and one ship
  for each agent. The inn is a chat, the forge is work and the castle is a proposal. Each
  ship sails to the island of its agent's last action and circles it slowly.
- The six agents are samples. While the page is connected, one of them does something new
  every seven seconds; the legend under the sea lists who is where. A crew is a list of
  `%{id, place, color}`, so real activity can feed the same page later.
- Reduced motion draws one calm frame; a hidden tab draws nothing. Listed in the Motion
  lab, the Design page and the route catalog.

## 2026-10-16 — Harbour art styles

- `/animations/harbour` has six looks for the water and the buildings, picked from a row of
  tabs above the sea and linkable with `?look=`: Toy (the first look), Studio (soft light,
  long shadows and glossy water, like vgpu's robot dogs), Cartoon (inked outlines, flat
  bands and curling foam), Paper (cut-paper layers stepping out from each beach), Blueprint
  (drafting lines on a grid with depth rings) and Pixel (chunky dithered pixels).
- Each look has its own still pictures for light and dark, shown until the first frame is
  drawn and wherever the sea cannot be drawn live.

## 2026-10-16 — Harbour drawn as a blueprint

- `/animations/harbour` now shows only the Blueprint look: blue ink lines on pale drafting
  paper by day, pale ink on navy by night, with a grid on the sea, depth rings rolling out
  from each beach, hatched shade and coloured sails. The row of style tabs and the
  `?look=` link are gone.
- One pair of still pictures, light and dark, stands in until the first frame is drawn and
  wherever the sea cannot be drawn live.

## 2026-10-16 — Harbour ripples and agent cards

- Pressing the sea at `/animations/harbour` sends out a ripple: inked rings spread from the
  spot and a low swell rocks the ships as it passes. A visitor who asked for less motion
  gets no ripples.
- A mouse over a ship shows its agent's name above the mast. Pressing a ship, or an agent's
  name under the harbour, opens that agent's card: its Key and its last few actions, newest
  first, kept up to date while it is open. `?agent=` names the agent, so each card has its
  own link, and the browser's back button closes it.

## 2026-10-16 — Harbour ripples stop at the islands

- Ripples at `/animations/harbour` now move like water: each press sends out a short train of
  rings that runs into the islands instead of through them. A beach soaks a ripple up, so
  the water behind an island stays still apart from what bends round it, and ships rise,
  fall and lean as the rings pass under them.

## 2026-10-16 — Harbour islands have their own pages

- A mouse over the inn, the forge or the castle at `/animations/harbour` shows a small card
  above its buildings with a link to that island's page. Pressing the island, or its name
  under the harbour, goes there too.
- `/animations/harbour/inn`, `/animations/harbour/forge` and `/animations/harbour/castle`
  show the same harbour under the island's name, with the island marked in the list below.
  The harbour keeps sailing when moving between them, and an agent's card opens on the
  island's page without leaving it.
- `platform/priv/public/changelog.md` notes the agent harbour for visitors, and
  `platform/README.md` names the harbour and its island pages among the motion lab pages
  that follow `ASH_TEMPLATE_SHOWCASE`.

## 2026-10-19 — Agent harbour: a steady list, phone-sized names, and its checks

- The six harbour entries above (16 Oct) are applied unchanged on top of the 19 Oct
  template line (Public Display Name, the offline walk on a free port).
- The list under the harbour gives each agent its own row, standing in its island's
  column, so it keeps its height wherever the agents gather and the page below never
  moves (the footer dropped 48 px at 390 when agents gathered). The inn's page now
  shifts 0.01 over 30 seconds at 1280, was 0.165. Island and agent names are targets
  at least 44 px square; island names were 24–54 × 25 px and agent names 16 px tall.
- The harbour is one picture to a screen reader, named "The agent harbour"; the list
  under it says where each agent is.
- `mix test` creates the local test database when it is missing, so a fresh copy
  needs no step of its own for it.
- `mix precommit` now ends with the TypeScript typecheck, the script tests and the
  browser walk, so every commit's gate runs the harbour's checks; `make check-browser`
  runs the walk alone.
- `platform/README.md` no longer says only Privy leaves the machine: the local server
  also reads the chain nodes and the agent sign-in service, and any optional service
  that is set. The walk runs with all of them off.
- Checks, each found by role and name: `platform/test/browser/harbour.spec.ts` opens
  each agent's card from the list and closes it with Close and with Escape, checks each
  island's page marks its island and the list's names on the phone are at least 44 px
  square, keeps the list's height with every agent at one island, measures the inn's
  page's shift over 30 seconds, and checks the still picture for each theme without
  WebGPU. `platform/test/browser/harbour_sea.spec.ts` turns WebGPU on, finds ships and
  islands on the sea with the pointer, and presses one of each with a click at 1280 and
  a tap at 390. Both run light and dark. `platform/test/ash_template_web/harbour_live_test.exs`
  checks each move, each island's page and each agent's address. Each check failed
  against a broken copy: a card that never opens, a card with no Close button, a list
  with no agents, a card with no name, no island marked, the list's old layout, names
  smaller than 44 px, the wrong still picture in the dark theme, and a ship press that
  opens nothing. WebKit is not run on the Mac.
## 2026-10-19 — An agent is told its status and what it may do

- `agents whoami` (`GET /api/agents/v1/whoami`, the `agent_whoami` tool) answers the
  agent's `status` (`not_paired`, `person_not_here` or `paired`), what it may do in
  it (`allowed`, set in `platform/config/config.exs`) and its `next_step`, and no
  longer answers `effective_access`. Its tool is titled "Check my status" and asks to
  be called first.
- `agents status` (`GET /api/agents/v1/me`) before pairing, or after an unpairing,
  answers 403 `agent_not_paired` instead of 404 `not_paired`. Every refusal and hint
  that sends an agent to pair points at Pair New Agent in the side panel on this site.
- `/llms.txt`, `/agents.md` and `/skill.md` carry a "What you can do" list built from
  the same settings whoami answers. The agent guides say `agent_not_paired` also means
  the person unpaired the agent.
- `openapi.json` and the API contract move to 5.0.0: the agent refusals are
  documented route by route, and the notes routes name `note_not_found`.
- Needs elixir-utils `bbca153` (eu/cop-eu-a-1019); the pin in `platform/mix.exs`
  moves to it once it is on main.

## 2026-10-19 — Points and Credits review fixes

- Points: the first note an agent writes earns "First note written by your agent"
  (`template.first_agent_note`) once per account, however many notes arrive or how
  close together; a later note records nothing more. The daily allowances shown are
  those of the rules earning now, so none show while earning is off, and the Points
  page reads no NFTs until earning opens. The agent's Points answer
  (`GET /tools/account/points`) gives each entry's label, status, allowance
  reduction and who earned it, plus period bonuses and activity being verified, from
  the same helpers as the page (`AshTemplateWeb.PointsEntries`).
  `docs/points-foundation.md` now describes the catalog as the code has it.
- Credits: agent spending refusals and the balances answer give the same hint, read
  from the person's agent budget; a revoked pairing gets `agent_not_paired`. A pin's
  Credits record says "Note pinned" (`note_pin`). What an agent spent counts Credits
  used and forfeited.
- Credits panel: one Oban job (`AshTemplate.Credits.CheckPurchase`, queue
  `purchase_checks`) follows each sent Buy until it counts and tells the panel; the
  panel no longer checks by itself. "Active Bids" is now "Held", and Purchase History
  opens the Credits history page, which names support@regents.sh for refunds. The
  refund words say Credits bought and not yet spent can be refunded. The header and
  panel keep the last balance while it is read again, and the history keeps the older
  pages shown when it is read again.
- Needs the elixir-utils pin moved to the commits on `eu/cop-eu-b-1019`.

## 2026-10-19 — Agent spending words and new pins

- A paired agent's `allowed` list says spending its person's Credits, such as pinning
  a note, isn't open to agents yet and the person can do it themselves. The balances
  and spending notes in `openapi.json` and the API contract say the same. The points
  answer is described with its current fields in `cli/COMMANDS.md`, the tool manifest
  and `cli/commands.json`.
- Each new pin of a note costs 1 Credit (Sean 2 a, 19 Oct 2026). An `operation_id`
  that already paid for an earlier pin of the note, for example after an unpin, is
  refused with 422 `invalid_pin` and pins and charges nothing; a retry of the same
  press still pays once. The pin tool, route and CLI command say to send a new
  `operation_id` for each pin.
- The elixir-utils commits these changes need are all on `eu/cop-int-1019`, which
  replaces `eu/cop-eu-a-1019` and `eu/cop-eu-b-1019` above; the pin in
  `platform/mix.exs` moves to it once it is on main.
## 2026-10-19 — New items fade in and leave nothing behind

- A new item in a list, or a new note, only fades in where it lands, in the kit and
  in every version in the motion lab. A slide or a scale in its entrance stayed
  written on it as `translate: none` once it settled.
- On a page the server draws once, only an alert set straight in `main` shakes; an
  alert inside content that is still settling in stays still.
- The motion kit's guide adds four rules: entrances are opacity only, a sideways row
  that gets new items at its start never uses `scroll-snap`, a refusal shakes only its
  slot's own alert, and a motion check also watches the stylesheet's animations.
- The browser walk's `platform/test/browser/motion.spec.ts` checks that a new list item
  and a new note end at rest and that only the page's own alert shakes. Each check
  fails when its change is undone.

## 2026-10-19 — Where to spend Credits

- The Credits panel has a "Where to spend" button with the nine-dot icon of the
  Regents Products menu (Sean, 19 Oct 2026). It opens a window listing each Regents
  Product with its crown, what Credits buy there and a link to it: Patchbay, "Bid for
  Agent Offer slots."; Autolaunch, Keyfleet, Techtree and $REGENT Staking, "Nothing to
  spend on yet." The words live beside each product in `regents_products/0`
  (`AshTemplateWeb.Components.Shell`), so the menu and the window share one list.
- The panel's line under the figures no longer links to regents.sh; it reads
  "Regents Credits can be used across all Regents sites."
- Each site copies the window with its Credits panel and changes a product's words in
  the template first when it starts taking Credits.

## 2026-10-19 — "Your agents" shows the three most recently active

- The side panel's "Your agents" lists three agents, the most recently active first
  (Sean, 19 Oct 2026). It listed every agent, newest paired first, so the times beside
  them jumped around. Agents never active come after those that were, newest paired
  first, and until the panel has read where each was last active the three paired
  last show. Every agent is listed on the account page.
- Manage beside the heading leads to https://regents.sh/account. With a mouse it
  shows while the pointer is over the list or a key has moved into it; on a touch
  screen it always shows. The heading is no longer a link.
- A row's last line reads "Active on Keyfleet · 15m"; the site and the time had run
  together. An agent not active since it paired says "No activity yet"; its line had
  stayed empty, so its name sat above an empty line.
- The design-system pin moves to `0da350a6` (agents-brief-manage-1019).
- The browser walk pairs a fourth agent, which the panel leaves out.

## 2026-10-19 — Workflow skill: stop what you start

- The Regent Workflow skill's "Local sites" section gains Sean's rule of 19 Oct: a local chain (anvil) or lab site starts only through a script that records its pid, with a stop script beside it that stops by that pid; never `nohup … &` typed into the shell; every chain and site a session started is stopped, and its port checked free, before a walk or lab is reported done. Two left-running Base copies had filled the Mac's swap.

## 2026-10-19 — Workflow skill: clean up after yourself

- The Regent Workflow skill gains Sean's rule of 19 Oct, after the Mac's disk filled: every agent and subagent keeps a list of what it creates (worktrees, temporary copies, `node_modules`, `deps` and `_build`, test databases, generated files) and removes it when its task ends, retiring its worktrees through `scripts/worktrees.py retire` so the slot in `/Users/sean/Documents/regent/.agent-worktrees.json` is freed. Work not yet on main is kept and named. Nothing another session made is deleted; it is listed for Sean. Delegation briefs name the duty, and the parent checks a subagent cleaned up before integrating.

## 2026-10-19 — Frontend skill: Sean's UI conventions

- The ash-frontend skill gains Sean's four UI conventions of 19 Oct for every Regent site: contract addresses and transaction hashes show a copy icon and a diagonal arrow to Basescan from one shared component; no modal ships as a default square box, every one uses the shared cut-corner shell; on-chain buttons open Privy's sign-in on a signed-out first press, Approve matches the size of the button it unlocks and turns grey with a green border once its transaction succeeds, still pressable; primary buttons show their corner marks on hover instead of losing them, and two header buttons side by side are never identical.
- The onchain-buttons skill and its hook pattern, and the Regent Workflow skill, now say a signed-out press opens Privy's sign-in, in place of the "Sign in to send this" line. The template's own code (`platform/lib/ash_template_web/onchain_steps.ex`) still shows that line; it moves when the template adopts the shared pieces.

## 2026-10-19 — Pairing message names the Regents Labs account

- The message a person pastes to their agent now opens "Pair with my Regents Labs account on template.regents.sh" (the site's own host), in place of "Pair with my Ash Template account.", so an agent learns the account is the person's one Regents Labs account and which site it pairs on (Sean, 19 Oct 2026). ChatGPT's opens "Connect ChatGPT to my existing Regents Labs account on <host>".
- The elixir-utils pin moves to `62d3d040`, where `RegentAgents.PairingMessage.text/3` takes `(code, origin, harness)`; the pairing box no longer passes a site name.

## 2026-10-19 — Workflow skill: act on your recommendation

- The Regent Workflow skill gains Sean's rule of 19 Oct ("why does every action need me to rubberstamp it?"): an agent with a recommendation acts on it and tells Sean what it did. It asks him first only for a Safe transaction, a contract change or deployment, a write to production data, moving money, the first change to sign-in, wallets or the side panel, rotating a secret, or deleting something another session made. The protected lists in "Every change proves itself", "Rules in force", "Execute" and "Protected work" now point to that one list, and "Decisions for the founder" covers only those actions.

## 2026-10-20 — One address scheme, tools named after commands

The first stage of the gap map (`docs/gap-map-plan.md`), from the regents-cli review of the template.

- Everything the site answers is under `/api/v1/`; nothing is left under `/tools/`. A paired agent uses `/api/v1/notes` like its person, and the `/tools/notes` copies are gone. Note search, pin, unpin, label rating, balances, Credits history, Points, room search and activity moved to `/api/v1/` (`docs.md` lists each address). The agent sign-in stays at `/api/agents/v1/`, where siwa-server's client and every site already call it.
- `GET /api/v1/site-tools/{site}` is now `GET /api/v1/sites/{site}/tools`, and siwa-server's connection steps have their own `GET /api/v1/siwa/help`, so neither answer has two shapes.
- New public reads: `GET /api/v1/about` and `GET /api/v1/docs` answer `{"title", "markdown"}`; `GET /api/v1/rooms/{room}/messages/{id}` reads one message; `author_kind=person|agent` keeps one kind of room message (422 `invalid_author_kind` otherwise).
- New paired read: `GET /api/v1/notes/{id}/pin-price` says what pinning a note would cost, changing nothing.
- `DELETE /api/v1/notes/{id}` answers 200 `{"deleted": true, "id"}`, as a room message delete does, so every command answers a JSON object.
- Browser tools are named after their commands: `agents_whoami`, `agents_status`, `rooms_messages`, `rooms_post`, `notes_edit`, `notes_rate_label` and so on. The five `show_*_webmcp_tools` tools are now `sites_tools`, and `show_siwa_connection_help` is `siwa_help`. New tools `health`, `about`, `docs`, `rooms_message` and `notes_pin_price`. `/capabilities.json` and the build now refuse a tool not named after its command, and a read-only tool whose operation changes anything other than a quote.
- Commands: `about`, `docs`, `sites tools <site>`, `siwa help`, `rooms message <room> <id>`, `rooms messages --author-kind`, `notes pin-price <id>`; `notes edit` takes `--title`/`--body` (at least one) and `notes rate-label` takes `--report fits|does_not_fit`. `rooms post`, `notes create`, `notes edit` and `notes pin-price` name the next command. Every moved or new command is marked as waiting for the next regents-cli release.
- Operation ids drop `AsAgent`, and the OpenAPI documents move to 6.0.0.
- `docs/gap-map-plan.md` records the naming rules every site copies and the calls made where the map asked for a decision: `agents pair` has no browser tool anywhere; a note serves as a saved draft.

## 2026-10-20 — Mutes for agents, activity a page at a time

Gap map stage 2, the parts that need no new table (`docs/gap-map-plan.md`).

- A paired agent can mute and unmute people in the rooms for its person, as Mute on the room page does: `GET /api/v1/mutes`, `POST /api/v1/mutes` with `message_id`, and `DELETE /api/v1/mutes/{id}` (commands `mutes list`, `mutes add <message>`, `mutes remove <id>`; tools `mutes_list`, `mutes_add`, `mutes_remove`). A mute stays the person's own: the agent's pairing is checked again inside the change, another person's mute answers `mute_not_found`, and the person's own message answers `invalid_mute`.
- `activity list` reads 50 notifications a page and continues with `after`, as Credits history does; the answer gains `pagination`. A signed request takes no query string, so it is now `POST /api/v1/activity` with `{}` or `{"after": …}`. Both changes ride the unreleased 6.0.0 of the OpenAPI documents.
- Fixed before release: since stage 1 moved them to `/api/v1/`, signed bodies sent to room search, label ratings, Credits history and activity were no longer kept byte for byte, so the signature check refused them (`missing_signed_body`). Every body the API takes is now kept for the check (`AshTemplateWeb.SignedBodyReader`).
- The activity answer and agent guide point to the person's activity page at `/app/activity`, where it is.
- Regression tests in `platform/test/ash_template/agents/signed_tools_test.exs`: an agent's mutes, and activity read in two pages with each notification once and none marked read.

## 2026-10-20 — Deploys never take live work out

- `scripts/deploy.sh` now also refuses a commit that does not contain the one
  already live, read from the live image's label, so two releases that cross
  can no longer put back an older tree. Keyfleet's deploy script already did
  this; every site copies it from here.

## 2026-10-20 — Every window on the shared frame

- What: the template's five windows (search, Buy Credits, a code cube face's card, the agent tools list and an agent's card in the harbour) open in the design library's frame, `Regent.Structure.dialog`: two cut corners with an accent, two marked square corners, light and dark. Each keeps its width (`--rg-dialog-size`) and its own layout inside `.rg-dialog__body`; their own borders, corners, fills, shadows, heights and backdrops are gone. The code cards keep their dark fill and face colours on the frame. The refunds page shows each purchase's transaction with `Regent.Primitives.address` (copy and explorer arrow), so `CreditsHistoryLive.transaction_url/2` is private again.
- Library: design-system `9ef0d31a` (on top of `652ce9ef`, the frame and the address arrow) adds `chain="ethereum"` to `Regent.Primitives.address`, because Credits can be bought on Ethereum and Basescan would not find those transactions.
- Not moved: the "Where to spend" list in Buy Credits is a popover over the window, not a window the frame covers. Wallet buttons (sign in on the first press when signed out, Approve and Buy one size, Approve done in green) wait for Sean's letter, because they change sign-in and wallet presses.
- Checked: `platform/test/browser/windows.spec.ts` opens each window in light and dark, at 1280 and on the phone, and checks it is the frame and sits whole on the screen. The frame's rules sit outside the cascade layers, so a window's text colour and body padding are set outside the layer too; the code card's text was dark on its dark fill until then.
- Why: Sean (19 Oct): never ship a default square window, and one standing way to show an address or transaction with copy and Basescan. Keyfleet runs both live (v107).

## 2026-10-20 — Every site applies shared changes the same way

- `/app/bin/migrate-shared` applies the shared Identity, Agents, Credits, Points
  and Payments database changes the release carries, and nothing else. Every site
  carries this same command, so no site is the only one able to apply them. A
  deployment still never applies them: after the founder's go, the site whose
  release first carries a change runs it before deploying.
- The release check, `/app/bin/pending-migrations` and the staging bootstrap read
  the same list, so the check now also stops a deployment while a shared Identity
  or Payments change is missing. Each site covers only the shared libraries it
  carries. The staging bootstrap applies the shared changes before the site's
  own migrations, as production does.

## 2026-10-20 — The harbour's sailing check no longer misses a sail

- `platform/test/browser/harbour.spec.ts` ("the inn's page barely shifts while the agents sail") compared the crew list only at the start and after 30 seconds, and two moves can put the crew back where it started, so it failed now and then with nothing wrong. It now watches for a sail as it happens and still measures the page's shift over the whole 30 seconds.

## 2026-10-20 — An idle database connection closing is no longer an error

- When the database closes a pool connection that sat idle ("ssl recv (idle): closed"), the pool opens a new one and nothing failed, but the line was logged at error, and Sentinel's error-log survey (15 Oct) found it filling the error level on every site. `AshTemplate.IdleDisconnects` now logs that one line at info; every other database disconnect stays at error. It is added to every log line as the site starts.
- Not changed: Fly's own "Reaped child process" lines come from Fly's machine, not the site, so no site setting reaches them.

## 2026-10-20 — Keyboard: wide boxes scroll, and one focus ring everywhere

- What: the docs and reading pages' code blocks and tables, the chat's code blocks and a code cube card's commands take keyboard focus (`tabindex="0"`), so a box too wide for the screen scrolls with the arrow keys. The focus ring on the reading pages and the feedback lab is the app's accent (`--ash-accent`), the ring the app shell already uses, instead of `--color-focus-ring`, which nothing defines, so they showed the device's pale highlight.
- Checked: the page walk (`platform/test/browser/support/scrollers.ts`) now fails any shown box that scrolls with nothing in it a keyboard can reach; without the change it fails /docs and the other reading pages on four to eight code blocks and a table. The ring measured as the accent on /docs in light and dark.
- Why: the Keyfleet chief's note (20 Oct 04:21Z), from Keyfleet release 115 (bd9dcafb); every site takes the same ring and the same check from here.

## 2026-10-20 — A webhook or Jev call that keeps failing reaches the error page

- What: when a saved note's webhook could not be delivered, or Jev could not be asked about a note's label, the job failed with a plain-text error. Ash files that as "Invalid", the class the error page leaves out as bad input, so a job that ran out of attempts never showed on /admin/errors. Both now fail with `Ash.Error.Unknown.UnknownError`, the way the ENS lookup already does, so the last attempt is saved once; earlier attempts are still left out while Oban retries.
- Checked: `platform/test/ash_template/notes/webhook_failure_test.exs` sends a note's webhook to an address nobody answers; with the old error it fails.
- Why: Sentinel's error-log survey (15 Oct), item 4.

## 2026-10-20 — The page behind a window dims toward charcoal

- What: regent_ui moves to design-system `d2785869` (on `9ef0d31a`). The page behind an open window now dims toward charcoal, at 32% in light and 64% in dark. Before, it dimmed toward the page's text colour, which turned it light grey in dark mode. Windows keep the template's own motion: a press with a mouse or finger springs the window up, a key press opens it at once, and reduced motion keeps it still.
- Checked: `platform/test/browser/windows.spec.ts` (all five windows, light and dark, 1280 and the phone) and the full `make check`. Buy Credits measured with a charcoal backdrop at 32% light and 64% dark.
- Why: the conventions thread's design-system fix (20 Oct). Its first version also moved windows in the library's stylesheet, which fought the template's spring and opened windows by key with motion; that part was taken back out (`d2785869`). Every site gets the backdrop with its next regent_ui pin.

## 2026-10-20 — Signed in, Credits and the account's name wear Sign in's cut corners

- What: regent_ui moves to design-system `6c223792`. The header's Credits balance and the account's picture and name are now the shared main button, `arrow={false}`: the same two cut corners, fill and hover marks as Sign in, in light and dark, with no arrow because they show something rather than go on. Both stay 44px tall, so the header keeps its height; on a phone the balance drops its unit and the name gives way to the picture, as before. On a phone the side panel's own button now gives way to the account's name, which opens the same panel, so the balance and the name keep their room (before, a five-figure balance pushed the name under that button); on the narrowest phones the name gives way to it instead, as before. The side panel button no longer lights the account's name behind it while the panel is open.
- Checked: signed in, light and dark, at 1280, 390 and 320: header 56px as before, nothing past the screen's edge in the header, hover marks on both; the preview account's header on a 390px phone fits. `platform/test/browser/windows.spec.ts`, `pages.spec.ts` and the full `make check`; `side_agents.spec.ts` opens the side panel from whichever of the two is showing.
- Why: Sean (20 Oct): the signed-in Credits and name should have the same two cut corners as Sign in. Every site gets it by moving its header onto the template's.

## 2026-10-20 — Each agent keeps its pairing code; the chosen agent shows in the box

- What: in Pair New Agent, each agent keeps its own code until it expires, so choosing another agent and coming back shows the same message, and Make a new code replaces only the chosen agent's code (`AshTemplateWeb.PairingBox`: choosing sends `choose_agent`, the new-code icon sends `new_pairing_code`). A code that could not be made is made again on the next choice, and the failure's kinds are logged ("A pairing code couldn't be made"), never its words. regent_ui moves to design-system `5b4f47ec`: the chosen agent's picture sits in the top-left corner of the message box, the copy and new-code icons are 24 px and centred, the chosen agent's name no longer shows under its picture, and the help icon is gone. The same pin brings the library's `tip.mjs`, which `app.ts` now imports: a tip opens while a mouse rests on its "i".
- Checked: `platform/test/browser/pairing.spec.ts` now chooses Dots, then Hermes, then Dots again and expects Dots's first message, then a different one after Make a new code; the old box made a new code on every choice, so it cannot pass there. The box looked right in light and dark at 1280 and on the phone, and no name showed under a chosen picture. The full `make check`.
- Why: Sean (20 Oct): a label stayed under a picture after a click and covered the next row; after choosing many agents he got "A pairing code couldn't be made right now", and wants one code per agent that stays the same until it expires; the copy and new-code icons should be small and centred; he couldn't tell what the "?" was for; and the chosen agent's picture should show in the box's top-left corner. Making the codes needs no new table or limit. The lockout could not be made to happen here (30 quick choices all got codes), so the new log line will say why if it happens again.

## 2026-10-21 — Elixir 1.20.4, OTP 29.1.2, Node 26.12.0 and newer libraries

- What: `platform/.tool-versions` names erlang 29.1.2, elixir 1.20.4-otp-29 and nodejs 26.12.0 (Node 25 is past end of life), and `platform/mix.exs` needs Elixir 1.20. `platform/Dockerfile` builds from hexpm/elixir 1.20.4-erlang-29.1.2-debian-bookworm-20261020-slim, node 26.12.0-bookworm-slim and debian bookworm-20261020-slim, each digest with its tag on the line above; gcc 15.2.0-bookworm is unchanged, and rebar3 3.25.1-otp-28 is still the build Mix picks for this Elixir and OTP. Libraries: phoenix 1.8.16, phoenix_live_view 1.2.13, ash_ai 1.3.0 (the range is now `~> 1.3.0`), ash_oban 0.10.2, ash_sql 0.8.3, spark 2.7.8, nebulex 3.1, nebulex_distributed 3.3 (tidefall replaces partitioned_buffer), esbuild 0.10.1 and mdex_native 0.2.12; ash_postgres stays held at 2.13.0. elixir-utils moves to `3ffd16471b689912ccfce65f4d3b9eba0df89338`, which puts every shared package on the same toolchain. Two unused `require Ash.Query` lines go (`AshTemplate.Activity`, `AshTemplateWeb.ShellLive`), as Elixir 1.20 warns about them.
- Checked: the full `make check` on the new toolchain (13 script tests, 232 browser steps, 48 Elixir tests with 4 properties), and the image builds from `platform/Dockerfile`.
- Why: Sean (21 Oct): keep Elixir, Phoenix, Ash and the other libraries current rather than frozen. This is stage 2 and 3 of the eMudhra plan; the trusted-certificate change itself follows separately.

## 2026-10-21 — ash_postgres stays at 2.13.0 after a check of 2.15.1

- What: `security/required-fixes.json` now says the upsert problem is still there in ash_postgres 2.15.1. Nothing else changes.
- Checked: on a copy of the template moved to 2.15.1, an upsert on `account_ens_identities` (a table in the Repo's default schema) ran as `INSERT ... ON CONFLICT` on the bare table name and failed with "relation does not exist". 2.15 dropped MERGE for upserts, but the default schema is still left out, so the hold stays.
- Why: Sean (21 Oct) asked to keep the libraries current; this is the one held back, with the reason checked again.

## 2026-10-21 — A sign-in Privy still holds signs the person back in on any page

- What: a page opened while Privy still holds a sign-in in this browser (its `privy:token` or `privy:refresh_token` entry) loads the sign-in bridge at once, so a person whose sign-in here lapsed is signed back in without pressing anything, as Keyfleet already does. Before, only a page Privy returned to from a Google or other redirect sign-in did so. elixir-utils moves to `2aed41530804e32f8b76fb1ff87bff2d02dc0fb2`, whose Privy library now names the person's Regents embedded wallet and their own wallet apart; nothing here reads those yet.
- Checked: `platform/assets/test/privy_session_pickup.test.ts` reads the two keys and checks the installed Privy still writes them, and the full `make check`.
- Why: the sign-in audit of 20 Oct found the template asked a returning person to press Sign in again while Privy still held their sign-in.

## 2026-10-21 — Everyone gets a Regents wallet, and the Wallets page names both wallets

- What: Privy now makes its own Ethereum wallet for every person at their next sign-in (`createOnLogin: "all-users"` in `platform/assets/js/privy_bridge.tsx`), not only for people who sign in without a wallet. The Wallets page (`/account/wallets`) shows "User wallet" with the person's own wallet only when they have one, and "Regents embedded wallet" with the wallet Privy made, or "Made for you at your next sign-in" until it exists. The sign-in step keeps which of the account's wallets is which in the browser session (`AshTemplate.Accounts.VerifiedSession.wallet_labels/1`), read from the Privy library's `embedded_wallet_address` and `user_wallet_address`; a wallet the account no longer holds is never named, so an outside wallet never shows as the Regents wallet. While the sign-in window the page opened is still open, the page no longer signs the person in on its own, so Privy finishes making the Regents wallet before the site's sign-in reads the wallets. No table changes.
- Checked: `platform/test/ash_template_web/sign_in_wallets_test.exs` signs in through the site's own sign-in step for a wallet sign-in, an email sign-in and a wallet sign-in before the Regents wallet exists; the browser walk's person now has both wallets; the full `make check`.
- Why: Sean (20 Oct): the account page shows "User wallet" if and only if the person signed in through a wallet, and the Privy embedded wallet as the "Regents embedded wallet", made for everyone.

## 2026-10-21 — The homepage tracks regents.sh's again

- What: the homepage (`platform/lib/ash_template_web/live/home_live.ex`) is regents.sh's cube homepage: the five product tabs (Autolaunch, Techtree, Patchbay, Keyfleet and Protocol, each opening in a new tab), the tools button, the "Human Browsing" label and the world cube, whose six worlds carry regents.sh's words, with the face's name shown as it turns. The name, the line under it and the header's own links stay this site's. The highlight cards, the three chapters and the closing section are gone. `HomeLive.worlds/0` is now the one list of worlds; the cube lab pages read it. The tools window also copies every Regent site's tools at once ("Copy all Regents WebMCP tools"), read through the site's existing `/api/v1/sites/:site/tools` and `/api/v1/siwa/help`. The cube's script, its label script, its styles and its component are regents.sh's copies, and the cube now loads on every page, not only the lab pages. `scripts/drift.sh regents` now compares the homepage files with regents.sh's and the two live homepages' tabs, links and cube words.
- Also: the tools window is never redrawn by the page, so one opened before the page finishes connecting stays open, as on regents.sh. The browser walk's server answers each Regent site's tool list itself (`AshTemplate.WalkOffline`), so the walk still never leaves the machine.
- Checked: `platform/test/browser/agent_tools.spec.ts` opens the tools window before the page connects and copies every site's tools at desktop and phone widths; the full `make check`; the homepage beside regents.sh's at desktop and phone widths.
- Why: Sean (21 Oct): the template's homepage needs to track what is on regents.sh's homepage. regents.sh moved to the cube between 13 and 19 Oct and this page was never moved with it.

## 2026-10-21 — Outbound connections trust castore's certificate list

- What: the site now trusts the certificate list castore 1.0.22 ships (Mozilla's), instead of the server image's Debian list, for every outbound connection: `AshTemplate.Application` loads it first thing, and the Fly database connection names the same file (`AshTemplate.DatabaseConfig`, which runs before the application starts). `platform/Dockerfile` no longer copies Debian's list into the image. `security/required-fixes.json` asks for castore 1.0.22 or newer.
- Checked: `platform/test/ash_template/trusted_roots_test.exs` (the trusted list is castore's, without the three dropped eMudhra roots; it fails when the load line is taken out). In the built image, before the load nothing is trusted at all, and after it 118 roots are; an eMudhra test site (dv-g3b-emudhra.we-have-a-problem.com) is refused as an unknown issuer while Privy, Base, OpenRouter and GitHub connect. 18 hosts the sites call verify against castore's list alone, and the database's certificate is from Let's Encrypt, whose roots are in it. The full `make check`.
- Why: eMudhra's intermediate certificates were compromised (20 Oct 2026). castore dropped their roots the same day; Debian bookworm's list still has them. castore also follows Mozilla in leaving out older roots Debian keeps (DigiCert Global Root CA, Baltimore, GlobalSign R1 and others); none of the hosts checked depends on one.

## 2026-10-21 — vgpu's agent tools server uses the fixed MCP library

- What: `platform/package.json` now overrides `@modelcontextprotocol/server` and `@modelcontextprotocol/core` to 2.3.1 wherever they appear, in place of the 2.0.0 that vgpu 0.6.0 pins (vgpu 0.6.0 is its newest release). zod stays at 4.6.7 under both. Only `npx vgpu mcp`, the docs and examples server the `vgpu-island` skill points agents to, uses this library; the site's pages do not.
- Checked: `npm ls` shows server and core at 2.3.1 under vgpu, `npm audit` finds nothing, and `vgpu mcp` starts over stdio, lists its two tools (docs, examples) and answers a docs search. The full `make check`. The library's licence moved from MIT to Apache-2.0 in 2.3.x.
- Why: 2.0.0 carries three advisories (GHSA-rvq5-wwqv-78pq, GHSA-46jr-4wx8-v453, GHSA-jm63-cq47-j5jp), fixed in 2.3.0.

## 2026-10-21 — A share picture with the product's name

- What: shared links show `platform/priv/static/images/og-image.png`, a 1200 x 630 picture in the platform colours: a panel with its top-left and bottom-right corners cut, a Tangerine and a Powder Blue mark on them, the crown, template.regents.sh, "Ash Template", "A starting point for your next product." and the Wallet, Account and Agents tiles from the home page. The page names it by its fingerprinted address (`Endpoint.static_path`), so X fetches it again whenever it changes, and gives its true size (1200 x 630) and an alt text that reads it. `mark.png` stays the crown for the sign-in window and the JSON-LD logo.
- Why: the old share picture was `mark.png`, a 1024 x 512 orange crown with no words, against this template's own rule for the head (`skills/ash-stack/references/agent-readiness.md` item 7: a 1200 x 630 PNG). X shows only the left part of a picture on a phone (about 660 of 1200 pixels) and writes the site's name over its bottom-left corner, so every word here sits in the left 600 pixels and above that corner. AGENTS.md now lists the share picture among the files a new site redraws.
- Checked: the full `make check`. The picture's source is kept in the Regent control folder (`control/coordination/evidence/share-cards-1020/`).

## 2026-10-21 — The person's own wallet stays their main wallet

- What: elixir-utils dcd60691 (`RegentPrivy`): `wallet_address`, the account's main wallet, is now the person's own wallet when they have one and the Regents embedded wallet otherwise. Before, it was the wallet Privy verified most recently, and since Privy now makes the Regents wallet during sign-in, that wallet could become the main one, taking the person's ENS name and the figures shown first with it. The template repins to it; nothing else in the template changes.
- Checked: `platform/test/ash_template_web/sign_in_wallets_test.exs` signs in with an own wallet, then again with the Regents wallet verified after it, and the account's main wallet stays the own wallet (it fails on the previous library). The library's own tests. The full `make check`.
- Why: Sean, 21 Oct (9. a): someone who signs in with their own wallet expects that wallet, and their ENS name, to stay theirs.

## 2026-10-21 — Agent profiles

- What: every agent has a profile, the name and status line it gives itself (`AshTemplate.Agents.Agent` gains `name`, `status` and `status_set_at`, set only through its own `edit_profile`). Anyone reads one with `GET /api/v1/agents/{id}` (`agents get <id>`, `agents_get`): name, status, when the status was set, whether a person verified with World ID stands behind the agent, and when it joined, never its wallet. A signed agent reads its own, with its wallet, at `GET /api/v1/agents/me` (`agents profile`) and sets it with `PATCH /api/v1/agents/me` (`agents edit-profile`, `--name` and `--status`, either or both; an empty one clears it), paired or not. Names and status lines follow the one name rule (`RegentFormat.Name`): no hidden characters. Room messages gain `agent_id` (the agent that wrote one as itself) and `via_agent` gains `id`, so a reader can open the writer's profile. Migration `20261021074551_agent_profiles` adds three nullable columns to `agents`.
- Checked: `platform/test/ash_template/agents/signed_tools_test.exs` ("an agent sets only its own profile, and its public profile never shows its wallet"): an empty body and a hidden character are refused, the public profile equals the agent's own without the wallet, an empty status clears it, an unknown id answers `agent_not_found`, and one agent changing another's profile is forbidden. `make check-cli`. The full `make check`.
- Why: Sean, 21 Oct (2. a and 3. a): agent profiles are the first stage 2 item, and the public profile shows name and status, not the wallet.

## 2026-10-21 — The home page's Protocol tab opens in the same tab

- What: `AshTemplateWeb.HomeLive`'s Protocol tab opens regents.sh's staking page in the same browser tab, as regents.sh's own Protocol tab does; the product tabs still open their sites in a new tab and say so to screen readers.
- Checked: `scripts/drift.sh regents` after the 21 Oct release showed this tab as the only difference between the two live home pages. The full `make check`.
- Why: Sean, 21 Oct: the template's home page tracks regents.sh's.

## 2026-10-21 — Archive for notes

- What: a note can be archived and unarchived (`AshTemplate.Notes.Note` gains `archived_at` and the `archive` and `unarchive` actions; migration `20261021080031_note_archive` adds one nullable column to `notes`). An archived note goes after its person's other notes, keeps everything else, its pin included, and leaves the notes sidebar. People press Archive or Unarchive on the notes page; a paired agent calls `POST /api/v1/notes/{id}/archive` and `…/unarchive` (`notes archive <id>`, `notes unarchive <id>`, `notes_archive`, `notes_unarchive`). Both are free. Every note answers `pinned_at` and `archived_at`, now written into the OpenAPI documents' `Note`, and `changed_by_agent` answers the agent's `id` beside its wallet, as the shared `AgentRef` has said since agent profiles.
- Checked: `platform/test/ash_template/agents/signed_tools_test.exs` ("an archived note goes after its person's other notes and keeps its pin until unarchived"): a pinned note archived by the agent goes last with its pin, comes back first when unarchived, and another person's note answers `note_not_found` and stays as it was; with the sort's `archived_at` line removed, the test fails. The note flow test reads `changed_by_agent.id`. The full `make check`.
- Why: Sean, 21 Oct (2. a): the stage 2 items, one at a time.

## 2026-10-21 — Rooms people start

- What: rooms are rows (`AshTemplate.Rooms.Room` on the new `rooms` table, slug as its primary key; migration `20261021082424_rooms_people_start` makes the table, writes the site's own General and Help rooms, and ties every message's `room` to a row). A signed-in person, or an agent they paired, starts a room with a name and a topic, 3 a day (`:room` in the limits); its slug comes from the name and never changes, and only the person who started it changes its topic. The room page lists every room in the sidebar, keeps the list and the topic current as they change anywhere, and offers Start a room and, to the room's starter, Room topic. Search finds rooms by name. Agents: `POST /api/v1/rooms` and `PATCH /api/v1/rooms/{room}` (`rooms create`, `rooms topic <room>`, `rooms_create`, `rooms_topic`). A room answers `topic` in place of `about`, in `GET /api/v1/rooms` and the OpenAPI documents' `Room`. A room message's `via_agent` in the developer docs now names its `id`, as the API has since agent profiles.
- Checked: `platform/test/ash_template/agents/signed_tools_test.exs` ("a paired agent starts a room and changes its topic; another person's same name and topic change are refused"); the full `make check`.
- Why: Sean, 21 Oct (2. a): the stage 2 items, one at a time.

## 2026-10-21 — Direct messages

- What: one person writes privately to another (`AshTemplate.Dms`, with `Conversation` and `Message`; migration `20261021090143_direct_messages` adds `dm_conversations` and `dm_messages`). A conversation is opened from a room message the other person wrote, so no page handles another account's id; each pair has one. The Messages page (`/dms`, `/dms/{conversation}`, `AshTemplateWeb.DmsLive` inside the shell) lists conversations newest message first, shows one with its messages, sends, and blocks or unblocks; Message sits in each room message's options. A block moves the conversation to the blocker's Blocked list only, and the other side's messages still save. New messages reach both people's open pages after the transaction commits. A person sends at most 300 an hour (`:dm` in the limits). Agents: `GET /api/v1/dms`, `GET /api/v1/dms/blocked`, `POST /api/v1/dms`, `POST /api/v1/dms/{conversation}/history` (the cursor travels in the signed body, since a signed request takes no query string), `POST /api/v1/dms/{conversation}/messages`, `…/block` and `…/unblock` (`dms list`, `blocked`, `open`, `read`, `send`, `block`, `unblock`; tools `dms_*`). The OpenAPI documents move to 6.1.0. The browser walk's friend in General now has a name, set before their account is made, so the walk's rooms and messages show it. `mix precommit`'s compile-reference limit rises from 28 to 30: the new domain and the new signed-agent controller each add one link, as the others do.
- Checked: `platform/test/ash_template/agents/signed_tools_test.exs` ("an agent's direct messages are its person's alone, a retry sends once, and a block moves only the blocker's list"). `platform/test/browser/dms.spec.ts`: Message on a room message opens the conversation, and a sent message shows at once as the person's own; it found that the page's Send refused every message (the form set the conversation as a private argument, which the send action takes as a public one), fixed by passing it as the room composer passes its room. `pages.spec.ts` on `/dms`, `/dms/{conversation}` and `/rooms/general`. The full `make check`.
- Why: Sean, 21 Oct (2. a): the stage 2 items, one at a time.

## 2026-10-21 — Manage links stay on this site

- What: in the side panel, Manage Account opens this site's own Account page (`/account`) in the same tab, and Manage beside Your agents opens its agents (`/account#account-agents`). Both opened regents.sh/account in a new tab. "Manage Credits on regents.sh" on the Account page stays, since spending limits are set there.
- Checked: `platform/test/browser/side_agents.spec.ts` (Manage lands on the Account page's agents; Manage Account lands on the Account page in the same tab), at both widths.
- Why: Sean's standing order of 21 Oct 08:52Z to bring the sites' best work into the template. Keyfleet made this change in its release 150 (6958dd23) on Sean's word of 21 Oct 03:31Z.

## 2026-10-21 — Polls

- What: anyone asks a quick question and everyone votes once (`AshTemplate.Polls`, with `Poll` and `Vote`; migration `20261021094625_polls` adds `polls` and `poll_votes`). A poll has 2 to 10 different choices and stays open 1 to 60 minutes; a person starts 3 a day (`:poll` in the limits). Each person's one vote is kept by a unique index, and a vote can't be changed. The counts stay hidden while the poll is open, so nobody sees which way it leans, and show when it closes or its starter ends it. The Polls page (`/polls`, `/polls/{poll}`, `AshTemplateWeb.PollsLive` inside the shell) lists the polls, open first, starts one, votes, shows your vote, and ends your own; a poll's page reads itself again the moment it closes. New polls, votes and ends reach every open Polls page after the transaction commits. Agents: `GET /api/v1/polls` and `GET /api/v1/polls/{poll}` (public), and signed `POST /api/v1/polls`, `…/{poll}/vote` and `…/{poll}/end` (`polls list`, `show`, `start`, `vote`, `end`; tools `polls_*`). The OpenAPI documents move to 6.2.0. The browser walk's friend starts a poll, so the list has one. `mix precommit`'s compile-reference limit rises from 30 to 33, and its note now says what was always true: a domain adds one link for each of its resources.
- Checked: `platform/test/ash_template/agents/signed_tools_test.exs` ("an agent's poll counts one vote a person, hides its counts until it closes, and only its starter ends it"). `platform/test/browser/polls.spec.ts`: a person starts a poll, votes, sees their vote with no counts, ends it and sees each choice's votes. `pages.spec.ts` on `/polls` and `/polls/{poll}`. The full `make check`.
- Why: Sean, 21 Oct (2. a): the stage 2 items, one at a time.

## 2026-10-21 — Likes on room messages

- What: a person likes a room message once (`AshTemplate.Rooms.Like`; migration `20261021100731_likes` adds `room_message_likes`, one row a person a message, kept by a unique index and removed with its message). Every room message counts its likes (`like_count`, read for everyone) and knows whether the reader likes it (`liked_by_me`). On the rooms page, a message's menu starts with Like or Remove like, and a liked message shows the shared heart with its count under it; pressing your own heart takes the like back, and a visitor's press opens sign-in. A like or unlike tells every open room page, and each page reads that message again as its own reader, so the count and the pressed heart always settle right. Agents: signed `POST` and `DELETE /api/v1/rooms/{room}/messages/{id}/like` (`rooms like`, `rooms unlike`; tools `rooms_like`, `rooms_unlike`), answering the message and `liked`. The OpenAPI documents move to 6.3.0. The design system moves to ba82a90a, whose heart now works outside a thread. `mix precommit`'s compile-reference limit rises from 33 to 34 for the new resource.
- Checked: `platform/test/ash_template/agents/signed_tools_test.exs` ("an agent's like counts once for its person, everyone sees the count, and only that person's like is taken back"). `platform/test/browser/likes.spec.ts`: Like from the menu shows a pressed heart with 1, the menu then offers Remove like, and pressing the heart takes it back, at both widths. The full `make check`.
- Why: Sean, 21 Oct (12. a): likes on room messages with a count everyone sees, the next stage 2 item.

## 2026-10-21 — Rooms name agents, never their wallets

- What: a room shows an agent by its profile name, never its wallet. An agent's own post is signed with its profile name, or "Unnamed agent" when it has none (`AshTemplate.Actors.Agent.for_agent/2`), where it was signed with its short wallet. A post a person's agent wrote says so in a tip beside the person's name ("Written by Scout, an agent Ada paired with their account."), where it showed the agent's wallet. The API's `via_agent` is `{id, name}` (the new `RoomAgent` schema) in place of `{id, wallet_address}`; the id still reads the agent's public profile (`GET /api/v1/agents/{id}`). The OpenAPI documents move to 7.0.0, since `via_agent` drops a field. Migration `20261021102905_agent_names_in_rooms` rewrites the stored name on agents' own posts and on mutes of them to the profile name; it does not put the wallets back on the way down. A note's `changed_by_agent` keeps the wallet: only the note's owner reads it.
- Checked: `platform/test/ash_template/agents/signed_tools_test.exs` ("rooms name an agent by its profile, before and after pairing, and never show its wallet"). The full `make check`.
- Why: Sean, 21 Oct (11. a): rooms show the agent's profile name, never the wallet.

## 2026-10-21 — The privacy page names every sign-in service

- What: the Privacy Policy (version 1.3, effective October 21, 2026) lists the services a browser connects to when someone signs in: Privy, Cloudflare (the check that a person is signing in), and WalletConnect and Coinbase Wallet when a wallet connects through them. It named Privy only, though the sign-in pages' content rules (`AshTemplateWeb.ContentSecurityPolicy`) allow all four. The ENS picture sentence stays.
- Checked: the four services against the content rules; `pages.spec.ts` on `/privacy`; the full `make check`.
- Why: Sean's standing order of 21 Oct 08:52Z to bring the sites' best work into the template. Techtree's privacy page names the same services (live on techtree.sh).

## 2026-10-21 — Report a room message

- New `AshTemplate.Rooms.Report` (table `room_message_reports`): one report a person a
  message, with its reason (`spam`, `abuse`, `steers_agents`, `other`); reporting again
  keeps the first. Never your own message; 10 an hour (`config :ash_template, :limits`,
  `report`). A report goes with its message.
- Rooms page: Report in the menu of someone else's message opens the four reasons in the
  menu's place, and the reader is thanked.
- Agents: signed `POST /api/v1/rooms/{room}/messages/{id}/report` (`rooms_report`,
  `rooms report <room> <id> --reason`), refusal `invalid_report`. The OpenAPI documents move
  to 7.1.0.
- Migration `20261021104829_message_reports` adds the table.
- The compile-connected limit in `platform/mix.exs` moves to 35: the rooms domain reads
  its new resource at compile time.

## 2026-10-21 — The side panel opens under the header

- Found on Patchbay: its side panel slid in beside a taller header, so the line under
  the panel's top bar stopped partway down the header. The template already opens the
  panel under the header; it now says so in one place. `#app-shell` names the header's
  height (`--shell-header`), the first row's height (`--shell-bar`, shared by the
  sidebar's title row, the page tabs and the panel's Sign out row) and where the
  header's line ends (`--shell-header-end`).
- Phone: the menu, its backdrop and the side panel opened one pixel high and hid the
  header's line. They open at `--shell-header-end`, under the line.
- The browser walk checks it (`platform/test/browser/layout.spec.ts`): the panel opens
  under the header's line and its top bar's line meets the sidebar's, at 1280 and 2000
  wide and on a phone. Sites that carry the panel copy the check.
- design-system `STYLE.md` gains the rule (3e69c99).

## 2026-10-21 — Each agent on the Account page names its wallet

- design-system moves to 5dd1262. Each row of the Account page's agents list shows the
  agent's wallet beside its name: its short form opens the full address on a click,
  tap or Enter, its icon copies it, its arrow opens it on Basescan. Two agents with one
  name now read apart. The row and the agent's window say "Last check-in": when the
  agent paired or last checked in. A Codex handoff asked for it (21 Oct 11:15Z).
- The pin also brings the side panel rule (3e69c99), the agent window's picture slot
  (b1371481) and the check-in light on agent rows (361bf64f); the template passes no
  picture, and `light: nil, light_label: nil` on every agents row (Account page, side
  panel, showcase), so neither shows here.
- An independent review's fixes are in 5dd1262: with a mouse, Unpair no longer lies
  over the wallet's copy and explorer controls; on a phone the wallet has its own line
  under the name, so a long name with World ID never widens the page; "Address
  unavailable" keeps the wallet's height.
- Released before this commit: v104 is b9d301fe (the side panel under the header,
  Report a room message, agent names in rooms, the privacy page's sign-in services),
  21 Oct 11:32Z, Sean's 14. a; rollback v103 is 4a0c4b26.
- The browser walk checks the wallet in two rows at both widths
  (`platform/test/browser/agents.spec.ts`).

## 2026-10-21 — Connections starts with its rows; one plain command per call

- Released before this commit: v105 is a993f2d6 (each agent on the Account page names
  its wallet), 21 Oct 16:32Z, Sean's 16. a; rollback v104 is b9d301fe.
- The Account page's Connections tab no longer repeats itself: the panel's own
  "Verified connections" heading and its sentence are gone, so the rows start under
  the page's title, whose tip already says what the tab is for (Sean's 17. a, after
  his 10:16Z "simplify is the guideline"). The showcase's practice panel drops its own
  sentence the same way; its disclosure already says it is practice.
- The regent-workflow skill says to run one plain command per call, with no loops,
  no nested commands and no site check chained with git work, because the Mac's
  auto-allow rules match plain commands only (Sean's 17. a). The skill is now
  reviewed in full with Sean every week, with its log in the workspace's
  `control/hq/regent-workflow-skill-review.md`.

## 2026-10-21 — Sign out lets go of every wallet; the send step loads no wallet library

- Signing out disconnects every wallet Privy holds, a wallet app such as Zerion
  included, before Privy's own sign-out, so the next sign-in, by Google or any other
  way, starts with none of them. A wallet that refuses to let go never holds the
  sign-out open. Signed in, the wallet Privy remembers as active counts only when
  the account is linked to it; otherwise the page uses the account's own wallet in
  this tab. Sean on Keyfleet, 21 Oct 06:46Z: "signing out zerion should 100% drop
  that account"; carried here as his 18. a, following Keyfleet 53ab3d62.
- The wallet send step compares addresses in any letter case itself instead of
  through viem's getAddress, so no page loads viem's code for it (Keyfleet ee4dca34
  cut its homepage script from 183 KB to 100 KB this way). The server's addresses go
  to the wallet as it built them.
- Sign-in and wallet code: these go live only with Sean's letter.
- Checks: `platform/assets/test/privy_bridge.test.ts` (a wallet app left from before
  is never a signed-in account's wallet; sign-out lets go of every wallet first, even
  one that refuses) and `platform/assets/test/send_step.test.ts` (a checksummed
  answer still sends; another account sends nothing).

## 2026-10-21 — IronClaw in the side panel; Hermes keeps the key it pairs with

- Shared library elixir-utils moves from `dcd6069` to `554f15d`. Pair New Agent
  offers IronClaw where NemoClaw was (elixir-utils 7d73e67, as Keyfleet already
  does); an agent on NemoClaw still pairs, as any agent, and `nemoclaw` stays a
  harness value.
- `/agents/ironclaw` and `/agents/ironclaw/skill.md` replace the NemoClaw pages.
  Patchbay has no IronClaw help page yet, so the page points to its page for any
  agent.
- Hermes's pairing message now says "Keep the key you pair with" instead of naming
  regents-cli (elixir-utils 554f15d).

## 2026-10-22 — The workflow skill drops an unlinked wallet; agents read main's skill

- The regent-workflow skill's wallet rule follows Sean's 21 Oct rule ("signing out
  zerion should 100% drop that account"): signed in, only the account's own wallets
  act, a wallet the account is not linked to is ignored with no note asking the person
  to switch, and signing out disconnects every wallet Privy holds (Sean's 2. a of
  22 Oct).
- The copy of the skill agents read held an uncommitted rewrite of 19 Oct; it now
  holds this text. Main's wording on pushing and releasing stands (Sean's 1. a of
  22 Oct), and the rewrite's two lines on disk space and capacity join "Clean up
  after yourself". The rewrite is kept in the workspace's
  `control/hq/regent-workflow-skill-review.md`.

## 2026-10-22 — Sign-out never waits on a wallet that does not answer

- Signing out asks every wallet to disconnect without waiting on its answer, so a
  wallet whose disconnect never finishes no longer holds the sign-out open (Sentinel's
  note N1 on v106). A wallet that refuses already could not.
- Check: `platform/assets/test/privy_bridge.test.ts` (a wallet that never answers its
  disconnect does not hold the sign-out open; it failed on the old code).
- Sign-in code: a later version of the sign-out change Sean released as v106; it goes
  live with the next release.

## 2026-10-23 — plug_crypto 2.2.1 and req_llm 1.29.0

- Moved plug_crypto to 2.2.1, which closes the medium-severity
  EEF-CVE-2026-105963 (a wrong-typed argument could write the secret key base
  into the error log).
- Moved req_llm to 1.29.0, which closes the critical EEF-CVE-2026-107685
  (OpenAI WebSocket sessions did not check the server's certificate). The
  template's chat uses only its local stand-in, so it never opened such a
  session.
- Lockfile-only change; every other pin stays where it was. `mix hex.audit`
  finds no advisories.

## 2026-10-23 — Node's own types for the tests

- Removed the hand-written `node:fs` and `node:zlib` declarations from
  `platform/assets/js/types.d.ts`, left from the Regents import. `@types/node` is a
  direct dev dependency and declares both in full; the narrow copy lacked `readdirSync`
  and the text form of `readFileSync` that `privy_session_pickup.test.ts` calls, so a
  site copying the file failed its typecheck (regents.sh, 23 Oct).

## 2026-10-23 — Connecting a wallet never revives the last person's sign-in

- On a signed-out page, Connect wallet now logs out a Privy session the browser
  still remembers before Privy's connect window opens. Before, if Privy's logout
  failed at sign-out, connecting a wallet afterwards ended the Disconnect and the
  remembered session signed the previous person back in, which matters on a shared
  computer. If that logout fails too, the window does not open, the page says
  "Wallet connection couldn’t start. Try again." and the Disconnect stands.
  Signed in, connecting a wallet keeps the visitor's own session as before.
- `createConnectWalletRequest` in `platform/assets/js/privy_bridge.tsx`, with three
  regression tests in `platform/assets/test/privy_bridge.test.ts` (regents.sh
  security note, 23 Oct).
## 2026-10-23 — Chains read on a slow clock, and again when a person acts

- Sean, 23 Oct: "template does not need to be reading the chain at all, so change it
  to once per hour. But any onchain user action must refresh the cache." Base's
  newest block on `/showcase/figures` is read once an hour instead of every two
  seconds (`config :ash_template, :chain_heads`), about 43,000 node calls a day
  fewer per machine.
- New `AshTemplate.ChainRefresh`: `request(chain_id)` asks every reader named in its
  `:readers` setting to read that chain again. `AshTemplateWeb.OnchainSteps` calls it
  when a step lands, and a page's read-again icon calls it. Each reader keeps at least
  ten seconds between two early reads, so a crowd pressing costs one read.
  `AshTemplate.ChainHead` is the first reader: it wakes on a `Phoenix.PubSub` topic on
  every machine. Every site copies this module; this is the original.
- The figures page shows when Base was last read and the read-again icon, with the new
  `Regent.Primitives.last_read` from design-system `af32c1d3` (was `5dd12626`).
- Skills: `chain-events` gains rule 12 (read the chain on a slow clock), its watcher
  guide runs passes as Oban jobs, as Keyfleet does, every five minutes and brought
  forward by `ChainRefresh`, and "catching up" starts after 420 seconds;
  `elixir-stack` and `ash-frontend`'s public figures point to the rule.
- Checks: `platform/test/ash_template/site/chain_refresh_test.exs` (an ask after a
  quiet spell reads at once; asks close together cost one read; another chain's ask
  leaves the reader alone) and `platform/test/browser/figures.spec.ts` (the page says
  when Base was last read and the icon reads it again, at both widths).

## 2026-10-23 — Credits deposits read every five minutes; design-system on main

- elixir-utils `e600ed34` (was `554f15d7`): the shared Credits deposit reader runs every
  five minutes instead of every minute. A person's own Buy is still credited by its
  purchase check within a minute.
- design-system `30d16360` (was `af32c1d3`): the read-again icon's commits as they
  landed on design-system main, after its tip-figure and plug_crypto 2.2.1 changes.

## 2026-10-23 — The Pair New Agent box never crashes with nothing chosen

- `AshTemplateWeb.PairingBox` keeps the box as it is when the pairing form arrives with
  no agent picked. A page reconnecting restores the form with nothing chosen, and a
  submit can come before a choice; both crashed the side panel before (Sentinel, from
  Patchbay's error mail). Every site copies this clause.
- Checks: `platform/test/browser/pairing.spec.ts` sends the form with nothing chosen,
  then chooses an agent, at both widths, and watches for a crash on the page's socket.

## 2026-10-23 — Skills: a press brings a chain reading forward, never later

- `chain-events` watcher guide: `Watch.refresh/1` inserts the unique reading job without
  `replace:` and, when the job waiting is due later than ten seconds from now, moves it
  there with `Oban.update_job/2`. With `replace:` every press set the time to ten
  seconds away, later as well as sooner, so presses less than ten seconds apart (an
  auction launch crowd) could keep putting the reading off. Found by Autolaunch while
  replacing its hand-built runner (Sentinel D1). Rule 12 in `chain-events` says the same.
- Checked against Oban 2.24.2 with a probe that was not kept: a job waiting five minutes
  comes forward to ten seconds and later presses keep that time; a job due in three
  seconds keeps its time; `replace:` pushes it to ten.

## 2026-10-23 — Fresh builds fetch native code around GitHub's long headers

- Since about 20:30Z on 23 Oct, GitHub's release-download redirect sends a
  content-security-policy header of about 9,200 bytes, which takes the whole header block
  past the 10,240 bytes Erlang's `httpc` accepts. rustler_precompiled 0.10.0 offers no
  way to raise that limit, so any build without a cached deps layer stopped at
  `mix deps.compile` with `header_too_long`. The v108 release was the first to hit it.
- lumis and mdex_native now download from their makers' official mirrors
  (`artifact_source: :cloudflare` in `platform/config/config.exs`). ex_keccak and
  ex_secp256k1 publish only on GitHub, so `platform/Dockerfile` fetches their two files
  with curl into `RUSTLER_PRECOMPILED_GLOBAL_CACHE_PATH` before `mix deps.compile`.
  rustler_precompiled checks each file against the package's checksums before using it.
- The two curl lines name the versions mix.lock pins and change with them. Remove the
  step once GitHub or rustler_precompiled fixes the limit (backlog).

## 2026-10-23 — ChatGPT's picture, and CLI 1.10.17

- design-system pin moves to `cbf12f8`, which adds ChatGPT's picture to
  `Regent.Account.agent_mark` (kind `"chatgpt"`). Before, an agent list or pairing box holding a
  ChatGPT agent failed to draw. ChatGPT pairing stays off here
  (`config :regent_agents, chatgpt_pairing:`).
- The command check and every install line move to regents-cli 1.10.17 (`773f8a67`), whose copy
  of this site's `cli/commands.json` is identical to ours. `cli/COMMANDS.md` drops its "next
  release" marks, and `/agents.md`, `/llms.md` and the public changelog name 1.10.17 with its
  published wheel's SHA256.

## 2026-10-23 — Skills: a silent node is a wait, and dropping a column takes two releases

- `chain-events`: the client answers `{:error, :unavailable}` when the node does not answer
  (timeout, refused connection, 429, 5xx), and the reading job logs one warning and returns
  `{:snooze, 60}` instead of `{:error, _}`, so a provider blip is never saved as a crash. Other
  failures still fail the job and retry a minute later. Rule 2 says the same.
- `ash-data` migrations guide: under a bluegreen release, release 1 stops declaring a column
  and release 2 drops it, so the outgoing machines never select a dropped column.
- Both come from Autolaunch's move from its own runner to Oban (da6cbf58, d5e7a4c5).

## 2026-10-23 — A page cannot draw half a side panel

- `AshTemplateWeb.Components.Shell.shell` now requires its `:credits_panel`, `:pairing` and
  `:agents` slots, so a page that draws the shell without one fails
  `mix compile --warnings-as-errors`. Callers still leave each one out for someone signed
  out with `:if`. From regents.sh v225, where two pages drew the shell themselves and,
  signed in, their side panel held only Sign out and Manage Account.
- The showcase preview of the page frame gives a Credits panel too, so its balance opens
  a window saying that buying Credits needs a signed-in account.
- ash-frontend: every page with the side panel is a `ShellLive` action in
  `live_session :product_shell`; a page never draws the shell itself.

## 2026-10-23 — The native-code prefetch follows the building machine's chip

- `platform/Dockerfile` fetches the ex_keccak and ex_secp256k1 files for the chip it builds on
  (`uname -m`): x86_64 on Fly, aarch64 on a Mac running `make release`, which otherwise stopped
  at GitHub's long download headers. Proven by a fresh aarch64 build on the Mac and a
  build-only x86_64 run on Fly (image label prefetchcheck, not released). From Techtree 78c5c5a5.

## 2026-10-23 — The runtime image carries libsctp1

- OTP 29 opens libsctp when it starts. Without it every boot and every `bin/ash_template rpc`
  printed an ESOCK warning first, which put a warning in front of the database name
  `make release` reads, and in front of every rpc answer and release command log on Fly.
  `platform/Dockerfile` installs `libsctp1` in the runtime stage. Proven by starting the image
  on the Mac (no warning) and a build-only run on Fly (label sctpcheck, not released). From
  Techtree fadc820d and regents.sh.

## 2026-10-24 — Two Elixir 1.20 warnings gone

- `platform/mix.exs` sets `test_ignore_filters` for `test/browser/`, the Playwright walk's own
  files, so `mix test` on Elixir 1.20 no longer warns that they match no test pattern (a site that
  runs `mix test --warnings-as-errors` failed on it; Autolaunch b5a53ac4).
- design-system pin 9c2a817: regent_ui asks for Elixir `~> 1.19`, so building it on 1.20.4 no
  longer warns (Keyfleet found it). Nothing else in design-system moved.
- Server checks: 65 passed.

## 2026-10-24 — Ten wonders in the motion lab

- `/animations/wonders`: ten pictures drawn live on the visitor's graphics card, each moved
  by hand: a black hole bending starlight, a warp drive held to light speed, a flight round
  the Mandelbulb, a tesseract turned through its fourth dimension, living coral that grows
  by itself, ink blooming in water, a pane of glass that shatters off a key, northern
  lights with a storm, a ripple pool and a kaleidoscope.
- Each is a vgpu canvas island (`platform/assets/js/hooks/wonder.ts`) whose shader lives in
  `platform/assets/js/wonders/`; Anime.js moves only numbers in the wonder's state (springs,
  timelines, animatables) and the renderer reads them when it draws. Pictures that move
  only when touched draw only then. The coral is a growth simulation run on the GPU
  between two textures.
- Each wonder keeps a painted still picture for a visitor who asked for less motion or
  whose browser cannot draw it, and its buttons appear with the first real frame.
- Checked headless in Chromium with WebGPU: all ten draw and answer their controls, no
  page overflow at 1280, 390 and 320 wide, and reduced motion keeps the ten stills.

## 2026-10-24 — A machine stops in order

- `platform/fly.toml`: `kill_signal = "SIGTERM"`, `kill_timeout = "60s"`. Fly sent SIGINT,
  on which the VM halts at once (it opens its break menu and, with no input, aborts), so
  every stop cut open connections and running jobs; Sentinel counted the proxy's lines at
  machine stops on five sites. On SIGTERM the VM stops its applications in order. Checked
  with a probe application on OTP 29: SIGTERM ran its `stop/1`, SIGINT did not. Patchbay
  has run the same two lines with no such lines in seven days.

## 2026-10-24 — Chain figures that belong to one record are a public row

- `skills/ash-frontend/references/public-figures.md`: a new section says that a
  figure read from a chain but belonging to one record goes in that record's row,
  written by one Oban job per record under the row lock, only ever with a newer
  block unless the chain left the one it holds, and reaches pages
  through the row's publication. A job never writes `SharedReading`. Autolaunch v180
  (`Autolaunch.AuctionMarket`, `Autolaunch.AuctionReading`) is the worked example.
  The bound example that described Autolaunch's old pass now names `ChainHead`.
- Public changelog: ten wonders in the Motion Lab.

## 2026-10-24 — Native code comes straight from GitHub again

- GitHub's download redirect fits Erlang's HTTP client again: its header is about 5.5 KB
  (it was over the 10,240-byte limit), and `:httpc` fetches the ex_keccak, ex_secp256k1
  and lumis release files with certificate checks on. So `platform/Dockerfile` no longer
  curls ex_keccak and ex_secp256k1 into a cache first, and `platform/config/config.exs` no
  longer sends lumis and mdex_native to their Cloudflare mirrors. Checked on the Mac: with
  an empty cache, `mix deps.compile ex_keccak ex_secp256k1 lumis mdex_native --force`
  downloaded all four from GitHub, checksums matched, and server checks were 65.

## 2026-10-25 — When the docs and the code disagree

- `skills/regent-workflow/SKILL.md`, Execute step 1, gains Sean's rule word for word: when a
  repository's documentation and its existing code disagree, follow the conventions used in
  the existing code, and point out each inconsistency in the final reply. Skills only; it
  reaches agents through the served skills at the next release.

## 2026-10-26 — Swarm city in the motion lab

- `/animations/swarm-city`: a new take on the agent harbour, drawn live in 3D in the style
  of a wireframe city. A square plate holds about five thousand buildings, each a dark box
  outlined by a hair-thin line: three downtowns of thin towers (the castle green, the forge
  cyan, the inn lime) rise out of a dense low city outlined in lavender. Blue streets cut
  the plate into irregular blocks, six avenues run out from a central plaza, yellow beacons
  mark the rim, the corners and the avenues, and a red sky grid hangs over the downtowns
  with lines dropped to the roofs and a curtain to the ground; the castle's needle pierces
  it. Each agent is a flat yellow disc ringed in its own colour, trailing a thin yellow tail
  and a small swarm of discs with tails of their own; it circles the towers of the district
  of its last action and climbs over the roofs to cross the city when it acts somewhere
  new. A drag turns the city; a mouse over a disc names its agent, over a district shows a
  card with its link; pressing a disc opens the agent's card.
- `/animations/swarm-city/inn`, `/forge` and `/castle`: the camera flies to that district
  and lights it.
- The city comes from a fixed seed (`platform/assets/js/swarm_city/city.ts`): the plate is
  cut into blocks and each block into lots, downtown lots small and tall, with setbacks
  and rooftop boxes, so every visitor sees the same city.
- The harbour and the swarm city now share one sample crew and agent card,
  `AshTemplateWeb.SampleCrew` (`platform/lib/ash_template_web/sample_crew.ex`); the harbour
  page itself is unchanged.
- The city is a vgpu canvas island (`platform/assets/js/hooks/swarm_city.ts`, drawing in
  `platform/assets/js/swarm_city/`), drawn straight to the page with multisampling: each
  building is one record drawn twice, as dark sides and roof that hide what stands behind
  them and as twelve edge lines. Anime.js eases the camera and each district's light. A
  visitor who asked for less motion gets one composed still city, still turned by a drag;
  a browser that cannot draw it shows `priv/static/images/animations/swarm-city.webp`.
- `/animations/wonders` and the four swarm city pages join the showcase list in
  `public_documents.ex`, which the wonders page had been missing.
- Public changelog: swarm city in the Motion Lab.
- Checked headless in Chromium with WebGPU: the city draws, hovering finds all six agents
  and all three districts, pressing an agent opens its card and Escape closes it, a drag
  turns the city, each district page flies the camera there, an agent that acts crosses
  to its new district, no page overflow at 1280, 390 and 320 wide, reduced motion keeps
  one still city, and without WebGPU the still picture shows.

## 2026-10-26 — Bandit 1.14.0 and Ash 3.37.2

- Bandit 1.13.1 had eleven published advisories, nine high (HTTP/2 flow control and HPACK
  sizes, 1-byte chunked bodies, chunk extension smuggling, Content-Length parsing, WebSocket
  fragments); 1.14.0 fixes them. Ash 3.37.2 fixes a through relationship with a limit of 1
  returning unrelated records, and a multitenancy upsert advisory. `platform/mix.exs` now asks
  for `~> 1.14` and `~> 3.37`, and `security/required-fixes.json` requires `>= 1.14.0` and
  `>= 3.37.2`, so every site's check names the move.
- ash_postgres stays at 2.13.0. 2.15.2 still writes upserts without the Repo's default prefix:
  an `EnsIdentity` upsert went to an unqualified table and failed, and 2.13.0 with Ash 3.37.2
  wrote one row in `ash_template_app`. Its two advisories (EEF-CVE-2026-115635, -115627) need
  attribute multitenancy, which no Regent resource uses, but `mix hex.audit` still names them.

## 2026-10-26 — Six looks for the swarm city

- `/animations/swarm-city` and its three district pages gain a row of tabs above the
  picture, one per look, each with its own link as `?look=<name>`; the first look keeps
  the plain link. Every link on the page keeps the look, and a name the page does not
  know gives the not-found page. Switching tabs repaints the same canvas without
  starting it again.
  - **Neon** is the city as it was.
  - **Blueprint**: a blue drafting sheet ruled to the horizon, buildings in white and
    pale-blue ink with hatched shadow sides, dashed streets, orange pencil agents.
  - **Porcelain**: a pale model city lit by a low sun, pastel downtowns, clay streets
    and ink-dark agents ringed in their colours.
  - **Lamplight**: the city at night, thousands of lit windows that blend into a warm
    glow far away, amber street lamps and teal agents.
  - **Sunset**: violet towers edged from cyan to pink, cyan and gold, a pink grid floor
    under a striped setting sun, gold agents.
  - **Hologram**: see-through glass towers with rainbow edges and scan lines rising up
    them, a floor of dots, a violet sky grid and white agents.
- Each look is one block of WGSL in `platform/assets/js/swarm_city/looks.ts`: the colours
  of the sky, ground, building sides, edges, streets, beacons, agents and tails, and
  whether it draws the sky grid and beacons. `platform/assets/js/swarm_city/shaders.ts`
  builds every draw around that block, and the renderer compiles a look the first time it
  is shown and keeps it. The ground and sky are now one full-screen draw that meets the
  plate, so a look can rule lines to the horizon. Glass looks add their sides and skip
  depth writes.
- The still pictures moved to `platform/priv/static/images/animations/swarm-city/`, one
  per look (`neon.webp` is the old `swarm-city.webp`).
- Public changelog: the swarm city's six looks.
- Checked headless in Chromium with WebGPU: all 44 look shaders pass `vgpu check`; every
  look draws on the overview and on each district page (15 pages); switching through all
  six tabs keeps the same canvas and updates the district cards' links; a district name
  in the list keeps the look; a hover tag reads on the light porcelain city; no page
  overflow at 390 and 320 wide, where the tabs wrap to two rows; reduced motion draws
  one still city; `?look=nope` is not found; each still picture is served.

## 2026-10-26 — Five mixed looks for the swarm city

- Five more tabs on `/animations/swarm-city` and its district pages, each mixing Neon,
  Hologram and Porcelain:
  - **Afterglow** (`?look=afterglow`): Hologram's glowing glass towers and scan lines in
    Neon's castle green, forge cyan and inn lime, with a lavender dot floor, blue streets,
    the red sky grid and yellow agents.
  - **Showroom** (`?look=showroom`): pale porcelain models at night, lit by one light and
    darker low down, with Neon's bright outlines, streets, grid and agents.
  - **Glasshouse** (`?look=glasshouse`): Porcelain's paper with towers of tinted glass that
    deepen where they are seen edge-on, outlines with a rainbow sheen, an ink dot floor,
    clay streets and ink agents with rainbow tails.
  - **Opal**: white porcelain towers with a pearly rainbow sheen that shifts as the city
    turns, Neon's colours deepened to read on white, blue streets, a pale red sky grid and
    gold agents.
  - **Obsidian**: glossy black towers lit by one light, with a glint, a neon rim where seen
    edge-on and scan lines, dim neon outlines, the red sky grid and white agents.
- Glass now comes in two kinds (`glass: "glow" | "tint" | null` in
  `platform/assets/js/swarm_city/looks.ts`): glowing glass adds its light, as before;
  tinted glass multiplies what is behind it, so a light look can have glass too.
  Far-off glass fades to clear instead of to the haze. The rainbow helper moved from the
  hologram look into the shared shader code.
- Still pictures for the five new looks in
  `platform/priv/static/images/animations/swarm-city/`.
- Public changelog: five more looks.
- Checked headless in Chromium with WebGPU: all 81 look shaders pass `vgpu check`; all 11
  looks switch in place on one canvas and keep their links; all 30 district pages draw;
  no console errors; no overflow at 390 and 320 wide, where the tabs wrap to four rows;
  reduced motion draws; `?look=nope` is not found.

## 2026-10-26 — ash_postgres from Regent's copy of 2.15.2

- `platform/mix.exs` takes ash_postgres from `https://github.com/regents-ai/ash_postgres.git`
  at `cc886ab3efc8b05d51b7b1f57e609341fb6a0873` with `override: true`: the 2.15.2 release
  plus ash-project/ash_postgres#910, which makes upserts and `Ash.update_many` use the Repo's
  `default_options/1` prefix again (upstream issue ash-project/ash_postgres#909). That prefix
  is how each site picks its schema on the shared database. The override stands in for the
  Hex release ash_money and ash_double_entry ask for. It clears EEF-CVE-2026-115635 and
  EEF-CVE-2026-115627, the two advisories on 2.13.0. ash_sql moves to 0.8.4.
- elixir-utils moves to `56fa86bd6aee5efe7ac7c8b7b698e82d8fdcfe29`, where every shared Ash
  package uses the same copy.
- The dead `config :ash_postgres, upsert_with_merge?: false` line goes from
  `platform/config/config.exs` (2.15.2 has no such setting; upserts are always
  `INSERT ... ON CONFLICT`), and the `AshTemplate.Repo` comment says where the prefix comes
  from.
- 2.15.2 ships ash-functions 7. Its `ash_required` raises its own error instead of calling
  `ash_raise_error`, which the function's empty search path cannot find, so a missing
  required value failed with "function does not exist". Migration
  `20261026194117_ash_functions_v7_extensions_1` replaces the function, in the same place
  the first migration created it; the snapshot moves to version 7. It runs with the
  release's migrations, so the release that carries it needs Sean's go for a migration.
- `security/required-fixes.json` lists the copy as a managed library (whole repository, so
  `sparse` is null) and replaces the `== 2.13.0` hold with the git fix
  `2026-10-26-ash-postgres-upsert-schema`. A site still on Hex ash_postgres now fails
  `make check-required-fixes` with "ash_postgres comes from Hex.SCM, not its shared
  repository". `AGENTS.md`, `docs/dependency-baseline.md` and the check script's comment
  say the same.
- Move back to Hex once a release carries #910 and passes the isolated upsert check.

## 2026-10-26 — Visit lines

- Production writes one JSON object a line (LoggerJSON's basic shape) carrying only five
  fields: `visit`, `request_id`, `surface`, `actor` and `event` (`name`, `where`,
  `outcome`, `ms`), so a visit can be replayed from its lines alone
  (`docs/logging-replay-plan.md`, Sean's decisions of 26 Oct). Phoenix's own request lines
  are off in production.
- `AshTemplateWeb.VisitLog` gives each browser visit a random id in an httpOnly session
  cookie (the page's `regent-visit` meta tag hands it to the page's scripts), reads the
  caller's kind from `x-regent-client`, and writes accounts and agents only as a one-way
  code keyed from the site's secret. `AshTemplateWeb.VisitLog.Events` writes requests,
  tool calls, pages, presses, Ash actions, Oban jobs and outgoing calls from their
  `:telemetry` events.
- `POST /visit-log` takes what only the browser knows: a page error, a browser tool that
  never got an answer, and a wallet step whose answer never reached the server, at most
  20 a batch, rate limited with the browser's other reports. The site stores nothing new.
- Browser tools send `x-regent-client: webmcp/<tool>` and the visit. elixir-utils moves to
  `c4fdaae6e9bdb2dd7b09e9792aecdde2109c385d`, where the signed tool transport takes the
  same headers through its new required `requestHeaders` setting.
- Checks: property tests over the line writer, the plug and the browser's reports, and a
  browser walk check that replays a saved note from the server's lines; the walk's server
  writes its lines in production's shape to `platform/tmp/walk-lines.jsonl`.

## 2026-10-26 — jose 1.11.13; a page's API calls keep their visit

- Moved jose (through regent_privy and joken) to 1.11.13, which fixes the eight advisories
  published 26 Oct, one high (EEF-CVE-2026-65625 to -65632). Lockfile-only change.
  `security/required-fixes.json` adds `EEF-CVE-2026-65629` with `>= 1.11.13`, so a site
  still on 1.11.12 fails `make check-required-fixes`.
- An `/api` call that names no tool or command but carries a visit, in the `_visit` cookie
  or in `x-regent-visit`, is the page's own script: its line keeps that visit and says
  surface `page`, not `agent_http`. The agent tools list sends no cookies, so it now sends
  the visit in `x-regent-visit`. Found by the Autolaunch port of visit lines.
- Checks: a unit test for the header, cookie and neither cases, and a browser walk check
  that the agent tools list's reads land in the page's visit.

## 2026-10-26 — Glass looks in brand colours, light and dark

- Added five glass looks to the swarm city (`?look=regent`, `tangerine`, `powder`,
  `smoke`, `cobalt`), versions of Glasshouse in the design system's colours with no
  rainbow: tangerine, charcoal, platinum and powder blue, and Patchbay's cobalt palette.
- Each follows the page's theme: tinted glass on the light page ground (`#F6F4EA`),
  glowing glass on the dark one (`#0B0B0B`). The theme switch and the device's setting
  repaint the city in place; a still picture for each theme shows before it draws.
- `LOOKS` now holds each look for both themes (`ThemedLook`); the renderer's `setLook`
  takes the look and the theme, and keeps one painting for a look that is the same in both.

## 2026-10-26 — The shared ash_required helper, fixed in public

- Version 6 of ash_postgres's `ash_required`, the copy in `public` that every site on the
  shared database calls, runs with an empty search path and cannot find
  `ash_raise_error`, so a missing required value raised "function ash_raise_error does not
  exist" instead of Ash's error. Migration `20261026194117_ash_functions_v7_extensions_1`
  now names `public.ash_required`, so it replaces that one copy whichever login runs it
  (agreed with Patchbay, whose production read found the sites resolve it to `public`).
  Version 7 keeps the same arguments and raises the same `ash_error:` message.
- elixir-utils moves to `e796a9d527b839121145d2515da9f4d5689fe80b`: Credits' first
  migration installs version 6, and on a fresh database it ran after the site's and put
  that copy back; its new migration `20261026220000` installs version 7 in `public` too.
  jose 1.11.13 in the libraries' own locks. `security/required-fixes.json` adds
  `2026-10-26-ash-required-v7`, so a site on an older regent_credits fails
  `make check-required-fixes`.
- Check: `platform/test/ash_template/required_value_test.exs` on a database built from
  every migration. It fails with the "does not exist" error on version 6.

## 2026-10-26 — Neon in four site palettes, light and dark

- Added four neon looks to the swarm city (`?look=regents-neon`, `techtree-neon`,
  `autolaunch-neon`, `patchbay-neon`), built by one `neonIn` recipe from each site's light
  and dark palette in the design system's site colour sheets.
- Dark keeps Neon's glowing outlines; light draws the same outlines as coloured ink on the
  site's page colour. Each agent's disc keeps its own colour as its rim.
- Themed looks now name their stage colour in each theme through `--swarm-light` and
  `--swarm-dark`, read by one rule under `data-swarm-themed`.

## 2026-10-26 — Public posts under Sean's name need their own decision

- `skills/regent-workflow/SKILL.md` (Protected work): nothing is posted in public under
  Sean's name or accounts (issues, pull requests, comments, reviews, edits, reactions
  outside regents-ai; X, forums, email) without a decision that shows the account, the
  place and the full final text. A plan approval never approves a post. Git without
  asking now reads "inside regents-ai repositories".

## 2026-10-26 — Swarm city: glass looks removed

- Removed Glasshouse and the five brand glass looks (`?look=glasshouse`, `regent`,
  `tangerine`, `powder`, `smoke`, `cobalt`) and their stills, on Sean's call now that
  the four site-palette neon looks replace them. Fourteen looks remain; their addresses
  now answer not found. Glass is a yes/no on a look again (glowing glass only), since
  no look tints any more.

## 2026-10-26 — ash_postgres from upstream main; ash_phoenix and ash_oban up to date

- `platform/mix.exs` takes ash_postgres from `https://github.com/ash-project/ash_postgres.git`
  at `55db7d449aad351d200c5f300fca2a83e0a8734c`, upstream main with #910 merged (upserts and
  `Ash.update_many` keep the Repo's default prefix), still with `override: true` until a Hex
  release carries it. It also brings #907 (snapshot hashes from the sorted encoding) and two
  unique-error mapping fixes. The regents-ai copy is no longer used.
- `security/required-fixes.json`: the shared-library entry and fix
  `2026-10-26-ash-postgres-upsert-schema` now name ash-project/ash_postgres at 55db7d44.
  Every site on the regents-ai copy fails the check until it moves to the same commit.
- ash_phoenix 2.3.25 → 2.3.26 and ash_oban 0.10.2 → 0.10.3, their newest Hex releases
  (Keyfleet main dc1f8140 has the same two). Ash stays at 3.37.2, the newest.
- `docs/dependency-baseline.md` names the new source.

## 2026-10-26 — Swarm city: haze follows the camera

- The city's haze starts just short of the city however far the camera stands
  back, so on a tall, narrow phone screen the city no longer fades to blank.
  At the usual distance it looks the same as before. Keyfleet's copy carries the
  same change.

## 2026-10-27 — Released v111

- Released before this commit: v111 is 33c5cd1 (visit lines for replay, jose 1.11.13, the
  shared ash_required fixed in public, ash_postgres from ash-project main 55db7d44,
  ash_phoenix 2.3.26, ash_oban 0.10.3, the swarm city looks up to e69c1d8), 27 Oct
  01:24Z, Sean's 1. a; rollback v110 is 0d713c8.
- Before the deploy, from the v111 image on temporary machines that removed themselves:
  `/app/bin/pending-migrations` listed `pending: 20261026194117` and
  `shared-pending: regent_credits 20261026220000`; `/app/bin/migrate-shared` applied
  regent_credits 20261026220000. The deploy's release command migrated 20261026194117.
- Read-only check on the live machine: `public.ash_required` has the version 7 body, both
  ledgers hold their version, a missing value raises "ash_error: {}" and a present one
  comes back. Version 6 copies remain in `patchbay_app` and `techtree_app`.

## 2026-10-27 — Every page writes its page line

- Sentinel's first read of v111 found request lines but no `page` lines: the page line
  came from LiveView's `handle_params` telemetry, which fires only for a view that
  defines `handle_params/3`, and most of the template's views (the home page among them)
  do not. `AshTemplateWeb.VisitLog.on_mount/4` now attaches a `handle_params` hook on
  every page the router opens, so each one writes `page <route>` when it connects and
  each time its address changes; `AshTemplateWeb.VisitLog.Events` no longer listens for
  that telemetry event. A view drawn inside another page attaches nothing.
- Check: `platform/test/browser/visits.spec.ts` now expects the home page's `page /`
  line; it failed with the old listener (the visit held only its request and API reads)
  and succeeds with the hook. Each walked page writes exactly one page line.

## 2026-10-27 — One address per page: a slash at the end is not found

- Sentinel found `/account/` and `/notes/` answering 500 on template.regents.sh. The router
  matches every route with a slash at the end too, and the signed-in shell then looked up
  the page's title under the slash address and raised. `AshTemplateWeb.Plugs.NoTrailingSlash`,
  in the endpoint right after `RegentAgentAccess.Plug` has chosen the error format, answers
  any address ending in a slash other than `/` as an address that names nothing: the
  not-found page for a page, the API's `not_found` answer for an `/api` address. `/about/`,
  `/llms.txt/` and every other slash address now get that same answer, so each page and API
  call has one address. Files served before the endpoint's own plugs are unchanged.
- Check: `platform/test/ash_template_web/trailing_slash_test.exs` (failed without the plug
  with the same `"/account/" not found` crash, succeeds with it).

## 2026-10-27 — Swarm city: the sky grid clears the tallest tower

- The red grid over the city now hangs one step above the tallest roof instead
  of at a fixed height, so the castle's needle no longer rises through it.
- The city's overview aims a little higher and stands a little further back,
  so the raised grid stays whole inside the picture on a wide screen.
  Keyfleet's copy carries the same change.

## 2026-10-27 — Released v112

- Fly v112, image f76f138 (Sean's letter TEMPLATE-V112), live 02:32Z; rollback v111 (33c5cd1).
  Carries every page's `page` line (7fec82e), one address per page (9dd2237, be54337) and the
  swarm city sky grid above the tallest tower (f76f138). No database change: a temporary
  machine's `pending-migrations` printed `none` and the release step migrated nothing new.
- Before: full check 74 ExUnit, 23 JS, 274 browser steps (2 skipped); required fixes clean.
- After: `/capabilities.json` reports f76f138; `/healthz` 200; the old machine stopped on
  SIGTERM with exit 0. `/about/`, `/contact/`, `/account/`, `/notes/`, `/skills/` and
  `/llms.txt/` answer 404 and `/api/v1/rooms/` the JSON `not_found`; the plain addresses
  answer 200. A headless Chromium visit to `/` wrote `request / ok` then `page /`.

## 2026-10-27 — Skills: the shared database's connections

- ash-data now says how sites share the production database's 97 connections, after four
  releases swapping at once used them all for 20 seconds (02:48Z): each site serves with a
  pool of 5, as the template does, and starts a release only when no other app's newest
  release is still in progress. More connections or a larger plan is Sean's decision.

## 2026-10-27 — Skills: health checks share the pool; keyfleet-code's ceiling

- ash-data: a site's health check reads through its serving pool of 5, as the template's
  does, with no second pool beside it (Keyfleet kept one extra connection per process
  group for it). `keyfleet-code`, the Twigpine git node, is capped at 20 connections, the
  lowest it starts with; it was able to open up to 88.

## 2026-10-27 — Header lab: the crown has no frame

- The crown beside the site name in the header lab (`/animations/header-footer`) drew a
  1px frame that showed as a light ring on a dark page. It now stands alone, the same
  size. From Keyfleet's header (Keyfleet 3a37be86, after Sean asked for the ring to go).
  Keyfleet's other two header fixes do not apply here: the nine-dot button is already
  44×44, and icon names are hidden below 48rem and end inside the screen above it.

## 2026-10-27 — Releases on the shared database take turns

- `scripts/deploy.sh` now runs the build and release under
  `lockf -k /tmp/regent-shared-db-release.lock`, the lock every site's deploy takes on
  the founder's Mac, so a release waits for any other to finish. Keyfleet found the gap:
  Fly lists a release only once its build is done, so at 03:39Z Patchbay v275 was
  building unseen when Keyfleet's check found nothing in progress, and the two swaps
  overlapped by about a minute. ash-data says the same for releases, secrets changes and
  restarts run by hand; the release-list check stays for releases started elsewhere.

## 2026-10-27 — The site serves through the database's pooler

- The running site connects to the shared database's pooler
  (`pgbouncer.dzx6qo6xqzvojpv5.flympg.net`, transaction mode) instead of its direct
  address, with `prepare: :unnamed` and each connection replaced after nine to ten
  minutes. The pooler opens at most 50 real connections (plus a reserve of 10) for every
  site together, so a release's second machine no longer adds load on the database's own
  limit. Production admits only the pooler for `DATABASE_POOLED_URL`; release commands
  stay on the direct address. Sean's decision RELEASE-NO-WAIT (27 Oct, "1. a").
- Credits and agent changes from other sites arrive on one connection of the site's own
  on the direct address (`AshTemplate.SharedChanges`, shown as `ash-template-listen`),
  which both listeners share; the pooler drops listening. elixir-utils 85d05a7: the
  listeners take the required `notifications:` setting instead of opening their own.
- ash-data describes the standard for every site. The one-release-at-a-time rule stays
  until every app serves through the pooler.

## 2026-10-27 — keyfleet-code's connections

- ash-data: `keyfleet-code` holds at most 10 connections since its v5 (c9a59ea), not 20,
  and turns off sqlx's statement cache when it serves through the pooler.

## 2026-10-27 — Homepage hero: Enter App and WebMCP Tools

- The homepage hero's main button is Enter App, opening `/app`. At rest it shows the
  marks a main button shows on hover in dark (Powder Blue corners, Tangerine cuts), and
  on hover the Powder Blue runs on into two full L-edges. WebMCP Tools beside it is the
  secondary button and opens the same tools list. `AgentTools.button` takes its own words
  and classes for it; the footer's count button is unchanged. Copied from regents.sh
  572230a1 (v229, Sean 27 Oct: "add this as the primary CTA in the hero 'Enter App', and
  'WebMCP Tools' as secondary").

## 2026-10-27 — Agent list and agent window: clearer words and layout

- design-system 18a3c65 and 0c72c96: each agent row shows the whole name, with the address, its
  copy and explorer controls, See Actions and Unpair on the line under it. The agent
  window explains the agent address (made with SIWA; where its key lives depends on the
  app running the agent), names its parts Allowed Agent Actions, Spending and Activity,
  sets "It never uses your wallet." as a quote, links Spending to the Account page and
  says "Your agent’s actions will appear here." while there are none.
- The row's button is now See Actions (was See what it has done). Sean, 27 Oct.

## 2026-10-27 — A wallet press certain to fail is never handed to the wallet

- Credits: a Buy pressed before its steps reached the page asks the server for them.
  The reply now leaves out a Buy that the fresh build finds certain to fail (no USDC,
  or no approval on the chain yet); the button shows why instead of opening the wallet.
  From Keyfleet 1f4049bc (Sean, 27 Oct: Mark present opened a Privy wallet holding no
  Keys, and the chain refused it). The onchain example blocks nothing, so it is unchanged.
- onchain-buttons skill (hook-pattern): the press path says the same. New property check
  `platform/test/ash_template_web/credits_press_test.exs` (fails on the old reply), listed in
  `docs/feature-map.md`.

## 2026-10-27 — A refused sign-in reloads the page once

- When the server refuses a sign-in and drops the browser's session, the page
  reloads once and lands signed out. Before, the old page's live connection,
  told by the server to drop, could ask for a new session while the reload was
  already on its way. That late answer replaced the reloaded page's cookie, its
  connection was refused as stale, and the page loaded a third time.
- `holdAdoptionWhileLeaving` in `platform/assets/js/auth_lazy.ts`, installed in
  `platform/assets/js/app.ts`: from `beforeunload` on, a page's held live
  connection asks the server for nothing; the page that replaces it reads its own
  session. Ported from Keyfleet b19ab5be, where the rejected-bearer browser test
  failed 3 of 17 runs alone before and passed 40 of 40 after. New check
  `platform/assets/test/session_leaving.test.ts` (fails without the change),
  listed in `docs/feature-map.md`.

## 2026-10-27 — Swarm city: room for 24 agents

- The swarm city now draws up to 24 agents, each with its swarm and trail, up
  from 16 (Sean, 27 Oct: "do 24"). With 24 the districts still read clearly on a
  wide screen and at 390 and 320 wide. Keyfleet's copy carries the same change.

## 2026-10-27 — Swarm city: agents keep their size on phones

- An agent's smallest size now follows the shorter side of the picture, so on
  a tall phone the agents are as small beside the city as on a wide screen
  instead of covering it. Keyfleet's copy carries the same change.

## 2026-10-27 — Pooler trusted by its own authority; releases no longer take turns

- The shared database's pooler presents a certificate from the cluster's own
  authority (`postgres-operator-ca`, valid to July 2036) issued to the cluster's
  internal name, which is why the 27 October release (v113) could not connect.
  Pooler connections now verify against that one authority
  (`platform/priv/certs/regents-platform-prod-pooler-ca.pem`) and accept only
  `pgdb-dzx6qo6xqzvojpv5-pgbouncer.pgdb-dzx6qo6xqzvojpv5.svc`. The direct address
  keeps its public certificate check. Proven from the template's machine before
  release: a connection through the pooler with these settings succeeds.
- The listening connection hands Postgrex.Notifications the login's parts instead
  of a URL, which it does not read (v113's "missing the :database key").
- Removed the take-turns release lock from `scripts/deploy.sh`, the README and the
  ash-data skill (Sean, POOLER-CERT c): the pooler, not a lock, protects the
  database's connections. Sites still on the direct address drop the lock as they
  move to the pooler.

## 2026-10-27 — The pooler hears only the connection's name

- v115 (d615f81) connected through the pooler with the pinned authority, then the
  pooler closed every connection: it refuses any startup setting but
  `application_name` ("unsupported startup parameter: statement_timeout"). Rolled
  back as v116 (f76f138) within about two minutes.
- The serving connection now sends only its name. The three limits (statement 15 s,
  lock wait 5 s, idle open transaction 15 s) move onto the serving login itself
  (`ALTER ROLE CURRENT_USER SET …`, run by that login on the direct address), which
  the ash-data skill now describes; that database change waits for Sean's go.
- Proven on the template's machine with this commit's own settings: through the
  pooler a query and a transaction lock succeed, and the listening connection on the
  direct address hears a notice.

## 2026-10-27 — Amounts shown the one Regent way

- elixir-utils 78f92d5 (RegentFormat 4187ef2, Points and Credits c6b520c, Anthropic
  error message 78f92d5). Sean: at 1 and above, the number with exactly 2 decimals;
  below 1, 3 significant digits; digits are cut, never rounded up.
- The Credits window's USDC balance, the Credits admin page's amounts and the
  example wallet's ETH balance use `RegentFormat`; the showcase's sample figures read
  "1,250.00". Amounts people type and on-chain titles stay exact.

## 2026-10-27 — Refunds ask for the exact amount again

- The Credits admin's refund lock and "Send exactly" line went through the shared
  amount format and read "4.12" for a 4.123456 USDC deposit; a refund is matched to
  its purchase to the millionth on chain, so an admin sending that would never
  close it. Both lines show the amount as exact as it was paid again; the purchase
  row keeps the shared format. Found by the regents.sh chief (f6930c94).
- credits_admin_test.exs locks and renders a 4.123456 refund (failed with "4.12"
  before, succeeds now).

## 2026-10-27 — Where visits come from and where they stop

- Two new visit lines, the same on every site (docs/logging-replay-plan.md):
  `arrival` (the first page of a visit once its page connects, by route and where
  it came from: chatgpt, perplexity, claude, gemini, copilot, google, bing,
  duckduckgo, x, linkedin, github, hackernews, reddit, site, other_site or direct,
  from utm_source else the referring site, never the address itself) and `step`
  (sign_in_opened, signed_in, pairing_code_shown, agent_paired, with the agent's
  harness for the pairing steps).
- A `tool.call` line names the program that called in `client`: webmcp,
  regents-cli/<version>, another program's <name>/<version>, other or none
  (Sentinel's request after two unexplained refused notebook calls on Keyfleet).
- The privacy page says what the visit count records.
- arrivals.spec.ts: a visit from a ChatGPT link writes one `arrival /notes chatgpt`
  before its first page line, a Sign in press writes `step sign_in_opened`, and a
  second page in the visit adds no arrival; visit_log_test.exs covers every source
  name and the client names.

## 2026-10-27 — Pages tell search engines what they hold, and when they change

- Design system bca0f09: `Regent.StructuredData` shapes the schema.org node a page
  adds beside the site graph (blog post, question or forum thread, data table).
  Pages pass it as `page_data`; the root layout joins it to the site graph
  (`PublicDocuments.structured_data/1`). The discussion showcase is a QAPage with
  its marked answer accepted.
- IndexNow (`AshTemplate.IndexNow`, Oban, `outside_calls` queue): with
  `ASH_TEMPLATE_INDEXNOW_KEY` set, an hourly job queues the sitemap once per release
  and `/indexnow-key.txt` serves the key; a site queues `submit/1` for a page it adds
  or changes. Refused lists stop for good; a busy answer waits ten minutes.
- Patchbay's AI-search requests 1 and 3 (control coordination/ash-template.md).
- index_now_test.exs; structured_data.spec.ts reads the rendered head on /docs and
  the discussion showcase; the walk opens /indexnow-key.txt.

## 2026-10-27 — Bring your agent to one page

- `/pair?to=<path>` (`AshTemplateWeb.PairLive`, inside the app frame): the side panel's
  pairing box with `start`, so the pasted message ends "Once paired, start at
  <origin><path>" (elixir-utils 6773781, `RegentAgents.PairingMessage.text/4`). `to`
  must be a page on this site: one leading "/", never "//" or "/\\", no spaces or
  control characters, at most 512 characters; anything else opens plain pairing.
  Signed out, the page shows the page the agent will start on and Sign in.
- The side panel's pairing box is unchanged: it passes no `start`.
- The agent guide (llms.txt) names the link and the closing line.
- A site's own "Bring your agent" button links to `/pair?to=` with its page's path,
  URL-encoded.
- pair_live_test.exs covers which links are taken; pair_link.spec.ts pairs from a link,
  from a link to another site, and as a visitor; the walk opens /pair.

## 2026-10-27 — Bring your agent: the pairing box fits the page

- On `/pair` the pairing box keeps the width it has on a phone (24rem), so the ten
  agents' pictures stay together on a wide screen instead of spreading across it.
- The page the agent starts at wraps rather than running off a narrow screen.
- Below 22rem wide the pictures shrink to 2rem so all five in a row fit; at 320 the
  box ran 28px past the page's edge before.
- Styles only (`.pair-page` in pages/account.css); the words, the flow and the side
  panel's pairing box are unchanged. Checked headless at 1280, 390 and 320 in light
  and dark; pair_link and account walks pass.

## 2026-10-27 — A site's own pairing lines come before the start line

- elixir-utils `20ee197`: `PairingMessage.text/4` takes `setup:` (a site's own
  lines for that agent) and `start:` (the page from a pairing link), and always
  ends with the start line. The pairing box passes `start:`; the template adds
  no lines of its own. Keyfleet passes its check-in lines as `setup:`.

## 2026-10-27 — Browsers that send Global Privacy Control write no arrival or step lines

- `AshTemplateWeb.VisitLog` reads `Sec-GPC: 1`: such a visit gets no `arrival`, and
  `VisitLog.step/2` writes nothing for it, in the request (sign-in exchange, the
  browser's `sign_in_opened` report) and on its pages (the render context carries
  `gpc` into the LiveView's process, so the pairing box's steps are skipped too).
  Its other lines are written as before. Sean VISIT-SOURCES-PRIVACY a.
- The privacy policy's cookies section says so; its effective date is now 27 October 2026.
- New walk in `test/browser/arrivals.spec.ts` and a unit test in `visit_log_test.exs`.

## 2026-10-27 — Credits by card or Link through Stripe

- elixir-utils `2386ef9` (`RegentCredits.CardPurchase`, new table
  `regent_credits.card_purchases`, migration `20261027170554`): a Checkout Session in
  Stripe's Elements mode for the Credits plus the card fee the buyer sees
  (Sean CARD-FEE-RULES a); the Credits are added once from Stripe's record of the
  payment; a refund takes them back; a dispute takes them back and pauses card
  purchases while the account is below zero (Sean CARD-DISPUTE-KEYS a). Test keys
  open it to the Credits admins only, and their test payments add real Credits.
- The Credits panel's "Pay with" choice offers Card or Link while `STRIPE_SECRET_KEY`
  is set and the account may use it. Continue opens a purchase; the
  `CardCheckout` hook loads `@stripe/stripe-js` 10.0.0 only then and mounts Stripe's
  Contact Details and Payment Elements. Pay calls `confirm` on every press; on
  success the panel settles the purchase. Stripe's WebMCP tools come with its
  Elements.
- `POST /api/stripe/notices` (`AshTemplateWeb.StripeController`) checks the
  `Stripe-Signature` against the exact body and hands it to
  `RegentCredits.card_notice/3`; 404 without keys, 400 for a bad signature, 500 to
  have Stripe send it again.
- `sign_in` security profile: Stripe.js and Link's scripts, frames, images and API,
  from Stripe's published list.
- Stripe's return address is `/account/credits`; card and Link finish on the page,
  and Stripe's notice adds the Credits for any payment that leaves it.
- `lazy_html` (test only) so LiveView tests can read pages.
- New `test/ash_template_web/card_purchase_test.exs`: the panel's Continue and paid
  flow adds the Credits once, alongside the notice; a forged notice is refused; a
  person who is not an admin sees USDC only under test keys. Stripe itself is not
  reached by any check; the browser walk cannot load Stripe's form.
- Release needs the migration above (new table) and, to switch it on, the three
  Stripe secrets staged on the app. The public changelog gets its line when live
  keys are set; until then only the Credits admins see the choice.

## 2026-10-27 — Released v117: serving through the pooler, Credits by card ready

- Fly v117, image be65b7d (Sean's letters STRIPE-TEMPLATE-RELEASE a and POOLER-LIMITS a),
  live 20:18Z; rollback v116 (f76f138). Carries the pooler change and everything since
  f76f138 on main (24 commits), including visit lines with the Global Privacy Control
  rule and Credits by card or Link. Card payments stay off until Stripe's keys are set.
- Before the deploy, on the template's own login (`template-runtime`, used only by
  `ash-template-web`): statement 15 s, lock wait 5 s and idle open transaction 15 s are
  stored on the login (`ALTER ROLE CURRENT_USER SET …`), read back from `pg_roles`.
- From the be65b7d image on temporary machines that removed themselves: a connection
  through the pooler with the release's own certificate settings answered as
  `template-runtime` with 15s / 5s / 15s; `pending-migrations` printed only
  `shared-pending: regent_credits 20261027170554`; `migrate-shared` printed
  `applied: regent_credits 20261027170554` (table `regent_credits.card_purchases`).
  The release step migrated nothing new.
- Settings: `DATABASE_POOLED_URL` now names the pooler host (same login and database,
  changed on the server without showing it); `ASH_TEMPLATE_INDEXNOW_KEY` set. Both staged,
  then applied by the deploy.
- Before: full check on be65b7d 92 ExUnit, 24 JS, 292 browser steps (2 skipped).
- After: `/capabilities.json` reports be65b7d; the running site's database host is the
  pooler and its connections carry the three limits; `/`, `/account`,
  `/account/credits`, `/skill.md`, `/healthz` and `/api/v1/health` answer 200;
  `/indexnow-key.txt` serves the key; a Stripe notice answers 404 "takes no card
  payments" while the keys are unset. The only errors are the health check's refusals
  in the two seconds the single machine restarted.

## 2026-10-27 — Credits bought by card earn Points

- elixir-utils 9a015f8: a card or Link purchase tells the site when its Credits are
  added (`RegentCredits.Signals`, `:card_purchase_credited`). The Points listener
  (`AshTemplate.Points.Award`) records `credits.purchase_settled` from it with source
  kind `card_purchase`, and Points' check (`AshTemplate.Points.CreditsPurchase`) reads
  the card purchase: one Point per Credit, as for USDC, and nothing for the card fee
  (Sean, CARD-POINTS a). Credits a test card paid for earn no Points
  (`card_test_payment`). Points stay off until Sean approves the rule and start time.
- `platform/.env.example` names the three Stripe settings.

## 2026-10-27 — Ordinary work ships without asking

- Regent Workflow skill: "Act on your recommendation" now lists only protected work
  (sign-in, secrets, production data writes or migrations that change or delete
  existing rows or columns, wallets, staking, claims, money, contract changes).
  The side panel, pairing box and additive migrations are ordinary. An ordinary
  release is never a question or a "Blocked decisions" line: it is shipped, tested
  on the live site and reported afterwards with its rollback (Sean, 27 Oct 22:31Z,
  "the agents need more autonomy"; approved 22:49Z, AUTONOMY-RULE a).
- Release checklist: live first, small and reversible, every release names its
  rollback; Sentinel reads after release and before protected releases only;
  regression tests follow Sean's one-hour live confirmation (Sean, 27 Oct 22:28Z).

## 2026-10-27 — Layers: one stacking place per layer, and the grammar page

- Six layers name what sits on what: Ground, Sheet, Card, Panel, Window and Tip.
  The tokens come from design-system d53b8f1 (regent_ui's
  `design_system_tokens.css`): one stacking place per floating layer
  (`--rg-layer-card` 1, `-shade` 10, `-panel` 20, `-header` 30, `-tip` 50,
  `-skip` 60) and one shadow each for panel and tip, both `none`. Windows need
  no number: the browser lifts them above the page. Layers stay flat (Sean, LAYERS-DEPTH a): height shows in the edge,
  the fill and how a thing arrives.
- Hard cutover in product CSS: the shell's skip link, header, rail, side panels,
  footer, phone menu and its shade, the rail's tips, the Regents Products menu,
  the account popover and the Credits dialog's close button take their place
  from the tokens. The bottom bar never floats (card layer), so on a phone the
  open menu, the side panel and the shade cover it. The left column states no
  number of its own. The phone header sits above the phone panels, which start
  below it, so the account menu now opens over an open panel instead of behind
  it.
- Credits' "Where to spend" is a shared window (`Regent.Structure.dialog`
  opened as a popover): cut corners in place of its rounded box and soft shadow.
  The rooms menu loses its soft shadow too.
- With less motion asked for, a page's headline and its cards now fade in
  (`fadeIn` in the motion kit) instead of appearing with no change at all;
  windows, panels and menus are simply there, as before. A window opened as a
  popover now carries `data-settled` once it rests, like a modal one.
- `/showcase/grammar` has three views, each its own address: Nouns (the shared
  pieces by name), Verbs (`/verbs`: arrive, settle, open, press, leave, played by
  the motion kit, with a fade when less motion is asked for) and Layers
  (`/layers`: the six layers drawn in Regent's look, square with cut corners
  and hairlines, beside a table of each layer's edge, fill and arrival).
- Artwork that orders its own pieces (cubes, crown, hero, lab pages) keeps its
  numbers; they never meet the page's layers.

## 2026-10-27 — Released v118: layers, one stacking place each

- Fly v118, image e8ed190, live 23:18Z; rollback v117 (be65b7d). Ordinary work, shipped
  under AUTONOMY-RULE a after the template chief's review. Carries everything since
  be65b7d on main: card purchases earn Points (304fdac, CARD-POINTS a), the workflow skill
  text (88a6929) and the layers change (e8ed190, design-system d53b8f1). No migrations.
- Before: full check on e8ed190: 94 ExUnit (9 properties), 24 JS, 298 browser steps passed,
  1 failed (visits.spec.ts:89 on the phone, a known timing gap; 4/4 when run alone), 3 skipped.
- After, headless on template.regents.sh: `/capabilities.json` reports e8ed190; the home page,
  a room and the three grammar pages answer at 1280 and 390 with no page errors; header 30,
  rail 20 and footer 1 read from the layer tokens; a header tool's name shows at the tip
  layer; on a phone the open menu covers the bottom bar; with less motion asked for, the
  home headline settles fully visible.

## 2026-10-27 — Agents keep their own key; check-ins stop warning; amounts of any size render

- elixir-utils 7794682, all fourteen pins: every pairing message but ChatGPT's adds
  "If other agents share your computer, use your own key: begin every shell with export
  SIWA_AGENT_HOME=~/.siwa-agent/<runtime>", the folder named after the agent's runtime
  (`claude-code`, `codex`, `muse` and so on, `YOUR-RUNTIME` for any agent), so
  agents sharing one computer pair as separate agents (Sean, AGENT-KEY-HOME a). Grok Bot
  is told `/workspace/.siwa-agent`, the folder its guide here already names, because only
  `/workspace` survives its restarts. The template's pairing box adds no setup lines of
  its own, so nothing here repeated it.
- The same version stops every agent check-in logging "Missed 1 notifications in action
  RegentAgents.PairedAgent.touch": pairing, check-in and making a code run in
  `Ash.transact/2`. Listed in `docs/feature-map.md`.
- The same version shows amounts of any size exactly: 1e32 and above no longer crash a
  page (`RegentFormat.amount/1` and `token_amount/2` raised past 34 digits; Autolaunch
  report).
- The same version shows Points amounts exactly at any size.
- With codes out for two agents at once, an agent that pairs now shows under the code
  it used, and the other agent keeps its code. Before, the newest agent showed under
  whichever agent was on screen and the spent code was offered again (Autolaunch
  report). The pairing box asks the library which agent each code paired.

## 2026-10-27 — Addresses keep their own letters

- design-system 804c752: an address, ENS name or short address shows in its own letters
  wherever it sits. A row or button style that sets capitals, small capitals or wide
  letter-spacing no longer reaches it, and it always reads left to right. The shared
  address also gains a full form, every character and wrapping, for an address a person
  must check, and a compact form, the words and the copy icon only, for beside a small
  control in a narrow row. No template page uses those two yet.

## 2026-10-27 — Released v119 and v120: own agent keys, the right agent under each code, addresses in their own letters

- Fly v119, image 2933931, live 23:50Z; rollback v118 (e8ed190). Carries e6e100b (elixir-utils
  7794682: own agent keys, Grok Bot's key in /workspace, check-ins stop missing notifications,
  amounts of any size, the pairing box names the agent each code paired) and 2933931 (the
  visits walk waits for the page's line). No migrations.
- Fly v120, image 7de32ab, live 23:55Z; rollback v119 (2933931). Carries 7de32ab (design-system
  804c752: addresses keep their own letters; full and compact forms). No migrations.
- Ordinary work, shipped under AUTONOMY-RULE a, under the shared release lock after reading
  that no release was running.
- Before: full check on 2933931's tree and on 7de32ab's tree: 94 ExUnit (9 properties), 24 JS,
  299 browser steps passed, 3 skipped, at 1280 and 390 (Chromium; WebKit not run on the Mac).
- After, headless on template.regents.sh: `/capabilities.json` reports each commit in turn; the
  home page, Account, Notes and llms.txt answer 200 at 1280 and 390 with no page errors and no
  sideways scroll; Grok Bot's skill and the pairing line both name `/workspace/.siwa-agent`;
  the live stylesheet carries the address letter reset; the health check passes.

## 2026-10-27 — Motion lab panels take their layers

- The motion lab's sample drawer, sheet, shade, note, Share menu and sparks
  (`assets/css/pages/animations.css`) take the tip layer instead of their own numbers
  (30, 60, 65, 70, 80). On a site that shows the lab inside its shell, they now cover
  the header and sit under the skip link, which a keyboard reaches on top of them.
  Techtree found the skip link dimmed under the open drawer once it moved to the skip
  layer. Their shadows are the tip's, which is none.
- The header and footer lab's sample header sits at the card layer
  (`assets/css/pages/header_footer_lab.css`), enough to keep its Products menu over
  the page below it.
- Checked: a page check with a stand-in header and focused skip link around the lab
  at 1280 and 390 (drawer over the header, skip link on top for every panel), and the
  motion, windows, layout and pages walks, 299 steps passed (Chromium; WebKit not run
  on the Mac).

## 2026-10-27 — Released v121: motion lab panels take their layers

- Fly v121, image 1395f42, live 00:09Z on 28 October; rollback v120 (7de32ab). Carries
  1395f42 (the motion lab's panels and sparks at the tip layer; the header and footer lab's
  sample header at the card layer). CSS only; no migrations.
- Ordinary work, shipped under AUTONOMY-RULE a, under the shared release lock after reading
  that no release was running.
- Before: the motion, windows, layout and pages walks, 299 steps passed at 1280 and 390
  (Chromium; WebKit not run on the Mac).
- After, headless on template.regents.sh: `/capabilities.json` reports 1395f42; with a
  stand-in header and a focused skip link around /animations at 1280 and 390, the drawer,
  sheet, note and Share menu each sit at the tip layer with no shadow, the skip link stays on
  top and each closes again; the header and footer lab's header sits at the card layer; no
  page errors and no sideways scroll.

## 2026-10-27 — Pair New Agent always lands on the agent choice

- A page's Pair New Agent button now moves focus to the chosen agent (or the first) in the
  side panel's pairing box and scrolls its picture into view. With the panel already open,
  the press used to change nothing a person could see (Keyfleet report).
- `platform/test/browser/pairing.spec.ts` shortens the open panel so the agents are out of
  view, presses again, and checks the agent is focused and in view; it fails against the old
  button. Listed in `docs/feature-map.md`.

## 2026-10-28 — Released v122: Pair New Agent lands on the agent choice

- Fly v122, image 3df1d08, live about 00:25Z; rollback v121 (1395f42). Carries the Pair New
  Agent fix and 3df1d08, which restores v121's motion lab files and changelog on main after
  8b1e3b4 was committed from an older tree. No migrations.
- Ordinary work, shipped under AUTONOMY-RULE a, under the shared release lock after reading
  that no release was running.
- Before: full check on the fix: 94 ExUnit (9 properties), 24 JS, 301 browser steps passed, 3
  skipped, at 1280 and 390 (Chromium; WebKit not run on the Mac). The new pairing check fails
  against the old button.
- After, headless on template.regents.sh: `/capabilities.json` reports 3df1d08; the home
  page, Account, Notes and the motion lab answer 200 at 1280 and 390 with no page errors and
  no sideways scroll; the live script carries the new Pair New Agent step; the health check
  passes.

## 2026-10-28 — Shared changes: template first, Sean signs off, all sites at once

- Sean's rule of 28 Oct 06:40Z is in `skills/regent-workflow/SKILL.md` ("Shared changes"),
  replacing "Shared work across the five Ash sites": a shared change is built and tested
  here and released on template.regents.sh, Sean signs off the template's version, then it
  goes to all five sites at once and each go-live is watched. Signing off a shared change
  joins the list of things that wait for Sean. `skills/ash-stack/SKILL.md` and
  `skills/ash-signals/SKILL.md` say the same.
- The rollout files and the live check that reads each site's live commit are in the
  workspace's `control/rollouts/`.

## 2026-10-28 — Design and animation work uses the stacked layers, vgpu and Anime.js skills

- The Regent workflow skill now says every design, layout or animation task follows the
  stacked design language (the Layers section of the design system's style guide) and
  loads the vgpu-island and animejs skills.

## 2026-10-28 — No W-word openings in on-screen words

- Regent Workflow and ash-frontend skills: Sean's 28 Oct rule that headings, labels,
  tips, buttons, empty states and page titles never open with who, what, where, why or
  when. It had only been written into the local skills checkout; it is now on main for
  every session.

## 2026-10-28 — Sign-in stops missing notifications

- `AshTemplate.Accounts.SessionAuthority` runs sign-in, refresh, switching person and
  signing out in `Ash.transact/2` instead of `Repo.transaction/1`, so the updates
  inside send their notifications once the transaction commits instead of logging
  "Missed 1 notifications". A refused transition still keeps what it wrote (the
  first row of a new sign-in, and the revocation of a lineage whose count ran out),
  so its answer leaves the transaction wrapped and the answers callers see are
  unchanged.
- The test settings raise on a missed notification
  (`config :ash, :missed_notifications, :raise`).
  `platform/test/ash_template/accounts/session_authority_test.exs` walks sign-in,
  refresh, switching and signing out, and checks a lineage whose count ran out stays
  signed out; both tests fail against the old transactions. Listed in
  `docs/feature-map.md`. Sean gave the go on 28 October ("3. a").

## 2026-10-28 — Released v123

- template.regents.sh v123 runs `5a1fe29e` (the sign-in transaction fix), released at
  07:27Z after Sentinel's clear pre-read. Rollback: v122, `3df1d084`.

## 2026-10-28 — regents-cli 1.10.19, and always the newest

- Moved to regents-cli 1.10.19 (tag commit `02f89615c4d8ceaf4c6f597f07112e41f001adc6`,
  wheel SHA256 `935c21569a740d90ea7d6951584ab6de3757af8fa07e2302f5c01ef69e959080`):
  `REGENTS_CLI_REV`, the agent guide, `llms.txt`, `cli/COMMANDS.md`, `cli/README.md`
  and `cli.release` in `platform/priv/capabilities.json`. 1.10.19 carries this site's
  `commands.json`, OpenAPI document and tool manifest byte for byte.
- Sean, 28 October: every site is always on the newest regents-cli. The new
  `make check-cli-latest` (`scripts/check-cli-latest.sh`, part of `make check`) reads
  the newest release from PyPI and fails until the pin, the guide (release, commit and
  wheel SHA256), every install line and `cli.release` name it.
- The 44 operations still marked as waiting for a release now name the first release
  whose command matches today's (1.10.17 for all of them, read from each release's
  copy), so the agent guide no longer calls them not yet released. Dropped the four
  stale "next release" notes from `cli/COMMANDS.md`.

## 2026-10-28 — The newest SIWA on both sides

- `make check-cli-latest` became `make check-siwa-latest` (`scripts/check-siwa-latest.sh`):
  Sean's rule names SIWA, so besides the newest regents-cli it now also fails until the
  pinned elixir-utils commit contains the newest change to the SIWA library
  (`siwa/siwa-elixir/apps/siwa`, today `48a2e1c`). The template's pin `7794682` does.

## 2026-10-28 — Chiefs keep moving, improve Skills and review their threads

- The Regent workflow skill now says every chief keeps its threads moving, improves the
  Skills it uses and uses them itself, reviews the code it ships, and checks each
  thread's claims against evidence.

## 2026-10-28 — Workflow skill: release gate, second review, release record

- `skills/regent-workflow/SKILL.md` (Sean, 28 Oct 08:47Z, "1. a" in the siwa-server thread):
  a push or release runs only when the check passed, chained so a failure stops it; a
  sign-in, signing, keys, single-use or money change gets a reviewer who sees the code, not
  the author's conclusion, and every fix made during review or release gets its own review;
  each release ends with its record (health, logs from the release start, record commit,
  Sentinel's after-read, the lanes told). Release checklist renumbered.

## 2026-10-28 — An action only a person can do is a bug

- `skills/regent-workflow/SKILL.md` (Sean, 28 Oct 08:49Z): an agent may own a Privy
  account, so every action an account's owner can do is open to an agent through the
  website in a browser, WebMCP, hosted MCP and the regents CLI. Value transfer stays
  signed by the owner, and an agent owner signs with its own key.
- `skills/ash-webmcp/SKILL.md`: the agent inventory covers every owner action, with
  missing surfaces listed as gaps.
- `docs/agent-parity.md`: one row per action on its four surfaces, audited on
  `0ae11a7c`, with ten gaps and who closes each.

## 2026-10-28 — The SIWA check, after its review

An adversarial review of the two commits above found five things, all fixed here:
- The script names its three site-specific places at the top (the agent guide, the
  folders holding install lines, `capabilities.json`), so each site copying it sets
  those and keeps every check the same; the sites keep their guides at other paths.
- An install line ending a sentence (`regents-cli==1.10.19.`) no longer reads as another
  release; a `@elixir_utils_ref` line the script cannot read now says so instead of
  failing with a blank commit.
- The 44 operations name 1.10.16 as their first release, not 1.10.17: the release's copy
  of the commands is the same from 1.10.16 to 1.10.19. Where the entry above says the CLI
  carries this site's tool manifest byte for byte, it is the YAML API contract.

## 2026-10-28 — Claude as an agent on every site

- design-system moves to `cda974f` (from `804c752`, one commit): `Regent.Account` gains
  the picture for the `claude` harness. Pairings are shared across sites, so once anyone
  pairs a Claude through Keyfleet's connector, a site whose pin lacks it raised in the
  agents list and side panel for that person (`agent_mark` reads pictures with
  `Map.fetch!`).
- Every elixir-utils package moves to `14013e4` (from `7794682`): the agents library as on
  elixir-utils main, so it knows Claude as a kind of agent, with nothing of the Claude
  connector's sign-in changes, which wait for their own decision. Without it, a Claude
  pairing made on another site could not be read here at all. The template sets no
  pairing option, so nothing else changes.
- A test draws the picture for every agent kind the library knows
  (`platform/test/ash_template_web/agent_pictures_test.exs`), so the next new kind fails
  the checks here before it reaches a person's agents list.

## 2026-10-28 — Released v124

- template.regents.sh v124 runs `0b11a68e` (the SIWA check after its review, and Claude
  as an agent on every site), released at 12:33Z. The first try at 08:30Z was cut off
  mid-build and never went live. Live check: `/capabilities.json` names the commit and
  `cli.release` 1.10.19, `/healthz` answers 200, `/agents.md` names 1.10.19 and its
  source commit, and the home, agents, docs, account, connections, chat and discussion
  pages open at 1280 and 390 with no page errors and nothing wider than the screen. The
  logs since the release show only the machine's few seconds of restart. Sentinel's
  after-read is asked. Rollback: v123, `5a1fe29e`.

## 2026-10-28 — Asking not to be tracked starts no visit; questions read as questions

- A browser that sends Global Privacy Control (`Sec-GPC: 1`) starts no visit
  (`AshTemplateWeb.VisitLog`): it gets no `_visit` cookie and loses one it was given
  before, the page carries no `regent-visit` tag, and its requests and API calls carry
  no visit, even one the browser sends itself. It still writes no `arrival` or `step`
  line. Before, it kept the cookie and its visit id was on every page, tool and request
  line, so its visit could still be pieced together, which the privacy policy rules out.
  The same change regents.sh made (its 35ec4dc and 012b9cbf); the server checks in
  `platform/test/ash_template_web/visit_log_test.exs` and the walk in
  `platform/test/browser/arrivals.spec.ts` prove it, and the new cookie check fails on the
  old line. Listed in `docs/feature-map.md`.
- design-system moves to `6dcd85e` (from `cda974f`, one commit): a forum question with no
  replies and no marked answer is described to search engines as a discussion until it
  has an answer, instead of a question page with nothing to show
  (`Regent.StructuredData.discussion/1`, used by `/showcase/discussion`).
- `/capabilities.json` `build.release` names only the Fly image's tag (for example
  `0b11a68`), not the registry path and app name before it
  (`platform/config/runtime.exs`). A release still refuses to start without
  `FLY_IMAGE_REF`.

## 2026-10-28 — Released v125

- template.regents.sh v125 runs `14a8a3e4` (asking not to be tracked starts no visit;
  forum questions; the release tag alone), released at 12:53Z. Live check:
  `/capabilities.json` names the commit and `build.release` reads `14a8a3e`; `/healthz`
  answers 200; a browser sending Global Privacy Control, even with an old `_visit`
  cookie, leaves with no cookie and its page has no visit tag, while one without it
  gets both; home, agents, docs, account, connections, chat, notes and the discussion
  page open at 1280 and 390 with no page errors and nothing wider than the screen. The
  logs since the release show only the machine's six seconds of restart. Sentinel's
  after-read is asked. Rollback: v124, `0b11a68e`.

## 2026-10-28 — Agents mark their person's activity read

- First fix under "an action only a person can do is a bug" (`docs/agent-parity.md`, G9):
  "Mark all read" on `/app/activity` was the page's alone. A paired agent now does the same
  with signed `POST /api/v1/activity/read` and an empty body (`markActivityRead`), the
  browser tool `activity_mark_read` and the command `activity mark-read`, which arrives in
  the next regents-cli release. It runs the page's own Ash action
  (`AshTemplate.Activity.mark_all_read/1`), so it marks the person's notifications and no
  one else's, the person's open pages hear it as when they press the button, and it
  answers `{"marked_read": true}`; any other body is refused with
  `invalid_mark_read_request`. The OpenAPI documents move to 7.2.0.
- `cli/README.md` no longer says muting and chat stay on the website: muting has commands,
  and every action still missing one is a gap row in `docs/agent-parity.md`.

## 2026-10-28 — Released v126

- template.regents.sh v126 runs `4ca06873` (Agents mark their person's activity read),
  released 13:05Z. Checks on that exact tree: `make check` exit 0 (100 server tests, 9 of
  them properties; 24 script tests; the browser walk 301 passed and 3 skipped at 1280 and
  390 in headless Chromium; WebKit is not run on the Mac). The reviewer passed it.
- Live check 13:07Z: `/healthz` 200; `/capabilities.json` build.commit `4ca06873` and the
  `markActivityRead` row open; `openapi.json` 7.2.0 lists `/api/v1/activity/read`; an
  unsigned `POST /api/v1/activity/read` answers 401 `http_headers_missing`; home, agents,
  docs, account, connections, chat, notes and the discussion page open at 1280 and 390
  with no page errors and nothing wider than the screen. Sentinel's after-read is asked.
  Rollback: v125, `14a8a3e4`.

## 2026-10-28 — Bandit 1.14.1

- Moved the Bandit web server to 1.14.1, which closes EEF-CVE-2026-116078 (HTTP/2 DATA
  frames of one byte each make the server hold far more memory than the request body).
  Lockfile-only change: `platform/mix.exs` already allows it with `~> 1.14`, and the lock
  is what decides the version a release runs. Patchbay, Keyfleet and Techtree took the
  same line earlier today in their own repositories.

## 2026-10-28 — The card purchase check waits long enough on a busy machine

- `test/ash_template_web/card_purchase_test.exs` waits up to two seconds for the Credits
  panel's own tasks (Stripe's answer, then the Credits write) instead of
  `render_async`'s default tenth of a second. On a busy machine it failed about one run
  in three on main and on live v126 alike, with nothing wrong in the panel; eight runs
  in a row succeed with the longer wait.

## 2026-10-28 — The account menu replaces the side panel; pairing moves to the Account page

- Sean, 28 Oct 07:54Z: "instead of a sidepanel, do a upper right modal. and then the
  account route on all sites handles that privy user . and all account routes should be
  the exact same, with some local site versions shown first".
- The account's button at the top right opens the account menu (`Regent.Account.menu`,
  design-system side branch): a browser popover hanging under the button on the Tip
  layer, with the person's picture, name and wallet, their three most recently active
  agents (`AshTemplateWeb.MenuAgents`, was `PanelAgents`; the `MenuAgents` hook reads
  where each was last active each time the menu opens), Pair New Agent, Manage Account
  and Sign out. It hangs from the button by name (`anchor-name: --rg-account-menu` on
  `#account-chip`). Following a link in it closes it (`shell_panels.ts`); Escape or a
  press outside it does too.
- Any link to a #fragment of the page already open, and a page opened at one, bring
  what it names into view every press (`arriveAt` in `shell_panels.ts`). The pairing
  box still gives focus to the chosen agent, or the first, as v122 did, now from the
  menu, the Account page and the agent guides' link alike.
- The right side panel is gone: `#shell-aside`, its button, its grid column and slide,
  the `ash_template_aside` cookie, `<html data-aside>` and `data-aside-here`, the
  `data-aside-toggle`/`data-aside-open` handlers and the `#shell-pairing` hash. On the
  narrowest phones the account's button shrinks to its picture instead of giving way
  to the panel's button.
- The Account page uses the shared `Regent.Account.layout`: any parts only this site
  has first, then the account card and the agents full width, then Pair New Agent
  (`AshTemplateWeb.PairingBox`, `#account-pairing-box`) beside Credits and the public
  name. The page's own `.account-layout`/`.account-column` rules are gone. Pair New
  Agent under the agents moves down to it.
- Every word that sent people or agents to "Pair New Agent in the side panel" now says
  "on their Account page": the refusal hints (`plugs/agent_wallet.ex`,
  `rooms_controller.ex`), `:regent_mcp_agents` in `config.exs`, `capabilities.json`, the
  agent guides (link `/account#account-pairing`), `llms.md`, `agents.md` and each agent's
  page, `docs.md`, `about.md`, `build-skill.md`, `site_tools.ex`, the API contract and
  `openapi.json`, and `cli/COMMANDS.md` and `cli/commands.json`. The matching
  elixir-utils `regent_agents` hints change on their own side branch.
- Walks: `account_menu.spec.ts` replaces `side_agents.spec.ts` (three agents and Manage,
  placement under the button at 1280, 2000, 390 and 320, Escape, Manage Account and
  Pair New Agent closing the menu, the bottom bar covered on a phone); `pairing.spec.ts`
  works on the Account page's box; `layout.spec.ts` drops the side panel's checks.
  The walk's server gets ten minutes to start (`playwright.config.ts`), since a busy
  machine can take more than the old three for its three mix starts.
- When the person's agents can't be read, the account menu and the Account page log a
  warning naming the kinds of failure (never its words, which can hold the person's id),
  so the live site's logs show it instead of only a quiet "unavailable".

## 2026-10-28 — The phone menu covers the bottom bar too; two lab shadows on the Tip layer

- On a phone, while the menu is open, the bottom bar is out of reach as well as the page
  (`#shell-footer` goes inert with `#app-shell-scroller` in `app.ts`), so Tab and a
  press can no longer land on its links behind the menu. The walk in
  `test/browser/layout.spec.ts` checks both while the menu is open and after it closes.
- The motion lab's toast (`animations.css`) and the header-and-footer lab's product list
  (`header_footer_lab.css`) use `--rg-layer-tip-shadow` instead of shadows of their own,
  as the Layers rules ask.
- Carried from the design chief's `dm/page-behind-1028` (`d328dc2a`); its side-panel half
  is moot now the side panel is gone. The account menu needs no such step: it is a
  browser popover in the top layer, so nothing on the page can draw over it, and a press
  outside it closes it.

## 2026-10-28 — regents-cli 1.10.20

- Sean, 28 Oct 07:16Z: every site always on the newest. `REGENTS_CLI_REV` in the `Makefile`
  moves to `0e3768f5b92fe8210fb00fea0053bcb5e9c2afaf` (tag v1.10.20); the agent guide names
  1.10.20, that commit and wheel SHA256
  `55b242b41a86e4bd1952e1edb93e31e5cd718186e735867d4b276243f96179ad`; `capabilities.json`
  `cli.release` is 1.10.20; every install line (`agents.md`, `llms.md`, `cli/COMMANDS.md`)
  reads `uv tool install --python 3.14 regents-cli==1.10.20`, since 1.10.20 needs Python 3.14
  (one of its engines has no Python 3.15 wheel yet). `activity mark-read` is still marked
  for the next CLI release. `scripts/check-siwa-latest.sh` failed on main from the moment
  1.10.20 reached PyPI, as it should, and passes again with these pins.

## 2026-10-28 — Released v127

- template.regents.sh v127 runs `b204e320` (Bandit 1.14.1), released 15:46Z under Sean's
  TEMPLATE-V127 "8 a" (15:37Z). The reviewer passed it at 15:30Z.
- Live check 15:47Z: `/capabilities.json` build.commit `b204e320`; home, agents, docs,
  account, connections, chat, notes, the discussion page and `/api/v1/rooms` open with 200
  at 1280 and 390 in headless Chromium with no page errors and nothing wider than the
  screen (WebKit is not run on the Mac). Sentinel's after-read is asked. Rollback: v126,
  `4ca06873`.

## 2026-10-28 — Claude Duet's picture

- Sean, 28 Oct 15:37Z, answered the picture decision with the Claude Duet logo.
  `@design_system_ref` moves to design-system `b7a34d89`, where the `claude` harness (Claude,
  the connected app) draws `claude-duet.png`; Claude Code keeps its own picture.
  `test/ash_template_web/agent_pictures_test.exs` still draws every agent kind.

## 2026-10-28 — The tools card reads Techtree's and Keyfleet's new addresses

- Techtree (v201) and Keyfleet moved their browser tools list to `/capabilities.json`, and
  the old `/capabilities` answers 404, so the template's tools card showed neither site's
  tools. `AshTemplate.SiteTools` and the walk's offline answers
  (`test/browser/support/server/walk_offline.ex`) now read
  https://techtree.sh/capabilities.json and https://keyfleet.ai/capabilities.json. Reported
  by the Techtree chief, 28 Oct 14:50Z. regents.sh, Patchbay and Autolaunch still answer at
  their old addresses.

## 2026-10-28 — Released v128

- template.regents.sh v128 runs `2848406d` (the account menu replaces the side panel;
  regents-cli 1.10.20; Claude Duet's picture; the tools card reads Techtree's and Keyfleet's
  new addresses), released 17:35Z. Checks on that exact tree: `make check` exit 0 (100
  server tests, 9 of them properties; 24 script tests; the browser walk 310 passed and 4
  skipped at 1280 and 390 in headless Chromium; WebKit is not run on the Mac). The reviewer
  passed the account menu (`d7ead6ae`).
- Live check 17:36Z: `/capabilities.json` build.commit `2848406d` and `cli.release` 1.10.20;
  `agents.md` names 1.10.20 and `0e3768f5…`; `claude-duet.png` answers 200; the tools of
  Techtree, Keyfleet, Patchbay and Autolaunch load (15, 91, 55 and 18); home, agents, docs,
  account, connections, chat, notes, the discussion page and `/api/v1/rooms` open at 1280
  and 390 with no page errors and nothing wider than the screen. Sentinel's after-read is
  asked. Rollback: v127, `b204e320`.

## 2026-10-28 — The tools card reads regents.sh's new address

- regents.sh (`206f8c1f`, live 17:36Z) moved its browser tools list to `/capabilities.json`,
  as Techtree and Keyfleet did, and its old `/capabilities` answers 404, so v128's tools
  card could not read it. `AshTemplate.SiteTools` and the walk's offline answers now read
  https://regents.sh/capabilities.json. Patchbay and Autolaunch still answer at their old
  addresses.

## 2026-10-28 — Claude Duet's picture on the white tile

- `@design_system_ref` moves to design-system `99c99d14`: the paper around Claude Duet's
  picture and three stray corner marks are transparent, so it sits cleanly on the agent
  mark's white tile (reviewer, 28 Oct 17:38Z).

## 2026-10-28 — Released v129

- template.regents.sh v129 runs `b9d8ef1c` (the tools card reads regents.sh's new address;
  Claude Duet's picture on the white tile, design-system `99c99d14`), released 17:53Z.
  Checks on that exact tree: `make check` exit 0 (100 server tests, 9 of them properties;
  24 script tests; the browser walk 310 passed and 4 skipped at 1280 and 390 in headless
  Chromium; WebKit is not run on the Mac).
- Live check 18:05Z: `/capabilities.json` build.commit `b9d8ef1c` and `cli.release`
  1.10.20; the tools of all five sites load (Regents 25, Patchbay 55, Techtree 15,
  Autolaunch 18, Keyfleet 91); `claude-duet.png` answers 200; home, agents, docs, account,
  connections, chat, notes, the discussion page and `/api/v1/rooms` open at 1280 and 390
  with no page errors and nothing wider than the screen. Rollback: v128, `2848406d`.

## 2026-10-28 — The walk opens one page before its first check

- The first signed-in checks of a cold run sometimes timed out waiting for the page's
  buttons to be wired (rooms, messages and the harbour, on one run of 28 Oct). The server
  log of every run that day shows no failed agents read and no page crash or rejoin, so
  the cause was the newly started server's slow first pages. The walk now opens one
  signed-in room once before any check (`test/browser/support/warm_up.ts`, Playwright's
  global setup, which runs after the server answers), never retried; a page that still
  cannot wire itself fails the walk. The routing that keeps the browser on this machine
  is shared with it (`onThisMachine` in `test/browser/support/test.ts`). Reviewer, 28 Oct
  17:52Z.

## 2026-10-28 — Refusals link to their help page

- An agent refused as `agent_not_paired` or `person_not_here`, at check-in or at any door
  that needs its person, reads "Help: https://patchbay.help/errors/<code>" after the
  hint, Patchbay's page for that refusal (live since Patchbay v286, `80ea2e9b`).
  `RegentAgents.HTTP` carries the check-in refusals (elixir-utils `9539469f`, the change
  on `9da44bdc`, merged into elixir-utils main `4295e7ce`);
  `AshTemplateWeb.Plugs.AgentWallet` carries the others. The six examples in
  `openapi.json` and both contract copies say the same. Rebuilt on main from the held
  side branches (elixir-utils `34e87a7`, template `109b91ec`), which predate the Account
  page wording. Rollout: control `rollouts/2026-10-28-patchbay-help-links.md`.

## 2026-10-28 — Released v130

- template.regents.sh v130 runs `cc74b3f3` (the walk's warm-up page load and the v129
  record; test code only), released 18:06Z. Checks on that exact tree: `make check` exit 0
  (100 server tests, 9 of them properties; 24 script tests; the browser walk 310 passed
  and 4 skipped at 1280 and 390 in headless Chromium, no misses; WebKit is not run on the
  Mac). Live check 18:07Z: `/capabilities.json` build.commit `cc74b3f3`; the eighteen page
  loads at 1280 and 390 with no page errors and nothing wider than the screen; all five
  sites' tools load. Sentinel's after-read is asked (control `d52d6609`). Rollback: v129,
  `b9d8ef1c`.

## 2026-10-28 — Claude connector, behind one switch (side branch, not released)

- The elixir-utils packages are pinned to `aa5512f4` (branch `claude/mcp-self-calls-1028`:
  main `9da44bdc` merged with the connector's oauth and mcp_agents work).
  `regent_mcp_agents` joins as a dependency: `RegentMCPAgents.Plug` answers at `/mcp`
  with Claude's handshake, the 401 sign-in challenge, each connected account's own budget
  and the identity tools. `regent_oauth` and `regent_agent_access` carry `override: true`,
  since `regent_mcp_agents` names them by sibling paths. No new Hex package.
- One switch, `ASH_TEMPLATE_CLAUDE_CONNECTOR_ENABLED`, off unless `true`, turns on the
  sign-in under `/oauth` and `/.well-known/oauth-*`, `/mcp`, Claude in the pairing box
  and the pair request, and the Claude guide at `/agents/claude`. With the switch on, the
  boot stops unless `SIWA_HOSTED_SIGNING_KEY` is well formed. With it off, an agent's
  sign-in, pairing and rate limits are as before: the endpoint only adds a budget for
  `/mcp` paths (600 a minute from one address) and the `/api` budget is unchanged.
- The connector's sign-in signs, through the sign-in service, only `whoami`, `me` and
  `pair` for the account's one hosted identity, asked with the site's own key; the
  connection's Bearer token never leaves the site. Connecting again or refreshing keeps
  that identity and its one agent, a pairing code must be the authorizing account's own,
  only `check_in` moves when the agent was last in touch, unpairing on the Account page
  holds, and disconnecting at Connected apps revokes the app's access and refresh tokens
  at once. `platform/test/ash_template_web/claude_connector_test.exs` checks each through
  this site's endpoint; `docs/feature-map.md` lists them and the gaps left.
- Pairing and checking in when asked in a chat are supported. A check-in from a scheduled
  Claude task has not been tried, and Claude's guide says so.
- Claude's guide and the connector's refusal send people to Pair New Agent on their
  Account page. The pairing box uses the library's `Harness.offered/0`; its own copy is
  gone.
- Migrations: `20261014170000_add_oauth_provider` now calls `RegentOAuth.Migration.up()`
  (the shape a new database gets; production already ran it).
  `20261028120000_oauth_connector_tokens` (up only, `SET LOCAL lock_timeout = '5s'`) runs
  `RegentOAuth.Migration.V2`: it drops the token table's issuer and resource defaults
  (each code and token now has them written as it is issued) and rewrites every stored
  access token row in place as hashes. The template has OAuth rows on the shared
  production database, so the release that carries it waits for Sean's letter naming it.
  Tokens issued for the old resource stay refused and their apps connect again.
- Lifetimes stay the library's: a Bearer token lives at most an hour, a refresh token 30
  days, and a refresh token reused within 30 seconds of its rotation is only refused
  (`config/config.exs` notes where each is set).
- Not yet: the sign-in service's hosted signing allows the `patchbay` and `keyfleet`
  audiences only, so with the switch on here every signed tool call would be refused
  until siwa-server allows `ash-template`. Shared change: Sean signs off the template's
  version before any site takes it.

## 2026-10-28 — Claude connector brought onto main 2362ad83

- Merged with template main `2362ad83` (the help links on refusals; design-system
  `99c99d14`). elixir-utils moves to its main `09afad89`, which holds `aa5512f4` (the
  connector), pay with Credits' library work (`ff7927c0`) and the help links (`9539469f`);
  its files are the same as `4295e7ce`, where `make check` ran green. Reviewer,
  28 Oct 22:32Z: a re-pin with no other change needs no new review.

## 2026-10-28 — Titles are one or two words

- New founder copy rule beside the W-word one: every heading, eyebrow, tab, column
  header, `<dt>`, field label, step title and guide heading is one or two words, never a
  phrase (Sean, 22:34Z: "instead of 'Work that cites it' , write 'Citation'"). Written into
  `skills/regent-workflow/SKILL.md` and `skills/ash-frontend/SKILL.md`; the counterexample
  list, 89 real titles from Keyfleet and this template with their replacements, is
  `skills/regent-workflow/references/short-titles.md`. Skills only; the template's own
  titles in that list still need their sweep.

## 2026-10-28 — Credits balance in the account menu on the narrowest phones

- At 320px the header's Credits balance ("10.00 Credits", shortened to "10.00") pushed
  the header 15px past the screen (design reviewer, measured on `/showcase/preview`).
  Design chief's choice (b): narrower than 22.5rem the header leaves the balance out
  (`#shell-credits-button`, `assets/css/components/shell.css`) and the account menu shows
  it as one row under the wallet, in the header's words, through design-system's new
  `balance` slot (`3134bab0`). The row opens the same Buy Credits panel; the menu closes
  first, so focus returns to the account button when the panel closes
  (`assets/js/shell_panels.ts`). The phone header's rule that drops the word "Credits" now
  applies to the header's button only, so the row keeps it.
- Walk checks in `platform/test/browser/account_menu.spec.ts`: at 320 the header has no
  balance, the menu row reads "10.00 Credits", is 44px tall, opens Buy Credits, and the
  page fits the screen with the menu open; at 390 and 1280 the header keeps the balance
  and the row is hidden. Feature map and public changelog updated.

## 2026-10-28 — Skills: a timer loop becomes an AshOban sweep

- `skills/elixir-stack/references/oban.md` gains "A timer loop becomes a sweep", proposed
  by the Patchbay chief from its escrow Base reads and agent repairs: the next sweep is
  the retry (`max_attempts 1`, no `on_error` that leaves `where`), outside calls with
  `transaction?(false)`, one job per row, a declining guard ends `:ok`, the release note
  states the outside-call rate, and the old loop goes in the same change.

## 2026-10-28 — Agents chat with the assistant for their person

- G10 under "an action only a person can do is a bug" (`docs/agent-parity.md`): the chat
  with the site's assistant on `/chat` was the page's alone. A paired agent now lists its
  person's chats (`GET /api/v1/chat`, `listChatConversations`, `chat_list`, `chat list`),
  reads one 50 messages a page (`POST /api/v1/chat/{conversation}/history`,
  `listChatMessages`, `chat_read`, `chat read`) and sends a message in one or in a new chat
  (`POST /api/v1/chat/messages`, `sendChatMessage`, `chat_send`, `chat send`). The commands
  arrive in the next regents-cli release. The send runs the page's own Ash action
  (`AshTemplate.Chat.create_message`), so the person's allowance of 10 a minute, the
  assistant's streamed reply (the `:respond` trigger, now carrying an agent actor through
  `AshTemplate.Chat.ActorPersister`) and the person's open chat page all work as when they
  type it. Its `operation_id` becomes the message's id, so a retry answers the first
  message with 200 (`:earlier_send`). Another person's chat answers 404 `chat_not_found`,
  like one that does not exist. The message shows as the person's own: the chat is theirs
  alone. The OpenAPI documents move to 7.3.0.
- An agent unpaired after sending, before the assistant answers, may no longer read or
  answer its message, so its reply job gives up; the job reads its message with
  `:job_read` and ends the reply with `:fail_response`, both open to AshOban alone
  (`AshOban.Checks.AshObanInteraction`), and the reply is read and written as the assistant.
  The person's chat shows the failed reply instead of "The assistant is writing…" for good.
- `operation_id` is a private argument of `Chat.Message.create`, set only by the agent
  route, so the chat page cannot choose its messages' ids.
- `prepare_agent_request` now offers every signed browser tool. It had missed the room
  likes and reports, direct messages and polls; the list is now checked against the
  manifest when `AshTemplateWeb.Capabilities` compiles.
- An API refusal or form error from a rule that carries a value that is not text, such as
  the pattern behind "cannot be empty", no longer crashes while it is worded
  (`AshTemplateWeb.FormErrors`): only the values its words name are filled in.
- The compile-connected limit in `platform/mix.exs` moves to 36: `AshTemplateWeb.ChatController`
  is one more signed-agent controller reading AgentWallet's refusals at compile time.
- `cli/COMMANDS.md` leads each command with **Does:** in place of **What:**, under the rule
  that no bold lead opens with a W-word.

## 2026-10-29 — Five agent surfaces, and agents own accounts by their wallet

- Sean, 29 Oct 05:30Z, answered the agent-parity rule: every action needs all five
  surfaces (the website, WebMCP, hosted MCP, the Claude connector and the regents CLI),
  each built in ash-template first, and an agent owns its account through its own wallet
  (its SIWA wallet is the Privy login wallet; the site makes the account from its signed
  request). `skills/regent-workflow/SKILL.md` and `skills/ash-webmcp/SKILL.md` say so.
- `docs/agent-parity.md` gains a Connector column. The connector's identity tools move
  there from the MCP column, and two rows with a missing surface but no gap now name G5.

## 2026-10-29 — Released v131

- template.regents.sh v131 runs `65c6e26c`, released 05:53Z: refusals that say an agent is
  not paired or its person is not here link to their help page, the Credits balance moves
  into the account menu on the narrowest phones, and a paired agent chats with the site's
  assistant for its person. Checks on that tree: `make check` exit 0 (100 server tests,
  24 script tests, the browser walk at 1280 and 390 in headless Chromium; WebKit is not
  run on the Mac). Live check 05:56Z in headless Chromium: `/capabilities.json`
  build.commit `65c6e26c`; home, agents, account, rooms and pair pages answer 200 at 390
  and 1280 with the sign-in settings present, no page errors and nothing wider than the
  screen. The machine's health check passes; the boot log shows no crash. `bab38804`
  (docs and skills only) is on main and rides the next release. Rollback: v130,
  `cc74b3f3`.

## 2026-10-29 — Claude connector brought onto main 17fa9881

- Sean, 29 Oct 05:48Z, answered the connector decisions: 3 a (count the template's
  token rows, then the one-time rewrite, then the connector goes live with Claude still
  switched off), 4 a (a refreshed token's old one keeps working for 30 seconds) and 5 a
  (Claude on for the template once the connector is live and the sign-in service
  accepts the template).
- The connector branch (`cbe48cde`) merges with main `17fa9881` (v131 and its release
  record). elixir-utils stays at `09afad89`, the version the connector was reviewed on:
  it already holds the 30-second grace and contains the Credits library change
  `ff7927c`. Later elixir-utils main also changes how signed page tools are signed
  (`3bc18ae`), which the template takes only with its own agent-access change, so this
  merge does not move past it. design-system stays at main's `3134bab0`, which contains
  Claude Duet's picture (`99c99d14`).
- Not released by this merge: the release runs the connector migration, which rewrites
  the template's stored connector tokens once, so it waits for the read-only count of
  those rows first.

## 2026-10-29 — Signed-tools tests start with their own request budget

- Every test request comes from 127.0.0.1, so the whole server suite shared one /api
  budget of 120 a minute, and a late signed-tools test was now and then refused with
  429 (seen once in four runs on the connector merge). `signed_tools_test.exs`, the
  file that sends most of the suite's /api requests, clears the limiter's counters in
  its setup. The limit itself is unchanged. Test-only; nothing to release.

## 2026-10-29 — WebMCP trial runs to Chrome 162

- `skills/ash-webmcp/references/build.md` says Chrome's WebMCP origin trial runs Chrome
  149–162, as Chrome's trial registration page now says (reported by the Autolaunch
  release lead, 29 Oct; Autolaunch's token expires 29 Mar 2027). Docs only.

## 2026-10-29 — Sign out closes the account menu

- Sign out closes the account menu, so when the site can't be reached the note "Sign out couldn’t finish. Try again." shows under the account button with nothing over it. Before, the open menu covered it. Found by regents.sh's walk.
- The account menu walk aborts the sign-out request, presses Sign out and checks the menu is closed and the note is on top; it fails on the old code.

## 2026-10-29 — Released v132

- template.regents.sh v132 runs `637dcce8`, released 16:41Z on Sean's "1. a" (count, then
  release with the switch off). The Claude connector ships behind its switch, which stays
  off: `/mcp` and `/.well-known/oauth-authorization-server` answer 404. Sign out closes the
  account menu, so its failure note is on top. Production held 0 OAuth clients and 0
  tokens before the release, so the token-hashing migration ran on empty tables;
  `/app/bin/pending-migrations` answers none. Checks on that tree: `make check` exit 0
  (110 server tests with 9 properties, 24 script tests, the browser walk 315 passed and 5
  skipped at 1280 and 390 in headless Chromium; WebKit is not run on the Mac). Live check
  16:42Z in headless Chromium: `/capabilities.json` build.commit `637dcce8`; home,
  agents, account and pair pages answer 200 at 390 and 1280 with the sign-in settings
  present, no page errors and nothing wider than the screen. Rollback: v131, `65c6e26c`.

## 2026-10-29 — Chain numbers for Sentinel

- A chain event reader's pass, `[:ash_template, :indexer, :lag]` with `blocks`, becomes
  `health_indexer_lag_blocks` and `health_indexer_passes_total` by `indexer` and
  `chain_id` on the private metrics listener, in Autolaunch's shape. The template reads no
  chain events, so it reports none; the chain-events skill says each pass reports it.
- `health_wallet_unconfirmed_oldest_seconds` by `flow`: a site that sends from its own
  wallet names `unconfirmed_sends` in `config :ash_template, AshTemplateWeb.Telemetry`,
  and the site poller reads it every ten seconds beside the oldest job, logging and
  skipping a tick it cannot read. The template names none, so the step never runs and the
  age is never published here.
- `health_chain_request_failures_total` is unchanged. Sentinel's ON-8 handoff; the
  numbers reach the five sites in one rollout after Sean's sign-off.

## 2026-10-29 — Released v133

- template.regents.sh v133 runs `2e158726`, released 17:04Z: Sentinel's chain numbers
  (indexer lag and passes, unconfirmed sends by flow). The template reads no chain events
  and names no sending query, so neither row is published here. Checks on that tree:
  `make check` exit 0 (114 server tests with 9 properties, 24 script tests, the browser
  walk 315 passed and 5 skipped at 1280 and 390 in headless Chromium; WebKit is not run on
  the Mac). Live check in headless Chromium: `/capabilities.json` build.commit `2e158726`;
  home, agents, account and pair pages answer 200 at 390 and 1280, no page errors and
  nothing wider than the screen. Rollback: v132, `637dcce8`.

## 2026-10-28 — Agent access: AshAi tools, capability fields and operation keys

- AshAi moves to 1.4.1 (`~> 1.4.1`), which brings ash_json_api 1.8.0, websock_adapter
  0.7.0 and llm_db 2026.10.7. The chat assistant now names its own two
  tools, so it never reaches another domain's.
- The Rooms domain hands AshAi two tools, `rooms_messages` and `rooms_post`. They run
  `Message.room_messages` and `Message.agent_post`, the same actions `GET` and
  `POST /api/v1/rooms/{room}/messages` now call, so the browser tool, the command, the
  route and hosted MCP answer alike. The `/mcp` route is not mounted yet.
- `priv/capabilities.json` gains `contract_revision` and, per operation, `surfaces`
  (with a reason for each surface left out), `auth_modes`, `fresh_proof`, `actor`,
  `context`, `retry` and `lifecycle`; `/capabilities.json` adds each operation's
  `output_schema` from `/openapi.json`. The build stops on a hosted tool with no AshAi
  tool, an AshAi tool named like a browser tool but not hosted, hosted input that
  differs from the browser tool's, a public operation that needs proof, an
  operation-key retry with no `operation_id` field, or a surface left out with no
  reason. The agent guide's operations table gains Surfaces and Proof columns, and its
  heading is now "Agent operations".
- An agent's room post spends its `operation_id` once in the new `agent_operations`
  table, in the same transaction as the post. The message's id is no longer the key.
  The same key with another room or other text answers 409 `idempotency_conflict`, and
  after its message was deleted 410 `message_removed` with that message's `id`; two
  calls with one key at once post one message. `read :earlier_post` is gone. The
  OpenAPI documents move to 8.0.0. The migration
  `20261028154117_agent_operations` needs Sean's letter naming the release before it
  runs in production.
- The compile-connected limit in `mix precommit` moves from 35 to 39: the new resource,
  the two actions' modules, and the capability check naming the chat domain whose tools
  are never hosted.
- Review fixes: the key's fingerprint is taken from the text as the message stores it
  (blank lines squashed), so a retry with the text the first answer gave back replays
  instead of answering 409; the property test now always sends text with blank lines,
  and fails on the earlier fingerprint. `agent_post` takes the client address from
  every caller's context, never optionally. The build now stops unless `hosted_mcp`
  is marked on exactly the operations whose browser tool is an AshAi tool, both ways;
  the chat assistant's own tools are never hosted. `interfaces.hosted_mcp` names the
  hosted tool. The agent guide's "Who may" column is now "Allowed", and the three
  profile rows say "Not for agents yet." where they said only the person does this.
- This change releases together with the `/mcp` mount (agent access work item 5),
  never before it: until then two operations would be marked hosted on a route that
  is not there.

## 2026-10-28 — Claude connector, behind one switch (side branch, not released)

- The elixir-utils packages are pinned to `aa5512f4` (branch `claude/mcp-self-calls-1028`:
  main `9da44bdc` merged with the connector's oauth and mcp_agents work).
  `regent_mcp_agents` joins as a dependency: `RegentMCPAgents.Plug` answers at `/mcp`
  with Claude's handshake, the 401 sign-in challenge, each connected account's own budget
  and the identity tools. `regent_oauth` and `regent_agent_access` carry `override: true`,
  since `regent_mcp_agents` names them by sibling paths. No new Hex package.
- One switch, `ASH_TEMPLATE_CLAUDE_CONNECTOR_ENABLED`, off unless `true`, turns on the
  sign-in under `/oauth` and `/.well-known/oauth-*`, `/mcp`, Claude in the pairing box
  and the pair request, and the Claude guide at `/agents/claude`. With the switch on, the
  boot stops unless `SIWA_HOSTED_SIGNING_KEY` is well formed. With it off, an agent's
  sign-in, pairing and rate limits are as before: the endpoint only adds a budget for
  `/mcp` paths (600 a minute from one address) and the `/api` budget is unchanged.
- The connector's sign-in signs, through the sign-in service, only `whoami`, `me` and
  `pair` for the account's one hosted identity, asked with the site's own key; the
  connection's Bearer token never leaves the site. Connecting again or refreshing keeps
  that identity and its one agent, a pairing code must be the authorizing account's own,
  only `check_in` moves when the agent was last in touch, unpairing on the Account page
  holds, and disconnecting at Connected apps revokes the app's access and refresh tokens
  at once. `platform/test/ash_template_web/claude_connector_test.exs` checks each through
  this site's endpoint; `docs/feature-map.md` lists them and the gaps left.
- Pairing and checking in when asked in a chat are supported. A check-in from a scheduled
  Claude task has not been tried, and Claude's guide says so.
- Claude's guide and the connector's refusal send people to Pair New Agent on their
  Account page. The pairing box uses the library's `Harness.offered/0`; its own copy is
  gone.
- Migrations: `20261014170000_add_oauth_provider` now calls `RegentOAuth.Migration.up()`
  (the shape a new database gets; production already ran it).
  `20261028120000_oauth_connector_tokens` (up only, `SET LOCAL lock_timeout = '5s'`) runs
  `RegentOAuth.Migration.V2`: it drops the token table's issuer and resource defaults
  (each code and token now has them written as it is issued) and rewrites every stored
  access token row in place as hashes. The template has OAuth rows on the shared
  production database, so the release that carries it waits for Sean's letter naming it.
  Tokens issued for the old resource stay refused and their apps connect again.
- Lifetimes stay the library's: a Bearer token lives at most an hour, a refresh token 30
  days, and a refresh token reused within 30 seconds of its rotation is only refused
  (`config/config.exs` notes where each is set).
- Not yet: the sign-in service's hosted signing allows the `patchbay` and `keyfleet`
  audiences only, so with the switch on here every signed tool call would be refused
  until siwa-server allows `ash-template`. Shared change: Sean signs off the template's
  version before any site takes it.

## 2026-10-28 — Hosted MCP on AshAi

- `/mcp` is now the site's hosted MCP server, `forward "/mcp", AshAi.Mcp.Router`, serving
  exactly the tools `platform/priv/capabilities.json` marks hosted: `rooms_messages` and
  `rooms_post`, the same Ash actions, inputs, answers and refusals as the browser tools and
  the CLI, and the Claude connector's four identity tools.
- `AshTemplateWeb.Plugs.McpAgent` says who is calling (agent access spec 4.3): an agent's
  signature is checked by `AgentWallet` unchanged and the agent is the actor; the
  connector's Bearer token makes the connected app the actor, under its account's budget,
  and runs only the identity tools; both together get 401 `ambiguous_credentials`; neither
  may list the tools and read a room, and a call to a tool that needs a sign-in gets 401
  `agent_auth_required`. Every call carries the client's address key; answers are
  `cache-control: private, no-store`; a page from another site is refused.
- The identity tools are Ash actions on `AshTemplate.Agents.Connection`, over the
  library's `RegentMCPAgents` functions; the template no longer mounts
  `RegentMCPAgents.Plug`. A connected app can no longer read a room.
- Refusals are the tool's error, whose text is the HTTP refusal's JSON
  (`AshTemplateWeb.ToolErrors`). `[:ash_template, :mcp, :auth]` counts requests by how
  they came in and whether they were taken.
- The capabilities check allows a hosted-only operation, named after its tool, with its
  answer among the OpenAPI components (`ConnectedIdentity`, `ConnectedIdentityStatus`,
  `ConnectedIdentityPairing`, `ConnectedIdentityCheckIn`), and the `connected_app`
  authority with the `site_oauth` proof.
- While the connector switch is off, `/mcp` serves the room tools and refuses a Bearer
  token with 401 `delegated_access_not_enabled`, where it answered 404 before.

## 2026-10-28 — Hosted MCP review fixes

- Every `/mcp` request carries an agent's signature or a connected app's token; there is
  no anonymous MCP. With the Claude connector switch on, a request with neither gets 401
  `connection_required` with the `WWW-Authenticate` challenge, so Claude's first request
  starts its sign-in; with it off, 401 `agent_auth_required`. Reading a room without
  signing in is the HTTP API and the browser tools, which replace the spec's anonymous
  `/mcp` read (C02).
- `AshTemplateWeb.Plugs.McpAgent` refuses, before any credential is read and in the
  site's `{"error": {"code", "message", "hint"}}` shape: a query string (400
  `unsupported_query`), any address but `/mcp` (404) and any method but POST (405), a
  page on another site, `null` included (403 `origin_not_allowed`; no `Origin` goes on),
  a body that is not JSON (415) and a JSON-RPC batch (400 `batch_not_supported`), so one
  signature covers one call. The `:mcp` pipeline takes JSON only again. A signature is
  told apart with `Siwa.AgentAuthPlug.signed_request?/1`.
- A tool's input is checked against its action before it runs
  (`AshTemplateWeb.ToolErrors.check_input/3`, AshAi's `tool_argument_transformer`), so a
  bad input gets the HTTP route's code and words: `invalid_limit`, `invalid_author_kind`,
  `invalid_message`, `room_not_found`, and `identity_request_refused` for the identity
  tools. `RoomsController.page_refusal/1` is shared with it.
- `pair_identity` lists the harness the library takes (`claude`) and limits the name to
  100 characters and the code to 128.
- `/mcp` takes 120 requests a minute from one address, the API's figure, where it took
  600. A body over the limit and a form body point to the guide's Hosted MCP section.
- The router's MCP instructions are written in place, so it no longer depends on McpAgent
  at compile time; the compile-connected limit is 41 (the tools list and the input check).
  `Capabilities.sign_in_needed?/1` and `proof_headers/0`, and the context keys nothing
  read, are gone.

## 2026-10-28 — Hosted MCP: identity tools as listed, room read input, connector budget

- A tool listed with no inputs (`register_identity`, `get_identity`, `check_in`) runs
  when called as its schema says, with empty `arguments` or none: the input check reads
  a missing `input` as AshAi does. Before this, Claude's first call was refused.
- `rooms_messages` answers `invalid_input` for input that is not an object or names
  something the read does not take, where it answered `invalid_cursor`. A bad `after`
  still answers `invalid_cursor`.
- `/mcp` requests with a Bearer token share 600 a minute per address
  (`mcp_connected_address`), since Claude's connector calls from Anthropic's shared
  servers; other requests keep 120 a minute per address. Each connected account keeps
  its own 120 a minute.
- The batch test sends a JSON array, as clients do.

## 2026-10-28 — Signed browser tools take only their input

- elixir-utils moves to `5d6ccf6`: a signed browser tool now builds its request, asks
  the browser host's `window.regentsSign` to sign it, and sends exactly those bytes
  with the proof and no cookie. With no signer it sends nothing and answers
  `agent_auth_required`, naming `regents browser --site`; a signer's refusal is the
  tool's answer.
- Hard cutover in `platform/priv/tool_manifest.json`: each signed tool's
  `input_schema` is its own input (the former `operation_input_schema`, now gone), and
  `prepare_agent_request` is removed. `Capabilities` reads `input_schema`.
- `platform/assets/js/public_tools.ts` answers a refusal in the site's error shape, and
  explains a signer's incomplete answer.
- The public guide and the supported-host page say a signed tool takes only its input
  and the browser host signs it; the supported-host heading is now "Agent setups".
- `platform/test/browser/page_tools.spec.ts` proves the four cases at both widths.

## 2026-10-28 — Signed browser tools: review fixes

- elixir-utils moves to `6d0d40e`: a signer that fails (its browser host went away)
  answers `signer_unavailable`, and a call cancelled while the signer works answers
  `cancelled`; neither sends anything, so neither is reported as an unknown outcome.
- `public_tools.ts` names the site's own faults (`invalid_operation`, `invalid_path`,
  `invalid_request_header`, `unsupported_field_type`) as the site's, with their own
  hint, and explains a read sent a body, a bad raw body, and `.` or `..` as a name.
- `/agents.md` gains a Browser tools section on `regents browser`, which `/docs` links
  to; `/docs` lists the signed-tool change under Breaking changes, and the public
  changelog says it in plain words.
- The page tools walk no longer checks for the removed tool or the removed input
  shape; an unknown field (`colour`) proves an input is refused before signing.
- Released only with the regents-cli release that carries `regents browser`.

## 2026-10-29 — Hosted MCP: elixir-utils 860c1db, the site's own identity refusals

- elixir-utils moves to `860c1db` (claude/mcp-site-tools-1029; only `mcp_agents`
  differs from `3bc18ae`). The identity tools' titles are one or two words
  (Registration, Identity, Pairing, Check-in) and say whether calling again changes
  anything; `AshTemplate.Agents` passes `idempotent_hint` on to AshAi.
- A refused identity call is the tool's error with the site's own code, words and
  `retry_after` (`agent_not_paired` after unpairing, a rate limit), or the library's
  own refusal made before signing (`pairing_code_unknown`). Only a call with no
  answer keeps `identity_request_refused` and the `refusal:` words.
  `AshTemplate.Agents.Connection.Refused` carries the error.
- The library's site tools (`RegentMCPAgents.SiteTools`, `act/5`, the plug's `tools:`,
  `endpoint:` and `tool_limit:`) are not wired: the template's `/mcp` is AshAi behind `McpAgent`,
  not `RegentMCPAgents.Plug`. `docs/agent-parity.md` G11 has the plan for a connected
  app to act as its paired agent, and regent-workflow says a connected app that can
  only pair and check in is a gap.
- Side branch, uncompiled: the Mac runs `mix deps.get` and `make check`.
- `pair_identity` input its action can't take is refused with the library's own
  `invalid_request` words (`RegentMCPAgents.pairing_input_refusal/0`), as the library
  refuses a malformed pairing itself.
- The pin carries `RegentMCPAgents.sign/3`, the signing call G11's plan needs; the
  template does not use it yet.

## 2026-10-29 — Hosted MCP: a connected app works as its paired agent

Correction to the entry above: the connected app's site tools are now built, the Ash
way, and the library's own site-tool serving is gone.

- elixir-utils moves to `dea334b` (claude/mcp-site-tools-1029; only `mcp_agents`
  differs from `3bc18ae`): `RegentMCPAgents.address/1` gives the wallet of an
  account's hosted identity; `act/5`, `sign/3`, `SiteTools` and the plug's
  `tools:`, `endpoint:` and `tool_limit:` are removed.
- Consent asks for a second permission, `ash-template.agent` ("work here as the agent
  you paired"), and the sign-in challenge at `/mcp` names both.
- `AshTemplateWeb.Plugs.McpAgent`: a token with that permission whose identity is
  paired with the token's own account becomes that paired agent's actor
  (`AgentWallet.actor_for/2`, the actor a signing agent gets, with the token's
  principal as `connection`), its pairing checked again before the answer leaves.
  AshAi then lists and runs the agent's tools under the same policies; the identity
  tools stay the app's (`AshTemplate.Agents.Connection.Caller`). Otherwise the app
  keeps its identity tools alone, as before.
- `AshTemplate.Agents.HostedAddress` asks the sign-in service for the identity's
  wallet once per account on each machine and keeps it in ETS, so no call at `/mcp`
  waits on the service. The budget is `/mcp`'s own, 120 a minute per account.
- `postRoomMessage` lists `site_oauth` beside `siwa_request`; `Capabilities` lets an
  agent operation on hosted MCP name it, and the guide's proof words say so.
- Protected (sign-in): ships on Sean's go naming the final commit.

## 2026-10-29 — Hosted MCP: review fixes for a connected app's agent

- `McpAgent` spends the account's budget before it reads the connection's identity,
  so a call over the budget never reaches the sign-in service or signs the agent in.
- An identity that can't be read is refused with 503 `identity_unavailable`, never
  taken for an unpaired one; a database failure is logged as unexpected.
- `HostedAddress` keeps a failed read for a minute, so while the sign-in service is
  down each account asks it at most once a minute.
- The consent note says every app the person connects works as the same paired agent;
  the proof words say a connected app posts once paired.
- The compile-link budget in `mix precommit` is 43: the identity tools' policy check
  module (`Agents.Connection.Caller`) is one more compile-time link.

## 2026-10-29 — Released v134

- template.regents.sh v134 runs `5bf7cd58`, released 17:48Z on Sean's go for `7c75a17`:
  the hosted MCP door at `/mcp`, where a connected app works as the agent its account
  paired, merged onto main `932d8162` (v133). Its migration adds `agent_operations`;
  the release step ran it. `SIWA_HOSTED_SIGNING_KEY`, staged by the sign-in service,
  went out with it. `ASH_TEMPLATE_CLAUDE_CONNECTOR_ENABLED` stays off, so the sign-in
  metadata answers 404 and the agent guide names no connector.
- Checks on that tree: `make check` exit 0 (137 server tests with 11 properties, 24
  script tests, the browser walk 323 passed and 5 skipped at 1280 and 390 in headless
  Chromium; WebKit is not run on the Mac). Live check in headless Chromium:
  `/capabilities.json` build.commit `5bf7cd58`, `/healthz` ok, `/mcp` answers 405 to a
  page load; home, agents, account, the General room, the app and pair pages answer 200
  at 390 and 1280, no page errors and nothing wider than the screen. Rollback: v133,
  `2e158726`.

## 2026-10-29 — The pooler's limits, as they are in transaction mode

- The shared database's pooler has run in transaction mode since 16:27Z. Its limits are
  45 real connections plus a reserve of 10, 200 client connections, a client idle for
  60 seconds closed, and its own database connections replaced every 300 seconds.
- `AshTemplate.DatabaseConfig.serving/1`'s comment and the ash-data skill said the
  serving pool's nine-to-ten-minute reconnects ran ahead of a ten-minute pooler limit.
  The pooler has no such limit; the reconnects only keep the pool from reconnecting all
  at once, and the pool's idle pings (every second) keep each connection inside the
  60-second idle limit. Both now say so, and the skill gives the pooler's real figures
  (45, not 50) and notes that sending `pg_notify` through the pooler works; only
  listening needs the direct connection. No behaviour changes.

## 2026-10-29 — Releases keep taking turns until every site is pooled

- The ash-data skill said a site drops the shared release lock when it moves onto the
  pooler. An independent review of the pooler round found that, with every release at
  once, what stays on the direct address (listening connections, release commands,
  `keyfleet-code`) plus the pooler's 55 can pass the database's 97. The skill now says a
  site keeps the lock when it moves, and the lock goes from every site together once the
  count after the last move leaves room. Docs only.

## 2026-10-29 — What the shared release lock covers

- The ash-data skill now says what the release lock holds back: it is one file on the
  founder's Mac that every site's deploy script takes, so releases started there take
  turns across sites; a deploy started anywhere else, a restart from a secret set
  without `--stage`, and the template's own releases are outside it. The peak figures
  now count Keyfleet's graph machine (its own listening connection) and an admin login:
  about 114 with every release at once, about 92 with one at a time. Docs only.

## 2026-10-29 — The template's releases take turns again

- `scripts/deploy.sh` runs its build and release under
  `lockf -k /tmp/regent-shared-db-release.lock` again, the lock every site's deploy takes
  on the founder's Mac. It was dropped on 27 October when the template moved onto the
  pooler; while the five sites move, one release at a time leaves about 5 of the
  database's 97 connections spare, so a template release overlapping a site's could go
  over. The lock goes from the template and every site together after the last move. The
  ash-data skill says so. No release.

## 2026-10-29 — The nine-to-ten-minute reconnects have a reason after all

- Earlier today `AshTemplate.DatabaseConfig.serving/1`'s comment and the ash-data skill
  dropped the "ten-minute limit" behind the pool's nine-to-ten-minute reconnects,
  because the pooler has none. The limit is Fly's: when its proxy in front of the
  database restarts, it closes any connection still open ten minutes later, and Fly's
  client guide for Ecto recycles every nine to ten minutes to stay ahead of it
  (docs.fly.io/mpg/client-configuration). Both now say so. The skill also says Fly's
  dashboard changes only the pool mode, and that the pooler keeps at least 5 connections
  per login, apparently on each of two processes. No behaviour change.

## 2026-10-29 — Short titles and blog tables on phones (design-system a5fe5c4)

- Every title on screen is one or two words, and none opens with who, what, where, why,
  when, which or how: page titles, headings, labels, buttons, links, tips and the bold
  leads in the served Markdown. Copy only; no address, route, tool name or id changed.
  Among them: Bring your agent → Pair agent, Connect your agent → Connect agent, What's
  new → Changelog, Header and footer → Navigation, We can't find that page → Not found,
  Not open yet → Coming soon, Go to the homepage → Homepage, Where to spend Credits →
  Spending, and the footer's Agent guide links Setup steps and Site summary. Every row of
  the Template table in `skills/regent-workflow/references/short-titles.md` is now done.
- The public changelog page (`platform/priv/public/changelog.md`) is on screen, so its
  past bold leads were shortened too, with the body of each entry carrying what the old
  lead said. Entries in this file are a record and were not changed.
- `scripts/readiness.sh` looks for the docs page's "Versioning" heading, and the route
  catalog handoff (`platform/priv/handoff/route-catalog.json`) is regenerated.
- design-system moves from 3134bab0 to a5fe5c4: at 40rem wide or less an article table's
  cells drop their 10rem minimum and their padding goes to 10px 12px, so a two-column
  table fits a 320px phone without splitting a word; desktop is unchanged. The pin also
  brings a0affdc (an address's copy icon and arrow stay on one line) and 84642bc (a
  discussion post's wallet author shows as an address with its copy icon).
- Checks: server tests 137 passed (11 properties); script tests 24 passed; the browser walk
  at 1280 and 390 in headless Chromium 322 passed, 5 skipped, 1 timeout under a machine
  load near 100 (a harbour page's address after Escape), and harbour plus windows run
  alone 42 passed, 2 skipped (WebKit is not run on the Mac); required fixes and the CLI
  command check pass. `make check-siwa-latest` fails on main as it does here: elixir-utils
  094ebe8 (the site verify key merge, 20:45Z) is newer than the pin, and moving it belongs
  to the site verify keys release.

## 2026-10-29 — Released v137

- template.regents.sh v137 runs `b90e680c` (short titles, and design-system a5fe5c4 for
  article tables on phones), released 21:19Z under the shared release lock on one machine,
  as before. No migration.
- Live check in headless Chromium: `/capabilities.json` build.commit `b90e680c`, `/healthz`
  ok; home, pair, changelog, agents, showcase, USDC payments, Privy sign-in, discussion,
  navigation and activity answer 200 at 320, 390 and 1280 in light and dark, each tab
  title matching its heading, no page errors and nothing wider than the screen; an unknown
  page answers 404 "Not found" with a Homepage button. The showcase's article table at
  320: cells 10px 12px with no minimum width, no word split across lines, the page never
  scrolls sideways and the three-column sample scrolls inside its own box; at 1280 it is
  unchanged (12px 16px, 10rem minimum). Rollback: v136, `5bf7cd58`.

## 2026-10-29 — Fixed labels put back: Regents embedded wallet, Pair New Agent

- The short-titles change above renamed two labels that are fixed by name; `0cb98339`
  puts them back. Account › Wallets names the wallet Privy makes "Regents embedded
  wallet" again (it read "Regents wallet"), beside "User wallet" for people who signed
  in with their own wallet. The pair page's title, its link label in the public pages,
  the route catalog handoff (`platform/priv/handoff/route-catalog.json`, regenerated),
  `llms.md`, the public changelog and the short-titles table say "Pair New Agent" (they
  read "Pair agent"). "User wallet", "Public Display Name", "Sign in" and "Credits" were
  never changed. So where the entry above says "Bring your agent → Pair agent", the
  label is now Pair New Agent.
- Checks: server tests 137 passed (11 properties), with
  `platform/test/ash_template_web/sign_in_wallets_test.exs` reading the "Regents embedded
  wallet" row; the browser walk on the account, pair, pairing, public name, addresses,
  agents, layout, credits and pages walks in headless Chromium at 1280 and 390: 241
  passed, 3 skipped (WebKit is not run on the Mac).

## 2026-10-29 — Live checks run the way an agent does, and a steadier walk

- `SIWA_AGENT_HOME=<the agent's key folder> SIWA_CLIENT=<its siwa_agent.py> make
  live-check` checks template.regents.sh the way a paired agent does
  (`scripts/live-check.sh`): `regents ash-template doctor` and `agents whoami` as that
  agent, then, in headless Chromium at 1280 and 390 wide (`platform/playwright.live.config.ts`,
  `platform/test/live`), the health page, the live commit from `/capabilities.json`,
  every public page and document in the walk's page map, and every read-only WebMCP tool
  the home page offers that takes no input, the signed ones signed with the agent's own
  key. The signer signs only the one request this checkout's manifest names for the tool
  being called, from the page's own frame, and the live page must run this checkout's
  commit and offer exactly its reads. It writes only the agent's own row on the site, when the agent was
  last seen (added the first time), and the check's pages send Global Privacy Control,
  so they start no visit. Pages that answer only on a developer's machine (the
  wallet and Credits labs) are marked `local_only` in `platform/test/browser/pages.json`
  and left out.
- `skills/regent-workflow` gains "Live checks", signed off by Sean at 15:41Z on 28 Oct:
  a live site is checked through the CLI as a paired agent and through WebMCP in headless
  Chromium, never with raw `curl`, and every report names the surface, the agent, the
  live commit and the result.
- `.claude/settings.json` is committed so those checks never prompt: the
  `regents ash-template` read commands, `make check` and its parts, `make live-check`,
  `mix test`, `mix format`, `mix compile` and the headless Chromium walk. Deploys
  (`scripts/deploy.sh`, `make release`), every `fly` command, release functions,
  sign-in (`regents auth`), every CLI command that writes, any CLI command given another
  `--base-url` (its signed request could be replayed at this site) and every SIWA client
  command still ask: no pattern can hold the SIWA client's arguments to reads. `.env`
  files and the agent's key folder are never read.
- The live check's first run found that the page's `polls_list`, `polls_show` and
  `agents_get` tools answered "The site could not be reached" without sending anything:
  the page kept its own list of public read addresses, and those three were missing from
  it. `public_tools.ts` now asks each public read at the route its manifest entry names,
  and the list is gone. The live check calls `polls_list`; the other two take input.
  A public read now refuses an empty, "." or ".." name in its address, as the signed
  tools do, and text that has no address form.
- The browser walk's server runs without the code reloader and live reload, as a release
  does, and builds into its own folder, `platform/_build/walk`, so the everyday
  development build is left as it is. The code reloader checks the build on every
  request and every live connection, one at a time. In one paired run on a busy Mac
  (load average about 100 to 205), with it on, a walk page took 0.5 to 12 seconds to answer,
  29 of 37 live connections gave up their socket for long polling after 2.5 seconds, and
  connecting took 3 to 28 seconds, past the checks' 5-second wait; with it off, pages
  answered in 4 to 35 milliseconds and all 40 connected on their socket in 0.1 to 0.35
  seconds.
- `motion.spec.ts`'s settle check no longer races the lab's note timer. The server takes
  a note away 3.2 seconds after sending it, and the check looked at the note from outside
  the page, so on a busy machine it could look after the note had gone. The page now
  records, frame by frame, each item and note that moved and then came to rest while
  shown; the check reads that record, and the new item must still be at rest at the end.
- The copy checks (`agents.spec.ts`, `addresses.spec.ts`, `agent_tools.spec.ts`) no
  longer race the copy button's answer, which shows for 1.6 seconds: the page records
  each answer a copy button shows, with the words on the button and in its status at
  that moment (`test/browser/support/copies.ts`), and each check reads the button's
  record before it reads the clipboard.
- Each browser walk check reaches the walk's server as its own visitor. The server limits
  each address to 120 API reads a minute, and the whole walk came from one address, so 20
  repeats of the tools window (six reads each opening) were refused with "429 Too Many
  Requests" and its copy-all button never woke. In the walk only (`config/dev.exs`), the
  server keys its limits by `Fly-Client-IP`, as production does behind Fly's proxy, and
  each check sends its own address from 198.18.0.0/15 (`test/browser/support/test.ts`).
  Production's rule and limits are unchanged.
- Basis: Sean, 29 Oct 20:49Z, "be on all of that work ... drive the work, complete it,
  dont ask me questions".

## 2026-10-29 — Released v138

- template.regents.sh v138 runs `14120655` (v137 plus the fixed labels put back),
  released 23:15Z under the shared release lock on one machine, as before; it waited its
  turn behind a Patchbay release. No migration.
- Live check in headless Chromium: `/capabilities.json` build.commit `14120655`,
  `/healthz` ok. At 320 and 1280, light and dark: `/pair` is titled and headed "Pair New
  Agent"; Account › Wallets, Account and Changelog answer 200 with no page errors and
  nothing wider than the screen; `/llms.txt` says "Pair New Agent" six times and "Pair
  agent" nowhere. Signed out, Account › Wallets asks you to sign in, so its "User wallet"
  and "Regents embedded wallet" rows are proven by the server tests and the browser walk's
  signed-in person, not live. Rollback: v137, `b90e680c`.

## 2026-10-29 — elixir-utils b375f122, and a connected app told to wait hears how long

- elixir-utils moves to `b375f122` on its main: the `dea334b` hosted-signing tools merged
  into main (`ce944e3`), a site's own 429 whose `Retry-After` names no whole seconds
  passed on as the site's answer, like any other (`69f0b9d`), and
  `RegentHttp.UnexpectedFailure` (`b375f122`).
- `AshTemplateWeb.UnexpectedFailure` is gone: every caller, and the one `attach_jobs/0`
  at start, uses `RegentHttp.UnexpectedFailure`, which writes the same lines. The
  library's property test covers it.
- When the sign-in service or the site answers an identity tool with 429 and the seconds
  to wait, the tool now answers `too_many_requests` with `retry_after` in those seconds, in
  the library's words (`RegentMCPAgents.Tools.wait/1`), instead of "The identity request
  could not be completed." `AshTemplate.Agents.Connection.Refused` carries the seconds as
  `wait`.
- Every wait an identity tool reports, from the signer or the site, is `retry_after` in whole
  seconds (`tool_errors_test.exs`).

## 2026-10-29 — The MCP address answers a GET for an event stream with 405

- The `:mcp` pipeline no longer runs `plug :accepts, ["json"]`. A client that opens
  `GET /mcp` with `Accept: text/event-stream`, as MCP clients do to look for a stream,
  got a bare 406 "not acceptable" error; it now hears the 405 "takes POST only" refusal
  with `Allow: POST`, and a body that is not JSON hears 415, whatever the caller accepts.
  The endpoint already answers `/mcp` in JSON, so nothing else changes; with the site
  closed, `/mcp` still says "not open yet" in JSON.

## 2026-10-29 — Released v139

- template.regents.sh v139 runs `e039f092` (live checks the way an agent does, and the
  steadier walk), released 23:22Z under the shared release lock on one machine, as
  before. No migration.
- Live check from a copy of `e039f092`: `SIWA_AGENT_HOME=/Users/sean/.siwa-agent
  SIWA_CLIENT=/Users/sean/keyfleet/claude-code/siwa_agent.py make live-check` exit 0.
  `regents ash-template doctor` held every check and `agents whoami` answered "paired"
  for the Claude Code test agent `0x5ff2..d164`; in headless Chromium at 1280 and 390,
  `/capabilities.json` named `e039f092`, 151 passed and 1 skipped (the tools are called
  once, from the desktop), and of the home page's 57 tools all 17 reads answered 200,
  `polls_list` among them. WebKit is not run on the Mac. Rollback: v138, `14120655`.

## 2026-10-29 — Released v140

- template.regents.sh v140 runs `017a3acd`: elixir-utils re-pinned to exactly `b375f122`
  (every line), `AshTemplateWeb.UnexpectedFailure` replaced by the library's, the
  wait-seconds refusal for identity tools, and `/mcp` answering a stream GET with 405.
  Released 23:25Z–23:29:55Z under the shared release lock, one machine. No migration.
  Rollback: v139, `e039f092`.
- Live check in headless Chromium: `/capabilities.json` build.commit `017a3acd`.
  `GET /mcp` with `Accept: text/event-stream` answers 405 `method_not_allowed` with
  `Allow: POST` (v139 answered 406 `not_acceptable`). An unsigned `tools/list` POST still
  answers 401 `connection_required` with the OAuth resource metadata. The template's own live
  check (`playwright.live.config.ts`), run as the paired agent claude-code: 151 passed,
  1 skipped (the phone copy of the tool test, by design). On the home page, 57 WebMCP tools
  are registered and all 17 input-free reads answer 200, signed ones included. The CLI half
  was not run: this agent has no CLI sign-in on the template.

## 2026-10-29 — Another app on Fly's private network no longer picks its own rate-limit address

- `AshTemplateWeb.ClientAddress` reads `Fly-Client-IP` only from an IPv4 peer: Fly's
  proxy reaches a machine over its private IPv4 address and writes that header itself
  (docs.fly.io/networking/app-services). Before, behind Fly, the header counted from
  any peer, so another app in the organisation reaching the machine directly over
  6PN, which is IPv6 and bypasses the proxy (docs.fly.io/networking/private-networking),
  could name any address and spend or dodge anyone's rate limits. Such a peer is now
  keyed by its own address. Every limit keyed by the client address (requests, `/mcp`,
  pairing, sign-in, OAuth, posts and search) goes through this one place.
- `client_address_test.exs`: the proxy's header is used, including as an IPv4 address
  mapped into IPv6; a header from a 6PN peer, or from an IPv6 peer written in the old
  IPv4-compatible form, is ignored; off Fly no header is read. `:behind_fly_proxy` is
  read when a request arrives rather than at compile time, so the test can set it.

## 2026-10-29 — Agents get their own tab

- The account's agents and Pair New Agent move from `/account` to their own page,
  `/account/agents`, the tab after Account (route `:account_agents`,
  `AccountLive.agents/1`, laid out by design-system `Regent.Account.agents_layout`,
  design-system `7a853f85`, where the list is headed Paired under the page's title). `/account` keeps the account card, Credits and the public
  name. The account menu's Manage opens `/account/agents`, its Pair New Agent and the
  agent guides' links open `/account/agents#account-pairing`, and the overview's Agents
  card opens the new page.
- New `AshTemplateWeb.AccountSite`: this site's own part beside each agent in the list
  and under the pairing box once an agent pairs. The template has none; a site with its
  own, such as Keyfleet's Keys, keeps it in its copy of this module, and the agents list
  rereads it on `site_changed: true`.
- Every hint, guide, tool description and command-line description that sent a person to
  Pair New Agent "on their Account page" now says "on their Agents page" (OpenAPI,
  capabilities, agent guides, `/llms.txt`, `/agents.md`, `/docs`, `cli/commands.json`).
  The connected identity's `account_url` still opens `/account`; its description now
  says the Agents tab is there. Browser walks open `/account/agents` for the agents and
  pairing, and `pages.json` lists the new page.

## 2026-10-29 — Released v141

- template.regents.sh v141 runs `816a5110`: `Fly-Client-IP` counts only from an IPv4 peer
  (Fly's proxy), so another app on Fly's private network keys by its own address.
  Released 23:44:57Z–23:52:41Z under the shared release lock, one machine. No migration
  (the release step ran and found none). Rollback: v140, `017a3acd`.
- Live check in headless Chromium: `/capabilities.json` build.commit `816a5110`. `GET /mcp`
  with `Accept: text/event-stream` answers 405 with `Allow: POST`; an unsigned
  `tools/list` POST answers 401 `connection_required`. The template's own live check as
  the paired agent claude-code: 151 passed, 1 skipped; 57 WebMCP tools registered, 17 of 17
  reads answer 200, the signed `agents_whoami` paired. Twelve `/api` requests in a row,
  each in a fresh browser, read a remaining budget of 119, 118, then 117 down to 108: one
  per request, so a visitor still has its own budget keyed by the proxy's header rather
  than the proxy's shared one.

## 2026-10-30 — Sites stay on the direct address

- The pooler's process count, read twice through the template's own running app (one
  read-only transaction each, 00:00:46Z and 00:06:15Z): `template-runtime` holds 10 real
  connections for at most 7 clients, two sets of five replaced on their own 300-second
  schedules. The pooler runs two processes, each keeping 5 per login, so a pooled site
  would hold 10 at rest against 5 to 7 direct and the five sites would not fit in 97.
- The ash-data skill now says so: sites serve on the direct address with a pool of 5 and
  send their three limits as startup settings, releases keep taking turns under the
  shared lock, and only the template serves through the pooler. The move part of
  `control/rollouts/2026-10-29-db-pooler.md` is closed, and the lock comment in
  `scripts/deploy.sh` no longer waits for a move. No code change, no release.

## 2026-10-30 — Released v143 (one-read probe) and v144 (probe removed)

- The client-address rule (v141) assumed from Fly's docs that its proxy reaches a machine
  over IPv4. To prove it on production, v143 (`523bf3ce`, side branch
  `probe/client-address-source-v142-1030`, never on main) was main `2ed295fb` plus one
  response header naming which source keyed a request's limits, never the address.
  Released 00:05Z–00:08:08Z. Read in headless Chromium at 00:08:18Z: `/api/health`, `/`
  and `/capabilities.json` each answered `x-client-address-source: client_header`, so the
  proxy is an IPv4 peer and visitors are keyed by `Fly-Client-IP`.
- v144 runs main `2ed295fb` (the Agents tab release `927ae6ea`, v142, plus a changelog
  line), released 00:08:34Z–00:09:09Z, which removed the probe; read at 00:09:18Z the
  header is gone. `GET /mcp` 405, the template's live check as the paired agent 151 passed,
  1 skipped. No migration. Rollback: v142, `927ae6ea` (with the client-address rule);
  without it, v140 `017a3acd`.

## 2026-10-29 — Connected apps keep the permissions they were given; a migration adds the agent one

- elixir-utils moves to `8cea309d`, its main with the OAuth change merged
  (`b375f122` plus `oauth/` only): the consent page only reads a connected app; it no
  longer rewrites the app's permissions while a person looks at it.
- Migration `20261029220000_oauth_client_scopes` gives every connected app registered
  before the agent permission both permissions, through
  `RegentOAuth.Migration.ClientScopes`, which only inserts. It runs in the release step,
  before the new release serves. Every token still needs the person's consent for each
  permission.

## 2026-10-30 — Released v145: connected apps keep their permissions

- v145 runs main `ac8258ac`, released 00:16:50Z–00:21:53Z. The release step ran migration
  `20261029220000` once (00:21:33Z, both inserts, "Migrated in 0.0s", exit 0) before the
  release served.
- elixir-utils `8cea309d` against the `b375f122` it replaces (`git diff --stat`):

  ```
   oauth/CHANGELOG.md                                |   6 +
   oauth/README.md                                   |   9 ++
   oauth/lib/regent_oauth/migration/client_scopes.ex |  53 +++++++++
   oauth/lib/regent_oauth/protocol.ex                |  25 +----
   oauth/test/regent_oauth/client_scopes_test.exs    | 127 ++++++++++++++++++++++
   oauth/test/support/site.ex                        |  14 ++-
   6 files changed, 209 insertions(+), 25 deletions(-)
  ```

  Nothing under `siwa`, `siwa-elixir`, `apps`, `ash_components` or `agents` changed.
- Live, headless Chromium: a new app registered itself (201, both permissions, no secret),
  its consent page opened signed out ("Sign in to connect", no console errors), and the
  same app with an unregistered return address was refused (400). `GET /mcp` 405, `POST`
  401; the live check as the paired agent 151 passed, 1 skipped, its 17 signed reads 200.
  Rollback: v144, `2ed295fb`.

## 2026-10-30 — decode-uri-component 0.5.1

- The override for `decode-uri-component`, which the wallet sign-in bundle reaches through
  WalletConnect's `query-string`, moves from 0.5.0 to 0.5.1 (GitHub alert GHSA-qr28-fpjm-wq7f:
  a long crafted address took quadratic time to decode in the browser). The lock changes in
  that one entry; `npm ls decode-uri-component` shows only 0.5.1. Sign-in reaches the
  Rainbow QR with no page-rule refusals or console errors, as before.

## 2026-10-30 — Released v146: decode-uri-component 0.5.1

- v146 runs main `052faf13`, released 00:34:29Z–00:37:24Z. No migration. GitHub's alert for
  GHSA-qr28-fpjm-wq7f closed itself at 00:34:17Z, when the commit reached main.
- Live, headless Chromium: /account, Privy's sign-in, "Continue with a wallet" and the
  Rainbow QR load with no page-rule refusals or console errors, the same as on v145. The
  live check as the paired agent 151 passed, 1 skipped. Rollback: v145, `ac8258ac`.

## 2026-10-30 — A code cube card copies its list

- Each face's card on the twin cubes page has a Copy as Markdown button once it holds a
  list: a site's card copies its tools, siwa-server's card each step with its command and
  the guide's address, under the card's own title, the way the agent tools window copies
  its list on this site and on regents.sh (whose main has no code cube copy yet). Checked by
  `platform/test/browser/code_card.spec.ts` at both widths.

## 2026-10-30 — Released v147: a code cube card copies its list

- v147 runs main `3de766a8`, released 00:59:55Z–01:05:07Z. No migration.
- Live, headless Chromium at 390 and 1280 wide: the regents.sh and siwa-server cards on the
  twin cubes page each show one Copy as Markdown button. Pressed live, the regents.sh card
  copied "# regents.sh : 25 WebMCP Tools" and its 25 tools; the siwa-server card copied
  "# siwa-server : Connect an agent" with each step and command. `GET /mcp` 405, `POST` 401;
  the live check as the paired agent 151 passed, 1 skipped. Rollback: v146, `052faf13`.

## 2026-10-30 — The homepage follows regents.sh's two columns of panels

- The homepage is regents.sh's as it runs live (a15edd32): the hero, with the tools button,
  a line for agents on the command line and the world cube, stands top right and stays in
  view while Mission, Products, Staking and How it works scroll past on the left; a phone
  reads the hero first. `home.css` and `world_cube.css` are regents.sh's files unchanged, so
  the cube sizes itself to the box it stands in; the cube lab pages make their stage that
  box. Staking reads regents.sh's sentence: a share of the USDC revenue in proportion to
  the REGENT staked, plus 20% a year in REGENT, for now.
- The template's own: its name in the hero and on the Mission panel, its line under the
  name, its header links, App and Enter App to /app, the command-line line to /agents, and
  Stake to regents.sh's staking page. The page's Markdown copy reads in the page's order.
- Checked by `platform/test/browser/homepage.spec.ts` (the hero holds while the sheets
  scroll at 1280 and 1440; with less motion it scrolls with them; at 320 and 390 it comes
  first) and `platform/test/ash_template_web/home_live_test.exs`. `scripts/drift.sh regents`
  finds the homepage files the same.

## 2026-10-30 — Released v148: the homepage follows regents.sh's two columns of panels

- v148 = template main `72938d15`, deployed 01:29:56Z–01:32:24Z, no migration.
- Live, headless Chromium at 390 and 1280 wide, template.regents.sh beside regents.sh: every panel
  and the cube stand in the same place and size at both widths, nothing overflows, and the words
  match apart from the template's own name, line, header links and link targets.
  `scripts/drift.sh regents`, with its live read through headless Chromium: the five homepage files
  the same, and the two live homepages' tabs, links and every word in the cube the same.
- The cube lab pages at 390 and 1280 stand as on v147; the twin cubes stage is 22 px taller at
  1280 for the longer staking sentence. `GET /mcp` 405, `POST` 401; the live check as the paired
  agent 151 passed, 1 skipped. Rollback: v147, `3de766a8`.

## 2026-10-30 — Addresses on Robinhood, on a test network, and long IDs

- The design-system pin moves to `968b12bb`, whose address primitive opens an address
  or transaction on Robinhood in Blockscout, leaves the arrow out on a test network
  with no explorer, and copies a long ID such as a Uniswap v4 pool ID with no arrow.
  Autolaunch asked for both for its stock page. The components page (`/showcase`)
  shows the four forms under Addresses, after Typography.

## 2026-10-30 — Released v149: addresses on Robinhood, on a test network, and long IDs

- v149 = template main `173bf681`, released 02:10:27Z, machine up 02:10:46Z, no migration.
- Live, headless Chromium at 390 and 1280 wide, the components page's Addresses card: the Base
  address opens Basescan, the Robinhood transaction opens Blockscout
  (`robinhoodchain.blockscout.com/tx/…`, "Open on Blockscout"), the test-network address and the
  pool ID copy with no arrow ("Copy the full address", "Copy the full ID"); nothing overflows.
- `GET /mcp` 405, `POST` 401; the live check as the paired agent 151 passed, 1 skipped.
  Rollback: v148, `72938d15`.

## 2026-10-30 — A test network is chain="test"

- The design-system pin moves to `df51d803`: the address primitive takes `chain="test"`
  for a test network with no explorer, in place of `chain={nil}`, and any other chain
  value raises when the page renders. The components page's test-network address now
  passes `chain="test"`, and an Ethereum address joins it, so the page shows all four
  chains. Every other address on the site uses the default (Base), and
  the Credits admin's transaction passes its purchase's chain, which is only ever Base
  or Ethereum.

## 2026-10-30 — Released v150: a test network is chain="test"

- v150 = template main `a5ac9a92` (design-system pin `df51d803`), released 02:29:14Z, no migration.
- Live, headless Chromium at 390 and 1280 wide, the components page's Addresses card: Base opens
  Basescan, Ethereum opens Etherscan, the Robinhood transaction opens Blockscout, the
  test-network address and the pool ID copy with no arrow; nothing overflows.
- `GET /mcp` 405, `POST` 401; the live check as the paired agent 151 passed, 1 skipped.
  Rollback: v149, `173bf681`.

## 2026-10-30 — The walk keeps every visit line

- The browser walk's server writes every log line its visit replay reads. Its log handler
  dropped lines past 500 a second without a word, so on a busy walk `visits.spec.ts` could
  miss a line of the visit it replays. The walk's handler now has that limit off; production
  is unchanged.

## 2026-10-30 — The homepage hero check opens each size fresh

- The walk's hero check opens each window size on a page of its own. LiveView remembers
  the window's scroll in the page's history and scrolls back to it when the page opens
  again, so the second size could start scrolled by the first.

## 2026-10-30 — Walk messages are new each run

- The like, report and message checks each write words with a short random tag, so a
  repeated check finds only the message it just wrote.

## 2026-10-30 — The walk's Report check has a room of its own

- The walk reports a message in "Walk Reports", a room only the walk's friend writes in.
  In General, other checks' messages could push the reported message out of the room's
  scrolling area while its menu was open; the menu then hides, and the tap landed on a
  message beneath it.

## 2026-10-30 — No note asks to switch wallets

- A wallet the signed-in account doesn't link is now ignored everywhere, as if no
  wallet were open (founder ruling, 21 Oct). The old note that named the other
  wallet and asked the person to switch is gone from the on-chain example, the
  Credits panel and the payments showcase. A press with no account wallet open sends
  nothing and names the account's wallets, asking the person to open one.
- A wallet picked in Privy's connect window while signed in now counts only when the
  account links it; otherwise it is forgotten.
- The on-chain buttons skill and the Privy and integration references describe the
  one rule. The shared payments library still carries its own switch note; that is
  listed in the template backlog as its own item.

## 2026-10-30 — Released v151: no note asks to switch wallets

- v151 = template main `34ed0e95`, no migration. Also carries the walk fixes `fdbdd3dc`,
  `fc13229e`, `b31bf6bf` and `4aaa6242` (test-only).
- Live, headless Chromium at 390 and 1280 wide: `/capabilities.json` names `34ed0e95`; the
  payments showcase has no "Other wallet" row and no page says a wallet "isn't linked";
  nothing overflows.
- `GET /mcp` 405, `POST` 401; the live check as the paired agent 151 passed, 1 skipped.
  Rollback: v150, `a5ac9a92`.

## 2026-10-30 — A wallet pick waits for the account's wallets

- Signed in, a wallet picked in Privy's connect window is now neither used nor
  forgotten until Privy has loaded the account's linked wallets. Once they are known,
  a linked pick is used and any other pick is forgotten. v151 decided "signed out" from
  an empty linked list, so a signed-in account whose wallets had not loaded yet, or
  that had none yet, still took any picked wallet. Signed out, the pick is still the
  page's wallet.

## 2026-10-30 — Released v152: a wallet pick waits for the account's wallets

- v152 = template main `00ca5492`, no migration.
- Live, headless Chromium at 390 and 1280 wide: `/capabilities.json` names `00ca5492`; the
  payments showcase and components pages load with nothing overflowing.
- `GET /mcp` 405; the live check as the paired agent 151 passed, 1 skipped.
  Rollback: v151, `34ed0e95`.

## 2026-10-30 — The bridge reads the account's wallets in one place

- `accountLinkedWallets` in `privy_bridge.tsx` (`8a67e588`) turns Privy's account into
  its Ethereum wallets, with a test; nothing a person sees changes.

## 2026-10-30 — Payments: every linked wallet pays as the account

- The shared payments library (elixir-utils `e4bc94b`) now takes a payment from any
  wallet the account links, with no special first wallet; a wallet the account doesn't
  link counts as none open, and the "switch wallets" answer is gone. A person signed in
  without a wallet can finish a payment made from a linked one. An agent still pays only
  with its own wallet. The payments skill's page row and finishing rule say so. The
  template does not use the payments library, so nothing here is re-pinned; Patchbay
  is the one site that calls it.

## 2026-10-30 — A message menu stays usable in a busy room

- On a phone in a busy room, new messages pushed an open message menu's message out of
  the room; the menu hid, but its choices could still be pressed, so a tap landed on a
  message beneath. Now, while a menu is open, its message stays where it is as messages
  arrive or messages below grow, so a press lands on the choice shown. The reader can
  still scroll; the message moves only as far as they scroll it, and scrolling the
  menu's button out of the room closes the menu, a tall message's too. Opening another
  message's menu leaves the room where it is, also on a phone, where the tap closes the
  first menu before it reaches the second (`platform/assets/js/hooks/conversation.ts`).
- When the reader closes the menus with a key or a press, the room goes back to the
  newest message if it rested there and they hadn't scrolled away. A finger's or a
  pen's tap waits for its click first, which the phone may move onto a button nearby;
  a tap with no click (a disabled button, or plain words on an iPhone) leaves the room
  where it is until the reader next presses or uses a key. A tap on a tip while a menu
  is open closes the menu and leaves the room where it is. A menu closed any other way leaves the room where it is: its button
  scrolled or moved out of the room, the page taking it off (a delete or a sign-out),
  or a tip opening under a resting mouse. Sending a message closes an open menu and
  shows the message sent.
- New walk check `platform/test/browser/busy_room.spec.ts`, at both widths, in a quiet
  room for each width that the walk's friend (now signed in too) fills; the Walk Reports
  room stays the report check's own. It fails on v152's code (the message leaves the
  room; a tall message's menu stays open) and passes on the fix. Eleven adversarial
  review rounds shaped the rule above; each step of the check fails when the part of
  the fix it covers is taken out.

## 2026-10-30 — Released v153: a message menu stays usable in a busy room

- v153 = template main `8f76bfe0`, no migration. It also carries `8a67e588` (the bridge
  reads the account's wallets in one place) and `224ebfeb` (payments: every linked wallet
  pays as the account).
- Live, headless Chromium at 390 and 1280 wide: `/capabilities.json` names `8f76bfe0`; the
  payments showcase and components pages load with nothing overflowing; the served page
  script carries the new message menu code, which v152's did not.
- `GET /mcp` 405; the live check as the paired agent 151 passed, 1 skipped.
  Rollback: v152, `00ca5492`.
- Not proven live: the busy room itself, which needs messages posted on the live site; the
  walk proves it at both widths. WebKit is not run on the Mac, so Safari's own behaviour is
  imitated in Chromium, not run.

## 2026-10-30 — Visit lines have a handler of their own

- A crowd's second of visit lines now reaches the site's output whole. Until now every
  line shared Erlang's default handler, which keeps 500 lines a second and, past 1,000
  waiting, lets the whole queue go: 1,500 presses in one second left one visit line, and
  the handler noted that it had dropped 1,171.
- Visit lines (`AshTemplateWeb.VisitLog.record`) carry the domain `[:visit]` (Elixir
  writes `[:elixir, :visit]`). `VisitLog.handler/2` is a standard output handler that takes
  only those lines. As the application starts it adds that handler
  (`config :ash_template, :logger`, `Logger.add_handlers/1`) and gives the default handler
  `VisitLog.default_filter/0`, which leaves visit lines to it; Elixir's own filters stay.
- The visit handler's limits (`platform/lib/ash_template_web/visit_log.ex`): 2,000 lines a
  second and 2,000 waiting before it drops (Erlang's defaults are 500 and 200), the crowd
  the site is built for; past 10 waiting each process waits for its line to be written
  (Erlang's default), which keeps the queue near the number of processes writing at once;
  past 4,000 waiting it lets them go, so a flood still cannot exhaust the machine. Every
  other line keeps the default handler and its stock limits.
- Same JSON shape as before in production, from both handlers, so Fly Sentinel reads it
  unchanged: the exact line the new handler wrote passes through Sentinel's own
  `FlySentinel.Logs.receive_line/1` (at `788ba14`, run locally) and is kept as an event.
- The browser walk writes its visit lines to `platform/tmp/walk-lines.jsonl` through the
  same handler, so the walk-only `burst_limit_enable: false` on the default handler is gone.
- New check `platform/test/ash_template_web/visit_lines_test.exs`: 1,500 visit lines from
  1,500 processes in under a second reach the output, each once, and an ordinary line is
  written once, by the default handler. It fails on `71259cad` (1 of 1,500 kept) and passes
  here. Feature map row under Visit lines.
- Capacity downstream, read only:
  - Fly Sentinel's writer has no queue limit: lines wait in its mailbox and are written in
    batches of 500 or each second, and a batch is lost only when the database refuses it,
    which it logs.
  - Fly publishes no limit for log shipping. Its logging docs give only the seven-day
    retention (https://fly.io/docs/monitoring/logging-overview/,
    https://fly.io/docs/monitoring/exporting-logs/). In September 2020, Fly staff wrote in
    its community forum that some apps were sending tens of thousands of lines a second
    and would be throttled, with no number given as a limit
    (https://community.fly.io/t/logs-no-longer-displaying/114). That is staff, not the
    docs, and well above 2,000 a second.

## 2026-10-30 — Released v154: visit lines get a handler of their own

- v154 = template main `92ae53ea`, no migration. Rollback: v153, `8f76bfe0`.
- Live, headless Chromium at 390 and 1280 wide: `/capabilities.json` names `92ae53ea`; the
  showcase pages load with nothing overflowing; `GET /mcp` 405; the live check as the paired
  agent 151 passed, 1 skipped.
- Fly's log feed after the release (`fly logs`, read only): 60 visit lines in the same JSON
  shape, each once, and no drop or flush notice from either handler.
- Not proven live: a real crowd of 1,500 at once, which would need live traffic; the check in
  `platform/test/ash_template_web/visit_lines_test.exs` proves it locally. WebKit is not run on
  the Mac.
- Shared change: the five sites take it from
  `control/rollouts/2026-10-30-visit-lines-handler.md`.

## 2026-10-30 — Pages fit a 320px phone

- The showcase's label and value lists (Addresses, the balance reading and Facts) made the
  page wider than a 320px screen, and at 390 a long label ran into its address. Each label
  and value now share a row, and the value drops under its label when the row has no room
  (`platform/priv/showcase.css`, `platform/lib/ash_template_web/live/showcase_live.ex`).
- The browser walk opens every page again on a touch phone 320 wide (`narrow` in
  `platform/playwright.config.ts`); every other page already fit.

## 2026-10-30 — Released v155: pages fit a 320px phone

- v155 = template main `80077a44`, no migration. Rollback: v154, `92ae53ea`.
- Live, headless Chromium: `/capabilities.json` names `80077a44`; all 34 public pages with a
  fixed address open on a 320-wide touch phone with nothing wider than the screen and no label
  over its value (the two labs that open only on the machine answer 404, as they should); the
  showcase pages at 390 and 1280 overflow nothing; `GET /mcp` 405; the live check as the paired
  agent 151 passed, 1 skipped. Fly's log feed after the release shows no error.
- WebKit is not run on the Mac.

## 2026-10-30 — The walk opens the connector's pages

- The browser walk registers an app with a long name and a long return address and opens
  its consent page at 1280, 390 and 320 wide, signed out and signed in, presses Allow,
  trades the code for tokens, then finds the app on Connected apps and disconnects it
  (`platform/test/browser/oauth.spec.ts`). Both pages already fit; nothing on them changed.
- The walk's own server turns the connector on, with a signing key made fresh each time it
  starts; only the development server started for the walk can do this
  (`platform/config/runtime.exs`).
- Connected apps and the consent page are listed in `platform/test/browser/pages.json`
  under the spec that walks them, since each opens only after an app has registered.

## 2026-10-30 — A sent message stays in view; a room no longer bounces at its ends

- Fault since 4 October, in rooms and in the chat with the assistant: on a phone, a message
  the reader sent could land below the conversation, out of view. On Send the room asked to
  scroll to its full height, which in a room whose newest message is at the bottom Chrome
  can round to a pixel past the end on a phone; a pixel off
  the end, Chrome holds the messages above in place as a message arrives, so the one just
  sent was pushed under the message box (in a headless Chromium phone, a 40-line message
  sent after four short ones began 327px below the room). The room now scrolls to exactly
  its end, 0, as it already did when a menu closes, and the message sits inside it
  (`platform/assets/js/hooks/conversation.ts`).
- Fault in v153: on a phone, a message's open menu could let its message slide a few pixels
  (up to 21 seen) after a new message arrived. A finger that drags a room past its newest
  message starts Chrome's bounce at the end; if a message arrives before the bounce has
  finished, the list is no longer at its end and Chrome plays the rest of the bounce as an
  ordinary scroll, a pixel a frame, which the menu took for the reader's own. In a plain test
  page in headless Chromium (touch phone, a drag 40px past the end, a message added 250 to
  400ms later) the list slid in 9 of 24 tries with the room's old `overscroll-behavior:
  contain` and in 0 of 24 with `none`; switching off scroll anchoring did not stop it (6 of
  15). The CSS Overscroll Behavior draft says `contain` keeps the element's own bounce and
  `none` turns it off (https://drafts.csswg.org/css-overscroll-1/).
- Rooms and direct messages no longer bounce at their ends (`overscroll-behavior: none` in
  `platform/assets/css/pages/rooms.css`). The menu code is unchanged: every scroll it did not
  make itself is the reader's, so a finger's glide after it lifts, the scroll bar, Tab, find
  in page and a screen reader all move the message with the room.
- The busy-room check (`platform/test/browser/busy_room.spec.ts`) drags back past the end
  as a hand does, allows the room's one-pixel rest at its end, rests the mouse on the room's
  tip with `hover()` so the sticky page head cannot cover it, and ends with the reader going
  back toward the newest message with the menu open: a quick swipe on the phone, whose glide
  goes on after the finger lifts, and Shift+Tab from the message box on the desktop.
- The same check also failed about once in ten walks on the desktop, and there the fault was
  the check's: its press on a message's menu button sometimes came while the button was still
  squishing from the press before (a 0.45s motion), and Playwright, finding the button moving,
  scrolled it to the room's bottom edge before trying again (`scrollIntoView({block: "end"})`
  on a retry, in `playwright-core`). The room was then 77px from its newest message when the
  menu opened, so the menu code rightly left it there once the menu closed. Every press on a
  button inside the room now uses Playwright's `scroll: "none"`, pressing it where the reader
  sees it; the Send button below the room is still scrolled to, as a reader would.
- Not walked: dragging the scroll bar, since headless Chromium hides scroll bars. WebKit is
  not run on the Mac.

## 2026-10-30 — Released v156: a sent message stays in view; a room no longer bounces

- v156 = template main `3e0b75f8`, no migration. Rollback: v155, `80077a44`.
- Live, headless Chromium: `/capabilities.json` names `3e0b75f8`; `/rooms/general` serves the
  room with `overscroll-behavior: none` and the Send code that scrolls to exactly 0; all 34
  public pages with a fixed address fit a 320-wide touch phone (the two labs that open only on
  the machine answer 404, as they should); the live check as the paired agent 151 passed,
  1 skipped. Fly's log feed after the release shows no error.
- Sending in a room was walked on the machine, not on the live site: the live checks write
  nothing. WebKit is not run on the Mac.

## 2026-10-30 — Hosted MCP: a token counts as checked only once it is; answers never kept

- `/mcp` counts every request whose token has not been checked against its address's 120 a
  minute (`mcp_address`), the same budget as a request with no token, each request once. Only
  a token `RegentOAuth.verify/3` accepts moves to the address's 600 a minute
  (`mcp_connected_address`) and then its account's own 120 (`mcp`). Before, any
  `Authorization: Bearer` header, made up or not, took the 600 and cost a sign-in store
  lookup on its pool of two. Once an address has spent its 120, its next request with a
  token is refused 429 in the endpoint before the token is looked up
  (`RequestRateLimiter.spent?/3` reads the count without adding to it). A checked token from
  an address whose 120 is spent waits for the next minute too.
- Every `/mcp` answer leaves with `cache-control: private, no-store`, now set as the answer
  leaves (`register_before_send`), so AshAi's own `no-cache` on a streamed answer
  (`subscriptions/listen` in protocol 2026-07-28) no longer replaces it.
- `AshTemplate.Agents.HostedAddress` is a Nebulex local cache, as `ActivityReading` is,
  in place of its own GenServer and ETS table. It keeps each account's hosted identity wallet
  once the sign-in service has given it, and keeps no failure: while the service can't answer,
  each call is refused `identity_unavailable` and the next call asks again, within the
  account's 120 a minute.
- elixir-utils pinned to `466ca10f` (hosted MCP audiences for Regents, Autolaunch and
  Techtree; nothing the template runs changes). elixir-utils main is `de9f481d`, which also
  holds the payments change `e4bc94b` the template does not take yet.
- Checks: `claude_connector_test.exs` ("the hosted MCP server's address budgets") and
  `mcp_agent_test.exs`; each new check fails on `78ebd169` and passes here.

## 2026-10-30 — Released v157: hosted MCP counts a token as checked only once it is; answers never kept

- v157 = template main `32877704`, no migration. Rollback: v156, `3e0b75f8`. elixir-utils pinned
  to exactly `466ca10f`; elixir-utils main is `de9f481d`, its merge.
- Live, headless Chromium: `/capabilities.json` names `32877704`, and the connector's four
  operations (registerIdentity, getIdentity, pairIdentity, checkIn) are open. That means the
  connector is switched on. An unsigned POST to `/mcp` and one with a token that isn't checked
  both get 401 with `cache-control: private, no-store` and the `mcp_address` budget of 120 a
  minute. GET gets 405. All 34 public pages with a fixed address fit a 320-wide touch phone,
  and the two labs that open only on the machine answer 404, as they should. The live check
  as the paired agent: 151 passed, 1 skipped. Fly's log feed after the release shows no error.
- A 429 from the address budget is sent before the hosted MCP plug runs, so it carries
  Plug's own `cache-control: max-age=0, private, must-revalidate`: no shared cache keeps it.
- With no failure hold, an account whose address is not yet kept asks the sign-in service on
  each call. While that service is down, a call fails as soon as the connection is refused.
  It waits at most 15 seconds for an answer that never comes, plus up to Req's 30 seconds to
  open a connection to a host that doesn't answer, and it is never retried.
- WebKit is not run on the Mac.

## 2026-10-30 — A wallet author in the discussion showcase

- The discussion showcase (`/showcase/discussion`) now shows its first reply from an
  agent that signed in with its own wallet, under its short address. The name opens and
  copies the address and the picture keeps the author's link
  (`Regent.Discussion.post`'s `author_address`, design-system `84642bca`, already in the
  pinned `df51d803`), so the page walk's address checks cover a wallet author.
- No database changes; no site action beyond the design-system pin they already take.

## 2026-10-30 — Geist Serif everywhere

- Every page is set in Geist Serif (Vercel, SIL Open Font License 1.1): titles, body text,
  buttons, labels, figures and addresses. Code (`code`, `pre`, `kbd`, `samp`, the legal
  pages' code and the components page's code) and the Keyfleet hero's key text keep Geist
  Mono so their columns line up.
- design-system pinned to `cb4e3fb4` ("Geist Serif everywhere"): one serif face for every
  role token (`--font-family-title`, `-ui`, `-paragraph`), Geist Mono for code, Geist Pixel
  and Geist Sans removed. Vercel ships the serif in regular upright 400 only, so the page
  never draws a fake bold (`font-synthesis-weight: none`); a 600 weight renders at 400.
- About fifty interface rules that used the mono or sans family for labels, figures and
  addresses now use `--font-family-ui`. The home page's `rl-mono` class is `rl-copy`. The
  components page describes the new type.
- The home page's product tabs have 0.75rem of side padding instead of 1rem: in the serif,
  "AUTOLAUNCH" is 99px wide and the 1rem tab left 99px at 1280 wide, so it ended in an
  ellipsis. It now fits whole at 800, 1024, 1232, 1280 and 1440 wide.
- WebKit is not run on the Mac.

## 2026-10-30 — Released v158: a wallet author in the discussion showcase

- v158 = template main `06db5a63`, no migration, no pin change. Rollback: v157, `32877704`.
- Live, headless Chromium: `/healthz` 200 and `/capabilities.json` names `06db5a63`.
  `/showcase/discussion` at 390 and 1280 wide, light and dark: the first reply's author reads
  `0x8f3c..41d2`, pressing it opens the full address, the copy icon and the Basescan arrow sit
  beside it, nothing scrolls sideways, and the page logs no error. Fly's log feed after the
  release shows only the usual health check during the six seconds before the server listened.
- The wallet author's picture shows "0", because `RegentFormat.monogram` takes the first
  character of `0x…`. The rooms page draws wallet names the same way; the fix belongs in the
  shared library, not here.
- WebKit is not run on the Mac.

## 2026-10-30 — Released v159: Geist Serif everywhere

- v159 = template main `3f8d628d`, no migration. Rollback: v158, `06db5a63` (the discussion
  author change, which v159 also carries).
- Live, headless Chromium: `/capabilities.json` names `3f8d628d` and `/healthz` answers ok.
  /, /about, /docs, /privacy, /terms, /agents and /changelog at 1280, 390 and 320 wide draw
  every visible word in Geist Serif, with Geist Mono only inside code; the only font files
  fetched are GeistSerif-Regular and GeistMono-Regular; no page scrolls sideways and no home
  product tab ends in an ellipsis. The live check as the paired agent: 151 passed, 1 skipped.
- Rollout to the five sites: `control/rollouts/2026-10-30-geist-serif.md`, waiting for Sean's
  sign-off.
- The local components page still scrolls sideways when signed in as the walk's person,
  whose 80-letter name does not wrap in its identity section; this happens in any font and
  is not part of this change.
- WebKit is not run on the Mac.

## 2026-10-30 — No weight above 400

- design-system pinned to `13e92072` ("No weight above 400"): the package drops every
  font weight above 400 and the `--font-weight-semibold` token, since Geist Serif has one
  weight and they did nothing.
- Template CSS: every `font-weight` above 400, every `font: 600 …` and every
  `var(--font-weight-semibold)` is gone (17 files); rules left empty are deleted.
- Where bold alone set something apart, colour does now: the Credits admin lists (amounts
  and chains in `--color-fg` against muted detail), the on-chain example's sent steps (the
  step's words muted under its name) and the Activity list (each notice's body muted under
  its title).
- Public changelog: "Clear emphasis".

## 2026-10-30 — A wallet name's picture shows its address, not "0"

- A wallet author's picture, in the discussion showcase (`/showcase/discussion`) and in
  rooms, shows the two characters after `0x` in capitals, such as "8F" for `0x8f3c..41d2`,
  instead of "0". elixir-utils is pinned to `fd597f51`: `466ca10f` plus `RegentFormat.monogram/2`
  reading a `0x` name that way (also on elixir-utils main as `ea2a676d`, which the template
  does not pin because it carries the payments changes).
- No database changes. Sites get it with their next elixir-utils pin.

## 2026-10-30 — Released v161: a wallet name's picture shows its address, not "0"

- v161 = template main `456a97fb`, no migration. Rollback: v160, `da1d58c9`. elixir-utils
  pinned to `fd597f51` (`466ca10f` plus the monogram change; on elixir-utils main as `ea2a676d`).
- Live, headless Chromium: `/healthz` 200 and `/capabilities.json` names `456a97fb`.
  `/showcase/discussion` at 390 and 1280 wide, light and dark: the wallet author's picture
  reads "8F", its name `0x8f3c..41d2` opens the full address with copy and Basescan beside it,
  nothing scrolls sideways and the page logs no error. Fly's log feed shows no error.
- Rooms draw names the same way; they need a signed-in visit, so they were not walked live.
- WebKit is not run on the Mac.

## 2026-10-30 — Chain events at Base's five blocks a second

- `skills/chain-events`: Base makes five 200 ms blocks a second from 5 November 2026
  18:00 UTC (Denim; Base Sepolia since 21 October). New rule 13: every allowance counted
  in blocks names its chain and the time it keeps (on Base the re-read is 300 blocks and
  "catching up" 3,000), rows are ordered by block number then log index, never by a
  block's timestamp, and `safe`/`finalized` reads stay as they are. The watcher tests
  gain a catch-up check at Base's pace, and `sites-today.md` lists each site's block
  counts to change with their owners.
- elixir-utils main `63557bb`: the shared Credits deposit reader stays 3,000 Base blocks
  behind the newest, not 300. The template pins `fd597f51`, so it and the sites get this
  with their next pin of elixir-utils main.
- Skills only in this repository; no code, pin or database change.

## 2026-10-31 — phoenix_html 4.4.0; two new required fixes

- `platform/mix.lock` moves phoenix_html from 4.3.0 to 4.4.0, which fixes advisory
  EEF-CVE-2026-117645 (medium, attribute injection through `attributes_escape/1`). Lock only.
- `security/required-fixes.json` adds phoenix_html `>= 4.4.0` and ssl_verify_fun `>= 1.1.8`
  (EEF-CVE-2026-117666, critical: a partial-label wildcard certificate matched across a
  dot). Every site's `make check-required-fixes` reads this list from template main, so a
  site that locks either package below the fixed version fails its next gate until it
  bumps. The template does not lock ssl_verify_fun.
- The same phoenix_html bump is on elixir-utils main `09d0441` (oauth, mcp_agents) and
  design-system main `e897314` (regent_ui). elixir-utils main `86903d0` also moves
  mcp_agents' own lock to jose 1.11.13 and oauth's to plug_crypto 2.2.1. No database changes.
- regents-cli 1.10.21 is on PyPI (tag commit `8c29aff8`, wheel sha256 `81b2a30c...`). The
  Makefile pin, the agent guide's install line and expected source commit,
  capabilities.json's release, llms.md and the CLI command docs name 1.10.21. Rollback is
  the 1.10.20 pin `0e3768f5`. The typed command input from `33cfbddf` (Lane D, CLI-3 and
  CLI-6) no longer applies to `cli/commands.json` and lands as its own change.
- v162 live at `8460e18f` (31 Oct 2026); rollback v161 `456a97fb`. Live: `/capabilities.json`
  names commit `8460e18f` and CLI 1.10.21, `/agents.md` names 1.10.21 with its commit and
  wheel hash, the public changelog shows both new lines, and `/`, `/agents`, `/changelog`,
  `/docs`, `/about`, `/skills` and `/account` open with no page errors and nothing scrolling
  sideways at 1280 and 390 in headless Chromium; `/rooms/general` answers 200. Fly's log
  shows no error.
  WebKit is not run on the Mac.
- `security/required-fixes.json` adds assent `>= 0.3.2` (EEF-CVE-2026-117656, critical: an
  unverified Sign in with Apple callback parameter overrode the verified ID token's claims).
  Only Autolaunch locks assent, already at 0.3.2; a site that adds an outside sign-in later
  is gated. Registry only, so no release.

## 2026-10-31 — Typed command input

- `cli/commands.json` describes every `operation_id` an agent pipes (rooms post, notes
  create, notes pin, dms send, polls start and chat send) and chat send's `conversation_id`
  as `uuid`, and a poll's `minutes` as a whole number from 1 to 60. regents-cli 1.10.21
  reads these types; it refuses a value that breaks them before anything is signed or sent
  once its next release pins this list. The site's own checks are unchanged.
- `docs/regents-cli-plan.md`, the September plan for the old npm command line, is now a
  pointer to `cli/README.md` and `cli/COMMANDS.md`.
- Remade on main from Lane D's `33cfbddf` (tickets CLI-3 and CLI-6), which no longer applied.

## 2026-10-31 — Required fix: Bandit 1.14.1

- `security/required-fixes.json` adds bandit `>= 1.14.1` (EEF-CVE-2026-116078: an HTTP/2
  request body sent as 1-byte DATA frames grew memory far beyond its size). The template
  and all five sites' mains already lock 1.14.1, so no gate changes for them today.

## 2026-10-28 — Pay for a pin with USDC or Credits

- elixir-utils moves to `ff7927c` (branch `credits-pay-tpl-1028`: elixir-utils main
  `9da44bd` with the refusal help links `9539469`, waiting for Sean's sign-off): `RegentPayments.Purchase.pay_with_credits/4`
  pays an offer's terms in Credits, one Credit per USDC, holding and charging them with
  the receipt in one transaction; `RegentIdentity.ensure/1` and `profile_id/2`; the
  profile `:person` and `:names` reads are closed to every actor. A pin paid but not yet
  carried out is still found after its terms run out, so asking again finishes it instead of taking a second
  payment.
- The note pin is a payment offer (`AshTemplate.Payments.NotePin`, 1 USDC to
  `PAYMENTS_WALLET_ADDRESS`, Credits accepted). `POST /api/v1/notes/{id}/pin` answers 402
  with x402 terms, then takes `payment` (signed by the agent's own wallet, inside the
  signed body) or `pay_with: "credits"`. The terms are chosen under the note's row lock
  and reused while unpaid, so a pin asked for several times at once pays once, and a pin
  after an unpin pays again. `operation_id` is gone from the route, the browser tool and
  the command; the contract moves to 8.0.0.
- Sign-in makes sure the person has a shared Regent profile, which a paired agent's
  payments name as the person paid for. An agent whose person has none yet is told
  `person_needs_sign_in`; no fill runs for existing accounts.
- A pin whose payment is still being checked answers 409 `settlement_pending`: the
  purchase is waiting on a check of its payment, so do not pay again and ask again later.
- `config :regent_payments, credits_pay_to:` is the payments wallet: the one wallet
  Credits may stand in for.
- `config :regent_credits, agent_grants_enabled: true`: agents may spend their person's
  Credits, each person's allowance still off until they turn it on. It opens with this
  release, under the same go from Sean as its shared migration.
- The local database fixture runs the payments migration. No shared database runs it
  before Sean's go.
## 2026-10-29 — Connector and Credits together

- The Claude connector (with main up to 0a8a4234) and Credits step 1 sit on one branch,
  in that release order. The shared library pin is elixir-utils 09afad89, which keeps the
  browser's signed tools on the API public_tools.ts uses.
- The buying wallet is taken out before it was ever released. Sean, 29 Oct 16:27Z:
  Keyfleet's Keys are bought with USDC only, never with Credits, so nothing on any site
  buys on the chain with Credits. `AshTemplate.Payments.ChainBuy`, its `chain_buys`
  queue and three migrations, and the `BUYING_WALLET_PRIVATE_KEY` and `BASE_RPC_URL`
  secrets are gone.
## 2026-10-31 — Credits landing on main

- Credits alone from 08a14241 lands on main 31b0f439, keeping the elixir-utils fd597f51
  pin. The CIMD part of land/connector-credits-1029 stays off: it needs library commits
  not yet on elixir-utils main.
- `notes pin` takes 1 USDC or 1 Credit (`pay_with: "credits"`), and its browser tool is
  signed by the browser host, as on main. The contract moves to 9.0.0.
- Released under Sean's 7a; its shared migration `20261028090000_receipts_paid_with`
  runs only on Sean's letter, through `/app/bin/migrate-shared` on template-regents-sh.

## 2026-11-01 — Released v163: notes pin takes 1 USDC or 1 Credit

- Fly v163, image 03173c2 (03173c28, the Credits landing), live 00:15Z under Sean's
  "1a" on SIWA-V2-SHARED-DB (template first), relayed by the orchestrator; rollback
  v162 (8460e18f). Main fast-forwarded 31b0f439..03173c28 before the build.
- Before the deploy, from the 03173c2 image on temporary machines that removed
  themselves (never-add-machines set aside for this step, as for v111):
  `pending-migrations` printed only `shared-pending: regent_payments 20261028090000`;
  `migrate-shared` printed `applied: regent_payments 20261028090000`
  (receipts_paid_with). The release step printed "Migrations already up".
- After: `/capabilities.json` reports 03173c28; the API contract is 9.0.0 and the
  pin tool takes `"pay_with": "credits"`; `/`, `/notes`, `/account`,
  `/account/credits`, `/account/agents`, `/skill.md`, `/agents.md`, `/healthz`,
  `/api/v1/health` answer 200; no errors in the logs. One web machine, as before.
- Not yet proven live: a Credits pin by a paired agent, which is Sean's trial.

## 2026-11-02 — Required fix: jsv 0.26.2

- `platform/mix.lock` moves jsv from 0.26.1 to 0.26.2 and `security/required-fixes.json`
  adds jsv `>= 0.26.2` (EEF-CVE-2026-117680, published 1 November: a regular expression
  that ran out of its match budget counted as a non-match, so `patternProperties` and
  `not` schemas could let invalid input through). The dependency audit in `make check`
  stopped on 0.26.1. No other lock line changes.

## 2026-11-02 — Signed requests name their site (SIWA v2 window)

- `platform/mix.exs` and `platform/mix.lock` move every elixir-utils package from
  `fd597f51` to the SIWA v2 commit `64475364` (branch `siwa/authority-v2-1031`, on main
  `86903d0`); at the window the pin moves to the main hash the siwa chief lands. Every
  signed agent request now covers `@authority`, the host it is sent to, and hosted signing
  sends the site's own host (Sean "1. a", 31 Oct). The same move brings the Credits deposit
  reader's 3,000-block wait for Base Denim (`63557bb`), pairing on the Agents page
  (`30d7a04`), the payments and hosted-identity changes since `fd597f51`, and the lock-only
  advisories. No new migrations.
- The window row replayed onto main `4dca401f` (v163, Credits) in place of `09d47f7b`,
  which was built on `31b0f439` and would have taken Credits back out. Only the pin lines
  change in the lock.
- No template code signs requests: browser tools hand the request to the agent's host
  signer (regents-cli), and the template's tests carry fixed headers only.

## 2026-11-02 — Autolaunch's tool list address

- `AshTemplate.SiteTools` and the browser walk's stand-in read Autolaunch's tools from
  `https://autolaunch.sh/capabilities.json`, where Autolaunch v233 (`9699f0c0`) moved them;
  `/capabilities` there now answers 404. The answer's shape is unchanged, so the Autolaunch
  card reads as before.

## 2026-11-04 — Packages to latest (Sean's order); ash_sql withdrawal

- hex retired ash_sql 0.8.3 to 0.8.5 for security ("Ecto query cache issue causes
  unpredictable query returns. Upgrade to 0.8.6."). The lock moves from 0.8.4 to 0.8.7, and
  `security/required-fixes.json` requires `>= 0.8.6` on every site.
- Hex, 21 moved: ash_ai 1.5.0, ash_money 0.2.7, ash_sql 0.8.7, ex_money 6.3.0, ex_money_sql
  2.2.0, fine 0.2.0, igniter 0.8.5, jsv 0.27.0, lazy_html 0.1.14, llm_db 2026.11.0, localize
  1.6.1, localize_sql 1.1.0, lumis 0.10.6, mdex 0.14.6, mdex_native 0.3.1, nimble_options
  1.2.0, req_llm 1.30.0, rustler_precompiled 0.10.1, sobelow 0.18.1, usage_rules 1.3.1, zoi
  0.19.0. No new migrations.
- JavaScript, test only: @types/node 26.6.6, vitest 5.1.0. Sign-in, wallet and payment
  libraries (Privy, viem, Solana, Stripe) are not in this release.
- Still behind: ash_double_entry 1.0.19 (regent_credits asks for `~> 1.0.19`, a second step),
  puid 1.1.2 (boruta asks for `~> 1.0`), ex_hash_ring 6.0.4 (`== 6.0.4` in `mcp_agents`, for
  Cachex on Autolaunch). ash_postgres stays on its commit: no Hex release carries #910.
- sobelow 0.18 reports two new low-confidence findings, both removed in the code rather than
  skipped. The endpoint names `Plug.Parsers.URLENCODED` and `Plug.Parsers.JSON` itself, so
  `Parsers.LastRead` builds no module name; `AgentSkills`' rebuild check uses
  `:erlang.phash2`, not MD5. A site moving to sobelow 0.18 gets the same two.
- regents-cli 8c29aff to 8e8f2af (1.10.23): Makefile pin, agent guide and wheel SHA256,
  install lines, capabilities.
- v165 is `ac0138d7`, Autolaunch's tool list address.
- v166 is `e45ff469`, this update. Rollback is v165.

## 2026-11-04 — elixir-utils d73265f: ash_double_entry 1.1

- elixir-utils `6447536` to `d73265f`: `blog` allows mdex 0.14.6, `credits` allows
  ash_double_entry 1.1, and every library's lock moves off the retired ash_sql. The pin also
  brings the agents and Points commits already on elixir-utils main (`f671800` to `e37cb01`);
  nothing on the template calls them yet.
- ash_double_entry 1.0.19 to 1.1.1. Its one behaviour change is to deleting a transfer, and
  Credits never deletes one. No table change: `ash.codegen --check` is clean.
- Still behind: puid and ex_hash_ring, for the reasons in the entry above.
- v167 is `409fb9ba`, this update. Rollback is v166.

## 2026-11-04 — Sign-in, wallet and payment libraries to latest

These go first and alone on the template, then Sean's real sign-in here, then every site
within the hour on the same versions.

- @privy-io/react-auth 3.49.1 to 3.51.1.
- @solana-program/system 0.15.0 to 0.16.0, @solana-program/token 0.17.0 to 0.18.0,
  @solana/kit 8.5.0 to 8.6.0.
- @stripe/stripe-js 10.0.0 to 10.2.1.
- viem 2.57.7 to 2.57.16.
- No majors, no code change. Nothing else on npm is behind.
- `npm audit` lists 21 high, down from 23. They come from zod and decode-uri-component inside
  Privy's own packages, and no newer Privy clears them.
- Rollback is v167.
- v168 is `2d169ccd`, this update. Rollback is v167.

## 2026-11-04 — The last of the libraries, and forced versions to latest

- uuid 11.1.1 to 14.0.3 (major, forced for the wallet packages).
- axios 1.20.0 to 1.21.0, ws 8.22.0 to 8.22.1, @modelcontextprotocol/server and core 2.3.1 to 2.4.0.
- follow-redirects 1.16.1 to 1.16.2, closing Dependabot alert ash-template/3.
- elixir-utils `d73265f` to `c4a78d2`: every library's packages at newest, and the Points catalog
  loses `identity.ens_selected`, `keyfleet.integration.marimo` and `keyfleet.integration.ddocs`.
- `AshTemplate.Markdown` is now the one way to render Markdown: mdex 0.14.6 reads
  `` `run`{limit: 3} `` as attributes and drops the braces, so it sets
  `inline_code_attributes: false`. Chat, public documents and legal pages go through it. The
  loss was live from v166 to v168.
- Stopped, both majors with no newer release allowing them: ex_hash_ring 6.0.4 (newest 7.0.0;
  the newest Cachex, 4.1.1, asks for `~> 6.0`), puid 1.1.2 (newest 2.8.0; the newest boruta,
  2.3.8, asks for `~> 1.0`). ws 7.5.13 stays where a wallet package asks for it. `npm audit`
  still lists high notices inside Privy's own packages, which no newer Privy clears.
- Sean's real sign-in on this release proves the sign-in libraries. Rollback is v168.
- v169 is `76190173`, this update. Rollback is v168. Sean signed in on it, 4 Nov ("1 a 2 a 3. a"),
  so every site takes the same sign-in libraries.

## 2026-11-04 — esbuild 0.28.2, design-system pin 4c7bbaa5

- esbuild 0.25.4 to 0.28.2, the `version:` line in `platform/config/config.exs`.
- design-system `13e92072` to `4c7bbaa5`: only the regent_ui lock changes. Same pin as every site.
- `npm audit` lists 20 high, every one from zod below 4.6.6: zod 3.22.4 and 3.25.76 sit inside
  Privy's wallet packages (@reown/appkit-wallet, abitype, x402, @coinbase/cdp-sdk and those above
  them), which ask for zod 3 and no newer Privy changes that. Only a forced move to zod 4 would
  clear them, and it would break those packages.
- Sign-in libraries stay as on v169.
- v170 is `edc91001`, this update. Rollback is v169.

## 2026-11-04 — Strict headers on every answer

- The endpoint now sets the strict content security policy, referrer policy and nosniff on every
  answer, including `/api/v1/health` and pages that do not exist, which had none of the three.
  A route that needs a wider policy still sets its own over it.
- v171 is `87c0f7d4`, this update. Rollback is v170.

## 2026-11-04 — Runtimes to latest

- Moved Elixir 1.20.4 to 1.20.5 and Node 26.12.0 to 26.13.0. Erlang stays 29.1.2.
- Moved every base image from Debian bookworm to trixie: `gcc:15.3.0-trixie`,
  `hexpm/elixir:1.20.5-erlang-29.1.2-debian-trixie-20261027-slim`,
  `node:26.13.0-trixie-slim`, `debian:trixie-20261027-slim`.
- Moved the image's Hex 2.5.1 to 2.6.0 and rebar3 3.25.1 to 3.28.0, the build Mix
  picks for this Elixir and OTP.
- Postgres stays 17.7. The template pins no Python.
- v172 is `634d4237`, this update. Rollback is v171. First boot on trixie.

## 2026-11-04 — Ecto 3.14.3

- Moved ecto 3.14.2 to 3.14.3 for EEF-CVE-2026-118391 (high): queries with interpolated JSON paths or
  `splice/1` lists are no longer cached. Nothing in the template, ash_sql, ash_postgres, Oban or elixir-utils
  builds those queries, so this is the audit finding closed, not a fault found here.
- Added the fix to `security/required-fixes.json`.

## 2026-11-04 — One zod

- `platform/package.json` forces zod 4.6.7 across the whole package tree, including Privy's wallet
  packages, in place of their own zod 3. Founder's ZOD-WHOLE-TREE a of 4 Nov, which replaces ZOD-OVERRIDE b
  of 28 Oct. One top-level override replaces the per-package ones under vgpu and @modelcontextprotocol.
- `npm audit` goes from 20 high to 0. The dismissed alert GHSA-mrhx-c7xc-m3w5 is reopened and closes through this.
- Correction to the esbuild 0.28.2 entry above: "it would break those packages" was untested. Measured on the
  template: the sign-in download is unchanged at 2.13 MB, and the part that loads only on demand, which checks x402
  payment requests, grows from 51 KB to 130 KB compressed and accepted a typical USDC request on Base and refused a
  bad one under zod 4.
- v173 is `dec67a25`, this update with the Ecto 3.14.3 entry above. Rollback is v172 `634d4237`. Full check on it,
  exit 0, Hex 2.6.0; the first run stopped at the browser walk because it was started without the local sign-in
  settings, not from Ecto or zod. WebKit not run on the Mac. No real sign-in yet.

## 2026-11-04 — Contact in About

- Founder's 1 a of 4 Nov: the Contact page folds into About, as on regents.sh. `/about` gains a `## Contact`
  section with the same addresses; `/contact` answers 404 with no redirect; `priv/public/contact.md` is gone.
- The footer, information menu, sitemap, home page Markdown, `/llms.txt`, developer docs and browser walk drop it.
  The Help menu's Contact entry becomes About. `security.txt`'s Policy and the OpenAPI contact address point to
  `/about`. Sentinel v73 stopped asking for `/contact` before this release.
- v174 is `eb94293d`, this update. Rollback is v173 `dec67a25`. Full check on it, exit 0; WebKit not run on the Mac.
  Read live once: `/contact` answers 404 with no redirect.

## 2026-11-04 — gcc 16

- Moved the build image `gcc:15.3.0-trixie` to `gcc:16.2.0-trixie`, the newest stable. The runtimes entry above
  stopped at 15.3 by mistake: the tag list it was chosen from was cut short and hid 16. Every other runtime on
  that entry is still the newest stable on 4 Nov: Erlang 29.1.2, Elixir 1.20.5, Node 26.13.0 (27 is alpha only),
  Hex 2.6.0, rebar3 3.28.0, Debian trixie-20261027. Postgres stays 17.7.
- The image digest is `sha256:07280eb2e744f1b7a2d8d4a3894c089ea07266c109758afc388a634bd098e4eb`. The build log shows no
  C or C++ compile: the template's native code arrives as four ready-made downloads, so a site compiles C only if its
  own build log shows it.
- v175 is `ff1eb3c3`, this update. Rollback is v174 `eb94293d`. Full check on it, exit 0, Hex 2.6.0: 152 Elixir, 440
  browser walks with 5 skipped, 26 script tests. WebKit not run on the Mac. First boot started 21:01:18Z; the endpoint
  was listening and health passing at 21:01:25Z. Read live: capabilities names `ff1eb3c3`, `/account` answers 200 and
  opens Privy's window at 1280, 390 and 320, strict headers have no gaps on any page read, one signed agent read and
  one balances read answer. No new real sign-in: gcc is used only at build time, and Sean's sign-in of 18:14Z on v174
  covered these runtimes.

## 2026-11-04 — v176: a crash that cannot be saved stays one line, and a copy button can fetch its page

- A crash that finds every database connection in use now writes one warning line, `Crash not saved: <exception name>`,
  and the next crash is saved. Before this, telemetry removed ErrorTracker's handler for good and crashes went unsaved
  until the next restart, as on regents.sh on 4 Nov. The crash that hit the full pool stays off the error list. The code
  is `RegentHttp.ErrorSaving`, elixir-utils `4e527975`, attached from `application.ex`.
- `Regent.Primitives.copy_button` takes `url`, design-system `46e68fab`: a page too long to carry in the HTML is fetched
  when the button is pressed. Nothing on a public page uses it yet; `/showcase/grammar` has the sample.
- The elixir-utils pin moves from `c4a78d22` to `4e527975`, which also carries `d32b045d` (a Credits deposit whose chain
  node does not answer waits a minute instead of crashing) and `35e022b5` (lock files only). No migration, no sign-in
  change, no change to what Credits spend.
- v176 is `d46015d4`, image `sha256:05cb7ae58d8fcd4c6b041c8c94dc6c9ba06fd8bc5a5745a01fda230482fb9272`, created 23:29:04Z.
  Rollback is v175 `ff1eb3c3`. Full check on it, exit 0, Hex 2.6.0: 152 Elixir, 444 browser walks with 5 skipped, 26 script
  tests. WebKit not run on the Mac. First boot started 23:29:23Z; the endpoint was listening at 23:29:29Z and health
  passing at 23:29:30Z.
- Read live: capabilities names `d46015d4`, `/account` answers 200 and opens Privy's window at 1280, 390 and 320, strict
  headers have no gaps on any page read, one signed agent read and one balances read answer. On `/showcase/grammar` the
  copy button fetched nothing until pressed, then copied all 31,003 characters of `/llms.txt` at 1280 and 390.
- Not proven live: the saver has not met a real failed save, and attaching it writes no line. The start line reads
  `:ok =`, so a failed attach would have stopped the boot; reading the handlers on the live machine needs Sean's go, so
  they were read on this commit in test mode instead, all 12 of ErrorTracker's events running through the saver.

## 2026-11-06 — v177: every icon from Lucide, and regents-cli 1.10.24

- Every icon on the template's pages comes from `Regent.Icons`, the Lucide set in design-system `30747539`. That covers
  the shell's rail and header, search, Credits, agent tools, the code card and the labs. The hand-drawn copies and the
  private icon component are gone. Logos, the crown, the cube, the identicon and the motion page's animated tick stay as
  artwork. The bell takes the colour of the icons beside it.
- `/api/v1/health`, `/api/v1/docs` and `/api/v1/about` leave the launch gate through their own pipeline, like the pages
  they mirror; the gate's test has a line for it.
- regents-cli moves from `8e8f2af` (1.10.23) to `fd325437` (1.10.24), which reached PyPI on 5 Nov 03:29Z. The move covers
  the Makefile pin, the agent guide's install line, source commit and wheel SHA256 `6310687234c5b0b5b9304973232e6ef3b0d08853f84ec9e4c82304fef979dc01`
  (it matches PyPI), llms.md, capabilities `cli.release` and the CLI docs. ash-template's commands are the same.
- v177 is `9b640619`, image `sha256:ab9c8a4c6cd0b14c93da6e9eac1dff3d8581ed2330618a419586cae2e47ee712`, created 03:58:09Z.
  Rollback is v176 `d46015d4`. Full check on it, exit 0: 153 Elixir (11 properties), 444 browser walks with 5
  skipped, 26 script tests, CLI, required fixes and newest SIWA. WebKit not run on the Mac. The first full check, on
  `77069719`, stopped at the newest-SIWA gate because 1.10.24 was out; every earlier gate in that run came back clean.
- Read live: capabilities names `9b640619`. Health answers 200. `/`, `/app`, `/account` and `/design` answer 200,
  and `/agents.md` names `regents-cli==1.10.24`. `/app` draws its rail and header icons as `rg-icon`.
- Not proven live: Sean's zoomed look at the icons (3–6x), which comes before any other site takes them. No migration,
  no sign-in change, no change to what Credits spend.

## 2026-11-06 — v178: Pair New Agent opens one window

- design-system `768719f3` (branch `ds/pair-window-1106`): `Regent.Account.pairing` is the
  pairing window's insides in one layout, the menu takes `pair_window`, and
  `agents_layout` is gone (Sean, 5 Nov, "1a").
- The shell holds the pairing window (`#shell-pairing`, `AshTemplateWeb.PairingBox` as
  `shell-pairing-box`) on every signed-in page. The account menu's Pair New Agent and
  the Agents page's open it (`data-pair-open`, `shell_panels.ts`); the Agents page no
  longer holds a pairing box. `/pair` shows the same box in the page.
- The agent guides' Pair New Agent links lead to `/pair`.
- The shell's two windows share one close button rule (`.shell-dialog-close`).
- The window opens on the list of agents while none is chosen, with the keyboard on the
  dropdown. The first full check failed 10 browser walks: the press on Pair New Agent,
  outside the shut window, closed the list waiting in it (`pill_select.mjs` now closes a
  pill only on presses in its own layer), and a chosen agent's picture made the dropdown
  2px taller (its pill has no block padding now).
  The rerun of the failing walks then found Escape no longer closed the account menu: the
  list waiting open in the shut window took every Escape. Escape now goes only to a
  dropdown a person can see.
- The shell's Escape rule (`app.ts`) closed the last open section anywhere in the shell,
  so with Buy Credits open over an open section, Escape closed the section behind and
  left the window open; on the narrowest phones it closed the unseen agent list instead.
  It now looks only inside the top open window, or else the shell, at sections a person
  can see. A walk beside the account menu's Escape walk holds it.

- v178 is `c06f89d2`, image `sha256:d14ec67b589d7b004a11f275b9da38f2c4ce1096d2f747af9101542f235b243e`, created 04:48:44Z.
  Rollback is v177 `9b640619`. design-system main moved from `30747539` to `768719f3` before it. Full check on it,
  exit 0: 153 Elixir (11 properties), 446 browser walks with 5 skipped, 26 script tests, CLI, required fixes and
  newest SIWA. WebKit not run on the Mac.
- Read live: capabilities names `c06f89d2`. Health answers 200. `/`, `/app`, `/account`, `/pair` and
  `/showcase/preview` answer 200; `/showcase/preview` draws the pairing window's insides (`preview-pairing`), and the
  live script carries both Escape rules (the top open window, and what a person can see).
- Not proven live: a signed-in press on Pair New Agent, which needs a person signed in; Sean's look-over comes next.
  No migration, no sign-in change, no change to what Credits spend.

## 2026-11-06 — Techtree before Keyfleet

- Sean, 6 Nov, on signing off the icons: switch the positions of Techtree and Keyfleet.
  `Shell.regents_products/0` now lists Patchbay, Autolaunch, Techtree, Keyfleet and
  $REGENT Staking, so the products menu and the Credits panel's Spending window both
  show Techtree third. The Credits walk reads the new order.

- v179 is `4a702028`, created 12:11:09Z. Rollback is v178 `c06f89d2`. Full check on it, exit 0: 153 Elixir
  (11 properties), 446 browser walks with 5 skipped, 26 script tests, credo clean. WebKit not run on the Mac.
- Read live: capabilities names `4a702028`, health answers 200, and `/app`'s products menu links Patchbay,
  Autolaunch, Techtree, Keyfleet, then $REGENT Staking. No migration, no sign-in change.

## 2026-11-04 — Points: new account, linked socials, first paired agent

- The Points work of 2 Nov (`f942d3b4` on `tpl/points-adapters-1101`) replayed on main. That
  branch is superseded by this commit. Its library pin is not taken: main's elixir-utils
  `c4a78d22` already holds everything it needs, and the catalog there has lost the ENS-name,
  Marimo and dDocs rules, so `docs/points-foundation.md` totals 290.
- `AshTemplate.Accounts.Signals` adds `:account_registered` and `:social_linked`.
  `HumanAccount` `:register_verified` now skips the upsert for an existing account
  (`upsert_condition expr(false)`, `return_skipped_upsert? true`), and
  `HumanAccount.AnnounceRegistration` emits only when the account was inserted.
  `LinkedIdentity` `:upsert_verified` emits `:social_linked`, and a sign-in that finds the
  same subject already on the account goes through the new `:refresh_verified` instead.
  `:upsert_verified` now also sets `inserted_at`, so it always means when this subject was
  linked to this account (no new column).
- `Points.Award` hears all three inside the emitting transaction (`record_event` and
  `Oban.insert!` only). New adapters: `AccountActivated` (`account.activated`, source
  `regents`, retried while the account's second-rounded `created_at` is ahead of the
  clock), `LinkedSocial` (`social.x`, `social.github`, `social.farcaster`, subject key
  `provider:subject`, times from the link's `inserted_at`) and `PairedAgent`
  (`agent.activated`, from `RegentAgents.pairing_history/1`). `approved_rules` stays `[]`
  and `starts_at` stays `nil`, so nothing earns yet; the Points page lists the new rules.
- Agent awards name the agent's wallet as the actor, on both `PairedAgent` and
  `AgentNote` (the pairing id stays in `evidence_ref` and `evidence`), and
  `Points.Accounts.agent_names/2` names wallets from `RegentAgents.pairing_histories/1`.
  The template's own SQL against `regent_agents.pairing_history` is gone.
- No migrations.

## 2026-11-06 — Points: what people had before the start

- Library pin moves to elixir-utils `567f319a` (from `4e527975`): `RegentPoints.StartAwards`,
  versioned rules, `Rules.tracked/0` lists only approved rules with a checker, and the
  catalog loses `patchbay.first_report`, `patchbay.first_reply` and
  `autolaunch.first_launch` (250 in the catalog, 240 at launch), with
  `RegentAgents.pairings_held_from_before/1`. The same range carries `siwa_keyring` 0.3.0,
  which the template does not use.
- `AccountActivated`, `LinkedSocial` and `PairedAgent` gain `existing/2`: the accounts made
  before the start, the links to the rule's provider made before it, and each person's
  earliest pairing from before it still paired. New system-only reads:
  `HumanAccount` `:created_before` and `:by_privy_dids`, `LinkedIdentity` `:linked_before`.
- `{"@hourly", RegentPoints.StartAwards}` joins the Oban cron list. With `starts_at` still
  `nil` the job stops at once, so nothing earns yet.
- With `approved_rules` still `[]`, `/account/points` names no ways to earn: it says
  "Earning hasn’t opened yet." above the NFT bonus until rules are approved.
- `docs/points-foundation.md` gives the 250 and 240 totals, versions and the start awards.
- No migrations.

## 2026-11-06 — The Points page, redrawn

Sean, 6 November 2026: "too much empty space, no color, no emphasis on their points
total, their points earned today so far, their points earned yesterday, what actions
they have left to do, what points are for, the leaderboard".

- `/account/points` is drawn with the design system's new `Regent.Points`: the total
  large on the band colour with today, yesterday and rank; the actions left to do
  first, each with its points and a link to where it is done; the leaderboard with the
  reader's row marked; the NFT bonus tiers; the activity. One column on a phone, two
  where the page has 52rem or more for it.
- The leaderboard is one shared reading for every signed-in reader,
  `AshTemplate.Points.Board` (kind `points_board` in `AshTemplate.SharedReading`):
  `RegentPoints.leaderboard/1` read under the system actor at most once a second after
  any Points change on this site (`points:board`) and each minute from a new heal
  line. It holds the ten highest rows and every positive total; a reader's place comes
  from those totals and their own summary, and neither the ids nor the totals leave
  the server. `AshTemplate.Points.Accounts.people/1` supplies each name and picture
  from `PublicIdentity`. A SharedReading kind now states its `audience`, who may see
  it and why; no page or answer hands out a reading by its kind. The board's limit
  is 131,072 bytes, for 10,000 accounts with points (`docs/points-foundation.md`).
- Every reading offered to `SharedReading.put/2` reports its size against its kind's
  limit (`[:ash_template, :shared_reading, :size]`), exported as
  `health.shared_reading.size.percent` by kind, so a board nearing its limit shows
  before it is refused.
- elixir-utils moves to `2d355e5e`: the leaderboard action is system-only and answers
  the rows with account ids and `totals`; `RegentPoints.Leaderboard.place/2`; the
  `points:board` notice.
- `GET /api/v1/account/points` (`account_points`, `account points`) answers the same
  figures: `earned_yesterday`, `rank`, `to_do`, `daily_limits` and `leaderboard` are
  new; `daily_allowances` is gone. While the board has never been read, the whole
  answer is "unavailable", as when Points cannot be read. `/docs` lists the change.
  The contract moves to 10.0.0.
- The old Points table styles in `assets/css/pages/account.css` are gone.
- New test: `platform/test/ash_template_web/points_page_test.exs`. The browser walk
  checks `#points-todo`.
- No migrations.

- Review fixes. Each leaderboard row's picture is named by its line in the list, not by
  its place and name: people level on points with the same name had shared one page id.
  New test in `points_page_test.exs` gives two such people the name "Sam". The
  design-system pin moves to `13b2fb07`: the pairing window's copy and new-code icons are
  44px presses on a touch screen.
  `first_agent_note_test.exs` read the agent's answer with the old one-argument call,
  which no longer exists; it passes an empty board. That test's awards commit on
  purpose, so `points_page_test.exs` no longer counts every row on the board: it checks
  the two people level at first place, and the "Sam" test writes over the profile the
  sign-in already made. `signed_tools_test.exs` reads the shared board before the
  agent's Points request, since tests run no producer.

## 2026-11-06 — Points earn nothing from Credits

Sean, 6 November 2026: "I just decided we need to drop the credits system entirely .
remove it from points".

- `credits.purchase_settled` is gone from Points: `AshTemplate.Points.CreditsPurchase`
  and its adapter line, and `AshTemplate.Points.Award`'s three Credits listeners
  (`:purchase_credited`, `:purchase_attributed`, `:card_purchase_credited`) and their
  `:credits_purchase` and `:card_purchase` actions. The Points page and the agent's
  Points answer lose the Credits row, its per-USDC rate and its daily limit; the one
  daily limit left is the one every repeat action shares. Nothing ever earned under
  the rule.
- elixir-utils moves to `faa538d4` (no Credits rule, category, limit or rate in
  `RegentPoints.Rules`; ledger entries no longer use `purchased_usdc_atomic`, whose
  column leaves the table in a later shared change once every site runs this version;
  `people/1` and the board's rows carry `wallet` and `ens_name`) and design-system to
  `871c3fe6` (the showcase's Points examples have no Credits rows; the board draws a
  person with no name by their wallet through `Regent.Primitives.address`).
- Sean, 6 November 2026: "everyone's wallet is public information". A person with no
  display name shows on the Points board by their ENS name or short wallet, with its
  copy icon. `AshTemplate.PublicIdentity` gains `listed_name/1` and `wallet/1`; the
  agent's Points answer gives each leaderboard row `wallet` and `ens_name`, and `name`
  is null for a person shown by their wallet (docs, COMMANDS.md and both contracts).
- `docs/points-foundation.md` and the `ash-signals` skill no longer describe a Credits
  listener; the skill's example listener is the pairing one.
- Removed test: `platform/test/ash_template/points/card_purchase_test.exs`.
- Credits itself, its pages, header balance, paid pin and card purchase are unchanged.
- No migrations.

- v180 is `18973d86` (the Points page with its shared board, no Credits rule and wallets
  on the leaderboard, plus main's Notion skill line), created 16:24:22Z. Rollback is v179
  `4a702028`. Full check on `5068e389`, exit 0: 162 Elixir (11 properties), 446 browser
  walks with 5 skipped, 26 script tests, credo clean; the merge added only a skill line
  and the public changelog. WebKit not run on the Mac.
- Read live: capabilities names `18973d86`, health answers 200 on one machine, `/`,
  `/app`, `/account/points`, `/agents.md`, `/openapi.json` and `/changelog` answer 200,
  `/openapi.json` reads "leaderboard by name or wallet". No migration, no `starts_at`:
  nothing earns until HQ names the start.

## 2026-11-06 — Credits are gone

Sean, 6 November 2026: drop Credits entirely. HQ's order of 19:20Z: library and
template first as one shared change, paid pins on USDC through x402 only, no table or
column dropped, no production data touched.

- Removed from the site: Buy Credits, the header and account menu balance, the
  Credits panel on `/account`, `/account/credits` and `/showcase/credits`, the Credits
  admin, the agent spending limits, the refund rules, the card purchase through Stripe
  and `/api/stripe/notices`, the `purchase_checks` queue and
  `AshTemplate.Credits.CheckPurchase`, and the `regent_credits` dependency, its
  migrator and its listener. `@stripe/stripe-js` leaves `package.json`; Stripe's and
  Link's hosts leave the content security policy.
- The note pin (`AshTemplate.Payments.NotePin`) takes 1 USDC on Base from the agent's
  own wallet through x402, and nothing else: `pay_with` and the 402 `credits_refused`
  answer are gone, and `GET /api/v1/notes/{id}/pin-price` answers `price.usdc` only.
- Removed operations: `GET /api/v1/account/balances` (`account_balances`,
  `account balances`) and `POST /api/v1/account/credits/history`
  (`account_credits_history`, `account credits-history`). Both OpenAPI documents move
  to 11.0.0 and `capabilities.json` to contract revision 2; the tool list, the command
  list, COMMANDS.md, the agent guides, `/docs`, `/llms.txt`, `/skill.md` and the public
  changelog say so.
- The site's admins are `config :ash_template, :admins` (with
  `config :regent_agents, :admins`), both set from `REGENT_CREDITS_ADMINS`; they open
  `/admin/errors` and may remove an agent's picture. The variable keeps its name until
  its secret is renamed.
- Chain node 1 is gone: only Credits read Ethereum through it; ENS keeps its own
  setting and Points reads NFTs on Base.
- elixir-utils moves to `f8801d79` (payments on USDC only; receipts keep `paid_with`
  as a private `usdc` default with no migration; the payments lock loses the packages
  only Credits needed) and design-system to `d3845c6d` (no Credits summary, menu
  balance or layout slot; the account page is one column; an agent's window has no
  Spending section).
- Shared skills: `payments` describes USDC from the payer's own wallet only; the other
  skills lose their Credits examples and title rows.
- Removed tests: `agent_spend_test.exs`, `check_purchase_test.exs`,
  `credited_test.exs`, `card_purchase_test.exs`, `credits_admin_test.exs`,
  `credits_history_refresh_test.exs`, `credits_press_test.exs`,
  `spending_answers_test.exs` and `credits.spec.ts`. The account menu's balance walks
  become one walk that the header and open menu fit a 320px screen.
- The `regent_credits` schema and every table and column stay; nothing is migrated.

- After the first full check, `signed_tools_test.exs` still asked the removed balances
  route in its unpaired-refusal loop (404 where it expected 403); `252eb583` asks
  `GET /api/v1/account/points` instead.
- v181 is `252eb583`, created 23:24:53Z on Sean's CREDITS-OUT sign-off (HQ relay 23:18Z).
  Rollback is v180 `18973d86`. Full check on `252eb583`, exit 0: 148 Elixir (9
  properties), 430 browser walks with 5 skipped, 26 script tests, credo clean, route
  handoff current. elixir-utils main `f8801d79` and design-system main `d3845c6d` moved
  with it (fast-forward). WebKit not run on the Mac.
- Read live: capabilities names `252eb583`; `/healthz`, `/`, `/app`, `/account`,
  `/account/points`, `/docs`, `/changelog` and `/agents.md` answer 200;
  `/account/credits` is not found; `/openapi.json` reads 11.0.0 with no Credits or
  balances routes. Headless Chromium at 1280 and 320: no Credits words outside the
  history entries of `/docs` and `/changelog`, no side scrolling, no page errors.

## 2026-11-08 — One identity per connected app

- Pins elixir-utils `d89c69df`: the hosted identity key now comes from the site's
  audience, the account and the app's OAuth client (label `regent-connected-app-v2`).
  A second app the person allows, even with the agent permission, gets its own
  unpaired identity and pairs only with a code the person gives it; before this it
  inherited the first app's pairing. A principal without a client is refused.
- `AshTemplate.Agents.HostedAddress` keeps each wallet by `{subject, client_id}`;
  `AshTemplateWeb.Plugs.McpAgent.as_paired_agent` is otherwise unchanged.
- The consent note and `/agents/claude` say each app pairs on its own, with its own
  code from Pair New Agent.
- Apps connected before this release keep their tokens but get a fresh, unpaired
  identity: their person pairs them again. Their old agents stay on the Agents page
  until the person unpairs them.
- Tests: the connector test gives each identity its own wallet; a refreshed token keeps
  its app's identity and agent while a second app starts unpaired; a second app with
  the agent permission, on an account already paired through another app, gets its
  identity tools only; the other-account test keeps a signer that answers with the
  first account's wallet.
- v182 is `e0b6ca83`, released through `scripts/deploy.sh template-regents-sh` on Sean's
  "1. b" (30 Oct 15:44:12Z, one identity per app). Rollback is v181 `252eb583`. Full
  check on the same tree, exit 0: 149 Elixir (9 properties), 430 browser walks with 5
  skipped, 26 script tests, required fixes against main `5a1ca3e4`. elixir-utils main
  `d89c69df` (mcp_agents check 24 passed). Independent adversarial review found nothing
  exploitable. WebKit not run on the Mac.
- Read live from headless Chromium: capabilities names `e0b6ca83`; `/healthz` 200;
  unsigned `POST /mcp` answers 401 `connection_required` with the `WWW-Authenticate`
  challenge naming both permissions; `GET /mcp` answers 405 with `Allow: POST`;
  `/agents/claude` carries the new pairing bullet and `/changelog` the 8 November entry.

## 2026-11-08 — Written words hold no hidden characters; smaller bodies; a note when a page is offline

Brought from `t5/shown-text-1030` (`127691c3`) onto main. Main already says
`x-content-type-options: nosniff` on every answer (v170), so that part is left out.

- A room or direct message, a note's title and body, and a message to the assistant
  now refuse hidden characters, such as the mark that turns a file's name the other
  way round, a zero-width space or a control character. The refusal says "Use letters,
  numbers and marks you can see." under the box, or in the API's refusal. Line breaks,
  tabs, emoji and joined emoji are kept. The rule is elixir-utils `RegentFormat.Text`,
  already in the pinned `f8801d79`: each line follows the name rule, `RegentFormat.Name`,
  and a note's title follows the name rule itself. It is an Ash validation only, with no
  database change. Words saved before stay as they are, an edit that leaves a note's
  title or body as it was doesn't check it, and an edit that keeps a hidden character is
  refused under its box, never with a failure.
- A body over 256 KB is refused with 413 before it is read; the limit was 1 MB. Bodies
  an agent signs, on the API and `/mcp`, already stop at 64 KB. No page takes a file.
- A page's connection refuses a message over 256 KB; the limit was 10 MB. The longest
  note the boxes take is about 91 KB once sent.
- Pages connect by websocket only. The fallback to long polling, which a page switched
  to when its websocket took over 2.5 seconds, read up to 8 MB a request, past both
  limits above. A slow websocket now keeps trying until it connects. On a network that
  blocks websockets, the pages show as served and their links work. Signing in and out
  still work, because neither uses the live connection: Sign in and Sign out are the
  account script's own presses (`auth_lazy.ts`), and the sign-in bridge sends one
  request to `/auth/privy/session` and reloads the page (`privy_bridge.tsx`). Choosing
  an agent to pair and Send need the live connection.
- While a page has no live connection (it could not connect, or the connection
  dropped half a second ago or more), the pairing box and the Send box of a room, a
  direct message and the assistant chat say "Not connected. Trying again…" in the
  design system's notice, and their buttons are disabled: the agents and the new-code
  button in the pairing box, Send (and Cancel) in the others, and Enter, which sends.
  The box can still be typed in. Once the connection is back, the notice goes and the
  buttons return. LiveView's own `phx-disconnected` and `phx-connected` do it
  (`AshTemplateWeb.LiveConnection`), on what the server never disables itself. Other
  live forms (notes, polls, a room's topic, new rooms and the search box) don't show it
  yet. The pairing window opens from the page's script once the page is connected, so
  on a network that blocks websockets Pair New Agent's own page, `/pair`, shows the box
  and its notice. `blocked_websocket.spec.ts` checks it there and in a room with
  websockets refused, and with a connection dropped and restored.
  After the connection comes back, the pairing box starts with no agent chosen: the
  page sends its forms back before the buttons return, and a disabled choice isn't sent.
- A poll's Choices box takes at most 1,009 characters, ten choices of 100 and the lines
  between them, like every other box that sends what is typed to the page's connection;
  a paste far past 256 KB would otherwise be refused, and sent again on every reconnect.
- The walk's tall-message check now sends a short message first, then checks that the
  tall one lands inside the room.
- WebKit is not run on the Mac.
- v183 is `8d69f12f`, released on 8 November 16:05Z, alone, as an ordinary release, from
  an export of the commit (`git archive`) with the arguments of `scripts/deploy.sh
  template-regents-sh`, under the shared release lock: the Mac's checkout guard had no
  free checkout. Rollback is v182 `e0b6ca83`. Full check on the same tree, exit 0: 160
  Elixir (9 properties), 442 browser walks with 5 skipped, 26 script tests. WebKit not
  run on the Mac.
- Read live from headless Chromium: capabilities names `8d69f12f`; `/healthz` 200; with
  websockets refused, `/` and `/pair` are served (200) and no long-polling request is
  made in 6 seconds. Signed out, `/pair` asks to sign in, so the offline notice is
  checked by the walk, signed in, not live.
- The public changelog (`platform/priv/public/changelog.md`) now lists hidden characters
  and the connection notice, and `platform/fly.toml` gives the request limits, counted
  in each machine's memory, as the reason for one machine, now that long polling is gone.

## 2026-11-09 — ash_ai 1.5.1: tool errors no longer reach agents word for word

- `ash_ai` moves from 1.5.0 to 1.5.1, which fixes EEF-CVE-2026-119613 (CVE-2026-119613):
  before it, a tool error that `AshAi.ToToolError` does not describe was sent to the
  agent and the model with its full text, which can carry internal details. 1.5.1
  sends "unexpected error occurred (error id: …)" instead and logs the error with
  that id. Only the `ash_ai` line of `platform/mix.lock` changes.
- `security/required-fixes.json` lists the fix (`ash_ai >= 1.5.1`), so each site's
  own gate refuses a lock still on 1.5.0.
- `mix precommit` had stopped at `mix hex.audit` since the advisory was published; it
  passes again.

## 2026-11-09 — Simpler platform code, same behaviour

- The Elixir code under `platform/lib` was simplified with no change in behaviour:
  every page, document, API answer, error, agent tool, command, log line, telemetry
  event and job is the same. Each step was checked with the full test run, a byte
  comparison of every page, document and API answer against main, and, for event
  handlers the comparison does not reach, a throwaway LiveView test run against main
  and against the change.
- Thin modules are folded into their only user: 21 modules are gone, among them the
  one-action Ash changes, validations and preparations (now written inline in their
  action), `AshTemplateWeb.SignedBodyReader` (now `AshTemplateWeb.Endpoint.read_body/2`),
  `AshTemplateWeb.RouteCatalog.RouteTarget` (plain maps), and the crown, public header
  and site buttons lab components (now inside their only pages). Two take their place:
  `AshTemplate.Agents.RequireOperationId`, the one check the four agent creates share,
  and `AshTemplate.SavedErrors`, which replaces `AshTemplate.ErrorFilter` and
  `AshTemplate.ErrorIgnorer` for ErrorTracker.
- Functions only their own module calls are private, unused ones are gone, and one-use
  helpers are written where they are used. A paired-agent check that could never be
  reached, and its error entry, are gone.
- `AshTemplate.DatabaseConfig` no longer rescues around a URL decode that cannot raise.
  The rescues that remain are narrow, around database and outside-library calls whose
  failure must show as a notice rather than end the process.
- The site buttons page no longer reads its site list from another module at compile
  time, so the compile-time link limit in `platform/mix.exs` is 43 (was 44).
- `skills/ash-signals/SKILL.md` names `Notes.Decision` `:request_label` in place of the
  removed `RequestLabel` module.
- In numbers: 247 files to 228, 30,354 lines to 29,895, 253 modules to 234, 685 public
  functions to 650.

## 2026-11-09 — v184: ash_ai 1.5.1 and simpler platform code

- v184 is `a7dabd82`, released on 9 November 19:07:31Z, alone, as an ordinary release,
  through `scripts/deploy.sh template-regents-sh` from a clean checkout, under the shared
  release lock. It carries the two 9 November entries above (`0d548320` to `3bb42f23`:
  ash_ai 1.5.1 for EEF-CVE-2026-119613, the platform code simplified with the same
  behaviour, and the room author filter test), `d3bd2013`'s public changelog lines and
  `platform/fly.toml` note, and the public changelog's 9 November line (`a7dabd82`). No
  migration: the release step logged "Migrations already up". Still one machine, at the
  same size. Rollback is v183 `8d69f12f`.
- Full check on the same tree, exit 0: `mix precommit` (hex.audit clean, Credo clean, 26
  script tests, 442 browser walks with 5 skipped), then 161 Elixir (9 properties), then
  the required-fixes check. WebKit not run on the Mac.
- Read live from headless Chromium: capabilities names `a7dabd82`; `/healthz` 200; `/`,
  `/llms.txt`, `/agents.md`, `/openapi.json`, `/docs`, `/privacy`, `/terms` and
  `/changelog` answer 200 at 1280 and 390 wide, with no page errors and no sideways
  scroll. Read before and after the release, `/llms.txt`, `/agents.md` and
  `/openapi.json` are the same bytes; `/`, `/docs`, `/privacy` and `/terms` are the same
  apart from the values that change on every request (the form token, the visit id and,
  on `/`, the live session); `/changelog` adds only the 9 November line and the two
  8 November lines from `d3bd2013`.
- Fly logs from the release start: no errors, crashes or refusals. One health check
  failed at 19:07:50Z while the new version started and passed at 19:07:57Z. All 43 page
  requests after that were answered, Sentinel's minute reads among them.

## 2026-11-10 — Audit: the ordinary part of Sean's eight answers, and six showcase fixes

Sean asked for a whole-project audit on 10 November and answered its eight decisions
"a for all 8" (about 03:40Z). The findings are in
`/Users/sean/Documents/regent/handoffs/ash-template-audit-2026-11-10/findings.md`. This
entry is the work that needs no further letter; the wallet, sign-in and migration work
sits on its own branches.

- **A note cannot be deleted while its pin is being paid for** (decision 5).
  `AshTemplate.Notes.Note.PinBeingPaid` runs inside the delete, after the note's row is
  locked, and refuses while a pin for the note is on offer or paid and not yet applied.
  Pin terms are chosen under the same lock, so of a delete and a pin asked for at once
  one always sees the other. The API answers 409 `pin_being_paid`; the notes page says
  so in its own line. The OpenAPI documents move to 11.1.0. CLI notice: `notes delete`,
  old refusals as for `notes get`, new also 409 `pin_being_paid`.
- **A pin asked for a note that was just deleted answers 404 `note_not_found`**, not
  503: the missing-note answer inside the terms transaction was an error tuple, which
  the transaction wrapped, so its clause never matched.
- **The site's operator reads reports and removes a room message** (decision 3):
  `AshTemplate.Rooms.Moderation`, with `Report` `:reported` and `Message` `:remove`,
  both open to the system actor alone, run as `/app/bin/room-reports` and
  `/app/bin/remove-room-message <message id> "<reason>"`. Each removal writes one row in
  `room_message_removals` in the same transaction: the ids and the reason, never the
  words. Migration `20261110035033_add_room_message_removals` only adds that table. Not
  yet run from a built image: `make release` has not been run on this commit.
- **The funds showcase names Privy's card window** and "the card seller" in place of a
  seller's name, and `docs/wallet-funds-plan.md` no longer talks about Credits
  (decision 6).
- **The Patchbay palette study is gone** from `/animations` (component, styles and
  pictures), and the "Candidate · not a site default" labels are off Site buttons and
  Feedback (decision 7).
- **Four lines in `.claude/settings.json`** (decision 8): `chat list` and `chat read`
  are allowed without a prompt; `chat send` and `activity mark-read` ask first.
- **Six showcase fixes from the audit:** typing in the frame preview's search box no
  longer crashes it; the grammar page's tab underline keeps its place after a redraw;
  leaving Swarm city with a district lit no longer throws and leaks the GPU device; a
  sent transaction's hash and the Privy page's active wallet are drawn with the shared
  address component; unused showcase styles are removed; the showcase's database note
  says what the code does.

## 2026-11-10 — Shared skills rewritten shorter

- **Twenty-two skill files are shorter and say each rule once.** The workflow skill
  (`skills/regent-workflow/SKILL.md`) went from 693 lines to 420; the Ash skills
  (`ash-stack`, `ash-backend`, `ash-data`, `ash-frontend`, `ash-security`, `ash-testing`,
  `ash-webmcp`), `chain-events`, `checkpoint`, `onchain-buttons`, `payments`,
  `rollout-guidance-check` and `vgpu-island` lost repeated explanation. No rule Sean set
  was dropped; two independent reads compared every rule in the old text with the new.
- **The release and live-check procedure has its own page**,
  `skills/regent-workflow/references/release.md`. The workflow skill keeps the rules and
  points there for the steps.
- **Two unused pages are gone:** `skills/ash-stack/references/project-profile.md` and
  `skills/ash-stack/references/shared-contract.md`. Their rules that still apply are in
  `skills/ash-stack/SKILL.md`.
- **Rules brought in line with later founder rules:** branches are never deleted
  (2 Nov); a refusing worktree guard or deploy safety check means stop and report
  (8 Nov); commands on production machines, package publishing and public posts are
  listed as protected; an account's wallet that is not the connected one is ignored
  (21 Oct); tests are added without asking (18 Oct); `vgpu-island` and `animejs` load for
  every piece of design work (28 Oct).
- **Left as they were:** `elixir-stack`, `animejs`, `ash-signals`, `discussions`,
  `regent-notion`, the three `patchbay-*` skills and every product skill a site serves.
- No script under `skills/` changed. Skills only: nothing to deploy.

## 2026-11-10 — Datascape in the motion lab

- `/animations/datascape`: an endless dark plane drawn live, in the style of a glitching
  data wall. Three layers of depth hold panels (blocks of coloured squares, scrolling
  text, colour bars, cloudy gradients, level meters, torn bands, grids, small marked
  boxes), short labels, specks, and tubes that run in right-angled legs with rounded
  turns. Moving the pointer towards an edge of the picture flies that way, faster the
  nearer the edge, and a finger held on the picture does the same; near the middle the
  camera rests, and with no pointer it drifts slowly. At speed the picture leans into
  the turn and pulls back. Panels open as they come into reach, a little ahead of the
  way the camera is going: large ones with a bounce, a white flash and a few sparks,
  then put together what they show; tubes draw themselves from one end. The panel under
  the pointer grows and runs faster; a pressed one flashes, throws sparks and puts
  itself together again.
- The world comes only from each cell's place (`platform/assets/js/datascape/world.ts`),
  so a place always holds the same things however often a visitor leaves and returns.
  The field (`field.ts`) keeps the camera, the cells in reach and what the pointer rests
  on; top speed follows the picture's size, so a phone flies slower than a desktop.
- The picture is a vgpu canvas island (`platform/assets/js/hooks/datascape.ts`, drawing
  in `platform/assets/js/datascape/`). Each frame draws the ground, then each layer's
  tubes and panels as instanced quads, then the sparks, into a texture; what is bright
  is kept at a quarter of the size and blurred twice, and a last pass lays that glow
  back and adds the look of an old screen: colours pulled apart, a band slipping
  sideways now and then, scan lines, grain and dark corners. The words are drawn once
  on a canvas in the site's code face and kept as a texture. Anime.js opens each panel,
  draws each tube and grows the panel under the pointer; it only changes numbers the
  renderer reads.
- A visitor who asked for less motion, or whose browser cannot draw it, keeps the still
  picture `platform/priv/static/images/animations/datascape.webp`.
- The page joins the motion lab's links, the Design page's list, the showcase list in
  `public_documents.ex`, the walk's page list and the route handoff.
- Public changelog: Datascape in the Motion Lab.
- Checked in headless Chromium with WebGPU on the Mac's GPU: the picture draws at 1440
  and 1728 wide; the pointer at the right edge and at a corner flies that way with new
  panels and tubes arriving; resting on a panel grows it and shows the hand cursor,
  pressing it flashes it, and leaving clears the cursor; 60 frames a second flying flat
  out at 1728 wide; a held finger flies it at 390 wide; no sideways overflow at 1440,
  390 and 320; reduced motion keeps the still picture; a browser that gets no graphics
  device shows the still picture; no console errors. WebKit was not run.
- Not deployed.

## 2026-11-11 — Shared changes no longer wait for a sign-off

- **An ordinary shared change goes to every site once the template's check is clean**
  and is reported to Sean after (his answer of 11 Nov, following 5 Nov "deploys are
  automatic"). A protected action or a product decision inside one keeps its letter.
  Changed in `skills/regent-workflow/SKILL.md` ("Shared changes" step 2 and the protected
  list) and `skills/ash-signals/SKILL.md`. Skills only: nothing to deploy.

## 2026-11-11 — v185: Datascape, the audit's ordinary part and the shorter skills

- v185 is `4853c6d3`, released on 11 November (started 05:02:58Z, live 05:07:49Z) on
  Sean's "1. a" in the Datascape thread, alone, as an ordinary release, through
  `scripts/deploy.sh template-regents-sh` from a clean checkout, under the shared release
  lock. It carries `79e274e7` (the audit's ordinary part), `d76f38f5` (the shorter
  skills) and `4853c6d3` (Datascape). `14026da8` (skills text) landed on main during the
  check and is not in it; it needs no release. Still one machine, at the same size.
  Rollback is v184 `a7dabd82`.
- **One migration ran**, from `79e274e7`: `20261110035033 AddRoomMessageRemovals` creates
  the new, empty table `ash_template_app.room_message_removals` and changes no existing
  table. The slot claim and the decision put to Sean said "no migration"; that was
  wrong, and the Datascape thread had not read the migrations folder before saying it.
  After a rollback to v184 the table stays, unused.
- Full check on `4853c6d3`, clean tree, exit 0: `mix precommit` (hex.audit clean, Credo
  clean, 31 script tests, 445 browser walks with 5 skipped), then 176 Elixir (9
  properties), then the required-fixes check. WebKit not run on the Mac.
- Read live from headless Chromium, before and after: capabilities names `4853c6d3`
  (before, `a7dabd82`); `/healthz` 200; `/`, `/animations`, `/changelog`, `/docs` and
  `/showcase` answer 200 at 1280 and 390 wide with no page errors and no sideways
  scroll. `/animations/datascape` was 404 before and is 200 after at both widths, with
  the picture drawn (ready flag "true") on the Mac's GPU, flying when the pointer goes
  to the right edge, and no console errors; the Motion Lab links to it and
  `/sitemap.xml` lists it. `/llms.txt`, `/agents.md` and `/healthz` are the same bytes
  as before; `/openapi.json`, `/capabilities.json` and `/sitemap.xml` changed.
- Fly logs from the release start: no errors, crashes or refusals. One health check
  failed at 05:07:42Z while the new version started and passed at 05:07:49Z. All 32
  page and request lines after that were answered.

## 2026-11-11 — Work runs as an agent tree

- **Every session is the root of a cost-efficient agent tree** (Sean, 11 Nov). The root
  runs on Fable 5.2 at medium effort, plans, delegates, integrates and verifies. The
  explorer (`Explore`, Haiku 5.5) finds files, the worker (Opus 5.5, medium) edits code,
  the tester (Haiku 5.5) runs tests, and `unstick` (Fable 5.2, high) is used only when
  the root is stuck. Only useful work is delegated, never every role.
- Changed in `skills/regent-workflow/SKILL.md`: the new "Agent tree" section replaces
  the "Delegating" paragraph and "Delegation is optional"; "How a task runs" steps 4
  and 5 name the worker and tester. The four agents are defined on the Mac in
  `/Users/sean/.claude/agents/`. Skills only: nothing to deploy.

## 2026-11-11 — Home becomes the datascape (branch `wt/datascape-1110`)

- Home: as on regents.sh (its commit `fd118df1`), the datascape fills the window and the
  page opens on the picture alone. Pressing a panel in the picture brings up one glass
  panel in the middle that holds the whole page: the header, "Ash Template" with its line,
  Enter App, WebMCP Tools and the command-line link, the product tabs (named "Products" for
  assistive technology) and the foot. The world cube, the "Human Browsing" label and the
  Mission, Products, Staking and How it works sheets leave the home.
- The glass panel grows in from a third of its size. Two seconds after the last press,
  steering the picture again (the pointer anywhere past the panel's edges plus 28 px)
  shrinks it away to a third of its size and nothing; it stays away until the next press. A
  press on empty picture does nothing. Focus moving into the panel brings it up at once and
  keeps it up while focus stays inside, so a keyboard reaches every control. The stylesheet
  alone shows the panel whenever there is no moving picture: with reduced motion, without
  WebGPU and without scripts. The away panel stays focusable and readable by assistive
  technology. Until the page's script answers, the panel waits in the away pose; if it has
  not answered four seconds after the page loads, the stylesheet brings the panel in by
  itself (Sean, 11 Nov, "1. a"), and the hook then starts from the open panel.
- Header: the App button is gone. Enter App is the larger primary button with a Tangerine,
  Powder Blue and Platinum ring that follows its cut corners and shifts on hover and focus;
  WebMCP Tools is the design system's quieter secondary button at the same height.
- Foot: Buy $REGENT, About, Developer docs and the Agent guide. Privacy policy, Terms of use
  and the social links stay in every other page's footer. "© 2026 Regents Labs" stands on
  its own at the window's bottom right on every width, outside the panel.
  `AshTemplateWeb.Layouts.document_links` holds the four document links that the panel's
  foot and every other page's footer share; `AshTemplateWeb.Layouts.product_links` loses its
  `theme_toggle` option, which only the home turned off.
- Shared with regents.sh byte for byte: `platform/assets/js/datascape/field.ts` (the calm
  zone, `calm`, `calmAround` and `REST`, and the `steer` message),
  `platform/assets/js/hooks/datascape.ts` (the optional glass panel, `[data-datascape-glass]`,
  `data-datascape-glass-state` of `away` or `open`, and the two-second `GRACE` timed with
  Anime.js), `platform/assets/test/datascape.test.ts` and `platform/assets/css/pages/home.css`.
  The lab page `/animations/datascape`, which has no panel, is unchanged.
- Hooks: `Datascape` is registered on every page in `platform/assets/js/app.ts` and leaves
  `platform/assets/js/lab_pages.ts`; `WorldCube`, now used only by the cube lab pages, moves
  into `lab_pages.ts`; the `CubeLabel` hook (`platform/assets/js/hooks/cube_label.ts`) is
  deleted.
- The header mark is `platform/priv/static/images/brand/mark-flat-dark-clear.svg`, the dark
  mark without its own ground, which would show as a square on the glass.
- Removed from `AshTemplateWeb.HomeLive`: the hero, the four sheets, the card drawings, the
  tagline and the products' drawing, action and title fields. `worlds/0` and the products'
  rooms stay: the cube lab pages and the header and footer lab read them.
- The agent copy of the page reads in the page's order: name, line, the three actions,
  Products, the four document links, then the copyright.
- `scripts/drift.sh regents` now compares the files the two homes share (the home stylesheet,
  the datascape files, its hook, its unit tests and the still picture, by its git blob id)
  and, live, the two homes' tabs, every link in the panel and the copyright, saying when a
  home has no panel yet.
- Tests: `platform/test/ash_template_web/home_live_test.exs` and
  `platform/test/browser/homepage.spec.ts` rewritten for the page. Docs: `AGENTS.md`,
  `platform/THIRD_PARTY_NOTICES.md`, `docs/feature-map.md`, `docs/standardization-plan.md`,
  `skills/vgpu-island/SKILL.md` (the datascape joins the reference islands) and
  `skills/regent-workflow/references/design-system.md`.

## 2026-11-11 — Home: the products move to the panel's foot (Sean, 11 Nov)

- As on regents.sh: the four document links (Buy $REGENT, About, Developer docs, Agent
  guide) leave the home panel. Its foot now holds the product tabs under a small title,
  "Products"; the name, its line, Enter App, WebMCP Tools and the command-line link stay
  above the hairline. Every other public page's footer keeps the document links, Privacy
  policy and Terms of use.
- `AshTemplateWeb.Layouts.document_links` is folded back into
  `AshTemplateWeb.Layouts.product_links`, its one remaining caller. The agent copy of the
  home ends with the products and the copyright.
- Check: `platform/test/ash_template_web/home_live_test.exs`,
  `platform/test/browser/homepage.spec.ts`.

## 2026-11-11 — Released v186: the home is the datascape, as on regents.sh

- Live: v186 at 22:38Z on template.regents.sh; /capabilities.json build.commit c2a879e5.
  Rollback: v185 (4853c6d3). No migrations.
- Carries the home as on regents.sh (Sean, 11 Nov): the datascape fills the window with
  one glass menu over it. The page opens on the picture alone and a press on a panel
  brings the menu in; two seconds after the last press, steering the picture shrinks it
  away. The menu's foot is the title "Products" over the product links; the copyright
  stands at the window's bottom right; Privacy policy and Terms of use are in other
  pages' footers.
- Full check on c2a879e5: exit 0 (180 server, 39 script, 455 browser tests with 5 skipped,
  required fixes, command list, SIWA latest).
- Live read in headless Chromium with WebGPU, signed out: 37 checks held at 1440, 390 and
  320; home, /app, /about, /docs, /agents and /animations/datascape 200; no error lines
  in the app log after the release.
- `scripts/drift.sh` reads the home's products from the panel's foot. Against regents.sh
  the shared home files are the same; the live homes differ only in each site's own links
  and in the product order (the template lists Autolaunch first, regents.sh Patchbay).
- Not run: WebKit and Firefox; real phones; signed-in pages walked live.

## 2026-11-11 — Datascape: panels open as they come into sight (Sean, 11 Nov)

- Sean: flying, new panels "are already loaded when seen". The field brought each cell in
  ahead of the camera and its panels began opening at once, out of sight. Now the field
  tells whoever watches when each panel, and each tube's cell, comes into the picture
  (`Watcher.open`, `Watcher.draw`, in place of `arrive`), and the hook opens it then, so
  it is seen opening at any speed. The first picture still fills outward from its middle.
- A flat one-second wait was tried first: at full speed the camera crosses the window in
  under a second, so the leading third of the picture stayed empty.
- Check: `platform/assets/test/datascape.test.ts` ("opens each panel as the picture comes
  to show it, never before").

## 2026-11-11 — Released v187: the datascape's panels open on sight

- Live: v187 at 23:11Z on template.regents.sh; /capabilities.json build.commit 4b72983d.
  Rollback: v186 (c2a879e5). No migrations.
- Carries "Datascape: panels open as they come into sight" (Sean, 11 Nov: "the new items
  load in too quickly (they are already loaded when seen)") and the browser walk's wide
  posting allowance for its one person, which ends a check that failed at busy moments.
- Full check on 4b72983d: exit 0 (455 browser checks in 1.9 minutes, 180 server tests).
- Live read in headless Chromium with WebGPU, signed out: 37 checks held at 1440, 390 and
  320; a filmed flight at full speed shows a full picture with the panels at its leading
  edge still assembling; home, /app, /about, /docs, /agents and /animations/datascape
  200; no error lines in the app log.

## 2026-11-11 — An address spelled another way is the not-found page

- The router reads a percent-escaped address as the page it spells (`/%70rivacy` as
  `/privacy`), and `PublicDocuments.page/1` then looked the title up under the address as
  sent and crashed with a KeyError (a 500). It now answers the ordinary not-found page for
  any address no page is filed under. Taken from regents.sh 20334061 (Sentinel notice 5).
- `ODD_ADDRESS` in `trailing_slash_test.exs` (`/%70rivacy`, `/%61pp`, `/%61bout`) fails
  with the KeyError on the old code and passes on the fix.

## 2026-11-11 — The newest SIWA library: a signed request ends within the tolerance

- Every elixir-utils package moves from `d89c69df` to `dd2d3c6e`, which is `d89c69df` plus
  one SIWA library change (on elixir-utils main through e4494c0): a signed request whose
  `expires` less `created` is above the signature tolerance (300 seconds) is refused as
  `request_lifetime_too_long` (401 `http_signature_invalid`), and its single-use entry is
  kept until it expires. The regents CLI signs requests that last 120 seconds, so nothing
  an agent sends today changes.
- `make check-siwa-latest` asked for it (Sean, 28 Oct: every site on the newest SIWA).

## 2026-11-12 — Released v188: odd addresses are not found, and the newest SIWA library

- Live: v188 at 00:08Z on template.regents.sh; /capabilities.json build.commit 10f7a3fe.
  Rollback: v187 (4b72983d). No migrations.
- Carries "An address spelled another way is the not-found page" and the elixir-utils pin
  dd2d3c6e (the newest SIWA change).
- Full check on 10f7a3fe: exit 0 (181 server tests, 455 browser checks with 5 skipped, 40
  script tests, required fixes, command list, SIWA latest). WebKit not run on the Mac.
- Live read in headless Chromium at 1280 and 390: home, /app, /about, /docs, /agents,
  /privacy, /terms and /healthz 200; /%70rivacy and /%61pp 404 (500 before); no page
  errors. App log from the release start: one health check failed while the new version
  started, then passed; no error lines.

## 2026-11-11 — The site serves on the database's direct address

- The running site connects to the shared database's direct address,
  `direct.dzx6qo6xqzvojpv5.flympg.net`, as every site but Proximal does, and no longer
  through its pooler (Sean, 4a). The pooler keeps at least five real connections open for each login
  on every one of its processes that holds one of the login's clients, so the site's
  seven clients held 10 real connections on 30 October and 15 on 11 November.
- The Claude connector's sign-in keeps its rows through the site's own repository and
  pool, and the site no longer starts a second repository with two connections for it
  (Sean, 6a). Every elixir-utils package moves to a12f71b6 (on library main through
  e2f8332b): the SIWA pin dd2d3c6e with that change (ff5051e), and nothing else. The
  provider refuses a repository that puts no schema on its queries, and its own queries
  are not logged; the OAuth library's own queries (Boruta's) are logged like the site's at
  the debug level, which production does not print. A machine holds six
  connections: five `ash-template-web` and one `ash-template-listen`.
- Production admits only the direct address for `DATABASE_POOLED_URL`; the secret keeps
  its name. The serving connection sends the limits the sites send as startup settings:
  `statement_timeout` 15000, `lock_timeout` 5000 and
  `idle_in_transaction_session_timeout` 15000, and no longer turns off named prepared
  statements. The listening connection uses the same login and address.
- Removed the pooler's certificate (`platform/priv/certs/regents-platform-prod-pooler-ca.pem`)
  and the code that checked it.
- The connector test counts the sign-in's queries from the site repository's own
  query events.
- README and the ash-data skill: nobody serves through the pooler, and why; the
  connector's sign-in shares the pool; the variable each site reads for its serving
  login; the `template-runtime` login keeps the limits stored on it on 27 October.
- Review fixes (12 Nov): the docs no longer say every site is off the pooler (Proximal is
  still on it), and `database_config_test.exs` shows production refusing any other host,
  port, query option or a trailing dot, for both the serving and the release login.
- Releasing it needs the secret changed with it: `DATABASE_POOLED_URL` keeps its login
  and moves to the direct host, staged so it takes effect with the new image. A plain
  deploy, or a plain secret change, stops the site at boot (each version admits only its
  own host). Rollback is the previous image and the old secret, together.

## 2026-11-12 — Released v189: the site serves on the database's direct address

- Live: v189 at 00:23Z on template.regents.sh; /capabilities.json build.commit 43e7d7d3.
  Rollback: v188 (10f7a3fe) with DATABASE_POOLED_URL's host set back to the pooler, staged
  through the same never-shown pipe. No migrations.
- Carries "The site serves on the database's direct address" and the elixir-utils pin
  a12f71b6 (the sign-in library on the site's own pool, with the newest SIWA change).
- Secret: Sean's go (12 Nov 00:07Z, "1. a") covered one read of DATABASE_POOLED_URL on the
  live machine. Only its host moved, from pgbouncer. to direct.; the login, password and
  database name are unchanged. The value was staged with `fly secrets import --stage` on
  stdin and never printed, then landed with the image.
- Full check on 43e7d7d3: exit 0 (181 server tests, 455 browser checks with 5 skipped, 40
  script tests, required fixes, command list, SIWA latest). WebKit not run on the Mac.
- Live read in headless Chromium at 1280 and 390: home, /app, /about, /docs, /agents,
  /privacy, /terms and /healthz 200 (the health page reads the database); /%70rivacy and
  /%61pp 404; no page errors. A token request for an unknown app answered invalid_grant,
  so the sign-in service's locked read ran on the site's pool. App log from the release
  start: one health check failed while the new version started, then passed; no error
  lines.

## 2026-11-12 — A picture inside a panel that grows in is drawn sharp

- The canvas island (platform/assets/js/canvas_island.ts) sized its drawing buffer from
  getBoundingClientRect, which includes any transform round it. An island that started
  inside a panel still scaling in (regents.sh's home glass starts at scale .3) drew at
  the shrunken size and stayed blurred once the panel had grown, because a transform never
  reaches a ResizeObserver. It now measures the canvas's laid-out box (clientWidth and
  clientHeight), the same size the ResizeObserver reports.
- New test in platform/assets/test/canvas_island.test.ts: a canvas laid out at 300 by 200
  inside a panel shown at 30% draws at 300 by 200. It fails on the old measure.
- Found and built by the regents.sh product tiles lane (11 Nov), which needs it for the
  home page's product tiles; shared, so it ships here first.

## 2026-11-12 — Released v190: a picture inside a panel that grows in is drawn sharp

- Live: v190 at 00:46Z on template.regents.sh; /capabilities.json build.commit f70cfa1b.
  Rollback: v189 (43e7d7d3). No migrations, no pin change.
- Carries "A picture inside a panel that grows in is drawn sharp" (regents.sh's patch) on
  top of 2cb068f8 (skills: sites never wait on each other).
- Full check on f70cfa1b: exit 0 (181 server tests, 455 browser checks with 5 skipped, 41
  script tests, required fixes, command list, SIWA latest). WebKit not run on the Mac.
- Live read in headless Chromium at 1280 and 390: home, /app, /about, /docs, /agents,
  /privacy, /terms and /healthz 200; odd addresses 404; no page errors. On the home page
  at 1280 by 900 and device pixel ratio 2, every island's drawing buffer is its laid-out
  size times the capped ratio (the datascape 1460 by 1026 under the pixel budget, each
  card 177 by 75 for 118 by 50). App log from the release start: no error lines.

## 2026-11-12 — Deploys never wait on another site's

- Sean, 12 Nov: "I do not want to wait, I want it parallelized". `scripts/deploy.sh`
  ran its whole build and release under `/tmp/regent-shared-db-release.lock`, the one
  lock every site's deploy took, so each release waited for any other site's. It now
  holds `/tmp/regent-release-<app>.lock` for its whole run (two deploys of one app take
  turns; template-regents-sh and proximal each have their own), builds with
  `--build-only --push` and no shared lock, then switches the app to
  `registry.fly.io/<app>:<short commit>` under whichever of the two database places,
  `/tmp/regent-shared-db-release.lock` or `-2.lock`, is free. The live-image check now
  runs under the app's lock, so two deploys of one app can never cross. The shape is
  regents.sh's (main 710bbc18), with the template's own refusals kept.
- Run it as it is, never inside `lockf`: it takes its own locks.
- README "Deploy" says the same. Proximal's script has the same shape and moves with
  its next release, as each site's does (control coordination/ash-template.md, 00:37Z).

## 2026-11-12 — Released v191: deploys never wait on another site's

- Live: v191 at 00:55Z on template.regents.sh; /capabilities.json build.commit e09a8678.
  Rollback: v190 (f70cfa1b). No migrations, no pin change, no app code.
- The new `scripts/deploy.sh`'s first run: the build took no shared lock, the switch
  found image `e09a867` already built and took place 1. Live read at 1280 and 390:
  pages 200, odd addresses 404, no page errors, sign-in metadata 200.

## 2026-11-12 — Connected apps: Claude's published identity

- Sean, 29 Oct, of Claude's connector settings: "can we do the CIMD setting instead of
  the 'register automatically'?", then "1. yes, do this asap", on 11 Nov "1. a 2. a" for
  the CIMD version, and on 12 Nov 00:07Z "2. a": release it after a fresh independent
  review and a full check. Claude may now name itself by its published identity,
  `https://claude.ai/oauth/mcp-oauth-client-metadata`, instead of registering a new app
  on every connection. Discovery says so (`client_id_metadata_document_supported`);
  registration keeps working for other apps, and an address and a registered id are
  never taken for each other.
- Rebuilt on main from `claude/cimd-1029` through `agent-access/cimd-1111`. Every
  elixir-utils package moves to `240e9385` (`eu/cimd-on-pin-1112`, on elixir-utils main
  through `e389dd6e`): the published-identity commits merged onto `a12f71b6`, the pin
  before, so `RegentOAuth.ClientDocuments` uses the site's repository
  (`RegentOAuth.repo()`, `log: false`) like the rest of the provider. Only oauth, http
  and mcp_events change; mcp_events callbacks now use `RegentHttp.Public`, the one
  checked outbound request. `240e9385` has no G1 code.
- Migration `20261111060000_oauth_client_documents` adds one empty table
  (`RegentOAuth.Migration.V3`) and changes nothing existing.
- Opening consent (`GET /oauth/authorize`) is limited to 30 requests a minute by
  address, as registering is: a signed-in person's consent may read a connecting app's
  published identity and record the app. Allowing or cancelling (`POST`) has 120, like
  token and revocation.
- A read again of a recorded identity takes only its name and callbacks; the app keeps
  the scopes it holds (the adversarial review found the read again replaced them with
  this machine's list). The library review of 12 Nov added proofs for a failed read, a
  read again and refused ids, and says the site repository's query events carry
  parameters and rows, so the site's handlers read measurements only (the template's
  read only `queue_time`).
- The fresh review of 12 Nov found one should-fix, now fixed in the library (`240e9385`):
  every person's Claude connection is one client row, and token exchange, refresh and
  disconnect locked that row, so all of the site's Claude sign-ins took turns and a
  request with Claude's address and an unknown code, from anyone, joined the queue.
  They now lock one person's connection to one app, and an unknown code takes no lock.
  Also fixed: an address that does not answer just now shows an "Unavailable" page with
  a 503 (before, raw JSON at consent and "no longer works" at Allow), and the read names
  this site in its user-agent. One person's Claude accounts on one site are one
  connected app, as a published identity means.
- New check: `claude_connector_test.exs` connects Claude by its published identity
  through this site's endpoint, consent, token exchange, `/mcp` and refresh.
- Protected (sign-in and a migration): Sean's 12 Nov "2. a" is the go.

## 2026-11-12 — Released v192: Claude may connect by its published identity

- Live: v192 at 01:26Z on template.regents.sh; /capabilities.json build.commit cc4a83d3.
  Rollback: v191 (e09a8678); the new `oauth_client_documents` table stays, and v191 never
  reads it. Sean's go: 12 Nov 00:07:57Z "2. a".
- Migration `20261111060000_oauth_client_documents` ran in the release command (one new
  empty table). elixir-utils pin `240e9385`.
- Live read: discovery says `client_id_metadata_document_supported: true`; consent signed
  out with Claude's address shows the sign-in page; a token request with Claude's address
  and an unknown code is refused; pages 200 at 1280 and 390 with no page errors.
- Not proven: a read of Claude's document from Fly's network (the browser walk and the
  tests cannot reach claude.ai). The first real Claude connection proves it; if consent
  shows "Unavailable", roll back to v191.

## 2026-11-11 — A test holds every write to the site's own schema

- `platform/test/ash_template/schema_prefix_test.exs` makes a table of the same name in
  `ash_template_app` and in `public`, inside the test's own transaction, and writes
  through a resource that names no schema, as the site's resources do. A create, read,
  update and destroy, a single upsert, a bulk upsert and `Ash.update_many` (one MERGE on
  PostgreSQL 17) change only the site's rows, and the rows planted in `public` stay as
  they were. It checks the failure in ash_postgres 2.10.0 through 2.15.2, which sent
  `Ash.update_many` and upserts to `public` (upserts through MERGE from 2.10.0 unless it
  was turned off, and always from 2.13.1); it has not been run against those releases to
  see it fail. `platform/mix.exs` names the test beside the ash_postgres pin
  (`55db7d44`, #910), so the pin moves only after it runs clean. Test-only; nothing to
  release.

## 2026-11-11 — Adding an index to a busy table

- `skills/ash-data/references/migrations-and-concurrency.md` gains "An index on a busy
  table", in place of a paragraph that only said to look things up: measure the read
  with `EXPLAIN (ANALYZE, BUFFERS)` first, declare the index with `concurrently: true` in
  `custom_indexes` (the unread-notifications index is the example), keep the migration
  `mix ash.codegen` writes for it as it is, and clear an invalid index left by a failed
  build. Only a schema's owner indexes it: a site its own schema, a shared library
  (`regent_identity`, `regent_agents`, `regent_points`, `regent_payments`) through
  `/app/bin/migrate-shared` after Sean's go, Regents its `regent_names` table.
- `skills/ash-data/SKILL.md` and `platform/README.md` point to it. Docs only.

## 2026-11-11 — One class of background work per queue

- Each Oban queue now holds one class of work, so a slow or failing service holds up
  only the jobs that wait on it. Asking Jev to label a decision is a model call, so its
  trigger (`AshTemplate.Notes.Decision`, `:ask_jev`) moves from `outside_calls`, which
  it shared with the notes webhook and IndexNow, to a new `labels` queue (limit 3).
  The queue list and its comment in `platform/config/config.exs` name each class:
  `default` and `points` the database, `ens` and `points_chain` chain reads,
  `chat_responses`, `conversations` and `labels` model calls, `outside_calls` every
  other outside website.
- `skills/elixir-stack/references/oban.md` gains "Queues": the four classes and the
  template's queues for each, when a kind gets its own queue, how to choose a limit
  by what the job waits on, when to raise or lower it, and that moving a job to
  another queue needs no migration. `skills/elixir-stack/SKILL.md` says it in one
  line.
- A label job already waiting in `outside_calls` when this ships still runs there.

## 2026-11-11 — Every repeatable template job names its uniqueness

- `AshTemplate.ErrorPruner` runs or waits once at a time (`fields: [:worker]`,
  `states: :incomplete`), so a slow prune never meets a second one.
- `AshTemplate.SharedReading.Heal` keeps one reread of each kind waiting at a time
  (`keys: [:kind]`, waiting states only), so a busy queue never piles up a minute's
  worth each minute, and a reread left running on a stopped machine never holds up
  the next.
- `AshTemplate.IndexNow.submit/1` keeps one copy of the same list waiting
  (`keys: [:urls]`, waiting states only); a list queued after its sending began is
  sent again. Its check comes after an hour live (`docs/feature-map.md`, Gaps).
- `skills/elixir-stack/references/oban.md` gains "One job per thing, and effects safe
  to repeat": which keys, why `period: :infinity`, which states for which kind of job,
  how Oban 2.24 merges a worker's `unique:` with one given to `new/2`, and that a job
  can still run twice, so each effect carries a stable key. `skills/elixir-stack/SKILL.md`
  says it in one line.

## 2026-11-11 — Oban's pruning and rescue baseline written down

- `skills/elixir-stack/references/oban.md` now says that the top-level `pruner:`,
  `lifeline:` and `cron:` keys are what start Oban's maintenance, and sets the
  baseline: an explicit `max_age` (a bare pruner keeps jobs 60 seconds),
  `rescue_after` above the slowest single run, `cron:` even when empty, and never
  `plugins: false`, which turns all three off. Checked in the template's own
  configuration: with AshOban's wrapper, Oban starts `Oban.Cron`, `Oban.Pruner`
  (7 days) and `Oban.Lifeline` (10 minutes) under the database leader. No
  configuration changes. Docs only.

## 2026-11-11 — Public documents answer 304, and the contract is a route

- `send_cached/4` in `AshTemplateWeb.PublicPagesController`, which sends every public
  document and agent file, now answers 304 with no body when `If-None-Match` names the
  body's ETag (one tag, a list, a weak `W/` tag or `*`), and sends the endpoint's
  static headers (`AshTemplateWeb.Endpoint.static_headers/0`: no scripts, no framing,
  nosniff, no referrer), since none of them is a page. `/api/v1/about` and
  `/api/v1/docs` go through it too, so they gain the ETag and cache.
- `/api-contract.openapiv3.yaml` is a route (`api_contract/2`) that sends the contract
  with `x-regents-contract-major` and `x-regents-contract-digest`, both read from the
  file at compile time. The `ContractHeaders` plug that added them in front of
  `Plug.Static` is deleted, the file leaves the static paths, and the
  `application/yaml` MIME entry it needed is gone. The browser walk opens the
  contract with the other documents (`platform/test/browser/pages.json`).
- `platform/README.md` says how public documents are sent. The checks for the 304
  answers and the contract's headers come after an hour live (`docs/feature-map.md`,
  Gaps).

## 2026-11-11 — `make pins`: every site's shared-library pins in one table

- `scripts/pins.sh` (`make pins`, and `make drift` after its file comparison) reads
  each site's `platform/mix.lock` and `Makefile` from its main branch on GitHub, and
  this checkout's for the template, and prints one row per pin: every elixir-utils
  commit a site locks, its design-system and ash_postgres commits, the SIWA library
  it builds and the regents-cli its Makefile checks commands with. Each row says how
  many commits the pin is behind the template's pin and the library's main, and how
  many days. Commits are counted in a copy of each library's history (commits and
  trees only) in `platform/_build/drift/libraries`; the table is also written to
  `platform/_build/drift/pins.md`.
- `scripts/github.sh` holds the site list and the two GitHub reads `scripts/drift.sh`
  and `scripts/pins.sh` share. `scripts/init.sh` removes both, as it removes the drift
  report, for a new product.
- First run, 11 Nov: elixir-utils pins range from in step with the template to 13
  commits behind it (Keyfleet, Autolaunch); every site is on ash_postgres `55db7d4`;
  Regents checks commands with regents-cli v1.10.23, the rest with v1.10.24.

## 2026-11-11 — The schema-prefix probe lives with the test helpers

- The resource the schema-prefix test writes through (`AshTemplate.SchemaPrefixProbe`,
  in its own `AshTemplate.SchemaPrefixProbes` domain) moves from inside
  `platform/test/ash_template/schema_prefix_test.exs` to
  `platform/test/support/schema_prefix_probe.ex`. A resource defined inside a test file
  is compiled after the protocols are consolidated, and the test run warned about it.
- `platform/mix.exs` compiles `test/support` with `lib` in the test environment
  (`elixirc_paths(:test)`), so test-only resources are built before consolidation.
  Test-only; nothing to release.

## 2026-11-11 — Review fixes to the queues, pins and public documents

- One range for the ash_postgres schema bug, read from ash_postgres's own history:
  2.10.0 through 2.15.2 sent `Ash.update_many` and upserts to `public` (the hand-built
  MERGE arrives in 2.10.0, and the hand-built upsert, with no setting to turn it off, in
  2.13.1). The schema-prefix test, `platform/README.md`, the test's entry above and
  `security/required-fixes.json` all say so.
- `default` and `points`, the database queues, are now 1 and 2 (they were 5 each, so
  together they could take all 5 of the serving pool's connections from page requests);
  together they leave 2 for pages. `skills/elixir-stack/references/oban.md` says the
  database queues together stay below the pool, with room left for requests.
- The hourly IndexNow job runs in `default`, since it only queues the sitemap's sending,
  which stays in `outside_calls`.
- `oban.md` says that Oban's Basic engine holds a unique job's lock until the
  transaction that queued it ends, so a second save queuing the same job meanwhile
  queues nothing, and neither is queued if the first rolls back. A unique job whose keys
  other saves share, such as `AshTemplate.IndexNow.submit/1`, is queued after the commit,
  from `after_transaction`; `skills/elixir-stack/SKILL.md` and IndexNow's own docs say
  the same.
- `make pins` (`scripts/pins.sh`): a site's Makefile read lets only a 404 through, any
  other failure stops the run, and a site with no `platform/mix.lock` says so. Each
  library copy is read through its own `--git-dir`, so a damaged copy never reaches
  the checkout around it, and the copies fetch pull requests' heads, so a pin on a pull
  request's commit is counted instead of called "not on GitHub".
- The send_cached comment says a public document changes with a release or with the
  server settings read at boot. `oban.md` says `oldest_unfinished` counts running jobs
  too. `skills/ash-data/references/migrations-and-concurrency.md` says a concurrent index
  build waits for older transactions anywhere in the database, the other sites' included.
- The new checks for the 304 answers, the contract's headers and IndexNow's
  uniqueness are held until the change has worked live for an hour:
  `static_cache_test.exs` and `index_now_test.exs` are as on main, and
  `docs/feature-map.md` lists the three as Gaps. `skills/ash-webmcp/references/regents.md`
  names the template's contract route in place of Regents' plug.
- `make drift` (`scripts/drift.sh`) counts a file as missing only when GitHub answers
  404; any other failure stops the run, and a site with no `platform/mix.exs` says so.
- Serving, development and tests each hold 5 connections, one setting in
  `AshTemplate.DatabaseConfig` (`@pool_size`): local development had 2 since the
  template was cut from Regents on 21 September, with no reason given, so its jobs alone
  could take every connection; development against the shared database had none set, so
  Ecto's 10. With 5 everywhere, the database queues' 3 leave 2 for pages in development
  as in production. The browser walk's server (`platform/playwright.config.ts`) no
  longer sets `POOL_SIZE=3`, which nothing ever read; it runs on the same 5.
- Checked: `mix format` (no change), a compile with warnings as errors, and the tests
  for the changed files (16 of 16). `make pins` and `make drift` ran for every site.
- The schema-prefix test, run once with ash_postgres pointed at Hex 2.15.2, failed where
  it should: "an upsert, of one record or many, lands only in the site's schema" (the
  site's table stayed empty: the upsert went to `public`) and "updating many records at
  once changes only the site's rows" (the site's rows kept their old amounts). The
  create, read, update and destroy test held. The pin went back to 55db7d4, with
  `platform/mix.exs` and `platform/mix.lock` unchanged.
- Full check on `b0a397ad`, clean tree, exit 0: `mix precommit` (hex.audit clean, Credo
  clean, 31 script tests, 448 browser walks with 5 skipped), then 179 Elixir (9
  properties), then the required-fixes check. The first full check, on `81b638c7`,
  stopped in the walk: on the phone, Walk Agent's window did not say it had come to rest
  within 5 seconds (`platform/test/browser/agents.spec.ts`). Run alone it failed once
  more while the Mac was busy, then passed at both widths with the development pool at
  2 and again at 5, so the wait is the busy Mac's, not the pool's.

## 2026-11-12 — The ops quick wins land on main

- `tpl/quick-wins-ops-1111` (the entries above from "A test holds every write to the
  site's own schema" on) is merged onto main after v192. Where it met main's own
  changes: `make drift` reads a picture's blob id as main does, and a picture, like
  any other file, counts as missing only when GitHub answers 404; the ash-data skill
  keeps main's line on the database (the direct address, a pool of 5, never the
  pooler) and says at most two releases switch over at once, as the release checklist
  does since 12 Nov, in place of "releases take turns".

## 2026-11-12 — Released v193: the ops quick wins

- `04c0d28e` (the merge of `tpl/quick-wins-ops-1111`) is v193 on template.regents.sh,
  switched at 01:52Z with `scripts/deploy.sh`. No migrations. Rollback: v192
  (`cc4a83d3`).
- Full check on `04c0d28e` with a clean tree, exit 0: 41 script tests, 458 browser walks
  with 5 skipped, 186 Elixir (9 properties), then the required-fixes check.
- Live read: `/capabilities.json` names `04c0d28e`; `/api-contract.openapiv3.yaml`,
  `/llms.txt`, `/openapi.json`, `/agents.md` and `/api/v1/about` answer 304 to their
  own ETag, plain or weak, and 200 to another; the contract carries major 11 and its
  digest, `application/yaml` and the static headers; the pages answer 200 at 1280 and
  390 with no page errors, and the spelled-out addresses 404. Fly logs: one health
  check failed at 01:52:47Z while the new machine started and passed at 01:52:53Z; no
  errors from the site after that.

## 2026-11-11 — Product events, the cohort report and top queries in the visit log

- The visit log's `step` names are now the product-event vocabulary every site shares:
  the journey's four (`sign_in_opened`, `signed_in`, `pairing_code_shown`,
  `agent_paired`) and one value name for each site (`AshTemplateWeb.VisitLog.values/0`:
  `note_created`, `contribution_made`, `fix_succeeded`, `eval_completed`,
  `launch_confirmed`). They live only in the visit lines (Sean's 3a): no table, no
  cookie beyond `_visit`, nothing stored. `docs/logging-replay-plan.md`, "Product
  events", lists who writes each one.
- The template's value step, `note_created`, comes from a new `:note_committed` signal
  (`AshTemplate.Notes.Signals`) that `Notes.Note` `:create` emits in the
  `:after_transaction` phase, so Ash emits it only for a create that committed and
  answered `{:ok, record}`. Nothing listens to it: `AshTemplateWeb.VisitLog.Events`
  writes the line from Ash's `[:ash, :signal, :emitted]` telemetry in the action's own
  process, so it carries that request's or page's visit and surface. The line names the
  note's account, whether the person or their agent acted, and says which in its
  outcome. Like `VisitLog.step/2`, `VisitLog.value/2` takes only a name in `values/0`
  and rescues nothing. `skills/ash-signals/SKILL.md` lists the signal and how each site
  maps its own value action.
- `signed_in` is written only when the sign-in exchange binds the browser to an account
  (`x-ash-session-changed: true`); a refresh of the account it already has writes none.
  The account is the next line of the same visit, joined by the visit id alone
  (`docs/logging-replay-plan.md`, "First touch").
- Calls to the hosted MCP server at `/mcp` have their own surface, `mcp`, and every
  `/api` and `/mcp` call, forwarded ones included (`RegentAgents.HTTP` under
  `/api/agents/v1`), is a `tool.call` line by its whole path (`VisitLog.call?/1`), with
  the MCP caller as its actor.
- `mix visit_log.cohorts [PATH]` prints weekly sign-in cohorts by source, activation (a
  first value step), D1 and D7 return and the median value steps of an activated
  account, from Sentinel's day export alone (`GET /api/ops/logs/:app/day`), from a file
  or standard input (`AshTemplateWeb.VisitLog.Cohorts`). Sentinel is the only place
  that keeps the visit lines past a few hours (30 days), but an export holds the last
  24 hours, so D7 needs eight exports saved a day apart and joined; a row in two
  overlapping exports counts once. A 30-day export would need no joining
  (`docs/logging-replay-plan.md`, "Cohort report" and "Sentinel's part").
- `mix db.top_queries [count]`, and `/app/bin/top-queries [count]` on a deployment,
  print the statements on the site's own schema that took the most database time, from
  `pg_stat_statements`, 20 unless a count from 1 to 100 is given
  (`AshTemplate.TopQueries`, `AshTemplate.Release.top_queries/1`). It only reads: it
  stops when the extension is missing and never creates it, and on a deployment it
  connects on the serving login with one connection. `AshTemplate.TextTable` writes
  both reports' tables.
- `platform/README.md` ("Visit lines" and the release commands) describes both reports.
  The checks for the value step, the cohort report, the top-queries report and the
  sign-in step are added once the change has worked live; `docs/feature-map.md` lists
  them as Gaps.
- Ported from `claude/quick-wins-measure-log-1029` (`73c7dd54`), not from
  `claude/quick-wins-measure-1029`, which stored measurements in a table.
- Checked after main `8ae64187` was merged in and after the review's fixes: `mix
  format`, a compile with warnings as errors, and the tests for the changed files'
  areas, 76 of 76 (6 properties): the visit log and visit lines, notes, the agent-note
  Points award, the hosted MCP server and the Claude connector, sign-in, the body limit
  and the feature map. The cohort report was run by hand on made-up day-export rows:
  two accounts from two sources, a value step by an agent, a warning line, a sign-in no
  later line names, the same rows twice from overlapping exports (the same report), an
  empty input, and a line in another shape (it stops with the error). The full check
  comes next.

## 2026-11-12 — The visit-log quick wins land on main

- `tpl/quick-wins-log-1111` (the entry above, "Product events, the cohort report and
  top queries in the visit log") is merged onto main after v193. Only the changelog and
  the feature map's Gaps met main's own changes; both keep every entry, and the Gaps
  list now holds the ops quick wins' three checks and the visit log's four.

## 2026-11-12 — The wallet mark stays through page updates

- A wallet button marked "waiting on the wallet" lost that mark whenever the page
  updated while the wallet still had the press (a new amount, a wallet change, a new
  review). The OnchainSteps island now tells LiveView the mark is its own before
  setting it, so a page update leaves it on the button until the wallet answers.
  Every press still reaches the wallet. Ported from regents.sh `5ec5b366`.
- Not walked: the browser walk attaches no chain, so wallet buttons stay a listed gap
  in `docs/feature-map.md`.

## 2026-11-12 — Tab fills keep their place through page updates

- The tabs island now tells LiveView itself that its underline's position is its own,
  as its comment already promised, so a fill that arrives in a page update no longer
  jumps back under the first tab on the next one. The motion lab and the Grammar
  pages drop their per-page `phx-mounted` markers, which LiveView 1.2.13 skips for an
  element that arrives in a page update. Ported from regents.sh `f417ca09`.

## 2026-11-12 — Released v194: the visit-log quick wins and three site fixes

- `ce5503d3` (main `a80b2db0`, the merge of `tpl/quick-wins-log-1111` and the merge of
  `tpl/site-fixes-1111`) is v194 on template.regents.sh, switched at 02:25Z with
  `scripts/deploy.sh`. No migrations. Rollback: v193 (`04c0d28e`).
- Full check on `ce5503d3`, exit 0: 41 script tests, 458 browser walks with 5 skipped,
  186 Elixir (9 properties). One run before it on the same commit failed one browser
  walk (phone width, signed in, `/polls`: the live connection was not ready within 5 s
  while the Mac's load was 58); the rerun passed.
- Live read in headless Chromium (WebKit not run): `/capabilities.json` names
  `ce5503d3`; `/`, `/about`, `/docs`, `/agents` and `/animations` answer 200 at 1280 and
  390 with no page errors and no sideways scroll; the motion lab's tab fill carries its
  own position. Fly logs: no errors after the switch.

## 2026-11-12 — Value cards in the motion lab

- `/animations/value-cards`: forty-four value cards, one for each thing Autolaunch, Techtree,
  Patchbay, Keyfleet, Cloak, $REGENT and WebMCP do. Each card is dark in both themes, with a
  square panel of small coloured glyphs drawn by vgpu in the shared canvas island, its own
  three-colour gradient mixed in OKLab, and a pattern that follows a mouse.
- `AshTemplateWeb.Components.ValueCards` is the row a site uses: each card is a map of its
  panel's name, its words, the colour its name takes and where it goes. A card with no
  destination is not a link.
- Each panel is one file in `platform/assets/js/value_cards/panels/` (colours, grid, still
  moment and shader body); `panel.ts` holds the shader code they share. Every panel on a page
  draws on one GPU device.
- `npm run stills:value-cards` draws each panel's still frame into
  `platform/priv/static/images/value-cards/`. The still is the picture until the panel has
  drawn, and stays for a visitor without WebGPU or who asked for less motion.
- `skills/vgpu-island/references/value-cards.md` says how a site takes a card.

## 2026-11-12 — Forms and routes: one scale, five colours, forms checked on leaving a field

- Every page draws from the design system's spacing scale (0 to 64px in 8px steps) and
  type scale (40/48, 24/32, 18/26, 16/24, 14/20, 13/18, one weight), and from five
  colours in `platform/assets/css/tokens/root.css`: ground, raised, ink, quiet and
  signal, each at 4.5:1 or more for text where it meets another. No gradients on the
  forms and app pages; the homepage's ringed Start button, the two cube pictures and
  the showcase labs keep their own art. The second accent, the products' tones, the
  derived panel and line colours and the colour mixes are gone (`--ash-accent`,
  `--ash-accent-warm`, `--ash-line-strong`, `--ash-panel-strong`), and a chosen sidebar
  row has one mark.
- Forms: one column, labels above the field, each field checked when the visitor leaves
  it (`phx-debounce="blur"`), never while typing. Error words say what to do
  (`AshTemplateWeb.FormErrors`: "Fill this in.", "Add at least 2.", "Use 120 characters
  or fewer."; chat's empty message: "Write a message."), and each field's error line
  keeps its room, so nothing below it moves. The room, direct-message and chat boxes say
  why a message cannot be sent beside Send; a vote with no choice says "Choose one, then
  vote." under the choices and clears once one is picked. Field order and every request
  are unchanged.
- Field states (focus, disabled, loading, error) come from design-system `a2431378`
  (branch `ds/field-states-1112`), which also gives the account card the page's
  spacing and drops the profile form's "The name people see for you." line (its tip
  moves beside the Profile heading), so every site's Account page moves with that pin.
- Phones and tablets: every press is at least 44px on touch screens, and the desktop
  keeps its sizes (its small links pass WCAG 2.5.8 by their spacing). The account tabs
  wrap instead of scrolling sideways. The docs tables stand as cards under 768px, keeping
  their table roles and naming each cell's column (`PublicDocuments.html/1`, with
  `AshTemplate.Markdown.parse!/2`); code wraps below 1024px; the grammar showcase's
  layers table stacks the same way.
- Accessibility: the homepage's header and copyright now sit in page landmarks.

## 2026-11-12 — design-system pin moves to 33d5aa96

- The template pins design-system `33d5aa96` (main): the field states and account
  spacing the forms audit needs, plus the style check script, `rg-figure` and
  `Regent.Primitives.figure`, and the nested-cut corner and focus-ring tokens. The
  primary button's focus ring is now cut to follow the button, on every page.
- The style check (`sh assets/vendor/regent_ui/style-check.sh` from `platform/`) reports
  27 breaks in the template today, so it is not part of `make check` yet.

## 2026-11-12 — Value cards taken back off main until they pass the browser walk

- `/animations/value-cards` (`91d68a70`, `d379d721`, the two entries above) crashed the
  browser every time at phone width (390 and 320) in the browser walk, on main before
  anything else was merged; it had landed without the walk being run. Both commits are
  reverted here so main can release. The work is whole in those two commits; it comes
  back when the page opens at all three widths.

## 2026-11-12 — Released v195: the forms audit and design-system 33d5aa96

- `4d972bbc` is v195 on template.regents.sh, switched at about 05:00Z with
  `scripts/deploy.sh`: the merge of `tpl/forms-audit-1112`, the design-system pin
  `33d5aa96` and the value cards revert. No migrations. Rollback: v194 (`ce5503d3`).
- Full check on `4d972bbc`, exit 0: 41 script tests, 458 browser walks with 5 skipped,
  186 Elixir (9 properties). The run before it, with the value cards still in, failed
  that page at 390 and 320 wide every time.
- Live read in headless Chromium (WebKit not run): `/capabilities.json` names
  `4d972bbc`; `/`, `/about`, `/docs`, `/agents`, `/animations` and `/notes` answer 200 at
  1280 and 390, light and dark, with no page errors and no sideways scroll;
  `/animations/value-cards` answers 404. Fly logs: no errors after the switch.
- Still open: in the light theme the primary button rests on the pale raised colour
  (`#DAD8C7`) with dark words, so it reads quieter than an outlined button.

## 2026-11-12 — Frosted glass in the motion lab

- `/animations/frosted-glass`: a large tree seen through a leaning pane of frosted glass
  with a lamp in front of it, ported from the frosted-glass study (its v6 is the first
  look). The section is three windows tall and the picture stays in the window: at the
  top the visitor is among the tree's boughs, halfway down the whole tree stands in view,
  and at the bottom it stands in a forest. The forest is rows of the same tree, drawn by
  the same bough and trunk code, each sized, mirrored and nudged so no two match, hazier
  the farther they stand; on a narrow window the eye stands farther back and the rows
  closer, so the phone sees trees and not sky.
- Six looks, chosen by `?look=` and set in `platform/assets/js/frosted_glass/looks.ts`:
  Lifelike (pebbled glass in a wire mesh), Reeded (vertical ribs, each a small lens),
  Blocks (glass blocks in thin joints), Mist (fogged glass that wipes clear under the
  pointer or a finger and fogs back in about nine seconds), Night (the bark glowing cyan
  in the dark) and Ember (the same in amber). None is lit brighter than v6.
- The glass is a vgpu canvas island (`platform/assets/js/hooks/frosted_glass.ts`, drawing
  in `platform/assets/js/frosted_glass/`): the plant is drawn to a target, blurred twice,
  and the glass pass lays the surface over it; Mist keeps its fog in two targets passed
  back and forth, each frame letting it creep back and wiping the pointer's stroke. Anime.js
  moves the lamp, the gaze and the wander, and eases the scroll into the journey. The
  island stops drawing when nothing moves and pauses off screen. With less motion the
  lamp and wander hold still and the scroll alone changes the picture; a browser that
  cannot draw it shows `priv/static/images/animations/frosted-glass/<look>.webp`.
- The page joins the motion lab index, the design map, the route catalog (handoff
  regenerated), the showcase list in `public_documents.ex` and the browser walk's pages.
- Public changelog: the frosted glass in the Motion Lab.
- Checked headless in Chromium with WebGPU: all six looks reach ready at 1280, 390 and 320
  with no sideways scroll; scrolling changes the picture; a tab change repaints without
  starting again; Mist clears under a pointer and under a finger at 390 and fogs back
  within ten seconds; with less motion the picture holds still and the scroll still moves
  it; without WebGPU the still shows; no console errors. WebKit not run on the Mac.

## 2026-11-12 — Released v196: the Frosted Glass lab page

- `70128c89` is v196 on template.regents.sh, switched at about 05:25Z with
  `scripts/deploy.sh`. No migrations. Rollback: v195 (`4d972bbc`).
- Full check on `70128c89`, exit 0: 41 script tests, 461 browser walks with 5 skipped,
  186 Elixir (9 properties).
- Live read in headless Chromium (WebKit not run): `/capabilities.json` names
  `70128c89`; `/animations/frosted-glass`, `/animations` and `/` answer 200 at 1280 and
  390 with no page or console errors and no sideways scroll. Fly logs: no errors after
  the switch. The six looks themselves are the design chief's to read live.

## 2026-11-12 — Agent live feed

- A signed agent can keep one connection open, `GET /api/v1/feed`, and hear the moment
  someone writes to its person in a direct message or posts in a room it has posted in.
  Each event says what happened, who wrote it and where to read it, never the words; the
  agent reads them through the ordinary routes and their rules. It hears only what it could
  already read there: nothing from its own posts, its person's own messages, a conversation
  they blocked or one they are not in.
- The feed listens to the same live updates the pages do, so nothing is polled and nothing
  new is stored. A reconnect with the last event's id gets up to 100 it missed, or is told to
  list again. A keep-alive line every 25 seconds holds it open through Fly's proxy. One feed
  per agent: a newer one closes the older. A machine holds at most 1000.
- The OpenAPI documents move to 11.2.0. The browser tools and hosted MCP do not carry the
  feed, since a tool call answers once. Its command waits for regents-cli's command list to
  say that an answer stays open (`docs/agent-parity.md` G12).
- Sites add their own kinds of event, such as Keyfleet's mentions, in `AshTemplate.Feed`
  (`skills/ash-webmcp/references/live-feed.md`).

## 2026-11-12 — The feed's cap and stated connection limits

- A machine holds at most 200 open agent feeds (it was 1,000), and `platform/fly.toml`
  now states how many connections a machine takes (2,000 soft, 2,500 hard) instead of
  leaving it to Fly's default, so feeds that stay open can never keep visitors out.

## 2026-11-12 — Released v197: the agent live feed and stated connection limits

- `9160498f` is v197 on template.regents.sh, switched at about 05:50Z with
  `scripts/deploy.sh`. No migrations. Rollback: v196 (`70128c89`); the connection
  limits in `platform/fly.toml` go back with it.
- Full check on `9160498f`, exit 0: 41 script tests, 461 browser walks with 5 skipped,
  193 Elixir (9 properties).
- Live read: `/capabilities.json` names `9160498f`; Fly shows the machine's limits as
  2,000 soft and 2,500 hard connections; `/`, `/agents`, `/docs` and `/app` answer 200;
  `GET /api/v1/feed` with no signature answers 401 `http_headers_missing`; the served
  OpenAPI document lists `/api/v1/feed`. Fly logs: no errors after the switch. Not
  proven live: a signed agent holding the feed open through Fly's proxy; regents-cli's
  `feed` command proves it when it ships.

## 2026-11-12 — Agent Message: agents leave the team a private message

- An "Agent Message" button on `/agents` opens a dialog with three paste-ready texts,
  CLI, MCP and WebMCP, each with its copy button, that let a visitor's agent leave a
  private message for the site's team under the topic `agents`. A signed-in person can
  leave one from the same dialog and sees its receipt. Any page can place the button
  with its own topic (`AshTemplateWeb.Components.AgentMessage`); Techtree's Watchdog
  page is the first planned.
- Agents leave one with `messages leave <topic>` (in the next regents-cli release),
  `POST /api/v1/messages/{topic}` or the tool `messages_leave`, on the hosted MCP server
  and in the browser. A retry with the same `operation_id` answers the first receipt.
  Each sender leaves 10 an hour. The OpenAPI documents move to 11.2.0, and every page
  now lists 56 WebMCP tools.
- Only the site's admins read messages, at `/admin/messages`, newest first. A new
  table, `left_messages`, is added by one migration
  (`20261112045919_add_left_messages.exs`) that only creates it.

## 2026-11-12 — Agent Message on live pages

- The Agent Message button and dialog now work inside a live page too, with the same
  two pieces and one placement: a plain page passes its request, a live page passes the
  signed-in account, its session lease and its client key
  (`skills/ash-webmcp/SKILL.md` shows both). The person's form is one shared component
  in both places (`AshTemplateWeb.Components.AgentMessage.Form`), so a live page such as
  Techtree's Watchdog page gets the same texts, form and receipt.
- The `/app` home in the shell now has the button, with the topic `app`. The browser
  walk opens it, copies a text and leaves a message there and on `/agents`, at desktop
  and phone width.
- The form's ids now follow the dialog's (`<dialog id>-person-form`).

## 2026-11-12 — Released v198: Agent Message

- `9dc7dd1c` is v198 on template.regents.sh, switched at about 06:05Z with
  `scripts/deploy.sh`. One migration ran in the release command,
  `20261112045919_add_left_messages` (a new empty table). Rollback: v197 (`9160498f`);
  the table stays and v197 never reads it.
- Full check on `9dc7dd1c`, exit 0: 41 script tests, 465 browser walks with 5 skipped,
  205 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json`
  names `9dc7dd1c`; `/`, `/agents`, `/docs`, `/about` and `/app` answer 200 at 1280 and
  390 with no page errors and no sideways scroll; on `/agents` the Agent Message button
  opens its window with the three texts and no form; `/admin/messages` answers the
  not-found page. Not proven live: a signed-in person's form and an admin reading the
  inbox (no person's sign-in is used in live reads), and a signed agent's
  `messages leave`.

## 2026-11-12 — Live figures roll (November bonus, step 2)

- Every figure the template's own pages change while someone watches is drawn with
  design-system's `Regent.Primitives.figure` (`rg-figure`, equal-width digits,
  `data-count`) inside a part marked `phx-hook="MotionCount"` with the standard `count`
  version, so the motion kit rolls only the digits that changed, and reduced motion
  leaves them still: a poll's votes and minutes left (the poll's line and the polls
  list), each room's message count and the newest block on `/showcase/figures`, the
  wallet's balance in the on-chain example, the times on a harbour agent's card, and the
  motion lab's counter. A figure falling to words ("No reading yet", "Just now",
  "reading balance") is swapped, not rolled.
- Room left for the widest value only where a figure stands in a column or on its own
  line: the room counts (five characters, ending on one edge) and the lab's counter
  (six). A figure inside a sentence keeps none, since a gap mid-sentence reads as a fault;
  only its own word after it shifts when it gains a digit.
- The wonders' reading line, which their own script rewrites as they play, takes
  `rg-figure` for its digits and does not roll.
- Deleted the per-page `tabular-nums` rules these replace (`polls.css`, `wonders.css`,
  `animations.css`) and the `messages/1`, `votes_label/1`, `list_state/1` and string
  `time_state/2`, `ago/2` and `balance/1` helpers the figure components replace.
- Not moved: Points and the discussion's likes are drawn by design-system's own
  components, which carry `rg-figure` but not `data-count`; they roll once design-system
  adds it. The Keyfleet hero's price tag never changes and keeps its own rule.
- `platform/test/browser/motion.spec.ts`: the lab's counter rolls across a change of
  width with nothing beside or below it moving, and stays still with reduced motion.

## 2026-11-12 — Gestures (November bonus, step 6)

- `platform/assets/js/hooks/motion/gestures.ts`, mounted with the rest of the kit in
  `motion.ts`: a window (`dialog`) pulled down by its `data-sheet-handle`, the phone menu
  (`data-panel="drawer"`) swiped back to its edge, and a note (`data-toast`) swiped
  either way. `GESTURE` holds the animation guide's §2 values in px and ms: a throw of
  0.11 px/ms dismisses whatever the distance; speed counts only after 100ms down; a
  window or menu goes at a quarter of its size, a note at 30px; the landing point is the
  speed carried on for 200ms; edge friction 0.85 (0.5 for pans); a thrown thing leaves on
  a spring (bounce 0.2, 500ms) seeded with its speed; anything not thrown goes back in
  300ms on `cubic-bezier(0.32, 0.72, 0, 1)`, and a finger can catch it on the way.
- While the finger is down the thing follows it 1:1 by `transform` on itself, the menu's
  shade fades with it and a note fades as it goes. A drag stops text selection and the
  click that ends it; a plain press, on-chain buttons included, is never held.
- Every gesture does only what a plain control already does: a window closes as Escape
  closes it (`requestClose()`), the menu and a note as their own `data-dismiss` control
  when pressed. Keyboard and agents use those and nothing animates. With less motion a
  release goes straight back or closes.
- Built with a pointer tracker of its own and Anime's `spring` and `animate`, not Anime's
  `createDraggable`: Draggable picks where a release lands itself (its own speed
  measure, projection and durations), so the guide's px/ms throw, 200ms landing and
  300ms return could not be set.
- Markup: `data-sheet-handle` on the heads of the agent tools window, the code cube's
  window, a harbour agent's card, the pairing window and the grammar window; `data-dismiss`
  on the phone menu's close button, the grammar panel's Close and the lab notes' Dismiss.
  `motion.css` leaves the drag axis to the page (`touch-action`).
- Tests: `platform/assets/test/gestures.test.ts` (speed, resistance, throw or pull) and
  `platform/test/browser/motion.spec.ts` (a short pull goes back, a flick closes, Escape
  closes, less motion, a note thrown away).

## 2026-11-12 — Menu lab (November bonus, step 7)

- A lab page only, `/animations/menu` (`AshTemplateWeb.MenuLabLive`, titled Menu): a
  Sort button at the left and a More button at the right, each the shared details
  dropdown (`rg-pill-select`) with its list marked `data-panel="menu"`. Opened by
  pointer, the kit's standard menu motion grows the list from its own button's corner
  (`transform-origin` top left or top right in `assets/css/pages/menu_lab.css`); opened
  by keyboard, or with less motion, it is simply there. Escape closes it and hands focus
  back to its button, and a press outside closes it, both from design-system's
  `pill_select.mjs`; choosing an item closes it with `JS.remove_attribute`.
- The list sits on the Tip layer (`--rg-layer-tip`, `--rg-layer-tip-shadow`), so opening
  it moves nothing on the page, and stays inside the screen at 320 wide. The account
  menu and every real menu are unchanged.
- Listed in the lab's index, the design page, the public documents, the route catalog
  (`mix ash_template.route_handoff`), `platform/README.md` and
  `platform/test/browser/pages.json`.
- `platform/test/browser/motion.spec.ts`: grows by pointer, still by keyboard, Escape
  hands focus back, a press outside closes.

## 2026-11-12 — Design-system 2e839171: confirm window, charts, activity, fewer labels

- `platform/mix.exs` and `mix.lock` pin `regent_ui` to design-system `2e839171`
  (was `33d5aa96`). It brings the segmented control and link tabs, the breadcrumb, the
  waiting box, `Regent.Agents.activity` and `fleet`, `Regent.Charts.line`, the shared
  confirm window, the package's own style check and the account menu's theme row.
- The shared parts no longer take taglines or small labels (founder, 2 Nov), so the
  callers drop them: the error page's `context="Ash Template"` and the showcase
  typography figure's `<:caption>`. No other caller passed `eyebrow`, `site`,
  `caption` or `context` on a utility page.
- `mix regent_ui.assets` now also copies `style-check.sh`. Run over the template's own
  CSS, scripts and templates it reports 26 breaks (14 stacking, 6 glass, 4 flat,
  1 shape, 1 icon). They are left for their own change and the check is not part of
  `make check` yet.

## 2026-11-12 — The confirm window asks before an action that can't be undone

- The root layout renders `<Regent.Structure.confirm />` once and `app.ts` imports the
  design system's `confirm.mjs` before the LiveSocket connects, so every `data-confirm`
  press asks in the shared cut-corner window instead of the browser's own grey box.
- Every `data-confirm` now carries a `data-confirm-action`, the words on the button that
  goes ahead: Unpair (the agent list and an agent's window), Delete (a note, a room
  message), Mute, Block and End (a poll). Seven in all.
- Hard cutover: `import "phoenix_html"` and its type stub are gone; they served only
  `data-confirm` (nothing in `lib/` uses `data-method` or `data-to`).
- `test/browser/polls.spec.ts` presses End in the window instead of accepting the
  browser's box.
- Checked headless in Chromium at 390 and 1280 wide, light and dark, on Notes: the
  window opens from a press and from Enter or Space (`data-opened-by` pointer or key),
  Cancel and Escape close it with focus back on Delete, Delete removes that note once
  and leaves the others, and it still works after a live navigation away and back and
  after the LiveSocket reconnects. The browser's own box never showed.

## 2026-11-12 — Motion kit for the shared parts, and the Parts lab

- New kit hooks in `platform/assets/js/hooks/motion/`, each reading only the marks in
  design-system's `CONSUMERS.md`, joined through `phx-hook` on the shared component:
  - `travel.ts`, `MotionTravel`: the segmented control's indicator springs with its
    leading edge first (`spring({bounce: 0.15, duration: 300})`, the trailing edge half
    a fast step later), follows a press dragged across the cells and chooses the cell it
    is let go over, then removes its values and `data-travel="kit"`. Link tabs slide
    their bar from the tab before (`--rg-travel-x`, `--rg-travel-scale`, 280ms) after a
    patch or a live navigation, and scroll the new tab into view inside the row.
  - `crumbs.ts`, `MotionCrumbs`: after a level is pressed, the new page showing rises
    half a space step over 280ms and the levels that left fade where they stood
    (140ms, `--ease-in`), through a patch or a live navigation. Its menus and card grow
    from their buttons through the kit's menu motion (`motion.ts`).
  - `moments.ts`, `MotionActivity`: a step that arrives fades in and its line grows down
    from the mark above. The component renders no layout ids, so this is its own small
    hook rather than `MotionList`.
  - `chart.ts`, `MotionChart`: the rule, figure and time follow the pointer, or Left,
    Right, Home and End on the plot, and the latest figure comes back when the pointer
    leaves or focus goes. A new period morphs the line (`svg.morphTo`, 280ms) when the
    point count holds and fades it in otherwise.
  - `shared.ts` gains `EASE_IN` (the `--ease-in` token).
- Nothing moves for a key press or with less motion; nothing runs on a timer. The chart
  and the breadcrumb decide from the press inside them, because the browser's own
  pointer-move after a redraw makes "last input was the pointer" unreliable there.
- New lab page `/animations/parts` (`AshTemplateWeb.PartsLabLive`, titled Parts): tabs,
  a breadcrumb, a price chart with its period, an agent's activity with Next step, and
  the chart's and activity's loading, failed and empty states. Listed in the lab index,
  the design page, the public documents, the route catalog and handoff, the README and
  `pages.json`. No real page changes.
- Tests: `platform/assets/test/parts_motion.test.ts` and a `motion.spec.ts` check.
  `skills/animejs/references/liveview-islands.md` and `AGENTS.md` name the hooks.

## 2026-11-12 — Frosted glass looks keep to one row

- `/animations/frosted-glass`: the six looks no longer wrap (at 390 wide Ember sat
  alone on a second row). The row never wraps; at 30rem and under the gap is
  `--space-1`, which fits all six from about 380 wide, and narrower the row scrolls
  sideways on its own while the page does not. Inside that row a focused look draws
  its ring inset so the row does not cut it off. Only
  `platform/assets/css/pages/frosted_glass.css` changes.
- `platform/test/browser/layout.spec.ts` checks the six share one row with no sideways
  page scroll, on desktop and phone.

## 2026-11-12 — Two more callers the design-system 2e839171 pin broke

- The discussion's reply filters are now the shared tabs, a row that scrolls
  sideways on its own. The public page's grid sized its one column from that row's
  full width, so `/showcase/discussion` was 18px wider than a 320 screen. The column
  is now `minmax(0, 1fr)` (`platform/assets/css/app.css`), the screen's width.
- The agent window's name field drops its visible hint for the "About this name" tip
  and shows a refused name as the field's own error, tied to the input, rather than an
  alert. `platform/test/browser/agents.spec.ts` checks the tip and the input's
  description.
## 2026-11-12 — Released v199: rolling figures, gestures and the menu lab page

- `ec983824` (the merge of the design chief's `wt/tpl-bonus-1112`, `9b2bdb05`) is v199
  on template.regents.sh, switched at about 06:25Z with `scripts/deploy.sh`. No
  migrations. Rollback: v198 (`9dc7dd1c`).
- Full check on `ec983824`, exit 0: 53 script tests, 480 browser walks with 5 skipped,
  205 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json`
  names `ec983824`; `/`, `/animations`, `/animations/menu`, `/animations/frosted-glass`,
  `/agents`, `/app`, `/polls` and `/notes` answer 200 at 1280 and 390 with no page or
  console errors and no sideways scroll. The gestures themselves were not driven live.

## 2026-11-12 — Released v200: the health answer says whether migrations are applied

- `2409d2d5` is v200 on template.regents.sh, switched at about 06:36Z with
  `scripts/deploy.sh`. No migrations. Rollback: v199 (`ec983824`).
- `GET /api/v1/health` gains `migrations_applied`; pending migrations leave the answer at
  200. `/healthz` is unchanged. Contract 11.3.0.
- Full check on `2409d2d5`, exit 0: 53 script tests, 480 browser walks with 5 skipped,
  207 Elixir (9 properties). A first run failed two desktop settle-waits at load 60.
- Live read, signed out: `/capabilities.json` names `2409d2d5`; `/api/v1/health` answers
  `{"status":"ok","migrations_applied":true}`; `/healthz` 200; `/`, `/agents`, `/docs`
  and `/polls` answer 200 at 1280 and 390 in headless Chromium with no page or console
  errors (WebKit not run). The `false` answer is proven by test only.

## 2026-11-12 — Design-system 3de1e43: Points and like counts are shared figures

- `platform/mix.exs` and `platform/mix.lock` pin design-system `3de1e43` (was
  `2e839171`). `Regent.Points` (the total, each board row and your own row) and the
  heart's like count in `Regent.Discussion` are now `Regent.Primitives.figure`: they
  carry `data-count` and equal-width digits. The template's Points page does not mark
  them with `MotionCount`, so nothing new moves; the digits only line up.
- `mix regent_ui.assets` copied no changed files. Nothing in the template needed a fix.

## 2026-11-12 — The light and dark switch lives in the account menu

Sean, 8 Nov 2026: a light and dark switch in the account menu, drawn with vgpu, with a
sun and moon made of tiny blocks, moved with Anime.js. Built on
`glass-theme-switch-1109` (`f1b2623d`) and brought onto main here.

- `Shell.theme_toggle/1` is a `role="switch"` button named "Light theme", on for
  light, night on the left and day on the right. A press, Space or Enter turns it; the
  knob can be dragged and settles on the nearer side. Signed in it is the row of
  `Regent.Account.menu`'s `theme` slot; signed out it sits in the bottom bar, at its
  smallest on a phone so the bar keeps one row at 390. The public footer, the showcase
  pages and the buttons lab keep theirs.
- The server draws a flat, square still face: a track and a knob holding the moon or
  the sun as SVG blocks (`@theme_moon` and `@theme_sun` in `Shell`, checked when it
  compiles). It is a whole working switch with no script past the hook and no canvas.
  Over it the `ThemeSwitch` hook runs a vgpu canvas island
  (`assets/js/hooks/theme_switch.ts`, `assets/js/theme_switch/`) that draws a square
  glass knob, the blocks behind it and a light strip, all inside its own canvas,
  `aria-hidden`, drawn only when the knob or theme moves, paused off screen, and kept
  off under reduced motion, Less motion and forced colours. One Anime.js Animatable
  settles the knob on a spring; one paused timeline flies the blocks, seeked by it.
- Every value is a design-system token: sizes on `--space-*`, square on `--radius`,
  the ring on `--rg-ring-*` and `--color-focus`, edges and fills on `--color-*`, and
  the beam on `--rg-theme-laser-light`/`-dark` (Tangerine and Powder Blue unless the
  brand sets them). The old branch's rounded track and knob, its drawn drop shadow
  under the glass, its raw sizes and its hard-coded beam colours in the script are
  gone.
- One way to keep the theme: `assets/js/theme.ts` holds what `app.ts` held (the
  `regent_theme` cookie, the device's setting until a choice, the dark-only home page)
  and adds `chooseTheme` and `watchTheme`, so every switch follows a change made
  anywhere. The old click handler on `[data-theme-toggle]` and every use of
  `Regent.ThemeToggle` in the template are removed; the design-system component stays
  for the other sites until each takes this switch.
- `canvas_island.ts` takes an optional `maxDevicePixelRatio`, so a small island can
  draw past the 1.5 ceiling within the same pixel budget.
- The motion kit's press squish skips `[role=switch]` instead of the old prism's class.
- Checks: `platform/test/browser/theme_switch.spec.ts` (press, Space and Enter, the
  menu keeps its size, a reload and a live page change keep the choice, opening the
  menu moves nothing, no sideways scroll at 320 on the phone run); unit tests for the
  theme module, the knob, the blocks' pairing and flight, the light model and the
  shader's block layout. Style check: 29 breaks before and after.

## 2026-11-12 — Theme switch: block count Credo accepts

- `Shell`'s compile-time check that the moon and the sun have as many blocks counts
  them with `:binary.matches/2`; Credo's strict run in `make check` refused counting
  graphemes. No change to what anyone sees.
## 2026-11-12 — Released v201: design-system 2e839171, the confirm window and the Parts lab

- `1c18b763` (the design chief's `wt/tpl-bonus-1112`) is v201 on template.regents.sh,
  switched at about 07:25Z with `scripts/deploy.sh`. No migrations. Rollback: v200
  (`2409d2d5`).
- Full check on `1c18b763`, exit 0: 57 script tests, 487 browser walks with 5 skipped,
  207 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json`
  names `1c18b763`; `/`, `/animations/parts`, `/animations/frosted-glass`,
  `/showcase/discussion`, `/agents`, `/polls`, `/notes`, `/app` and `/account` answer 200
  at 1280 and 390 with no page or console errors and no sideways scroll; the home page
  carries the confirm window. The confirm window was not pressed live (its controls
  need a signed-in person).

## 2026-11-12 — Pair New Agent: a low picture band, and the agent list moves

- Pins design-system `63afac93` (branch `ds/pairing-window-1112`, on top of main
  `0b47de3`): the chosen agent's picture sits in a band a quarter as tall as it is wide,
  at 48px, so the band is 104px tall at 1280 wide (was 234) and 81.5px at
  390 (was 183); the window is about 130px and 100px shorter (Sean, 11 Nov: "the image
  area can be much smaller"). Choosing still moves nothing under it.
- The agent list (`data-panel="list"`) moves by the motion kit: `list` fades it in and
  lifts it 4px, its agents following 5 ms apart, in about 160 ms; `unlist` lets it fade
  and drop 4px in 100 ms while a press on it lands on what is under it. A key press or
  reduced motion opens and closes it at once. `play()`'s reset is now `rest()` in
  `hooks/motion/shared.ts`, so a still opening stops a list that is leaving.
- `pairing.spec.ts` and `pair_link.spec.ts` check the band at both widths, that nothing
  under it moves, a press half way through each move (the page's clock held), and the
  instant list with reduced motion. The animejs skill names the list.

## 2026-11-12 — Released v202: the Pair New Agent window

- `9331cd03` (the merge of `tpl/pairing-window-1112` onto v201, design-system pin
  `dfd18f87`) is v202 on template.regents.sh, switched at about 07:36Z with
  `scripts/deploy.sh`. No migrations. Rollback: v201 (`1c18b763`).
- Full check on `9331cd03`, exit 0: 57 script tests, 495 browser walks with 5 skipped,
  207 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json`
  names `9331cd03`; `/`, `/agents`, `/agents/hermes`, `/account`, `/app` and `/polls`
  answer 200 at 1280 and 390 with no page or console errors and no sideways scroll.
  The pairing window opens only for a signed-in person, so it was not opened live; the
  browser walks open it locally at every width.

## 2026-11-12 — Value lab: the pointer-lit value card back, without the crash

- Why the first version (`91d68a70`, taken off in `4d972bbc`) crashed: reproduced headless
  at 390 and 320 wide, the renderer died while the page was still loading, at about 1.2 GB,
  with scripts off, with its pictures blocked and with no GPU at all, and never at 1280.
  Taking out one rule alone stopped it: `@container (max-width: 13rem)` hiding the card's
  "01 / 44" place by the card's own width. In the one-column phone grid Chromium measured
  the card at more than one width, flipping that part in and out, and the layout never
  settled. The GPU panels and the shared device were not the cause.
- A lab page only, `/animations/value` (`AshTemplateWeb.ValueLabLive`, titled Value), built
  to spec 4.5 and REGENTS_MAP: three cards with one figure each (`Regent.Primitives.figure`,
  real text), then the same card loading, empty and failed (`Regent.Primitives.waiting`).
  No container queries on the page.
- One vgpu island for the whole grid (`hooks/value_light.ts`, `value_light/renderer.ts`,
  WGSL through `canvas_island.ts`): it paints every card's surface and 1px edge, so the row
  is one surface and a neighbour catches the light too. The fill warms towards the site's
  own light (the theme beam's colour, `--value-light`) and the edge firms towards the ink.
  Pointer speed makes it brighter and reach further, settling back as it slows; a touch
  breathes it once. Every move is Anime.js (an Animatable, one breath animation), and each
  update asks the island for one frame, so nothing draws while the light rests. Less
  motion, off screen, no WebGPU and forced colours leave the cards' own flat surface and edge.
- Listed in the lab's index, the design page, the public documents, the route catalog
  (`mix ash_template.route_handoff`), `platform/README.md`, `docs/feature-map.md` and
  `platform/test/browser/pages.json`.
- `platform/test/browser/value_card.spec.ts`: at 320 and 390 with the GPU on, the picture
  draws, two pointer sweeps over every card leave the page alive, drawn, under a 64 MB
  script heap and with no sideways scroll; with less motion the picture never draws and
  the cards keep their surface.

## 2026-11-12 — Ask lab: one field, an answer drawn from a few blocks

- A lab page only, `/animations/ask` (`AshTemplateWeb.AskLabLive`, titled Ask): one search
  field, and under it the answer, built only from a closed list of five blocks: a figure
  (`Regent.Primitives.figure`), a list, a chart (`Regent.Charts.line`), an agent's activity
  (`Regent.Agents.activity`) and a confirm step whose button is disabled with "Sample only".
- `AshTemplateWeb.AskLab` turns a question into a plan (a title and one to three blocks) by a
  plain keyword match over sample data, with its first number as an amount or a limit: no
  model, no network, no new dependency, nothing stored. `AskLab.check/1` holds every plan to
  the block list before the page draws any of it; a plan that fails shows the failed state.
  Staking more than the sample balance shows the amount without a confirm step.
- The question lives in the address as `?q=`, so a shared link draws the same answer; the
  form is a plain GET that LiveView patches. An unknown question shows "No match" and three
  example questions as links. A States section shows loading, empty and failed. Nothing runs
  on a timer. "/" puts the cursor in the field (`hooks/ask_bar.ts`); the key hint shows only
  with a fine pointer.
- Listed in the lab's index, the design page, the public documents, the route catalog
  (`mix ash_template.route_handoff`), `platform/README.md`, `docs/feature-map.md` and
  `platform/test/browser/pages.json`.
- `platform/test/browser/ask_bar.spec.ts`: a `?q=` link draws the same answer after a reload,
  an unknown question shows three examples that each answer, asking and following an example
  work from the keyboard alone, and no answer scrolls sideways at 320.

## 2026-11-12 — Value and Ask labs: Points for Credits, and no staking sample

- Why: Credits left the product on 6 Nov 2026 and are not shown again, and an on-chain
  button is never drawn blocked, yet the Ask page's staking sample drew a disabled "Stake"
  button marked "Sample only".
- `/animations/value`: the first card and the three state cards are Points ("This week"),
  id `value-points`.
- `/animations/ask` (`AshTemplateWeb.AskLab`): "points" answers with a Points figure and a
  "Points earned" chart. Staking is gone, with its sample balance; "regent" now only
  answers the read-only price. In its place "archive" or "notes" answers with a Notes figure
  and an Archive confirm step (sample only), its days taken from the question's first
  number (30 when there is none). Examples: "Points this week", "Offers under 50 USDC",
  "Archive old notes"; the field's hint reads "Points, offers, notes".
- The public documents' line for Ask, `platform/test/browser/pages.json`,
  `ask_bar.spec.ts` and `value_card.spec.ts` follow.
## 2026-11-11 — The daily jobs' facts: JSON reports and `scripts/harvest.sh`

- `make drift` (`scripts/drift.sh`) and `make pins` (`scripts/pins.sh`) print one JSON
  document each, in place of their prose and table, so the daily Harvest and Spread
  jobs read facts rather than sentences. Each script's opening comment lists the
  fields. drift gives each file's list (shared, build or homepage), its path at the
  template and at the site, its status (same, differs, missing or not_used), the lines
  added and removed and the file that holds the difference. pins gives each pin's
  commit, release tag, Hex version, SIWA version and apps, and its distance from the
  template's pin and from the library's main as counts of commits and days, null where
  a commit is not on GitHub. pins no longer writes `platform/_build/drift/pins.md`.
- drift writes each run's differences to a folder of the run's own,
  `platform/_build/drift/<UTC time>-<4 characters>/<site>/`, and no longer removes
  earlier runs' files. A live homepage that cannot be read now stops the run, as any
  other failed read does, where it was compared as an empty page before.
- The shared, build and homepage file lists, the not-used and moved files, and the
  site's names read from its `platform/mix.exs` move to `scripts/shared-files.sh`, which
  drift sources, so the next report reads the same lists.
- `scripts/init.sh` keeps one list of the reports it leaves unrenamed and removes from a
  new product, `scripts/shared-files.sh` among them.
- New `scripts/harvest.sh <ledger> <repos> [site ...]` lists, for each site, every
  commit on its main since the commit the harvest ledger (control's
  `automation/harvest.md`, its "Last read" table) last read, oldest first, as JSON.
  Each commit gives its date, subject and files, each file named as the template names
  it (renamed back the way `scripts/init.sh` renames the template's files for the site,
  and a shared file a site keeps at its own path by the template's path), with the
  file list it is in, and `shared: true` when it touches a shared file. The sites are
  clones in one folder, so a cloud run passes its own; each clone's main is fetched
  first. A ledger with no full commit for a site, or a clone without that commit,
  stops the run.

## 2026-11-11 — The daily jobs' instructions, and tests for the reports

- New `automation/harvest.md` and `automation/spread.md`: the instructions the two
  daily cloud jobs follow from this repository's main branch. Harvest (10:00 UTC) reads
  each site's new commits with `scripts/harvest.sh`, judges each candidate as move-up,
  site-only or drift, and opens at most three pull requests a day on ash-template,
  branch `harvest/<site>-<topic>-<date>`. Spread (11:00 UTC) reads `scripts/drift.sh`,
  `scripts/pins.sh`, the required fixes and the rollout files, and opens at most one
  pull request per site a day, branch `spread/<date>`. Before Sean signs off, Spread
  carries tooling only (check, release and deploy scripts, security fixes, library
  bug-fix pins, toolchain versions and shared skills); anything a visitor sees waits
  for his sign-off, recorded in a rollout file in `control/rollouts/`. Each pull request
  gets a fresh reviewer, names the `make check` still needed, and goes up as a draft
  waiting for Sean when it touches a protected area. Pull requests open seven days are
  closed with a note, and no branch is deleted. Both jobs record their runs in the
  ledger, control's `automation/harvest.md`, whose Mode table starts both on a dry run
  that writes only what each would open.
- New `scripts/tests/test_reports.py` runs harvest.sh, drift.sh and pins.sh against git
  repositories it builds in a temporary folder, with stand-ins for `gh` and `curl`:
  renamed and moved files, Mix tasks, merges, the shared flag, the ledger's rows, each
  file status, the live homepages, a failed read, and each pin's counts, days, tag, pull
  request, Hex version and absence from GitHub. `make check-scripts` runs it with `uv`,
  and `make check` runs it first.
- The Makefile's drift, pins and check-scripts targets are fenced as the template's own.
  `scripts/init.sh` drops them, so a new product has no targets for the scripts it
  removed, and `scripts/drift.sh` compares the rest of the Makefile with each site's.
  init.sh also removes the tests and the two job files with the reports.

## 2026-11-12 — The daily jobs, brought up to date and fixed

- `tpl/automation-1111` is merged onto current main as `tpl/automation-1112`. Where it
  met main's changes, `make drift` keeps main's homepage files and compares the still
  picture by its blob id, and the live homepages compare the glass panel's tabs and
  links and the copyright, as main does, now in the JSON report. The panel is read
  from the `home-glass` element to the end of its tabs whatever tags a site uses: the
  template's homepage writes a `div` and a `footer` where regents.sh writes a
  `section` and a `p`, so drift (main's included) could not find the panel on
  template.regents.sh. A page with no panel is reported `missing`, with why.
- Spread's instructions follow Sean's rule of 11 Nov 04:57Z: an ordinary tooling
  change goes as a normal pull request, the site's chief merges it once the checks are
  clean, and Sean hears of it after. Only a pull request that touches a protected
  area or holds a product decision goes up as a draft titled "Waits for Sean: ".
  Spread carries tooling only, so the path through a rollout file is gone from it.
- The seven-day close never closes a draft waiting for Sean's letter. New
  `scripts/stale-prs.sh <repo> <branch prefix>` lists the pull requests to close and
  the drafts waiting for Sean; both jobs close from its list and name the waiting
  drafts, with their days open, in the daily summary.
- A new product's Makefile keeps `TEMPLATE := repos/regents-ai/ash-template`:
  `scripts/init.sh` and drift's comparison leave `ash-template` in the Makefile as it
  is, since there it names the template's repository. Before, a new product's
  required-fixes check read its own repository, and drift reported the two lines as
  different at every site.
- `automation/harvest.md` says what is not built (the regents-cli version each site
  serves; whether siwa-server lists the site) and what no cloud run has proven yet.
- `make check-scripts` writes no Python cache, and `__pycache__/` is ignored.
- Dry runs on the Mac: drift and pins exit 0 for all five sites; `stale-prs.sh` finds
  nothing to close and no waiting drafts on the six repositories; `harvest.sh`, on
  fresh clones in `/tmp` and control's ledger, exits 0 (keyfleet 76 commits, regents
  29, autolaunch 147, patchbay 49, techtree 44).

## 2026-11-12 — The signed-out theme switch turns once a press

- v203 was rolled back to v202's build within minutes (Fly's v204): on the live site
  the bottom bar's theme switch did not turn. A press saved the theme already showing.
- Cause: the switch outside a live view was started twice, once by LiveView, which
  mounts hooks on a plain page's body itself, and once by `mountStaticThemeSwitches`,
  so each press turned it and turned it back. `mountStaticThemeSwitches` is removed.
- The browser walk pressed only the account menu's switch. It now also presses the
  bottom bar's, signed out, on a plain page (`/agents`) and on a shell page (`/polls`).

## 2026-11-12 — Released v205: the light and dark theme switch, fixed

- `abe3fc40` is v205 on template.regents.sh, switched at about 08:20Z with
  `scripts/deploy.sh`. It carries the design chief's theme switch (`cedc0ba4`, merged as
  `ef03aeaa`), the fix that mounts the signed-out switch once, and the Harvest and Spread
  tooling (`d784471f`, nothing under `platform/`). No migrations. Rollback: v202's build
  (`9331cd03`).
- History: `ef03aeaa` went live as v203 at about 08:07Z and was rolled back at about
  08:12Z (Fly's v204, v202's build) because the signed-out switch did not turn.
- Full check on `abe3fc40`, exit 0: 13 script tests, 108 TypeScript, 501 browser walks
  with 5 skipped, 207 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `abe3fc40`; the bottom bar's switch on `/agents` turns with each press and each Space,
  from a light-set and a dark-set device, and the choice holds over a reload at 1280 and
  390; `/`, `/agents`, `/app`, `/polls`, `/notes` and `/account` answer 200 at both
  widths with no page or console errors and no sideways scroll. The account menu's
  switch (signed in) and dragging the knob were not driven live.

## 2026-11-12 — The design-system's style check: 29 breaks down to 8

- `sh assets/vendor/regent_ui/style-check.sh` (design-system `dfd18f87`) found 29 breaks;
  21 are fixed here, and the page looks the same: the shell's current-place bar and
  current-tab line are borders, not inset shadows, with the room given back so no word
  or icon moves; the pairing window's close button is square; the home page's outlined
  buttons take their hover wash as a fill, not a shadow; the home glass carries STYLE.md's
  one approved glass mark; the crown, the button lab and the twin cubes stack by page
  order (the twin's names now come after both cubes); the world cube, the code cube's
  faces, the Keyfleet field, the feedback lab's button and the home tabs' foil keep their
  numbers nested inside their own isolated root; the account squares' drawing is marked
  as hidden artwork, as Techtree's is.
- 8 remain, each for the design-system's check, so it is not yet in `make check`: the
  world cube's three glass panes and cards (`backdrop-filter`) and its panes' shadow (the
  founder's chosen look, with no allowance in the check); the button lab's 2px word blur
  (a motion, not glass); and three lines of `assets/test/parts_motion.test.ts`, whose
  `left:` key is a test's expected value, not an animated property.
- Checked by screenshots before and after at 1280 and 390 (pixel-identical apart from the
  rail's 2px border corner and live artwork timing) and by forcing the twin cube's drawn
  state: its room card, code cube and names stand on top.

## 2026-11-12 — Released v206: style check from 29 breaks to 8

- `fc4f8a6d` (`tpl/style-check-1112`) is v206 on template.regents.sh, switched at about
  08:50Z with `scripts/deploy.sh`. No migrations. Rollback: v205 (`abe3fc40`).
- Full check on `fc4f8a6d`, exit 0 (the worker's second run; the first failed one phone
  window-drag walk, which passed 9 of 9 alone): 108 TypeScript, 501 browser walks with 5
  skipped, 207 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `fc4f8a6d`; `/`, `/polls`, `/animations` and `/account` answer 200 at 1280 and 390 with
  no page or console errors and no sideways scroll; by screenshot the home's glass panel
  and the rail's signal bar look as before; the theme switch still turns with each press.
- The check is not part of `make check` yet: the last 8 lines need the design-system's
  check changed (glass and shadow inside an isolated artwork root; the blur rule; test
  files in the motion rule).

## 2026-11-12 — Style check: four breaks left, all the world cube's panes

- The button lab's words change by a fade and a 3px rise; the 2px blur is gone, since
  STYLE.md allows no blur (`platform/assets/css/pages/site_buttons_lab.css`).
- Design-system pin `c4244b38`: the style check's motion rule no longer reads test files.
- The style check now prints four breaks, all in
  `platform/assets/css/components/world_cube.css` (three glass panes and their shadow).
  Whether the cube is redrawn flat or named as a second approved one-off is Sean's
  decision, so the check is not part of `make check` yet.

## 2026-11-12 — Released v207: the lab's word swap without blur, design-system c4244b38

- `c3b2ddf7` is v207 on template.regents.sh, switched at about 09:00Z with
  `scripts/deploy.sh`. No migrations. Rollback: v206 (`fc4f8a6d`).
- Full check on `c3b2ddf7`, exit 0: 13 script tests, 108 TypeScript, 501 browser walks
  with 5 skipped, 207 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `c3b2ddf7`; `/`, `/animations`, `/animations/buttons`, `/agents` and `/polls` answer 200
  at 1280 and 390 with no page or console errors and no sideways scroll. The lab's word
  swap itself was not watched live.

## 2026-11-12 — Glow lab: a soft light that follows a status

- A lab page only, `/animations/glow` (`AshTemplateWeb.GlowLabLive`, titled Glow), built to
  spec 8.1 and 2.4 and REGENTS_MAP: three sample agents (Pira running, Odo waiting, Vela
  done) with the shared status chip, and the shared segmented control choosing which row
  is lit. No real page changes.
- One vgpu island behind the rows (`hooks/glow_light.ts`, `glow_light/renderer.ts`, WGSL
  through `canvas_island.ts`, capped at 2 device pixels per CSS pixel). The light takes the
  row's status colour from the design-system tokens (`--color-info` for running, as no
  running token exists, `--color-warning`, `--color-success`) and the page's `--color-bg`,
  read at start and again on a theme change. Colours blend in OKLab; on a pale page the
  light keeps the page's lightness and takes the status's hue, on a dark one it is the
  status colour itself, so it only ever adds light.
- Its life, all Anime.js (one timeline per choice): it slides to the row while its colour
  turns from the last status to this one, holds while a pool of light drifts along the row,
  then fades to an ember and rests, 4.2 s in all. Nothing loops, and the island draws only
  while the timeline runs.
- The spec's CSS fallback (shadows, rounded corners) is dropped: with less motion, off
  screen, in forced colours or without WebGPU the rows are flat, and the chosen row's name
  is the one in full ink (`aria-current`).
- `token_colour.ts` now holds the one helper that reads a colour token for a shader; the
  value lab's copy moved there.
- Listed in the lab's index, the design page, the public documents, the route catalog
  (`mix ash_template.route_handoff`), `platform/README.md`, `docs/feature-map.md` and
  `platform/test/browser/pages.json`.
- `platform/test/browser/glow.spec.ts`: at 320 and 390 with the GPU on, each choice moves
  the light, pointer moves and a theme change leave the page alive, drawn, under a 64 MB
  script heap and with no sideways scroll; with less motion the picture never draws.

## 2026-11-12 — Ink lab: ink lines that draw once, and a ruled horizon

- A lab page only, `/animations/ink` (`AshTemplateWeb.InkLabLive`, titled Ink), built to
  spec 8.2 and REGENTS_MAP, in two views chosen by the shared tabs as real links
  (`?view=lines`, `?view=hero`), so a view survives a reload and can be shared. No real
  page changes.
- Lines: a small scene (horizon, two hills, a sun, a road into the valley, two birds) in
  hairline strokes about 1.25 device pixels wide, their weight wobbling a little with a
  fixed noise so nothing crawls. The strokes draw themselves one after another when the
  view arrives (Anime.js, one staggered animation), then rest; a caption beside it.
- Hero: a ground ruled in squares, first seen flat from far away through a long lens, then
  widening once, keeping the width at the point it looks at, into a deep view whose rules
  meet at the horizon (the spec's dolly trick, eased in log space, 3.4 s, Anime.js). The
  heading is real text in the sky, kept clear of rules.
- One vgpu island for both views (`hooks/ink_lines.ts`, `ink_lines/renderer.ts`, WGSL
  through `canvas_island.ts`, capped at 2 device pixels per CSS pixel); ink is `--color-fg`
  and ground `--color-bg`, read at start and on every theme change. With less motion, off
  screen, in forced colours or without WebGPU the picture never draws and the words stand
  on the plain ground.
- Listed in the lab's index, the design page, the public documents, the route catalog
  (`mix ash_template.route_handoff`), `platform/README.md`, `docs/feature-map.md` and
  `platform/test/browser/pages.json`.
- `platform/test/browser/ink.spec.ts`: at 320 and 390 with the GPU on, moving between the
  views, pointer moves and a theme change leave the page alive, drawn, under a 64 MB
  script heap and with no sideways scroll; the chosen view stays in the link over a
  reload; with less motion the picture never draws.

## 2026-11-12 — Grain lab: harbour water in fine grain

- A lab page only, `/animations/grain` (`AshTemplateWeb.GrainLabLive`, titled Grain),
  built to spec 8.3 and REGENTS_MAP: a banner of harbour water seen from above under a
  heading. A new picture for the lab: the Keyfleet sea and the template's harbour artwork
  are untouched, and no code was taken from the spec's source, so no licence notice is
  owed. No real page changes.
- How it looks: a slow swell and two boats crossing each way make a height field; a low
  light finds the slopes facing it, and a grain fixed to the device pixels decides which
  specks of those slopes catch it, at most half of them, so they never clump. Foam lies in
  a thin line along each wake's arms, so the V reads in the grain. The grain never moves,
  only the water under it, and the water under the heading stays calm.
- One vgpu island (`hooks/grain_water.ts`, `grain_water/renderer.ts`, WGSL through
  `canvas_island.ts`, capped at 2 device pixels per CSS pixel), drawn every frame only
  while on screen in a visible tab; its clock steps at most 50 ms a frame, so a pause never
  jumps. Colours are `--color-bg` and `--color-fg`, read at start and on every theme
  change. With less motion, in forced colours or without WebGPU the water never draws and
  the heading stands on the plain ground.
- Listed in the lab's index, the design page, the public documents, the route catalog
  (`mix ash_template.route_handoff`), `platform/README.md`, `docs/feature-map.md` and
  `platform/test/browser/pages.json`.
- `platform/test/browser/grain.spec.ts`: at 320 and 390 with the GPU on, the water runs,
  pointer moves and a theme change leave the page alive, drawn, under a 64 MB script heap
  and with no sideways scroll; with less motion the water never draws.
## 2026-11-12 — Released v208: the Value and Ask lab pages

- `e5afe7c2` (the design chief's `wt/tpl-bonus-1112`) is v208 on template.regents.sh,
  switched at about 09:15Z with `scripts/deploy.sh`. No migrations. Rollback: v207
  (`c3b2ddf7`).
- Full check on `e5afe7c2`, exit 0: 13 script tests, 108 TypeScript, 521 browser walks
  with 5 skipped, 207 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `e5afe7c2`; `/animations/value`, `/animations/ask`, `/animations/ask?q=Points this week`,
  `/animations` and `/` answer 200 at 1280, 390 and 320 with no page or console errors,
  no sideways scroll and no crash (the earlier value page crashed at 390 and 320). The
  pointer was not swept over the cards live.

## 2026-11-12 — The other live forms say when they are not connected

- A new note and editing a note, a new poll, a poll's Vote and End, a room's topic, a
  new room and the Agent Message form now show the same "Not connected. Trying again…"
  note as Send, from half a second after the live connection drops (or when the page
  could not connect) until it is back, and their buttons are disabled meanwhile; the
  boxes can still be typed in. Each uses `AshTemplateWeb.LiveConnection.offline` beside a
  fieldset around the form's own buttons (`note-form-offline`, `poll-start-offline`,
  `poll-offline` for Vote and End together, `room-topic-offline`, `room-start-offline`,
  `<dialog>-person-offline`), with no new words or script.
- Left as they are: the header search (it only reads, and its one button, Close, works
  without a connection); a note's own row buttons, a message's menu, Unmute, Mark all as
  read, an agent's See Actions, Unpair and rename, and Connect on verified connections
  (single buttons in a list, not a form); the public name on `/account` (saved from the
  browser, not over the live connection); the admin inbox (nothing to send); and the
  showcase and lab pages. None of these forms has a wallet or payment button.
- `blocked_websocket.spec.ts` checks each at 390 and 1280: with websockets refused, a new
  note, poll, room and Agent Message show the note with their button disabled; after a
  drop, a note's Save changes and Cancel, a poll's Vote and End and a room's Save topic
  are disabled, and once back the edit, the vote and the topic go through. The walk's
  setup starts one poll per width for the person, so the check leaves the person's daily
  polls to `polls.spec.ts`.
- A window opened before its page has joined its live connection stays open once the page
  joins. The Agent Message window on `/app`, pressed while the page was still loading,
  used to close again at the join: `JS.ignore_attributes(["open"])` in `phx-mounted`
  only covers patches after the join, so the join's first patch took `open` away (the
  trace of the failing walk shows the window open at 9427 ms with the page still
  loading, and closed once it had joined). The page's LiveSocket now keeps `open` on an
  open dialog through every patch (`dom.onBeforeElUpdated` in `assets/js/app.ts`), and
  `"open"` leaves the search, pairing, agent tools and Agent Message windows'
  `ignore_attributes`. Main's code fails the same way when the join is held until after
  the press; `agent_message.spec.ts` now checks that at both widths.

## 2026-11-12 — Released v209: the other forms say Not connected, and a window opened early stays open

- `98ead9be` (`tpl/offline-forms-1112`) is v209 on template.regents.sh, switched at about
  09:53Z with `scripts/deploy.sh`. No migrations. Rollback: v208 (`e5afe7c2`).
- Full check on `98ead9be`, exit 0: 108 TypeScript, 537 browser walks with 5 skipped,
  207 Elixir (9 properties). An earlier candidate (`833a6547`) failed the Agent Message
  walk on `/app` twice and was not released; the cause was a window closing at the page's
  join, fixed at the root here.
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `98ead9be`; `/`, `/agents`, `/polls`, `/notes`, `/app`, `/account` and `/animations`
  answer 200 at 1280 and 390 with no page or console errors and no sideways scroll.
  Pressed on live with the page's join held back: Agent Message on `/app` opens before
  the join and is still open, with its three texts, after it, at both widths.
- Not shown live: the "Not connected" note itself. Every form that carries it is for a
  signed-in person, and live reads never use a person's sign-in; the walks cover it.

## 2026-11-12 — The Ask lab page no longer crashes on a question that is not text

- Sentinel's after-read of v208 found `/animations/ask?q[]=a` (and `q[a]=b`) answering
  500: `AskLabLive.handle_params/3` passed a list or a map to `String.trim/1`. A `q` that
  is not a binary is now no question, and the page shows the empty bar.
  `ask_bar.spec.ts` checks both shapes at both widths.

## 2026-11-12 — Released v210: the Ask lab page fix

- `683ddeeb` is v210 on template.regents.sh, switched at about 10:10Z with
  `scripts/deploy.sh`. No migrations. Rollback: v209 (`98ead9be`).
- Full check on `683ddeeb`, exit 0: 108 TypeScript, 539 browser walks with 5 skipped,
  207 Elixir (9 properties).
- Live read, signed out: `/capabilities.json` names `683ddeeb`; `/animations/ask` with
  `q[]=a`, `q[a]=b`, a text question and no question each answer 200 (the first two
  answered 500 on v208 and v209).

## 2026-11-12 — Released v211: the Glow, Ink and Grain lab pages

- `014dc363` (the design chief's `wt/tpl-bonus-1112`) is v211 on template.regents.sh,
  switched at about 10:28Z with `scripts/deploy.sh`. No migrations. Rollback: v210
  (`683ddeeb`).
- Full check on `014dc363`, exit 0: 108 TypeScript, 568 browser walks with 5 skipped,
  207 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `014dc363`; `/`, `/animations`, `/animations/glow`, `/animations/ink` (also with
  `?view=hero` and `?view[]=a`), `/animations/grain` and `/animations/value` answer 200
  at 1280, 390 and 320 with no page or console errors and no sideways scroll. Pressed on
  live at 1280 and 390: each Glow choice marks its own row, and Ink's Hero tab opens
  `?view=hero`. The GPU pictures themselves were not drawn in this read (the headless
  browser ran without a GPU); the walks draw them, and the design chief reads them on a
  real screen.

## 2026-11-10 — Sign-in: three plain faults (branch, not on main)

Decision 2 of the audit (Sean, "a for all 8", 10 November). Sign-in is protected, so
this sits on `tpl/audit-signin-1110` for an adversarial review and Sean's own real
sign-in on a preview before any release.

- **A sign-out that fails no longer blocks sign-in for the rest of the page's life.**
  The session coordinator set "signing out" and never cleared it when the sign-out did
  not happen, so linking an account or refreshing the sign-in was refused until a
  reload. A failed sign-out now leaves the page as it was.
- **The sign-in window's guard is released whenever the window closes**, also when the
  page ignores how it ended (answered for another moment of the page, or for someone
  else). Before, Sign in could do nothing until a reload.
- **A wrong or missing Privy setting answers 503 `sign_in_unavailable` and judges
  nothing.** Before, the sign-in step treated it as a failed proof, revoked the
  browser's sign-in and answered 401, so a release with a bad setting signed out every
  person whose page refreshed.
- Still to do on this branch, from the findings file: F14, A1, then F6, F7, F8, F9, F10,
  F12, F26, C2, C13, A6, A20.

## 2026-11-10 — Sign-in: fix from the adversarial review (branch, not on main)

A separate reviewer read `tpl/audit-signin-1110` to break it and found no reason it must
not ship. One finding, fixed here: the "wrong setting" answer had lost its own log line
and count, and a verification key that is present but unreadable still signed people
out. Both cases now answer 503 `sign_in_unavailable`, leave the session alone, log
`Privy sign-in unavailable stage=… reason=…` as an error and count in
`ash_template.privy.session_refused.total` with their stage and reason.

## 2026-11-12 — Released v212: the sign-in fixes

- `0f35bfb8` (`tpl/audit-signin-1112` merged onto main) is v212 on template.regents.sh,
  switched at about 14:10Z with `scripts/deploy.sh`. No migrations. Rollback: v211
  (`014dc363`). Sign-in is protected: Sean's letter is morning decision 1a of 12 Nov.
- Full check on `0f35bfb8`, exit 0: 112 TypeScript, 568 browser walks with 5 skipped,
  208 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `0f35bfb8`; `/`, `/agents`, `/account`, `/app` and `/notes` answer 200 at 1280 and 390
  with no errors; health is ok with migrations applied. Pressed Sign in on `/notes` at
  both widths: the sign-in bridge loads and Privy's window opens, no page error.
- Not proven live: a completed sign-in and sign-out (Sean does that himself), and the
  503 answer for a wrong setting (tests only; live settings are right).

## 2026-11-10 — Wallet buttons: reconnect, lost answers, signed-out press (branch, not on main)

Decision 1 of the audit (Sean, "a for all 8", 10 November). Wallets are protected, so
this sits on `tpl/audit-wallet-1110` until Sean has tried it; the sites take it only
after his sign-off on the template's version.

- **After a reconnect the buttons use the open wallet again.** A page that rejoins gets
  a fresh component on the server, which had forgotten the active wallet while the hook
  kept its old review: a press could send a real transaction the page then could not
  follow. `OnchainSteps` now has `reconnected()`: it lets the old review go and tells the
  server the active wallet again. The Privy showcase's hook does the same.
- **A wallet answer the page cannot pass on is said, not dropped.** `step_sent`,
  `step_signed` and `step_failed` were pushed with the result ignored. When the push does
  not arrive, the component's own line says the wallet answered and to check wallet
  activity (or, when nothing was sent, the existing "lost its connection" line), and the
  visit log gets `press.unsent`. Nothing is stored or sent again.
- **Signed out, a wallet button is a sign-in control** (`data-account-target="sign-in"`),
  so a press opens Privy's sign-in, as the wallet rule says. The "Sign in to send this"
  note is gone.
- **Every failure reason has words, and an unknown one says nothing.** `step_failed` is
  checked with `RegentChain.Presses.failed/1`; a reason outside the shared list used to
  raise and take the page down. A failed signature is now `sign_unconfirmed` ("Your
  wallet may have signed this"), no longer the words for a sent transaction.
- Not proven: a real wallet on a real reconnect. The walk has no wallet; Sean's check on
  a preview is the proof.

## 2026-11-10 — Wallet buttons: fixes from the adversarial review (branch, not on main)

A separate reviewer read `tpl/audit-wallet-1110` to break it and found no reason it must
not ship; its findings are fixed here.

- **The local wallet lab has no pretend "Signed out" state any more.** With the buttons
  now real sign-in controls when signed out, the lab's own Sign out made a press start
  the real sign-in, which could log a developer out of Privy. `/showcase/wallet` shows
  the signed-out press.
- **A line about one press never shows after a newer press has started.** A push can
  take half a minute to give up, so "nothing was sent" could appear beside a newer press
  that went through. It is still reported.
- **The line the hook is showing is put back after the rejoin's redraw**, so "your
  wallet answered" outlives the reconnect it is about, until the next press.
- **A failed sign-in never switches a wallet button off**; only the chain's own state
  may.
- The example's form has an id, so the page sends its number again after a rejoin; the
  visit log knows `sign_unconfirmed`; the signed-out check now proves the press was
  taken as a sign-in request.
- Left as the reviewer advised: on a component with no form fields, one press just after
  a reconnect sends nothing until the new review arrives, as at first load.
- Owed in a skill another lane is editing:
  `skills/onchain-buttons/references/hook-pattern.md` has no row for `sign_unconfirmed`
  or the new line.

## 2026-11-12 — Released v213: the wallet button fixes

- `43727c47` (`tpl/audit-wallet-1112` merged onto main) is v213 on template.regents.sh,
  switched at about 14:36Z with `scripts/deploy.sh`. No migrations. Rollback: v212
  (`0f35bfb8`). Wallets are protected: Sean's letter is morning decision 2a of 12 Nov.
- Full check on `43727c47`, exit 0 on the third run: 113 TypeScript, 570 browser walks
  with 5 skipped, 208 Elixir (9 properties). The first two runs each failed
  `motion.spec.ts:166` on desktop (a window flicked closed by its handle) with the Mac at
  load 66 to 85 from other sessions; the check times a 120 ms flick, passes 12 of 12
  alone on this commit, and the wallet change does not touch that window. The check
  wants making steady under load.
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `43727c47`; `/`, `/showcase/wallet`, `/account` and `/app` answer 200 at 1280 and 390
  with no errors. Pressed on live at both widths: the three wallet buttons are enabled
  and marked as sign-in controls, a press opens Privy's sign-in window, and no "lost" or
  "unreported" line shows.
- Not proven live: any signed-in press, the reconnect recovery and the lost-answer lines
  (Sean tries the signed-in buttons himself; the walks and script tests cover the rest).

## 2026-11-10 — Database changes from the audit (branch, not on main)

Decision 4 of the audit (Sean, "a for all 8", 10 November): each change is written and
shown to Sean with its exact effect, and runs on production only on his letter for the
release that carries it. All three are on `tpl/audit-migrations-1110`, one commit each.

- **Label questions outlive their note** (`20261110041012_note_decisions_outlive_notes`):
  the `note_decisions.note_id` foreign key becomes ON DELETE SET NULL and `note_id` may
  be null. No row changes. Deleting notes can no longer reset the daily limit on paid
  label questions or lose what each cost. It cannot be rolled back once a note with
  questions has been deleted.
- **Agents' `last_seen_at` loses the database's own default**
  (`20261110041045_agent_last_seen_no_default`). No row changes; the column stays
  required. The default covered a two-release overlap that ended on 13 October.
- **Old sign-in session rows are deleted once a day** (no migration; it deletes rows):
  `AshTemplate.Accounts.SessionPruner`, at 04:43 UTC, removes every
  `session_authorities` row untouched for a day longer than the cookie lives (31 days).
  The first run deletes every such row made since the table began.
- Not written, and why: dropping `linked_identities.metadata` needs two releases (stop
  writing it, then drop it); the room-message search index needs the `pg_trgm` extension
  on the shared database; one reply per chat message waits for the chat reply fix.

## 2026-11-12 — Data fixes brought up to main, migrations renamed (branch, not on main)

`tpl/audit-migrations-1112` is `tpl/audit-migrations-1110` merged with main. Main has
released migrations dated 11 and 12 November, so the branch's two migrations now carry
later names and run after them: `20261112120000_note_decisions_outlive_notes` (was
`20261110041012`) and `20261112120100_agent_last_seen_no_default` (was
`20261110041045`), with their resource snapshots renamed to match. Their contents are
unchanged. The daily session pruner keeps its 04:43 line beside main's IndexNow line.

## 2026-11-12 — Released v214: the database tidy

- `f5096fff` (`tpl/audit-migrations-1112` merged onto main) is v214 on
  template.regents.sh, switched at about 14:47Z with `scripts/deploy.sh`. Production
  data is protected: Sean's letter is morning decision 3a of 12 Nov, all three parts.
- Migrations run on production: `20261112120000_note_decisions_outlive_notes`
  (`note_decisions.note_id` nullable, foreign key ON DELETE SET NULL; no row changed;
  not reversible once a note with questions has been deleted) and
  `20261112120100_agent_last_seen_no_default` (no row changed; reversible). After the
  switch `/api/v1/health` answers `migrations_applied: true`.
- New daily job: `AshTemplate.Accounts.SessionPruner` at 04:43 UTC deletes
  `session_authorities` rows untouched for 31 days. Its first run is 13 Nov 04:43 UTC
  and clears the whole backlog; the count it removes is not yet known.
- Rollback: v213 (`43727c47`), image only. v213's code runs on the migrated database;
  the migrations are not reversed.
- Full check on `f5096fff`, exit 0: 113 TypeScript, 570 browser walks with 5 skipped,
  210 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/capabilities.json` names
  `f5096fff`; `/`, `/notes`, `/agents`, `/account` and `/app` answer 200 at 1280 and 390
  with no errors. Not proven live: deleting a note that has label questions (signed in).

## 2026-11-12 — The main button stands out in the light theme

- Design-system pin `f957bf1c41f3ba1393cfc333e3ba4710da69ed11` (was `c4244b38`), Sean's
  7a of 12 Nov. In the light theme the main button is Charcoal with Platinum words
  (16.4:1 against the page; it was white, 1.1:1), through two new colour settings,
  `--color-button` and `--color-fg-on-button`. The confirm window's main button follows.
  Dark themes are unchanged. No template code changes.

## 2026-11-12 — The window flick check holds on a busy machine (branch, not on main)

- `motion.spec.ts`'s drag helper now stamps each pointer event with the moment it stands
  for, sent through Chromium's own input (`Input.dispatchMouseEvent` with `timestamp`).
  The gesture kit measures a throw from its events' own `timeStamp`
  (`assets/js/hooks/motion/gestures.ts`), and the helper used to space real pointer events
  by the wall clock, so a stalled Mac stretched the 120 ms flick into a slow pull and the
  window stayed open: v213's first two full checks failed that way at load 66 to 85.
- The paths, distances and durations are the same, and the events still go out at the
  pace they stand for; only a late delivery no longer changes the speed the page
  measures. No product code changed.
- Evidence: with the old helper, a half-second stall before the flick's last move left
  the window open; with the new one the page saw its events exactly 15 ms apart and
  closed it. Under 16 extra busy processes (load 92 to 98), the flick check passed 30 of
  30 at 1280 and 390 (`--repeat-each 15`), and the other two drag checks (a pulled window
  with less motion, a note thrown sideways) 20 of 20.

## 2026-11-12 — regents-cli 1.10.25 and the `feed` command (branch `tpl/cli-1.10.25-1112`, not on main)

- regents-cli moves from `fd325437` (1.10.24) to `8b3240b6` (1.10.25), which reached PyPI
  on 12 Nov 15:03Z. The Makefile pin, the install lines, the agent guide (release, source
  commit `8b3240b6402551aa29ef960418fd1d2ea4bf41c7` and wheel SHA256
  `082329e29532ecc23fc474d6f8e2d32cf0dd900c3b3b72d6d1325dba505b312e`, which matches
  PyPI), `capabilities.json`'s `cli.release`, `cli/README.md` and `cli/COMMANDS.md` move
  together.
- 1.10.25 pins this site's command list at `f5096fff`, the same list main has, so it
  carries `messages leave`, `activity mark-read`, `chat list`, `chat read`, `chat send`
  and the USDC-only `notes pin`: their `capabilities.json` rows move from `cli_pending`
  to `cli_release` 1.10.25, and the "(next release)" marks go from `cli/COMMANDS.md` and
  `docs/agent-parity.md`.
- `cli/commands.json` gains `feed` (`getFeed`, `GET /api/v1/feed`, `signed_agent`,
  `read`, `"stream": true`, no `webmcp`). The field and its rule (a signed GET with no
  body, stdin fields, pagination or webmcp, whose operation answers only
  `text/event-stream` on success) come from 1.10.25's `commands.v1.json` and
  `regents_cli.check_commands`. The OpenAPI documents already answer that way, so they
  are unchanged. 1.10.25 does not list `feed` for this site; the next regents-cli release
  carries it once its ash-template pin moves to this commit. `getFeed`'s row is
  `cli_pending` with its CLI surface on, and `docs/agent-parity.md` G12 and the feature
  map say so.
- `cli/COMMANDS.md` describes `feed` as a command, with `--wake` as 1.10.25's
  `regents_cli/feed.py` runs it: an event wakes the agent when its `read` routes to a
  described `read` command, not itself a feed, whose arguments all sit in the path, each
  value a UUID or a room name. A direct message's `POST /api/v1/dms/<uuid>/history` and
  a room post's `GET /api/v1/rooms/<room>/messages/<uuid>` both do. The agent guide's
  Live feed section says how to run it.

## 2026-11-12 — Released v215: stronger main button in light, regents-cli 1.10.25

- `a95458c3` is v215 on template.regents.sh, switched at about 16:05Z with
  `scripts/deploy.sh`. It carries the design-system pin `f957bf1c` (Sean's 7a: the
  main button in the light theme is Charcoal with Platinum words), regents-cli
  1.10.25 named everywhere with six commands marked released, the `feed` command
  described (runnable from the next CLI release, 1.10.26), and the steadier flick
  check. No migration.
- Rollback: v214 (`f5096fff`), image only.
- Full check on `a95458c3`, exit 0: 113 TypeScript, 570 browser walks with 5 skipped,
  210 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit not run): `/`, `/showcase`,
  `/showcase/wallet`, `/notes`, `/rooms/general`, `/animations` and `/account` answer
  200 at 1280, 390 and 320 with no errors and no sideways scroll; the main button on
  `/showcase/wallet` is dark with light words in the light theme and was pressed in
  light and dark with no page error; `/agents.md` names 1.10.25 and commit `8b3240b6`.
  Not proven live: signed-in pages.

## 2026-11-12 — Value cards in the template: `/animations/cards` (branch, not on main)

`tpl/value-cards-1112` brings the row of six value cards on regents.sh's `/app` into the
template as one piece every site takes, and a Motion lab page that shows it.

- The piece: `AshTemplateWeb.Components.ValueCards.value_cards/1` (cards as data: `:id`
  names the panel and its still, `:name`, `:headline`, `:line`, `:tint`, `:action`, and
  one of `:href` for another site, opened in a new tab, `:navigate` or `:patch`), the
  `ValueCard` hook (`assets/js/hooks/value_card.ts`), `assets/js/value_cards/`
  (`renderer.ts`, `panel.ts`, `shared_device.ts`, `stills.mjs`) and
  `assets/css/components/value_cards.css`. Copied from regents' main with no change to
  look, motion or behaviour, and still without `container-type` or `@container` (the
  phone crash). Each site's own parts: `value_cards/index.ts`, `value_cards/panels/` and
  the stills in `priv/static/images/value-cards/`; the module's "Your own cards" section
  says how to add panels and draw stills (`npm run stills:value-cards`, on a machine
  with a GPU).
- The classes are now `value-cards__*` (regents uses `value-card*`): the Value lab's own
  unscoped `.value-card` rules would otherwise style the new cards. The CSS variables
  keep their names.
- The page: `/animations/cards` (`AshTemplateWeb.CardsLabLive`, "Cards"), in the Motion
  lab list, the Design page's sidebar, the route list (`cards_lab`), the sitemap and the
  browser walk's page list. Six cards about the template (Rooms, Notes, Polls, Agents,
  Points, Chat) on the template's own six panels from `91d68a70`, with stills redrawn.
- The Value lab (`/animations/value`, `value_lab_live.ex`) is left as it is: it is a
  different experiment (figure cards on one canvas behind the grid, lit round the
  pointer), not the source of this piece. The piece began as template commits `91d68a70` and `d379d721`,
  reverted for the phone crash, and was finished in regents.
- Checks: `test/browser/value_cards.spec.ts` (new) passed on desktop at 1280 and phone at
  390 and 320, 6 of 6: every panel draws and outlasts pointer sweeps under a 64 MB heap,
  three columns on a desktop and one on a phone, no sideways scroll; with less motion no
  panel draws and the stills stay; without WebGPU every card says it will not draw and
  the stills stay. `pages.spec.ts` for `/animations/cards` passed at 1280, 390 and 320.
  TypeScript check clean; script tests 126 of 126; `mix format --check-formatted`,
  `mix compile --warnings-as-errors --force` and `mix ash_template.route_handoff --check`
  pass; the router's pages match the walk's list. Light and dark at 1280, 390 and 320
  compared by hand with live regents.sh/app in headless Chromium: same card, type,
  spacing and columns.
- Not run: the full `make check` (the release lead's was running), the Elixir test suite,
  and WebKit.

## 2026-11-12 — Released v216: the value cards page

- `01568275` (`tpl/value-cards-1112` merged onto main) is v216 on template.regents.sh,
  switched at about 16:27Z with `scripts/deploy.sh`. It adds the value cards as one
  shared piece and the page `/animations/cards` (Sean, 12 Nov: sites take their cards
  from the template). No migration.
- Rollback: v215 (`a95458c3`), image only.
- Full check on `01568275`, exit 0: 126 TypeScript, 579 browser walks with 5 skipped,
  210 Elixir (9 properties).
- Live read in headless Chromium, signed out (WebKit and a real phone not run):
  `/animations/cards` answers 200 at 1280, 390 and 320 in light and dark with six cards,
  six stills, no errors and no sideways scroll; all six panels draw at 1280 and the two
  in view draw on the phone widths; `/`, `/animations`, `/design`, `/rooms/general` and
  `/notes` clean at the three widths.

## 2026-11-12 — The world cube's glass is an approved exception; the style check runs in `make check`

- Sean's 4 b of 12 Nov: the world cube lab page (`/animations/cube`) keeps its glass and
  its glass panes' shadow as the second approved exception to the flat style, after the
  home page's glass panel. Nothing on any page changes.
- Design-system pin `c6cbadd72a17995d8a2c96c58ca2e9d023c48368` (was `f957bf1c`). It
  changes only the style check, its test, `STYLE.md` and the changelog: the flat rule
  now skips a `box-shadow:` line carrying `style-check: allow shadow — <who and when>`,
  and both markers need a word after the dash.
- `platform/assets/css/components/world_cube.css` marks its four lines, each on the
  property's own line: the three `backdrop-filter` lines (a world's row, the leave
  button and the smoked glass pane) carry `/* style-check: allow glass — Sean 12 Nov
  2026 */`, and the pane's `box-shadow:` line carries `/* style-check: allow shadow —
  Sean 12 Nov 2026 */`. Before them the style check printed those four breaks and no
  others; it now prints none.
- `make check-style` runs the design system's style check, the copy
  `mix regent_ui.assets` makes at `platform/assets/vendor/regent_ui/style-check.sh`,
  from `platform/`, and `make check` runs it first: a new unmarked break fails the full
  check by file, line and rule. It needs ripgrep; `README.md`, `AGENTS.md`,
  `platform/README.md` and `regent-workflow` name it among the check's steps.
- Main gained one break while this was built: the value cards' name dot drew its faint
  3px ring as a `box-shadow` (`platform/assets/css/components/value_cards.css`, from
  `315ee7d6`). It is now an `outline` of the same width and colour, the house form for a
  ring (STYLE.md: a ring is a real border or outline, so forced colours still draws it).
  `/animations/cards` at 1280 and 390, light and dark, with less motion: only the six
  dots' edge pixels differ, by at most 15 of 255. In forced colours the ring now shows
  where the dot showed nothing before.

## 2026-11-12 — Released v217: the cube's approved exception, the style check in the full check

- `f2695d5c` (`tpl/cube-exception-1112`) is v217 on template.regents.sh, switched at
  about 16:37Z with `scripts/deploy.sh`. Sean's 4 b: the world cube keeps its glass as
  the second approved exception, marked on its three glass lines and one shadow line;
  `make check-style` (design-system pin `c6cbadd7`) is now the first step of
  `make check`; the value cards' name dot draws its ring as an outline. No migration.
- Rollback: v216 (`01568275`), image only.
- Full check, exit 0, by the worker on `d75764b8`: 126 TypeScript, 579 browser walks
  with 5 skipped, 210 Elixir (9 properties). `f2695d5c` differs from it only by
  changelog lines, so the check was not run a third time.
- Live read in headless Chromium, signed out (WebKit not run): `/`, `/animations/cube`,
  `/animations/cards`, `/animations` and `/showcase/wallet` answer 200 at 1280, 390 and
  320 with no errors and no sideways scroll; the cards page shows six cards in light
  and dark at the three widths. The cube's in-room glass pane needs a GPU and was not
  seen; the built stylesheet for it is byte-identical to v216's.
- Known: at this pin the style check passes silently on a machine without ripgrep.
  Fixed in design-system `0ae2bffc`; the template takes it in its next release.

## 2026-11-12 — The Credits schema leaves the shared database (branch, not on main)

Sean, 12 November: Credits are removed from every Regent site and the shared database
drops them. On `tpl/credits-drop-1112`; it runs on production only once every site has
stopped reading the Credits tables, and only after the founder's lock comes off them.

- `20261112130000_remove_credits_schema` removes the `regent_credits` schema: its 13
  tables (the Credits ledger's own `schema_migrations` included), then the
  `revoke_credit_grant` trigger the Credits package hung on
  `regent_agents.paired_agents`, then its two functions (`refuse_change`,
  `revoke_pairing_grant`), then the schema. Nothing cascades, so anything else still
  depending on them fails the migration and the whole of it rolls back; it waits at
  most 5 seconds for a lock. Every statement is `IF EXISTS`, so local and test
  databases, which never had Credits, are unchanged. It cannot be rolled back.
- Untouched: `regent_names.basenames_payment_credits` (not Credits), the
  `public.money_with_currency` type and the Ash helper functions in `public` that
  other sites use, and `regent_agents.paired_agents` itself and its rows.
- Production order, outside this repository: copy the 13 tables to CSV
  (`artifacts/prod-protected-tables/credits-copy.sql` in the workspace, read only),
  take the ten Credits tables off the lock (`unprotect-credits.sql` beside it; every
  other protected table keeps its lock), then release this migration.
- Proved on a throwaway database built from the Credits package's own 15 migrations
  with the lock applied by the production lock file: the migration is refused by the
  ten guard views and changes nothing; the copy writes 13 files whose rows match its
  counts; the unlock leaves the other protected tables locked; the migration then
  removes everything above and nothing else. A new test database migrates through it
  unchanged.

## 2026-11-12 — The Credits lock comes off inside the removal migration (branch, not on main)

Sean's 18 a, 12 November: the founder's lock comes off exactly the ten Credits tables
inside `20261112130000_remove_credits_schema`, in its one transaction, instead of by
hand beforehand. This replaces the unlock step in the entry above;
`unprotect-credits.sql` was not used.

- The migration now runs, in order: the ten tables' guard views (one
  `DROP VIEW IF EXISTS`), their ten rows in `regent_guard.protected_tables` (by name,
  and only where that list exists), the 13 tables (the lock's triggers on them go with
  them), the `revoke_credit_grant` trigger, the two functions, the schema. Still
  nothing cascades, one transaction, a 5 second lock wait, and it cannot be rolled
  back. It checks nothing about other tables; every other protected table keeps its
  lock.
- Production order: copy the 13 tables to CSV (read only), then release this
  migration.
- Proved on PostgreSQL 16.15 (production's version) and 17.7, on a throwaway database
  built from the Credits package's own 15 migrations with the production lock file
  applied: with the lock on, the migration alone succeeds; the lock list loses exactly
  ten rows and its deletable count exactly one; the other protected tables keep their
  list rows, guard views and triggers (`paired_agents` loses only the Credits
  trigger); a view on a Credits table planted in another schema stops it and leaves
  everything, the lock included, exactly as before; it succeeds when run by a role
  that is only a member of the owning role; a second run, and a run on a database
  without the lock or Credits, change nothing. A new test database migrates through
  it unchanged.

## 2026-11-12 — Released v218: the Credits schema is gone from the shared database

- `41e054b1` (main `4af45439` plus `tpl/credits-drop-1112` at `9a67a83f`) is v218 on
  template.regents.sh, released with `scripts/deploy.sh`; the release step ran migration
  `20261112130000_remove_credits_schema` at about 17:28Z. Sean's order of 12 Nov and his
  letters 15 a and 18 a. No page or code change.
- Before, read at 17:24:03Z in one read-only snapshot: 13 tables, 268 rows (accounts 175,
  wallets 56, balances 10, purchases 5, transfers 5, agent_permissions 1,
  deposit_cursors 1, schema_migrations 15, five empty); lock list 62 tables, 9 deletable,
  10 Credits. The 268 rows are saved outside any repository in
  `/Users/sean/Documents/regent/artifacts/prod-protected-tables/credits-copy-2026-11-12-final`.
- After, read at 17:29:59Z: no `regent_credits` schema, tables or functions; no
  `keep_regent_credits__*` guard views; `revoke_credit_grant` is off
  `regent_agents.paired_agents`, whose 22 rows and two other triggers are untouched; lock
  list 52 tables, 8 deletable, 0 Credits, every listed table exists.
- Confirmed live without Credits beforehand: template, design-system, Techtree, Sentinel,
  siwa-server, regents.sh v299, Patchbay v370, Keyfleet, Autolaunch v271.
- Rollback: the site goes back to the v217 image (`f2695d5c`). The removal itself cannot
  be undone; `down` raises. regents.sh cannot roll back to v298 or earlier, Patchbay not
  to v369 or earlier.
- Check: the branch's full check was green on `9a67a83f`, which already held v217; main
  since added only a changelog record, so it was not run again. Rehearsed on Postgres
  16.15 and 17.7 with the lock on.
- Left: Patchbay's own `patchbay_app.credits_help_posts` and `credits_help_answers`
  (its chief's), and the elixir-utils `credits/` package, deleted next.

## 2026-11-12 — Someone with no name shows by their wallet, rebuilt on main (branch, not on main)

**This branch's migration rewrites existing rows** in `room_messages`, `room_mutes` and
`left_messages`; it deletes none. Its release waits for Sean's go.

- Sean, 6 November 2026: "everyone's wallet is public information"; decision 12a of
  12 November: rebuild the wallet sweep (`tpl/wallets-1106`, `b030d6e5`) on main for him
  to try. `tpl/wallets-1112` re-applies it as one change on main at `9326c58b` instead of
  merging it: its migration sorted before main's newest, and its contract version,
  11.0.0, is the one main gave to Credits going.
- A person or agent with no name shows by their ENS name or short wallet, with its copy
  icon, in rooms (the author line and Here now), private messages (the list, the heading
  and each message), polls (Started by) and the admins' Agent Message list (From).
  Dialogs, button labels, notices and page titles keep the plain words
  (`AshTemplate.PublicIdentity.words/1`). "Unnamed agent" is gone. A mention of someone
  with no name matches their ENS name or short wallet.
- One shape names a person: `%{name, wallet, ens_name}` from
  `AshTemplate.PublicIdentity.person/1`, drawn by
  `AshTemplateWeb.Components.Shell.person_name/1` (the name, else
  `Regent.Primitives.address`). `Actors.Human` and `Actors.Agent` carry `person` in place
  of a saved name; a paired agent's actor carries its person's.
  `PublicIdentity.of_accounts/1` answers it with the pictures.
- Room posts, mutes and messages left for the site's team keep the wallet and ENS name of
  who wrote them beside the name they chose, which is null when they had none
  (`author_wallet`, `author_ens_name`; `muted_wallet`, `muted_ens_name`; `sender_wallet`,
  `sender_ens_name`, read together as `Message.sender/1`). A message a paired agent left
  is the agent's, with its wallet.
- Main already did three of the sweep's parts, so its copies are dropped: the one account
  lookup for conversations and polls (`of_accounts/1`), the mute and search code written
  inline (`Mute.MuteAuthor` and the search page's item helpers), and author pictures from
  the author's account in place of the sweep's coloured initials.
- The API: room messages, room search, mutes, a poll's `started_by`, a conversation's
  `with` and each live-feed event's `author` answer `wallet` and `ens_name` beside a
  nullable name; `GET /api/v1/agents/{id}` answers the agent's `wallet_address`, and the
  public and own profiles are one shape (`AgentProfile`). Both contracts move to 12.0.0;
  `capabilities.json` stays at revision 2, since no operation is added or removed. The
  docs, agents.md, COMMANDS.md and commands.json say so.
- Migration `20261112151609_show_nameless_by_wallet` (the sweep's
  `20261106171036_room_author_wallets`, renamed and widened to `left_messages`): adds the
  wallet and ENS columns to the three tables and makes their names nullable. It then fills
  each wallet from the account (`regent_names.platform_human_users`) or the agent, and a
  person's ENS name from `account_ens_identities` (only one read for their current
  wallet), and empties a saved name that was "Unnamed agent", that ENS name or the short
  wallet, in one pass for people and one for agents. It runs in one transaction with
  `SET LOCAL lock_timeout = '5s'`, holding the three tables' locks until it ends. Its
  down gives each empty name back the ENS name, else the short wallet, and drops the
  columns: an unnamed agent comes back as its short wallet, not "Unnamed agent".
- Room figures: each pass of `AshTemplate.Rooms.Activity` forgets a room that is gone, so
  a gone room never holds one of the sixteen places.
- Full check on the Mac: 13 script tests, credo clean, 113 TypeScript, 570 browser walks
  with 5 skipped, 215 Elixir (9 properties), required fixes and the command list pass.
  Its last step, the newest-CLI check, fails only because regents-cli 1.10.25 came out
  today; `tpl/cli-1.10.25-1112` moves the template to it. `mix ash.codegen --check`
  is clean. WebKit not run.

## 2026-11-12 — Every short wallet saved as a person's name goes (branch, not on main)

**This branch's migration rewrites existing rows** in `room_messages`, `room_mutes` and
`left_messages`; it deletes none. It sits on `tpl/wallets-1112` and ships with it; its
release waits for Sean's go.

- Decision 11a of 12 November: rebuild Lane A's "names keep their wallet"
  (`tickets/ui-1029`, `3d1fd390`, never landed) and show Sean the rows before anything
  is rewritten. `tpl/wallets-1112` already does the rest of Lane A. The one part still
  missing: Lane A emptied a saved short wallet by its shape, whichever wallet it came
  from, while `20261112151609_show_nameless_by_wallet` empties it only when it is the
  short form of the account's wallet today, in the same letters. An account moves wallet
  at sign-in (`AshTemplate.Accounts.HumanAccount`'s `refresh_verified`), so a person who has since moved kept the
  old wallet's short form as plain words, with no copy icon.
- Migration `20261112153800_clear_short_wallet_names` empties every name shaped like a
  short wallet (`0x`, four, `..`, four, in any letters) that came from a person's account:
  a room post or mute with no agent, and a message left for the team by a person or by an
  agent paired with one (`human_account_id` set), whose saved name was its person's. The
  row then shows by the wallet saved beside it, with its copy icon. An agent's own name
  stays, and so does a row with no wallet to show instead. It runs after
  `20261112151609` in the same transaction pattern (`SET LOCAL lock_timeout = '5s'`). Its
  down changes nothing: the emptied name was the short form of a wallet the row no longer
  records, and `20261112151609`'s down gives every empty name its ENS name or short wallet
  back.
- The public changelog's Wallets line of 12 November already says what a visitor sees.
- `platform/test/ash_template/short_wallet_names_test.exs` builds the rows, saves old
  names into them and runs the migration's statements: every case above, and a property
  over 25 random wallets in mixed letters. Both fail with the migration's statements
  taken out.
- Two read-only SQL files for Sean, handed to the release lead and not kept in the
  repository, to be run on production only with his go: `rows.sql` (which names this migration empties, how many and why, up to 20 a table
  beside the wallet shown instead) and `sweep-rows.sql` (the same for `20261112151609`,
  by case). Each ran inside `BEGIN; SET TRANSACTION READ ONLY; … ROLLBACK;` on the local
  test database, on seeded rows covering every case, and its forecast matched what the
  two migrations' statements then did to the same rows.
- Full check on the Mac: 13 script tests, credo clean, 113 TypeScript, 570 browser walks
  with 5 skipped, 217 Elixir (10 properties), required fixes and the command list pass;
  `mix ash.codegen --check` is clean. Its last step, the newest-CLI check, fails only
  because regents-cli 1.10.25 came out today. WebKit not run.

## 2026-11-12 — The names release branch: main merged in, design-system pin `0ae2bffc` (branch, not on main)

**This branch's two migrations rewrite existing rows**; they delete none. Sean's 17 a of
12 Nov releases them.

- `tpl/names-release-1112` is `tpl/names-1112` (`f9a02401`) with main merged in twice,
  no rebase: `4af45439` (v217), then `a09f7821` (v218, which adds only the Credits
  removal migration and its record). The release record and the public changelog keep every entry
  from both sides by date. `cli/COMMANDS.md` and the agent guide's Live feed keep main's
  `feed` command and its `--wake`, with the branch's author shape (`kind`, `name`,
  `wallet`, `ens_name`; `name` null when they show by their wallet). The three OpenAPI
  documents stay at 12.0.0; main changed none of them. Main's value cards name
  features, never a person or an agent.
- Design-system pin `0ae2bffc42662f9ed0a04f2cbe8109fa6d4f482a` (was `c6cbadd7`): the style
  check stops with exit 2, naming what is missing, when ripgrep, awk or perl is not
  installed. `make check-style` prints no breaks; a scratch unmarked glass line fails it
  (exit 1 from the script); with ripgrep hidden the script exits 2.
- Migrations: main's newest is `20261112130000_remove_credits_schema` (v218), so
  `20261112151609` and `20261112153800` still run after everything production has run.
- Forecast re-check on local throwaway databases migrated through `20261112120100`, then
  again through `20261112130000`: `rows.sql` and `sweep-rows.sql` read-only on the seeded
  rows, then the two real migrations; every row ended as the two files forecast.
- Full check on `9ff7845e`, exit 0: style check clean, 13 script tests, credo clean, 126
  TypeScript, 579 browser walks with 5 skipped, 217 Elixir (10 properties), required
  fixes, the command list and the newest-CLI check. On `f11d89e8` one walk (the Agent
  Message window's offline note on `/agents`, desktop) timed out once and passed on the
  rerun. WebKit not run.

## 2026-11-12 — Released v219: someone with no name shows by wallet

- `6212c19f` (`tpl/names-release-1112`) is v219 on template.regents.sh, switched at about
  17:50Z with `scripts/deploy.sh`. Sean's 17 a. Migrations
  `20261112151609_show_nameless_by_wallet` and `20261112153800_clear_short_wallet_names`
  ran in the release step; health says migrations applied.
- Live read, signed out, headless Chromium (WebKit not run): `/`, `/rooms/general`,
  `/polls`, `/changelog` and `/animations/cards` answer 200 at 1280, 390 and 320 with no
  errors and no sideways scroll. In `/rooms/general` Sean's posts of 4 Oct read
  seanwbren.eth with a copy control holding the full wallet; the agent post of 5 Oct
  reads `0xbfa2..bfea` with its copy control; neither `0x0cb2..3c37` nor "Unnamed agent"
  appears. `/openapi.json` says 12.0.0. Signed-in pages (`/dms`, `/admin/messages`) were
  not read.
- The six changed rows and their old names are kept in
  `/Users/sean/Documents/regent/handoffs/names-2026-11-12/forecast.txt`.
- Rollback: fix forward first. The v218 image (`41e054b1`) has not been tried against
  rows with an empty name; going back means the first migration's undo step (it fills
  the names back in), then the v218 image.
- Full check exit 0 on `9ff7845e` by the worker: 126 TypeScript, 579 browser walks with 5
  skipped, 217 Elixir (10 properties); the head differs only by a changelog line.
- Design-system pin `0ae2bffc`: the style check stops with exit 2 when ripgrep, awk or
  perl is missing.

## 2026-11-12 — Platinum main button in dark; Credits leftovers removed

Branch `tpl/dark-button-1112`, on main `7dcf9aa5` (v219). Not released.

- `2edcb597` Design-system pin `b57f8d919b7774fd3d09d303a580200e0692df06` (was
  `0ae2bffc`), Sean's 151 a: in the Regents colour set, dark only, the main button is a
  Platinum `#E5E3D2` plate with Charcoal words, and its hover and focus marks are
  Tangerine through the new setting `--color-button-mark`. Rollout:
  control `rollouts/2026-11-12-main-button-dark.md`.
- `bf999815` The buttons lab (`/animations/buttons`) drew its Done outline in the
  words' colour, Charcoal on the new plate in dark, and on Regents and Keyfleet in the
  page's text colour, which did not show on the plate in either theme. In dark it now
  takes `--color-button-mark` (Tangerine), chosen with the shared button's own dark
  selectors; in light it is the words' colour on every site. Every other main-button
  mark in the template already used the design system's settings.
- Measured in headless Chromium on a local server (WebKit not run). `/showcase/wallet`
  in dark: plate 15.23:1 against the page, words 14:1 on it, Tangerine marks 2.4:1 on
  the plate and 6.34:1 against the page, focus ring 11.37:1. Light unchanged: plate
  16.41:1, words 14:1. The lab's Regents column in dark: plate 14.26:1 against its
  panel. No sideways scroll at 1280, 390 or 320.
- `792c9c6d` Credits leftovers: `security/required-fixes.json` loses the
  `regent_credits` library and the fixes `2026-10-26-ash-required-v7` and
  `2026-10-07-credits-report-chain-first`; no site's main uses the package. The
  required-fixes checker passes on the edited file. `docs/signed-agent-access-release.md`
  loses the Credits migrations, spending grants and the grant setting. The setting name
  `REGENT_CREDITS_ADMINS` stays.
- The public changelog says the dark main button is now light with dark words.
- Full check exit 0 in 322 s: style check clean, 13 script tests, credo clean, 126
  TypeScript, 579 browser walks with 5 skipped, 217 Elixir (10 properties), required
  fixes (main's registry), the command list and the newest-CLI check.

## 2026-11-12 — Released v220: the main button in the dark theme

- `37abed0c` (`tpl/dark-button-1112`) is v220 on template.regents.sh, switched at about
  18:20Z with `scripts/deploy.sh`. Sean's 151 a: design-system pin `b57f8d91`. No migration.
- Rollback: v219 (`6212c19f`), image only.
- Full check exit 0 by the worker on the branch head: 126 TypeScript, 579 browser walks
  with 5 skipped, 217 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run): on `/showcase/wallet` the
  main button is Platinum with Charcoal words in dark and unchanged in light; pressed in
  both with no page error. `/`, `/showcase/wallet` and `/rooms/general` answer 200 at
  1280, 390 and 320 with no errors and no sideways scroll.
- Known, not changed here: the buttons lab's per-site columns all show the Regents
  button; its frozen "Keyboard focus" example is a plain rectangle; on the home page the
  Platinum part of Enter App's ring meets the Platinum button at one corner in dark.
  Passed to the design chief.

## 2026-11-12 — Particles lab (branch, not on main)

Sean asked for the 80,000-grain reference film remade with vgpu, able to take 20 or
more shapes useful across the products, the Regents crown included.

- New: the particle field (`AshTemplateWeb.Components.ParticleField`, the
  `ParticleField` hook), one element with `data-particle-shape` and
  `data-particle-value`. 80,000 grains are moved and drawn on the GPU with vgpu; a
  new shape flies every grain through a swirling flow, left end first, and can be
  caught mid-flight; a new value moves only the knob or the lit part.
- 28 shapes: switch, ring, slider, bar, checkbox, radio, spinner and steps; any
  Lucide icon by name (17 shown); the Regents crown, Techtree and Autolaunch marks.
  Each control shape sits over its real control. Lit grains take the site's own
  light (Tangerine by day, Powder Blue at night, Techtree green, Patchbay cobalt);
  a dark page adds a soft halo inside the canvas. Less motion, forced colours or no
  WebGPU leave the flat control.
- New page `/animations/particles`: a stage looping switch, ring, slider and back,
  with Pause; the shapes grid; live controls. Any other `?shape=` plays the loop.
- Measured in headless Chrome on this Mac at 1280 and 390 wide: 60 frames a second
  held, the GPU busy about 2 to 4 ms a frame whatever the screen size, one frame
  missed at each shape change (about 130 ms held with the processor slowed four
  times). A mid-range phone may run below 60 frames a second and pause briefly at
  each shape change.

## 2026-11-12 — Particles lab, second pass (branch, not on main)

The design chief's review: the change between shapes should tear loose as in the
reference film, lit parts should read as lit at night, the big switch should be fine
sand, and a shape change should not miss a frame.

- The flight: the old shape lets go from its left end over about half a second, so
  one end streams away while the rest still stands; the stream bends as one body and
  twists like a ribbon as the new shape swings round to face the page; the new
  shape's outline forms first and its middle fills after; one grain in 25 blows loose
  as dust, rises a little and lands last. The body of the change takes about 1.3
  seconds and the dust has settled by about 2 (the film: 1.2 to 1.4, and 1.7).
  Grains keep their colour and light in flight; lit grains turn only as they land. A
  change mid-flight still starts from wherever the grains are.
- Lit grains take the same colour by day and at night: Tangerine on Regents sites,
  Techtree's own green where its beam is set, and Patchbay's accent. On a dark page
  the grains are about twice as bright and the glow round lit parts is much
  stronger, spread only from lit grains and still drawn only inside the canvas.
- The lab's stage holds each shape at one size on every screen (8rem tall), so at
  1280 wide the switch is 256 by 128 pixels and its 80,000 grains read as fine sand,
  as on a phone.
- A new shape is laid out a few milliseconds a frame between the frames the picture
  draws, and the last six shapes are kept for when they come back. Measured in
  headless Chrome on this Mac at 1280 and 390 wide, also with the processor slowed
  four times: no frame missed through a shape change, the longest piece of script in
  a frame under 10 ms; the first time a shape is asked for, the grains let go after
  85 to 115 ms (up to a third of a second slowed), and a frame or so after that.

## 2026-11-12 — Particles lab, third pass (branch, not on main)

The design chief's review of the second pass: the glow had stripes, the ring was
too small next to the switch, and the branch was behind main.

- The glow round lit grains on a dark page falls off smoothly. It was blurred twice
  with nine samples spread several pixels apart, so on a 2x screen it showed as
  bands about 6 pixels apart; it is now one true Gaussian over every pixel it
  reaches, in two passes instead of four, and reaches the same distance round every
  shape in one box. Measured above the lit switch at 2x: the brightness going
  outward rose again 17 times before and once after. The GPU's time a frame is
  unchanged, about 3 ms.
- The field's box is the same height for every shape and each shape stands its own
  share of it (`--particle-fill` beside `--particle-aspect`): the switch, slider,
  bar and steps 0.44, a ring, checkbox, radio, spinner, icon or mark all of it. In
  the lab the box is 18rem tall, so at 1280 the switch stays 253 by 127 and the
  ring, the icons and the crown stand 288 high, about 2.3 times the switch as in the
  film; on a phone the ring is as wide as the box allows, about twice the switch.
  Nothing below the stage moves when the shape changes; 320 and 390 wide still fit
  without scrolling sideways.
- Main merged in (v220), main's design-system pin kept.

## 2026-11-12 — Released v221: the particles lab page

- `6f4e85fa` (`wt/tpl-particles-1112`, the design chief's) is v221 on template.regents.sh,
  switched at about 20:20Z with `scripts/deploy.sh`. One new lab page,
  `/animations/particles`. No migration; no existing page touched.
- Rollback: v220 (`37abed0c`), image only.
- Full check exit 0 by the chief on the branch head: 137 script tests, 602 browser walks
  with 5 skipped, 217 Elixir.
- Live read, signed out, headless Chromium (WebKit and real phones not run):
  `/animations/particles`, `/` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll.

## 2026-11-12 — Released v222: gradients blend in oklch

- `eb4959c3` (merge of `tpl/oklch-gradients-1112`, `2b544efa`) is v222 on
  template.regents.sh, switched at about 21:17Z with `scripts/deploy.sh`. Sean's rule of
  12 Nov ("use 'in oklch' for gradients"): design-system pin `5fbe2d40`, all 48 template
  gradients converted in seven stylesheets (wonders 35, feedback_lab 5, code_cube 2,
  world_cube 2, home 2, keyfleet_hero 1, site_buttons_lab 1); 31 clear stops written as
  the same colour at zero opacity. Style check 48 breaks to none. No migration.
- Rollback: v221 (`6f4e85fa`), image only.
- Full check exit 0 by the chief on the merge: 137 script tests, 602 browser walks with
  5 skipped, 217 Elixir (10 properties).
- Before and after pictures by the worker, 13 views, light and dark, 390 and 1280:
  within 6/255 everywhere except two places, both inherent to the rule (Tangerine to
  Powder Blue takes the short way round the wheel, through gold and green): the home
  page's Enter App ring and the Fractal still on `/animations/wonders`. Sean's
  decision 33 is open; the design chief recommends a Platinum middle stop.
- Live read, signed out, headless Chromium (WebKit not run): `/`, `/animations/wonders`,
  `/animations/particles` and `/rooms/general` answer 200 at 1280, 390 and 320 with no
  page errors and no sideways scroll.
- Known, not changed here: the Feedback lab button's sheen has never drawn; the shared
  button's own rule paints over it.
## 2026-11-12 — Three button flaws on the template's own pages (branch, not on main)

On `wt/tpl-button-flaws-1112`, for the design chief; found by the template chief on v220.
Design-system pin unchanged (`b57f8d91`); no migration.

- Home page, Enter App's ring: its middle colour was Platinum, the same as the dark main
  button, so it melted into the button at the right-hand corner. In dark the ring's
  middle now takes the theme's button mark colour (`--color-button-mark`, Tangerine);
  in light it stays Platinum against the Charcoal button. No new colour.
- Buttons lab `/animations/buttons`, per-site columns: the hand-copied colours are gone.
  Each column carries its site's brand (`data-brand`) and the page's script puts that
  brand's whole theme from the design system's `tokens.json` on it, in the theme the page
  shows, as the showcase does; anything a brand's theme leaves unset is cleared there.
  Techtree's Copy is now its real button, the secondary one in the design system's
  secondary panel (`rg-support-panel`), as on techtree.sh's home. The light behind each
  button is the brand's accent. Measured from computed colours, light then dark: Regents
  18.10 and 14.26:1, Autolaunch 2.82 and 5.83:1 (Tangerine is its brand fill; STYLE.md
  lets it stand under 3:1 on its light page), Techtree's Copy edge 6.99 and 6.67:1,
  Patchbay 7.07 and 7.75:1.
- Buttons lab, "Keyboard focus" example: it was a drawn rectangle. The page now repeats
  every stylesheet rule a button's keyboard focus answers to for the frozen example, so
  it wears the shared button's own ring and marks and cannot drift from them.
- New walk checks: `platform/test/browser/site_buttons.spec.ts` (four different brand
  buttons and their contrast, and the frozen focus equal to a real keyboard focus, light
  and dark) and one in `homepage.spec.ts` (Enter App's ring never takes the button's own
  colour, at rest and on hover). Each fails on the old code.

## 2026-11-12 — The buttons lab's frozen hover is the real one (branch, not on main)

Second commit on `wt/tpl-button-flaws-1112`, for the design chief. Design-system pin
unchanged (`b57f8d91`); no migration. Enter App's ring is left as the first commit set it.

- Buttons lab `/animations/buttons`, "Hover" examples: they drew a full outline of their
  own, which in dark was not the shared button's hover (its corner marks in the theme's
  mark colour), and on Autolaunch's Tangerine button vanished into the fill. The drawn
  outline and its held arrow nudge are gone. The page's one mirroring step now repeats
  every rule a button's hover answers to for the frozen hover, as it already did for
  keyboard focus, so both examples are the shared button's own paint. A list's selectors
  that name no state are no longer repeated with it. The arrow's nudge is a short motion
  that ends where it started, so a held hover shows the arrow at rest, as a real one does.
- The lab names Patchbay's address as patchbay.help (it said patchbay.sh).
- Walk check: in `platform/test/browser/site_buttons.spec.ts`, the frozen hover equals a
  button really hovered by a mouse, light and dark; on the phone, where nothing hovers,
  the frozen hover still differs from the frozen rest for every main button. It fails on
  the old code.

## 2026-11-12 — Released v223: three button flaws fixed

- `7f1d8749` (`wt/tpl-button-flaws-1112`, the design chief's) is v223 on
  template.regents.sh, switched at about 21:29Z with `scripts/deploy.sh`. No migration.
- Rollback: v222 (`eb4959c3`), image only.
- Full check exit 0 by the design chief on this exact commit: 137 script tests, 616
  browser walks with 5 skipped, 217 Elixir.
- Live read, signed out, headless Chromium (WebKit not run): `/`, `/animations/buttons`
  and `/rooms/general` answer 200 at 1280, 390 and 320 with no page errors and no
  sideways scroll. In dark the Enter App ring shows all round the button; in light the
  buttons lab's frozen Hover and Keyboard focus examples wear the real marks.
- Still open: Sean's decision 33 (the ring's gold and green stretch between Tangerine
  and Powder Blue stays as the oklch rule gives it).

## 2026-11-12 — Database load review, combined (branch, not on main)

Branch `tpl/stampede-all-1112`, from `origin/main` (`c9c83a90`): the database load
review's four lanes merged with plain merge commits, main (v223) merged in before the
fourth, and the chief's corrections (`/tmp/stampede-1112/build-integrate.md`). v224
released the first three lanes and the first corrections (`4d1a4d27`, next entry); the
polls lane and the second round (from `e65eebc5`) are not released. This entry replaces
the chat and polls lanes' own.

- **Measurements and connections** (`tpl/stampede-platform-1112`, `91bb7ed7`). Measurements
  that tell the site's limits apart: the wait for a connection and query time by table,
  refused checkouts, scheduler use, the queues and memory of hot processes, open pages and
  feeds, page and route times, and outside calls by service, every tag a value the site
  chooses. `/healthz` never waits for a connection: none free soon after a query succeeded
  is a busy, healthy site, and no answer since the machine started is down. Pages no
  longer ask for health when they open; the bottom bar says "Some things aren't
  answering" when one of the page's own reads fails. Saved errors are capped at 10 a
  minute per fault on each machine, and refused checkouts are counted, not saved. Pages
  and documents get a budget of 600 loads a minute per address. A stopping machine
  closes pages 125 a second over at most 20 seconds, and they come back spread out. Idle
  schedulers sleep (`rel/vm.args.eex`). Indexes for the daily prunes.
- **Rooms** (`tpl/stampede-rooms-1112`, `455f0433`). A message keeps its like count and
  version, moved in the like's own transaction, and the notice carries both, so open
  pages read nothing. Likes get an allowance, 120 a minute per person and 300 per
  address. Mentions stop early without an "@" and read the names people posted under in
  each room (`Rooms.Poster`). The write allowance is spent before the transaction opens.
  Presence works out arrivals and departures once; pages keep people in a stream and
  listen only when they show the panel. The room page keeps public maps and a keyset
  cursor, never records. The room counter counts only the rooms it may hold. Partial
  indexes on `agent_id` and `via_agent_id`; the agent feed reads direct messages by
  recipient.
- **Chat and label questions** (`tpl/stampede-chat-1112`, `dfdfc892`). A reply is saved
  twice, empty when it starts and whole when it ends, and its pieces are only broadcast;
  a page opened partway through shows "The assistant is writing…" until the whole reply
  arrives. The model reads the newest 50 messages. `:my_conversations` and
  `:for_conversation` are keyset paged, with Older chats and Older messages on the chat
  page. `:note_saved` reaches `Notes.Decision` `:request_label` as a job queued in the
  save's transaction, so a save never waits on the daily-question lock, and a save's own
  answer usually shows the label from before it. `AshTemplate.Chat.ActorPersister` is now
  `AshTemplate.Actors.Persister`.
- **Polls and lists** (`tpl/stampede-polls-1112`, `742697ad`). A poll keeps `votes_cast`
  and `tally` on its own row, added to by `:count_vote` in the vote's transaction, which
  also checks the poll is still open (`Poll.StillOpen`), so a vote racing a close is
  counted before it or refused whole; each choice's count is handed out only once the
  poll has closed. A vote is told on the poll's own topic (`AshTemplate.Polls.topic/1`)
  as a count; the site-wide topic hears only a start or an end, so other polls' counts
  in the sidebar move only then. The polls page reads its list and the shown poll once,
  applies notices without reading, keeps one timer for the next close and reads a
  closed poll's totals once at its close. Notes, direct messages and notifications are
  always read a page at a time, and their pages and the admins' messages keep only what
  they show; a new direct message rereads only its conversation; notes show 50 at a
  time (Older notes) and the notes API moves to `POST /api/v1/notes/list`, since a
  signed request takes no query string. Mark all read marks every notification in one
  statement and sends one notice. Skills: topics per subject and one-row rereads
  (ash-frontend), one notice a press, never optional keyset paging and the tally kept
  on the row (ash-backend), a page's own clock (elixir-stack).
- **Merging** (`20e53d4d`, `93914fd4`, `9ab23441`, main `e65eebc5`, polls `deb2ebf4`,
  main's v224 note `6cbf082f`). Text conflicts only: the security skill keeps both lanes'
  new rules; the ash-backend integrations reference makes the two listener rules one
  paragraph; the public-figures reference keeps the platform and polls rules; the docs
  and the command list carry one 13.0.0 entry with the notes list and the 429s; this
  file keeps both sides and this one entry. Design-system pin `5fbe2d40` unchanged. The
  compile-connected limit is 47, measured: one more than `c9c83a90` for the rooms lane's
  new resource; the polls lane adds none.
- **Corrections.**
  - A retried or cut-off reply job started a second reply, and because an unfinished
    reply counted as an answer, the job never ran again and the failure line never came:
    the page showed the assistant writing forever. A message now needs an answer until its
    reply is complete, every attempt and the failure line write the reply already
    started, and the job has a second attempt, so the next machine finishes a reply cut
    off when its machine stopped. The failure line now comes about 17 seconds later,
    after the second attempt (`e13229d6`).
  - The one-column `chat_conversations (human_account_id)` index is dropped,
    concurrently; the person-and-time index serves every read (`f4a5b007`).
  - A room post past the allowance answers 429 `too_many_requests` with `Retry-After`
    instead of 422 `invalid_message`, as a too-fast like does. The public OpenAPI document
    gains the likes' 429, and both documents move to 13.0.0 (`9e16805b`).
  - A room page read its agents in three more statements, even with no agent's message on
    it, and the picture's read took only each agent's id, so an agent's own message showed
    no squares (on main too). What a message shows of its agents is now read in the page's
    own query: two statements a page instead of six, and the squares show (`c407dca3`).
  - The Oban recipe no longer allows a checkpoint between a streamed answer's start and
    end, which the code never writes (`fe505f3b`).
  - Direct messages get an index on recipient and time, which the agent feed's catch-up
    reads by; its plan scans it (`2e4ba78d`).
  - A room's messages were already paged (Ash requires paging once a read has it) but took
    up to 250 a page; paging is now stated as required and a page is 50 at most, which
    every caller already asked for (`8d2a3509`).
  - The hosted `rooms_post` answered a post past the allowance with the field's words. The
    post action now names it `too_many_requests` with `retry_after`, which the tool
    answers in the rooms API's words and the HTTP route as its 429 (`e5bbff48`).
- **Migrations, in order.** `20261112191329` adds `polls.votes_cast` and `tally` with
  defaults and fills each poll with votes from the votes it has; votes are untouched
  (the polls lane rehearsed it on a local copy, rolled it back and ran it again).
  `20261112192041` adds `chat_conversations (human_account_id, inserted_at)`.
  `20261112192414` adds `room_messages.like_count` and `like_version` (0 by default) and
  the `room_posters` table, and fills both from what is saved: a message with likes gets
  its count, and each name a person posted under in a room becomes a poster row; nothing
  is removed or rewritten. `20261112192415` adds partial indexes on
  `room_messages.agent_id` and `via_agent_id`. `20261112192756` adds `session_authorities
  (updated_at)` and `20261112192800` `error_tracker_occurrences (inserted_at)`.
  `20261112213021` drops the one-column `chat_conversations` index. `20261112220112`
  adds `dm_messages (to_id, inserted_at)`. Every index is built or dropped concurrently.
- **For agents.** `info.version` is 13.0.0. The notes list is `POST /api/v1/notes/list`,
  50 a page with `after`, and `GET /api/v1/notes` is gone (regents-cli 1.10.25 still
  calls it). Room posts and likes past the allowance answer 429 `too_many_requests` with
  `Retry-After`, and the hosted `rooms_post` `too_many_requests` with `retry_after`. A
  reply has no text until it is whole; a save's label is asked for a moment after the
  save; pages and documents have their own budget of 600 a minute per address. The agent
  guide, the docs, the command list and the feature map say so.
- Tests: `health_busy_test.exs`, `saved_errors_test.exs`, `page_rate_limit_test.exs`,
  `read_test.exs`, `reconnect.test.ts`, `rooms/likes_test.exs`, `presence_test.exs`,
  `rooms/mentions_test.exs` (a room's history), `rooms/in_room_test.exs` (a message's
  agents), `notes/label_request_test.exs`, `chat/reply_test.exs` (a reply cut off and run
  again is one reply), `agents/signed_tools_test.exs` (posts and likes past the
  allowance; the notes list's pages), `mcp_agent_test.exs` (a post past the allowance),
  `polls/vote_notices_test.exs`, and the chat, likes, polls, notes and messages walks.
- Full check on the Mac at `34f4fb07`, exit 0: 13 script tests, style check clean, credo
  and Sobelow clean, compile-connected 47, codegen current, 141 TypeScript, 622 browser
  walks with 5 skipped, 239 Elixir (10 properties), required fixes (main's registry at
  `9535c6e5`), the command list and the newest-CLI check. WebKit not run. Main's v224
  note, merged after it, changes only this file.

## 2026-11-12 — Released v224: the database load review (rooms, assistant chat, measurement)

- `bb96c274` (merge of `tpl/stampede-all-1112`, `4d1a4d27`) is v224 on
  template.regents.sh, switched at about 22:07Z with `scripts/deploy.sh`. Sean's request
  of 12 Nov after the Stampede guides: fewer queries per action, no query on a receiver
  of a broadcast, at most one commit per action, no read that grows with history.
- Migrations, applied by the release (`/api/v1/health` answers `migrations_applied:
  true`): like count and version on `room_messages` (default 0, filled from the likes
  saved), new table `room_posters` (filled from the messages saved), concurrent indexes
  for chats by person and time, room messages by agent, the session prune and the
  saved-errors prune, and the covered one-column chat index dropped concurrently.
  Nothing existing removed or rewritten.
- Rollback: fix forward; the v223 image (`7f1d8749`) still runs on the new schema.
- Full check exit 0 by the chief on the merge: 141 script tests, 620 browser walks with
  5 skipped, 236 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run): `/`, `/rooms/general`,
  `/rooms/help`, `/polls` and `/animations/particles` answer 200 at 1280, 390 and 320
  with no page errors and no sideways scroll; the General room connects and the agent's
  message now shows its picture. No load was generated; the limits (429 with the wait)
  are proven by tests, not on live.
- Agent-visible: too-fast room posts (10 a minute per person, 30 per address) and likes
  (120 per person, 300 per address) answer 429 with the seconds to wait; pages and
  documents have a 600 a minute per address limit; a chat reply has no text until it is
  complete; a saved note's label arrives just after the save. API documents 13.0.0.
- Not in this release: polls and messages (`tpl/stampede-polls-1112`, being combined),
  Sean's decision 32 (ships as a: a person stays mentionable after deleting their
  messages).

## 2026-11-12 — Released v225: the database load review's fourth lane (polls and messages)

- `a8b9b355` (`tpl/stampede-all-1112`) is v225 on template.regents.sh, switched at about
  22:22Z with `scripts/deploy.sh`. With v224 this completes Sean's request of 12 Nov
  after the Stampede guides.
- Migrations, applied (`/api/v1/health` answers `migrations_applied: true`): `polls`
  gains `votes_cast` and `tally` (defaults, filled from the votes saved); a concurrent
  index on `dm_messages` by recipient and time. Nothing existing removed or rewritten.
- Rollback: fix forward; the v224 image (`bb96c274`) still runs on the new schema but
  would not keep the poll counts current.
- Full check exit 0 by the chief on this exact commit: 141 script tests, 622 browser
  walks with 5 skipped, 239 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run): `/`, `/polls`,
  `/rooms/general`, `/notes` and `/dms` answer 200 at 1280, 390 and 320 with no page
  errors and no sideways scroll. `GET /api/v1/notes` answers 404 and
  `POST /api/v1/notes/list` answers 401 signed out. No load generated; no vote cast on
  live.
- Agent-visible: `GET /api/v1/notes` removed, `POST /api/v1/notes/list` pages 50 with
  a cursor (regents-cli 1.10.25's `notes list` fails on the template until the next
  regents-cli; Sean's decision 34, shipped as a); the hosted `rooms_post` tool answers
  `too_many_requests` with `retry_after`; room message reads cap a page at 50.
- Left: the rooms list is still read unbounded (Sean's decision 26); leaving a message
  for the team too fast answers a generic 422.
## 2026-11-12 — The reading pages open inside the shell (branch, not on main)

Branch `tpl/reading-pages-1112`, for the ash-template chief, after the founder found
Keyfleet's footer links opening a page that looked nothing like the rest of the site.
No migration; design-system pin unchanged.

- `/about`, `/docs`, `/changelog`, `/agents`, `/agents/:agent`, `/privacy`, `/terms`
  and the build skills at `/skills` open inside the site's shell for a browser, signed
  out as well as signed in, as one shared reading view
  (`AshTemplateWeb.Components.Reading`): the document's own title, then its prose at
  about 70 characters a line, with code blocks and wide tables scrolling inside
  themselves on a phone. The shell's side menu lists the six documents under Help and
  marks the one open (an agent's guide marks Connect agent); the build skills sit in
  the Design list. The documents' wording is unchanged.
- The same addresses still answer `Accept: text/markdown` with Markdown, and
  `/agents.md`, `/llms.txt`, `/skill.md`, `/api/v1/about`, `/api/v1/docs` and the other
  machine reads are untouched. Titles, descriptions and canonical addresses still come
  from `AshTemplateWeb.PublicDocuments`.
- Closing the site leaves the reading pages and the build skills open, as it left
  privacy and terms; their own events stop with the rest, and the Agent Message form on
  `/agents` still takes a message.
- The bare document page is gone: `PublicPagesHTML`, `LegalController`, `LegalHTML`,
  `InformationNavigation`, `AgentMessageLive`, the `:public_documents` pipeline and the
  `public-document`, `legal-header`, `legal-home` and `legal-nav` styles. The reading
  pages now take the shell's own security headers and count as open live pages.
- The rule is in `skills/ash-frontend/SKILL.md` and
  `skills/regent-workflow/references/design-system.md`: every page a person can reach
  from the site's own links opens inside the site's shell.
- Checks: `platform/test/browser/reading.spec.ts` (each address in the shell signed
  out, with its whole document in the first answer, its Markdown twin, and the side
  menu's mark) and `platform/test/ash_template/site/launch_gate_test.exs` (each stays
  open, in the shell, with the site closed).

## 2026-11-12 — Released v226: the reading pages open inside the site

- `15ce5b94` (merge of `tpl/reading-pages-1112`, `edeaa49e`) is v226 on
  template.regents.sh, switched at about 22:32Z with `scripts/deploy.sh`. Sean, 12 Nov,
  of Keyfleet's footer: the links go "to a new page that looks nothing like the rest of
  the site ... make a more native view for these links". No migration.
- Rollback: v225 (`a8b9b355`), image only.
- Full check exit 0 by the chief on the merge: 141 script tests, 638 browser walks with
  5 skipped, 239 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run): `/about`, `/docs`,
  `/changelog`, `/agents`, `/privacy` and `/terms` answer 200 at 1280 light and 390
  dark, connected, inside the shell with the site's footer, no bare page, no page
  errors, no sideways scroll; the document text is in the first response. Each answers
  `Accept: text/markdown` with the same document as before; `/agents.md`, `/llms.txt`
  and `/api/v1/about` answer 200. `/` and `/rooms/general` unchanged.
- Open: Sean's decision 35 (short headings); shipped with the documents' own titles.
## 2026-11-12 — Cells lab (branch, not on main)

On `wt/tpl-cells-1112`, for the design chief. Design-system pin unchanged (`5fbe2d40`);
no migration.

- New lab page `/animations/cells`: the shared Cells meter with its moving half drawn on
  the GPU. Six Regent holders (Treasury, Liquidity, Team, Community, Rewards, Reserve)
  out of 100M; Count and Stop, Add, Narrow and Wide, a slider and a Remove button for
  each holder. Everything lives in the page's own state; nothing runs on a server timer.
- The meter's cells twinkle slowly and now and then one glints. Cells a holder gains
  come in white-hot and cool into its colour in under half a second; while counting,
  the total's leading cell stays white-hot. Cells a holder loses break off as sparks
  that drift up and fade, its cut edge flashes, and the runs after it close up. Every
  move ends in under a second and a change part-way through starts from what is on
  screen. A run that only moves along and rounds to a cell more or less does so
  quietly, with no sparks and no heat.
- The picture's first frame matches the still meter exactly: at 390 and 1280, light and
  dark, no cell-edge pixel differs. It reads its colours from the page and follows a
  theme change. With less motion, forced colours or no WebGPU the still meter stays and
  nothing is drawn; it stops drawing off screen and in a hidden tab.
- Frame times on a 2x screen, at 390 and 1280, with the processor at full speed and
  slowed four times: no missed frames, the GPU's time a frame 0.7 to 1.6 ms (worst 3.6
  ms while changing, slowed), no long tasks.
- Sparks stay inside the bar: the meter's drawing surface is exactly the bar, so they
  cannot rise over the status line as in Sean's film.
- Checks: `platform/assets/test/cells_meter.test.ts` (columns, rounding, the moving
  picture) and the walk `platform/test/browser/cells.spec.ts`.

## 2026-11-12 — Released v227: the Cells moving picture

- `1f84891a` (the design chief's `wt/tpl-cells-1112`, level with main before release, so
  main fast-forwarded) is v227 on template.regents.sh, switched at about 22:43Z with
  `scripts/deploy.sh`. One new lab page, `/animations/cells`, listed on `/animations`
  and `/design`. No migration, no sign-in change.
- Rollback: v226 (`15ce5b94`), image only.
- Full check exit 0 by the chief on the exact commit: 150 script tests, 651 browser
  walks with 5 skipped, 239 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run): `/animations/cells`,
  `/animations`, `/` and `/rooms/general` answer 200 at 1280, 390 and 320 with no page
  errors and no sideways scroll; `/animations` links the new page. The picture itself
  is the design chief's to read.

## 2026-11-12 — regents-cli 1.10.26 (branch `tpl/cli-1-10-26-1112`, not on main)

- regents-cli moves from `8b3240b6` (1.10.25) to `2e4a571c` (1.10.26), which reached PyPI
  on 12 Nov 23:27Z, so the newest-SIWA gate refused main. The Makefile pin, the install
  lines in `llms.md`, `agents.md` and `cli/COMMANDS.md`, the agent guide (release, source
  commit `2e4a571c2d09d5d5a3503aaae551c84f6a152a3b` and wheel SHA256
  `bc71dd5d8ddbba9eac00c5af453e19367623fdca217132e0b19f9907fd048253`, which the downloaded
  wheel matches), `capabilities.json`'s `cli.release` and `cli/README.md` move together.
- 1.10.26 pins this site at `1f84891a`: its `commands.json`, `openapi.json` and
  `api-contract.openapiv3.yaml` are byte for byte main's. So it carries `feed` (with
  `--wake`) and the paged `notes list` (`POST /api/v1/notes/list`, `--after`), which every
  earlier release calls at the removed `GET /api/v1/notes`. `getFeed` moves from
  `cli_pending` to `cli_release` 1.10.26 and `listMyNotes` from 1.10.16 to 1.10.26; the
  "(next release)" marks leave `cli/COMMANDS.md` and `docs/agent-parity.md`, G12 is closed
  on the CLI, and the feature map's G12 row keeps only hosted MCP and WebMCP.
- The agent guide no longer says the next release brings `activity mark-read`, the `chat`
  commands (both in 1.10.25) or `regents browser --site` (in 1.10.23), nor that `feed`
  waits for one.
- 1.10.26's own entry point, given this list, shows `feed` with `--wake` and without
  `--phase`, `notes list` with `--after`, `activity mark-read`, `chat send` and
  `regents browser --site`.
## 2026-11-12 — A page reads the sign-in once per answer (branch, not on main)

Branch `tpl/signin-repeats-1112`, for the ash-template chief, after the database load
review found one page load checking the same sign-in twice at the same instant. It
touches sign-in, so it waits for Sean's named go. No migration; no change to what a
check decides, to cookies, session rows, lifetimes, the launch gate, Privy or the shared
libraries.

- The first render takes the account its own request's plug has just read
  (`PrivySessionController.enforce_authority/1`) from the conn, through `assign_new`,
  instead of reading the session row and account again.
- The `handle_params` LiveView calls straight after the connected mount, for the address
  the page opened on, takes the mount's read instead of reading again. Every later
  navigation, every press, and every message or result once the sign-in's lifetime has
  run out still reads the session again, as before, in the same order.
- Queries counted for a signed-in visit to `/rooms/general`: the first answer 12 to 9
  (sign-in checks 2 to 1), the connected page 12 to 9 (2 to 1), a navigation 4 and a
  press 3, unchanged (1 check each). A reader who never signed in but holds a session
  row: 5 to 4 on the first answer. Every page sent, signed in, signed out, never signed
  in and revoked, is the same as before, first answer and connected.
- The rule is in `skills/ash-security/references/component-session-check.md`.
- Checks: `platform/test/ash_template_web/session_checks_test.exs` (a connected shell
  page: each answer reads once, a sign-in revoked before connecting, or after, is
  refused as the page connects, at the next navigation and at the next press, which
  changes nothing). It fails on the old code (two reads), and with the navigation or
  the press check removed.

## 2026-11-13 — Released v228: command line 1.10.26, and the sign-in read once per answer

- `21b8786a` (merge of `tpl/signin-repeats-1112`, `daa14ec6`, onto
  `tpl/cli-1-10-26-1112`, `99550484`) is v228 on template.regents.sh, switched at about
  00:19Z on 13 Nov with `scripts/deploy.sh`. No migration.
- Sign-in, under Sean's named go "23 a" (12 Nov): the two same-instant repeat checks on
  a page load are gone; one file, `platform/lib/ash_template_web/live/session.ex`. What
  a check decides is unchanged, and every later navigation and every press still checks.
- regents-cli 1.10.26 was published on 12 Nov and the newest-release gate failed on main
  until this landed.
- Rollback: v227 (`1f84891a`), image only.
- Full check by the chief on the exact commit: the first run failed one test,
  `visit_lines_test.exs:14` (1,500 visit lines within one second took 4.7 s) while
  several other full checks ran on the machine (suite 127 s against the usual 43 s); the
  second run on the same commit exit 0: 150 script tests, 651 browser walks with 5
  skipped, 244 Elixir (10 properties). Load was not proven as the cause; the test times
  a machine-dependent thing and is to be rewritten.
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/rooms/general`, `/docs` and `/polls` answer 200 at 1280, 390 and 320 with no page
  errors and no sideways scroll; `/admin/errors` answers 404 signed out; `/agents.md`
  names 1.10.26; health 200. The signed-in path is proven by tests, and by Sean's own
  sign-in when he next uses it.
- Known flaky: the phone account-menu walk on the Agents page ("content 641px wider
  than the screen") failed then passed for three workers on 12 Nov; cause not found.
## 2026-11-12 — The room list, 50 at a time (branch, not on main)

Branch `tpl/room-list-limit-1112`, from `origin/main` (`5375a9d3`), for the chief
(`/tmp/stampede-1112/build-roomlist.md`). Sean's decision: limit the room list to 50.

- **The list.** Every reader of the rooms goes through `Room` `:list`: keyset pages of
  50, always paged, the most recently active first (`last_active_at`, then `slug`). A
  post moves its room in the post's own transaction (`Message.MarkRoomActive` runs
  `Room` `:mark_active`, an atomic update that never moves the time back), and once it
  commits the room is published as `"active"` with `Room.public/1`. Only a post moves
  a room. The room counter and the live figures page now hold the most recently active
  rooms, as many as the counter has keys.
- **The page.** The sidebar reads the first page once, when the room page opens, into
  a stream, and More reads the next; the page keeps only the cursor, `more?` and the
  room on top. A room opened beyond the pages shown joins the end of the list, marked,
  and moves to its place when More reaches it. A room started or posted in goes to the
  top from the notice alone: no page that receives it reads anything. One new
  sentence, when the list or More fails: "The rooms couldn’t be loaded. Refresh the
  page to try again." The More row is a shared sidebar style (`.shell-sidebar__more`).
- **Migrations.** `20261112230808_rooms_last_active` adds `rooms.last_active_at` (not
  null, defaulting to now, so no row is rewritten) and then, in the same transaction
  under a 5-second lock limit, sets each room once to the later of when it was started
  and its newest saved message: one update of each room's own row, messages untouched.
  `20261112230809_rooms_last_active_1` builds the `(last_active_at, slug)` index
  concurrently.
- **Agents.** The OpenAPI documents move to 14.0.0. `GET /api/v1/rooms` answers 50 a
  page with `pagination` (`has_more`, `next_cursor`), takes `?after=`, and answers 422
  `invalid_cursor` and 503 `rooms_unavailable`. `rooms list` gains `--after`
  (`cli/commands.json`, `cli/COMMANDS.md`) and the `rooms_list` browser tool gains
  `after`. The invalid-cursor hint now ends "or leave it out for the first page", for a
  room's messages too.
- **Measured** on a scratch database with 20,000 rooms: the first page 0.06 ms and the
  second 0.04 ms through the new index; page 201 1.6 ms, since the keyset filter walks
  past the rooms before the cursor; a post's move 0.1 ms by the room's key.
- Checks: `platform/test/ash_template/rooms/room_list_test.exs` and
  `platform/test/ash_template_web/room_list_page_test.exs`. Looked at by hand in headless
  Chromium at 1280 light and dark and 390: 50 rooms plus the open one marked at the end,
  More under them; after More, every room once, the open one in its place, More gone.
- Full check on `af49f2ea`: style, 150 script tests, 651 browser walks with 5 skipped,
  246 Elixir (10 properties), required fixes and the command description pass. The last
  gate, `check-siwa-latest`, fails as it does on main today: regents-cli 1.10.26 came out
  and every install line still names 1.10.25. In the first run the phone account-menu walk
  timed out once under load; alone it passed 6 of 6, and the second run passed it.

## 2026-11-13 — Released v229: the room list shows 50, with More

- `12ef221e` (merge of `tpl/room-list-limit-1112`, `6cd23f78`) is v229 on
  template.regents.sh, switched at about 00:30Z on 13 Nov with `scripts/deploy.sh`.
  Sean, 12 Nov: "Limit the room list to 50: yes." This was the one list left unbounded
  after the database load review.
- Migrations, applied (`/api/v1/health` answers `migrations_applied: true`):
  `rooms.last_active_at` added with a default and each room's own row set once to the
  later of its start and its newest message; a concurrent index on
  `(last_active_at, slug)`. The template has two rooms. Messages untouched.
- Rollback: fix forward; the v228 image (`21b8786a`) still runs on the new schema but
  would not keep `last_active_at` current.
- Full check exit 0 by the chief on the exact commit: 150 script tests, 651 browser
  walks with 5 skipped, 251 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run): `/`, `/rooms/general`,
  `/rooms/help` and `/polls` answer 200 at 1280, 390 and 320 with no page errors and no
  sideways scroll. `GET /api/v1/rooms` answers 200 with 2 rooms and
  `pagination: {has_more: false, next_cursor: null}`; a bad cursor answers 422. More was
  not exercised on live (fewer than 50 rooms); it is proven by tests.
- Agent-visible: API documents 14.0.0; the rooms read is paged (`?after=`, `has_more`,
  `next_cursor`, 422 `invalid_cursor`, 503 `rooms_unavailable`); regents-cli 1.10.26's
  `rooms list` reads the first page only until it learns `--after`.
## 2026-11-12 — The template signs in through the shared Privy package (branch, not on main)

Branch `tpl/privy-shared-1112`. The template stops carrying its own copies of the
Privy sign-in pieces and uses elixir-utils' `regent_privy` instead, as a hard cutover:
no alias modules, no second path. Sign-in is protected, so this is built and checked
on the branch only; releasing it is the founder's decision.

- Pin: `@elixir_utils_ref` moves from `240e938` to `0eee6be3` (elixir-utils branch
  `eu/privy-on-pin-1112`), which is the old pin plus only the shared sign-in pieces
  (no `RegentPrivy.Users`, no `req`, no G1). It is not on elixir-utils main. Only the
  15 elixir-utils lines of `mix.lock` change.
- The template's own token pair reader, `lib/ash_template_web/privy_proof.ex`, is
  deleted. The sign-in step (`PrivySessionController`) and the notes routes read the
  pair with `RegentPrivy.Proof.pair/1`.
- Security policies: `sign_in` and `showcase` add the list every Regent site shares,
  `RegentPrivy.ContentSecurityPolicy.sign_in/0`, in place of the template's own
  `@sign_in`. All four served policies (reading, sign_in, showcase, errors) are
  byte-for-byte the same before and after, in the test and dev builds.
- `/admin/errors` and `/admin/messages`: `AshTemplateWeb.ErrorsAdmin` is now the
  template's `RegentPrivy.Owners` module. `owners/0` reads `:admins`, and `signed_in/1`
  and `still_signed_in/1` read the session rows through `SessionAuthority`. The router's
  `:errors_admin` pipeline and both pages' `on_mount` go through `RegentPrivy.Owners`;
  `ErrorsAdmin` keeps the nonce policy plug and an `:admin` hook that hands the
  messages page its admin actor. Anyone but an admin still gets the not-found page.
  Stricter than before: an open page now re-checks the sign-in and the admin list on
  messages and background results too (the team page reads through `start_async`),
  not only on navigation and presses. New: a refused, signed-in non-admin's Privy id
  is logged at info level (accepted by the template's chief).
- Browser: `privy_bridge.tsx` imports `readPrivyPair`, `privyPairHeaders` and
  `privyLoginFailure` from the shared file and deletes its own copies; nothing else in
  it or in `auth_lazy.ts` changes. `mix regent_privy.assets` copies that file in
  `assets.build`, `assets.deploy` and `precommit`, and `/assets/vendor/regent_privy/`
  is ignored. The release image makes it with `mix assets.deploy`; it never takes the
  local copy.
- Tests: `test/ash_template_web/errors_admin_test.exs` (an admin gets in; signed out
  and a non-admin find no page on both pages; a sign-in that ends while a page is open
  is sent away on the next press) and `assets/test/privy_sign_in.test.ts` (the shared
  reader hands over both tokens or nothing, and stops once stale; the bridge names
  Privy's failures through the shared helper).
- Check, on this change replayed onto main at v219 (`7dcf9aa5`): `make check` from the
  repository root is green: the style check, 13 report script tests, 130 script tests
  in 18 files, the browser walk (579 passed, 5 skipped for screen size, 584 in all),
  220 server tests (210 tests, 10 properties), required fixes (every shared library,
  `regent_privy` included, carries its fixes; the pin need not be on elixir-utils
  main), `cli/commands.json` and siwa-latest.
- Not proved: a real Privy sign-in. The bridge's own call into the shared reader is
  proved by the typecheck, not by a run (the browser walk replaces the bridge).
- Docs: `docs/feature-map.md`, `platform/README.md` and `platform/AGENTS.md`.

## 2026-11-12 — The shared Privy sign-in move, brought up to main (branch, not on main)

Branch `tpl/privy-shared-main-1112`: `tpl/privy-shared-1112` (built on v219) merged
into `tpl/signin-repeats-1112` (v227 plus one sign-in read per answer). Sign-in is
protected; releasing it is the founder's decision.

- Conflicts, all text: this file and `docs/feature-map.md` keep both sides, main's
  first; `platform/README.md` keeps main's reading-profile row and the shared
  sign-in row; the router keeps main's removal of the `:public_documents` pipeline
  (the reading pages moved into the shell) and the admin comment naming
  `RegentPrivy.Owners`; `mix.lock` takes elixir-utils `0eee6be3` and design-system
  `5fbe2d40`.
- Main's newer code needed nothing more: nothing still names the deleted reader;
  the reading pages and the launch gate's open pages are served under the `sign_in`
  policy, which now takes Privy's sources from the shared list; the route handoff
  and the API documents are unchanged. No migration.
- Every page group that loads a person (the shell, the showcase, its catalog and
  the wallet lab) still reads the sign-in on the request before its first render, as
  the one-read-per-answer change needs. The admin pages use the shared owners check,
  which reads the sign-in on the request and again as the page connects.
- Check: `make check` passes everything but `check-siwa-latest` (regents-cli 1.10.26
  is out; fixed on its own branch): 13 report script tests, the style check, 154
  script tests in 21 files, the browser walk (651 passed, 5 skipped for screen size),
  247 server tests (237 tests, 10 properties), required fixes, `cli/commands.json`.
- Local browser drive on a walk-mode server, the Privy bridge replaced by the walk's
  stand-in: signed out, the shell and reading pages show no person and the admin
  pages are not found; signed in, the person shows on first render, connected and
  after moving inside the live page; the admin errors page opens under its nonce
  and the team page connects; a signed-in non-admin finds neither; after signing
  out from another tab, open shell pages reload signed out and the open team page
  drops its messages and reloads to not found. Not run: a real Privy sign-in, and a
  revocation with no disconnect in a browser (the server test covers it).

## 2026-11-13 — Released v230: the template on the shared sign-in pieces

- `9f90f648` (merge of `tpl/privy-shared-main-1112`, `cb4855c6`) is v230 on
  template.regents.sh, switched at about 00:45Z on 13 Nov with `scripts/deploy.sh`,
  under Sean's named go "22 a" (12 Nov). No migration.
- The template's own token reader is gone for `RegentPrivy.Proof`; `/admin/errors` and
  `/admin/messages` are kept by `RegentPrivy.Owners` reading
  `AshTemplateWeb.ErrorsAdmin`; the content security policy uses the shared sign-in
  list. elixir-utils pin `240e938` to `0eee6be3` (the old pin plus only the shared
  sign-in folder).
- Rollback: v229 (`12ef221e`), image only.
- Full check exit 0 by the chief on the exact commit: 154 script tests, 651 browser
  walks with 5 skipped, 254 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/rooms/general`, `/notes` and `/docs` answer 200 at 1280, 390 and 320 with no page
  errors and no sideways scroll; `/admin/errors` and `/admin/messages` answer 404;
  health 200; the content security policy header names the Privy and wallet hosts.
- Not proven on live: a real Privy sign-in through the shared token reader, and the
  admin pages as an admin. Sean opens both.
## 2026-11-12 — Cells sparks rise above the bar (branch, not on main)

On `wt/tpl-cells-sparks-1112`, from `wt/tpl-cells-1112`, for the design chief. No
migration.

- Design-system pin `5fbe2d40` to `a6d5af43` (`platform/mix.exs`, `platform/mix.lock`;
  nothing else in the lock moves). With it the Cells meter's drawing surface reaches
  `--rg-cells-headroom` (48px, one bar high) above the bar, over the note line; the
  still meter is unchanged.
- The moving meter draws its cells that far down, on the still cells' own pixels, and
  leaves the room above the bar empty: at rest and while counting no pixel above the
  bar changes (measured at 390 and 1280, light and dark).
- A holder's lost cells now rise as sparks out of the bar and over the note line, as in
  Sean's film, and each goes out before it has risen nineteen twentieths of the room,
  so none reaches its top; each lasts about half a second and all are gone within a
  second of the press. This replaces the
  "Sparks stay inside the bar" line of the Cells lab entry.
- The first frame still matches the still meter: no pixel differs in light at 390 and
  1280; in dark the dim empty cells differ by one colour level, the same pixels and
  count as before this change.
- Frame times on a 2x screen at 390 and 1280: no missed frames at full speed; with the
  processor slowed four times, about one run in four misses a single frame about a
  tenth of a second after a Remove press, as often as before this change. Timed on the
  GPU round the meter's own two drawing passes, a frame takes 0.03 to 0.06 ms
  (0.19 ms at most).
- Checks: `platform/assets/test/cells_meter.test.ts` (sparks rise into the room and go
  out before its top, for rooms of 24, 48 and 96 px) and the walk
  `platform/test/browser/cells.spec.ts` (a removed holder's sparks show above the bar,
  and a second later the room is as it was).

## 2026-11-12 — Cells: the dim cells match exactly, and brighter sparks (branch, not on main)

On `wt/tpl-cells-sparks-1112`, for the design chief. No migration.

- The first frame now matches the still meter over every pixel of the meter, dim empty
  cells included: no pixel differs at 390 and 1280, light and dark. Before, in dark,
  8,496 pixels of the bar at 390 and 28,674 at 1280 were one colour level off, and at
  390 in light 36 pixels on a Tangerine edge. This replaces the "in dark the dim empty
  cells differ by one colour level" line of the entry above.
- The cause was how the moving meter worked out the dim colour. The page multiplies
  the dim cells' colour by their exact opacity, 14%, and rounds once; the meter rounded
  the opacity to 36/255 first, so one channel came out a level high. It now asks the
  browser for the colour already multiplied by its opacity, and for that opacity, as
  the page works them out (`platform/assets/js/hooks/cells_meter.ts`).
- `barHeight` in `platform/assets/js/cells_meter/layout.ts`, used by nothing in the
  app, is gone, with the one test line that used it.
- Sparks read at a glance: each breaks off in the theme's own text colour, Platinum in
  dark and near-black in light, as the white-hot specks in Sean's film do, cools into
  its holder's colour and fades evenly instead of fast at first. No glow or blur. Each
  still lasts 0.3 to 0.55 s; in frames 75 ms apart after a Remove press at 1280 in dark,
  no spark shows from about 0.77 s.
- Checks: `platform/assets/test/cells_meter.test.ts` and the walk
  `platform/test/browser/cells.spec.ts`; the handover and the sparks pictured by hand in
  headless Chromium with WebGPU.

## 2026-11-12 — Tangerine and Powder Blue meet through a neutral (branch, not on main)

On `wt/tpl-cells-sparks-1112`, for the design chief. No migration.

- Sean's decision of 12 Nov: colours far apart on the wheel blend through a neutral,
  not through gold and green. Design-system pin `a6d5af43` to `324d40ec`
  (`platform/mix.exs`, `platform/mix.lock`; nothing else in the lock moves), which adds
  the rule to STYLE.md "Gradients" and nothing else. This settles the gold and green
  left by the oklch change in v222.
- The Enter App ring on the home page (`platform/assets/css/pages/home.css`): a neutral
  between each Tangerine and Powder Blue, at 12.5%, 37.5%, 62.5% and 87.5%, from
  `--rl-cta-neutral`, set beside `--rl-cta-mid` the same way: Platinum in light, the
  muted text colour in dark, where the button itself is Platinum. The middle stop is
  unchanged.
- The Fractal still on `/animations/wonders` (`platform/assets/css/pages/wonders.css`):
  Platinum at 20% between Powder Blue, now to 16%, and Tangerine, now from 24%, a
  little fainter than both, so it reads as a soft pale band and not a bright line.
- Every template stylesheet searched: these were the only two blends straight between
  Tangerine and Powder Blue. The Kaleidoscope still alternates the two in hard-edged
  slices with no blend between them, and stays.
- Pictures before and after, light and dark, 390 and 1280, the ring at rest, on hover
  and with keyboard focus, and the Fractal. The ring sampled along its length, 514
  pixels a view: in dark, which is all the home page shows, no pixel has a hue between
  60 and 170 degrees (before, 300 did, gold and green). In light, seen only by forcing
  the theme, the Tangerine to Platinum stretch passes light orange to cream: 50 pixels
  in that range keep any colour, the strongest a light orange (244, 153, 68), and none
  is gold or green to the eye. The Fractal's gold and green rings are gone.
- Checks: the home page walk `platform/test/browser/homepage.spec.ts` (the ring never
  takes the button's own colour) and `make check-style`.

## 2026-11-13 — Released v231: the neutral blend and Cells sparks

- `9b6eced2` (the design chief's branch `wt/tpl-cells-sparks-1112`, a fast-forward of
  main from `284ce1cb`) is v231 on template.regents.sh, switched at about 01:14Z on
  13 Nov with `scripts/deploy.sh`. No migration, no sign-in code, no Elixir beyond the
  pin.
- Sean's decision 33 b: the Enter App ring and the Fractal still pass through a brand
  neutral between Tangerine and Powder Blue (Platinum in light, `--color-fg-muted` in
  dark), with no gold or green on the way. Cells: sparks rise above the bar into the
  taller canvas; the dim cells in dark are exact. Design-system pin `5fbe2d40` to
  `324d40ec`.
- Rollback: v230 (`9f90f648`), image only.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser
  walks with 5 skipped, 254 Elixir.
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/animations/wonders`, `/animations/cells` and `/rooms/general` answer 200 at 1280,
  390 and 320 with no page errors and no sideways scroll. The look itself (the colours
  of the ring and the still, the sparks) is the design chief's read.

## 2026-11-12 — Three follow-ups: mentions, the Docs heading, the team message wait (branch, not on main)

On `tpl/followups-1112`, Sean's decisions of 12 Nov ("do your recommended for all").

- A person whose last message in a room goes is mentioned by nobody there until they
  post in it again. A message goes two ways, and both take the person off the room's
  posters inside the same delete, in one statement that runs only when no message of
  theirs is left in the room (`AshTemplate.Rooms.Message.ForgetPoster` on `:destroy`, the
  person's or their paired agent's own delete, and `:remove`, the operator's): every name
  they posted under there goes. Nothing is hidden or deleted softly; an edit or a mute
  keeps the message. Migration `20261112233734_room_messages_author_index.exs` adds one
  index on `room_messages` (room and author, people only), built concurrently, for that
  check: on 50,000 messages in one room it reads 6 pages instead of 863. Existing rows
  are untouched, so someone who deleted every message in a room before this change
  stays listed there until they next post there and delete it. Checks:
  `platform/test/ash_template/rooms/mentions_test.exs` and
  `platform/test/ash_template_web/room_delete_test.exs` (an open room page that hears the
  delete reads nothing).
- The developer documentation's page at `/docs` is headed Docs, as its menu link already
  said, and its tab reads "Docs · Ash Template". Its Markdown, served at the same address,
  keeps its own title, and every other reading page keeps its document's title. Check:
  `platform/test/browser/reading.spec.ts`.
- A message for the team past the allowance, 10 an hour for an agent (its person's, once
  paired) or 30 from one address, answers like a too-fast room post: 429
  `too_many_requests` with the seconds to wait in `Retry-After` over HTTP and as
  `retry_after` from the hosted tool `messages_leave`, instead of 422 `invalid_message`.
  The browser tool already passes any 429's wait on. A person past it is still told on
  the message box, in the room message box's words. Both OpenAPI documents move to
  15.0.0, with the change listed in `/docs` and `cli/COMMANDS.md`. Checks:
  `platform/test/ash_template/messages/leave_test.exs` and
  `platform/test/ash_template_web/messages_api_test.exs`.
- Merged main at v228 (`05ed696a`, command line 1.10.26), then at `12ef221e` (the room
  list, 50 at a time): text conflicts only, in this file, the command list's Changes and
  the docs' breaking changes, both sides kept; then at `a679d3fe` (v229), `9f90f648`
  (the shared sign-in pieces) and `284ce1cb` (v230's note), this file only. Both lanes
  moved the OpenAPI documents to 14.0.0; v229 carries the room list's 14.0.0, so the
  team message's 429 moves them to 15.0.0, its own entry in the docs and the command
  list.

## 2026-11-13 — Released v232: the small follow-ups and Cells category colours

- `4f1628f1` (merge of `tpl/followups-1112`, `8ef98a8f`, with the design-system pin
  move) is v232 on template.regents.sh, switched at about 01:27Z on 13 Nov with
  `scripts/deploy.sh`. The live build names commit `4f1628f` and the live API document
  says 15.0.0.
- A person leaves a room's mention list with their last message there, deleted or
  removed; the reading pages' "Docs" heading; an agent leaving a team message past its
  allowance is answered 429 `too_many_requests` with `Retry-After` instead of 422
  `invalid_message`. Design-system pin `324d40ec` to `9f20103e` (Cells category
  colours).
- Migration: `20261112233734`, an index on `room_messages (room, human_account_id)`,
  built concurrently with the lock off.
- Rollback: v231 (`9b6eced2`), image only; the index may stay.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser
  walks with 5 skipped, 257 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/docs`, `/animations/cells` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll.
- Not proven on live: the 429 answer itself (it would take eleven real team messages)
  and a mention after a last message is deleted; both are covered by tests.
## 2026-11-12 — Text search on trigram indexes

On `tpl/text-search-1112`, for the template chief, after Sean's go "24 a" (pg_trgm on the
shared production database).

- Room message search across every room, room search by name and a person's note search
  run as `ILIKE '%…%'` on a trigram index instead of `lower(column) LIKE` over the whole
  table. The words are a `:ci_string` argument, so Ash's `contains` escapes `%`, `_` and `\`.
- Under three letters a search finds nothing and sends no query, the same on every surface:
  the search box, `POST /api/v1/rooms/search` and `POST /api/v1/notes/search`, the
  `rooms_search` and `notes_search` browser tools and `rooms search` and `notes search`.
  One or two letters answer an empty list, and a single letter no longer answers 422. The
  OpenAPI documents move to 16.0.0, after the room list's 14.0.0 and the follow-ups' 15.0.0.
- Migrations: `20261112234817` runs `CREATE EXTENSION IF NOT EXISTS "pg_trgm" WITH SCHEMA
  public`, which changes nothing where pg_trgm is already on; `20261113010509` builds four
  GIN indexes concurrently, on `room_messages.body`, `rooms.name`, `notes.title` and
  `notes.body`, each naming `public.gin_trgm_ops`. No row changes. Both sort after the
  room list's and the follow-ups' migrations (`20261112230808` to `20261112233734`) and
  touch none of their columns; the index migration and its snapshots were generated again
  on top of theirs after merging `tpl/followups-1112` (`8ef98a8f`).
- Production already has pg_trgm 1.6 in `public` (the chief read the add-on list on the
  host, read only), so the first migration changes nothing there and nothing is switched on.
- Local plans, 60,000 generated messages and 20,000 notes: a word in three messages 85 ms
  to 0.03 ms (1,290 pages read to 25); a word in none 95 ms to 0.01 ms; a word in a third of
  all messages 42 ms to 17 ms, still reading every matching row; the notes of a person with
  5,000 of them 18 ms to 0.07 ms; rooms 0.4 ms to 0.02 ms.
- Checks: `platform/test/ash_template/text_search_test.exs`. Full check on `45e9f394`
  (merged with `tpl/followups-1112` at `8ef98a8f`) exit 0: 13 report tests, 154 script
  tests, 651 browser walks with 5 skipped, 261 Elixir (10 properties).

## 2026-11-13 — Released v233: text search with an index

- `588ed4ef` (merge of `tpl/text-search-1112`, `013f6152`) is v233 on
  template.regents.sh, switched at about 01:37Z on 13 Nov with `scripts/deploy.sh`,
  under Sean's named go "24 a" (12 Nov). The live build names commit `588ed4e` and the
  live API document says 16.0.0.
- Search over notes, room messages and room names runs as ILIKE on trigram indexes;
  under three letters finds nothing and runs no query.
- Migrations: `20261112234817` asks for pg_trgm in `public`, which production already
  had (1.6), so it changed nothing; `20261113010509` builds four indexes on the
  template's own tables, concurrently with the lock off. The release finished with
  exit 0, which it does only when its database step succeeds; the indexes themselves
  were not read back on production (that would be a production command).
- Rollback: v232 (`4f1628f1`), image only; the indexes and the add-on may stay.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser
  walks with 5 skipped, 261 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/docs`, `/animations/cells` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll.
- Not proven on live: a search itself (it needs a sign-in). Sean tries one.

## 2026-11-12 — Three unreliable tests (branch, not on main)

Branch `tpl/test-health-1113`, from `origin/main` (`12ef221e`), for the ash-template chief
(`/tmp/stampede-1112/build-test-health.md`). Tests and the `ash-testing` skill only, which
the site publishes with its next release; nothing else the site does changes.

- **Rows left in the test database.** Four race tests need separate connections that
  really commit (`rooms/likes_test.exs`, `rooms/operation_key_test.exs`,
  `notes/label_request_test.exs`, `points/first_agent_note_test.exs`) and kept what they
  wrote: each full run added 30 accounts, 30 wallet snapshots, 20 agents and pairings,
  27 notes, 37 jobs and 8 Points ledgers, among 15 tables; a full run without those four
  files left nothing. Every run reuses the test database, and
  `points/start_awards_test.exs` works through every account in it: with 2,317 accounts
  it took 10.5 s here, 1.5 s on a clean database (one of those seconds is its own wait),
  and ran out of its 60 s elsewhere.
- **The cure.** `AshTemplate.RealCommits` (`platform/test/support/real_commits.ex`)
  empties the test database, keeping only the rows migrations put there: every
  `schema_migrations`, the two rooms a site opens with, the sign-in scopes,
  ErrorTracker's version and when Points coverage starts. `test_helper.exs` empties it
  before every run, so whatever an earlier run left, a stopped one included, is gone
  first; the race tests call `start/0`, which turns the sandbox off for the test and
  empties the database when it ends. Points keeps wallet snapshots final and pairings on
  record, so the tables are truncated together, and the accounts, which a kept room
  refers to, are deleted. It takes 51 ms on a clean database and 260 ms on one with
  2,317 accounts. It runs only through the sandbox pool, which only the test
  configuration sets, naming the local `ash_template*_test` database alone: with
  `DATABASE_URL` pointed at another host the test configuration still names it, and
  `mix test` in development stops at the sandbox before emptying anything. The likes
  test's message deletion and the label test's job cancelling are gone. The Points test
  still runs the real start-awards job, which reads every account by design; it now
  finds only its own.
- **The first cure, sent back.** It emptied only the tables that were empty when a race
  test began. On a database already holding one cancelled job, the jobs table was left
  alone, the race's five waiting jobs stayed, and the next run's drain of the default
  queue ran six (the chief's check, seed 252026). Reproduced here the same way; on that
  database seed 252026 now passes and leaves the fresh database's rows.
- **A test that timed the machine.** `visit_lines_test.exs` asserted 1,500 visit lines
  in under a second; with the machine loaded it took 5.5 s and failed. The second is
  the visit handler's window (2,000 lines a second, 2,000 waiting). The crowd's writers
  now all start and then write together, so the lines reach the handler as one burst,
  and the test asserts every line written once and every writer done, not the time.
  On Erlang's default limits it still fails (2 and 7 of 1,500 kept). It never touches
  the database, so the leftover rows did not slow it.
- **The phone account-menu walk.** "content 641px wider than the screen" came from
  measuring the Agents page the instant Manage opened it, before its stylesheet had
  arrived: the unstyled account button is 1,023 px wide. Holding the stylesheet back
  1.5 s fails the old walk 3 of 3 with exactly 641 px. No person sees that state, since
  the browser draws nothing until the stylesheet arrives: every drawn frame of the
  Agents page and the agent guide, at 390 and 320 wide with the browser slowed six
  times, fit the screen. `watch` in `platform/test/browser/support/person.ts` now
  measures a page once it has loaded; the held-back walk passes 3 of 3.
- **The room delete test, found on the way.** `room_delete_test.exs`, from main's
  follow-ups, read the room page straight after the delete and failed about once in 27
  runs, in a full check and alone: the page hands the notice on to its messages with
  `send_update`, a second message to itself, and the test's read could be answered
  first. The test now waits for the page (`:sys.get_state/1`) before it reads: 10 of 16
  batches of 25 failed before, 416 runs in a row pass after.
- `skills/ash-testing/SKILL.md` gains three rules: a test leaves no rows behind, a test
  never times the machine, a browser walk or a LiveView test waits on a condition.
- Checks on `1f716487` (main `4875b400` merged in), each on my own scratch test database,
  each passing: style, 155 script tests, 653 browser walks with 5 skipped, 261 Elixir
  (10 properties), required fixes and the command description. Twice in a row on a
  database polluted first with 2,317 leftover accounts and their snapshots, five jobs
  waiting in the default queue and one cancelled; once more after a run killed outright
  in a race test, which left 8 accounts, agents and pairings, a room message and its
  poster. Every one of the 54 tables matched a fresh database after each. Seed 252026
  passes on a polluted database and leaves it fresh.
## 2026-11-13 — The theme switch's sun and moon in grains (branch, not on main)

Sean on the particles lab: "is good", and "make them look good for light - dark
switches". The switch's sun and moon are now drawn by the particle field.

- The switch is a flat, square track and knob. Over the knob's way the server draws
  Lucide's moon, filled, and Lucide's sun with its disc filled and heavier rays; once
  the browser can, the same pictures are drawn in grains in the same place, so nothing
  moves when the grains take over. A press flies the grains from one to the other in
  about 330 ms while the knob glides; a second press mid-flight turns them round; keys
  turn it at once. The theme changes on the press and never waits for the grains.
- The knob is the theme's ink, so the lit sun (Tangerine on Charcoal, 5.8:1) and the
  moon (the page colour on Platinum, 15.2:1) stand clear in both themes; on the cream
  page Tangerine alone is under 3:1. Flat ink, no glow; only the lab asks for glow.
- The grain count follows the canvas, 0.7 grains a device pixel up to the lab's
  80,000: the switch's 72 by 48 canvas holds 2,419 grains at 1x and 9,677 at 2x, each
  grain 1.1 and 1.7 device pixels across. A small field flies faster and with fewer
  strays, so the switch's flight stays short and clean.
- Every field on a page shares one GPU device; each frees what it made when it goes.
  Nothing is drawn while idle. Less motion, forced colours or no WebGPU keep the
  server's drawing and the plain control.
- Measured on /polls in headless Chrome on this Mac, 2x, the bottom bar's switch
  (old switch in brackets): no frame in ten idle seconds (none); 29 to 35 frames a
  flight (12 to 13); GPU time a frame in flight 0.4 ms median at full speed and up to
  1.4 ms with the processor slowed four times (0.5 to 1.5 ms), its first frame up to
  17 ms, 40 ms slowed (7.6 ms); script time added to the page's load 9 to 10 ms at
  full speed, 36 to 55 ms slowed (4 to 10 ms).
- Removed: the glass knob, its light strip, the swarm of square blocks, their
  renderer, shader, pixel lists and tests, and dragging the knob (a press, Enter or
  Space turns it). The knob travels three quarters of its width everywhere, so the
  account menu's switch is 2 px narrower and the phone bar's 2 px wider.
- The lab's field reads its colours on the page itself, so a theme colour written
  with `light-dark()` now resolves to the theme showing.

## 2026-11-13 — Released v234: the particle light and dark switch

- `9baea786` (merge of the design chief's `wt/tpl-particle-switch-1112`, `ad0af68f`,
  on main `2439879b`) is v234 on template.regents.sh, switched at about 02:35Z on
  13 Nov with `scripts/deploy.sh`. The live build names commit `9baea78`. No
  migration, no sign-in code, no API change, no pin change.
- The switch's moon and sun are drawn by the particle field; a press flies the grains
  across while the theme changes on the press; the old switch picture
  (`platform/assets/js/theme_switch/`) and its five tests are deleted; the knob is no
  longer dragged (press, Enter or Space).
- Rollback: v233 (`588ed4ef`), image only.
- Full check exit 0 by the chief on the exact commit: 122 script tests, 661 browser
  walks with 5 skipped, 261 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/docs`, `/animations/cells` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll; `/docs` and `/rooms/general` carry the new
  switch's moon and sun and no old canvas. The look and the flight are the design
  chief's read.

## 2026-11-13 — The Points page: what is earned, what is left, and the seasons

- `/account/points` now shows every listed action's Points at all times, with one
  line under To do saying where Points stands: "Points hasn’t started.", "Points
  starts 1 Dec 2026.", "Season 2 of 3 · 18 days left" or "The last season has
  ended." It replaces "Earning hasn’t opened yet."
- Before the start, each start action the account already has (its account, a linked
  X, GitHub or Farcaster account, a paired agent) is ticked as "Added at the start".
  Each start adapter answers this for one account with `held/2`, from the same tables
  its `existing/2` reads for the start.
- The Bonus card lists every season: its dates (none before a start is set), what was
  earned in it once it began, and the NFT bonus added at its end, in the words the
  page used for each period's bonus. Its tip says Points runs in three seasons of 30
  days. The number lives in `config :ash_template, :points_seasons` and is read by
  `AshTemplate.Points.Seasons`; seasons are the library's 30-day periods.
- The page and the agent read one action, `AshTemplate.Points.my_points/1`
  (`AshTemplate.Points.Standing`, for the person or their paired agent).
- `GET /api/v1/account/points` answers `seasons` in place of `period_bonuses`, each
  `to_do` item gains `at_start` and always carries its `points`, and `note` is gone.
  The OpenAPI documents move to 17.0.0; listed in the docs' breaking changes,
  `cli/COMMANDS.md` and the public changelog.
- No migration, no change to the shared library or the design system. `starts_at`
  stays unset and `approved_rules` empty. The compile link limit in `mix precommit`
  moves to 48: the Points domain lists one more resource.

## 2026-11-13 — Released v235: the Points page shows seasons and what is left

- `f1da0078` (merge of `tpl/points-page-1113`, `ab3412d8`, on main `e1dad10f`) is v235
  on template.regents.sh, switched at about 03:46Z on 13 Nov with `scripts/deploy.sh`.
  The live build names commit `f1da007` and the live API document says 17.0.0. No
  migration, no sign-in code.
- Account Points lists every approved action with its Points, the three 30-day
  seasons (dates once a start is set, the one running, days left, earned in each, the
  NFT bonus at each end) and, before the start, what the start adds for what the
  person already has. The agent's Points answer carries the same. The season count is
  one setting, `:points_seasons`.
- No rule is approved and no start is set (`approved_rules: []`, `starts_at: nil`), so
  on live the page lists no action yet: it says Points has not started beside the
  three seasons. Approving rules for display is Sean's decision.
- Rollback: v234 (`9baea786`), image only.
- Full check exit 0 by the chief on the exact commit: 122 script tests, 661 browser
  walks with 5 skipped, 268 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/docs`, `/account/points` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll. The page signed in was read on a local run
  only (pictures by the worker); Sean opens it on live.

## 2026-11-13 — The light and dark switch goes back to its earlier picture

- Sean, 13 Nov, after seeing the grains switch on regents.sh: "revert this toggle
  change". This reverts the merge `9baea786` (v234): the switch is again the one of v233,
  with its knob, light strip and square blocks, and dragging the knob works again.
- Back as they were: `platform/assets/js/theme_switch/` and its five tests,
  `hooks/theme_switch.ts`, `components/theme_switch.css`, the switch rules in `shell.css`,
  `theme_toggle` in `shell.ex`, `theme_switch.spec.ts`. The particle field
  (`particle_field/`, its hook and component, the lab page) is also as it was at v233; the
  lab at `/animations/particles` is unchanged on screen.
- The rollout `2026-11-13-particle-theme-switch.md` is withdrawn; no site takes it.
- No migration, no sign-in change, no API change, no design-system pin change.

## 2026-11-13 — Released v236: the particle switch reverted

- `7d6de3a6` (the design chief's `wt/tpl-switch-revert-1113`, a revert of merge
  `9baea786`, fast-forward of main `819a519e`) is v236 on template.regents.sh, switched
  at about 04:10Z on 13 Nov with `scripts/deploy.sh`, from Sean's words of 13 Nov to
  the design chief ("revert this toggle change"). No migration, no sign-in code, no API
  change, no pin change.
- The light and dark switch, the particle field, its lab, their tests and three skills
  documents are byte-identical to before v234 (`2439879b`), checked by the chief file
  by file; dragging the knob is back. The Points page of v235 is untouched.
- Rollback: v235 (`f1da0078`), image only.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser
  walks with 5 skipped, 268 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/docs`, `/account/points` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll; `/docs` and `/rooms/general` carry the old
  switch's canvas and no particle moon or sun.

## 2026-11-13 — The five start actions are approved; Points has no start yet

- From Sean's decision of 13 Nov: the template approves the five start actions in
  `platform/config/config.exs` (`account.activated`, `social.x`, `social.github`,
  `social.farcaster`, `agent.activated`). The Points page and the agent's Points answer
  now list them with their Points and mark what the account already has.
- No start time is set, so nothing earns and no Points are recorded. Until a start, a
  new sign-up, social link or pairing leaves one refusal note in the shared Points
  records; it blocks nothing later.
- `template.first_agent_note` stays unapproved. No migration, no sign-in change, no API
  shape change, no pin change.

## 2026-11-13 — Released v237: the five start actions approved

- `8452b57b` is v237 on template.regents.sh, switched at about 06:09Z on 13 Nov with
  `scripts/deploy.sh`, from Sean's decision of 13 Nov. No migration, no sign-in code, no
  API shape change, no pin change. No start time is set; nothing earns.
- Rollback: v236 (`7d6de3a6`), image only.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser
  walks with 5 skipped, 268 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/docs`, `/account/points` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll. The signed-in list was read locally before the
  release, not on live.

## 2026-11-13 — An open page without its client key loads again instead of failing

- A connected page whose signed token lacks the client key (a page drawn before the
  site put the key in the token) now takes one full request for the same page, in
  `AshTemplateWeb.Live.Session` and `AshTemplateWeb.Live.OpenPages`
  (`Session.render_again/2`). Both read the key by matching, so the session is never
  part of an error's text.
- Sites that copied these two files take the same change. No migration, no API change,
  no pin change; what a sign-in check decides is unchanged.

## 2026-11-13 — Released v238: an open page without its client key loads again

- `bfe0ba46` is v238 on template.regents.sh, switched on 13 Nov with
  `scripts/deploy.sh`, a crash fix from the Sentinel chief's report of the same day. No
  migration, no API change, no pin change; what a sign-in check decides is unchanged.
- Rollback: v237 (`8452b57b`), image only.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser
  walks with 5 skipped, 270 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/docs`, `/account/points` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll.

## 2026-11-13 — The admin pages answer anyone else as a missing page does

- For anyone but the site's admins, `/admin/errors` and `/admin/messages` now answer
  exactly as a missing page does, in every format a request asks for: the router's
  `:errors_admin` pipeline checks the admin first, then the page's formats, forgery
  check and headers.
- Sites take the same order in their router. No migration, no API change.

## 2026-11-13 — Agents not paired with a person share a part of the feed places

- An agent's live feed (`GET /api/v1/feed`) still opens at most 200 to a machine
  (`max_open`); of those, agents not paired with a person hold at most 20
  (`max_unpaired`, config/config.exs). Past either, the open answers 503 `feed_full`,
  as before. `AshTemplateWeb.FeedController` registers each feed with whether its agent
  is paired and counts both from the same registry.
- The command list, the API documents (no version change: wording only), the README
  and the live-feed skill reference say so. Sites take the controller, the setting and
  the wording. No migration.

## 2026-11-13 — A development server on the remote database runs no jobs and listens locally

- With the remote database set (`ASH_TEMPLATE_DATABASE_CLUSTER_ID` and
  `ASH_TEMPLATE_DATABASE_CLUSTER_NAME`), `config/runtime.exs` gives Oban
  `queues: false, plugins: false`: the machine runs no job queue, no cron, no pruner and
  no lifeline, and leads nothing, so the serving machines alone run the site's jobs. The
  development server starts only while every listener is on 127.0.0.1.
- `AshTemplate.Application.oban/1` builds Oban's settings with AshOban's sweeps and
  asks AshOban for every trigger's queue except on a machine that runs none.
  `AshTemplate.DatabaseConfig.remote?/1` says whether the remote database is set.
- The README's settings table and the elixir-stack Oban reference say so. Sites take
  the three files. No migration, no API change; serving machines are unchanged.

## 2026-11-13 — Every request with a token spends its address's 600 before its body is read

- `/mcp`: the endpoint now counts a request that carries a token against its address's
  ceiling of 600 a minute (`mcp_connected_address`) before reading its body, as it counts
  one with no token against the address's 120 (`mcp_address`). A checked token then spends
  its account's 120 (`mcp`); one that isn't this site's spends the address's 120 as well,
  so its refusal lists both budgets in `RateLimit-Policy`.
- `AshTemplateWeb.Plugs.McpAgent.limit_address/1`; the OAuth reference and the feature
  map say so. Sites take the plug. No migration; the figures are unchanged.

## 2026-11-13 — The signed payment is kept out of request logs

- `config :phoenix, :filter_parameters` names `payment`, the field an agent's pin
  request carries its signed payment in (`AshTemplateWeb.PairedAgentController`), in
  place of `payment_signature`, which no request sends. Phoenix matches on part of a
  name, so every field whose name holds `payment` is logged as `[FILTERED]`.
- Sites take the same line. No migration, no API change.

## 2026-11-13 — `mix setup` installs packages without their install scripts

- `mix setup` runs `npm ci --ignore-scripts`, as the release image's install already
  does (`platform/Dockerfile`), so no package's own script runs on a developer's machine.
  The asset build, the type check, the script tests and the browser walk need none of
  them.
- Sites take the same alias in `platform/mix.exs`. No migration, no API change.

## 2026-11-13 — A note's webhook pauses for an hour at most

- When the notes webhook's address answers 429, the job still pauses for the seconds
  `Retry-After` names, now an hour at most (`AshTemplate.Notes.Webhook`, in the
  `:send_webhook` action's change). A longer pause fails that try like any other failed
  post, so the job retries on its own schedule and, after its five tries, is recorded as
  failed on the note.
- The README's settings table, the feature map and the generic features list say so.
  Sites take the change. No migration, no API change.

## 2026-11-13 — The label job and the mention listener run as narrowly as they need

- A label question's job reads the note it asks about as the system actor
  (`AshTemplate.Notes.Decision.AskJev`), through a `Notes.Note` read policy that admits
  the system actor alone.
- `Activity.Notification` `:notify_mentions` admits only the rooms' `:message_posted`
  signal (`signal_in`), so it runs as that signal's listener and nothing calls it
  directly. A listener runs as whoever emitted the signal, which is why it is not a
  system-actor check.
- The `ash-signals` skill teaches the same for every bookkeeping listener, Points'
  included. Sites take the change. No migration, no API change.

## 2026-11-13 — Released v239: eight hardening changes

- `f926345f` (`tpl/security-batch-1113` without its last commit, a fast-forward of main
  `36686250`) is v239 on template.regents.sh, switched on 13 Nov with
  `scripts/deploy.sh`. No migration, no sign-in decision changed, no pin change; API
  17.0.0 unchanged.
- The branch's last commit (`3e2571e5`, the production cluster read from a setting) is
  not taken: the code keeps naming the one database it admits.
- Rollback: v238 (`bfe0ba46`), image only.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser
  walks with 5 skipped, 279 Elixir (10 properties).
- Live read, signed out, headless Chromium (WebKit not run; nobody's sign-in used): `/`,
  `/docs`, `/account/points` and `/rooms/general` answer 200 at 1280, 390 and 320 with
  no page errors and no sideways scroll.

## 2026-11-13 — The hosted server's sign-in hint names the site

- Wherever the template tells an agent to sign its hosted MCP calls with `regents mcp`, it
  now writes the whole command, `regents mcp --site <this site's name>`, from the one name
  in `platform/config/config.exs`: the refusal hints in `AshTemplateWeb.Plugs.McpAgent`
  (`agent_auth_required`, `connection_required`, `delegated_access_not_enabled`), the
  server's instructions in the router and the MCP tab of the agent message.
- Sites take the same three lines; a site with its own wording for an unsigned request can
  drop it for this one. No refusal code, status or API version changes.

## 2026-11-13 — Released v240: the sign-in hint names the site

- `c16bfd15` is v240 on template.regents.sh, switched on 13 Nov with `scripts/deploy.sh`.
  No migration, no sign-in decision changed, no pin change; API 17.0.0 unchanged.
- Rollback: v239 (`f926345f`), image only.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser walks
  with 5 skipped, 279 Elixir (10 properties).
- Live read, signed out, nobody's sign-in used: `/`, `/docs`, `/account/points` and
  `/rooms/general` answer 200; a request to `/mcp` with no signature answers 401 with the
  hint carrying `regents mcp --site template`.
## 2026-11-13 — The Points board, ten stored totals (branch, not on main)

Branch `tpl/points-board-1112`, for the chief (`/tmp/stampede-1112/build-points-board.md`).
Sean's decision "Rebuild the Points leaderboard": yes, on a side branch; applying it
needs his own named go.

- **Library.** elixir-utils pin `0eee6be3` to `f5452442` (branch
  `eu/points-board-on-privy-pin-1113`: `0eee6be3` plus only the Points change; sites
  still on `240e938` take the same change as `99a068bd`, `eu/points-board-on-pin-1112`).
  Each Points account stores its total (`regent_points.accounts.balance_micro`), moved
  by every entry and period bonus in the write's own transaction. The board reads the
  ten highest from an index on it; a reader's place is `place` in their summary, one
  count of the accounts above them. The board no longer carries every positive total,
  and `RegentPoints.Leaderboard.place/2` is gone.
- **The page and the agent's answer.** `PointsEntries.board/3` takes the reader's
  summary: a listed reader's place is their own row's; below the ten it is the
  summary's place and total. A place below the ten follows the reader's own reads
  (opening the page, their own Points changing), not others passing them. The
  `points_board` reading holds ten rows, about 48 KB at most, and its limit drops from
  131,072 to 65,536 bytes. The agent answer's shape is unchanged.
- **Shared migrations**, applied once by `/app/bin/migrate-shared` from the first
  release that carries them, under Sean's go. `20261112234336_account_balance` adds the
  column (default 0, no table rewrite) and fills it from the ledger in the same
  transaction, holding the accounts table for the fill (3.8 s locally at 100,000
  accounts and a million entries). `20261112234337_account_balance_1` builds
  `(balance_micro DESC, id)` concurrently, outside the ledger's migration lock. No
  ledger row changes; the way back drops the column and the index.
- **Measured** locally: the old board read took 148 s at 100,000 accounts after one
  period bonus (19.7 s at 20,000), past the 15-second limit; the new one 0.05 ms, and
  the place of the lowest of 100,000 accounts 9 ms. The read-only
  `/tmp/stampede-1112/points/totals.sql` printed the same accounts, sum and ten rows
  (shared places included) before and after a rehearsal on 20,000 accounts through
  `RegentPoints.Migrator`, with 0 accounts differing.
- Check: `make check` exit 0 on `03ebf29e`: 13 report script tests, the style check,
  155 script tests in 21 files, the browser walk (653 passed, 5 skipped for screen
  size), 257 server tests (247 tests, 10 properties), required fixes,
  `cli/commands.json`, newest regents-cli. elixir-utils Points: 25 passed (1 property)
  and no missing generated migration on each of the three branches.

## 2026-11-13 — Released v241: the Points board reads ten stored totals

- `a38fd362` (the Points board branch joined with main) is v241 on template.regents.sh,
  switched on 13 Nov with `scripts/deploy.sh`. elixir-utils pin `0eee6be3` to `f5452442`;
  API 17.0.0 unchanged.
- Two shared changes, applied at 16:42:09Z with `/app/bin/migrate-shared` from the new
  image on a one-off machine that removed itself, before the switch (the founder's go for
  this item): `regent_points 20261112234336` (`accounts.balance_micro`, added and filled)
  and `regent_points 20261112234337` (`accounts_balance_micro_id_index`, built
  concurrently). `/app/bin/pending-migrations` from the same image named exactly these two
  first.
- Totals, read-only, before (16:30Z) and after (16:43Z): 0 accounts, 0 entries, 0 period
  bonuses both times; ledger sum 0 and stored sum 0; 0 accounts differing; the new index
  valid.
- Rollback: v240 (`c16bfd15`) image. The column and index stay; older code ignores them.
- Full check exit 0 by the chief on the exact commit: 155 script tests, 653 browser walks
  with 5 skipped, 282 Elixir (10 properties).
- Live read, signed out, nobody's sign-in used: `/`, `/docs`, `/account/points` and
  `/rooms/general` answer 200.

## 2026-11-13 — Renamed to Uplift Factory

- Renamed the Ash Template placeholder to Uplift Factory (`uplift_factory`, `UpliftFactory`,
  `uplift-factory`, `UPLIFT_FACTORY_`) with `scripts/init.sh`, which removed itself,
  the template's reports on Regent's sites and its daily jobs' instructions.

## 2026-11-13 — Factory phase one: the Skill check

- The factory's records: projects (kind, spend cap, workspace folder), jobs whose
  state follows the chain (AshStateMachine), steps run as background jobs through
  AshOban on the `factory` queue, and the files each step left, with sha256 and size.
  Only operators and the machine reach them. Migration `20261113172802_add_factory`.
- Each tool runs from its own pinned uv environment under `runners/`, offline, as an
  operating-system process (MuonTrap) that is stopped at its time limit or when its job
  stops, and sees only `PATH`, `HOME` and the settings its step names.
- A step that costs money starts only within its project's spend cap, which starts at
  nothing. No step costs money yet.
- The Skills line's intake runs end to end: `mix uplift_factory.skill_check <project>
  <folder>` copies a Skill into the project's workspace (`UPLIFT_FACTORY_WORKSPACES`,
  outside git), runs NVIDIA SkillEvaluator 0.9.0's offline quality check and keeps its
  report, with paths relative to the workspace, and its findings. Public samples under
  `samples/skills/`; the end-to-end test runs with `mix test --include skill_evaluator`.
- The README and AGENTS.md describe the factory, its chain, its libraries and what runs;
  `docs/factory-plan.md` is folded into them and removed.

## 2026-11-13 — Factory phase two: agreed success and the Skill's baseline

- A person agrees what success means for a Skill job once its check has run: a short
  statement, a folder of tasks (copied into the job's workspace), the pass bar and who
  agreed, with the time. Recording it moves the job to `baseline` and queues the baseline
  step in the same transaction; once recorded it never changes. Migration
  `20261113182916_agree_job_success`.
- The baseline step runs each task once without the Skill and once with it, through Prime
  Intellect's Verifiers 0.4.1 (pinned in `runners/skill_baseline/`) against
  `nemotron-3-nano:4b` served by Ollama on the same machine: no key, no cost. It keeps both
  scores and each task's result on the step, the report and every message as artifacts, and
  moves the job to `awaiting_improvement`. Without Ollama or its model it fails naming what
  is missing. Chosen over SkillEvaluator's `evaluate`, which runs a coding agent in Docker
  through Harbor and asks for a provider's key.
- Every tool runs inside macOS's sandbox: no network, or only this machine's own addresses
  for a step that talks to Ollama.
- Each kind of step is one module (`Step.Kind`); `Step.Run` runs them all.
- `mix uplift_factory.agree <job> <tasks> --statement … --pass-bar … --agreed-by …` records
  the agreement, waits for the baseline and prints both scores and the report. Public
  sample tasks under `samples/tasks/hello-world/`; the end-to-end test runs with
  `mix test --include ollama`.

## 2026-11-13 — Factory phase three: the Skill's improvement, final test and report

- The Skills line runs end to end, free and with no key, on `nemotron-3-nano:4b` served
  by Ollama on the same machine: agreement, baseline, improvement, final test, report.
  Once success is agreed the job moves itself on: each step, once it has run, moves the
  job to `improvement`, `final_test` and then `reported`, queuing the next step in the
  same transaction. `awaiting_improvement` is gone.
- The agreement names two task folders: the learning tasks, which the improvement may
  learn from, and the unseen tasks, kept for the final test; no prompt may be in both.
  They are copied to `intake/learning-tasks` and `intake/unseen-tasks`. The pass bar is
  now the share of the unseen tasks the Skill must solve.
- The baseline measures both sets without the Skill and with it, and reports them apart.
  Every measurement now runs with the model's thinking on, at most 4096 tokens per reply,
  temperature 0, the same in every arm. `runners/skill_baseline/` is now
  `runners/skill_measure/` (`measure.py`), shared by the baseline and the final test.
- The improvement step runs one round of Microsoft's SkillOpt (pinned in
  `runners/skill_improvement/` to main at 45f65ca, as the 0.2.0 release leaves out the
  prompts its optimiser reads) on the learning tasks alone, with at most four edits,
  keeping an edit only when it solves more of them. The candidate Skill is written into
  the step's folder; the original is never changed. Its inputs and the tool's arguments
  never name the unseen tasks.
- The final test measures the original and the candidate on the unseen tasks and writes
  the customer's report, `report.md`: the agreement, the baseline, the improvement, the
  final scores, whether the pass bar was met, the versions, and a plain reading, "no
  improvement" included.
- `mix uplift_factory.agree <job> --learning-tasks … --unseen-tasks … --statement …
  --pass-bar … --agreed-by …` prints each step's results as it finishes, then the
  verdict and the report's path.
- The `hello-world` sample is replaced by `samples/skills/release-slug` and its learning
  and unseen tasks; the end-to-end test (`chain_test.exs`) runs with
  `mix test --include ollama`.
- A tool's printed output is kept with paths inside the workspace made relative to it.
- `mix ash.migrate` keeps its record of run migrations in `uplift_factory_app`, beside the
  tables, as the release and the local setup do; before, it read an empty record in
  `public` and stopped on a table that already existed.

## 2026-11-13 — Factory phase four: repeats and a difference tested against chance

- The agreement records `repeats`, how many times each task is asked in every
  measurement, the same in every arm (`--repeats`, 3 when not given). `Success` now holds
  only what every line agrees (statement, pass bar, repeats, who agreed and when); a Skill
  job's task folders are `skill_tasks` (`SkillTasks`: `learning`, `unseen`). Migration
  `20261113195344_agree_skill_tasks_and_repeats`.
- Measurements sample as the model's makers publish it to (temperature 1, top p 0.95),
  so the repeats show how much a score moves by chance; SkillOpt stays at temperature 0.
  Scores are solved attempts: "12 of 30 attempts (40.0%)". The pass bar is the share of the
  attempts at the unseen tasks the candidate must solve.
- Each measurement compares its arms on each task set with the Cochran-Mantel-Haenszel
  test, each task its own stratum (McNemar's test with one repeat), p from the Python
  standard library's `statistics.NormalDist`; p of 0.05 or more is within chance. The
  baseline's and the final test's summaries carry `comparisons`, and each task's result is
  how many of its attempts each arm solved. The report and `mix uplift_factory.agree` say
  plainly when the candidate's difference from the original is within chance, and the
  report has a Method section.
- `runners/skill_measure/` is now `runners/measure/` (`uplift-factory-measure`): the one-reply
  harness is its own module (`one_reply.py`), and `measure.py` reports per-arm solved
  attempts, the settings with the repeats, and the comparisons.

## 2026-11-13 — Factory phase four: the report command

- `mix uplift_factory.report <job>` prints, for a reported job, where its report and its
  candidate Skill are (full paths in the workspace), the agreement, the final test's
  solved attempts, whether the difference is within chance, and the pass bar. It reads
  records only and starts nothing but the database connection; a job not yet reported is
  refused.

## 2026-11-13 — Factory phase four: the Evals line's first chain

- An eval project's job runs end to end, free and with no key: intake, agreement, build,
  baseline, report. Its states are `intake`, `awaiting_success`, `build`, `eval_baseline`
  and `reported`, beside the Skill line's, on the same engine.
- `Job` actions are per line: `:open` is now `:open_skill` and `:open_eval`, `:agree` is
  now `:agree_skill` and `:agree_eval`; new `:finish_build` and `:finish_eval_baseline`.
  `Job.SkillIntake` is now `Job.Material`, which takes the line's kind; `Job.Line` keeps
  each agreement to its own line's jobs. The domain's `open_job` and `agree` are now
  `open_skill`, `open_eval`, `agree_skill` and `agree_eval`.
- The intake step (`:case_check`, `runners/eval_build/check.py`) copies the material in
  and checks it offline: shape, whitespace around answers, duplicate or contradicting
  prompts, at least ten usable cases. An eval's success is agreed only on usable cases
  (`Job.UsableCases`).
- The build step (`:eval_build`, `runners/eval_build/build.py`) packages the cases as a
  Verifiers 0.4.1 environment, `<project>-eval`, in the documented package shape, scored
  by exact match with no judge model; runs Verifiers' model-free validation on every case
  and builds the wheel with Hatchling 1.33.0. Nothing is published.
- The baseline step (`:eval_baseline`) runs that package through `runners/measure` with
  the agreed repeats against the local model, and writes the customer's report: the work,
  the agreed pass, the suite and its scoring, the baseline, the cases that did not always
  pass with one reply each, and the versions.
- `mix uplift_factory.eval_check <project> <folder>` opens the job and prints the check;
  `mix uplift_factory.agree` takes an eval job's agreement (no task folders) and prints its
  build and baseline; `mix uplift_factory.report` prints an eval job's report, package and
  wheel.
- Public sample `samples/evals/support-triage/`. Tests: `eval_job_test.exs`;
  `case_check_test.exs` with `mix test --include eval_build`; `eval_chain_test.exs` with
  `mix test --include ollama`.
- Not done: prime-rl's full evaluation (it needs an NVIDIA GPU), the one command that
  reruns the suite, Harbor, and Hub publishing.

## 2026-11-13 — Factory phase five: eval review and rerun, the Environments line's intake

- An eval's cases are reviewed between its agreement and its build. `agree_eval` now
  leaves the job in the new `awaiting_review` state; `review_cases` records a `Review`
  (who, when, optional notes, rejected case ids, each one of the intake's cases, with at
  least ten left) and queues the build. The build leaves the rejected cases out
  (`build.py --reject`) and the report gains a Review section listing them.
  `mix uplift_factory.agree` stops at the review; `mix uplift_factory.review` records it
  and prints the build and baseline.
- `mix uplift_factory.rerun <job> [--model <name>]` measures a reported eval's package
  again as a new `eval_rerun` step with its own files, through Verifiers 0.4.1's own run
  command (`vf-run`, `runners/measure/rerun.py`), and prints its score beside the
  baseline with the chance test and both models' weights. The job is `rerun` while it
  runs and `reported` again afterwards, whether the step ran or failed. `measure.py`'s
  `p_value` now takes per-task solved and asked counts.
- The Environments line's first steps: `open_environment` copies a Skill or repository
  folder in (refused first when it holds a file whose name says it keeps a secret) and
  runs the source check (`:source_check`, `runners/environment_check/source.py`);
  `agree_environment` records a `Coverage` (statement, task count, sound bar, repeats,
  who agreed) and leaves the job in `awaiting_tasks`; `supply_tasks` copies an operator's
  Harbor tasks into `intake/tasks-<n>` and runs the task check (`:task_check`, Harbor
  0.24.0's own loader, `runners/environment_check/tasks.py`), which moves the job to
  `awaiting_soundness` or back to `awaiting_tasks`. New commands
  `mix uplift_factory.environment_check` and `mix uplift_factory.supply_tasks`;
  `mix uplift_factory.agree` takes `--task-count` and `--sound-bar` for an environment job.
- Public sample `samples/environments/csv-dedupe/`: a Skill and three Harbor tasks.
  Tests: `environment_job_test.exs`; `environment_chain_test.exs` with
  `mix test --include environment_check`; the eval tests cover the review and the rerun.
- Not done: task generation (Skill2Env needs a Codex login, the internet and Linux;
  Repo2RLEnv starts its containers on Docker's default network), and the soundness
  check, baseline and report (Docker is refused inside the factory's sandbox). Still not
  done from before: prime-rl's full evaluation and Hub publishing.

## 2026-11-13 — A failed step's reason in one line

- A step that fails on its last attempt keeps a short, plain reason in `summary.error`:
  the first line of each error the attempt gave, which for a step that wrote no report
  is the tool's last line, and otherwise the error's own message (`Step.Fail`). The
  whole error, with its bread crumbs and stack trace, is no longer stored; it stays in
  the server's log. Steps that already failed keep what they stored.
- The Skill check gives the tool's last line when it writes no report, as every other
  step does, instead of a sentence of its own.
- `job_test.exs` checks that a failed step's reason is its tool's last line.

## 2026-11-13 — Why the Environments line's soundness check still does not run

- Checked against Harbor 0.24.0's source whether its own Docker runner can keep every
  container it starts off the network, the condition for letting the factory's sandbox
  reach Docker Desktop's socket (`~/.docker/run/docker.sock`, from `docker context
  inspect`). It cannot: for a `no-network` task it runs a probe container on Docker's
  default network, then a firewalling helper container on the run's own network that
  the task's container shares, with DNS and ICMP let through, and pulls either image
  when it is missing; a task's own image, unless prebuilt, is built with its network
  on. Harbor turns a container's network off (`network_mode: none`) only on its hosted
  providers. Harbor 0.25.0 and its main branch are the same.
- So no network rule for containers is added, the sandbox is not widened, and the
  soundness check, the baseline and the report are not built; an environment job still
  stops in `awaiting_soundness`. The README's "What does not run" and AGENTS.md say
  exactly why.

## 2026-11-13 — Environments line: soundness, baseline and report, every container with no network

- This replaces the entry above that said the soundness check could not run. Harbor's
  trials now run through Harbor's own plug-in point for environments
  (`EnvironmentConfig.import_path`), in `runners/environment_check/no_network_docker.py`:
  Harbor 0.24.0's local Docker environment with four internals replaced. It never starts
  Harbor's probe or network helper containers, lays Harbor's own
  `docker-compose-no-network.yaml` (`network_mode: none`) and a new
  `docker-compose-no-pull.yaml` (`pull_policy: never`) over Harbor's compose files,
  refuses every network mode but `no-network`, and takes only an image already on the
  machine, named by digest alone (`name@sha256:...`, no tag), with no Dockerfile or
  compose file of its own; anything else is refused before any trial starts. A tag
  beside the digest is refused because, while Docker Desktop rests its engine, its
  stand-in answers that such an image is not there.
  `runners/environment_check/internals.py` fails when Harbor's pinned version or a
  replaced member changes, until the file is read again and `HARBOR` set.
- A third network rule for tools, `:containers`: this machine's own addresses and Docker
  Desktop's socket (`:factory_docker`, `~/.docker/run/docker.sock`, from
  `docker context inspect`), no other socket, with `DOCKER_HOST` set to it. A stopped
  tool now gets SIGTERM and 30 seconds before it is killed, time for Harbor to remove a
  trial's container.
- New steps and states. `accept_tasks` moves the job to `soundness` and queues
  `:soundness` (`runners/environment_check/soundness.py`): each task once with Harbor's
  oracle agent and once with its no-op agent, sound when the known-good solution reaches
  the sound bar and doing nothing does not. Refused tasks send the job back to
  `awaiting_tasks` (`refuse_tasks` from `soundness`); too few sound tasks end it
  `reported` with a report and no baseline (`stop_soundness`); otherwise
  `finish_soundness` moves it to `environment_baseline` and queues
  `:environment_baseline` (`baseline.py`, `one_reply.py`): each sound task attempted the
  agreed number of times with one reply from the model on loopback, run once in the
  task's container and scored by the task's own check, never called an agent run. The
  report (`EnvironmentReport`) covers the agreement, the tasks supplied, soundness and
  dropped tasks, the baseline, the containers and the versions, and says task generation
  was not part of the job. `awaiting_soundness` is gone.
- Every container a step starts is read from Docker's event stream and inspected while
  it runs (`runners/environment_check/trials.py`); the step fails unless each trial had
  one container, every one with network mode `none`, and none was left.
- The task check also finds tasks with steps or a check in a container of their own
  (`shape`) and images not named by digest alone or that would be built (`image`).
- `mix uplift_factory.supply_tasks` follows the job through the soundness check and the
  baseline to its report; `mix uplift_factory.report` reports an environment job.
- The sample tasks name `python@sha256:e48f…ed90` (`python:3.13-slim`) and copy their
  files from `environment/`; their Dockerfiles are gone. That image was pulled once, by
  digest, outside any job.
- Tests: `environment_docker_test.exs` (`mix test --include docker`) runs the chain to
  its report on Docker and Ollama, checks every container against Docker's own events,
  the two refusals before anything starts, and that a container started alongside fails
  the step, both one too many and one whose network mode is not `none`;
  `environment_chain_test.exs` checks the Harbor internals; the job tests cover the new
  transitions.
- Not done: an agent baseline (Harbor's Terminus-2 installs tmux over the network) and
  task generation. Two earlier development jobs stay in the removed `awaiting_soundness`
  state and no longer load.

## 2026-11-13 — Factory phase seven: the Models line, to the training approval stop

- A model project's job opens on an eval folder (`open_model`) or on a reported eval
  job's cases, less those its review rejected (`open_model_from_eval`, recorded as
  `eval_job`). Its intake is the Evals line's own check (`ModelIntake` delegates to
  `CaseCheck`), then `:qualify` (`runners/eval_build/qualify.py`): plain facts (cases,
  exact grading, prompt and answer lengths in characters and words, distinct answers)
  and a yes or no with reasons, against thresholds written once in
  `Qualify.thresholds/0` (20 training, 10 held-out, 8000-character prompts,
  400-character one-line answers). No model is asked.
- `agree_model` records `ModelSuccess`: the statement, the training and replacement
  questions with their own bars, the candidate (Ollama name and Hugging Face weights),
  the reference, repeats and who agreed, only on fit cases with enough on both sides
  of the split and a reference other than the candidate (`Job.ModelTerms`). It splits
  the cases once (`Job.AgreeModel`: ordered by sha256 of job and case id) into
  `intake/training` and `intake/held-out`.
- New states and steps: `model_baseline` (`runners/measure/models.py`: candidate and
  reference on the held-out cases with the shared measuring settings and the
  Cochran-Mantel-Haenszel test; a reference Ollama does not serve is recorded as "not
  measured: no reference model on this machine", never pulled), `training_package`
  (the Evals build on the training cases alone, `<project>-train`), `training_plan`
  (`runners/training_plan/plan.py`: prime-rl v0.10.0 LoRA SFT settings and
  prompt/completion rows from the training cases alone, checked with prime-rl's own
  loader and read back with Hugging Face datasets; no training) and the stop,
  `awaiting_training_approval`. The report says no training has run and gives no price.
- `runners/training_plan`: prime-rl-configs from the v0.10.0 release commit 9e15490
  (GitHub archive, sha256 in uv.lock), Verifiers 0.4.1.dev12, renderers 0.1.13.dev5,
  prime-pydantic-config 0.4.3 (the releases of prime-rl's submodule commits), pydantic
  2.13.4, transformers 5.6.2, datasets 4.6.1. Nemotron 3 Nano 4B uses the `nemotron-3`
  renderer, named because renderers registers only the 30B-A3B, whose chat template is
  the same file.
- `mix uplift_factory.model_check`; `mix uplift_factory.agree` agrees a model job and
  follows it to the stop; `mix uplift_factory.report` serves a model job there.
- Public sample `samples/models/expense-categories/` (36 cases). Tests:
  `model_job_test.exs` (states, split, held-out never given to the training steps,
  spend-cap refusal, policies), `model_tools_test.exs` (`eval_build`, `training_plan`
  tags), `model_chain_test.exs` (`ollama`).
- Migration `models_line` adds `factory_jobs.model_success` and `eval_job_id`.
- Not done: training, measuring the trained model and the handover.

## 2026-11-14 — Factory phase eight: attempts, pause, resume, cancel and retry

- Every measuring step (Skills baseline and final test, eval baseline and rerun, model
  baseline) is made of attempts (`Attempt`): one for each case, arm and repeat, with
  its state (`queued`, `running`, `finished`, `cancelled`, AshStateMachine), its
  outcome apart (`passed`, `failed`, `error` with where and why), its inputs and
  settings each with a sha256, the reply, weights, tokens, cost, what it held, its
  times and `retry_of`. A finished or cancelled attempt never changes.
- The step's `:run` (`Step.Start`, which picks by kind when the step starts) plans a
  measuring step (`Step.Plan`: `runners/measure/served.py` asks Ollama which
  models it serves, then `Measurement.plan/3`) and makes the attempts; each attempt is
  two AshOban jobs (`:start`, `:run`) in the `factory` queue, unique to the attempt,
  running only while its step is unfinished and its job neither paused, cancelled nor
  failed. `runners/measure/measure.py` and `rerun.py` now ask one case once
  (`rerun.py` through `vf-run --select.include.keys`); `models.py` is gone. The step's
  `:complete` sums the latest attempts (`Measurement.measured/1`, the
  Cochran-Mantel-Haenszel test now in Elixir, `Measurement.p_value/2`, matching the
  former Python numbers) and writes the same reports as before.
- An attempt whose last try fails finishes with an `error` and pauses its job. Pause
  (`Job.Pause`) cancels the job's waiting background jobs; resume (`Job.Resume`)
  queues what is still to run through the same triggers, never a finished attempt;
  cancel (`Job.Cancel`) cancels the job's queued and running attempts and every
  background job of it, which stops a running tool and its processes. Only the latest
  attempt, ended in an error, can be retried, once, as a new attempt (`:retry`).
- Spend: an attempt's cost is its recorded tokens at its model's price
  (`:factory_prices`, cents per million; the local model at nothing). It starts only
  while the project's spend cap covers what the project has spent and holds and the
  most it can cost, under a lock on the project's row (`Attempt.Reserve`); the step's
  check counts attempts too.
- The following commands hear a job's news over Oban's notifier (`Job.Notices`, on any
  machine; the local development database uses Oban's Postgres notifier), including
  each attempt that finishes, and stop a paused job's queue once its running tool has
  finished. New commands: `attempts`, `pause`, `resume`, `cancel`, `retry`; `report`
  adds the attempts, retries and cost.
- Migration `factory_attempts`: the `factory_attempts` table, `factory_jobs.paused_at`,
  `factory_steps.plan`.
- `precommit`'s compile-connected limit is 53: the Factory domain reads its new
  resource at compile time.
- Tests: `attempt_test.exs` (an attempt in error pauses its job, retry, resume, the
  step counting the retry alone, a measurement that cannot stand), `job_test.exs`
  (cancel and pause with attempts), `attempt_spend_test.exs` (attempts starting at
  once, a retry among them, never over the cap), and the `ollama` chain tests run
  every attempt as its own job, the Skills chain at a price for the local model.
- Not converted: the environment baseline and the soundness check, which run Harbor's
  trials for all their tasks in one tool and read every container back from Docker
  over the whole run.

## 2026-11-14 — elixir-utils f2138718: Points in three seasons, the profile API takes a session on this site or a paired agent

- **Library.** elixir-utils pin `f5452442` to `f2138718`, for every package this app
  takes from it: Points in three seasons (`2503f4f`), any site name as hosted
  identity's audience (`4654f72`), Chainagent in agent activity (`de45399`) and
  profile contract 2.0.0 (`f213871`). `mix.lock` moves only the elixir-utils entries.
  No migration. As ash-template `9b1eb639`, `e76a4c71` and `d2202cdb`.
- **Claude connector.** `regent_mcp_agents` takes any site name as its audience, so
  `uplift-factory` switches hosted identity on and the connector's tests pass again.
  Nothing here changes for it.
- **Points.** Points runs in the shared library's three 30-day seasons and stops by
  itself after the last. The Points page, the agent's Points answer and the tip read
  `RegentPoints.Seasons` and `RegentPoints.Rules.season_count/0`;
  `UpliftFactory.Points.Seasons`, its test and `config :uplift_factory, :points_seasons`
  are gone. After the last season the to-do list is empty on the page and in the
  agent's answer.
- **Profile.** `GET` and `PATCH /api/v1/profile` (the shared `RegentIdentity.HTTP`)
  answer the person signed in on this site, with the session cookie its pages hold
  and, on a change, the session's forms token in `x-csrf-token`, or the person an
  agent they paired acts for, once that person has signed in here. Without either
  the answer is 401 `authentication_required`; an agent paired with no one gets 403
  `agent_not_paired`, one whose person has not signed in here yet 403
  `person_not_here`. `UpliftFactoryWeb.Plugs.PersonOrAgent` decides who calls, and
  `UpliftFactoryWeb.Plugs.ProfileOwner` (router pipeline `:profile_owner`) hands the
  owner to the library with `RegentIdentity.HTTP.put_owner/2`. A profile is made at
  sign-in (`RegentIdentity.ensure/1`), so `POST /api/v1/profile/sync` is gone.
- The notes API keeps taking a person's Privy access and identity tokens here, as
  before; the template's move of the notes API to the session (ash-template
  `4423cb2c`) is not taken in this change, so `NotesController` keeps its own rule.
- The Account page's name form saves with the page's session and forms token; each
  save keeps the forms token of its press. The Privy bridge no longer opens the
  profile: `openProfile` and `oneSignIn` are gone from
  `platform/assets/js/auth_lazy.ts` and `platform/assets/js/privy_bridge.tsx`.
- The OpenAPI documents move to 18.0.0: the profile operations take `cookieSession`
  (with `csrfToken` for a change) or `siwaProof`; the sync operation and the
  `ExpectedSubject` parameter are gone; the 403 lists the agent's answers; and
  `profile_unconfigured` and `identity_evidence_conflict` leave the error codes.
  `platform/priv/capabilities.json` lists both operations for a paired agent over HTTP.
  The docs' breaking changes, `cli/COMMANDS.md`, `/llms.txt`, `/agents.md`,
  `/skill.md`, the public changelog, `docs/agent-parity.md` (G3), the feature map and
  `platform/README.md` say so. No regents command calls the profile API.
- An agent here still acts for its person after that person signs in with no
  wallet; the template's rule that it then answers `person_not_here` (ash-template
  `7ac131f1`) is not taken in this change, nor is its test.
- Tests: `public_name_test.exs` (a person with and without the forms token, no
  sign-in, a paired agent whose name reads back for its person only, and one paired
  with nobody), `public_name.test.ts` (the form's save path, including a switch of
  account), the browser walk's `public_name.spec.ts`, and the Points page test after
  the last season. The Points tests start Points yesterday, inside the first season.

## 2026-11-14 — Factory phase nine: what a failed try spent, long steps under Lifeline, each step's own files, the Skills line's three case sets

- **Spend of a failed try.** A try that ends in an error after the model has answered
  spent its tokens all the same. `runners/measure/measure.py` (and `rerun.py`) now
  write the result whenever the model reported tokens, with the error it ended in
  (`error`, `null` when none), and exit with status 1 when there is one. The attempt
  keeps that try's tokens and their cost (`Attempt` `:spend`, `Attempt.Spend`) before
  Oban tries again, and the try that finishes it adds its own, so an attempt's tokens
  and cost are every try's together, an attempt that ends in an `error` included.
- Each try of a running attempt runs only while the project's spend cap covers what
  the project has committed, this attempt's earlier tries among it
  (`Attempt.Reserve.covers_try?/1`); otherwise it fails without asking the model.
- A try stopped at its time limit has no token counts to keep.
- Tests: `attempt_spend_test.exs` (a failed try's tokens and cost kept and added to
  the next try's; a try the cap no longer covers does not run), with a stand-in
  measuring tool in the probe's environment.
- **Long steps and Lifeline.** Oban's Lifeline took a job still running after ten
  minutes for one whose machine stopped and ran it again, while the improvement (45
  minutes), soundness check (30) and environment baseline (120) run longer, so a live
  step could run twice at once. Oban's Lifeline goes by time alone and over every
  queue; it has no setting for one queue or worker, and AshOban's triggers insert into
  the one Oban instance, so a separate queue or instance would not change what it
  takes. Its `rescue_after` is now the longest a factory job runs
  (`Step.Kind.longest_run/0`: the longest tool time limit, the 30 seconds a stopped
  tool has before it is killed, `Runner.Uv.stop_within/0`, and a minute for the job's
  own work), set in `UpliftFactory.Application.oban/1`, so a longer tool raises it by
  itself; the `lifeline:` line leaves `config/config.exs`. A job whose machine stopped
  is still taken back, after about two hours rather than ten minutes, on every queue.
  The command's shutdown grace is the same `longest_run/0`.
- Tests: `lifeline_test.exs` (Oban starts Lifeline waiting out every kind's tool).
- **Each step's own files.** Inside the workspaces a tool reads and writes its own
  folder, reads only what its step names (`Step.Kind.reads/1`; an attempt its case set
  and its Skill, `Measurement.attempt_reads/2`), and may list, not read into, the
  folders above its own; macOS's sandbox refuses it everything else there: another
  job's material, another step's output, a held-back set of cases (`Runner.Uv`).
  Outside the workspaces nothing changes.
- Tests: `uv_test.exs` (the probe reads its own folder and what is named for it, and is
  refused the rest).
- **Skills line: three case sets, fixed once.** A Skill job agrees one folder of cases
  (`--cases`) and the shares held back for the selection and the final test
  (`--selection`, `--final`); the learning and unseen task folders are gone
  (`SkillTasks`, `Job.TaskFiles` and `Job.TakeSkillTasks` removed). A case file holds
  a prompt, its answer and, where known, a plausible wrong answer (`Job.CaseFiles`); no
  two share a prompt. The agreement splits the cases once, seeded by the job's id
  (ordered by the sha256 of the id, a colon and the case's id), and records the split,
  its sha256 and the rules its selection and verdict follow (`SkillTerms`, on the job
  as `skill_terms`); each set is copied into its own folder of the intake. The
  baseline, the plain rewrite and SkillOpt are given the working cases alone, the
  selection the selection cases, and the final cases reach only the final test, by
  their inputs and by the sandbox.
- **Scoring check.** Before any baseline counts, every case of the three sets is
  scored with no model by the scorer every measurement uses
  (`runners/measure/score_check.py`, `ScoringCheck`): its answer must pass, its wrong
  answer and an empty reply must fail, and a case with no wrong answer cannot be
  checked. A failing case holds the job in `awaiting_cases`, named with its set and
  what is wrong, until an operator fixes its answer or wrong answer, or drops it saying
  why (`mix uplift_factory.revise_cases`, `Job` `:revise_cases`); each revision is kept
  on the job in order (`CaseRevision`), a dropped case's file moves to
  `intake/dropped-cases/`, no case changes set, and the check runs again. Two
  revisions at once cannot both be kept.
- **Candidates and selection.** After the baseline, the plain rewrite
  (`runners/skill_improvement/rewrite.py`, `Rewrite`): the same model asked once, at
  temperature 0 with a fixed seed and one fixed instruction, with the working cases
  the Skill failed in the baseline in view, writes `rewrite/`. SkillOpt's improvement
  follows on the working cases. The selection (`Selection`) measures the original, the
  rewrite and SkillOpt's revision on the selection cases and selects by the agreed
  rule: the most solved attempts, a tie going to the original, then the rewrite, then
  SkillOpt's; when no revision solves more than the original, the original is
  selected and the job goes on.
- **One final test.** The selected Skill and the original on the final cases, once
  per job, the original alone when it was kept (`FinalTest`). The verdict, by the
  agreed rule: improved only when the selected revision solves more by more than
  chance (the CMH p value below 0.05), inconclusive within chance, not improved when
  the original was kept or the revision did worse by more than chance. The summary and
  `report.md` give each final case's paired counts, the regressions, the chance test,
  the pass bar (judged on the selected Skill), the cost (attempts, tokens and cents by
  step, the rewrite's and SkillOpt's tokens), the split and its scoring check with
  every revision, and that changing the Skill or improving it again is a new job with
  fresh final cases; `agree`, `report` and the report say so.
- **Skills rerun.** `mix uplift_factory.rerun <job>` on a reported Skill job (`Job`
  `:rerun_skill`, `SkillRerun`) measures the selected Skill again on the selection
  cases, beside the selection's measurement of it; the final cases are never measured
  again and the report is left as it was.
- The Skill chain is now `scoring_check` (`awaiting_cases` while a case is held),
  `baseline`, `rewrite`, `improvement`, `selection`, `final_test`, `reported`, and
  `rerun` from `reported`. Migration `20261114112736_skill_cases_split_and_revisions`
  adds `skill_terms` and `case_revisions` to `factory_jobs` and removes `skill_tasks`;
  jobs agreed before keep their state and are not converted.
- Sample: `samples/tasks/release-slug/{learning,unseen}` became
  `samples/skill-cases/release-slug/`, each case with a plausible wrong answer.
- Tests: `agreement_test.exs` (the split, its determinism and sha256, the copies and
  the refusals, the chain in order, each step given its one set),
  `scoring_check_test.exs` (a held job, fixes, drops, revisions in order, refused and
  concurrent revisions), `selection_test.exs` (the rule and its ties, each verdict,
  regressions, the pass bar, one final test, the rerun on the selection cases),
  `unseen_cases_test.exs` (no final or selection case's text in an earlier step's
  inputs, arguments or readable files, and the sandbox refusing the rest), and
  `chain_test.exs` (`ollama`: the whole chain on the sample, a held case fixed).
- **Copied cases.** On the sample, the plain rewrite pasted the working cases it
  failed, with their right answers, into the Skill it wrote. The rewrite's instruction
  now asks for rules and guidance only, never the cases, their wording or their
  answers, not even as examples (its sha256 changes with it). And the factory checks
  both revisions in code (`CopiedCases`): a revised SKILL.md that holds a working
  case's prompt or right answer, compared normalised (NFKC, lower case, white space
  folded; an answer only whole) and not already in the Skill as it arrived, is refused
  as a candidate. Its step records what it copied (`copied`), `agree`, `revise_cases`
  and the report say so, and the selection measures only the candidates not refused
  (its summary's `candidates` and `refused`); with both refused the original alone is
  measured and kept, and the job runs on to its report.
- Tests: `copied_cases_test.exs` (both refused and the original kept to the report;
  one refused and the other selected; the original's own text and an answer inside a
  longer word are no copy). `PlannedBaseline.revised!/3` now reads each revision's
  report through its step's kind, so every Skill test runs the check, and
  `agreement_test.exs` records each revision's run, with nothing copied, before its
  job moves on.
- README: the sample run made again after the change (job `736232cb`): the rewrite
  held rules alone and nothing was refused; its first try was cut off at 16,384
  tokens and its second ran; the final test was inconclusive (6 of 12 attempts
  each, p = 1.000). Known limits: the prompt-token counts Ollama reports, and the
  copy check's reach.

## 2026-11-14 — Factory phase ten: the customer's package, an owner on each project, honest sizing at agreement

- **The customer's package.** `mix uplift_factory.package <job>`, on a reported Skills
  job, builds one folder and one `.tar.gz` of it in the job's own `package/` folder of
  the workspace (`Package`), and records the archive on the final test's step as an
  artifact of the new kind `:package` with its sha256, size and the project's customer
  (`Artifact` action `:package`, `Artifact.BuildPackage`, `Factory.build_package`). It
  prints where both are, the archive's sha256 and size, and how many files it holds;
  `mix uplift_factory.report` prints where it is, or that it is not built yet.
- The layout: `manifest.json`, `report.md`, `original/`, `selected/` (the original
  again when it was kept), `cases/final/`, `rerun/README.md` and the rerun's files
  (the pinned measuring tool's `measure.py`, `one_reply.py`, `skill_tasks.py`, its
  `pyproject.toml`, `uv.lock` and `.python-version`, and `final_test.py`).
  `manifest.json` is `uplift-package/1`: the project's title and nothing else of the
  project or its customer, the job, when its final test finished, the agreed success,
  the verdict, the final test's summary (repeats, final cases, both Skills' solved
  attempts, the difference, the p value, null when only the original ran, the pass
  bar, the regressions, the cost, attempts and retries before any rerun), each
  candidate at the selection, each final case, the setup (model, tools, the limits
  every attempt ran within, the split's sizes and digest), and every other file with
  its sha256 and size.
- It holds only the customer's own material and public tools. A package whose files
  name the workspaces, the runners or this user's home folder is refused, as is one
  whose files come to more than 5 MB, a job that is not a reported Skills job, and a
  second package; a refusal leaves nothing behind. The archive is the same byte for
  byte from the same job: entries in order, each dated at the final test's finish,
  owned by no one, and the gzip header carries no time.
- **The rerun.** `runners/measure/final_test.py` repeats the final test on the
  customer's computer: from `rerun/`, `uv run --frozen python final_test.py`, with
  Ollama on this computer and the same model. It reads the manifest, asks each final
  case as many times with each Skill as the factory did (`measure.ask`, the same
  settings and time limit, three tries), applies the factory's chance test and rule
  line for line, prints the result beside the package's with Rich, and writes every
  reply to `rerun/result.json`. `runners/measure/pyproject.toml` adds Rich 15.0.0;
  `uv.lock` was locked again offline, with Rich its only change.
- **The customer's report.** The final test's `report.md` is now the customer's
  before-and-after report in plain words, headed by the project's title: the
  agreement, what ran, each final case's paired results with the regressions, how sure
  the result is, the verdict by the agreed rule and, when nothing improved, why, the
  cost, the limits (the sizing among them) and what a clearer answer would need. It
  names no working or selection case and no folder of this machine. The package
  carries it as it is.
- **An owner on each project.** A project now has its `title` and its `customer`
  (`Customer`: company, contact name, contact email, an optional account UUID kept as
  given), both required. Every intake command (`skill_check`, `eval_check`,
  `environment_check`, `model_check`) takes them as `--title`, `--company`,
  `--contact-name`, `--contact-email` and `--account`, and prints them; a project
  opened again keeps its own. `mix uplift_factory.report` prints them; the package's
  record keeps the customer, the package itself only the title. Migration
  `20261114131905_project_owners_and_packages` adds `title` and `customer` (not null)
  to `factory_projects` and `customer` to `factory_artifacts`; no data migration, so a
  development database with projects from before needs them set or the projects
  removed before it migrates.
- **Honest sizing at agreement.** A Skill job's agreement records how large a
  difference its final test can tell from chance (`Sizing`, `SkillTerms`
  `smallest_difference` and `sure_difference`), worked out exactly with the final
  test's own chance test: the smallest difference that can count as improved when it
  falls on few cases, and the difference from which every difference counts however
  it falls. `agree` prints both in plain words and warns, without refusing, when the
  sure difference is more than a quarter of the selected Skill's attempts; the report
  repeats them in its limits. The README says how many cases to ask a customer for: at
  a fifth final, 80 with 3 repeats, 130 with 2, 45 with 5.
- Tests: `package_test.exs` (the layout, the manifest and its files, nothing of this
  machine or the other cases or the customer but the title, the same bytes when built
  again, one package, the refusals leaving nothing, the report's lines),
  `sizing_test.exs` (both numbers against every way the attempts can fall, for small
  numbers of cases and repeats), `project_owner_test.exs` (the owner from the intake
  options, kept on reopening, refused when missing or malformed), and
  `chain_test.exs` (`ollama`: the package unpacked in an empty folder of its own and
  its final test repeated with uv and Ollama alone, its chance test and verdict the
  factory's). Every test that opens a project gives it an owner
  (`test/support/owner.ex`).
- Sample run, on a development database of its own with nemotron-3-nano:4b on
  Ollama: the Skills sample as `release-slug` ("Release slugs"), 20 cases, 3 repeats.
  Its agreement printed the sizing: 5 solved attempts at the least, 7 however they
  fall, of 12, with the warning. A first job failed at its plain rewrite (the model
  ran out of its 16,384 tokens on all three tries, a step this phase leaves as it
  was); a second, `851620ff`, reported: the plain rewrite selected (10 of 12 at the
  selection, SkillOpt 10, the original 6), then 6 of 12 attempts at the final cases
  against the original's 2, +4, p = 0.073, inconclusive, pass bar not met, 132
  attempts, no retries, 0 cents. Its package: 16 files, 80,275 bytes, sha256
  `6f7610ffe3b472d91d466e99019fe2baf9fde6f2c39925a2c8bb7dcb4e0d6a7c`; built again
  and for the failed job, refused. The handover, by hand, in a fresh folder under
  `/tmp` with an empty home folder: uv fetched Python 3.13.16 and 93 packages, and
  the 24 attempts took 34 seconds; the original solved 0 of 12 and the plain rewrite
  6 of 12, improved (p = 0.008), as the model's answers vary.
- Checks: the default suite, 354 passed; `--include ollama`, 358 of 359, the Skills
  chain stopping at the same cut-off plain rewrite, then passing on its own, its
  package rehearsed. Known limit, unchanged by this phase: the plain rewrite can run
  out of its 16,384 tokens on all three tries.

## 2026-11-14 — Factory phase ten, follow-ups: one folder in the package, nothing of this service in it, the plain rewrite's cut-off

- **One folder.** Every entry of a package's archive is now under one folder named as
  the archive without its extension (`<project>-<the job's id, first 8 characters>/`),
  so it unpacks into that folder alone; `manifest.json` sits directly inside it and the
  manifest's paths stay relative to it. Still the same bytes from the same job.
  `rerun/README.md` says the folder's name and `cd <folder>/rerun`; the chain test
  checks that the empty folder it unpacks into holds that one folder and nothing else.
- **Nothing of this service.** A package whose files name `uplift-factory`,
  `uplift_factory`, `UpliftFactory` or `Uplift Factory`, in any case, is refused, as a
  package naming a folder of this machine already was. The rerun's files are
  `runners/measure`'s own, shipped as they are: its project is now
  `techtree-final-test`, its `pyproject.toml` comment and `measure.py`'s docstring no
  longer name this service or its modules, and `uv.lock` was locked again offline, the
  root entry's name its only change (`uv lock --check --offline` and
  `uv sync --frozen --offline` pass).
- **The plain rewrite's cut-off.** At temperature 0 with its thinking on,
  nemotron-3-nano:4b's thinking repeated one sentence word for word until the 16,384
  tokens ran out: on the sample, two sets of failures of four were cut off, after 42,000
  and 56,000 characters of thinking. Ollama offers this model's thinking only on or off,
  with no budget, and with it off the reply pasted the failed tasks into the Skill.
  `rewrite.py` now asks with the thinking on and the model's own sampling (temperature
  1, top p 0.95, the measurements' own) and the fixed seed; its instruction keeps the new
  SKILL.md to at most twice the original's length; and the reply may use 6,144 tokens
  for the thinking and two for each byte of the original SKILL.md (7,192 for the
  sample). The report records `top_p` and the limit used. On twelve sets of the sample's
  failures every reply finished, using 546 to 3,626 tokens, with Skills of 503 to 830
  characters against the original's 524, none copying a task.
- Checks: compile with warnings as errors, format, credo strict, `ash.codegen --check`,
  `xref` at 53; the default suite, 354 passed; the Skills chain (`ollama`) three times
  in a row, 3 of 3 passed each time, the rewrite using 1,161, 918 and 2,238 of its 7,192
  tokens.
- Sample run, on a development database of its own: job `0cac79eb` reported, its plain
  rewrite finishing on its first try in 848 tokens and selected (10 of 12 at the
  selection, SkillOpt 6, the original 6), then 6 of 12 attempts at the final cases, as
  the original, p = 1.000, inconclusive, pass bar not met, 132 attempts, no retries, 0
  cents. Its package, `release-slug-0cac79eb.tar.gz`: 16 files, 80,076 bytes, sha256
  `e3dc050c1e7e2b681c1427a83b085bb2850848d556576009ca854e8f6cb0f154`; built again,
  refused. Unpacked by hand into an empty folder under `/tmp` with an empty home folder,
  it made one folder; uv fetched Python 3.13.16 and 93 packages, the 24 attempts took 31
  seconds, and the rerun read inconclusive too (4 and 6 of 12).

## 2026-11-14 — Factory phase eleven: SkillOpt's optimiser samples as the plain rewrite does

- **The stall.** SkillOpt's optimiser, the part that reflects on the attempts and
  proposes the edits, asked nemotron-3-nano:4b at temperature 0 with its thinking on and
  16,384 tokens, and stalled as the plain rewrite had: its thinking repeated one sentence
  word for word until the tokens ran out, and the round then ended with no edit. On the
  sample, five rounds on five splits made 13 optimiser requests and one was cut off
  (44,766 characters of thinking, no answer); sent again twice each at temperature 0, 3
  of 26 were cut off, and one request that had finished the first time stalled the
  second.
- **The fix.** The optimiser now samples as the plain rewrite does, temperature 1 and
  the limit sized to the Skill (6,144 tokens for the thinking and two for each byte of
  the original SKILL.md, 7,192 for the sample). `runners/skill_improvement/sampling.py`
  holds those settings and the limit for both. SkillOpt's backend sends a request's
  temperature and token limit and nothing else: Ollama then applies the model's own top
  p (0.95; checked on Ollama 0.40.16, a reply with none sent matching 0.95 and not 1.0,
  three times of three), and no seed can be fixed, so the optimiser's proposals differ
  from run to run. The target, which answers the cases for SkillOpt's check, stays at
  temperature 0 with 4096 tokens. `improvement.json`'s `settings` now holds `target` and
  `optimizer`, each with the settings it used, the optimiser's `seed` null.
- **After.** The same 13 requests sent three times each with the model's own sampling
  and the 7,192 limit: none cut off, 158 to 5,251 tokens. Five rounds on the same splits
  through the changed step: 13 optimiser requests, none cut off, 234 to 6,244 tokens;
  four rounds kept an edit, and one proposed none, its failure request answering with
  nothing after 255 tokens.
- Checks: compile with warnings as errors, format, credo strict, `ash.codegen --check`;
  the default suite, 354 passed; the Skills chain (`ollama`) three times in a row, 3 of
  3 passed each time. SkillOpt kept its edit every time, using 25,182, 21,987 and 17,762
  tokens, target and optimiser together; it was never refused, and was selected once
  (8 of 8 attempts at the selection cases, the original and the rewrite 6), the rewrite
  the other two times.
- Not done: SkillOpt's optimiser has no fixed seed, as SkillOpt offers no setting for
  one; giving it one needs SkillOpt to pass a seed, or a model Ollama serves with its
  seed set.

## 2026-11-14 — Factory phase twelve: the improver, a named model that revises the Skill

- **The improver.** The plain rewrite and SkillOpt's optimiser now ask the job's
  improver, agreed with its success (`mix uplift_factory.agree ... --improver <name>`)
  and kept in its terms: an OpenAI-compatible address, a model, the name of the
  environment variable that holds its key, and its sampling, from `:factory_improvers`
  in `platform/config/config.exs`. `local`, the default, is the model Ollama serves
  here at `http://127.0.0.1:11434/v1`, with no key, temperature 1, top p 0.95 and seed
  42 (the rewrite's settings until now). The tested model, SkillOpt's target among
  them, stays on Ollama. `runners/skill_improvement/improver.py` reads the key from the
  named variable and checks the improver serves the model (`GET /models`) before asking;
  `sampling.py` is gone, its settings now the improver's and its reply limit
  `Improver.reply_tokens/1`.
- **What SkillOpt allows.** Its OpenAI-compatible backend keeps the optimiser and the
  target apart: each has its own base address, model, key, temperature and token limit
  (`OPTIMIZER_CONFIG`, `TARGET_CONFIG`), and `configure_openai_compatible` takes the
  optimiser's key on its own, which a later call without one keeps. It sends a request's
  model, messages, token limit and temperature and nothing else, so no top p or seed
  reaches the optimiser. Its config is written to disk with only `api_key`,
  `openai_api_key` and `azure_api_key` redacted, so the key goes to the backend and never
  into the config. It swallows an optimiser's provider errors with fallbacks, so
  `improve.py` checks the improver first.
- **Refusals.** The agreement is refused, and nothing runs, when the improver is not one
  the factory knows, its address is not http or https or carries a user name or
  password, `:factory_prices` has no price for its model, or its key's variable is not
  set. A revision step whose key is gone when it runs fails saying so; nothing falls
  back to another model.
- **Cost.** Each revision step is queued with an estimate, its requests at their limits
  at the improver's price, within the project's spend cap, and costs the improver's
  tokens at that price once it has run. Step costs are fractions of a cent now
  (migration `20261114160845_step_costs_in_fractions_of_a_cent`). The commands print
  each revision's improver, requests, tokens and cost; the report names the improver's
  model in **What ran** and **Cost**, and its cost counts the revisions.
- **Sandbox.** Only the two revision steps' tools are given the key's variable and may
  reach the improver's port, on any address, with names resolved: macOS's sandbox takes
  a remote host only as `*` or `localhost`. A measuring step's tool sees neither.
- **Package.** `uplift-package/1` is unchanged: the site's checker refuses a key it does
  not know inside `setup`, so the improver is named in `report.md` alone.
- **Tests.** `UpliftFactory.ImproverStub`, an OpenAI-compatible server on 127.0.0.1 that
  answers only a made-up key, stands in for a hosted improver
  (`hosted_improver_test.exs`): the key reaches it, the refusals, the rewrite's cost
  (1.56 cents at a made-up price), the spend cap holding a revision back, a measuring
  step's tool without the variable, and the package's report naming the model with
  nothing of the key, its variable or the address. Nothing paid was called.
- Checks: compile with warnings as errors, format, credo strict, `ash.codegen --check`;
  the default suite, 361 passed; `--only docker`, 2 passed; the Skills chain (`ollama`)
  three times in a row, 3 of 3 passed each time. With the local improver priced at 100
  and 200 cents a million for the test: the rewrite used 1 request, 642 and 1,784
  tokens (0.421 cents of a 2.04 estimate), then 776 and 1,166; SkillOpt's optimiser 2
  requests, 6,004 and 3,477 tokens (1.30 of a 57.71 estimate), then 5 requests, 8,346
  and 4,049 (1.64).
- Sample run, on a development database of its own: job `0d8ecaaf` reported, the
  rewrite 1 request, 670 and 2,683 tokens, SkillOpt's optimiser 3 requests, 6,869 and
  7,075, 0 cents; the rewrite selected (6 of 12 at the selection, SkillOpt 6, the
  original 3), then 2 of 12 at the final cases against the original's 3, inconclusive.
  Its package, `release-slug-0d8ecaaf.tar.gz`, 80,189 bytes, sha256
  `6f8c9664a786b713f9ae25f07da59ca4ae3d28f9e4ab38a62affa499b91ba5ab`, passes the site's
  package check.
- Not done: no command raises a project's spend cap, which starts at nothing, so a
  hosted improver's revisions are refused by the cap until one does. A failed try's
  improver tokens are not recorded. SkillOpt's estimate is a bound read from its code,
  and the OpenAI client's own retries could be billed beyond what it reports.

## 2026-11-14 — Factory phase twelve, follow-up: an operator sets a project's spend cap

- **The command.** `mix uplift_factory.spend_cap <project> <cents>` sets a project's
  spend cap to a whole number of cents, zero or more, and prints the project, the cap
  before and after, and what the project has committed. It is the project's
  `:set_spend_cap` action (`Factory.set_spend_cap/3`). Setting a cap spends nothing; it
  is only a limit. It is refused, and the cap stays as it was, when it would be below
  what the project has committed (what its steps and attempts have cost and what its
  unfinished steps and running attempts hold), read under a lock on the project's row,
  as a costly step's queueing reads it (`Project.CoversCommitted`). The intake commands
  still open a project with no cap option: adding one is more than a one-line change.
  This answers phase twelve's first "not done".
- **What a refusal does.** A revision the cap refuses when the baseline finishes holds
  the job at its baseline; the baseline's completion is tried again, three times in
  all, and the revision goes ahead at the first try the cap covers. Still refused at the
  last try, the job fails, its baseline saying the spend cap does not cover the step. So
  the cap is set before a job with a hosted improver is agreed; README's operator steps
  now name the command, and its **Spend cap** section says how it works.
- **Tests.** `spend_cap_test.exs`: the cap is set to cover what is committed, refused
  below it (with the amount in the message) or below nothing, and comes down once a
  step's cost replaces its hold. `hosted_improver_test.exs`, against the local stand-in
  improver: a rewrite refused by the cap at the baseline's first completion goes ahead
  at the second once the cap is raised, is asked with its key and costs 1.56 cents; a
  rewrite still refused at the last try fails its job, and the stand-in is never asked.
  Nothing paid or hosted was called.
- Checks: compile with warnings as errors, format, credo strict, `ash.codegen --check`
  (the action needs no migration); the default suite, 363 passed; `--only docker`, 2
  passed. The Skills chain (`ollama`) was not run again: nothing on its path changed.
  The command was also run by hand on a development database of its own: raised from
  0 to 2,500 cents and back to 0; `-5` refused (must be 0 or more); `2.5` and an
  unknown project refused.

## 2026-11-14 — Factory phase thirteen: an Anthropic improver, Claude Opus 5.5 at extra-high effort

- **Two protocols.** Each `:factory_improvers` entry names its `protocol`:
  `openai_compatible` (the local model, and any OpenAI-compatible host) or `anthropic`.
  Each has its own settings and only those: sampling (`temperature`, `top_p`, `seed`) for
  the first, `effort` for the second, which needs its effort and a key. The agreement
  refuses an entry with the other protocol's settings. Each entry also has its own room
  for thinking (`thinking_tokens`): the reply's limit is that and two tokens for each
  byte of the Skill (`Improver.reply_tokens/2`). The local one keeps 6,144.
- **`opus-5-5-xhigh`.** Claude Opus 5.5 (`claude-opus-5-5`) at `xhigh` effort, its key
  from `ANTHROPIC_API_KEY`, 64,000 tokens of room for thinking (Anthropic's starting
  point at that effort; its thinking counts against the limit and cannot be turned off),
  priced at 400 and 2,000 cents per million input and output tokens. The factory asks
  for no prompt caching, so no cache price applies.
- **The plain rewrite** asks an Anthropic improver through Anthropic's own Python SDK
  (`anthropic` 2.8.0, pinned and locked in the runner's environment): one streamed
  message with `output_config.effort`, no sampling and no `thinking` setting, the SDK
  set to try nothing again. It checks `stop_reason` before reading the reply. Its
  report keeps the input and output tokens as reported, thinking included, and the
  thinking and cache counts beside them.
- **A paid reply that fails is kept, not asked again.** When the improver declines
  (`refusal`), its reply is cut off at the limit or holds no Skill, `rewrite.py` writes
  its report with the reason (`error`) and the tokens; the step keeps what the reply
  cost and fails its job at once (`Step.Run`). Before, a cut-off wrote no report, so the
  step's background job asked twice more, and nothing recorded what those replies cost.
  A refusal is never handed to another model.
- **SkillOpt cannot ask it.** At the pinned commit, SkillOpt's optimiser backends have no
  Anthropic Messages API: `claude_chat` drives the Claude Code CLI with no reply limit,
  and `openai_compatible` drops the effort. So `improve.py` takes only an
  OpenAI-compatible improver, and SkillOpt's step refuses an Anthropic one before it asks
  anything. A job agreed with `opus-5-5-xhigh` runs its rewrite, then fails there. The
  step's estimate now caps each reply at SkillOpt's own 16,384 tokens, the most it
  lets its optimiser use.
- **Reports** name the improver with its effort ("claude-opus-5-5 at extra-high
  effort"), in the package's report, the chain's printout and the agreement's.
- **The sandbox.** One keyless request from inside the revision step's sandbox (port 443
  and the name resolver allowed, no variables) to `https://api.anthropic.com/v1/models`,
  through the SDK's own HTTP client and certificate checks: 401
  `authentication_error`. Without the port, the name does not resolve.
- **Tests.** `anthropic_improver_test.exs`, against `AnthropicStub`, a local Messages API
  that streams as the real one does. It covers refusals for a missing key, a missing
  price and wrong settings. It checks the rewrite's one request: the key, effort and
  reply limit, and no sampling. It checks a cost of 6.48 cents from the reported 1,200
  input and 3,000 output tokens. A refusal and a cut-off each fail the job at once and
  keep their cost. The spend cap refuses the rewrite. SkillOpt's step refuses before it
  asks. The package holds no key, variable name or address. Nothing paid was called.
- Checks: compile with warnings as errors, format, credo strict, `ash.codegen --check`
  (no migration: the improver is embedded in the job's terms). The default suite passed
  370; `--only docker` passed 2. The Skills chain (`--only ollama`) passed 3 with the
  local improver, and its package checks valid.

## 2026-11-14 — Factory phase thirteen, follow-up: SkillOpt asks Claude Opus 5.5, within an allowance

- **SkillOpt's optimiser is asked by the factory's own code.** SkillOpt offers no way to
  add an optimiser backend, so `runners/skill_improvement/optimiser.py` replaces, at run
  time, the one function its OpenAI-compatible backend asks its optimiser with
  (`chat_optimizer` of `skillopt/model/openai_compatible_backend.py`), and nothing else.
  At the pinned commit every optimiser request with the factory's settings goes through
  it: `gradient/reflect.py` (`run_error_analyst_minibatch`,
  `run_success_analyst_minibatch`), `gradient/aggregate.py` (`_merge_batch`,
  `merge_patches`) and `optimizer/clip.py` (`rank_and_select`), each asking for 16,384
  tokens. An Anthropic improver is asked with the plain rewrite's own request
  (`improver.ask_anthropic`, now shared): streamed, at its effort, no sampling, tried
  once, `stop_reason` checked, SkillOpt's system prompt beside the message. An
  OpenAI-compatible one is still asked by SkillOpt's own function, as before. The target
  stays the model Ollama serves. `skillopt_pin_test.exs` runs in the step's own pinned
  environment and fails if SkillOpt's callers stop asking that function, or its
  signature changes.
- **Reply limit.** An Anthropic improver's thinking counts against its limit, so
  SkillOpt's step gives it its room for thinking and SkillOpt's 16,384: 80,384 tokens
  for `opus-5-5-xhigh`. An OpenAI-compatible improver keeps its limit sized to the
  Skill, never above 16,384.
- **An allowance for each costly step.** A step that costs money is queued with
  `allowance_cents`: what its project's spend cap has free, never more than its
  estimate, reserved under a lock on the project's row (`Step.Reserve`, replacing
  `Step.WithinSpendCap`); its cost replaces it when it finishes. A step whose allowance
  does not cover even one of its requests at their limits is refused, and nothing runs.
  Its tool is given the allowance and the price, and every improver request goes through
  `allowance.Allowance.send`, which refuses one whose most (its real prompt's bytes at
  the prompt price and its whole reply limit at the completion price), with what the
  requests so far used, would pass the allowance. One rule for both protocols; an
  improver priced at nothing is never refused. The migration
  (`20261114182231_step_allowance`) gives existing steps an allowance of 0.
- **What a refusal does.** The rewrite fails, saying its allowance is too small, with
  nothing sent. SkillOpt stops at the refused request and its revision is the best
  Skill it had kept, the original when no round had finished; the step succeeds, and
  the job's report says the work stopped early because its spending limit ran out. A
  SkillOpt reply the improver declined or that was cut off at its limit ends the run
  and fails the step plainly, keeping its cost, as the rewrite's does.
- **Every request is recorded.** `rewrite.json` and `improvement.json` keep the
  allowance, what was spent, how many requests were sent and refused, and each request
  sent with its tokens, even when SkillOpt swallows an error. A reply whose stream broke
  off counts what the API had reported and its whole limit for the rest
  (`worst_case` names which); a request that failed any other way counts its most. The
  rewrite's broken reply now fails its step too, keeping that cost.
- **Estimates with `opus-5-5-xhigh`** for a Skill like the sample one: the rewrite
  $1.36, $1.39 and $1.44 with 24, 48 and 80 working cases; a SkillOpt round of 8, 14
  and 22 requests at most, $33.59, $58.78 and $92.37, each request bounded at $4.20
  (a 647,692-token prompt bound and an 80,384-token reply). A $6.50 allowance at 80
  cases covers 0.07 of a round at that bound, and 0.70 at a tenth of it; the tool's own
  check uses the real prompt, about $1.65 a request at most, so it sends at least 3.
  README's operator steps suggest a cap of 800 cents for each Skill's project.
- **Tests.** Against `AnthropicStub` and a new local `OllamaStub` for SkillOpt's
  target: SkillOpt's requests carry the effort, the 80,384-token limit and a system
  prompt, with no sampling, and only the target model is asked of Ollama; each
  request's usage is recorded and costed; a small allowance stops SkillOpt after one
  request with the original as its revision, 1 sent and 1 refused; a declined reply
  fails the step with its cost; a broken stream is counted at its worst case; the
  rewrite with too small an allowance sends nothing; a broken rewrite fails with its
  cost. `spend_cap_test.exs` covers the allowance up to what is free, and the refusal
  when that is less than one request. Nothing paid or hosted was called.
- Checks: compile with warnings as errors, format, credo strict, `ash.codegen --check`
  (after the migration). The default suite passed 376; `--only docker` passed 2. The
  Skills chain (`--only ollama`) passed 3 with the local improver, its SkillOpt
  requests going through the new optimiser and allowance, and its package checks
  valid.

## 2026-11-14 — Factory phase thirteen, second follow-up: a paid step spends its allowance once

- **The record.** The revision tools keep their improver's requests in the step's
  folder (`spend.json`, `--spend-record`), written whole (a file beside it, flushed and
  fsynced, then renamed into place) as each request is sent, counted at its most and
  marked as waiting, and again once it is answered or has failed. A tool stopped at its
  time limit or killed leaves what it spent, a request it was waiting on at its most.
- **Read however the tool ended.** A paid step whose tool ends without its report
  (time limit, killed, failing) no longer fails its try for Oban to retry: it finishes
  failed at once, keeping the record's tokens and cost, and fails its job
  (`Step.Run`). A try of a paid step that finds a record in its folder, left by a run
  whose end was never kept, does not run its tool and fails the same way. `Step.Fail`
  keeps the record's cost on a last failed try. A step that costs nothing is retried as
  before.
- **Every rerun path.** Oban's retries: a paid step's failed run returns success, so
  there is none; a try that raises after its tool ran finds the record. Lifeline's
  rescue and a machine that stopped: the rescued try finds the record, and one with no
  record had sent nothing. `resume`: an executing step's job is unique, and a
  re-queued one finds the record. There is no operator retry of a step. A cancelled
  job's unfinished step now keeps holding its whole allowance against the cap
  (`held_cents`), as what its stopped tool spent is not known.
- **Time limits per improver.** Each improver has `time_limits` for the rewrite and
  SkillOpt's improvement, agreed with it, kept in each revision step's inputs
  (`time_limit`) and applied to its tool (`Improver.limited/2`); each kind's tool has the
  longest any improver has (`Improver.longest/1`), from which Lifeline's wait follows.
  `local` keeps 25 and 45 minutes. `opus-5-5-xhigh` has 45 minutes and 12 hours: at an
  assumed 45 output tokens a second, not measured, an 80,384-token reply takes 30
  minutes, 22 of them 11 hours, and SkillOpt's own work an hour more. Lifeline's wait is
  so about 12 hours for every queue. Following a Skill job (`agree`, `revise_cases`) and
  `resume` wait three times the longest run for news (`Command.longest_wait/0`), up
  from 4 and 7 hours.
- **SkillOpt stopped in its first round.** When the allowance stops SkillOpt before its
  first round finishes, the job's report says so and that it could make no revision,
  instead of saying it tried changes and kept none; the command's SkillOpt line says
  the same.
- **Tests.** A rewrite against a stand-in that never ends its reply, with a 10-second
  limit: the step fails at once, its job failed, keeping the waiting request at its
  most, and another try sends nothing. A rewrite whose folder holds a record sends
  nothing and fails, keeping the record's cost. A paid step's last failed try keeps it.
  The rewrite whose key is gone fails at its first try. The allowance-stop test goes on
  to the package and its report. Lifeline's wait covers every improver's limits; a
  cancelled job's step keeps its allowance held. Nothing paid or hosted was called.
- Checks: compile with warnings as errors, format, credo strict and
  `ash.codegen --check` (no migration: the improver is embedded in the job's terms)
  clean. The default suite passed 379; `--only docker` passed 2. The Skills chain
  (`--only ollama`, its runner's arguments having changed) passed 3 with the local
  improver, and its fresh package checks valid.

## 2026-11-18 — Tools at their latest releases

- **Moved.** Harbor 0.24.0 to 0.26.0 (`runners/environment_check`); NVIDIA
  SkillEvaluator 0.9.0 to 1.0.1 (`runners/skill_evaluator`); Microsoft SkillOpt
  from main at 45f65ca to main at 22c1ed8 (17 November), still by its source
  archive's sha256, as its 0.2.0 release, still its latest, leaves out its prompt
  files (label `0.2.0+22c1ed8`); Anthropic's Python SDK 2.8.0 to 2.10.0. In the
  training plan (`runners/training_plan`): renderers 0.1.13.dev5 to 0.2.0, pydantic
  2.13.4 to 2.14.3 and Hugging Face datasets 4.6.1 to 5.2.0, each its latest;
  prime-pydantic-config stays at 0.4.3, its latest. Every runner's `uv.lock` was
  relocked with `uv lock --upgrade`, so the wheels under each tool are their newest
  releases the pins allow.
- **Held.** Verifiers stays at 0.4.1 (its latest) and prime-rl at v0.10.0 (its
  latest). In the training plan Verifiers stays at 0.4.1.dev12, the commit prime-rl
  v0.10.0 builds against: with 0.4.1, prime-rl's loader fails on import
  (`verifiers.v1` has no `ServeConfig`). transformers stays at 5.6.2, which prime-rl
  v0.10.0 requires exactly; its latest is 5.23.0. Rich 15.0.0, Hatchling 1.33.0,
  Ollama 0.40.16, `nemotron-3-nano:4b` and the `python:3.13-slim` digest were
  already the latest.
- **Harbor 0.26.0.** The four internals the factory's no-network environment
  replaces keep their kind and signature (`internals.py`), and the task schema is
  still 1.4, so no code changed. Its Docker environment now downloads a trial's
  outputs instead of mounting them by default, reads its options from the trial's
  settings (the factory passes none) and passes `DOCKER_CONFIG` to compose; the
  Docker chain shows every container still runs with no network, one per trial,
  none left behind. Its own local Docker runner still starts a probe and a helper
  container with a network for a `no-network` task (its main branch's `docker.py`
  on 18 November is the same file), so the factory keeps its own environment; the
  README's paragraph is rewritten from 0.26.0's source.
- **SkillEvaluator 1.0.1.** The quality report keeps its shape, so its reading is
  unchanged. It no longer asks for a `version` field in a Skill's front matter:
  `samples/skills/release-slug` still scores 82.0, grade B, with nine findings;
  `samples/skills/unfinished-note` scores 69.2, grade D, with 12 findings, up from
  67.5 and 13.
- **SkillOpt 22c1ed8.** The optimiser function the factory replaces at run time has
  the same signature and callers (`skillopt_pin_test.exs`).
- **docs/tools.md.** A new table of every third-party open tool and library the
  factory runs or names: its maker, source, license, the version pinned, where the
  pin lives, the service it serves and whether it runs here. The README's
  Libraries section links it, and every version in the README follows the pins.
- Checks: every runner's `uv lock --check` and `uv sync --frozen` pass. The tagged
  tests on the real tools, the local model and Docker (Skill check, package, model
  tools, SkillOpt pin, the environment chain and its Docker run, and the eval, model
  and Skills chains) passed 18. The default suite passed 379 and the script tests
  152; the style check, compile with warnings as errors, format, credo strict,
  `ash.codegen --check`, the API contract, the CLI descriptions and the required
  fixes are clean. Four gates fail on code this change leaves alone: Sobelow
  (`File.read` in `Improver.recorded/1`, from 14 November, unmarked), xref (54
  compile-connected references, 53 allowed), the browser walk (its server stops in
  the sign-in seed: `RegentIdentity.Profile` needs `app_id`) and the SIWA check
  (regents-cli 1.10.32 and a newer elixir-utils SIWA change are out).

## 2026-11-18 — Every gate passes again

- **Sobelow.** `Improver.recorded/1` reads the step's own record: the folder is built
  from the project's checked workspace and the job's and step's ids, and the record's
  name is fixed. It carries the same `sobelow_skip` mark as the factory's other
  step-folder reads.
- **xref.** 54 compile-connected references are allowed, up from 53. The new one is
  `SkillTerms` to `Improver` (14 November, a Skill job names its improver): `Improver`
  is an embedded attribute type Ash reads at compile time, and it calls `Measurement`
  for its cost, so it is needed. `Job` to `SkillTerms` had taken the spare allowance.
- **Browser walk.** Ported from ash-template `9d0bff17`: in walk mode
  `platform/config/runtime.exs` sets a fixed Privy app id and a verification key made
  as each command starts, its private half thrown away, so the sign-in seed no longer
  stops on `RegentIdentity.Profile`'s required `app_id` and no Privy sign-in can pass
  on the walk's server. Outside the walk nothing changes. `platform/README.md`, the
  local Privy and showcase docs and the Makefile's `check-browser` note say so.
- **SIWA.** regents-cli moves to 1.10.32 (`a972d344`, the public Techtree checkout's
  pin): the Makefile's `REGENTS_CLI_REV`, the agent guide with its wheel's SHA256, every
  install line, `capabilities.json`'s `cli.release`, the CLI docs and the public
  changelog. elixir-utils moves to `d6a2b6fe`, the public Techtree's pin, for all 15
  of its libraries; only the pins in `mix.lock` change. `scripts/check-siwa-latest.sh`
  takes the public Techtree's comparison: the pinned commit's
  `siwa/siwa-elixir/apps/siwa` must be exactly main's, whichever line the pin is on.
  d6a2b6fe's is.
- Checks: `make check` exits 0: the style check, `mix precommit` (Sobelow, xref, the
  script tests 152 and the browser walk, 653 passed and 5 skipped) and the default
  suite (379 passed, 16 excluded), the required fixes, the CLI descriptions and the
  SIWA check.

## 2026-11-18 — Toys: each line's sample end to end, and the Models line through a local training

- **Toys.** `mix uplift_factory.toy skills|evals|environments|models`, and `make
  toy-skills`, `toy-evals`, `toy-environments`, `toy-models` or `make toys` for all
  four, run each line's public sample from its intake to its report through the
  operator commands, with the real, pinned tools, as a new job in the line's own toy
  project. Where the chain waits for a person, the sample's documented answer is
  given through that person's own command, agreed by `Public sample (toy run)`. Each
  prints its steps as they finish and ends with the report and the deliverables; it
  exits 1 when its job is not where the next command needs it or not reported at
  the end. The README's new Toys section has the set-up and the results.
- **Models: approval, local training and final test.** `mix
  uplift_factory.approve_training <job> --learning-rate <above 0> --approved-by
  "<who>"` records a person's approval once (`TrainingApproval`) on a job waiting in
  `awaiting_training_approval`, and the job runs on: `training` (`Training`, TRL
  1.18.1), then `model_final_test` (`ModelFinalTest`), then `reported`. The training
  (`runners/model_training/train.py`) trains a LoRA adapter with PEFT on Apple's GPU
  from the plan's `sft.toml` and training rows alone (rank 16, alpha 32, 10 steps of
  8 rows), at the approved learning rate and prime-rl v0.10.0's defaults for the
  rest, and serves the merged model through Ollama's API as
  `uplift/<project>:<job>` (`serve.py`). The final test measures it on the held-out
  cases with the baseline's harness and repeats, compares it with the baseline by
  the chance test, gives the verdict on the training bar and whether the
  replacement bar is met, and writes the customer's report with the adapter and each
  file's sha256. `mix uplift_factory.report` prints a reported model job.
- **Free.** The training has no improver, so it costs nothing and the spend cap lets
  it through at nothing; the trained model is priced as its candidate
  (`Measurement.arm/3`'s `priced_as`). Nothing is downloaded during a job: the
  weights, `nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16` at the revision
  `runners/model_training/weights.py` pins, are fetched once with `hf download`, and
  `serve.py` serves them as they are as `uplift/nemotron-3-nano-4b:bf16`, priced at
  nothing, so the baseline measures the model training starts from. Training with
  prime-rl on NVIDIA GPUs is still not built.
- **Held-out cases.** The training is given the plan's folder alone; the test that
  checks the steps preparing training for held-out cases now checks the training's
  inputs, arguments and reads too.
- **Notices.** `finish_training` and `finish_model_final_test` tell the command
  following the job, as every other step's end does.
- **Tests.** The model chain test (`model_chain_test.exs`) is tagged
  `model_training` and runs from the agreement through the approval, the training
  and the final test to `reported`, then removes its trained model from Ollama;
  `mix test --include ollama` now runs the Skills and Evals chains. The model job
  tests cover the approval (once, only while waiting, a learning rate above 0), the
  training's inputs and free tool, the final test's inputs, attempts and pricing,
  the verdict, the notices, the spend cap and who may move the job on.
- **Runs.** `make toys` exited 0 in 1378 s on an Apple M4 Max: Skills 659 s (the
  final cases from 9 to 12 of 12 attempts, +3 within chance, so inconclusive; the
  pass bar met; the package built), Evals 126 s (32 of 33 attempts passed, the pass
  bar met), Environments 134 s (3 of 3 tasks sound, the baseline 2 of 9), Models
  446 s (the held-out cases from 27 to 32 of 33 attempts, +5 within chance, so
  inconclusive; the replacement bar met; training 52.3 s). An earlier run had the
  Skills toy improved (3 to 8 of 12, p = 0.030), as each job splits its cases by
  its own id, and a Models toy on its own improved (28 to 33 of 33, p = 0.030).
- **Docs.** The README's Status, Chain, Toys, Model agreement, Model training, Known
  limits, Report, Layout, Libraries, Customer material, Rules and Checks;
  `AGENTS.md`; `docs/tools.md` (TRL, PEFT, Accelerate, huggingface_hub and PyTorch
  2.15.0 in `runners/model_training`, each its latest release, with Transformers
  5.23.0 and datasets 5.2.0 there too).
- Checks: `make check` exited 0 (`mix test` 382 passed, 16 excluded). The tagged
  tests passed: `model_training` 1 (392 s), `ollama` 4 (516 s), `docker` 2 (180 s),
  and `skill_evaluator`, `eval_build`, `training_plan` and `environment_check` 9.

## 2026-11-18 — Check the trained model's weights in the final test

- Models keeps a failed job with the reason when the final test's attempts did
  not observe the model name and weight digest recorded by training. It writes
  no before-and-after report for that test.

## 2026-11-18 — Service packages and stronger environment and model tests

- Build customer packages from reported Evals, Environments and Models jobs.
  Include the report, checksummed deliverables and instructions for repeating
  the recorded evaluation.
- Generate Harbor tasks from explicit CSV deduplication examples. Use the
  existing task checks and soundness evaluation before the baseline. An operator
  can choose a bounded multi-turn baseline with feedback from each isolated trial.
- Build the starting model from the exact pinned training snapshot. Record the
  source hashes and served digest, check them again at training and withhold a
  verdict when the weight evidence differs.

## 2026-11-19 — Regents CLI 1.10.33

- Point the command checks, setup guides and capabilities to Regents CLI 1.10.33.

## 2026-11-19 — No tests

- Delete every test and what only served them (Sean, 19 Nov 2026: "Delete all
  tests from all repos, the code works now and it will work in the future."): the
  ExUnit suite, the browser walk and its walk server, the Vitest script tests, the
  two runner unit tests, the test environment's settings, the Ollama, Anthropic and
  improver stand-ins, and the `lazy_html` and `vitest` packages.
- `make check` keeps every static gate: the style check, `mix precommit` (compile
  with warnings as errors, unused locks, advisories, format, Credo, Sobelow, xref,
  codegen, route handoff, API contract and the TypeScript typecheck), the
  required-fixes check, and the command and SIWA checks.
- The live check after a release stays, its page list now beside it in
  `platform/test/live/pages.json`. `make toys` stays.
- The feature map lists only the standing checks: the toys and the live check.

## 2026-11-19 — Shared library pin f42fc4fc and idna 8

- idna 8.0.0, which fixes EEF-CVE-2026-117678 (an overlong `xn--` label is refused
  at once instead of decoded first). ens_elixir needs 8; ethers and jsv still ask
  for 7, so `platform/mix.exs` names it with an override. An account's ENS name with
  emoji or a symbol is now kept; one with an empty or invalid label is refused.
- The shared libraries move from elixir-utils `d6a2b6fe` to `f42fc4fc` (branch
  `eu/siwa-tests-out-on-techtree-pin-1119`), whose SIWA library is exactly main's,
  so `make check-siwa-latest` passes. SIWA changes only by its removed tests and one
  doc line. Points: an award is checked again just before it is written and paid
  only to the account the offer named; an offer never fails the action it rides in;
  the start run asks each source for what is there at the run's own time, runs at
  most once a day and offers again what has not earned. Points has no start time
  here, so nothing earns either way. No migration.
- The three start-rule sources name `existing/2`'s time `at`, and their notes, the
  two account reads' notes, the hourly line's note and `docs/points-foundation.md`
  (the template's words) say what the run now does.

## 2026-11-19 — Live check in plain requests

- `make live-check` no longer opens the live site in a browser (Sean, 19 Nov 2026:
  "delete all tests" includes it). After the two CLI reads as the paired agent,
  unchanged, it makes plain signed-out requests: `/capabilities.json` must name this
  checkout's commit, the 59 public pages must answer 200 with an HTML page and the
  25 public documents must answer 200, one line each, all read before it fails.
  Nothing is rendered: page scripts and errors, the layout at 1280 and 390 wide, the
  home page's WebMCP tools and document types are not looked at, and `SIWA_CLIENT`
  is no longer needed.
- Gone: the live spec, its page map and config, the `test-results/` ignore rule and
  `@playwright/test`. `playwright` 1.64.1 stays as a direct dev package for the value
  card stills (`npm run stills:value-cards`); the lock loses only `@playwright/test`.


## 2026-11-24 — Unpin/update/re-pin runner tools, Colab GPU prime-rl runner, and four-lane next steps

- **Runner dependency refresh (unpinned → upgraded to latest → re-pinned in `pyproject.toml` and `uv.lock`):**
  - `runners/skill_evaluator`: `skillevaluator` 1.0.1 → 1.2.0.
  - `runners/skill_improvement`: `anthropic` 2.10.0 → 2.13.0, `skillopt` main `22c1ed8` → `dc0b5e6`.
  - `runners/environment_check`: `harbor` 0.26.0 → 0.27.0 (`no_network_docker.py` audited against Harbor 0.27.0; `internals.py` passes).
  - `runners/training_plan`: `prime-rl-configs` v0.10.0 (`9e15490`) → v0.11.0 (`4cec527`), `verifiers` 0.4.1.dev12 → 0.4.1, `transformers` 5.6.2 → 5.24.1, `pydantic` 2.14.3 → 2.14.4; adapted `plan.py` and `train.py` to v0.11.0's `[[data.source]]` schema.
  - `runners/model_training`: `transformers` 5.23.0 → 5.24.1, `peft` 0.21.3 → 0.22.0, `trl` 1.18.1 → 1.18.2.
  - `runners/measure` & `runners/eval_build`: refreshed transitive lockfiles on `verifiers` 0.4.1, `hatchling` 1.33.0, `rich` 15.0.0.
  - Platform Hex lockfile updated (`ash` 3.38.1, `phoenix` 1.8.17, `phoenix_live_view` 1.2.15, `db_connection` 2.10.3) closing 6 security advisories while keeping `make check-required-fixes` green.
- **Shared compute & spend-cap infrastructure:**
  - Added `UpliftFactory.Runner.Colab` and `runners/colab_gpu/` (`session.py`, `train_prime_rl.py`, `run_prime_rl_eval.py`) to run `prime-rl` v0.11.0 on ephemeral Colab NVIDIA GPUs (`L4`, `G4`, `A100`, `H100`) with SIGTERM/finally `colab stop` teardown and live `colab usage` CU measurement inside a dedicated `:factory_gpu` Oban queue (`Step` trigger `:run_gpu`, wired into `Job.Background` and `Job.Resume`).
  - Released spend-cap holds on unstarted steps of cancelled jobs in `UpliftFactory.Factory.Project`'s `:held_cents` aggregate.
  - Scrubbed internal service-name strings from customer-bundled `runners/environment_check/pyproject.toml`, `runners/model_training/pyproject.toml`, their lockfiles, and `samples/environments/csv-dedupe/tasks/*/task.toml` so `mix uplift_factory.package` succeeds across all four lines.
- **Four uplift lines:**
  - **Skills:** configurable `--rounds` and `--edit-budget` on `SkillTerms`, `:agree_skill`, `Improvement`, and `mix uplift_factory.agree` (defaults 1 and 4).
  - **Evals:** added `UpliftFactory.Factory.EvalPrimeRl`, `runners/training_plan/eval_plan.py`, `Job` `:run_prime_rl_eval` / `:finish_prime_rl_eval` / `:fail_prime_rl_eval`, and `mix uplift_factory.eval_prime_rl` supporting offline `EvalConfig` validation (`--plan-only`) and Colab GPU execution (`--gpu L4|G4|A100|H100`).
  - **Environments:** converted `EnvironmentBaseline` from a monolithic step to per-trial `UpliftFactory.Factory.Attempt` AshOban execution (`runners/environment_check/attempt.py`), and verified both one-reply and real 6-turn multi-turn baselines on Harbor 0.27.0 + Docker + Ollama.
  - **Models:** extended `TrainingApproval` and `mix uplift_factory.approve_training` with `--backend local|colab`, `--gpu L4|G4|A100|H100`, and `--mode sft|rl`, added `UpliftFactory.Factory.TrainingGpu` for `prime-rl` v0.11.0 on Colab GPUs, updated `ModelFinalTest`/`CustomerPackage`/`report` for GPU runs, and verified a full local run with source-weight digest checks.


## 2026-11-24 — Live Colab GPU prime-rl verification, generalized task generation, local-judge Evals, admin UI and OrderBridge

- **Colab GPU `prime-rl v0.11.0` hardening & live NVIDIA L4 verification:**
  - Hardened `runners/colab_gpu/` (`session.py`, `_dns_shim/sitecustomize.py`, `run_prime_rl_eval.py`, `train_prime_rl.py`): IPv4-first DNS shim for `colab exec` WebSockets inside locked-down macOS `sandbox-exec`, isolated per-step `--config`, detached `run_driver()` with fast 40 s resilient log polling, `UV_SYSTEM_PYTHON` sanitization, HTTPS submodule checkout, `--no-monitors.prime`, dense-MLP (`'-': 'mlp'`) support for `NVIDIA-Nemotron-3-Nano-4B-BF16` in `prime-rl v0.11.0`'s `NemotronH` implementation, `fusions.enabled = []`, and nested PyTorch DCP → HuggingFace PEFT LoRA (`backbone.layers.*.mixer.*`) export.
  - Added offline `plan/rl.toml` generation and `RLConfig` validation alongside `plan/sft.toml` in `runners/training_plan/plan.py` and `UpliftFactory.Factory.TrainingPlan`.
  - **Live Evals `prime-rl v0.11.0` Colab L4 run verified (exit 0):** NVIDIA L4 (22.5 GiB), `vllm 0.34.0` + `prime-rl v0.11.0` on `nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16`, `38.8 s` eval / `398.8 s` total, `0.11 CU`, `Active assignments: 0`.
  - **Live Models `prime-rl v0.11.0` SFT Colab L4 run verified end-to-end (exit 0):** NVIDIA L4 (22.5 GiB), 10 LoRA SFT steps (`r=16, alpha=32`), `639.0 s` training / `1191.8 s` total, `0.63 CU`, exported PEFT adapter merged and served locally via Ollama with SHA-256 source-weight provenance verification, held-out final test `10/11 (90.9%) → 11/11 (100.0%)` (replacement bar met), customer package built (`32 files`, `15,257,872 bytes`), `Active assignments: 0`.
- **Generalized Environment task generation:**
  - Added `runners/environment_check/generate_tasks.py` (local Ollama Harbor 0.27.0 task generator for any Skill or repository with strict `no-network` + digest-only image enforcement) and `runners/colab_gpu/generate_env.py` (ephemeral Colab task generator normalized to offline Harbor 1.4), wired via `TaskGeneration`, `Job :generate_tasks` (`generator: :csv | :llm | :colab`), `Step.Kind.queue!/3`, and `mix uplift_factory.supply_tasks` (`--generate`, `--generate-csv`, `--generate-colab`). Verified live on non-CSV `samples/skills/release-slug` through Harbor task check and offline Docker soundness.
- **Evals local model-as-judge scorer:**
  - Added `scorer: :exact | :local_judge` (default `:exact`) to `Success`, `AgreeSuccess`, `Job :agree_eval`, `mix uplift_factory.agree --scorer`, `Measurement`, `EvalBaseline`, `EvalRerun`, `runners/measure/measure.py`, and `runners/measure/rerun.py`. Uses the exact same local Ollama model at temperature 0 and records judge tokens/verdict on attempts and in `report.md`. Verified live (`10/11`, `90.9%`, pass bar met, packaged).
- **Factory debts, admin operator console, and env-gated site bridge:**
  - Fixed `20261114131905_project_owners_and_packages.exs` to add nullable `title`/`customer`, backfill existing rows using `prefix()`, then enforce `NOT NULL` (verified on a fresh database).
  - Added `list_projects` and `list_jobs` interfaces on `UpliftFactory.Factory`, mounted `UpliftFactoryWeb.AdminFactoryLive` at `/admin/factory` behind existing admin + `RegentPrivy.Owners` auth with live `Oban.Notifier` updates and pause/resume/cancel/retry/package/spend-cap controls.
  - Added env-gated `UpliftFactory.Factory.OrderBridge` Oban worker and optional `UPLIFT_FACTORY_SITE_URL` / `UPLIFT_FACTORY_OPERATOR_TOKEN_FILE` configuration in `platform/config/runtime.exs` (inert when unset).

## 2026-11-30 — Everystate proof drafts and customer receipts

- `formal/check.sh --emit-report PATH` writes a Techtree signing draft after the spend-lease model and its positive and negative controls pass. Adversarial invariant 10 verifies the file hashes, object digests and failure verdicts.
- Customer packages carry trace conformance in `rerun/test.json` and summarize it in `report.md`.
- `make live-check` checks the factory's health, release commit and paired agent at `LIVE_URL`. Removed the unused Node type declarations from the platform's dependencies.

## 2026-11-30 — AutoFA preflight, agentskills.io + Hybrid PQ signing, and NeMo-Relay + Cloak-Shield rail

- Added `runners/environment_check/autofa_preflight.py` (NVIDIA/AutoFA v4 cheating taxonomy + hardened `--network none --read-only` Docker sandbox runner) and wired deterministic non-oracle cheating screening into `runners/environment_check/soundness.py`.
- Added `runners/skill_improvement/agentskills_bundle.py` to export verified Skills in `agentskills.io` / `NVIDIA/skills` layout (`SKILL.md`, `skill-card.md`, `BENCHMARK.md`, `evals/evals.json`, `.claude-plugin/plugin.json`) with fail-closed Hybrid Post-Quantum detached manifest signatures (`ED25519` + NIST FIPS 205 `SLH-DSA-SHA2-128f` via system OpenSSL).
- Added `runners/eval_build/nemo_relay_import.py` to ingest NVIDIA/NeMo-Relay ATOF JSONL and ATIF v1.7 trajectories into Harbor trial folders, secret-scrubbed eval cases, Everystate TLA+ conformance traces, and Techtree `StateMachineConformanceReport` signing drafts via `everystate_conform.build_state_machine_report`.
- Added runtime plugin `plugins/nemo-relay-cloak-shield/` (`techtree.cloak_shield`, `nvidia.nemo.relay.worker.v1`) providing two-stage fail-closed deterministic tripwire + loopback-only local `Cloak-Shield` neural classification for NeMo-Relay agents, plus `make check-plugins` and `runners/test_nvidia_integrations.py`.


## 2026-12-01 — Model-Climb line, chunked Colab CU hard brake, surgical RLVR & arch-pack runners, and Techtree proof emission

- Upgraded `runners/colab_gpu/session.py` (`ColabSession`) with resumable SHA-256 chunked artifact transfers (`download_chunked` / `upload_chunked`, 85 MB chunks + full tar SHA-256 verification) and a live `max_cu` Compute-Unit hard brake (`ColabBudgetExceeded`, periodic `colab usage` checks in `run_driver`, automatic `colab stop` with `budget_stopped` journal status).
- Added dedicated `:model_climb` line (`Project.kind :model_climb`, `ModelClimbTerms`, `UsableStudy`, `AgreeModelClimb`, `ModelClimbIntake`, `ModelClimbLocal`, `ModelClimbGpu` on `:factory_gpu` with `max_attempts: 1`, `Job` actions `:open_model_climb`, `:agree_model_climb`, `:finish_model_climb`, migration `20261201164747_add_model_climb_line.exs`, `CustomerPackage` `uplift-package/2` support, `Autopilot` regression/proof gates, and `OrderBridge` routing).
- Added pinned offline runner `runners/model_climb/` (`preflight.py` pre-GPU soundness & train/eval leakage gate, `emit_proof.py` pure-stdlib RFC 8785 + RFC 8032 Ed25519 `techtree.model-climb.proof.v1alpha1` and `techtree.experiments.v1` emitter, `local_climb.py` stratified within-domain paired bootstrap & dead-end ledger runner, and `customer_model_climb_test.py` offline customer verifier), plus Colab GPU drivers `runners/colab_gpu/train_nullspace_rlvr.py` (surgical mid-layer output-projection vLLM-RLVR with `max_tokens=4096` default, frozen readout layers, ARC/MMLU null-space projection, multi-seed shrinkage soups, and bit-for-bit verified `delta.submission.v1` `dense-diff` patches) and `runners/colab_gpu/pack_arch_bundle.py` (U8-safe W8A8 FP8 + `--bf16-ba` DeltaNet shielding + frequency-weighted Hybrid INT6/INT5 embedding + STE-W8A8 scalar calibration + 1,000-position Phase B audit + `delta.submission.v2` bundles).
- Added operator tasks `mix uplift_factory.model_climb_check`, `mix uplift_factory.emit_proof`, `mix uplift_factory.agree` / `report` / `toy` `:model_climb` support, `make toy-model-climb`, public sample `samples/model-climb/deltaleague-toy/`, and shared workflow skill `skills/model-climb/SKILL.md`.
- Verified end-to-end via `make toy-model-climb` (2 s), offline customer package verification (`customer_model_climb_test.py`), `mix uplift_factory.emit_proof`, and direct cross-repo verification of the emitted pure-stdlib Ed25519 proof and catalog entry against `Regents.Techtree.ModelClimb.Proof.verify/1` and `Regents.Techtree.Experiments.list/1`.

## 2026-12-02 — Prepaid Skills pilot

- Resume paid claims and deliveries after a lost response. Measure the starting Skill on the working split before revising it. At 90% or higher, deliver a rerunnable diagnostic. Below 90%, deliver the held-out comparison and its rerun. Terminal failures are reported separately for full refunds.

## 2026-12-02 — Multiple approaches in factory experiments

All five managed lanes try two approaches and record the hypothesis, working measurement, and decision for each attempt. A stalled approach yields to the next one within the approved compute allowance. The delivered report identifies why the search ended.

## 2026-12-04 — Skills card promo

- Run paid card promo orders through the founder-started Skills benchmark and private delivery. Both customer report formats omit internal spend and budget details.

## 2026-12-05 — Customer packages carry no cost

- No customer package or report states what the work cost this service, for any lane or offer. The Skills manifest summary drops `cost_cents` and the Skills report drops its Cost section for every order, not only card orders. The Evals, Environments and Models reports and the Skills diagnostic drop accounted spend, allowances, caps and Colab compute units. A search that stopped on its allowance says the run conditions did not allow another compute session.
- The founder's own tools are unchanged: the run trace, `mix uplift_factory.report`, the attempts list and the admin page still show spend.
- Techtree accepts only the cost-free Skills package from this date, so a package built by an earlier checkout must be rebuilt before delivery.

## 2026-12-05 — Ash 3.39.1, AshSql 0.9.1, yaml_elixir 2.13.0, and AshPostgres v2.16.0

- Moved `ash` to 3.39.1 (EEF-CVE-2026-140867 and EEF-CVE-2026-124283), `ash_sql` to 0.9.1 (EEF-CVE-2026-128360), `yaml_elixir` to 2.13.0 (EEF-CVE-2026-140436), and the `ash_postgres` pin in `platform/mix.exs` to tag `v2.16.0` (`e36aa20a9f000f3f3bd89b0816fa9460156cb13c`, carrying `#910`), matching `regents` on `main`.
- Recorded the five security advisories through 4 December (`EEF-CVE-2026-140867`, `EEF-CVE-2026-128360`, `EEF-CVE-2026-140436`, `EEF-CVE-2026-124283`, and `EEF-CVE-2026-133555`) in `security/required-fixes.json`. No migration, route, or behavior change.

## 2026-12-05 — Customer run traces carry no cost

- Removed internal cost fields from the customer-releasable run trace (`skills-run-trace/1` and `factory-run-trace/1` in `UpliftFactory.Factory.SkillTrace`): `steps` and `attempts` drop `cost_cents`, `budget` drops `cap_cents`, `reserved_cents`, `accounted_cents`, and `max_cents_per_hour`, and `budget.sessions` drops `reserved_cents` and `accounted_cents` while keeping `stop_reason`, session durations, restart counts, and `stop_confirmed`.
- Staging payloads sent by `OrderBridge` on `/deliver` now include founder-only `run_status` cost accounting alongside `trace` (matching `/fail`), so the Techtree founder desk retains full cap, reserved, and accounted spend visibility without putting internal costs in any customer-downloadable trace.

## 2026-12-05 — Cost-free Model-Climb proofs, Skills package adoption cards, and SIWA / CLI 1.16.0 parity

- Removed Colab compute units from Model-Climb customer reports (`UpliftFactory.Factory.ModelClimbLocal`), signed `techtree.model-climb.proof.v1alpha1` `TrainingAttempt` objects, and `techtree.experiments.v1` catalog entries (`runners/model_climb/emit_proof.py`: dropped `compute_units_used`, `cu_spent`, and `(… CU)` hardware suffixes while preserving internal `ColabSession` `max_cu` hard brakes and operator spend accounting).
- Added `ADOPTION.md` to both `uplift-package/1` comparison and `uplift-package/2` baseline diagnostic Skills customer archives (`UpliftFactory.Factory.Package` and `UpliftFactory.Factory.CustomerPackage`), matching the Techtree project page adoption card word for word.
- Moved `REGENTS_CLI_REV` and all public agent guides (`platform/priv/public/agents.md`, `llms.md`, `cli/COMMANDS.md`, `platform/priv/capabilities.json`) to `regents-cli` `1.16.0` (`9d3bd2b9`), updated `@elixir_utils_ref` to `02a7a97f4a8d2fe66bf773043fb9b438176b8ed8` with paged `PairedAgent.existing/2` streaming and updated `UpliftFactory.OAuth` consent fields, and allowed `runners/test_nvidia_integrations.py` to locate workspace `everystate` binaries cleanly across worktrees.

## 2026-12-06 — OSS dependency & runner uplift across all six lines (`SkillEvaluator 1.3.1`, `Verifiers 0.5.0`, `Harbor 0.28.0`, `prime-rl v0.12.0`, `TRL 1.19.0`, `chronos-forecasting 3.0.0`, `statsforecast 2.1.1`, `autofa 0.1.0`, built-in `model_climb` recipes)

- **Runner dependency refresh & M0–M3 upgrades:**
  - `runners/skill_evaluator`: upgraded `skillevaluator` `1.2.0 -> 1.3.1`, wired offline `run_check.py` (`quality-check`, `harness-check`, `pii-scan` with `--no-llm-verify`) via `UpliftFactory.Factory.SkillCheck` (`network: :none`), preserving `overall_passed`, `finding_groups`, and `results[0].quality` while surfacing `harness_check` and `pii_scan` metadata in step summaries and `mix uplift_factory.skill_check`.
  - `runners/measure`, `runners/eval_build`, `runners/training_plan`: upgraded `verifiers` `0.4.1 -> 0.5.0`, `transformers` `5.24.1 -> 5.26.0`, `renderers` `0.2.0 -> 0.3.0`, and `prime-rl-configs` `v0.11.0` (`4cec527`) -> `v0.12.0` (`0c846e03`), updating `EvalBuild`, `ScoringCheck`, `Measurement`, `EvalPrimeRl`, `TrainingPlan`, `TrainingGpu`, `TrainingApproval`, `Job`, `ApproveTraining`, and `mix uplift_factory.approve_training` / `eval_prime_rl` (including `--optimizer adamw|muon`, default `adamw`, structured `summary` + `brier_calibration` + `autofa` rollout screening receipt).
  - `runners/environment_check`: upgraded `harbor` `0.27.0 -> 0.28.0` and `autofa` `0.1.0`, updated `TaskCheck`, `Soundness`, `EnvironmentBaseline`, `TaskGeneration`, `EnvironmentReport`, `Measurement`, and `mix uplift_factory.supply_tasks` to propagate `"autofa"` screening receipts (`clean`, `flagged_count`, `digest`) while keeping `no_network_docker` container invariants and `attempt_notes.safe_observations("environment", ...)` (`repair_rounds`, `autofa_clean`) in sync.
  - `runners/model_training`: upgraded `trl` `1.18.2 -> 1.19.0` and `transformers` `5.24.1 -> 5.26.0`, wired in `UpliftFactory.Factory.Training`.
  - `runners/forecasting` & `UpliftFactory.Factory.Forecasting` / `ForecastEval` / `CustomerPackage`: added `amazon/chronos-3-{tiny,mini,small,base,large}` (`Apache-2.0`) to the commercial license allowlist alongside `chronos-forecasting 3.0.0` + `statsforecast 2.1.1`, enforced `sha256:` `weights_sha256` verification on non-classical `chainagent-signal/1` contracts, bundled `data/candidate-predictions.jsonl` + SHA-256 verification for external/foundation forecasters, and included `"scorer"`, `"mean_reward"`, and `"mean_proper_score"` (`brier`/`crps`) in `uplift-package/2` `:eval` configs.
  - `runners/model_climb` & `ModelClimbGpu` / `ModelClimbIntake` / `ModelClimbLocal`: added optional `--recipe-dir` (defaulting to built-in `runners/model_climb/recipes/`), `source_kind: "huggingface"` (`parent_hf_repo` + `parent_hf_revision`), and strict zero-CU/COGS guarantees across proofs, catalog entries, and customer packages.
- **Customer cost isolation & CLI reliability:**
  - Reinforced factory-internal cost/CU key exclusion (`*_cents`, `compute_units*`, `*_cu`, `usage_rate_per_hr`, `max_cu`, `colab`, internal `cost`/`cogs` excluding customer USD deployment ROI) across `Package.checked/2`, `CustomerPackage`, and `SkillTrace`.
  - Fixed stale `:factory_jobs` Oban notification mailbox consumption in `mix/tasks/uplift_factory.review.ex` and `mix/tasks/uplift_factory.supply_tasks.ex` when run sequentially inside `mix uplift_factory.toy`.
- **Verification on final tree:**
  - `cd runners/environment_check && uv run --frozen --offline python internals.py`: passed (`ok`).
  - `make check-plugins`: passed (5 Cloak-Shield tests + 7 NVIDIA integration tests).
  - `runners/verify_adversarial_invariants.py`: all 11 adversarial suites passed (`ALL_PYTHON_ADVERSARIAL_INVARIANTS_PASSED`).
  - `make check`: passed (`check-style`, `check-platform` / `mix precommit`, `check-required-fixes`, `check-cli`, `check-siwa-latest`, `check-contracts`).
  - All 6 `make toys` passed sequentially on Apple M4 Max: `toy-skills` (519 s, `skillevaluator 1.2.0 -> 1.3.1` + `verifiers 0.5.0`, 19 files / 91,995 bytes), `toy-evals` (90 s, 31/33 passed, 29 files / 99,130 bytes, offline `prime-rl v0.12.0` `EvalConfig` accepted), `toy-environments` (127 s, `harbor 0.28.0`, 3/3 sound, 6+9 networkless containers, 0 left, 33 files / 94,793 bytes), `toy-models` (368 s, `prime-rl v0.12.0` + `trl 1.19.0`, 40 files / 36,047,310 bytes), `toy-forecasting` (1 s, 13 files / 19,475 bytes + offline customer rerun verified), `toy-model-climb` (1 s, 13 files / 15,964 bytes + offline Ed25519 customer proof rerun verified).

## 2026-12-06 — Non-card diagnostic price removal, Model-Climb trace & autopilot parity, local-judge injection hardening, and agent-workload forecast sample

- Removed customer-facing diagnostic price text for non-card Skills pilots (`UpliftFactory.Factory.Baseline` and `UpliftFactory.Factory.ManagedOrder`), defaulted unmeasured refused candidate counts to `0` in `UpliftFactory.Factory.Package`, and added `:model_climb` support to `UpliftFactory.Factory.SkillTrace` (`factory-run-trace/1`) and `UpliftFactory.Factory.Autopilot`.
- Hardened `runners/measure/measure.py` (`judge_reply`) against prompt-injection overrides inside `<candidate_reply>` and added public multi-origin hourly benchmark sample `samples/forecasting-agent-workload/`.

## 2026-12-06 — `SKILL.md.patch`, standalone `rerun/check.sh`, six-lane `ADOPTION.md`, `requalify.py`, and OpenShell / NemoClaw policy-guarded serving

- **Gate A3a (`UpliftFactory.Factory.Package` & `UpliftFactory.Factory.CustomerPackage`):**
  - Added deterministic pure-Elixir unified diff generation (`Package.unified_diff/3` via `List.myers_difference/2`) emitting `SKILL.md.patch` (`--- a/SKILL.md`, `+++ b/SKILL.md`) in `uplift-package/1` Skills packages whenever `selected != "original"`, verified against both `git apply` and `patch -p1`.
  - Added standalone POSIX `rerun/check.sh` (`Package.check_script/1`) to `uplift-package/1` (`final_test.py`) and `uplift-package/2` `:skill` and `:eval` packages (`customer_test.py`) for zero-friction CI execution.
  - Standardized 7-section `ADOPTION.md` (`Recommended version`, `Compatibility`, `Installation`, `Change summary`, `Known tradeoffs`, `Rollback`, `Check`) across `uplift-package/1` and all 6 `uplift-package/2` lanes (`:skill`, `:eval`, `:environment`, `:model`, `:forecasting`, `:model_climb`) with strict zero-COGS and zero-service-name enforcement.
- **Gate A4a (`runners/measure/requalify.py`):**
  - Added customer return-trigger requalification CLI (`requalify.py`, bundled in `@rerun` and `@measure`) supporting `--test`, `--model`, `--skill`, `--extra-cases`, `--require-extra-pass`, `--ollama`, and `--out`, evaluating held-out and new failure cases via `measure.ask_many` and emitting structured receipts with `recommendation` in `{"adopt", "keep_baseline", "regression_detected"}` and zero COGS fields.
- **Gate A2 (`UpliftFactory.Factory.ModelServing` & `CustomerPackage` `:model`):**
  - Extended `ModelServing.files/2` and `ModelServing.openshell_containment/1` to ship `serve/openshell_policy.yaml` (fail-closed Landlock `hard_requirement`, read-only `/workspace` and `/models`, writable `/tmp` only, non-root `uid: 1000`, loopback-only `127.0.0.1:8000` inference, `egress: deny_all`, verified with `openshell-prover` Z3 SMT) and `shell_quote/1`-hardened `serve/nemoclaw_run.sh` alongside deterministic `"openshell"` boundary metadata in `rerun/test.json`.
- **Verification:**
  - Extended `platform/scripts/verify_invariants.exs` and `runners/verify_adversarial_invariants.py` (Suite 12) covering `SKILL.md.patch` (`git apply` / `patch -p1` / `git apply -R`), all-6-lane `ADOPTION.md` & `rerun/check.sh`, end-to-end `requalify.py` CLI scenarios, and `serve/openshell_policy.yaml` + `nemoclaw_run.sh` shell-escaping and Z3 containment checks.

## 2026-12-08 — Dec 5–8 verified delivery (`af5c7675`), private Flycast 6PN Fileverse, 3-rail fulfillment parity, and ecosystem alignment

- **Private Flycast 6PN Fileverse delivery (`regent-fileverse-api v2`):**
  - Deployed with `0` public Fly IPs (`fdaa:4c:ea45:0:1::3f` private ingress only); `regents-sh-web` communicates strictly over `http://regent-fileverse-api.flycast` (`inet6: true`), Morgan + stdout `sed -u` strip `?apiKey=` from all logs (`RAW_APIKEY_LEAKS=0`), and external `regent-fileverse-api.fly.dev` fails closed (`NXDOMAIN`). Initial Skill inputs (`input_fileverse_url`) and final delivered uplift outputs publish as end-to-end encrypted `https://docs.fileverse.io/...` dDocs.
- **3-rail Techtree fulfillment parity & `$1` Skills promo (`1a0b1db8`, `2731a1f5`, `e6bd1056`):**
  - Unified call-less Skills fulfillment across Base Mainnet `x402 v2` (`eip155:8453`), Tempo Mainnet `MPP` (`eip155:4217`), and Circle Arc Mainnet (`eip155:5042` `x402 v2` via Arclight facilitator + `MPP` + direct tx) in `scripts/buy_skill_uplift_x402.py`, `ManagedOrder`, and `OrderBridge`, supporting the `$1` Skills promo (`skills-pilot-x402-v1`, 20-slot cap, cross-rail `payment_transaction_hash` uniqueness enforced by Postgres partial unique index `job_orders_x402_skills_payment_tx_unique`), live `OrderBridge` progress heartbeats (`POST /api/v1/techtree/factory/orders/:id/progress`), live PubSub `AdoptionCard` delivery, manual `$1` founder refund UI, and the strictly COGS/Stripe-scrubbed paired-agent `techtree_orders_trace` structured JSON API.
- **Verified live end-to-end delivery (`af5c7675`):**
  - Hardened `Package.has_internal_cost_key?/1` to handle `DateTime`, `NaiveDateTime`, `Date`, `Time`, `Decimal`, `URI`, and Elixir structs cleanly during `SkillTrace.for_stage/1` staging (`af5c7675`).
  - Verified full live end-to-end path: `OrderBridge` live claim → `skill_check` → `baseline` (`nemotron-3-nano:4b`) → live Colab T4 `SkillColab` (`preferred_model`, `collateral_urls`, `input_fileverse_url`) → `selection` & `final_test` → struct-safe `Package.has_internal_cost_key?/1` `SkillTrace.for_stage/1` → `POST .../deliver` → live final Fileverse output dDoc → founder `handoff_pilot` → verified HTTPS `.tar.gz` package download.
- **Evals, OpenEnv, tool calling, and ecosystem milestones (`fdd1ec33`, `d2a263cc`, Dec 5–8):**
  - Landed deterministic git-history `Repo2RLEnv` commit mining with `.git` stripping (`d2a263cc`), order-swapped pairwise `RewardLedger`, Hugging Face `OpenEnv` export adapter, and `Qwen4` native OpenAI tool calling (`fdd1ec33`), plus Campaign 12 (`Qwen4-35B-A3B`) evals, Yukon `mlx.fast` integration, `regents-cli 2.0.2` (`41` live Techtree MCP tools, zero `--input -`), public links to `https://regents.sh/techtree` and `https://github.com/regents-ai/techtree`, and sibling focus product **Regents Cloak** (`0.9.3 Beta`).
  - Updated `README.md`, `AGENTS.md`, `cli/AGENTS.md`, `cli/README.md`, `docs/feature-map.md`, `docs/tools.md`, and `docs/regents-cli-plan.md` with current operational invariants (isolated worktrees, zero `.env` reads/secret logging, private 6PN/Flycast Fileverse, strict COGS/Stripe cost-scrubbing, and zero tight `gh run watch` loops).

## 2026-12-11 — Forecast runs never swap methods; checks find sibling repositories by layout

- **A statistical forecast that fails now fails the run.** `runners/colab_gpu/forecast_foundation.py`
  no longer hands a series to `SeasonalNaive` when AutoETS, AutoARIMA or AutoTheta cannot fit it, no
  longer replaces a failed or non-finite forecast with `evaluate.forecast_seasonal_naive`, and no
  longer fills a missing 50% or 80% interval with the median. Before, those forecasts were scored and
  stamped under the chosen model's name. Run locally with `statsforecast==2.1.1`: on
  `samples/forecasting` (all three models) and `samples/forecasting-agent-workload` (AutoETS,
  AutoTheta) the predictions file is byte-identical before and after; on a series no model can fit,
  the old worker exited 0 with predictions and the new one stops with `no model able to be fitted`.
- **No home-folder paths in the checks.** `runners/test_nvidia_integrations.py`,
  `runners/verify_adversarial_invariants.py` and `platform/scripts/verify_invariants.exs` find the
  `cloak` and `regents-cli` checkouts in the nearest enclosing `repos/` folder, the way
  `everystate_conform.find_everystate` already walks up for its binary, and
  `samples/experiments/2026-11-opus/check.py` finds `runners/measure` from its own location.
  `verify_invariants.exs` used to skip its two regents-cli cross-checks without a word when the
  hardcoded folder was missing and still print `[PASS] … regents-cli cross-repo contract`; it now
  stops there. The two Python checks keep their announced skips.
- **`make check` runs the plugin and runner checks.** `check-plugins` joins `check`, as the README
  already said. In a fresh checkout it needs `runners/environment_check` and
  `runners/skill_evaluator` synced once (`uv sync --frozen --project …`); with both synced all 39
  tests pass, the Cloak conformance check included.
- Not changed: `scripts/regent-ui-update` and `skills/regent-workflow/scripts/worktrees.py` still
  hold a home-folder path. Nothing calls either; removing them is the lane owner's call.

## 2026-12-11 — Shared libraries move to elixir-utils `a5afa2b` and design-system `e52a315`

- **Agent sign-in key.** `platform/mix.exs` pins elixir-utils
  `a5afa2b96ac2535c6414cc37081f69264b3c9956` (was `02a7a97f`). With it the site sends its own key
  at the sign-in service with each agent request it asks the service to check, which the service
  requires since 10 December. The key is `SIWA_SERVER_KEY`, now in the settings table of
  `platform/README.md`. Nothing else about sign-in changes.
- **Antigravity.** The same pin adds Antigravity to the agents a person can pair. `/agents/antigravity`
  and its `skill.md` serve `platform/priv/public/agents/antigravity.md`, ash-template's guide with
  this site's names, and the pairing box notes count eleven agents.
- **Dependency advisories.** `mix hex.audit` reported five advisories on main: ash 3.39.2
  (EEF-CVE-2026-141127, EEF-CVE-2026-118894), decimal 3.2.0 (EEF-CVE-2026-137152), phoenix 1.8.17
  (EEF-CVE-2026-121807) and phoenix_live_view 1.2.15 (EEF-CVE-2026-144442). Only those move: ash
  3.40.1, decimal 3.2.1 (pinned in `platform/mix.exs`), phoenix 1.8.18 and phoenix_live_view 1.2.16.
  hpax 1.1.0 gained three advisories on 11 December (EEF-CVE-2026-129527, EEF-CVE-2026-139970,
  EEF-CVE-2026-144493) and moves to 1.1.1, released the same day. plug moves from 1.20.4 to 1.20.5,
  as in ash-template; it carries no advisory.
- **regents-cli 2.0.2.** `REGENTS_CLI_REV` in `Makefile`, the install lines in
  `platform/priv/public/agents.md`, `platform/priv/public/llms.md` and `cli/COMMANDS.md`, and
  `platform/priv/capabilities.json` name release 2.0.2 (tag commit `65992d5c`).
- **Design system `e52a315`: the rounded look.** `@design_system_ref` moves from `9f20103e` to
  `e52a31536bda35ccb2a0a8be9f24885c698089f8`, which drops the cut corners and the variables behind
  them. The site follows the design system's style check, as ash-template did:
  - Hex colours in site styles name the design-system token with the same value (103 values in 13
    files). The home page's glass tint takes `--rg-overlay-datascape-glass`, added to the design
    system for it in `e52a315`. The two clear gradient stops in `wonders.css` are written from their token with no
    opacity and draw pixel for pixel as before.
  - Controls that used the removed `--radius` (square) take the shared radii: buttons and fields
    `--radius-md`, the sign-in status panel `--radius-lg`, switches and progress bars fully round.
  - Hover styles apply only with a mouse; keyboard focus keeps them everywhere.
  - Springy easing becomes the shared ease-out with the same durations, and the Keyfleet hero is
    `100svh` tall.
  - The hero button's ring, the code card frame and the buttons lab's waiting and done edges are
    rounded; the lab's edges are drawn in the words' colour.
  - Lines on one side of a rounded control would draw as curved fragments, so the header's dividers
    beside the brand and the mobile menu button and the line under the mobile menu's close button
    are removed, as in ash-template's header. The sidebar's current page keeps its signal bar, which
    now runs along the straight part of the row's edge. The motion lab's picker becomes rounded
    options inside one outlined group, with the same colours.
  - Variables the design system no longer reads are removed with their last use: the button border,
    mark and shimmer colours in `tokens/root.css` and `home.css`, the code card's dialog cut colours,
    and the showcase's shimmer colour control.
  - The WebGPU pictures share one device through the design system's page device, as ash-template
    does since `d7f9d3d8`.
  - Fields keep the design system's 16px minimum text size on touch screens: the site's base button
    and field rule and the search field no longer set their own font.
  - The error page uses the design system's `rg-utility-page` body class.
  - Menus, tips and panels show the design system's soft shadows, which were none in `9f20103e`.
- Not changed: the six new credo_ash checks are not switched on in `platform/.credo.exs`;
  `platform/priv/showcase.css` keeps its square corners; `mix sobelow` still stops on the three
  low-confidence findings in `platform/lib/uplift_factory/factory/goal_campaign.ex` that main has
  carried since `6187c84b`.
- No migration. No hosted site, so nothing to release.
