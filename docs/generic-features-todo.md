# Generic features to add to the template

Founder request, 2026-10-02: the template must show, simply and in the standard way,
how a page reaches the server and the database, how background jobs run, how chat
rooms work, and how agents use the site through WebMCP and Jev model decisions. This list
records what the template has today and what each feature still needs. Every item
follows `skills/elixir-stack` (standard tool for each part) and `skills/ash-stack`.

## 1. Page to server to database, end to end

Today: sign-in and the account page go LiveView → `UpliftFactoryWeb.Read` (`start_async`)
→ Ash code interface → AshPostgres, and the session controller goes through
`SessionAuthority`. The showcase's `Sample` resource uses the Simple data layer, so no
example saves anything a person types.

To do:
- [x] One small product resource on AshPostgres (for example a note owned by the
      signed-in account), with a migration from `mix ash.codegen`, a policy, and a code
      interface on the domain.
- [x] A LiveView page with an action-bound `AshPhoenix.Form` (validate on change, create
      and update on submit, errors kept on the form) and a stream for the list.
- [x] Open pages hear about changes through `Phoenix.PubSub` (Ash `pub_sub` notifier),
      so a second tab updates without reloading.
- [x] The same action reachable over the JSON API and listed in the OpenAPI contract,
      so page, API and agents share one action.
- Done when: a signed-in person creates, edits and lists their notes; another account
  cannot read them; a second open tab updates live.
- Built 2026-10-02 on branch `feat/notes`: `UpliftFactory.Notes.Note`, the `/notes` page
  (`NotesLive` inside `ShellLive`) and `/api/v1/notes` (`NotesController`), all through
  the same actions and policies.

## 2. Background jobs with Oban

Today: Oban and AshOban run in the site's own schema, and saving a note posts the save
to an address the site owner sets (`UPLIFT_FACTORY_NOTES_WEBHOOK_URL`). The rules and
recipes are in `skills/elixir-stack/references/oban.md`.

To do:
- [x] Add `oban` and `ash_oban`; one Oban instance in the site's own schema
      (`prefix: "uplift_factory_app"`), its migration with the same prefix, top-level
      `pruner:` and `lifeline:`. Queues hear of new jobs through `Oban.Notifiers.PG`.
      The template has no test environment, so there is no `testing: :manual` setting.
- [x] One AshOban trigger on the note resource (`send_webhook`): every create and edit
      queues one job in its own transaction while the address is set, with
      `max_attempts 5` and an `on_error` action (`webhook_failed`) that records the final
      failure on the note. Each job carries the save's `revision`, so jobs are unique
      per save rather than per note, and an outcome is recorded only while the note is
      still at that save. No minute sweep: no save can lose its job.
- [x] The call to another website (`UpliftFactory.Notes.Webhook`) uses Req in a
      `before_action` of a `transaction? false` action, so it runs outside any
      transaction. A 2xx answer is `:ok`, 429 snoozes for Retry-After up to an hour (a
      longer pause fails the try), a removed address cancels, anything else fails and
      retries. The `webhook-id` header is the same on
      every attempt at one save, so running twice is harmless at the receiving end.
- [x] A slow-calls queue (`outside_calls`) separate from the default queue; job
      outcomes and run times in the Prometheus metrics.
- Done when: saving a note queues exactly one job in the same transaction, a forced
  failure retries with backoff and then records the failure, and a rolled-back save
  queues nothing. (Met 3 Oct 2026 on `feat/oban`, local: also checked a 429 pause, an
  older job finishing after a newer save, a deleted note, and no address set.)

## 3. Chat rooms

Today: `/rooms/general` and `/rooms/help` are live chat rooms. Anyone can read them,
a signed-in person can post, edit and delete their own messages, and anyone signed in
can mute another person so that person's messages stay out of every room they read.

To do:
- [x] `Message` (`room_messages`) and `Mute` (`room_mutes`) resources on AshPostgres
      with policies: anyone reads, a signed-in person posts, only the author edits or
      deletes, only the muter sees or lifts a mute. Rooms are a fixed list in
      `UpliftFactory.Rooms.Room` (decided 2026-10-03), so there is no room table or slug
      identity; a message stores its room's slug, checked against that list. Messages
      page newest first by keyset (`inserted_at`, `id`), indexed on `[room, inserted_at]`.
- [x] A room page (`RoomsLive` inside `ShellLive`): messages as a stream through the
      shared `Regent.Discussion` posts, a post form bound to the `post` action, every
      post, edit and delete pushed to each open page of the room through the Ash
      `pub_sub` notifier, and `Phoenix.Presence` (`UpliftFactoryWeb.Presence`) for who
      is here, counting a person once however many tabs they have open.
- [x] Posting limit through the existing limiter (`room_post_rate_limit`, 10 a minute),
      counted when a post is saved. Moderation is per reader, decided 2026-10-03: only
      an author removes their message, and any signed-in person mutes any other
      (`mute` action, muted from one of their messages so no page handles another
      account's id); the read leaves out muted authors and "Here now" hides them.
- [x] Agents can read a room and post (with sign-in) through the WebMCP tools in item 4
      (`room_read`, `room_post`, built 4 Oct 2026 on `feat/agents`).
- Done when: two browsers in one room see each other's messages and presence at once,
  a signed-out visitor can read but not post, and reloads show the saved history.
  (Met 3 Oct 2026 on `feat/rooms`, local, with two signed-in browsers and a visitor:
  also checked live edits and deletes, mute hiding a person in every room and after a
  reload, unmute, the posting limit, and a 404 for an unknown room.)

## 4. Agents: WebMCP and Jev decisions

Today (on `feat/agents`, local): WebMCP ships seven tools from `priv/tool_manifest.json`
through `assets/js/public_tools.ts`: `about`, `docs`, `notes_list`, `notes_get`,
`notes_create`, `room_read` and `room_post`. Each saved note is given a label by Jev
(idea, task, question, reference or other), shown on the notes page, in the API and
through the tools, and the writer can say once whether it fits. Before this the
template made no model calls. OpenAI's own
decisions API is not public yet, so model decisions use Jev, the classifier Patchbay
already runs: OpenRouter's decisions endpoint (`/api/alpha/decisions`, model
`~typesafe/jev-latest`), which answers each question with one of the keys it was given
and a confidence. Patchbay's version (`repos/patchbay/platform/lib/patchbay/forum/jev.ex`,
`assist/known_fix_pick.ex`, `assist/judge.ex`) is the donor.

To do:
- [x] WebMCP tools that act for the signed-in person (create a note, post in a room),
      going through the same Ash actions and policies as the page, and refusing clearly
      when signed out. They call `/tools/...` routes (`PageToolsController`) on the
      page's own session cookie and CSRF token; writes carry no `readOnlyHint` (the
      draft has no `readOnlyHint: false`), `room_post` is marked `consequentialHint`,
      and a write whose answer never arrived reports `outcome_unknown` with how to check.
- [x] A Jev client in elixir-utils (decided below): `regent_jev`, on branch `feat/jev`
      at `f9bc17c`, not pushed yet. `RegentJev.decide(state, questions, model:)` returns
      `{:ok, %Decision{answers, model, usage, cost_usd}}` only when every answer is one
      of the offered keys, otherwise `{:error, %Error{reason: {:unexpected_answer, name}}}`
      with the billed usage. Req through `regent_http`, endpoint and
      `OPENROUTER_API_KEY` read once in `config/runtime.exs`, a short receive timeout,
      no Req retries (Oban retries).
- [x] One decision example on the note resource ("which label fits this note?"), held in
      a `Decision` resource (`note_decisions`): note, question, offered keys, choice,
      confidence, model, tokens, cost, state, failure, inserted_at. The decision row is created in the same
      transaction as the change that asks for it, and an AshOban trigger runs the Jev call
      outside any transaction (`max_attempts: 3`, an `on_error` action that records the
      failure, unique per decision). The page hears the answer through PubSub.
- [x] Spending limits as Ash rules, not plain functions (`UnderDailyBudget`, 500
      questions a day by default, under an advisory lock so two saves cannot both take
      the last one; past it a note saves with no label): a daily model-call budget counted
      from decision rows (every Jev question counts, not every run), checked by a policy
      on the create action, with the counting index in the migration.
- [x] Feedback: one "fits / doesn't fit" report per decision, stored on the row; a second
      report is refused inside the `UPDATE` (`RateOnce`, an atomic validation).
- [x] `:telemetry` on every Jev call (duration, outcome, tokens, cost) feeding the
      existing Prometheus reporter (`uplift_factory_jev_*`; cost is a histogram in
      billionths of a dollar, so its running total is exact).
- Done when: saving a note queues exactly one Jev job, a browser agent can read the
  chosen label through WebMCP while signed in, the decision row shows the model, tokens
  and cost, a forced failure retries and then records the failure, and a rolled-back
  save queues nothing.
  (Met 4 Oct 2026 on `feat/agents`, local, against a stand-in for OpenRouter: one save
  gave one decision and one job; the answer recorded model, 480/70 tokens and its cost;
  a server error was asked three times and then recorded as failed; a rolled-back save
  left no job and no decision; a signed-in browser agent created a note and read its
  label through `notes_get`; the label appeared live in two tabs. No paid call made.)

What this improves on Patchbay (also worth taking back there): Patchbay runs Jev from a
hand-built in-memory queue (`assist/runner.ex`) that loses queued paid runs on a deploy
and a polling GenServer (`forum/jev_reader.ex`); it records no cost or tokens and emits
no telemetry; its help caps are counted without a lock and its model budget counts one
run as one call although a run can ask up to 14 questions; endpoint and model are
hard-coded and the key is read with `System.get_env` at call time; a decision's report
can be overwritten by anyone holding its id; `assist_decisions` has no indexes for the
counts it runs on every request.

## Decided

- 2026-10-02: the Jev client is a small shared package in elixir-utils beside
  `regent_http` (request, answer checks, telemetry); each site keeps its own jobs,
  tables and limits. Patchbay can switch to it.
- 2026-10-02: notes are what people wrote, a protected category. If the template ever
  runs against the shared production database, `uplift_factory_app.notes` goes on
  `regent_guard.protected_tables` first.
- 2026-10-03: rooms are a fixed list the site sets; only an author removes their own
  message; any signed-in person can mute any other, hiding that person's messages in
  every room for them; a name is the display name, or the short wallet address.
- 2026-10-04 (defaults chosen while building, for Sean to confirm): labels are idea,
  task, question, reference and other; the site asks Jev at most 500 questions a day;
  the model is `~typesafe/jev-latest`; the tools are `notes_list`, `notes_get`,
  `notes_create`, `room_read` and `room_post`, behind `/tools`.

## 5. Sign-in for connected apps (ChatGPT, Codex, Claude): held

Held 12 Oct 2026 until Sean accepts the template account system (Sean's rulings of
12 Oct and 76 b; recorded by the orchestrator as CONNECTOR-AUTH-1 b). Nothing had been built at that time.
Techtree's first milestone does not wait on it.

14 Oct 2026: Sean authorized “Build the shared Boruta/Privy service locally” for
the Patchbay plugin. A bounded, disabled reference now lives in
[oauth-reference.md](oauth-reference.md). This does not release the broader
connected-app backlog or authorize publishing.

To do, once released from hold:
- [ ] An OAuth sign-in service in the template on Boruta, with Privy sign-in as its
      login step and a consent page; connected apps register and sign in the standard
      way (discovery documents, PKCE, client registration). Privy's agent approval
      cannot do this: it has no discovery documents or client registration.
- [ ] A connected-apps list with Revoke on Account.
- [ ] Nested input checking (JSON Schema) for connected apps in elixir-utils
      `agent_access`; today `public_tools.ts` checks flat fields only and
      `signed_tools.ts` caps only depth and size.
- Size: about 3 to 5 days plus Sentinel's review, then about 1 day for the input
  checking. Sites take it after the template.

## Order

Agreed 2026-10-02: 1 → 2 → 3 → 4, since each later item reuses the earlier ones.
