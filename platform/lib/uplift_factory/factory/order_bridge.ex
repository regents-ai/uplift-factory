defmodule UpliftFactory.Factory.OrderBridge do
  @moduledoc """
  Env-gated Oban bridge between a public Techtree site and this private factory
  (per `docs/handoffs/techtree-four-lanes-2026-11-15.md` §6.5).

  Stays completely inert unless `:factory_site_bridge` is configured at runtime
  (`UPLIFT_FACTORY_SITE_URL` and `UPLIFT_FACTORY_OPERATOR_TOKEN_FILE` in
  `config/runtime.exs`). Credentials are read from a local file path on demand
  and never logged or placed on a command line. Outbound HTTP requests disable
  redirects (`redirect: false`) per template security rules.

  Exact-once invariants:

  1. `claim_paid_orders/0`: fetches paid orders from `GET <site><path_prefix>?state=paid`
     (default `path_prefix`: `/api/v1/techtree/factory/orders`, configurable via
     `UPLIFT_FACTORY_ORDERS_PATH_PREFIX`). Before claiming, checks Postgres by
     `external_order_id` (`unique_external_order_id`) so duplicate polls never
     spawn duplicate jobs. Unpacks claimed archives durably under
     `<workspaces>/_orders/<slug>` with a `.claimed` marker so a crash between
     `POST /claim` and `open_line` recovers without double-claiming or silently
     orphaning paid orders. Paid and running Skills pilots are discoverable
     by their offer. A durable Oban job is inserted before the replayable claim.
     Any ingest error is returned to Oban for retry.
  2. `deliver_job/2`: idempotent via `job.delivered_at`; enforces
     `Runbook.may_deliver?/1` when `auto: true`, builds the verified
     `uplift-package/2` archive via `Factory.build_package/2`, posts archive +
     sha256 to `POST <site><path_prefix>/<order_id>/deliver`, and stamps
     `delivered_at` only on HTTP `2xx`.
  """

  use Oban.Worker,
    queue: :outside_calls,
    max_attempts: 5,
    unique: [
      period: 120,
      keys: [:action, :order_id],
      states: [:available, :scheduled, :retryable]
    ]

  alias UpliftFactory.Actors.System, as: SystemActor
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{AdoptionGate, Autopilot, FencedRecovery, ManagedOrder, Workspace}

  @default_path_prefix "/api/v1/techtree/factory/orders"
  @max_archive_bytes 5 * 1024 * 1024
  @max_unpacked_bytes 25 * 1024 * 1024
  @max_tar_entries 2_000
  @deliver_timeout_ms 180_000
  @claimed_marker ".claimed"
  @material_subdir "material"

  @doc "True when site URL and operator token (file or env) are configured."
  @spec enabled?() :: boolean()
  def enabled? do
    case config() do
      %{site_url: url, token_file: file} when is_binary(url) and is_binary(file) -> true
      %{site_url: url, token_env: var} when is_binary(url) and is_binary(var) -> true
      _other -> false
    end
  end

  @doc """
  Active FencedRecovery rollout mode for live OrderBridge operations.

  Defaults strictly to `:shadow` (audit & shadow recommendation only without
  blocking existing flows). Opt in to `:canary` via application config
  `:order_bridge_fenced_recovery_mode` or env `UPLIFT_ORDER_BRIDGE_FENCED_RECOVERY_MODE=canary`.
  """
  @spec fenced_recovery_mode() :: FencedRecovery.mode()
  def fenced_recovery_mode do
    case Application.get_env(:uplift_factory, :order_bridge_fenced_recovery_mode) do
      :canary ->
        :canary

      :shadow ->
        :shadow

      _other ->
        if System.get_env("UPLIFT_ORDER_BRIDGE_FENCED_RECOVERY_MODE") == "canary",
          do: :canary,
          else: :shadow
    end
  end

  @doc """
  Composes the Poll-Freshness Guard with `FencedRecovery.authorize_replacement/2`
  using the active `fenced_recovery_mode/0` (or explicit `:mode` in `fenced_state`).

  In `:shadow` mode, returns `{:shadow, %{poll_decision: ..., proposal: ...}, next_state}`
  whenever poll freshness passes and logs shadow audit events without mutating
  generation or reservation counters. In `:canary` mode, enforces full R26/R27
  generation CAS, spend reservation, ambiguous-ACK freeze, and archive guards.
  """
  @spec evaluate_fenced_replacement(map(), map()) ::
          {:ok, map(), map()} | {:shadow, map(), map()} | {:error, atom(), map()}
  def evaluate_fenced_replacement(fenced_state, req)
      when is_map(fenced_state) and is_map(req) do
    launched = Map.get(req, :worker_launched_at)
    polled = Map.get(req, :latest_poll_at)
    active = Map.get(req, :active_workers, 0)
    poll_opts = [active_workers: active, fresh_poll_fn: Map.get(req, :fresh_poll_fn)]

    {poll_result, effective_req} = resolve_poll_and_req(launched, polled, poll_opts, req)

    case {poll_result, FencedRecovery.authorize_replacement(fenced_state, effective_req)} do
      {{:ok, :allow_replacement, poll_info}, {:shadow, proposal, next_state}} ->
        {:shadow, %{poll: poll_info, proposal: proposal, mode: :shadow}, next_state}

      {{:ok, :allow_replacement, poll_info}, {:ok, intent, next_state}} ->
        {:ok, %{poll: poll_info, intent: intent, mode: :canary}, next_state}

      {_poll, {:error, reason, next_state}} ->
        {:error, reason, next_state}

      {{:ok, :keep_running, _poll_info}, {_, _detail, next_state}} ->
        {:error, :active_workers_or_pending_work, next_state}

      {{:error, {:stale_poll_refused, _poll_info}}, {_, _detail, next_state}} ->
        {:error, :stale_or_incomplete_worker_poll, next_state}
    end
  end

  defp resolve_poll_and_req(launched, polled, poll_opts, req) do
    poll_result = guard_replacement_launch(launched, polled, poll_opts)

    info =
      case poll_result do
        {:ok, _status, poll_info} -> poll_info
        {:error, {:stale_poll_refused, poll_info}} -> poll_info
      end

    updated_req =
      req
      |> Map.put(:worker_launched_us, timestamp_to_us(info.worker_launched_at))
      |> Map.put(:latest_poll_us, timestamp_to_us(info.latest_poll_at))
      |> Map.put(:active_workers, info.reported_active_workers)

    {poll_result, updated_req}
  end

  defp timestamp_to_us(%DateTime{} = dt), do: DateTime.to_unix(dt, :microsecond)
  defp timestamp_to_us(i) when is_integer(i), do: i
  defp timestamp_to_us(_), do: nil

  @doc """
  Isolates a delivery upload failure to `:retry_delivery_only` via `FencedRecovery` (R30),
  guaranteeing completed compute work is never rebuilt when upload fails.
  """
  @spec record_delivery_failure_fenced(map(), String.t()) :: {:retry_delivery_only, map()}
  def record_delivery_failure_fenced(fenced_state, error) when is_map(fenced_state) do
    FencedRecovery.record_delivery_failure(fenced_state, to_string(error))
  end

  @doc """
  Graduated Environment Guard 1 (Poll-Freshness Guard — read-only):

  Refuses launching a replacement worker when `latest_poll_at` is nil or older
  than `worker_launched_at`. Forces a fresh poll first so stale `0`-worker polls
  never trigger duplicate launches.
  """
  @spec check_poll_freshness(
          DateTime.t() | integer() | String.t(),
          DateTime.t() | integer() | String.t() | nil,
          non_neg_integer()
        ) ::
          {:stale_poll | :worker_active | :fresh_zero, map()}
  def check_poll_freshness(worker_launched_at, latest_poll_at, reported_active_workers \\ 0) do
    launched_us = normalize_timestamp_us(worker_launched_at)
    poll_us = normalize_timestamp_us(latest_poll_at)

    cond do
      is_nil(launched_us) or is_nil(poll_us) or poll_us < launched_us ->
        {:stale_poll,
         %{
           allow_replacement: false,
           action: :force_fresh_poll_first,
           stale_poll: true,
           worker_launched_at: worker_launched_at,
           latest_poll_at: latest_poll_at,
           reported_active_workers: reported_active_workers,
           reason:
             "Latest health/session poll is older than worker launch timestamp; refuse replacement launch and force a fresh poll first."
         }}

      reported_active_workers > 0 ->
        {:worker_active,
         %{
           allow_replacement: false,
           action: :keep_running,
           stale_poll: false,
           worker_launched_at: worker_launched_at,
           latest_poll_at: latest_poll_at,
           reported_active_workers: reported_active_workers,
           reason: "Fresh poll confirms worker is active; do not launch a replacement."
         }}

      true ->
        {:fresh_zero,
         %{
           allow_replacement: true,
           action: :allow_replacement,
           stale_poll: false,
           worker_launched_at: worker_launched_at,
           latest_poll_at: latest_poll_at,
           reported_active_workers: 0,
           reason: "Fresh post-launch poll confirms zero active workers; replacement permitted."
         }}
    end
  end

  @doc """
  Enforces the Poll-Freshness Guard before launching a replacement worker.

  When the current poll is stale (`latest_poll_at < worker_launched_at`), refuses
  immediately unless `:fresh_poll_fn` is provided to force one fresh poll first
  and re-check freshness.
  """
  @spec guard_replacement_launch(
          DateTime.t() | integer() | String.t(),
          DateTime.t() | integer() | String.t() | nil,
          keyword()
        ) ::
          {:ok, :allow_replacement, map()}
          | {:ok, :keep_running, map()}
          | {:error, {:stale_poll_refused, map()}}
  def guard_replacement_launch(worker_launched_at, latest_poll_at, opts \\ []) do
    active = Keyword.get(opts, :reported_active_workers, 0)
    fresh_poll_fn = Keyword.get(opts, :fresh_poll_fn)

    case check_poll_freshness(worker_launched_at, latest_poll_at, active) do
      {:fresh_zero, info} ->
        {:ok, :allow_replacement, info}

      {:worker_active, info} ->
        {:ok, :keep_running, info}

      {:stale_poll, stale_info} when is_function(fresh_poll_fn, 0) ->
        recheck_fresh_poll(worker_launched_at, stale_info, fresh_poll_fn.())

      {:stale_poll, stale_info} ->
        {:error, {:stale_poll_refused, Map.put(stale_info, :forced_fresh_poll, false)}}
    end
  end

  defp recheck_fresh_poll(worker_launched_at, _stale_info, {fresh_ts, fresh_active}) do
    case check_poll_freshness(worker_launched_at, fresh_ts, fresh_active) do
      {:fresh_zero, info} ->
        {:ok, :allow_replacement, Map.put(info, :forced_fresh_poll, true)}

      {:worker_active, info} ->
        {:ok, :keep_running, Map.put(info, :forced_fresh_poll, true)}

      {:stale_poll, still_stale} ->
        {:error, {:stale_poll_refused, Map.put(still_stale, :forced_fresh_poll, true)}}
    end
  end

  defp recheck_fresh_poll(_worker_launched_at, stale_info, _other) do
    {:error, {:stale_poll_refused, Map.put(stale_info, :forced_fresh_poll, true)}}
  end

  @doc """
  Graduated Environment Guard 2 (Intact-Archive Recovery Guard — strictly read-only):

  When a remote SSH/Colab session drops or goes silent, inspects checkpoint
  progression and verifies whether the target output archive already exists
  intact on disk before allowing kill/restart from scratch.
  """
  @spec inspect_dropped_order_archive(String.t() | nil, keyword()) ::
          {:recover_existing_archive | :wait_for_checkpoint | :restart_allowed, map()}
  # Path is validated against the job's workspace or caller-supplied archive target.
  # sobelow_skip ["Traversal.FileModule"]
  def inspect_dropped_order_archive(archive_path, opts \\ []) do
    expected_sha256 = Keyword.get(opts, :expected_sha256)
    checkpoints = Keyword.get(opts, :checkpoint_history, [])
    advancing? = checkpoints_advancing?(checkpoints)

    case check_intact_archive_on_disk(archive_path, expected_sha256) do
      {:ok, archive_info} ->
        {:recover_existing_archive,
         Map.merge(archive_info, %{
           action: :recover_and_verify,
           intact_archive: true,
           checkpoints_advancing: advancing?,
           kill_or_restart: false,
           reason:
             "Intact verified output archive already exists on disk; recover and run remaining checks instead of restarting from scratch."
         })}

      {:error, reason} when advancing? ->
        {:wait_for_checkpoint,
         %{
           action: :back_off_and_monitor,
           archive_path: archive_path,
           archive_status: reason,
           intact_archive: false,
           checkpoints_advancing: true,
           kill_or_restart: false,
           reason:
             "Checkpoints are actively advancing; back off and monitor instead of killing or restarting."
         }}

      {:error, reason} ->
        {:restart_allowed,
         %{
           action: :safe_to_restart,
           archive_path: archive_path,
           archive_status: reason,
           intact_archive: false,
           checkpoints_advancing: false,
           kill_or_restart: true,
           reason:
             "No intact archive on disk (#{inspect(reason)}) and checkpoints are not advancing; clean restart permitted."
         }}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp check_intact_archive_on_disk(nil, _expected), do: {:error, :no_archive_path}
  defp check_intact_archive_on_disk("", _expected), do: {:error, :no_archive_path}

  # sobelow_skip ["Traversal.FileModule"]
  defp check_intact_archive_on_disk(archive_path, expected_sha256) when is_binary(archive_path) do
    with true <- File.regular?(archive_path) || {:error, :missing_archive},
         {:ok, bytes} <- File.read(archive_path),
         true <- byte_size(bytes) > 0 || {:error, :empty_archive},
         actual_sha = :sha256 |> :crypto.hash(bytes) |> Base.encode16(case: :lower),
         :ok <- verify_expected_digest(actual_sha, expected_sha256),
         :ok <- verify_tar_entries(bytes) do
      {:ok,
       %{
         archive_path: archive_path,
         sha256: actual_sha,
         size_bytes: byte_size(bytes)
       }}
    end
  end

  defp verify_expected_digest(_actual, nil), do: :ok
  defp verify_expected_digest(_actual, ""), do: :ok

  defp verify_expected_digest(actual, expected) when is_binary(expected) do
    clean_expected =
      expected |> String.trim() |> String.downcase() |> String.replace_prefix("sha256:", "")

    if actual == clean_expected, do: :ok, else: {:error, :sha256_mismatch}
  end

  defp checkpoints_advancing?([_, _ | _] = history) do
    steps =
      history
      |> Enum.map(&extract_checkpoint_step/1)
      |> Enum.reject(&is_nil/1)

    case Enum.take(steps, -2) do
      [prev, curr] -> curr > prev
      _ -> false
    end
  end

  defp checkpoints_advancing?(_), do: false

  defp extract_checkpoint_step(n) when is_number(n), do: n * 1.0

  defp extract_checkpoint_step(%{} = m) do
    normalized = Map.new(m, fn {k, v} -> {to_string(k), v} end)
    val = normalized["step"] || normalized["progress"] || normalized["completed"]
    if is_number(val), do: val * 1.0, else: nil
  end

  defp extract_checkpoint_step(_), do: nil

  defp normalize_timestamp_us(%DateTime{} = dt), do: DateTime.to_unix(dt, :microsecond)
  defp normalize_timestamp_us(n) when is_integer(n), do: n
  defp normalize_timestamp_us(n) when is_float(n), do: round(n * 1_000_000)

  defp normalize_timestamp_us(s) when is_binary(s) do
    case DateTime.from_iso8601(String.trim(s)) do
      {:ok, dt, _offset} -> DateTime.to_unix(dt, :microsecond)
      _ -> nil
    end
  end

  defp normalize_timestamp_us(_), do: nil

  @doc "Enqueues an idempotent Oban delivery job for `job_id` / `order_id`."
  @spec enqueue_delivery(String.t(), String.t()) :: {:ok, Oban.Job.t()} | {:error, term()}
  def enqueue_delivery(job_id, order_id) do
    %{"action" => "deliver", "job_id" => job_id, "order_id" => order_id}
    |> new()
    |> Oban.insert()
  end

  @impl Oban.Worker
  def perform(%Oban.Job{args: %{"action" => "claim_pilot", "order" => order}}) do
    with {:ok, cfg} <- fetch_config(), do: ingest_order(cfg, order)
  end

  def perform(%Oban.Job{
        args: %{"action" => "deliver", "job_id" => job_id, "order_id" => order_id}
      }) do
    if enabled?() do
      deliver_job(job_id, order_id)
    else
      :ok
    end
  end

  def perform(%Oban.Job{}) do
    if enabled?() do
      claim_paid_orders()
    else
      :ok
    end
  end

  @doc "Recovers running claims and takes in paid orders and self-serve pilots from the configured site."
  @spec claim_paid_orders() :: :ok | {:error, term()}
  def claim_paid_orders do
    with {:ok, cfg} <- fetch_config() do
      _ = emit_heartbeat(cfg)

      with {:ok, running} <- list_orders(cfg, "running"),
           {:ok, paid} <- list_orders(cfg, "paid") do
        {running_pilots, running_ordinary} = Enum.split_with(running, &pilot?/1)
        {paid_pilots, paid_ordinary} = Enum.split_with(paid, &pilot?/1)
        results = Enum.map(running_pilots ++ paid_pilots, &queue_pilot/1)
        ordinary_result = ingest_all(cfg, running_ordinary ++ paid_ordinary)
        Enum.find(results, ordinary_result, &match?({:error, _}, &1))
      end
    end
  end

  @doc "Reports live worker identity, configured frontier API providers, and GPU tiers to the Techtree site."
  @spec emit_heartbeat(map()) :: :ok
  def emit_heartbeat(cfg) do
    heartbeat_path =
      cfg.path_prefix
      |> String.replace_suffix("/orders", "")
      |> Kernel.<>("/heartbeat")

    _ =
      request(:post, cfg, heartbeat_path,
        receive_timeout: 5_000,
        json: %{
          worker_id: cfg.worker_id,
          providers: live_providers(),
          gpus: live_gpus(),
          host: worker_host()
        }
      )

    :ok
  rescue
    _ -> :ok
  end

  defp pilot?(%{"offer" => nil, "manual_started_at" => t}) when is_binary(t), do: true
  defp pilot?(order), do: ManagedOrder.pilot?(order)

  defp queue_pilot(order) do
    args = %{"action" => "claim_pilot", "order_id" => order["id"], "order" => order}

    unique = [
      period: :infinity,
      keys: [:action, :order_id],
      states: [:available, :scheduled, :executing, :retryable]
    ]

    case Oban.insert(new(args, unique: unique)) do
      {:ok, _job} -> :ok
      {:error, reason} -> {:error, reason}
    end
  end

  defp list_orders(cfg, state) do
    case request(:get, cfg, "#{cfg.path_prefix}?state=#{state}") do
      {:ok, %{status: 200, body: %{"orders" => orders}}} when is_list(orders) -> {:ok, orders}
      {:ok, %{status: 200}} -> {:error, :invalid_orders_response}
      {:ok, %{status: status}} -> {:error, "site returned HTTP #{status}"}
      {:error, reason} -> {:error, reason}
    end
  end

  @doc "Builds the customer package for a reported job and uploads it to the configured Techtree site."
  @spec deliver_job(String.t(), String.t()) :: :ok | {:error, term()}
  # Path comes from the verified Factory Artifact record inside the project's workspace.
  # sobelow_skip ["Traversal.FileModule"]
  def deliver_job(job_id, order_id) do
    actor = %SystemActor{}

    with {:ok, cfg} <- fetch_config(),
         {:ok, job} <-
           Factory.get_job(job_id, load: [:project, steps: :artifacts], actor: actor) do
      do_deliver(cfg, job, order_id, actor)
    end
  end

  defp do_deliver(_cfg, %{external_order_id: job_order}, order_id, _actor)
       when job_order != order_id, do: {:error, :order_does_not_match_job}

  defp do_deliver(_cfg, %{delivered_at: %DateTime{}}, _order_id, _actor), do: :ok

  # sobelow_skip ["Traversal.FileModule"]
  defp do_deliver(cfg, job, order_id, actor) do
    case Autopilot.may_deliver?(job) do
      {:escalate, reason} ->
        if is_nil(job.escalation_reason), do: Factory.escalate_job!(job, reason, actor: actor)
        :ok

      {:hold, :manual} ->
        :ok

      {:ok, :deliver} ->
        with {:ok, artifact} <- ensure_package(job, actor),
             archive_path = Path.join(job.project.workspace, artifact.path),
             {:ok, bytes} <- File.read(archive_path),
             {:ok, trace} <- UpliftFactory.Factory.SkillTrace.for_stage(job),
             _ = maybe_report_adoption_gate_progress(cfg, job, order_id),
             {:ok, %{status: status, body: ack}} when status in 200..299 <-
               request(:post, cfg, "#{cfg.path_prefix}/#{order_id}/deliver",
                 receive_timeout: @deliver_timeout_ms,
                 json:
                   Map.merge(trace, %{
                     job_id: job.id,
                     sha256: artifact.sha256,
                     size_bytes: artifact.size_bytes,
                     filename: Path.basename(archive_path),
                     archive_base64: Base.encode64(bytes)
                   })
               ),
             :ok <- confirm_stage(job, order_id, artifact.sha256, ack),
             {:ok, _marked} <- Factory.mark_delivered(job, actor: actor) do
          :ok
        else
          {:ok, %{status: status}} -> {:error, "delivery returned HTTP #{status}"}
          {:error, reason} -> {:error, reason}
        end
    end
  end

  defp confirm_stage(%{runbook: %{manual_started_at: %DateTime{}}}, id, digest, ack),
    do: verified_stage(id, digest, ack)

  defp confirm_stage(%{runbook: %{skills_pilot_offer: offer}}, id, digest, ack) do
    if ManagedOrder.pilot_offer?(offer), do: verified_stage(id, digest, ack), else: :ok
  end

  defp confirm_stage(%{runbook: %{managed_offer: offer}}, id, digest, ack) do
    if ManagedOrder.pilot_offer?(offer), do: verified_stage(id, digest, ack), else: :ok
  end

  defp confirm_stage(_job, _id, _digest, _ack), do: :ok

  defp verified_stage(id, digest, ack) do
    case ack do
      %{"status" => "staged", "order_id" => ^id, "sha256" => ^digest} -> :ok
      _ -> {:error, :unconfirmed_private_stage}
    end
  end

  defp ensure_package(job, actor) do
    existing =
      job.steps
      |> Enum.flat_map(&(&1.artifacts || []))
      |> Enum.find(&(&1.kind == :package))

    case existing do
      nil -> Factory.build_package(job.id, actor: actor)
      artifact -> {:ok, artifact}
    end
  end

  defp ingest_all(cfg, orders) do
    failures =
      orders
      |> Enum.map(&ingest_order(cfg, &1))
      |> Enum.filter(&match?({:error, _}, &1))

    case failures do
      [] -> :ok
      [{:error, reason} | _rest] -> {:error, reason}
    end
  end

  defp ingest_order(
         cfg,
         %{
           "id" => order_id,
           "project_name" => _name,
           "kind" => kind,
           "title" => _title,
           "customer" => _customer,
           "quote_cents" => _quote_cents
         } = order
       )
       when is_binary(order_id) and
              kind in ["skill", "eval", "environment", "model", "forecasting", "model_climb"] do
    actor = %SystemActor{}

    case Factory.get_job_by_external_order(order_id, actor: actor, not_found_error?: false) do
      {:ok, nil} ->
        # A durable claim queued by the earlier v2 worker can survive an upgrade.
        # Finish that stale request so a subsequent explicit Start can enqueue fresh terms.
        if pilot?(order) and not match?({:ok, _}, order_runbook(order)),
          do: :ok,
          else: open_claimed_order(cfg, order, actor)

      {:ok, existing} ->
        handle_existing_order(cfg, existing)

      {:error, reason} ->
        {:error, reason}
    end
  end

  defp ingest_order(_cfg, _other), do: {:error, :invalid_order_payload}

  defp handle_existing_order(cfg, %{runbook: %{manual_started_at: %DateTime{}}} = job),
    do: resume_pilot(cfg, job)

  defp handle_existing_order(cfg, %{runbook: %{skills_pilot_offer: offer}} = job)
       when is_binary(offer) do
    if ManagedOrder.pilot_offer?(offer), do: resume_pilot(cfg, job), else: :ok
  end

  defp handle_existing_order(cfg, %{runbook: %{managed_offer: offer}} = job)
       when is_binary(offer) do
    if ManagedOrder.pilot_offer?(offer), do: resume_pilot(cfg, job), else: :ok
  end

  defp handle_existing_order(_cfg, _existing), do: :ok

  defp resume_pilot(cfg, %{state: :awaiting_cases} = job) do
    with {:ok, failed} <- Factory.fail_job(job, actor: %SystemActor{}),
         do: notify_failed(cfg, failed)
  end

  defp resume_pilot(cfg, %{delivered_at: nil, state: state} = job)
       when state in [:failed, :cancelled] do
    with {:ok, job} <- Ash.load(job, [:project, steps: :artifacts], actor: %SystemActor{}) do
      handle_failed_pilot(cfg, job)
    end
  end

  defp resume_pilot(cfg, %{state: state, escalation_reason: nil, delivered_at: nil} = job)
       when state in [
              :awaiting_success,
              :awaiting_tasks,
              :awaiting_review,
              :awaiting_training_approval,
              :reported
            ] do
    _ =
      report_progress(
        cfg,
        job.external_order_id,
        Atom.to_string(state),
        "Job #{job.id} active at stage #{state}."
      )

    case UpliftFactory.Factory.Job.Notices.enqueue_autopilot(job) do
      {:ok, _queued} -> :ok
      {:error, reason} -> {:error, reason}
    end
  end

  defp resume_pilot(_cfg, _job), do: :ok

  defp handle_failed_pilot(cfg, job) do
    cond do
      Autopilot.completed_pilot_report?(job.steps) ->
        :ok

      intact_job_package_on_disk?(job) ->
        recover_intact_job_archive(cfg, job)

      true ->
        notify_failed(cfg, job)
    end
  end

  defp recover_intact_job_archive(cfg, job) do
    _ =
      report_progress(
        cfg,
        job.external_order_id,
        "recovering_archive",
        "Intact verified output archive found on disk for job #{job.id}; recovering without restart.",
        %{fenced_recovery_mode: Atom.to_string(fenced_recovery_mode()), retry_delivery_only: true}
      )

    case enqueue_delivery(job.id, job.external_order_id) do
      {:ok, _queued} -> :ok
      {:error, reason} -> {:error, reason}
    end
  end

  defp intact_job_package_on_disk?(job) do
    pkg =
      (job.steps || [])
      |> Enum.flat_map(&(&1.artifacts || []))
      |> Enum.find(&(&1.kind == :package))

    case {pkg, job.project} do
      {%{path: rel, sha256: sha}, %{workspace: ws}} when is_binary(rel) and is_binary(ws) ->
        match?(
          {:recover_existing_archive, _},
          inspect_dropped_order_archive(Path.join(ws, rel), expected_sha256: sha)
        )

      _ ->
        false
    end
  end

  @doc "Sends a best-effort live progress heartbeat to the public Techtree site."
  @spec report_progress(map(), String.t(), String.t(), String.t(), map()) ::
          :ok | {:error, term()}
  def report_progress(cfg, order_id, stage, message, extra \\ %{})
      when is_binary(order_id) and is_binary(stage) and is_binary(message) do
    payload = Map.merge(extra, %{stage: stage, message: message})

    case request(:post, cfg, "#{cfg.path_prefix}/#{order_id}/progress", json: payload) do
      {:ok, %{status: status}} when status in 200..299 -> :ok
      {:ok, %{status: status}} -> {:error, "progress returned HTTP #{status}"}
      {:error, reason} -> {:error, reason}
    end
  end

  defp notify_failed(cfg, job) do
    case request(:post, cfg, "#{cfg.path_prefix}/#{job.external_order_id}/fail",
           json: Map.merge(%{job_id: job.id}, failure_details(job))
         ) do
      {:ok, %{status: status}} when status in 200..299 -> :ok
      {:ok, %{status: status}} -> {:error, "failure notification returned HTTP #{status}"}
      {:error, reason} -> {:error, reason}
    end
  end

  defp failure_details(%{runbook: %{manual_started_at: %DateTime{}}} = job) do
    loaded = Ash.load!(job, [:steps, :project], actor: %SystemActor{})
    {:ok, trace} = UpliftFactory.Factory.SkillTrace.for_stage(loaded)
    Map.put(trace, :run_status, UpliftFactory.Factory.SkillTrace.failure_budget(loaded))
  end

  defp failure_details(_job), do: %{}

  # sobelow_skip ["Traversal.FileModule"]
  defp open_claimed_order(
         cfg,
         %{
           "id" => order_id,
           "project_name" => name,
           "kind" => kind,
           "title" => title,
           "customer" => customer,
           "quote_cents" => quote_cents
         } = order,
         actor
       ) do
    kind_atom = String.to_existing_atom(kind)

    with {:ok, runbook} <- order_runbook(order),
         cap = if(runbook[:manual_started_at], do: runbook.max_gpu_cents, else: quote_cents),
         {:ok, staging_root, material_dir} <- claim_or_reuse_staging(cfg, order_id),
         :ok <- check_pilot_material(runbook, material_dir),
         {:ok, project} <-
           Factory.open_project(
             if(runbook[:manual_started_at], do: "pilot-#{order_id}", else: name),
             kind_atom,
             %{title: title, customer: customer, spend_cap_cents: cap},
             actor: actor
           ),
         {:ok, project} <- ensure_spend_cap(project, cap, actor),
         {:ok, job} <-
           open_line(kind_atom, project.id, material_dir, order_id, runbook, actor) do
      File.rm_rf!(staging_root)

      _ =
        report_progress(
          cfg,
          order_id,
          "claimed",
          "Job #{job.id} opened in Uplift Factory.",
          claimed_progress_extra(runbook)
        )

      :ok
    else
      {:error, reason} -> {:error, {order_id, reason}}
    end
  end

  defp ensure_spend_cap(project, quote_cents, actor)
       when is_integer(quote_cents) and quote_cents > project.spend_cap_cents do
    Factory.set_spend_cap(project, quote_cents, actor: actor)
  end

  defp ensure_spend_cap(project, _quote_cents, _actor), do: {:ok, project}

  # Persists the claimed archive under `<workspaces>/_orders/<slug>/material` with
  # a sibling `.claimed` marker (outside the material folder so `OpenIntake` never
  # copies it into customer workspaces). A crash between `POST /claim` and
  # `open_line` recovers idempotently without re-claiming.
  # sobelow_skip ["Traversal.FileModule"]
  defp claim_or_reuse_staging(cfg, order_id) do
    dir = staging_dir(order_id)
    material_dir = Path.join(dir, @material_subdir)
    marker = Path.join(dir, @claimed_marker)

    if File.exists?(marker) and File.dir?(material_dir) do
      {:ok, dir, resolve_material_root(material_dir)}
    else
      with {:ok, %{status: 200, body: body}} when is_binary(body) <-
             request(:post, cfg, "#{cfg.path_prefix}/#{order_id}/claim", decode_body: false),
           :ok <- check_archive_size(body),
           {:ok, ^material_dir} <- unpack_safely(dir, material_dir, body) do
        File.write!(marker, order_id)
        {:ok, dir, resolve_material_root(material_dir)}
      else
        {:ok, %{status: status}} -> {:error, "claim returned HTTP #{status}"}
        {:error, reason} -> {:error, reason}
      end
    end
  end

  defp check_archive_size(bytes) when byte_size(bytes) <= @max_archive_bytes, do: :ok
  defp check_archive_size(_bytes), do: {:error, :archive_too_large}

  defp open_line(:skill, project_id, dir, order_id, runbook, actor),
    do:
      Factory.open_skill(project_id, dir, %{external_order_id: order_id, runbook: runbook},
        actor: actor
      )

  defp open_line(:eval, project_id, dir, order_id, runbook, actor),
    do:
      open_eval_line(
        project_id,
        dir,
        %{external_order_id: order_id, runbook: runbook},
        runbook[:managed_offer],
        actor
      )

  defp open_line(:environment, project_id, dir, order_id, runbook, actor),
    do:
      Factory.open_environment(project_id, dir, %{external_order_id: order_id, runbook: runbook},
        actor: actor
      )

  defp open_line(:model, project_id, dir, order_id, runbook, actor) do
    params = %{external_order_id: order_id, runbook: runbook}

    if ManagedOrder.codebase_rl_offer?(runbook[:managed_offer]) do
      Factory.open_codebase_rl(project_id, dir, params, actor: actor)
    else
      Factory.open_model(project_id, dir, params, actor: actor)
    end
  end

  defp open_line(:forecasting, project_id, dir, order_id, runbook, actor),
    do:
      Factory.open_forecasting(project_id, dir, %{external_order_id: order_id, runbook: runbook},
        actor: actor
      )

  defp open_line(:model_climb, project_id, dir, order_id, runbook, actor),
    do:
      Factory.open_model_climb(project_id, dir, %{external_order_id: order_id, runbook: runbook},
        actor: actor
      )

  defp open_eval_line(project_id, dir, params, offer, actor) do
    cond do
      ManagedOrder.agent_bench_offer?(offer) ->
        Factory.open_agent_bench(project_id, dir, params, actor: actor)

      ManagedOrder.trace_autofa_offer?(offer) ->
        Factory.open_trace_autofa(project_id, dir, params, actor: actor)

      true ->
        Factory.open_eval(project_id, dir, params, actor: actor)
    end
  end

  defp order_runbook(%{"offer" => offer} = order) when is_binary(offer) do
    cond do
      ManagedOrder.pilot?(order) -> ManagedOrder.runbook(order)
      String.contains?(offer, ["-pilot-", "-uplift-"]) -> {:error, :unknown_pilot_offer}
      true -> {:ok, parse_runbook(order["runbook"])}
    end
  end

  # An existing custom quote retains its original supervised terms. A founder
  # start binds its approved cap and private stage without activating a new offer.
  defp order_runbook(
         %{
           "offer" => nil,
           "manual_started_at" => ts,
           "cogs_cap_cents" => cap,
           "runbook" => %{"max_gpu_cents" => cap, "auto_deliver" => false} = raw
         } = order
       )
       when is_integer(cap) and cap > 0 and is_binary(ts) do
    case DateTime.from_iso8601(ts) do
      {:ok, at, 0} ->
        {:ok,
         Map.merge(parse_runbook(raw), %{manual_started_at: at, order_success: order["success"]})}

      _ ->
        {:error, :invalid_manual_start_or_price}
    end
  end

  defp order_runbook(%{"offer" => nil, "manual_started_at" => t}) when is_binary(t),
    do: {:error, :invalid_manual_start_or_price}

  defp order_runbook(order), do: {:ok, parse_runbook(order["runbook"])}

  @doc false
  # sobelow_skip ["Traversal.FileModule"]
  def check_pilot_material(%{skills_pilot_success: _} = runbook, dir) do
    env_mode = Map.get(runbook, :env_mode)
    has_proposed? = File.regular?(Path.join(dir, "PROPOSED_SKILL.md"))

    cond do
      not File.regular?(Path.join(dir, "SKILL.md")) ->
        {:error, :missing_skill_md}

      ManagedOrder.adoption_gate_env_mode?(env_mode) and not has_proposed? ->
        {:error, :missing_proposed_skill_md}

      synthesized_pilot_material?(runbook, env_mode, has_proposed?) or
          File.dir?(Path.join(dir, "cases")) ->
        :ok

      true ->
        {:error, :missing_pilot_cases}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  def check_pilot_material(%{managed_offer: offer}, dir) do
    case managed_material_error(offer) do
      nil -> :ok
      err_code -> require_non_empty_dir(dir, err_code)
    end
  end

  def check_pilot_material(_, _), do: :ok

  defp synthesized_pilot_material?(runbook, env_mode, has_proposed?) do
    Map.get(runbook, :synthesize_env) == true or env_mode == "synthesized_skill2env" or
      adoption_gate_pilot?(runbook, env_mode, has_proposed?)
  end

  defp adoption_gate_pilot?(runbook, env_mode, has_proposed?) do
    offer = Map.get(runbook, :skills_pilot_offer) || Map.get(runbook, :managed_offer)

    has_proposed? or ManagedOrder.adoption_gate_env_mode?(env_mode) or
      ManagedOrder.adoption_gate_offer?(offer)
  end

  defp claimed_progress_extra(runbook) do
    env_mode = Map.get(runbook, :env_mode)
    offer = Map.get(runbook, :skills_pilot_offer) || Map.get(runbook, :managed_offer)

    gate? =
      ManagedOrder.adoption_gate_env_mode?(env_mode) or
        ManagedOrder.adoption_gate_offer?(offer)

    %{}
    |> maybe_put_extra(:target_harness, Map.get(runbook, :target_harness))
    |> maybe_put_extra(:env_mode, env_mode)
    |> maybe_put_extra(:skill_mode, if(gate?, do: "adoption_gate", else: nil))
  end

  defp maybe_report_adoption_gate_progress(cfg, %{project: %{kind: :skill}} = job, order_id) do
    gate = AdoptionGate.build_for_job(job)

    report_progress(
      cfg,
      order_id,
      "packaging",
      "Adoption Gate verified: #{gate["verdict_label"]}.",
      %{
        adoption_gate_v1: gate,
        target_harness: gate["target_harness"],
        skill_mode: "adoption_gate"
      }
    )
  rescue
    _ -> :ok
  end

  defp maybe_report_adoption_gate_progress(_cfg, _job, _order_id), do: :ok

  defp maybe_put_extra(map, _key, nil), do: map
  defp maybe_put_extra(map, _key, ""), do: map
  defp maybe_put_extra(map, key, val), do: Map.put(map, key, val)

  defp managed_material_error(offer) do
    cond do
      ManagedOrder.environment_offer?(offer) -> :missing_environment_material
      ManagedOrder.agent_bench_offer?(offer) -> :missing_agent_bench_material
      ManagedOrder.trace_autofa_offer?(offer) -> :missing_trace_autofa_material
      ManagedOrder.codebase_rl_offer?(offer) -> :missing_codebase_rl_material
      true -> nil
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp require_non_empty_dir(dir, err_code) do
    case File.ls(dir) do
      {:ok, [_ | _]} -> :ok
      _ -> {:error, err_code}
    end
  end

  defp parse_runbook(%{} = raw) do
    %{
      mode: parse_mode(raw["mode"]),
      auto_deliver: raw["auto_deliver"] == true,
      max_gpu_cents: parse_int(raw["max_gpu_cents"], 500),
      default_gpu: parse_gpu(raw["default_gpu"]),
      default_learning_rate: parse_float(raw["default_learning_rate"], 0.0002),
      default_training_mode: parse_training_mode(raw["default_training_mode"])
    }
  end

  defp parse_runbook(_nil), do: %{mode: :supervised, auto_deliver: false}

  defp parse_mode("auto"), do: :auto
  defp parse_mode(_other), do: :supervised

  defp parse_gpu("L4"), do: :L4
  defp parse_gpu("G4"), do: :G4
  defp parse_gpu("A100"), do: :A100
  defp parse_gpu("H100"), do: :H100
  defp parse_gpu(_other), do: :auto

  defp parse_training_mode("rl"), do: :rl
  defp parse_training_mode(_other), do: :sft

  defp parse_int(val, _default) when is_integer(val) and val >= 0, do: val
  defp parse_int(_val, default), do: default

  defp parse_float(val, _default) when is_number(val) and val > 0, do: val / 1
  defp parse_float(_val, default), do: default

  defp staging_dir(order_id) do
    slug = String.replace(order_id, ~r/[^a-zA-Z0-9_-]/, "")
    Path.join([Workspace.root(), "_orders", "order-#{slug}"])
  end

  # Staging dir uses a validated order slug under the configured factory workspace root;
  # archive extraction enforces entry-count + path/link preflight and OTP 29 :max_size bound.
  # sobelow_skip ["Traversal.FileModule", "DOS.Tar"]
  defp unpack_safely(staging_root, material_dir, gz_bytes) do
    File.rm_rf!(staging_root)
    File.mkdir_p!(material_dir)

    with :ok <- verify_tar_entries(gz_bytes),
         {:ok, entries} <-
           :erl_tar.extract({:binary, gz_bytes}, [
             :compressed,
             :memory,
             {:max_size, @max_unpacked_bytes + 1_048_576}
           ]),
         {:ok, _bytes} <- write_entries(entries, material_dir) do
      {:ok, material_dir}
    else
      {:error, reason} ->
        File.rm_rf!(staging_root)
        {:error, reason}
    end
  end

  defp verify_tar_entries(gz_bytes) do
    case :erl_tar.table({:binary, gz_bytes}, [:compressed, :verbose]) do
      {:ok, entries} when length(entries) > @max_tar_entries ->
        {:error, :too_many_archive_entries}

      {:ok, entries} ->
        Enum.reduce_while(entries, {:ok, 0}, &check_tar_entry/2)
        |> case do
          {:ok, _total} -> :ok
          {:error, reason} -> {:error, reason}
        end

      {:error, reason} ->
        {:error, reason}
    end
  end

  defp check_tar_entry({name_chars, type, size, _mtime, _mode, _uid, _gid}, {:ok, total}) do
    rel = name_chars |> to_string() |> String.trim_trailing("/")

    cond do
      rel == "" ->
        {:cont, {:ok, total}}

      not safe_relative?(rel) ->
        {:halt, {:error, :unsafe_archive_path}}

      type in [:symlink, :hard_link] ->
        {:halt, {:error, :unsafe_archive_link}}

      type not in [:regular, :directory] ->
        {:halt, {:error, :unsafe_archive_entry}}

      total + size > @max_unpacked_bytes ->
        {:halt, {:error, :unpacked_archive_too_large}}

      true ->
        {:cont, {:ok, total + size}}
    end
  end

  defp write_entries(entries, root) do
    Enum.reduce_while(entries, {:ok, 0}, fn {path_chars, content}, {:ok, total} ->
      rel = path_chars |> to_string() |> String.trim_trailing("/")

      cond do
        rel == "" or macos_junk?(rel) ->
          {:cont, {:ok, total}}

        not safe_relative?(rel) ->
          {:halt, {:error, :unsafe_archive_path}}

        total + byte_size(content) > @max_unpacked_bytes ->
          {:halt, {:error, :unpacked_archive_too_large}}

        true ->
          write_entry(root, rel, content)
          {:cont, {:ok, total + byte_size(content)}}
      end
    end)
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp write_entry(root, rel, content) do
    dest = Path.join(root, rel)
    File.mkdir_p!(Path.dirname(dest))
    File.write!(dest, content)
  end

  # If the archive wraps everything in a single top-level directory (e.g.
  # `tar -czf upload.tar.gz my-skill/`), unwrap it so `Job.Material` sees
  # `SKILL.md` or `description.md` + `cases/` at root.
  # sobelow_skip ["Traversal.FileModule"]
  defp resolve_material_root(material_dir) do
    case File.ls(material_dir) do
      {:ok, [single]} ->
        candidate = Path.join(material_dir, single)
        if File.dir?(candidate), do: candidate, else: material_dir

      _other ->
        material_dir
    end
  end

  defp macos_junk?(rel) do
    parts = Path.split(rel)
    base = List.last(parts)

    "__MACOSX" in parts or base == ".DS_Store" or String.starts_with?(base || "", "._")
  end

  defp safe_relative?(path) do
    parts = Path.split(path)

    not String.starts_with?(path, "/") and not String.contains?(path, ["\\", <<0>>]) and
      ".." not in parts and parts != []
  end

  defp config, do: Application.get_env(:uplift_factory, :factory_site_bridge)

  # Token file path or env var is explicitly configured by the operator in runtime.exs.
  # sobelow_skip ["Traversal.FileModule"]
  defp fetch_config do
    case config() do
      %{site_url: url} = cfg when is_binary(url) and url != "" ->
        prefix =
          case Map.get(cfg, :path_prefix, @default_path_prefix) do
            p when is_binary(p) and p != "" ->
              "/" <> (p |> String.trim_leading("/") |> String.trim_trailing("/"))

            _other ->
              @default_path_prefix
          end

        with {:ok, token} <- read_bridge_token(cfg) do
          {:ok,
           %{
             site_url: String.trim_trailing(url, "/"),
             token: token,
             path_prefix: prefix,
             worker_id: cfg[:worker_id] || worker_host()
           }}
        end

      _ ->
        {:error, :not_configured}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp read_bridge_token(%{token_file: file}) when is_binary(file) and file != "" do
    with {:ok, raw} <- File.read(file),
         token = String.trim(raw),
         true <- token != "" do
      {:ok, token}
    else
      _ -> {:error, :unreadable_operator_token}
    end
  end

  defp read_bridge_token(%{token_env: var}) when is_binary(var) and var != "" do
    case System.get_env(var) do
      raw when is_binary(raw) ->
        token = String.trim(raw)
        if token != "", do: {:ok, token}, else: {:error, :unreadable_operator_token}

      _ ->
        {:error, :unreadable_operator_token}
    end
  end

  defp read_bridge_token(_), do: {:error, :unreadable_operator_token}

  defp request(method, %{site_url: base, token: token} = cfg, path, opts \\ []) do
    worker_headers = [
      {"authorization", "Bearer " <> token},
      {"x-worker-id", Map.get(cfg, :worker_id) || worker_host()},
      {"x-worker-providers", Enum.join(live_providers(), ",")},
      {"x-worker-gpus", Enum.join(live_gpus(), ",")},
      {"x-worker-host", worker_host()}
    ]

    defaults = [
      method: method,
      url: base <> path,
      headers: worker_headers,
      redirect: false,
      receive_timeout: 30_000
    ]

    Req.request(Keyword.merge(defaults, opts))
  end

  defp live_providers do
    [
      {"ANTHROPIC_API_KEY", "anthropic"},
      {"GEMINI_API_KEY", "gemini"},
      {"OPENAI_API_KEY", "openai"},
      {"OPENROUTER_API_KEY", "openrouter"}
    ]
    |> Enum.reduce([], fn {env, name}, acc ->
      case System.get_env(env) do
        v when is_binary(v) and v != "" -> [name | acc]
        _ -> acc
      end
    end)
    |> then(fn list ->
      if live_gpus() != [], do: ["colab" | list], else: list
    end)
    |> Enum.uniq()
    |> Enum.sort()
  end

  defp live_gpus do
    case Application.get_env(:uplift_factory, :skills_colab_policy, %{}) do
      map when is_map(map) ->
        map
        |> Map.keys()
        |> Enum.map(&to_string/1)
        |> Enum.filter(&(&1 in ~w(T4 L4 G4 A100 H100)))
        |> Enum.sort()

      _ ->
        []
    end
  end

  defp worker_host do
    case System.get_env("FLY_MACHINE_ID") do
      id when is_binary(id) and id != "" ->
        "fly:" <> id

      _ ->
        case :inet.gethostname() do
          {:ok, name} -> to_string(name)
          _ -> "uplift-worker"
        end
    end
  end
end
