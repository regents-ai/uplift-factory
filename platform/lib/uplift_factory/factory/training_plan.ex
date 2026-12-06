defmodule UpliftFactory.Factory.TrainingPlan do
  @moduledoc """
  A model job's training plan, written and checked but not run
  (`runners/training_plan/plan.py`): what a supervised fine-tuning run with
  Prime Intellect's prime-rl would need. It is given the training cases alone;
  the held-out cases are never given to it. It trains nothing, downloads
  nothing and needs no network.

  Into its folder it writes `plan/sft.toml`, the settings for prime-rl's `sft`
  command at v0.12.0 (LoRA on the agreed candidate weights, no validation or
  evaluation section), and `plan/dataset/train.jsonl`, the training cases as
  the prompt and completion rows prime-rl's trainer reads. The settings are
  parsed by prime-rl's own loader, which its `sft` command runs first, and the
  rows are read back as its trainer reads them (`plan.json`).

  Then it writes the job's report for the customer, `report.md`: the
  qualification, what was agreed, the baseline, the training environment and
  plan, what must be decided before training (with no price for a GPU run,
  which nobody has found out) and what is still to do. It says that no
  training has run. Once it has run, the job waits for a person to approve
  training (`UpliftFactory.Factory.TrainingApproval`), which then runs on this
  machine (`UpliftFactory.Factory.Training`).
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Measurement, ModelBaseline, Qualify, Workspace}
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "prime-rl",
    version: "0.12.0",
    command: "python",
    environment: "training_plan",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @plan "plan.json"
  @report "report.md"

  @impl true
  def tool, do: @tool

  # The training cases, relative to the workspace, the weights training would
  # start from and the run's name.
  @impl true
  def inputs(job) do
    %{project: project, steps: steps} = Ash.load!(job, [:project, :steps], actor: %System{})
    package = Enum.find(steps, &(&1.kind == :training_package))

    %{
      "training" => Workspace.intake(job.id, "training"),
      "environment" => Path.join(Run.folder(package), package.summary["environment"]),
      "model" => job.model_success.candidate_weights,
      "run_name" => project.name <> "-sft"
    }
  end

  @impl true
  def args(inputs, workspace, _dir) do
    env_args =
      case inputs["environment"] do
        nil -> []
        env -> ["--environment", Path.join(workspace, env)]
      end

    opt_args =
      case inputs["optimizer"] do
        opt when is_binary(opt) and opt != "" -> ["--optimizer", opt]
        _ -> []
      end

    [
      @tool |> Uv.environment() |> Path.join("plan.py"),
      "--training",
      Path.join(workspace, inputs["training"]),
      "--model",
      inputs["model"],
      "--run-name",
      inputs["run_name"],
      "--report",
      @plan
    ] ++ env_args ++ opt_args
  end

  @impl true
  def reads(%{"environment" => env} = inputs) when is_binary(env), do: [inputs["training"], env]
  def reads(inputs), do: [inputs["training"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @plan)) do
      {:ok, json} ->
        plan = Jason.decode!(json)

        File.write!(
          Path.join(dir, @report),
          markdown(job, plan, Path.relative_to(dir, job.project.workspace))
        )

        {:ok, plan, @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_training_plan!(job, actor: %System{})

  # The description is the job's own copy, inside the project's workspace.
  # sobelow_skip ["Traversal.FileModule"]
  defp markdown(%{project: project, model_success: success} = job, plan, folder) do
    qualify = step(job, :qualify).summary
    baseline = step(job, :model_baseline).summary
    package_step = step(job, :training_package)
    package = package_step.summary

    description =
      [project.workspace, Workspace.intake(job.id, "eval"), "description.md"]
      |> Path.join()
      |> File.read!()
      |> String.trim()

    """
    # Model report: #{project.name}

    Job #{job.id}, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d %H:%M UTC")}.

    This job has stopped before training, waiting for a person to approve it. No training has run, and neither question below is answered yet.

    ## Work

    #{description}

    ## Qualification

    #{qualification(qualify)}

    ## Agreed success

    #{success.statement}

    - Training: after training, #{success.candidate_model} solves at least #{Measurement.percent(success.training_bar)} more of the held-out attempts than it did before, by more than chance.
    - Replacement: the trained #{success.candidate_model} solves at least #{Measurement.percent(success.replacement_bar)} of the held-out attempts, enough to replace #{success.reference_model}.

    The baseline imported `#{success.candidate_weights}` at the pinned revision #{baseline["model_source"]["source"]["revision"]} on this machine. Training must use the same source files. The model it would replace is #{success.reference_model}. Each case is asked #{times(success.repeats)} in every measurement.

    The cases were split once, when this was agreed: #{length(success.training_cases)} for training and #{length(success.held_out_cases)} held out to measure it. The held-out cases are #{Enum.join(success.held_out_cases, ", ")}; none of them is in the training environment or the training plan.

    Agreed by #{success.agreed_by}, #{Calendar.strftime(success.agreed_at, "%Y-%m-%d %H:%M UTC")}.

    ## Baseline

    Before any training, on the #{baseline["tasks"][ModelBaseline.set()]} held-out cases:

    | | Held-out cases |
    | --- | --- |
    | Original model | #{ModelBaseline.measured(baseline, "candidate")} |
    | #{success.reference_model} (reference) | #{ModelBaseline.measured(baseline, "reference")} |

    #{comparison(baseline)}

    #{answered(success, baseline)}

    ## Training plan

    #{environment(package, Run.folder(package_step))}

    #{settings(plan, folder)}

    ## To decide

    Before training runs, a person approves it and sets its learning rate, which the plan leaves to prime-rl's default. Here, training is a small run on our own machine's GPU, with Hugging Face's TRL and PEFT on the plan above, for its #{plan["plan"]["max_steps"]} steps (#{plan["plan"]["epochs"]} passes over #{length(plan["cases"])} cases, #{plan["plan"]["batch_size"]} per step).

    A full GPU run with prime-rl has not been priced, and this report gives no price. Before one can run, someone must decide:

    - the GPU type and how many, and where the run happens;
    - how many hours to allow; nobody has timed a step on any GPU;
    - whether the trained model should answer with its thinking on, as it was measured, while the training answers hold the answer alone;
    - who approves the spend.

    ## Still to do

    1. A person approves training, with its learning rate.
    2. Training runs on the plan above, on our own machine.
    3. The trained #{success.candidate_model} is measured on the same held-out cases, asked #{times(success.repeats)} each, beside this baseline.
    4. Both questions are answered from that measurement, in the job's final report.

    ## Versions

    - Measured with Verifiers #{ModelBaseline.tool().version}: the model's own sampling (temperature #{baseline["settings"]["temperature"]}, top p #{baseline["settings"]["top_p"]}), at most #{baseline["settings"]["max_tokens"]} tokens per reply, the model's thinking on.
    - #{weights(baseline)}
    - Training environment packaged with Verifiers #{package["verifiers"]} and Hatchling #{package["hatchling"]}.
    - Training plan written for prime-rl #{plan["prime_rl"]["release"]} (commit #{plan["prime_rl"]["commit"]}), checked with its configuration package #{plan["prime_rl"]["configs"]}, renderers #{plan["renderers"]} and Hugging Face datasets #{plan["datasets"]}.

    This is a Techtree-run evaluation, not an independent audit.
    """
  end

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp qualification(%{"facts" => facts, "reasons" => reasons}) do
    verdict =
      if Enum.all?(reasons, & &1["met"]),
        do: "Fit: every reason is met.",
        else: "Not fit."

    """
    #{facts["cases"]} cases, graded by #{facts["grading"]}. Prompts run #{Qualify.lengths(facts["prompts"])}; answers #{Qualify.lengths(facts["answers"])}. #{facts["distinct_answers"]} distinct answers; the most common is #{Measurement.percent(facts["largest_answer_share"])} of the cases.

    | Reason | Met | Found |
    | --- | --- | --- |
    #{Enum.map_join(reasons, "\n", &"| #{&1["check"]} | #{if &1["met"], do: "yes", else: "no"} | #{&1["message"]} |")}

    #{verdict}\
    """
  end

  defp comparison(%{"comparisons" => [compared]}),
    do:
      "The candidate against the reference: #{Measurement.difference(compared)}, by the Cochran-Mantel-Haenszel test."

  defp comparison(%{"comparisons" => []}),
    do: "The reference was not measured, so the two models are not compared."

  defp answered(success, baseline) do
    candidate = baseline["arms"]["candidate"][ModelBaseline.set()]["score"]

    "Before training, the original model solves #{Measurement.percent(candidate)} of the held-out attempts; " <>
      "the replacement bar is #{Measurement.percent(success.replacement_bar)}. " <>
      "Whether training improves it, and whether the trained model meets either bar, is not known until a trained model is measured."
  end

  defp environment(package, folder) do
    "The training cases alone are packaged as the Prime Intellect Verifiers environment `#{package["package"]}` #{package["version"]} (#{package["cases"]} cases), at `#{Path.join(folder, package["environment"])}`. " <>
      "Verifiers' own check passed on every case: each known-good answer passes (#{package["validation"]["gold"]} of #{package["cases"]}) and an empty attempt fails (#{package["validation"]["noop"]} of #{package["cases"]}). " <>
      "Its wheel is `#{Path.join(folder, package["wheel"])}`. It has not been published."
  end

  defp settings(plan, folder) do
    %{"plan" => settings, "renderer" => renderer, "dataset" => dataset} = plan

    """
    The settings for prime-rl's `sft` command are `#{Path.join(folder, settings["settings"])}`: LoRA fine-tuning (rank #{settings["lora_rank"]}, alpha #{settings["lora_alpha"]}) of `#{plan["model"]}` on the #{length(plan["cases"])} training cases in `#{Path.join(folder, settings["dataset"])}`, #{settings["batch_size"]} cases per step, up to #{settings["seq_len"]} tokens each, for #{settings["max_steps"]} steps. It has no validation or evaluation section, so the run reads the training cases and nothing else.

    #{renderer(renderer)}

    #{loaded(plan["settings"])} The training cases read back as prime-rl's trainer reads them: #{dataset["rows"]} rows, with the columns #{Enum.join(dataset["columns"], " and ")}.\
    """
  end

  defp renderer(%{"how" => "registered", "name" => name}),
    do:
      "prime-rl formats the chats with the `#{name}` renderer, which its renderers package registers for this model."

  defp renderer(%{"how" => "named", "name" => name, "evidence" => evidence}),
    do:
      "prime-rl formats the chats with the `#{name}` renderer, named in the settings because its renderers package does not register this model: it is #{evidence}."

  defp renderer(%{"how" => "none"}),
    do: "No renderer matches this model's chat template, so the settings name none."

  defp loaded(%{"valid" => true}),
    do: "prime-rl's own loader, which its `sft` command runs first, accepts the settings."

  defp loaded(%{"valid" => false, "message" => message}),
    do:
      "prime-rl's own loader refuses the settings, so training cannot start on them as they are: " <>
        (message |> String.split("\n", trim: true) |> List.last() |> String.trim())

  defp weights(%{"models" => models}) do
    Enum.map_join(~w(candidate reference), "\n- ", fn role ->
      case models[role] do
        %{"not_measured" => reason, "model" => model} ->
          "#{model}: not measured, #{reason}."

        %{"model" => model, "weights" => weights} ->
          "#{model}: weights #{weights}, served on this machine by Ollama."
      end
    end)
  end

  defp times(1), do: "once"
  defp times(count), do: "#{count} times"
end
