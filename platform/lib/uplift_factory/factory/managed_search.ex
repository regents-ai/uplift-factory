defmodule UpliftFactory.Factory.ManagedSearch do
  @moduledoc "Colab candidate search on the source material for one manually started paid lane."
  @behaviour UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{SkillColab, Workspace}
  alias UpliftFactory.Runner.Uv

  @folders %{eval: "eval", environment: "source", forecasting: "forecasting"}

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

    %{
      "lane" => Atom.to_string(project.kind),
      "source" => Workspace.intake(job.id, Map.fetch!(@folders, project.kind)),
      "cap_cents" => job.runbook.max_gpu_cents,
      "job_id" => job.id,
      "success" => job.runbook.order_success,
      "policy" => Application.get_env(:uplift_factory, :skills_colab_policy, %{}),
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
  end

  @impl true
  def reads(inputs), do: [inputs["source"]]
  defdelegate estimate(inputs), to: SkillColab
  defdelegate minimum(inputs), to: SkillColab
  defdelegate cost(inputs, summary), to: SkillColab
  defdelegate recorded(dir), to: SkillColab

  @impl true
  # sobelow_skip ["Traversal.FileModule"]
  def args(inputs, workspace, dir) do
    spec = Map.update!(inputs, "source", &Path.join(workspace, &1))
    path = Path.join(dir, ".spec.json")
    File.write!(path, Jason.encode!(spec))
    [Path.join(Uv.environment(tool()), "skills_loop.py"), "--spec", path]
  end

  @impl true
  # sobelow_skip ["Traversal.FileModule"]
  def report(dir, _job, _output) do
    with {:ok, bytes} <- File.read(Path.join(dir, "improvement.json")),
         {:ok, summary} <- Jason.decode(bytes) do
      {:ok, summary, "improvement.json"}
    else
      _ -> {:error, "The managed search did not finish a readable report."}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_managed_search!(job, actor: %System{})
end
