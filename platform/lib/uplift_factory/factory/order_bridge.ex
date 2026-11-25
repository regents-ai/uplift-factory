defmodule UpliftFactory.Factory.OrderBridge do
  @moduledoc """
  Env-gated Oban bridge between a public Techtree site and this private factory
  (per `docs/handoffs/techtree-four-lanes-2026-11-15.md` §6.5).

  Stays completely inert unless `:factory_site_bridge` is configured at runtime
  (`UPLIFT_FACTORY_SITE_URL` and `UPLIFT_FACTORY_OPERATOR_TOKEN_FILE` in
  `config/runtime.exs`). Credentials are read from a local file path on demand
  and never logged or placed on a command line. Outbound HTTP requests disable
  redirects (`redirect: false`) per template security rules.

  Responsibilities:

  1. `claim_paid_orders/0`: fetches paid orders from `GET <site><path_prefix>?state=paid`
     (default `path_prefix`: `/api/v1/techtree/factory/orders`, configurable via
     `UPLIFT_FACTORY_ORDERS_PATH_PREFIX`), downloads and safely unpacks each material
     archive (<= 5 MB, no path traversal or symlinks), opens the project with
     `spend_cap_cents = quote_cents`, and opens the job via the existing
     `UpliftFactory.Factory` actions.
  2. `deliver_job/2`: builds the customer archive via `Factory.build_package/2`
     and posts the archive + sha256 to `POST <site><path_prefix>/<order_id>/deliver`.
  """

  use Oban.Worker, queue: :factory, max_attempts: 3

  alias UpliftFactory.Actors.System, as: SystemActor
  alias UpliftFactory.Factory

  @default_path_prefix "/api/v1/techtree/factory/orders"
  @max_archive_bytes 5 * 1024 * 1024

  @doc "True when both site URL and operator token file are configured."
  @spec enabled?() :: boolean()
  def enabled? do
    case config() do
      %{site_url: url, token_file: file} when is_binary(url) and is_binary(file) -> true
      _other -> false
    end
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

  @doc "Fetches paid orders from the configured Techtree site and opens local factory jobs."
  @spec claim_paid_orders() :: :ok | {:error, term()}
  def claim_paid_orders do
    with {:ok, cfg} <- fetch_config(),
         {:ok, %{status: 200, body: %{"orders" => orders}}} <-
           request(:get, cfg, "#{cfg.path_prefix}?state=paid") do
      Enum.each(orders, &ingest_order(cfg, &1))
      :ok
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
         {:ok, artifact} <- Factory.build_package(job_id, actor: actor),
         {:ok, job} <- Factory.get_job(job_id, load: :project, actor: actor),
         archive_path = Path.join(job.project.workspace, artifact.path),
         {:ok, bytes} <- File.read(archive_path),
         {:ok, %{status: status}} when status in 200..299 <-
           request(:post, cfg, "#{cfg.path_prefix}/#{order_id}/deliver",
             json: %{
               job_id: job_id,
               sha256: artifact.sha256,
               size_bytes: artifact.size_bytes,
               filename: Path.basename(archive_path),
               archive_base64: Base.encode64(bytes)
             }
           ) do
      :ok
    else
      {:ok, %{status: status}} -> {:error, "delivery returned HTTP #{status}"}
      {:error, reason} -> {:error, reason}
    end
  end

  defp ingest_order(cfg, %{
         "id" => order_id,
         "project_name" => name,
         "kind" => kind,
         "title" => title,
         "customer" => customer,
         "quote_cents" => quote_cents
       })
       when kind in ["skill", "eval", "environment", "model"] do
    actor = %SystemActor{}
    kind_atom = String.to_existing_atom(kind)

    with {:ok, %{status: 200, body: body}} when is_binary(body) <-
           request(:post, cfg, "#{cfg.path_prefix}/#{order_id}/claim"),
         true <- byte_size(body) <= @max_archive_bytes,
         {:ok, staging} <- unpack_safely(order_id, body),
         {:ok, project} <-
           Factory.open_project(
             name,
             kind_atom,
             %{title: title, customer: customer, spend_cap_cents: quote_cents},
             actor: actor
           ) do
      open_line(kind_atom, project.id, staging, actor)
    else
      _error -> :skip
    end
  end

  defp ingest_order(_cfg, _other), do: :skip

  defp open_line(:skill, project_id, dir, actor),
    do: Factory.open_skill(project_id, dir, actor: actor)

  defp open_line(:eval, project_id, dir, actor),
    do: Factory.open_eval(project_id, dir, actor: actor)

  defp open_line(:environment, project_id, dir, actor),
    do: Factory.open_environment(project_id, dir, actor: actor)

  defp open_line(:model, project_id, dir, actor),
    do: Factory.open_model(project_id, dir, actor: actor)

  # Staging dir uses a validated order slug under the system temp directory.
  # sobelow_skip ["Traversal.FileModule"]
  defp unpack_safely(order_id, gz_bytes) do
    slug = String.replace(order_id, ~r/[^a-zA-Z0-9_-]/, "")
    dir = Path.join(System.tmp_dir!(), "uf-order-#{slug}")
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
