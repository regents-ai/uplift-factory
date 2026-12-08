defmodule Mix.Tasks.UpliftFactory.GoalModel do
  @shortdoc "Plans or prepares an autonomous multi-stage goal-driven model uplift campaign"

  @moduledoc """
  Plans or prepares an autonomous goal-driven model campaign (`UpliftFactory.Factory.GoalCampaign`).

      mix uplift_factory.goal_model plan \\
        --goal "Build a model better than Prose on SlopBench, Pangram, and GPTZero" \\
        --hardware G4 --max-hours 24 --max-usd 35 --out /tmp/blueprint.json

      mix uplift_factory.goal_model prepare \\
        --goal "Build a model better than Prose" \\
        --input /path/to/raw_corpus.jsonl --held-out /path/to/eval.jsonl \\
        --hardware G4 --work-dir /tmp/prose-campaign
  """

  use Mix.Task

  alias UpliftFactory.Factory.GoalCampaign

  @switches [
    goal: :string,
    domain: :string,
    reference_model: :string,
    objective: :string,
    hardware: :string,
    max_hours: :float,
    max_usd: :float,
    base_model: :string,
    publish_hf_repo: :string,
    out: :string,
    input: :string,
    held_out: :string,
    work_dir: :string
  ]

  @impl Mix.Task
  def run(argv) do
    {opts, positional, invalid} = OptionParser.parse(argv, strict: @switches)

    if invalid != [] do
      Mix.raise("Invalid options: #{inspect(invalid)}")
    end

    case positional do
      ["plan"] ->
        case GoalCampaign.plan(opts) do
          {:ok, blueprint} ->
            Mix.shell().info(Jason.encode!(blueprint, pretty: true))

          {:error, reason} ->
            Mix.raise(reason)
        end

      ["prepare"] ->
        case GoalCampaign.prepare(opts) do
          {:ok, state} ->
            Mix.shell().info(Jason.encode!(state, pretty: true))

          {:error, reason} ->
            Mix.raise(reason)
        end

      other ->
        Mix.raise("Expected subcommand `plan` or `prepare`, got: #{inspect(other)}")
    end
  end
end
