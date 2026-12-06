defmodule Mix.Tasks.UpliftFactory.EvalPrimeRl do
  @shortdoc "Plans or runs a reported eval job with prime-rl v0.12.0 on a Colab NVIDIA GPU"

  @moduledoc """
  Runs a full `prime-rl` v0.12.0 evaluation for a reported eval job `<job>`,
  using the Verifiers environment wheel its build step produced.

  By default (`--plan-only`), writes `plan/eval.toml` and validates it offline
  against the built Verifiers environment with `prime-rl`'s own `EvalConfig`
  loader, costing zero compute units.

  With `--gpu L4|G4|A100|H100`, provisions an ephemeral Google Colab GPU via
  the local `colab` CLI (in the `:factory_gpu` Oban queue), starts vLLM for
  `--model`, runs `prime-rl`'s `eval` entrypoint, records measured Compute
  Units consumed, and stops the VM when done or cancelled.

      mix uplift_factory.eval_prime_rl <job> --model nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16 --plan-only
      mix uplift_factory.eval_prime_rl <job> --model openai/gpt-oss-120b --gpu G4
  """

  use Mix.Task

  import Mix.UpliftFactory.Command, only: [exit_status: 1, line: 2, or_stop: 1]

  alias Mix.UpliftFactory.Command
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step

  @usage "Usage: mix uplift_factory.eval_prime_rl <job> --model <hf-repo> (--plan-only | --gpu auto|L4|G4|A100|H100)"
  @switches [model: :string, gpu: :string, plan_only: :boolean]
  @gpus %{"AUTO" => :auto, "L4" => :L4, "G4" => :G4, "A100" => :A100, "H100" => :H100}
  @wait :timer.hours(3)

  @impl Mix.Task
  def run(args) do
    case OptionParser.parse(args, strict: @switches) do
      {options, [job_id], []} -> run_eval(job_id, Map.new(options))
      _otherwise -> Mix.raise(@usage)
    end
  end

  defp run_eval(job_id, options) do
    model = Map.get(options, :model) || Mix.raise(@usage)
    {backend, gpu} = backend_and_gpu(options)

    Command.start!()
    actor = %System{}
    job = job_id |> Factory.get_job(load: :project, actor: actor) |> or_stop()
    Command.listen()

    job
    |> Factory.run_prime_rl_eval(%{model: model, backend: backend, gpu: gpu}, actor: actor)
    |> or_stop()

    print([
      line("Project", "#{job.project.name} (#{job.project.kind})"),
      line("Job", job.id),
      line("Backend", if(backend == :plan_only, do: "plan-only (offline)", else: "colab #{gpu}")),
      line("Model", model)
    ])

    state = Command.wait!(job.id, @wait)
    job = Factory.get_job!(job.id, load: [:project, steps: :artifacts], actor: actor)
    print(["" | finished(state, job)])
  end

  defp backend_and_gpu(%{plan_only: true, gpu: gpu}) when not is_nil(gpu),
    do: Mix.raise("Choose either --plan-only or --gpu, not both")

  defp backend_and_gpu(%{gpu: gpu}) when is_binary(gpu) do
    case Map.fetch(@gpus, String.upcase(gpu)) do
      {:ok, atom} -> {:colab, atom}
      :error -> Mix.raise("--gpu must be one of auto, L4, G4, A100 or H100")
    end
  end

  defp backend_and_gpu(_options), do: {:plan_only, nil}

  defp finished(:reported, job) do
    step =
      job.steps
      |> Enum.filter(&(&1.kind == :eval_prime_rl))
      |> Enum.max_by(& &1.inserted_at, DateTime)

    case step.summary do
      %{"error" => reason} ->
        [ran(step), line("Error", reason), line("Job", "#{job.id}, reported")]

      %{"backend" => "plan_only"} = summary ->
        [
          ran(step),
          line("Settings", summary["plan"]["settings"]),
          line("Loader", "prime-rl #{summary["prime_rl"]["release"]} EvalConfig accepted"),
          line("Report", report(step)),
          line("Job", "#{job.id}, reported")
        ]

      %{"backend" => "colab"} = summary ->
        cu = summary["colab"]["compute_units_used"]

        [
          ran(step),
          line("GPU", "#{summary["gpu"]["name"]} (#{summary["gpu"]["memory_gib"]} GiB)"),
          line("Colab CU", if(cu, do: "#{cu} compute units", else: "unmeasured")),
          line(
            "Took",
            "#{summary["seconds"]["eval"]} s eval, #{summary["seconds"]["total"]} s total"
          )
        ] ++
          eval_summary_lines(summary["summary"]) ++
          autofa_lines(summary["autofa"]) ++
          [
            line("Report", report(step)),
            line("Job", "#{job.id}, reported")
          ]
    end
  end

  defp finished(_stopped, job), do: Command.stopped(job)

  defp eval_summary_lines(%{"solved" => solved, "attempts" => attempts, "pass_rate" => pass_rate}) do
    pct = if is_number(pass_rate), do: "#{Float.round(pass_rate * 100.0, 1)}%", else: "n/a"
    [line("Eval summary", "#{solved}/#{attempts} passed (#{pct})")]
  end

  defp eval_summary_lines(_other), do: []

  defp autofa_lines(%{"clean" => clean, "flagged_count" => flagged}) do
    status = if clean, do: "clean (0 flagged)", else: "#{flagged} flagged"
    [line("AutoFA", status)]
  end

  defp autofa_lines(_other), do: []

  defp ran(%Step{} = step),
    do:
      line("prime-rl eval", "#{step.tool} #{step.tool_version}" <> exit_status(step.exit_status))

  defp report(step), do: Enum.find(step.artifacts, &(&1.kind == :report)).path
  defp print(lines), do: Mix.shell().info(Enum.join(lines, "\n"))
end
