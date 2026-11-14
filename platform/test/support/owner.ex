defmodule UpliftFactory.Owner do
  @moduledoc """
  The owner every test opens its projects for, as an intake command gives
  it: the title and the customer (`UpliftFactory.Factory.Customer`), with
  any other of the project's attributes the test sets.
  """

  @doc "A project's title and customer, merged with `params`."
  @spec params(map()) :: map()
  def params(params \\ %{}),
    do:
      Map.merge(
        %{
          title: "Release slugs",
          customer: %{
            company: "Example Co",
            contact_name: "Ada Lovelace",
            contact_email: "ada@example.com"
          }
        },
        params
      )
end
