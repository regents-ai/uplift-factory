defmodule UpliftFactory.Actors.Human do
  @moduledoc """
  A signed-in person: the account's id, every wallet it links, lowercased, and
  how others see them beside what they write, `UpliftFactory.PublicIdentity.person/1`.

  Agent delegation uses `UpliftFactory.Actors.Agent`; it never grants this role.
  """
  @enforce_keys [:human_account_id]
  defstruct [
    :human_account_id,
    :person,
    :acting_agent_id,
    :pairing_id,
    wallet_addresses: [],
    role: :human
  ]

  def for_account(account) do
    %__MODULE__{
      human_account_id: account.id,
      person: UpliftFactory.PublicIdentity.person(account),
      wallet_addresses:
        [account.wallet_address | List.wrap(account.wallet_addresses)]
        |> Enum.filter(&is_binary/1)
        |> Enum.map(&String.downcase/1)
        |> Enum.uniq()
    }
  end
end
