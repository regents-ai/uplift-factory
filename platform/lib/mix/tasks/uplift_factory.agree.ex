defmodule Mix.Tasks.UpliftFactory.Agree do
  @shortdoc "Records what success means for a job, then runs a Skill or model job on"

  @moduledoc """
  Records what success means for the job `<job>`, which waits for it once its
  intake check has run. A Skill job then runs to its report through the
  factory's job queue on this machine, measured on the small open model Ollama
  serves here. Every agreement has a short statement, the pass bar (a share from 0 to
  1), how many times each task or case is asked in every measurement
  (`--repeats`, 3 when not given) and who agreed.

  For a Skill job, it also names the folder of cases (`--cases`) and the
  shares of them held back for the selection (`--selection`) and for the final
  test (`--final`); the pass bar is the share of the attempts at the final
  cases the selected Skill must solve. `--improver` names the model that
  revises the Skill, the plain rewrite's and SkillOpt's optimiser, among those
  the factory knows (`:factory_improvers`, `UpliftFactory.Factory.Improver`):
  `local`, the model Ollama serves here, when not given; `opus-5-5-xhigh` is
  Claude Opus 5.5 at extra-high effort, whose key is read from
  `ANTHROPIC_API_KEY`. The agreement is refused when the factory has no price
  for its model, when it sets a setting its protocol does not have, or when
  its key's variable is not set in this command's environment; a priced improver's revisions are
  queued only within the project's spend cap. The cases are split once, seeded by the
  job's id, into working, selection and final cases, the split and its sha256
  recorded with the rule the selection follows, and each set copied into the
  project's workspace. With the split it prints the sizing
  (`UpliftFactory.Factory.Sizing`): the smallest difference the final test
  could count as improved with that many final cases and repeats, with a
  warning when there are too few final cases to count a real improvement of
  a quarter of the attempts; the job still runs. Then the steps run one after
  another:

  1. the scoring check: every case's answer must score as passing and its
     wrong answer and an empty reply as failing, with no model; a case that
     does not holds the job until it is fixed or dropped
     (`mix uplift_factory.revise_cases`);
  2. the baseline: each working case, asked `repeats` times without the Skill
     and as many with it;
  3. the plain rewrite: the improver asked once to rewrite the Skill, with the
     working cases the model failed in view;
  4. the improvement: one round of Microsoft's SkillOpt on the working cases
     alone, the improver proposing its edits;
  5. the selection: the original, the rewrite and SkillOpt's revision on the
     selection cases, and the one the agreed rule selects: the most solved
     attempts, a tie going to the original, then the rewrite; a revision that
     holds a working case's prompt or answer is refused and not measured;
  6. the final test: the selected Skill and the original, once, on the final
     cases, and the job's report.

  It prints each step's results as the step finishes, with whether each
  difference is more than asking again alone produces, then the verdict,
  whether the pass bar was met and where the report is. Once the final test
  has run, changing the Skill or improving it again is a new job, with fresh
  final cases.

  For an eval job, the statement says what a pass is, and the pass bar is the
  share of the model's attempts at the cases that must pass. The job's cases
  must have passed their intake check. The job then waits for a person to
  review its cases (`mix uplift_factory.review`).

  For an environment job, the statement says what the environment must cover;
  `--task-count` how many tasks it holds; `--sound-bar` the reward (0 to 1) a
  task's known-good solution must reach and an empty or wrong attempt must
  not; `--repeats` how many times each task is asked in its baseline.
  `--baseline-mode` is `one-reply` by default or `multi-turn` for an agent
  that sees command results while working in the same container. The job's
  material must have passed its intake check. The job then waits for its tasks
  (`mix uplift_factory.supply_tasks`).

  For a model job, the statement says what the customer wants from the model;
  `--candidate-model` is the small model to train, as Ollama serves it here,
  and `--candidate-weights` the Hugging Face repository (`org/name`) training
  would start from; `--reference-model` the model it would replace;
  `--training-bar` the share (0 to 1) of the held-out attempts the trained
  model must solve beyond what it did before, by more than chance;
  `--replacement-bar` the share of them it must solve to replace the
  reference; `--held-out` the share of the cases held back from training to
  measure it. The job's cases must have been found fit. The cases are split
  once, and the steps run one after another:

  1. the baseline: the candidate and the reference on the held-out cases, each
     asked `repeats` times (a reference Ollama does not serve here is recorded
     as not measured; nothing is pulled);
  2. the training environment: the training cases alone, packaged as a
     Verifiers environment;
  3. the training plan: prime-rl's settings and the training data, checked
     with prime-rl's own loader but not run, and the job's report.

  The job then waits for a person to approve training
  (`mix uplift_factory.approve_training`), which runs it on to its report.

  Only a Skill job's requests to its improver may leave the machine, when the
  improver is elsewhere, and only they and the attempts at a priced model cost
  money.

      mix uplift_factory.agree <job> --cases <folder> --selection 0.25 --final 0.25 --statement "<what success means>" --pass-bar 0.75 [--repeats 3] [--improver <name>] --agreed-by "<who agreed>"
      mix uplift_factory.agree <job> --statement "<what a pass is>" --pass-bar 0.75 [--repeats 3] --agreed-by "<who agreed>"
      mix uplift_factory.agree <job> --statement "<what it must cover>" --task-count 3 --sound-bar 1.0 [--repeats 3] --agreed-by "<who agreed>"
      mix uplift_factory.agree <job> --statement "<what the model must do>" --candidate-model <ollama name> --candidate-weights <org/name> --reference-model <ollama name> --training-bar 0.1 --replacement-bar 0.9 --held-out 0.3 [--repeats 3] --agreed-by "<who agreed>"

  Each case file is `<id>.json`, holding a `prompt`, its known-good `answer`
  and, where one is known, a plausible `wrong` answer; no two cases share a
  prompt. Once recorded, the agreement does not change: a changed agreement is
  a new job.
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.{Command, SkillChain}
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, Measurement, ModelBaseline, Sizing, Step}
  alias UpliftFactory.Factory.Step.Run

  @usage ~s{Usage: mix uplift_factory.agree <job> [--cases <folder> --selection <0 to 1> --final <0 to 1> [--improver <name>]] --statement "<what success means>" (--pass-bar <0 to 1> | --task-count <count> --sound-bar <0 to 1> [--baseline-mode <one-reply or multi-turn>] | --candidate-model <name> --candidate-weights <org/name> --reference-model <name> --training-bar <0 to 1> --replacement-bar <0 to 1> --held-out <0 to 1>) [--repeats <count>] --agreed-by "<who agreed>"}
  @switches [
    cases: :string,
    selection: :float,
    final: :float,
    improver: :string,
    statement: :string,
    pass_bar: :float,
    task_count: :integer,
    sound_bar: :float,
    baseline_mode: :string,
    candidate_model: :string,
    candidate_weights: :string,
    reference_model: :string,
    training_bar: :float,
    replacement_bar: :float,
    held_out: :float,
    repeats: :integer,
    rounds: :integer,
    edit_budget: :integer,
    scorer: :string,
    baseline_model: :string,
    candidate_model: :string,
    horizon: :integer,
    season_length: :integer,
    n_origins: :integer,
    step_size: :integer,
    cutoff_ratio: :float,
    improvement_bar: :float,
    level: :float,
    track: :string,
    backend: :string,
    gpu: :string,
    max_cu: :float,
    rollout_max_tokens: :integer,
    recipe_dir: :string,
    agreed_by: :string
  ]

  # The longest time without news: a model job's measurement is heard from as
  # each attempt finishes, and its other steps' three tries are short.
  @wait :timer.hours(4)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id], []} -> agree(job_id, options)
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp agree(job_id, options) do
    Command.start!()

    actor = %System{}
    job = job_id |> Factory.get_job(load: :project, actor: actor) |> or_stop()
    if job.project.kind not in [:eval, :environment], do: Command.listen()

    job
    |> agree(job.project.kind, Map.new(options), actor)
    |> or_stop()
    |> Ash.load!(:project, actor: actor)
    |> agreed()
    |> print()

    case job.project.kind do
      :skill ->
        SkillChain.follow(job.id, actor)

      :model ->
        follow(job.id, actor)

      :eval ->
        print([line("Next", "A person reviews the cases: mix uplift_factory.review #{job.id}")])

      :environment ->
        print([
          line(
            "Next",
            "Supply Harbor tasks with mix uplift_factory.supply_tasks #{job.id} <tasks folder>, or generate tasks with --generate, --generate-csv, or --generate-colab <image@sha256:digest>."
          )
        ])

      :forecasting ->
        follow_forecasting(job.id, actor)

      :model_climb ->
        follow_model_climb(job.id, actor)
    end
  end

  defp agree(job, :skill, options, actor) do
    options =
      case Map.pop(options, :scorer, "exact") do
        {"exact", opts} -> Map.put(opts, :scorer, :exact)
        {"brier", opts} -> Map.put(opts, :scorer, :brier)
        {"crps", opts} -> Map.put(opts, :scorer, :crps)
        _other -> Mix.raise("--scorer for skills must be exact, brier or crps")
      end

    Factory.agree_skill(job, Map.put(options, :cases, expand(options[:cases])), actor: actor)
  end

  defp agree(job, :eval, options, actor) do
    options =
      case Map.pop(options, :scorer, "exact") do
        {"exact", opts} -> Map.put(opts, :scorer, :exact)
        {"local-judge", opts} -> Map.put(opts, :scorer, :local_judge)
        {"brier", opts} -> Map.put(opts, :scorer, :brier)
        {"crps", opts} -> Map.put(opts, :scorer, :crps)
        _other -> Mix.raise("--scorer must be exact, local-judge, brier or crps")
      end

    Factory.agree_eval(job, options, actor: actor)
  end

  defp agree(job, :model, options, actor), do: Factory.agree_model(job, options, actor: actor)

  defp agree(job, :forecasting, options, actor),
    do: Factory.agree_forecasting(job, options, actor: actor)

  defp agree(job, :model_climb, options, actor) do
    options =
      options
      |> parse_enum_opt(
        :track,
        %{"weights" => :weights, "architecture" => :architecture, "inference" => :inference},
        :weights
      )
      |> parse_enum_opt(:backend, %{"local" => :local, "colab" => :colab}, :local)
      |> parse_optional_gpu()

    Factory.agree_model_climb(job, options, actor: actor)
  end

  defp agree(job, :environment, options, actor) do
    {count, options} = Map.pop(options, :task_count)

    options =
      case Map.pop(options, :baseline_mode, "one-reply") do
        {"one-reply", options} -> Map.put(options, :baseline_mode, :one_reply)
        {"multi-turn", options} -> Map.put(options, :baseline_mode, :multi_turn)
        _ -> Mix.raise("--baseline-mode must be one-reply or multi-turn")
      end

    Factory.agree_environment(job, Map.put(options, :tasks, count), actor: actor)
  end

  # Prints each step of a model job's results as it moves on, until it stops.
  defp follow(job_id, actor) do
    state = Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)
    print(["" | moved(state, job)])
    if state in [:training_package, :training_plan], do: follow(job_id, actor)
  end

  defp agreed(%Job{project: project} = job) do
    %{agreed_by: agreed_by, agreed_at: agreed_at} =
      job.success || job.coverage || job.model_success || job.forecast_terms ||
        job.model_climb_terms

    [line("Project", "#{project.name} (#{project.kind})"), line("Job", job.id)] ++
      terms(job) ++
      [line("Agreed", "#{agreed_by}, #{Calendar.strftime(agreed_at, "%Y-%m-%d %H:%M UTC")}")]
  end

  defp terms(%Job{project: %{kind: :skill}, success: success, skill_terms: terms}) do
    [
      line("Success", success.statement),
      line(
        "Split",
        "#{length(terms.working)} working, #{length(terms.selection)} selection, #{length(terms.final)} final cases"
      ),
      line("Split sha256", terms.split_sha256),
      line("Selection", Enum.join(terms.selection, ", ")),
      line("Final", Enum.join(terms.final, ", ")),
      line(
        "Rule",
        "the most solved attempts at the selection cases; a tie goes to the original, then the rewrite, then SkillOpt; a revision holding a working case's prompt or answer is refused"
      ),
      line(
        "Pass bar",
        "#{percent(success.pass_bar)} of the attempts at the final cases solved by the selected Skill"
      ),
      line("Repeats", "each case asked #{success.repeats} times in every measurement"),
      line("Sizing", Sizing.words(terms, length(terms.final), success.repeats)),
      line("Improver", improver(terms.improver))
    ] ++ small(terms, success.repeats)
  end

  defp terms(%Job{project: %{kind: :eval}, success: success}) do
    scorer =
      case success.scorer do
        :local_judge -> "local model judge (same local Ollama model, temperature 0)"
        :brier -> "strictly proper Brier score (p - y)^2"
        :crps -> "strictly proper quantile CRPS"
        _exact -> "exact match (no judge model)"
      end

    [
      line("A pass", success.statement),
      line("Pass bar", "#{percent(success.pass_bar)} of the attempts at the cases passed"),
      line("Repeats", "each case asked #{success.repeats} times"),
      line("Scorer", scorer)
    ]
  end

  defp terms(%Job{project: %{kind: :environment}, coverage: coverage}) do
    [
      line("Coverage", coverage.statement),
      line("Tasks", Integer.to_string(coverage.tasks)),
      line(
        "Sound bar",
        "a known-good solution scores at least #{coverage.sound_bar}, an empty or wrong attempt less"
      ),
      line("Repeats", "each task asked #{coverage.repeats} times in its baseline"),
      line(
        "Baseline",
        if(coverage.baseline_mode == :multi_turn, do: "multi-turn", else: "one reply")
      )
    ]
  end

  defp terms(%Job{project: %{kind: :model}, model_success: success}) do
    [
      line("Success", success.statement),
      line(
        "Candidate",
        "#{success.candidate_model}, from the weights #{success.candidate_weights}"
      ),
      line("Reference", success.reference_model),
      line(
        "Training bar",
        "#{percent(success.training_bar)} more of the held-out attempts solved after training, by more than chance"
      ),
      line("Replace bar", "#{percent(success.replacement_bar)} of the held-out attempts solved"),
      line(
        "Split",
        "#{length(success.training_cases)} training cases, #{length(success.held_out_cases)} held out"
      ),
      line("Held out", Enum.join(success.held_out_cases, ", ")),
      line("Repeats", "each case asked #{success.repeats} times in every measurement")
    ]
  end

  defp terms(%Job{project: %{kind: :forecasting}, forecast_terms: terms}) do
    [
      line("Success", terms.statement),
      line("Baseline", terms.baseline_model),
      line("Candidate", terms.candidate_model),
      line(
        "Walk-forward",
        "horizon #{terms.horizon}, season #{terms.season_length}, #{terms.n_origins} origins (step #{terms.step_size}, cutoff #{terms.cutoff_ratio})"
      ),
      line(
        "Bar",
        "at least #{percent(terms.improvement_bar)} relative CRPS reduction (DM-HLN p < #{terms.level})"
      )
    ]
  end

  defp terms(%Job{project: %{kind: :model_climb}, model_climb_terms: terms}) do
    [
      line("Success", terms.statement),
      line("Track", Atom.to_string(terms.track)),
      line(
        "Backend",
        if(terms.gpu,
          do: "#{terms.backend} (GPU #{terms.gpu}, hard brake #{terms.max_cu} CU)",
          else: "#{terms.backend} (offline)"
        )
      ),
      line("Bar", ">= #{terms.improvement_bar} (p < #{terms.level})")
    ]
  end

  defp follow_forecasting(job_id, actor) do
    state = Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)

    case state do
      :reported ->
        step = step(job, :forecast_eval)
        sc = step.summary["scoring"]

        print([
          "",
          ran("Forecast eval", step),
          line(
            "CRPS",
            "#{sc["baseline_score"]} -> #{sc["candidate_score"]} (delta #{sc["delta"]})"
          ),
          line("Significance", "DM-HLN = #{sc["dm_stat"]}, #{Measurement.p(sc)}"),
          line("Verdict", step.summary["verdict"]),
          line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path)
        ])

      _other ->
        print(["" | Command.stopped(job)])
    end
  end

  defp follow_model_climb(job_id, actor) do
    state = Command.wait!(job_id, @wait)
    job = Factory.get_job!(job_id, load: [:project, steps: :artifacts], actor: actor)

    case state do
      :reported ->
        final =
          Enum.find(job.steps, &(&1.kind in [:model_climb_local, :model_climb_gpu]))

        ev = final.summary["evaluation"]
        proof = final.summary["proof"]

        print([
          "",
          ran("Model climb", final),
          line(
            "Score",
            "#{ev["baseline_score"]} -> #{ev["candidate_score"]} (delta #{ev["delta"]}, p=#{ev["p_value"]})"
          ),
          line("Verdict", "#{ev["verdict"]} (gate #{ev["results"]["release_gate"]})"),
          line("Proof", proof["report_digest"]),
          line("Report", Enum.find(final.artifacts, &(&1.kind == :report)).path)
        ])

      _other ->
        print(["" | Command.stopped(job)])
    end
  end

  defp parse_enum_opt(options, key, mapping, default) do
    case Map.get(options, key) do
      nil ->
        Map.put(options, key, default)

      val when is_binary(val) ->
        case Map.fetch(mapping, val) do
          {:ok, atom} -> Map.put(options, key, atom)
          :error -> Mix.raise("--#{key} must be one of: #{Enum.join(Map.keys(mapping), ", ")}")
        end

      _other ->
        options
    end
  end

  defp parse_optional_gpu(options) do
    case Map.get(options, :gpu) do
      nil ->
        options

      raw when is_binary(raw) ->
        mapping = %{
          "auto" => :auto,
          "L4" => :L4,
          "G4" => :G4,
          "A100" => :A100,
          "H100" => :H100
        }

        case Map.fetch(mapping, raw) do
          {:ok, atom} -> Map.put(options, :gpu, atom)
          :error -> Mix.raise("--gpu must be one of: auto, L4, G4, A100, H100")
        end

      _other ->
        options
    end
  end

  defp improver(improver),
    do:
      "#{improver.name}: #{improver.model}#{effort(improver.effort)} at #{improver.address}, #{key(improver.key_env)}"

  defp effort(nil), do: ""
  defp effort(effort), do: " at #{effort} effort"

  defp key(nil), do: "no key"
  defp key(key_env), do: "key from #{key_env}"

  # A final test too small to tell a modest improvement from chance runs all
  # the same, with a warning.
  defp small(terms, repeats) do
    if Sizing.small?(terms, length(terms.final), repeats) do
      [
        line(
          "Warning",
          "Few final cases: " <> missed(terms) <> Sizing.clearer(repeats, terms.level)
        )
      ]
    else
      []
    end
  end

  defp missed(%{sure_difference: nil}),
    do: "a real improvement may read as inconclusive however large it is. "

  defp missed(%{sure_difference: sure}),
    do: "a real improvement of fewer than #{sure} solved attempts may read as inconclusive. "

  # The job has just moved to `state`: the step before it has run.
  defp moved(:training_package, job) do
    %{summary: summary} = step = step(job, :model_baseline)

    [
      ran("Baseline", step),
      line("Candidate", ModelBaseline.measured(summary, "candidate") <> " at the held-out cases"),
      line("Reference", ModelBaseline.measured(summary, "reference"))
    ] ++
      Enum.map(
        summary["comparisons"],
        &line("Difference", Measurement.difference(&1) <> ", candidate against reference")
      )
  end

  defp moved(:training_plan, job) do
    %{summary: summary} = step = step(job, :training_package)

    [
      ran("Training env", step),
      line(
        "Package",
        "#{summary["package"]} #{summary["version"]}, #{summary["cases"]} training cases"
      ),
      line("Wheel", Path.join(Run.folder(step), summary["wheel"]))
    ]
  end

  defp moved(:awaiting_training_approval, job) do
    %{summary: summary} = step = step(job, :training_plan)
    folder = Run.folder(step)

    [
      ran("Training plan", step),
      line("Settings", Path.join(folder, summary["plan"]["settings"])),
      line(
        "Data",
        "#{Path.join(folder, summary["plan"]["dataset"])}, #{summary["dataset"]["rows"]} rows"
      ),
      line("Loader", loader(summary["settings"])),
      line("Steps", "#{summary["plan"]["max_steps"]} planned; nothing has trained"),
      line("Report", Enum.find(step.artifacts, &(&1.kind == :report)).path),
      line("Job", "#{job.id}, awaiting training approval"),
      line(
        "Next",
        ~s(A person approves training: mix uplift_factory.approve_training #{job.id} --learning-rate <above 0> --approved-by "<who approved>")
      )
    ]
  end

  defp moved(_stopped, job), do: Command.stopped(job)

  defp loader(%{"valid" => true}), do: "prime-rl's own loader accepts the settings"

  defp loader(%{"valid" => false}),
    do: "prime-rl's own loader refuses the settings; see the report"

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp ran(label, %Step{} = step),
    do: line(label, "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))

  defp expand(nil), do: nil
  defp expand(folder), do: Path.expand(folder)

  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))

  defp percent(share), do: Measurement.percent(share)
end
