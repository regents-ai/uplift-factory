defmodule UpliftFactory.Factory.Job.OpenIntake do
  @moduledoc """
  Takes a job's material in: copies the folder into the project's workspace,
  under `jobs/<job>/intake/<material>` (`skill` for a Skill, `eval` for an
  eval's description and cases), before the transaction opens. The job's open
  action queues the intake step in the same transaction, so the job and its
  step are saved together. A job that is not saved leaves no copy behind.

  The step runs on the copy, so the folder it came from can change or go away.
  """

  use Ash.Resource.Change

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory.{AdoptionGate, ManagedOrder, Project, Workspace}

  @impl true
  def change(changeset, opts, _context) do
    material = Keyword.fetch!(opts, :material)

    changeset
    |> Ash.Changeset.before_transaction(&copy_in(&1, material))
    |> Ash.Changeset.after_transaction(&remove_unsaved/2)
  end

  # The copy's path is built from the project's checked name and the job's id.
  # The material is a folder on this machine named by an operator, the only
  # caller the action allows.
  # sobelow_skip ["Traversal.FileModule"]
  defp copy_in(changeset, material) do
    project_id = Ash.Changeset.get_attribute(changeset, :project_id)
    job_id = Ash.Changeset.get_attribute(changeset, :id)
    %Project{workspace: workspace} = Ash.get!(Project, project_id, actor: %System{})
    copy = Path.join(workspace, Workspace.intake(job_id, material))

    File.mkdir_p!(Path.dirname(copy))
    File.cp_r!(Ash.Changeset.get_argument(changeset, :material), copy)
    job_dir = Path.join([workspace, "jobs", job_id])
    runbook = Ash.Changeset.get_attribute(changeset, :runbook)

    # Hold all cases and Adoption Gate candidate files outside the Skill before
    # its first step can read or package it.
    if material == "skill" and match?(%{skills_pilot_success: s} when is_binary(s), runbook) do
      stage_skill_pilot_intake!(copy, job_dir, runbook)
    end

    Ash.Changeset.put_context(changeset, :job_dir, job_dir)
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp stage_skill_pilot_intake!(copy, job_dir, runbook) do
    intake_dir = Path.join(job_dir, "intake")
    proposed_src = Path.join(copy, "PROPOSED_SKILL.md")
    has_proposed? = File.regular?(proposed_src)

    if has_proposed? do
      proposed_dir = Path.join(intake_dir, "proposed-skill")
      File.mkdir_p!(proposed_dir)
      File.rename!(proposed_src, Path.join(proposed_dir, "SKILL.md"))
    end

    gate_req_src = Path.join(copy, "adoption_gate_request.json")

    if File.regular?(gate_req_src) do
      File.rename!(gate_req_src, Path.join(intake_dir, "adoption_gate_request.json"))
    end

    cases_src = Path.join(copy, "cases")
    pilot_cases = Path.join(intake_dir, "pilot-cases")

    if File.dir?(cases_src) do
      File.rename!(cases_src, pilot_cases)
    end

    if adoption_gate_intake?(runbook, has_proposed?) do
      AdoptionGate.materialize_contrast_cases!(pilot_cases)
    end
  end

  defp adoption_gate_intake?(runbook, has_proposed?) do
    has_proposed? or
      ManagedOrder.adoption_gate_env_mode?(Map.get(runbook, :env_mode)) or
      ManagedOrder.adoption_gate_offer?(Map.get(runbook, :skills_pilot_offer))
  end

  defp remove_unsaved(%{context: %{job_dir: job_dir}}, {:error, _error} = result) do
    File.rm_rf!(job_dir)
    result
  end

  defp remove_unsaved(_changeset, result), do: result
end
