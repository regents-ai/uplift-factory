defmodule UpliftFactoryWeb.AdminEpistemicLive do
  @moduledoc """
  Live operator observatory for `UpliftFactory.Epistemic`, behind the site's
  admin gate (`RegentPrivy.Owners` + `UpliftFactoryWeb.ErrorsAdmin`).

  Subscribes to `UpliftFactory.PubSub` `"epistemic:events"` so every distant-seed
  wave, Colab CU burn tick, blind failure-mode verdict, independent reproduction,
  sideways breakthrough, dead-end entry, basin exit, and saturation handover
  streams live from PostgreSQL.
  """

  use UpliftFactoryWeb, :live_view

  alias Regent.Primitives
  alias UpliftFactory.Epistemic
  alias UpliftFactory.Epistemic.ColabBurnAllocator
  alias UpliftFactoryWeb.Read

  @impl true
  def mount(_params, _session, socket) do
    if connected?(socket) and Process.whereis(UpliftFactory.PubSub) do
      Phoenix.PubSub.subscribe(UpliftFactory.PubSub, "epistemic:events")
    end

    {:ok,
     socket
     |> assign(
       page_title: "Epistemic Search Observatory",
       page_description:
         "Live B.6 epistemic contracts, distant-seed waves, blind failure-mode reviews, sideways leads, basin exits, and 1,200 CU Colab portfolio allocation.",
       snapshot: %Read{}
     )
     |> load_snapshot()}
  end

  @impl true
  def handle_info({:epistemic_event, _event}, socket) do
    {:noreply, load_snapshot(socket)}
  end

  def handle_info(_other, socket), do: {:noreply, socket}

  @impl true
  def handle_event("refresh", _params, socket) do
    {:noreply, load_snapshot(socket)}
  end

  defp load_snapshot(socket) do
    actor = socket.assigns.admin

    Read.now(socket, :snapshot, :all, fn ->
      with {:ok, campaigns} <- Epistemic.list_campaigns(actor: actor),
           {:ok, claims} <- Epistemic.list_claims(actor: actor),
           {:ok, events} <- Epistemic.list_events(actor: actor) do
        sorted_campaigns = Enum.sort_by(campaigns, & &1.updated_at, {:desc, DateTime})
        sorted_claims = Enum.sort_by(claims, & &1.inserted_at, {:desc, DateTime}) |> Enum.take(40)
        sorted_events = Enum.sort_by(events, & &1.inserted_at, {:desc, DateTime}) |> Enum.take(50)
        allocation = ColabBurnAllocator.allocate(sorted_campaigns)

        {:ok,
         %{
           campaigns: sorted_campaigns,
           claims: sorted_claims,
           events: sorted_events,
           allocation: allocation
         }}
      end
    end)
  end

  @impl true
  def render(assigns) do
    ~H"""
    <div class="rl-root legal-root rg-sheet rg-frame admin-messages">
      <main class="legal-page">
        <div class="admin-messages__head">
          <h1>Epistemic Search Observatory</h1>
          <button type="button" phx-click="refresh" class="rg-button rg-button--secondary">
            Refresh
          </button>
        </div>

        <Primitives.notice :if={@snapshot.state in [:error, :stale]} tone="error">
          Epistemic search records could not be read. Refresh to try again.
        </Primitives.notice>

        <section :if={@snapshot.state == :ready}>
          <h2>Colab Portfolio Burn Allocator</h2>
          <dl class="admin-messages__meta">
            <div>
              <dt>Global CU Cap</dt>
              <dd>{@snapshot.value.allocation.global_cu_cap} CU</dd>
            </div>
            <div>
              <dt>Total Spent</dt>
              <dd>{@snapshot.value.allocation.total_cu_spent} CU</dd>
            </div>
            <div>
              <dt>Remaining</dt>
              <dd>{@snapshot.value.allocation.global_cu_remaining} CU</dd>
            </div>
            <div>
              <dt>Active VM Slots</dt>
              <dd>
                {length(@snapshot.value.allocation.slots)} / {@snapshot.value.allocation.max_concurrent_vms}
              </dd>
            </div>
          </dl>

          <h2>Epistemic Contracts &amp; Basin State</h2>
          <Primitives.empty_state :if={@snapshot.value.campaigns == []} title="No epistemic campaigns">
            Freeze a contract via <code>mix uplift_factory.epistemic freeze</code>
            or <code>runners/epistemic/</code>.
          </Primitives.empty_state>

          <ol :if={@snapshot.value.campaigns != []} class="admin-messages__list">
            <li :for={camp <- @snapshot.value.campaigns} id={"epistemic-camp-#{camp.id}"}>
              <dl class="admin-messages__meta">
                <div>
                  <dt>Campaign</dt>
                  <dd><code>{camp.slug}</code> ({camp.track})</dd>
                </div>
                <div>
                  <dt>Status</dt>
                  <dd>{camp.status}</dd>
                </div>
                <div>
                  <dt>Wave / Zero-IG</dt>
                  <dd>{camp.current_wave} ({camp.zero_ig_waves}/{camp.saturation_waves_limit})</dd>
                </div>
                <div>
                  <dt>CU Spend</dt>
                  <dd>{camp.cu_spent} / {camp.cu_budget} CU</dd>
                </div>
                <div>
                  <dt>Basin Exits / Dead Ends</dt>
                  <dd>{length(camp.basin_exits)} / {length(camp.dead_ends)}</dd>
                </div>
                <div>
                  <dt>Retired Splits</dt>
                  <dd>{length(camp.retired_splits)}</dd>
                </div>
              </dl>
              <p>{camp.goal}</p>
            </li>
          </ol>

          <h2>Blind Review &amp; Reproduction Claims</h2>
          <Primitives.empty_state :if={@snapshot.value.claims == []} title="No claims submitted">
            Surviving seeds and sideways dual breakthroughs appear here for blind failure-mode review.
          </Primitives.empty_state>

          <ol :if={@snapshot.value.claims != []} class="admin-messages__list">
            <li :for={claim <- @snapshot.value.claims} id={"epistemic-claim-#{claim.id}"}>
              <dl class="admin-messages__meta">
                <div>
                  <dt>Family &amp; Kind</dt>
                  <dd><code>{claim.mechanism_family}</code> ({claim.kind})</dd>
                </div>
                <div>
                  <dt>State</dt>
                  <dd>{claim.state}</dd>
                </div>
                <div>
                  <dt>Blind Reviews</dt>
                  <dd>{length(claim.reviews)} / {length(claim.required_failure_modes)}</dd>
                </div>
              </dl>
              <p>{claim.claim_statement}</p>
            </li>
          </ol>

          <h2>Recent Append-Only Event Stream</h2>
          <ol :if={@snapshot.value.events != []} class="admin-messages__list">
            <li :for={ev <- @snapshot.value.events} id={"epistemic-ev-#{ev.id}"}>
              <code>{ev.event_type}</code> · wave {ev.wave} · {ev.actor_role}
              <span :if={ev.mechanism_family}>· <code>{ev.mechanism_family}</code></span>
              <span :if={ev.cu_delta > 0.0}>· {ev.cu_delta} CU</span>
            </li>
          </ol>
        </section>
      </main>
    </div>
    """
  end
end
