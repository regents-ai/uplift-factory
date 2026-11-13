defmodule UpliftFactory.Actors.Agent do
  @moduledoc """
  A SIWA agent retains its own identity and its current account delegation.

  `connection` is set when the agent is a connected app's own identity, acting
  through the hosted MCP server with the token its person approved: what
  `RegentOAuth.verify/3` answered for that token. The same app may then also run
  its identity tools (`UpliftFactory.Agents.Connection`).

  `name` is the agent's profile name, nil until it gives itself one. `person` is
  how others see the person it is paired with (`UpliftFactory.PublicIdentity.person/1`),
  whom what it posts here is from; nil while it is not paired.
  """
  @enforce_keys [:agent_id, :wallet_address, :name]
  defstruct [
    :id,
    :agent_id,
    :wallet_address,
    :name,
    :person,
    :human_account_id,
    :privy_user_id,
    :pairing_id,
    :acting_agent_id,
    :connection,
    # The person's shared profile (`RegentIdentity.profile_id/2`), whom a
    # payment the agent makes is for; nil until they have one.
    :beneficiary_profile_id,
    wallet_addresses: [],
    pairing: :none,
    role: :agent
  ]

  @type t :: %__MODULE__{}

  def for_agent(agent, pairing \\ :none) do
    %__MODULE__{
      id: agent.id,
      agent_id: agent.id,
      acting_agent_id: agent.id,
      wallet_address: agent.wallet_address,
      name: agent.name,
      pairing: pairing
    }
  end

  def paired(agent, account, pairing, profile_id) do
    %{
      for_agent(agent)
      | human_account_id: account.id,
        privy_user_id: pairing.privy_user_id,
        pairing_id: pairing.id,
        beneficiary_profile_id: profile_id,
        person: UpliftFactory.PublicIdentity.person(account),
        pairing: :active
    }
  end
end
