defmodule UpliftFactory.Factory.Job.OpenIntake do
  @moduledoc """
  Takes a job's material in: copies the folder into the project's workspace,
  under `jobs/<job>/intake/skill`, before the transaction opens, then queues the
  intake step in the transaction, so the job and its step are saved together.
  A job that is not saved leaves no copy behind.

  The step runs on the copy, so the folder it came from can change or go away.
  """

  use Ash.Resource.Change

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Project, SkillCheck}

  @impl true
  def change(changeset, _opts, _context) do
    changeset
    |> Ash.Changeset.before_transaction(&copy_in/1)
    |> Ash.Changeset.after_action(&queue_check/2)
    |> Ash.Changeset.after_transaction(&remove_unsaved/2)
  end

  # The copy's path is built from the project's checked name and the job's id.
  # The material is a folder on this machine named by an operator, the only
  # caller the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp copy_in(changeset) do
    project_id = Ash.Changeset.get_attribute(changeset, :project_id)
    job_id = Ash.Changeset.get_attribute(changeset, :id)
    %Project{workspace: workspace} = Ash.get!(Project, project_id, actor: %System{})
    copy = Path.join(workspace, skill_path(job_id))

    File.mkdir_p!(Path.dirname(copy))
    File.cp_r!(Ash.Changeset.get_argument(changeset, :material), copy)
    Ash.Changeset.put_context(changeset, :job_dir, Path.join([workspace, "jobs", job_id]))
  end

  defp queue_check(_changeset, job) do
    tool = SkillCheck.tool()

    Factory.queue_step!(
      %{
        job_id: job.id,
        kind: :skill_check,
        tool: tool.name,
        tool_version: tool.version,
        costs_money: tool.costs_money,
        inputs: SkillCheck.inputs(skill_path(job.id))
      },
      actor: %System{}
    )

    {:ok, job}
  end

  defp remove_unsaved(%{context: %{job_dir: job_dir}}, {:error, _error} = result) do
    File.rm_rf!(job_dir)
    result
  end

  defp remove_unsaved(_changeset, result), do: result

  # Relative to the workspace, as every path a step keeps is.
  defp skill_path(job_id), do: Path.join(["jobs", job_id, "intake", "skill"])
end
