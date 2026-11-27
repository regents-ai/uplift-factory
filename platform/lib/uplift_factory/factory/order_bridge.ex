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
     orphaning paid orders. Any ingest error is returned to Oban for retry.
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
  alias UpliftFactory.Factory.{Autopilot, Workspace}

  @default_path_prefix "/api/v1/techtree/factory/orders"
  @max_archive_bytes 5 * 1024 * 1024
  @claimed_marker ".claimed"

  @doc "True when both site URL and operator token file are configured."
  @spec enabled?() :: boolean()
  def enabled? do
    case config() do
      %{site_url: url, token_file: file} when is_binary(url) and is_binary(file) -> true
      _other -> false
    end
  end

  @doc "Enqueues an idempotent Oban delivery job for `job_id` / `order_id`."
  @spec enqueue_delivery(String.t(), String.t()) :: {:ok, Oban.Job.t()} | {:error, term()}
  def enqueue_delivery(job_id, order_id) do
    %{"action" => "deliver", "job_id" => job_id, "order_id" => order_id}
    |> new()
    |> Oban.insert()
  end

  @impl Oban.Worker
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

  @doc "Fetches paid orders from the configured Techtree site and opens exact-once local factory jobs."
  @spec claim_paid_orders() :: :ok | {:error, term()}
  def claim_paid_orders do
    with {:ok, cfg} <- fetch_config(),
         {:ok, %{status: 200, body: %{"orders" => orders}}} when is_list(orders) <-
           request(:get, cfg, "#{cfg.path_prefix}?state=paid") do
      ingest_all(cfg, orders)
    else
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

  defp do_deliver(_cfg, %{delivered_at: %DateTime{}}, _order_id, _actor), do: :ok

  # sobelow_skip ["Traversal.FileModule"]
  defp do_deliver(cfg, job, order_id, actor) do
    case Autopilot.may_deliver?(job) do
      {:escalate, reason} ->
        if is_nil(job.escalation_reason), do: Factory.escalate_job!(job, reason, actor: actor)
        :ok

      _allowed ->
        with {:ok, artifact} <- ensure_package(job, actor),
             archive_path = Path.join(job.project.workspace, artifact.path),
             {:ok, bytes} <- File.read(archive_path),
             {:ok, %{status: status}} when status in 200..299 <-
               request(:post, cfg, "#{cfg.path_prefix}/#{order_id}/deliver",
                 json: %{
                   job_id: job.id,
                   sha256: artifact.sha256,
                   size_bytes: artifact.size_bytes,
                   filename: Path.basename(archive_path),
                   archive_base64: Base.encode64(bytes)
                 }
               ),
             {:ok, _marked} <- Factory.mark_delivered(job, actor: actor) do
          :ok
        else
          {:ok, %{status: status}} -> {:error, "delivery returned HTTP #{status}"}
          {:error, reason} -> {:error, reason}
        end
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
       when is_binary(order_id) and kind in ["skill", "eval", "environment", "model"] do
    actor = %SystemActor{}

    case Factory.get_job_by_external_order(order_id, actor: actor) do
      {:ok, _existing} ->
        :ok

      {:error, _not_found} ->
        open_claimed_order(cfg, order, actor)
    end
  end

  defp ingest_order(_cfg, other), do: {:error, {:invalid_order_payload, other}}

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
    runbook = parse_runbook(order["runbook"])

    with {:ok, staging} <- claim_or_reuse_staging(cfg, order_id),
         {:ok, project} <-
           Factory.open_project(
             name,
             kind_atom,
             %{title: title, customer: customer, spend_cap_cents: quote_cents},
             actor: actor
           ),
         {:ok, _job} <-
           open_line(kind_atom, project.id, staging, order_id, runbook, actor) do
      File.rm_rf!(staging)
      :ok
    else
      {:error, reason} -> {:error, {order_id, reason}}
    end
  end

  # Persists the claimed archive under `<workspaces>/_orders/<slug>` so a crash
  # between `POST /claim` and `open_line` recovers idempotently without re-claiming.
  # sobelow_skip ["Traversal.FileModule"]
  defp claim_or_reuse_staging(cfg, order_id) do
    dir = staging_dir(order_id)
    marker = Path.join(dir, @claimed_marker)

    if File.exists?(marker) do
      {:ok, dir}
    else
      with {:ok, %{status: 200, body: body}} when is_binary(body) <-
             request(:post, cfg, "#{cfg.path_prefix}/#{order_id}/claim"),
           :ok <- check_archive_size(body),
           {:ok, ^dir} <- unpack_safely(dir, body) do
        File.write!(marker, order_id)
        {:ok, dir}
      else
        {:ok, %{status: status}} -> {:error, "claim returned HTTP #{status}"}
        {:error, reason} -> {:error, reason}
      end
    end
  end

  defp check_archive_size(bytes) when byte_size(bytes) <= @max_archive_bytes, do: :ok
  defp check_archive_size(_bytes), do: {:error, :archive_too_large}

  defp open_line(kind, project_id, dir, order_id, runbook, actor) do
    params = %{external_order_id: order_id, runbook: runbook}

    case kind do
      :skill -> Factory.open_skill(project_id, dir, params, actor: actor)
      :eval -> Factory.open_eval(project_id, dir, params, actor: actor)
      :environment -> Factory.open_environment(project_id, dir, params, actor: actor)
      :model -> Factory.open_model(project_id, dir, params, actor: actor)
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

  # Staging dir uses a validated order slug under the configured factory workspace root.
  # sobelow_skip ["Traversal.FileModule"]
  defp unpack_safely(dir, gz_bytes) do
    File.rm_rf!(dir)
    File.mkdir_p!(dir)

    case :erl_tar.extract({:binary, gz_bytes}, [:compressed, :memory]) do
      {:ok, entries} ->
        Enum.reduce_while(entries, {:ok, dir}, &write_entry/2)

      {:error, reason} ->
        {:error, reason}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp write_entry({path_chars, content}, {:ok, root}) do
    rel = to_string(path_chars)

    if safe_relative?(rel) do
      dest = Path.join(root, rel)
      File.mkdir_p!(Path.dirname(dest))
      File.write!(dest, content)
      {:cont, {:ok, root}}
    else
      File.rm_rf!(root)
      {:halt, {:error, :unsafe_archive_path}}
    end
  end

  defp safe_relative?(path) do
    parts = Path.split(path)
    not String.starts_with?(path, "/") and ".." not in parts and parts != []
  end

  defp config, do: Application.get_env(:uplift_factory, :factory_site_bridge)

  # Token file path is explicitly configured by the operator in runtime.exs.
  # sobelow_skip ["Traversal.FileModule"]
  defp fetch_config do
    case config() do
      %{site_url: url, token_file: file} = cfg when is_binary(url) and is_binary(file) ->
        prefix =
          case Map.get(cfg, :path_prefix, @default_path_prefix) do
            p when is_binary(p) and p != "" ->
              "/" <> (p |> String.trim_leading("/") |> String.trim_trailing("/"))

            _other ->
              @default_path_prefix
          end

        with {:ok, raw} <- File.read(file),
             token = String.trim(raw),
             true <- token != "" do
          {:ok,
           %{
             site_url: String.trim_trailing(url, "/"),
             token: token,
             path_prefix: prefix
           }}
        else
          _ -> {:error, :unreadable_operator_token}
        end

      _ ->
        {:error, :not_configured}
    end
  end

  defp request(method, %{site_url: base, token: token}, path, opts \\ []) do
    Req.request(
      [
        method: method,
        url: base <> path,
        headers: [{"authorization", "Bearer " <> token}],
        redirect: false,
        receive_timeout: 30_000
      ] ++ opts
    )
  end
end
