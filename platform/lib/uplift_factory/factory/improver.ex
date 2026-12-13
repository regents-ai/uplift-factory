defmodule UpliftFactory.Factory.Improver do
  @moduledoc """
  The model that revises a Skill job's Skill: the plain rewrite asks it
  (`UpliftFactory.Factory.Rewrite`), and it is SkillOpt's optimiser
  (`UpliftFactory.Factory.Improvement`). The model the job measures, SkillOpt's
  target among them, is not it: that stays the one Ollama serves on this
  machine (`:factory_ollama`).

  The factory knows each improver by name (`:factory_improvers`): the protocol
  it is asked in, its address, its model, the room its reply has for the
  model's thinking (`thinking_tokens`), how long each improving step may run
  with it (`time_limits`, for the rewrite and the improvement, in
  milliseconds), and, when it needs a key, the name of the server's
  environment variable that holds the key (`key_env`), never the key itself.
  Each protocol has its own settings, and only those:

  - `:openai_compatible`, an OpenAI-compatible chat completions address:
    `temperature`, `top_p` and `seed`, each sent when set and otherwise left
    to the improver's own default. The plain rewrite sends all three;
    SkillOpt sends the temperature alone. The model Ollama serves here is one
    like any other, `local`, at Ollama's own OpenAI-compatible address, with
    no key.
  - `:anthropic`, Anthropic's Messages API, asked through Anthropic's own
    Python SDK, by the plain rewrite and as SkillOpt's optimiser alike
    (`runners/skill_improvement/improver.py`): `effort`, always sent, and no
    sampling at all; it always has a key.

  A Skill job agrees its improver with its success (`agreed/1`), and keeps it
  in its terms (`UpliftFactory.Factory.SkillTerms`). The agreement is refused
  when the improver is not one the factory knows, when its address is not an
  http or https address or carries a user name or password, when it sets a
  setting its protocol does not have or lacks one it needs, when the factory
  has no price for its model (`:factory_prices`), or when its key's variable is
  not set: nothing runs.

  Its tokens cost its model's price, in cents per million prompt and completion
  tokens; a model's thinking is completion. Each improving step's inputs keep
  the improver, its price and the most each of its requests may use
  (`inputs/5`): its prompt's bytes (a token is at least a byte) and room for
  the framing, and its reply's token limit, which counts the thinking. One
  request at those limits (`request/1`) times the most requests the step
  makes is its estimate (`estimate/1`). A step that costs money is queued
  with an allowance within its project's spend cap, never more than its
  estimate, and only when that covers one request
  (`UpliftFactory.Factory.Step.Reserve`). Its tool is given the allowance and
  the price (`args/2`, `allowance/1`) and refuses any request that could take
  it past the allowance, counted at its prompt's real bytes and its reply's
  limit. Once it has run, it costs the tokens its improver reported
  (`cost/2`).

  The tool keeps a record of its improver's requests in the step's folder
  (`record/0`), written as each is sent, counted at its most, and again once
  it is answered: a tool stopped at its time limit or killed leaves what it
  spent, a request it was still waiting on at its most (`recorded/1`).
  `UpliftFactory.Factory.Step.Run` keeps it on a paid step however the tool
  ended, and never runs a paid step whose folder already holds one.

  Each improving step runs within its improver's time limit for it
  (`limited/2`). Its kind's tool has the longest any improver the factory
  knows has (`longest/1`), from which a factory background job's longest run
  is reckoned (`UpliftFactory.Factory.Step.Kind.longest_run/0`).

  The step's tool is given the key's variable, and nothing else of the
  server's environment, and may reach the improver's port on any address,
  with names resolved (`runs_with/1`): macOS's sandbox allows a remote port,
  not a remote host. No other step is given either.
  """

  use Ash.Resource, data_layer: :embedded

  alias UpliftFactory.Factory.Measurement

  # Room in each request for its instruction and framing, beyond the bytes it is given.
  @framing_tokens 4096
  # The improving step's record of its improver's requests, in its own folder.
  @record "spend.json"
  # The settings each protocol has; any other is refused at agreement.
  @settings %{openai_compatible: [:temperature, :top_p, :seed], anthropic: [:effort]}
  # Each effort an Anthropic improver may be asked at, as a report says it.
  @efforts %{
    "low" => "low",
    "medium" => "medium",
    "high" => "high",
    "xhigh" => "extra-high",
    "max" => "maximum"
  }

  attributes do
    attribute :name, :string, allow_nil?: false, public?: true

    attribute :protocol, :atom,
      allow_nil?: false,
      public?: true,
      constraints: [one_of: Map.keys(@settings)]

    attribute :address, :string, allow_nil?: false, public?: true
    attribute :model, :string, allow_nil?: false, public?: true
    attribute :key_env, :string, public?: true
    attribute :thinking_tokens, :integer, allow_nil?: false, public?: true, constraints: [min: 0]

    attribute :time_limits, :map,
      allow_nil?: false,
      public?: true,
      constraints: [
        fields: [
          rewrite: [type: :integer, allow_nil?: false, constraints: [min: 1]],
          improvement: [type: :integer, allow_nil?: false, constraints: [min: 1]]
        ]
      ]

    attribute :temperature, :float, public?: true
    attribute :top_p, :float, public?: true
    attribute :seed, :integer, public?: true

    attribute :effort, :atom,
      public?: true,
      constraints: [one_of: @efforts |> Map.keys() |> Enum.map(&String.to_atom/1)]
  end

  @doc """
  The improver the factory knows as `name`, ready for an agreement, or why it
  cannot be agreed.
  """
  @spec agreed(String.t()) :: {:ok, map()} | {:error, String.t()}
  def agreed(name) do
    with {:ok, improver} <- known(name),
         :ok <- address(improver.address),
         :ok <- settings(improver),
         {:ok, _price} <- price(improver.model),
         :ok <- key(improver.key_env) do
      {:ok, Map.put(improver, :name, name)}
    end
  end

  @doc """
  The inputs of an improving step of `kind` (`:rewrite`, `:improvement`) for
  `improver`, the job's: the improver with its price, the most each of its
  `calls` requests may use, a prompt of at most `prompt_tokens` tokens and the
  framing and a reply of at most `reply_tokens`, thinking included, and how
  long the step may run.
  """
  @spec inputs(struct(), :rewrite | :improvement, pos_integer(), non_neg_integer(), pos_integer()) ::
          map()
  def inputs(improver, kind, calls, prompt_tokens, reply_tokens) do
    {:ok, price} = price(improver.model)

    %{
      "improver" => %{
        "name" => improver.name,
        "protocol" => Atom.to_string(improver.protocol),
        "address" => improver.address,
        "model" => improver.model,
        "key_env" => improver.key_env,
        "temperature" => improver.temperature,
        "top_p" => improver.top_p,
        "seed" => improver.seed,
        "effort" => improver.effort && Atom.to_string(improver.effort),
        "price" => price
      },
      "limit" => %{
        "calls" => calls,
        "prompt_tokens" => prompt_tokens + @framing_tokens,
        "completion_tokens" => reply_tokens
      },
      "time_limit" => Map.fetch!(improver.time_limits, kind)
    }
  end

  @doc """
  The longest any improver the factory knows may run an improving step of
  `kind`, in milliseconds.
  """
  @spec longest(:rewrite | :improvement) :: pos_integer()
  def longest(kind) do
    :uplift_factory
    |> Application.fetch_env!(:factory_improvers)
    |> Enum.map(fn {_name, improver} -> Map.fetch!(improver.time_limits, kind) end)
    |> Enum.max()
  end

  @doc """
  `tool` as an improving step with `inputs` runs it: within its improver's
  time limit for the step. Any other step's tool, as it is.
  """
  @spec limited(UpliftFactory.Runner.Tool.t(), map()) :: UpliftFactory.Runner.Tool.t()
  def limited(tool, %{"time_limit" => time_limit}), do: %{tool | time_limit: time_limit}
  def limited(tool, _inputs), do: tool

  @doc """
  The most tokens `improver`'s reply may use for a Skill of `skill_bytes`:
  its room for thinking and a Skill twice as long.
  """
  @spec reply_tokens(struct(), non_neg_integer()) :: pos_integer()
  def reply_tokens(improver, skill_bytes), do: improver.thinking_tokens + 2 * skill_bytes

  @doc """
  The tool's arguments naming the improver of the step's `inputs`, its
  protocol, its reply's token limit, its price and its `settings` that are set
  (`:temperature`, `:top_p`, `:seed`, `:effort`).
  """
  @spec args(map(), [atom()]) :: [String.t()]
  def args(%{"improver" => improver, "limit" => limit}, settings) do
    [
      "--improver-protocol",
      improver["protocol"],
      "--improver-address",
      improver["address"],
      "--improver-model",
      improver["model"],
      "--max-tokens",
      Integer.to_string(limit["completion_tokens"]),
      "--price-prompt",
      improver["price"]["prompt"],
      "--price-completion",
      improver["price"]["completion"]
    ] ++
      flag("--improver-key-env", improver["key_env"]) ++
      Enum.flat_map(settings, &flag(setting(&1), improver[Atom.to_string(&1)]))
  end

  @doc """
  The tool's arguments giving an improving `step` its allowance
  (`allowance_cents`, in cents) and its record (`record/0`). Any other
  step's, none.
  """
  @spec allowance(UpliftFactory.Factory.Step.t()) :: [String.t()]
  def allowance(%{inputs: %{"improver" => _improver}, allowance_cents: cents}),
    do: ["--allowance-cents", Decimal.to_string(cents, :normal), "--spend-record", @record]

  def allowance(%{inputs: %{"lane" => "model"}, allowance_cents: cents}),
    do: ["--allowance-cents", Integer.to_string(Decimal.to_integer(cents))]

  def allowance(%{kind: kind, allowance_cents: cents})
      when kind in [:skill_colab, :managed_search],
      do: ["--allowance-cents", cents |> Decimal.round(0, :floor) |> Decimal.to_string(:normal)]

  def allowance(_step), do: []

  @doc "The file in an improving step's folder that records its improver's requests."
  @spec record() :: String.t()
  def record, do: @record

  @doc """
  What the record in an improving step's folder `dir` says its improver's
  requests used, as a summary keeps it (`improver`): every request's tokens
  together, a request still waiting for its reply at its most, what they cost
  against the allowance and each request. Nothing when there is no record:
  the tool sent nothing.
  """
  # `dir` is the step's own folder, built from the project's checked workspace
  # and the job's and step's ids; the record's name is fixed.
  # sobelow_skip ["Traversal.FileModule"]
  @spec recorded(Path.t()) :: map()
  def recorded(dir) do
    case File.read(Path.join(dir, @record)) do
      {:ok, json} -> %{"improver" => Jason.decode!(json)}
      {:error, :enoent} -> %{}
    end
  end

  @doc """
  The most one request of an improving step with `inputs` can cost, in cents:
  its prompt and its reply at their limits.
  """
  @spec request(map()) :: Decimal.t()
  def request(%{"improver" => %{"price" => price}, "limit" => limit}),
    do: cents(price, limit["prompt_tokens"], limit["completion_tokens"])

  @doc """
  The most an improving step with `inputs` can cost, in cents: its requests at
  their limits. Any other step costs nothing.
  """
  @spec estimate(map()) :: Decimal.t()
  def estimate(%{"improver" => _improver, "limit" => limit} = inputs),
    do: Decimal.mult(limit["calls"], request(inputs))

  def estimate(_inputs), do: Decimal.new(0)

  @doc """
  What an improving step with `inputs` cost, in cents, from its `summary`: the
  tokens its improver reported, at its price. Any other step costs nothing.
  """
  @spec cost(map(), map()) :: Decimal.t()
  def cost(%{"improver" => %{"price" => price}}, %{"improver" => %{"tokens" => tokens}}),
    do: cents(price, tokens["prompt_tokens"], tokens["completion_tokens"])

  def cost(_inputs, _summary), do: Decimal.new(0)

  @doc """
  The improver's model as a revision's report names it (`"improver"` in its
  summary): with the effort it was asked at, in words, when it has one.
  """
  @spec named(map()) :: String.t()
  def named(%{"model" => model, "settings" => %{"effort" => effort}}),
    do: "#{model} at #{Map.fetch!(@efforts, effort)} effort"

  def named(%{"model" => model}), do: model

  @doc """
  What an improving step's tool is given besides its folders
  (`UpliftFactory.Runner`): its key's variable, and the improver's port. Any
  other step's, nothing.
  """
  @spec runs_with(map()) :: keyword()
  def runs_with(%{"lane" => "model"}), do: [env: ["HF_HUB_CACHE"]]

  def runs_with(
        %{"eval_mode" => "frontier_api", "target_profile" => %{"api_key_env" => key_env}} = inputs
      )
      when is_binary(key_env) and key_env != "" do
    proposer_key = inputs["proposer_key_env"]
    [env: expand_provider_envs([key_env, proposer_key])]
  end

  def runs_with(%{"proposer_key_env" => key_env})
      when is_binary(key_env) and key_env != "",
      do: [env: expand_provider_envs([key_env])]

  def runs_with(%{"improver" => %{"address" => address, "key_env" => key_env}}),
    do: [env: expand_provider_envs(List.wrap(key_env)), ports: [URI.parse(address).port]]

  def runs_with(_inputs), do: []

  defp expand_provider_envs(envs) do
    base =
      envs
      |> Enum.filter(&(is_binary(&1) and &1 != ""))
      |> Enum.uniq()

    if "ANTHROPIC_API_KEY" in base,
      do: Enum.uniq(base ++ ["ANTHROPIC_WORKSPACE_ID"]),
      else: base
  end

  defp known(name) do
    case Application.fetch_env!(:uplift_factory, :factory_improvers) do
      %{^name => improver} -> {:ok, improver}
      _improvers -> {:error, "The factory knows no improver #{name} (:factory_improvers)"}
    end
  end

  defp address(address) do
    case URI.parse(address) do
      %URI{scheme: scheme, host: host, userinfo: nil}
      when scheme in ["http", "https"] and host not in [nil, ""] ->
        :ok

      _otherwise ->
        {:error,
         "The improver's address must be an http or https address with no user name or password"}
    end
  end

  defp settings(%{protocol: protocol} = improver) do
    others = @settings |> Map.values() |> List.flatten() |> Enum.uniq()
    wrong = Enum.filter(others -- @settings[protocol], &Map.get(improver, &1))

    cond do
      wrong != [] ->
        {:error, "An #{protocol} improver has no #{Enum.join(wrong, ", ")}"}

      protocol == :anthropic and (Map.get(improver, :effort) == nil or improver.key_env == nil) ->
        {:error, "An anthropic improver needs its effort and its key's variable"}

      true ->
        :ok
    end
  end

  defp price(model) do
    case Application.fetch_env!(:uplift_factory, :factory_prices) do
      %{^model => %{prompt: prompt, completion: completion}} ->
        {:ok, %{"prompt" => prompt, "completion" => completion}}

      _prices ->
        {:error, "The factory has no price for #{model} (:factory_prices)"}
    end
  end

  defp key(nil), do: :ok

  defp key(key_env) do
    case System.get_env(key_env) do
      value when value in [nil, ""] -> {:error, "The improver's key is not set: #{key_env}"}
      _key -> :ok
    end
  end

  defp cents(price, prompt_tokens, completion_tokens),
    do: Measurement.cost(%{"price" => price}, prompt_tokens, completion_tokens)

  defp flag(_flag, nil), do: []
  defp flag(flag, value), do: [flag, to_string(value)]

  defp setting(:temperature), do: "--temperature"
  defp setting(:top_p), do: "--top-p"
  defp setting(:seed), do: "--seed"
  defp setting(:effort), do: "--effort"
end
