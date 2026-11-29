defmodule UpliftFactory.Factory.Qualify do
  @moduledoc """
  A model job's qualification: whether its cases are fit to train and measure
  a small model on (`runners/eval_build/qualify.py`). It asks no model, costs
  nothing and needs no network.

  It records plain facts anyone can check against the cases: how many there
  are, how an attempt is graded (exact match, no judge), the prompts' and
  answers' lengths in characters and words, the number of distinct answers and
  the largest share one answer has. Then a yes or no with its reasons, against
  the thresholds here (`thresholds/0`), the only place they are written: the
  intake check found the cases usable; there are enough to train on and still
  hold some back; no prompt is too long; every answer is short and on one line.

  Cases that are not fit are a finished step, not a failed one: the summary
  keeps `fit: false` and the reasons, and the job's success cannot be agreed
  (`UpliftFactory.Factory.Job.Qualified`). Once it has run, the job waits for a
  person to agree what success means.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.Step.{Kind, Run}
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "uplift-factory-eval-build",
    version: "0.1.0",
    command: "python",
    environment: "eval_build",
    runner: Uv,
    time_limit: :timer.minutes(5),
    network: :none
  }

  @thresholds %{
    # Fewer, and one case is a large part of what training learns from.
    "min_training_cases" => 20,
    # Fewer, and one case is a large part of the held-out score.
    "min_held_out_cases" => 10,
    # Room for the prompt and a reply within the 4096 tokens every measurement
    # allows.
    "max_prompt_characters" => 8000,
    # Room for labels, structured JSON, or short code snippets without unbounded essays.
    "max_answer_characters" => 2000
  }

  @report "qualify.json"

  @impl true
  def tool, do: @tool

  @doc "The thresholds a model job's cases are qualified against."
  @spec thresholds() :: %{String.t() => pos_integer()}
  def thresholds, do: @thresholds

  # The material the job took in and its intake check's report, relative to the
  # workspace, and the thresholds.
  @impl true
  def inputs(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    intake = Enum.find(steps, &(&1.kind == :model_intake))

    Map.merge(@thresholds, %{
      "material" => Workspace.intake(job.id, "eval"),
      "intake" => Path.join(Run.folder(intake), "intake.json")
    })
  end

  @impl true
  def args(inputs, workspace, _dir) do
    [
      @tool |> Uv.environment() |> Path.join("qualify.py"),
      "--material",
      Path.join(workspace, inputs["material"]),
      "--intake",
      Path.join(workspace, inputs["intake"])
    ] ++
      Enum.flat_map(@thresholds, fn {name, _value} ->
        ["--" <> String.replace(name, "_", "-"), Integer.to_string(inputs[name])]
      end) ++ ["--report", @report]
  end

  @doc ~S|Lengths the qualification found, in a few words: "207 to 238 characters (median 221), 30 to 36 words".|
  @spec lengths(map()) :: String.t()
  def lengths(%{"characters" => characters, "words" => words}),
    do:
      "#{range(characters, "character")} (median #{number(characters["median"])}), #{range(words, "word")}"

  defp range(%{"shortest" => same, "longest" => same}, unit),
    do: "#{same} #{unit}#{plural(same)} each"

  defp range(%{"shortest" => shortest, "longest" => longest}, unit),
    do: "#{shortest} to #{longest} #{unit}s"

  defp plural(1), do: ""
  defp plural(_count), do: "s"

  # A median of an even number of lengths can fall between two.
  defp number(value) when value == trunc(value), do: Integer.to_string(trunc(value))
  defp number(value), do: to_string(value)

  @impl true
  def reads(inputs), do: [inputs["material"], inputs["intake"]]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, _job, output) do
    case File.read(Path.join(dir, @report)) do
      {:ok, json} -> {:ok, Jason.decode!(json), @report}
      {:error, :enoent} -> {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_qualify!(job, actor: %System{})
end
