defmodule UpliftFactory.Points.PairedAgent do
  @moduledoc """
  Regent Points' check of a pairing: it reads the pairing, kept after an
  unpair, and answers with what Points records for the person who made the
  pairing code.

  `existing/2` lists, for `RegentPoints.StartAwards`, each person's earliest
  pairing made before the moment the run asks about, the time it runs, that is
  still paired; `held/2` answers, before the start, whether one account's
  person has a pairing still paired now.
  """

  alias UpliftFactory.Accounts
  alias UpliftFactory.Actors.System

  def verify(%{"source_event_key" => id}) do
    case RegentAgents.pairing_history(id) do
      {:ok, %{} = pairing} -> with_account(pairing)
      {:ok, nil} -> {:error, :pairing_not_found}
    end
  end

  def existing("agent.activated", at) do
    {:ok, pairings} = RegentAgents.pairings_held_from_before(at)

    accounts =
      pairings
      |> Enum.map(& &1.privy_user_id)
      |> Accounts.accounts_by_privy_dids!(actor: %System{})
      |> Map.new(&{&1.privy_user_id, &1.id})

    for %{privy_user_id: did} = pairing <- pairings, Map.has_key?(accounts, did) do
      {accounts[did],
       %{source_app: UpliftFactory.site(), source_kind: "pairing", source_event_key: pairing.id}}
    end
  end

  def held("agent.activated", account_id) do
    with {:ok, account} <- Accounts.points_account(account_id, actor: %System{}),
         {:ok, pairings} <- RegentAgents.pairing_histories(account.privy_user_id) do
      {:ok, Enum.any?(pairings, &is_nil(&1.revoked_at))}
    end
  end

  defp with_account(pairing) do
    case Accounts.get_by_privy_did(pairing.privy_user_id, actor: %System{}) do
      {:ok, %{} = account} -> {:ok, facts(pairing, account)}
      {:ok, nil} -> {:error, :pairing_account_not_found}
      {:error, reason} -> {:retry, reason}
    end
  end

  defp facts(pairing, account) do
    %{
      source_app: UpliftFactory.site(),
      source_kind: "pairing",
      source_event_key: pairing.id,
      account_id: account.id,
      actor_kind: "agent",
      # The agent's wallet, so the Points page names the agent the person paired.
      actor_id: pairing.wallet,
      source_action_at: pairing.paired_at,
      qualified_at: pairing.paired_at,
      evidence_ref: "pairing:" <> pairing.id,
      evidence: %{"attribution_link_id" => pairing.id}
    }
  end
end
