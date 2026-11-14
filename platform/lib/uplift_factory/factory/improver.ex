defmodule UpliftFactory.Factory.Improver do
  @moduledoc """
  The model that revises a Skill job's Skill: the plain rewrite asks it
  (`UpliftFactory.Factory.Rewrite`), and it is SkillOpt's optimiser
  (`UpliftFactory.Factory.Improvement`). The model the job measures, SkillOpt's
  target among them, is not it: that stays the one Ollama serves on this
  machine (`:factory_ollama`).

  The factory knows each improver by name (`:factory_improvers`): an
  OpenAI-compatible address, its model, and, when it needs a key, the name of
  the server's environment variable that holds the key (`key_env`), never the
  key itself. The model Ollama serves here is one like any other, `local`, at
  Ollama's own OpenAI-compatible address, with no key. Its sampling belongs to
  it too: `temperature`, `top_p` and `seed`, each sent when set and otherwise
  left to the improver's own default. The plain rewrite sends all three;
  SkillOpt sends the temperature alone.

  A Skill job agrees its improver with its success (`agreed/1`), and keeps it
  in its terms (`UpliftFactory.Factory.SkillTerms`). The agreement is refused
  when the improver is not one the factory knows, when its address is not an
  http or https address or carries a user name or password, when the factory
  has no price for its model (`:factory_prices`), or when its key's variable is
  not set: nothing runs.

  Its tokens cost its model's price, in cents per million prompt and completion
  tokens. Each improving step's inputs keep the improver, its price and the
  most each of its requests may use (`inputs/4`): its prompt's bytes (a token
  is at least a byte) and room for the framing, and its reply's token limit.
  The step's estimate is that many requests at that price (`estimate/1`), and
  a step that costs money is queued only within its project's spend cap
  (`UpliftFactory.Factory.Step.WithinSpendCap`). Once it has run, it costs the
  tokens its improver reported (`cost/2`).

  The step's tool is given the key's variable, and nothing else of the
  server's environment, and may reach the improver's port on any address,
  with names resolved (`runs_with/1`): macOS's sandbox allows a remote port,
  not a remote host. No other step is given either.
  """

  use Ash.Resource, data_layer: :embedded

  alias UpliftFactory.Factory.Measurement

  # The reply's room for the model's thinking, besides two tokens for each byte
  # of the Skill (a Skill twice the original's length).
  @thinking_tokens 6144
  # Room in each request for its instruction and framing, beyond the bytes it is given.
  @framing_tokens 4096

  attributes do
    attribute :name, :string, allow_nil?: false, public?: true
    attribute :address, :string, allow_nil?: false, public?: true
    attribute :model, :string, allow_nil?: false, public?: true
    attribute :key_env, :string, public?: true
    attribute :temperature, :float, public?: true
    attribute :top_p, :float, public?: true
    attribute :seed, :integer, public?: true
  end

  @doc """
  The improver the factory knows as `name`, ready for an agreement, or why it
  cannot be agreed.
  """
  @spec agreed(String.t()) :: {:ok, map()} | {:error, String.t()}
  def agreed(name) do
    with {:ok, improver} <- known(name),
         :ok <- address(improver.address),
         {:ok, _price} <- price(improver.model),
         :ok <- key(improver.key_env) do
      {:ok, Map.put(improver, :name, name)}
    end
  end

  @doc """
  An improving step's inputs for `improver`, the job's: the improver with its
  price, and the most each of its `calls` requests may use: a prompt of at
  most `prompt_tokens` tokens and the framing, and a reply sized to a Skill of
  `skill_bytes` (`reply_tokens/1`).
  """
  @spec inputs(struct(), pos_integer(), non_neg_integer(), non_neg_integer()) :: map()
  def inputs(improver, calls, prompt_tokens, skill_bytes) do
    {:ok, price} = price(improver.model)

    %{
      "improver" => %{
        "name" => improver.name,
        "address" => improver.address,
        "model" => improver.model,
        "key_env" => improver.key_env,
        "temperature" => improver.temperature,
        "top_p" => improver.top_p,
        "seed" => improver.seed,
        "price" => price
      },
      "limit" => %{
        "calls" => calls,
        "prompt_tokens" => prompt_tokens + @framing_tokens,
        "completion_tokens" => reply_tokens(skill_bytes)
      }
    }
  end

  @doc """
  The most tokens an improver's reply may use for a Skill of `skill_bytes`:
  room for its thinking and a Skill twice as long.
  """
  @spec reply_tokens(non_neg_integer()) :: pos_integer()
  def reply_tokens(skill_bytes), do: @thinking_tokens + 2 * skill_bytes

  @doc """
  The tool's arguments naming the improver of the step's `inputs`, its reply's
  token limit and its `settings` that are set (`:temperature`, `:top_p`, `:seed`).
  """
  @spec args(map(), [atom()]) :: [String.t()]
  def args(%{"improver" => improver, "limit" => limit}, settings) do
    [
      "--improver-address",
      improver["address"],
      "--improver-model",
      improver["model"],
      "--max-tokens",
      Integer.to_string(limit["completion_tokens"])
    ] ++
      flag("--improver-key-env", improver["key_env"]) ++
      Enum.flat_map(settings, &flag(setting(&1), improver[Atom.to_string(&1)]))
  end

  @doc """
  The most an improving step with `inputs` can cost, in cents: its requests at
  their limits. Any other step costs nothing.
  """
  @spec estimate(map()) :: Decimal.t()
  def estimate(%{"improver" => %{"price" => price}, "limit" => limit}) do
    limit["calls"]
    |> Decimal.mult(cents(price, limit["prompt_tokens"], limit["completion_tokens"]))
  end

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
  What an improving step's tool is given besides its folders
  (`UpliftFactory.Runner`): its key's variable, and the improver's port. Any
  other step's, nothing.
  """
  @spec runs_with(map()) :: keyword()
  def runs_with(%{"improver" => %{"address" => address, "key_env" => key_env}}),
    do: [env: List.wrap(key_env), ports: [URI.parse(address).port]]

  def runs_with(_inputs), do: []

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
end
