defmodule UpliftFactory.Factory.Attempt.Spend do
  @moduledoc """
  Adds what one try of an attempt spent to the attempt: the prompt and
  completion tokens the model reported, and their cost at the attempt's model's
  price. A try that ends in an error after the model has answered spent them
  all the same, so they are kept (`:spend`, in their own transaction) before the
  attempt's background job tries again; the try that finishes the attempt adds
  its own as it does (`UpliftFactory.Factory.Attempt.Run`). An attempt's tokens
  and cost are every try's together, and its project's spend is what was spent.
  """

  use Ash.Resource.Change

  alias UpliftFactory.Factory.Measurement

  @impl true
  def change(%{data: attempt} = changeset, _opts, _context) do
    prompt = Ash.Changeset.get_argument(changeset, :prompt_tokens)
    completion = Ash.Changeset.get_argument(changeset, :completion_tokens)
    Ash.Changeset.force_change_attributes(changeset, spent(attempt, prompt, completion))
  end

  @doc "`attempt`'s tokens and cost with a try's `prompt` and `completion` tokens added."
  @spec spent(UpliftFactory.Factory.Attempt.t(), non_neg_integer(), non_neg_integer()) :: map()
  def spent(attempt, prompt, completion) do
    %{
      prompt_tokens: (attempt.prompt_tokens || 0) + prompt,
      completion_tokens: (attempt.completion_tokens || 0) + completion,
      cost_cents:
        Decimal.add(attempt.cost_cents, Measurement.cost(attempt.config, prompt, completion))
    }
  end
end
