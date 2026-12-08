defmodule UpliftFactory.Factory.SpendJournal do
  @moduledoc """
  One billing and write-ahead spend-journal contract shared by every paid factory
  step — both hosted LLM improvers (`UpliftFactory.Factory.Improver`) and
  ephemeral Google Colab GPU steps (`TrainingGpu`, `EvalPrimeRl`,
  `TaskGeneration`).

  Every paid step follows the same invariant:

  1. Before queuing (`Step.Kind.queue!/3` + `Step.Reserve`), `estimate/2` and
     `minimum/2` reserve an allowance under a row lock on the project's
     `spend_cap_cents`.
  2. Before spending external money (sending an LLM request or allocating a
     Colab VM), the runner atomically writes `spend.json` inside the step folder.
  3. On completion, failure, or crash recovery (`Step.Run`, `Step.Fail`,
     `Reconciler`), `reap_orphan_colab/1` stops any dead Colab VM recorded in
     `spend.json` and `cost/3` reconciles actual spend into `step.cost_cents`.
  """

  alias UpliftFactory.Factory.Improver
  alias UpliftFactory.Factory.Step.Kind

  @record "spend.json"
  @balance_re ~r/Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units/i
  @session_re ~r/\A[a-zA-Z0-9_-]+\z/

  @doc "The write-ahead spend journal filename inside a step folder."
  @spec record() :: String.t()
  def record, do: @record

  @doc "Maximum estimated cost in cents for a step of `kind` with `inputs`."
  @spec estimate(atom(), map()) :: Decimal.t()
  def estimate(kind, inputs) do
    mod = Kind.module(kind)

    if function_exported?(mod, :estimate, 1),
      do: mod.estimate(inputs),
      else: Improver.estimate(inputs)
  end

  @doc "Minimum allowance in cents required to start a paid step of `kind`."
  @spec minimum(atom(), map()) :: Decimal.t()
  def minimum(kind, inputs) do
    mod = Kind.module(kind)

    if function_exported?(mod, :minimum, 1),
      do: mod.minimum(inputs),
      else: Improver.request(inputs)
  end

  @doc "Reconciled actual cost in cents for a finished or failed step."
  @spec cost(atom(), map(), map()) :: Decimal.t()
  def cost(kind, inputs, summary) do
    mod = Kind.module(kind)

    if function_exported?(mod, :cost, 2),
      do: mod.cost(inputs, summary),
      else: Improver.cost(inputs, summary)
  end

  @doc "Reads the step folder's `spend.json` into summary form for `kind`."
  @spec recorded(atom(), Path.t()) :: map()
  def recorded(kind, dir) do
    mod = Kind.module(kind)

    if function_exported?(mod, :recorded, 1),
      do: mod.recorded(dir),
      else: Improver.recorded(dir)
  end

  @doc "Estimated max Colab GPU cost in cents for `gpu` over `time_limit_ms`."
  @spec colab_estimate(atom() | String.t() | nil, pos_integer()) :: Decimal.t()
  def colab_estimate(gpu, time_limit_ms) do
    hours = Decimal.div(Decimal.new(time_limit_ms), Decimal.new(3_600_000))

    gpu
    |> colab_rate_per_hr()
    |> Decimal.mult(hours)
    |> Decimal.mult(colab_cents_per_cu())
    |> Decimal.round(4)
  end

  @doc "Minimum Colab allowance in cents (15 minutes of the requested GPU tier)."
  @spec colab_minimum(atom() | String.t() | nil) :: Decimal.t()
  def colab_minimum(gpu) do
    gpu
    |> colab_rate_per_hr()
    |> Decimal.mult(Decimal.new("0.25"))
    |> Decimal.mult(colab_cents_per_cu())
    |> Decimal.round(4)
  end

  @doc "Actual Colab cost in cents from a step summary's `colab` telemetry map."
  @spec colab_cost(map()) :: Decimal.t()
  def colab_cost(%{"colab" => %{"compute_units_used" => cu}}) when is_number(cu) and cu >= 0 do
    cu
    |> Decimal.from_float()
    |> Decimal.mult(colab_cents_per_cu())
    |> Decimal.round(4)
  rescue
    FunctionClauseError ->
      cu
      |> Decimal.new()
      |> Decimal.mult(colab_cents_per_cu())
      |> Decimal.round(4)
  end

  def colab_cost(%{"colab" => %{"compute_units_used" => cu}}) when is_binary(cu) do
    case Decimal.parse(String.trim(cu)) do
      {dec, ""} ->
        if not Decimal.nan?(dec) and not Decimal.inf?(dec) and Decimal.compare(dec, 0) != :lt do
          dec |> Decimal.mult(colab_cents_per_cu()) |> Decimal.round(4)
        else
          Decimal.new(0)
        end

      _other ->
        Decimal.new(0)
    end
  end

  def colab_cost(_summary), do: Decimal.new(0)

  @doc "Reads a Colab `spend.json` in `dir` as `%{\"colab\" => map}`."
  # `dir` is the step's own workspace folder; `@record` is a fixed filename.
  # sobelow_skip ["Traversal.FileModule"]
  @spec colab_recorded(Path.t()) :: map()
  def colab_recorded(dir) do
    case read_journal(dir) do
      {:ok, %{"provider" => "colab"} = data} -> %{"colab" => data}
      _other -> %{}
    end
  end

  @doc """
  Reads `spend.json` in `dir`. When it records an active or starting Colab VM,
  stops that session via `colab --config <config_path> stop -s <session>`,
  measures post-stop Compute Units via `colab usage`, and rewrites `spend.json`
  with `"status" => "reaped"`. Safe no-op for non-Colab or already-stopped steps.
  """
  # `dir` is the step's workspace folder; `config_path` is checked to reside inside `dir`.
  # sobelow_skip ["Traversal.FileModule"]
  @spec reap_orphan_colab(Path.t()) :: :ok | {:reaped, map()}
  def reap_orphan_colab(dir) do
    case read_journal(dir) do
      {:ok, %{"provider" => "colab", "status" => status} = data}
      when status in ["starting", "active", "stop_failed"] ->
        reap_colab_session(dir, data)

      _other ->
        :ok
    end
  end

  @doc "True when `spend.json` in `dir` records an active/starting/stop_failed Colab VM whose OS pid is gone."
  @spec orphaned_colab?(Path.t()) :: boolean()
  def orphaned_colab?(dir) do
    case read_journal(dir) do
      {:ok, %{"provider" => "colab", "status" => "stop_failed"}} ->
        true

      {:ok, %{"provider" => "colab", "status" => status, "pid" => pid}}
      when status in ["starting", "active"] and is_integer(pid) and pid > 0 ->
        not pid_alive?(pid)

      _other ->
        false
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp read_journal(dir) do
    path = Path.join(dir, @record)

    with {:ok, raw} <- File.read(path),
         {:ok, decoded} when is_map(decoded) <- Jason.decode(raw) do
      {:ok, decoded}
    else
      _other -> :error
    end
  end

  # `dir` is the step folder; `session` matches `@session_re` and `config_path` is verified inside `dir`.
  # sobelow_skip ["Traversal.FileModule", "CI.System"]
  defp reap_colab_session(dir, data) do
    colab_present? = not is_nil(System.find_executable("colab"))
    config_path = safe_config_path(dir, data["config_path"])
    stop_ok? = stop_colab_session(colab_present?, data["session"], config_path)

    if stop_ok?, do: remove_config_file(config_path)

    balance_after = if colab_present?, do: read_colab_balance(), else: nil
    used = compute_cu_delta(data["balance_before_cu"], balance_after)
    next_status = if stop_ok?, do: "reaped", else: "stop_failed"

    updated =
      data
      |> Map.put("status", next_status)
      |> Map.put("updated_at", DateTime.utc_now() |> DateTime.to_iso8601())
      |> Map.put("balance_after_cu", balance_after)
      |> Map.put("compute_units_used", used)

    File.write!(Path.join(dir, @record), Jason.encode!(updated, pretty: true) <> "\n")
    {:reaped, updated}
  end

  # sobelow_skip ["CI.System"]
  defp stop_colab_session(true, session, config_path) when is_binary(session) do
    if Regex.match?(@session_re, session) do
      stop_args =
        if(config_path, do: ["--config", config_path], else: []) ++ ["stop", "-s", session]

      case System.cmd("colab", stop_args, stderr_to_stdout: true) do
        {_out, 0} -> true
        {out, _rc} -> already_stopped_output?(out)
      end
    else
      true
    end
  end

  defp stop_colab_session(_present?, _session, _config_path), do: true

  defp already_stopped_output?(out) do
    lower = String.downcase(out)

    String.contains?(lower, "not found") or String.contains?(lower, "no active") or
      String.contains?(lower, "no session")
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp remove_config_file(path) when is_binary(path) do
    if File.exists?(path), do: File.rm(path)
  end

  defp remove_config_file(_nil), do: :ok

  defp safe_config_path(dir, path) when is_binary(path) do
    expanded_dir = Path.expand(dir)
    expanded_path = Path.expand(path)

    if String.starts_with?(expanded_path, expanded_dir <> "/") and
         Path.dirname(expanded_path) == expanded_dir do
      expanded_path
    else
      nil
    end
  end

  defp safe_config_path(_dir, _path), do: nil

  defp read_colab_balance do
    with {out, 0} <- System.cmd("colab", ["usage"], stderr_to_stdout: true),
         [_, raw] <- Regex.run(@balance_re, out),
         {value, ""} <- Float.parse(raw) do
      value
    else
      _other -> nil
    end
  end

  defp compute_cu_delta(before_cu, after_cu) when is_number(before_cu) and is_number(after_cu) do
    Float.round(max(0.0, before_cu - after_cu), 4)
  end

  defp compute_cu_delta(_before, _after), do: nil

  # `pid` is guaranteed positive integer from the local spend journal; `-0` signals nothing.
  # sobelow_skip ["CI.System"]
  defp pid_alive?(pid) do
    if System.find_executable("kill") do
      {_out, status} = System.cmd("kill", ["-0", Integer.to_string(pid)], stderr_to_stdout: true)
      status == 0
    else
      true
    end
  end

  defp colab_config do
    Application.get_env(:uplift_factory, :factory_colab,
      cents_per_cu: "10",
      gpu_rates_per_hr: %{
        "T4" => "1.96",
        "L4" => "2.33",
        "A100" => "10.50",
        "G4" => "11.20",
        "H100" => "12.00",
        "auto" => "11.20",
        "CPU" => "0.20"
      }
    )
  end

  defp colab_cents_per_cu do
    colab_config() |> Keyword.get(:cents_per_cu, "10") |> Decimal.new()
  end

  defp colab_rate_per_hr(gpu) do
    key = if gpu, do: to_string(gpu), else: "CPU"
    rates = Keyword.get(colab_config(), :gpu_rates_per_hr, %{})
    rates |> Map.get(key, Map.get(rates, "auto", "11.20")) |> Decimal.new()
  end
end
