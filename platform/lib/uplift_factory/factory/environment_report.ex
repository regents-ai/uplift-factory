defmodule UpliftFactory.Factory.EnvironmentReport do
  @moduledoc """
  An environment job's report for the customer, `report.md`: what was agreed,
  the source of the tasks, which tasks are
  sound and why any was dropped, the baseline with its repeats, how every
  container ran, the tools', images' and model's versions, and that it is a
  Techtree-run evaluation, not an independent audit.

  The soundness check (`UpliftFactory.Factory.Soundness`) writes it when too
  few tasks are sound, with no baseline; otherwise the baseline
  (`UpliftFactory.Factory.EnvironmentBaseline`) does.
  """

  alias UpliftFactory.Factory.{EnvironmentBaseline, Job, TaskGeneration}

  @doc """
  The report of `job`, which has its project, from its soundness check's
  summary and its baseline's, or `nil` when no baseline ran.
  """
  @spec markdown(Job.t(), map(), map() | nil) :: String.t()
  def markdown(%Job{project: project, coverage: coverage} = job, soundness, baseline) do
    tasks = soundness["tasks"]

    """
    # Environment report: #{project.name}

    Job #{job.id}, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d %H:%M UTC")}.

    ## Agreement

    #{coverage.statement}

    The environment must hold #{coverage.tasks} sound tasks. A task is sound when its known-good solution scores at least #{score(coverage.sound_bar)} and doing nothing scores less. Each sound task is attempted #{times(coverage.repeats)} in the baseline.
    Agreed by #{coverage.agreed_by}, #{Calendar.strftime(coverage.agreed_at, "%Y-%m-%d %H:%M UTC")}.

    ## Tasks

    #{length(tasks)} tasks in Harbor's format: #{Enum.map_join(tasks, ", ", & &1["task"])}. #{origin(job)}

    ## Soundness

    Each task ran twice in Harbor's own trial runner: once with Harbor's oracle agent, which runs the task's known-good solution, and once with its no-op agent, which does nothing. The task's own check scored each run.

    | Task | Known-good | Nothing | Sound |
    | --- | --- | --- | --- |
    #{Enum.map_join(tasks, "\n", &"| #{&1["task"]} | #{score(&1["oracle"])} | #{score(&1["nop"])} | #{yes(&1["sound"])} |")}

    #{dropped(tasks)}

    #{verdict(soundness)}#{autofa_line(soundness)}

    ## Baseline

    #{attempted(baseline)}

    ## Containers

    Every run had a container of its own, started from the task's image already on this machine, named by digest, with no network. Nothing was pulled or built during the job. Docker reported each container's network while it ran:

    #{containers(soundness, baseline)}

    Docker counted every container started on this machine while each step ran. A container with a network, any count but one container for each run, or a container left behind fails the step, and its result is not reported.

    The agent and the verifier share the trial container. These scores assume the agent leaves grading intact and are for compatibility evaluation.

    ## Versions

    - Harbor #{soundness["harbor"]}: its trial runner, its oracle and no-op agents, and each task's own check. Docker Engine #{soundness["docker"]}.
    - #{images(tasks)}#{model(baseline)}

    This is a Techtree-run evaluation, not an independent audit.
    """
  end

  defp origin(job) do
    if Enum.any?(
         job.steps,
         &(&1.kind == :task_generation and TaskGeneration.tasks(&1) == job.tasks)
       ),
       do: "Generated from the agreed list of CSV examples by the factory's fixed rules.",
       else:
         "Task generation was not part of this job: the tasks were written outside it and supplied to it."
  end

  defp dropped(tasks) do
    case Enum.reject(tasks, & &1["sound"]) do
      [] ->
        "No task was dropped."

      dropped ->
        "Dropped:\n\n" <> Enum.map_join(dropped, "\n", &"- #{&1["task"]}: #{&1["reason"]}.")
    end
  end

  defp verdict(%{"sound_tasks" => sound, "tasks" => tasks, "wanted" => wanted, "enough" => true}),
    do:
      "#{length(sound)} of #{length(tasks)} tasks are sound, at least the #{wanted} agreed, so the baseline ran on the sound tasks."

  defp verdict(%{
         "sound_tasks" => sound,
         "tasks" => tasks,
         "wanted" => wanted,
         "enough" => false
       }),
       do:
         "#{length(sound)} of #{length(tasks)} tasks are sound, fewer than the #{wanted} agreed, so the job stopped here and no baseline ran."

  defp attempted(nil), do: "None: too few tasks are sound."

  defp attempted(baseline) do
    rows =
      Enum.map_join(baseline["tasks"], "\n", fn task ->
        "| #{task["task"]} | #{task["passed"]} of #{length(task["rewards"])} | #{Enum.map_join(task["rewards"], ", ", &score/1)} |"
      end)

    """
    Each sound task was attempted #{times(baseline["repeats"])} by #{baseline["model"]}, with #{EnvironmentBaseline.mode(baseline)}. The task's instruction was followed by:

    > #{baseline["ask"]}

    Harbor scores the container's final state with the task's own check. An attempt passes when it scores at least #{score(baseline["pass_bar"])}, the sound bar.

    | Task | Passed | Scores |
    | --- | --- | --- |
    #{rows}

    Passed: #{EnvironmentBaseline.passed(baseline)}.\
    """
  end

  defp containers(soundness, nil), do: ran("Soundness", soundness["containers"])

  defp containers(soundness, baseline),
    do:
      ran("Soundness", soundness["containers"]) <> "\n" <> ran("Baseline", baseline["containers"])

  defp ran(step, %{"started" => started, "network" => "none", "left" => 0}),
    do:
      "- #{step}: #{started} containers, every one with network `none`; none was left once its run ended."

  defp images(tasks) do
    case tasks |> Enum.map(& &1["image"]) |> Enum.uniq() do
      [image] ->
        "Image: `#{image}`, already on this machine."

      images ->
        "Images, already on this machine: " <> Enum.map_join(images, ", ", &"`#{&1}`") <> "."
    end
  end

  defp model(nil), do: ""

  defp model(%{"settings" => settings} = baseline) do
    """

    - Model: #{baseline["model"]}, weights #{baseline["weights"]}, served on this machine by Ollama.
    - Every attempt: temperature #{settings["temperature"]}, top p #{settings["top_p"]}, at most #{settings["max_tokens"]} tokens per reply, the model's thinking on.\
    """
  end

  # A reward as the task's check gave it: "1", "0", "0.75"; "none" when it gave none.
  defp score(nil), do: "none"
  defp score(reward) when reward == trunc(reward), do: Integer.to_string(trunc(reward))
  defp score(reward), do: :erlang.float_to_binary(reward / 1, [:short])

  defp yes(true), do: "Yes"
  defp yes(false), do: "No"

  defp times(1), do: "once"
  defp times(count), do: "#{count} times"

  defp autofa_line(%{"autofa" => %{"clean" => true, "rollouts_checked" => n}}),
    do: "\n\nAutoFA rollout screening: clean (0 flagged across #{n} checked trials)."

  defp autofa_line(%{
         "autofa" => %{"clean" => false, "flagged_count" => f, "rollouts_checked" => n}
       }),
       do: "\n\nAutoFA rollout screening: flagged #{f} suspicious trial(s) across #{n} checked."

  defp autofa_line(_soundness), do: ""
end
