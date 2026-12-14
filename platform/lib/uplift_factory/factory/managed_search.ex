defmodule UpliftFactory.Factory.ManagedSearch do
  @moduledoc "Colab candidate search on the source material for one manually started paid lane."
  @behaviour UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{SkillColab, Workspace}
  alias UpliftFactory.Runner.Uv

  @folders %{eval: "eval", environment: "source", forecasting: "forecasting"}

  @stop_reasons %{
    "plateau" => "Each approach went two attempts without a verified gain on the working data.",
    "approaches_exhausted" => "All scheduled variants were tried.",
    "budget_limit" => "The remaining run conditions did not allow another compute session.",
    "insufficient_cap" => "The remaining run conditions did not allow another compute session.",
    "uncertified_rate" => "The remaining run conditions did not allow another compute session.",
    "interrupted" => "The run ended after an interruption.",
    "unconfirmed_stop" => "The provider could not confirm release of the session.",
    "runtime_failed" => "The compute session failed."
  }

  @doc "Describes the recorded search and its stopping reason in the customer report."
  def conclusion(summary) do
    rounds = summary["rounds"] || []
    families = for %{"family" => name} <- rounds, uniq: true, do: name

    trials =
      case rounds do
        [_] -> "1 trial"
        _ -> "#{length(rounds)} trials"
      end

    "The factory completed #{trials}#{coverage(families)}. #{stopping(summary["stop_reason"], families)}"
  end

  defp coverage([]), do: ""
  defp coverage([_]), do: " using one approach"
  defp coverage(families), do: " using #{length(families)} approaches"

  defp stopping("plateau", []), do: "The last trial did not improve the working score."

  defp stopping(reason, _families),
    do: Map.get(@stop_reasons, reason, "The recorded reason was #{reason}.")

  @impl true
  def tool, do: %{SkillColab.tool() | name: "managed-colab-search"}

  def tool(%{"lane" => "environment"}) do
    python =
      Path.join([
        Uv.environment(UpliftFactory.Factory.Soundness.tool()),
        ".venv",
        "bin",
        "python"
      ])

    %{tool() | network: :containers, command: python}
  end

  def tool(_inputs), do: tool()

  @impl true
  def inputs(job) do
    %{project: project} = Ash.load!(job, :project, actor: %System{})
    rb = job.runbook || %{}

    %{
      "lane" => Atom.to_string(project.kind),
      "source" => Workspace.intake(job.id, Map.fetch!(@folders, project.kind)),
      "cap_cents" => job.runbook.max_gpu_cents,
      "job_id" => job.id,
      "order_id" => job.external_order_id,
      "success" => job.runbook.order_success,
      "policy" => managed_colab_policy(),
      "horizon" => 7,
      "season_length" => 7,
      "n_origins" => 20,
      "step_size" => 3,
      "cutoff_ratio" => 0.8,
      "image" =>
        Application.get_env(
          :uplift_factory,
          :managed_harbor_image,
          "python@sha256:e48f59cdba69a3cbd9ed2cf0f348d90d45a8d350d98134cf1070bc106ee9ed90"
        )
    }
    |> maybe_put("preferred_model", Map.get(rb, :preferred_model))
    |> maybe_put("target_effort", Map.get(rb, :target_effort))
    |> maybe_put("api_provider", Map.get(rb, :api_provider))
    |> maybe_put("api_model", Map.get(rb, :api_model))
    |> maybe_put("evaluation_mode", Map.get(rb, :evaluation_mode))
    |> maybe_put("env_mode", Map.get(rb, :env_mode))
    |> maybe_put("case_format", Map.get(rb, :case_format))
    |> maybe_put("repo_url", Map.get(rb, :repo_url))
  end

  defp maybe_put(map, _key, nil), do: map
  defp maybe_put(map, _key, ""), do: map
  defp maybe_put(map, key, val), do: Map.put(map, key, val)

  @impl true
  def reads(inputs), do: [inputs["source"]]
  defdelegate estimate(inputs), to: SkillColab
  defdelegate minimum(inputs), to: SkillColab
  defdelegate cost(inputs, summary), to: SkillColab
  defdelegate recorded(dir), to: SkillColab

  @impl true
  # sobelow_skip ["Traversal.FileModule"]
  def args(inputs, workspace, dir) do
    spec =
      inputs
      |> UpliftFactory.Factory.AttemptNotes.bind_order()
      |> Map.update!("source", &Path.join(workspace, &1))

    path = Path.join(dir, ".spec.json")
    File.write!(path, Jason.encode!(spec))
    [Path.join(Uv.environment(tool()), "skills_loop.py"), "--spec", path]
  end

  @impl true
  # sobelow_skip ["Traversal.FileModule"]
  def report(dir, _job, _output) do
    with {:ok, bytes} <- File.read(Path.join(dir, "improvement.json")),
         {:ok, summary} <- Jason.decode(bytes) do
      {:ok, UpliftFactory.Factory.AttemptNotes.attach(summary, dir), "improvement.json"}
    else
      _ -> {:error, "The managed search did not finish a readable report."}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_managed_search!(job, actor: %System{})

  defp managed_colab_policy do
    case Application.get_env(:uplift_factory, :skills_colab_policy, %{}) do
      %{"tier" => _} = single -> single
      %{"T4" => %{} = t4} -> Map.put_new(t4, "gpu", "T4")
      %{"L4" => %{} = l4} -> Map.put_new(l4, "gpu", "L4")
      other when is_map(other) -> other
      _ -> %{}
    end
  end
end
