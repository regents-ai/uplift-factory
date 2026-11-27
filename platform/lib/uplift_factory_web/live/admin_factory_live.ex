defmodule UpliftFactoryWeb.AdminFactoryLive do
  @moduledoc """
  Operator console for `UpliftFactory.Factory`, behind the site's admin gate
  (`RegentPrivy.Owners` + `UpliftFactoryWeb.ErrorsAdmin`).

  Reads projects, jobs, steps and failed attempts through `UpliftFactory.Factory`
  code interfaces with the admin actor (`RegentAgents.Checks.Admin`) and exposes
  safe operator controls (spend cap, pause, resume, cancel, retry failed attempt,
  and customer package build). Subscribes to `Oban.Notifier` `:factory_jobs`
  events when connected so running jobs update live.
  """

  use UpliftFactoryWeb, :live_view

  alias Regent.Primitives
  alias UpliftFactory.Factory
  alias UpliftFactoryWeb.Read

  @active_states [
    :intake,
    :scoring_check,
    :baseline,
    :rewrite,
    :improvement,
    :selection,
    :final_test,
    :build,
    :eval_baseline,
    :eval_prime_rl,
    :task_generation,
    :task_check,
    :soundness,
    :environment_baseline,
    :qualify,
    :model_baseline,
    :training_package,
    :training_plan,
    :training,
    :model_final_test,
    :rerun
  ]

  @impl true
  def mount(_params, _session, socket) do
    if connected?(socket) do
      Oban.Notifier.listen([:factory_jobs])
    end

    {:ok,
     socket
     |> assign(
       page_title: "Factory",
       page_description: "Operator console for Skills, Evals, Environments and Models jobs.",
       snapshot: %Read{},
       action_notice: nil,
       action_tone: "info"
     )
     |> load_snapshot()}
  end

  @impl true
  def handle_info({:notification, :factory_jobs, _payload}, socket) do
    {:noreply, load_snapshot(socket)}
  end

  def handle_info(_other, socket), do: {:noreply, socket}

  @impl true
  def handle_event("refresh", _params, socket) do
    {:noreply, socket |> assign(action_notice: nil) |> load_snapshot()}
  end

  def handle_event("pause_job", %{"id" => id}, socket) do
    run_job_action(socket, id, &Factory.pause_job(&1, actor: &2), "Job paused.")
  end

  def handle_event("resume_job", %{"id" => id}, socket) do
    run_job_action(socket, id, &Factory.resume_job(&1, actor: &2), "Job resumed.")
  end

  def handle_event("cancel_job", %{"id" => id}, socket) do
    run_job_action(socket, id, &Factory.cancel_job(&1, actor: &2), "Job cancelled.")
  end

  def handle_event("clear_escalation", %{"id" => id}, socket) do
    run_job_action(socket, id, &Factory.clear_escalation(&1, actor: &2), "Escalation cleared.")
  end

  def handle_event("build_package", %{"id" => id}, socket) do
    case Factory.build_package(id, actor: socket.assigns.admin) do
      {:ok, artifact} ->
        {:noreply,
         socket
         |> assign(action_notice: "Built package #{artifact.path}.", action_tone: "info")
         |> load_snapshot()}

      {:error, error} ->
        {:noreply, assign(socket, action_notice: Exception.message(error), action_tone: "error")}
    end
  end

  def handle_event("retry_attempt", %{"id" => attempt_id}, socket) do
    case Factory.retry_attempt(attempt_id, actor: socket.assigns.admin) do
      {:ok, _attempt} ->
        {:noreply,
         socket
         |> assign(action_notice: "Queued attempt retry.", action_tone: "info")
         |> load_snapshot()}

      {:error, error} ->
        {:noreply, assign(socket, action_notice: Exception.message(error), action_tone: "error")}
    end
  end

  def handle_event("set_spend_cap", %{"name" => name, "cents" => raw_cents}, socket) do
    with {cents, ""} <- Integer.parse(String.trim(raw_cents)),
         true <- cents >= 0,
         {:ok, project} <- Factory.get_project(name, actor: socket.assigns.admin),
         {:ok, _updated} <- Factory.set_spend_cap(project, cents, actor: socket.assigns.admin) do
      {:noreply,
       socket
       |> assign(
         action_notice: "Spend cap for #{name} set to #{cents} cents.",
         action_tone: "info"
       )
       |> load_snapshot()}
    else
      {:error, error} ->
        {:noreply, assign(socket, action_notice: Exception.message(error), action_tone: "error")}

      _invalid ->
        {:noreply,
         assign(socket,
           action_notice: "Spend cap must be a whole number of cents (0 or more).",
           action_tone: "error"
         )}
    end
  end

  def handle_event(_unknown, _params, socket), do: {:noreply, socket}

  defp run_job_action(socket, job_id, fun, ok_message) do
    actor = socket.assigns.admin

    with {:ok, job} <- Factory.get_job(job_id, actor: actor),
         {:ok, _updated} <- fun.(job, actor) do
      {:noreply,
       socket
       |> assign(action_notice: ok_message, action_tone: "info")
       |> load_snapshot()}
    else
      {:error, error} ->
        {:noreply, assign(socket, action_notice: Exception.message(error), action_tone: "error")}
    end
  end

  defp load_snapshot(socket) do
    actor = socket.assigns.admin

    Read.now(socket, :snapshot, :all, fn ->
      with {:ok, projects} <-
             Factory.list_projects(
               actor: actor,
               load: [:spent_cents, :held_cents, :committed_cents]
             ),
           {:ok, jobs} <-
             Factory.list_jobs(
               actor: actor,
               query: Ash.Query.sort(UpliftFactory.Factory.Job, inserted_at: :desc),
               load: [
                 :project,
                 :attempts_count,
                 :retries,
                 :cost_cents,
                 steps: :artifacts,
                 attempts: []
               ]
             ) do
        {:ok,
         %{
           projects: Enum.sort_by(projects, & &1.inserted_at, {:desc, DateTime}),
           jobs: Enum.take(jobs, 50)
         }}
      end
    end)
  end

  @impl true
  def render(assigns) do
    ~H"""
    <div class="rl-root legal-root rg-sheet rg-frame admin-messages">
      <main class="legal-page">
        <div style="display:flex;justify-content:space-between;align-items:center;gap:1rem;">
          <h1>Factory</h1>
          <button type="button" phx-click="refresh" class="rg-button rg-button--secondary">
            Refresh
          </button>
        </div>

        <Primitives.notice :if={@action_notice} tone={@action_tone}>
          {@action_notice}
        </Primitives.notice>

        <Primitives.notice :if={@snapshot.state in [:error, :stale]} tone="error">
          Factory records could not be read. Refresh to try again.
        </Primitives.notice>

        <section :if={@snapshot.state == :ready} style="margin-top:1.5rem;">
          <h2>Projects</h2>
          <Primitives.empty_state :if={@snapshot.value.projects == []} title="No projects">
            Projects opened from the CLI or order bridge show here.
          </Primitives.empty_state>

          <ol :if={@snapshot.value.projects != []} class="admin-messages__list">
            <li :for={project <- @snapshot.value.projects} id={"project-#{project.id}"}>
              <dl class="admin-messages__meta">
                <div>
                  <dt>Project</dt>
                  <dd><code>{project.name}</code> ({project.kind})</dd>
                </div>
                <div>
                  <dt>Title</dt>
                  <dd>{project.title}</dd>
                </div>
                <div>
                  <dt>Spend cap</dt>
                  <dd>{project.spend_cap_cents} cents</dd>
                </div>
                <div>
                  <dt>Committed</dt>
                  <dd>{format_decimal(project.committed_cents)} cents</dd>
                </div>
              </dl>
              <form
                phx-submit="set_spend_cap"
                style="display:flex;gap:0.5rem;align-items:center;margin-top:0.5rem;"
              >
                <input type="hidden" name="name" value={project.name} />
                <input
                  type="number"
                  name="cents"
                  min="0"
                  value={project.spend_cap_cents}
                  aria-label={"Spend cap cents for #{project.name}"}
                  style="width:8rem;"
                />
                <button type="submit" class="rg-button rg-button--secondary">Update cap</button>
              </form>
            </li>
          </ol>
        </section>

        <section :if={@snapshot.state == :ready} style="margin-top:2rem;">
          <h2>Jobs</h2>
          <Primitives.empty_state :if={@snapshot.value.jobs == []} title="No jobs">
            Jobs run across Skills, Evals, Environments and Models show here.
          </Primitives.empty_state>

          <ol :if={@snapshot.value.jobs != []} class="admin-messages__list">
            <li :for={job <- @snapshot.value.jobs} id={"job-#{job.id}"}>
              <dl class="admin-messages__meta">
                <div>
                  <dt>Project</dt>
                  <dd><code>{job.project.name}</code> ({job.project.kind})</dd>
                </div>
                <div>
                  <dt>Job</dt>
                  <dd><code>{String.slice(job.id, 0, 8)}</code></dd>
                </div>
                <div>
                  <dt>State</dt>
                  <dd>
                    <code>{job.state}</code>
                    <span :if={job.paused_at}> · paused</span>
                  </dd>
                </div>
                <div>
                  <dt>Attempts</dt>
                  <dd>{job.attempts_count} ({job.retries} retries)</dd>
                </div>
                <div>
                  <dt>Cost</dt>
                  <dd>{format_decimal(job.cost_cents)} cents</dd>
                </div>
                <div :if={latest_step(job)}>
                  <dt>Latest step</dt>
                  <dd>{step_label(latest_step(job))}</dd>
                </div>
                <div :if={colab_line(latest_step(job))}>
                  <dt>Colab GPU</dt>
                  <dd>{colab_line(latest_step(job))}</dd>
                </div>
                <div :if={job.external_order_id}>
                  <dt>Order</dt>
                  <dd>
                    <code>{job.external_order_id}</code>
                    <span :if={job.delivered_at}> · delivered</span>
                    <span :if={is_nil(job.delivered_at)}> · pending delivery</span>
                  </dd>
                </div>
                <div :if={job.runbook}>
                  <dt>Runbook</dt>
                  <dd>
                    <code>{job.runbook.mode}</code>
                    <span :if={job.runbook.auto_deliver}> · auto-deliver</span>
                  </dd>
                </div>
                <div :if={job.escalation_reason}>
                  <dt>Escalated</dt>
                  <dd>{job.escalation_reason}</dd>
                </div>
              </dl>

              <div style="display:flex;flex-wrap:wrap;gap:0.5rem;margin-top:0.75rem;">
                <button
                  :if={job.escalation_reason}
                  type="button"
                  phx-click="clear_escalation"
                  phx-value-id={job.id}
                  class="rg-button rg-button--secondary"
                >
                  Clear escalation
                </button>
                <button
                  :if={active?(job) and is_nil(job.paused_at)}
                  type="button"
                  phx-click="pause_job"
                  phx-value-id={job.id}
                  class="rg-button rg-button--secondary"
                >
                  Pause
                </button>
                <button
                  :if={not is_nil(job.paused_at)}
                  type="button"
                  phx-click="resume_job"
                  phx-value-id={job.id}
                  class="rg-button rg-button--secondary"
                >
                  Resume
                </button>
                <button
                  :if={active?(job) or not is_nil(job.paused_at)}
                  type="button"
                  phx-click="cancel_job"
                  phx-value-id={job.id}
                  class="rg-button rg-button--secondary"
                >
                  Cancel
                </button>
                <button
                  :if={job.state == :reported and not packaged?(job)}
                  type="button"
                  phx-click="build_package"
                  phx-value-id={job.id}
                  class="rg-button rg-button--secondary"
                >
                  Build package
                </button>
                <button
                  :for={attempt <- retryable_attempts(job)}
                  type="button"
                  phx-click="retry_attempt"
                  phx-value-id={attempt.id}
                  class="rg-button rg-button--secondary"
                >
                  Retry {attempt.case_id} ({attempt.arm} #{attempt.repeat})
                </button>
              </div>
            </li>
          </ol>
        </section>
      </main>
    </div>
    """
  end

  defp active?(%{state: state}), do: state in @active_states

  defp latest_step(%{steps: []}), do: nil

  defp latest_step(%{steps: steps}),
    do: Enum.max_by(steps, & &1.inserted_at, DateTime)

  defp step_label(step), do: "#{step.kind} · #{step.tool} #{step.tool_version}"

  defp colab_line(%{summary: %{"colab" => %{"gpu" => gpu} = colab}}) do
    cu = colab["compute_units_used"]
    secs = colab["elapsed_seconds"]
    if is_number(cu), do: "#{gpu} · #{cu} CU · #{secs}s", else: "#{gpu} · #{secs}s"
  end

  defp colab_line(_step), do: nil

  defp packaged?(%{steps: steps}) do
    Enum.any?(steps, fn step ->
      Enum.any?(step.artifacts || [], &(&1.kind == :package))
    end)
  end

  defp retryable_attempts(%{attempts: attempts}) do
    retried_ids = MapSet.new(attempts, & &1.retry_of_id)

    attempts
    |> Enum.filter(&(&1.outcome == :error and not MapSet.member?(retried_ids, &1.id)))
    |> Enum.take(5)
  end

  defp format_decimal(nil), do: "0"
  defp format_decimal(val), do: Decimal.to_string(val, :normal)
end
