defmodule UpliftFactory.Limits do
  @moduledoc """
  The named allowances in `config :uplift_factory, :limits`, each spent through
  `UpliftFactory.Accounts.RequestRateLimiter`.
  """

  alias UpliftFactory.Accounts.RequestRateLimiter

  @doc "Spends one of `name`'s allowance for `who`: `:ok` or `:limited`."
  @spec spend(atom(), term()) :: :ok | :limited
  def spend(name, who) do
    case spend_until(name, who) do
      :ok -> :ok
      {:limited, _seconds} -> :limited
    end
  end

  @doc "As `spend/2`, saying when limited how many seconds are left of the window."
  @spec spend_until(atom(), term()) :: :ok | {:limited, pos_integer()}
  def spend_until(name, who) do
    config = :uplift_factory |> Application.fetch_env!(:limits) |> Keyword.fetch!(name)

    case RequestRateLimiter.admit({name, who}, config[:limit], config[:window_seconds]) do
      {:ok, _budget} -> :ok
      {:error, :rate_limited, budget} -> {:limited, budget.reset}
    end
  end
end
