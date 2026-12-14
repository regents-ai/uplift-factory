defmodule Mix.Tasks.UpliftFactory.V2 do
  @shortdoc "Runs Uplift Factory 2.0 Engines 1-4 (self_play, refinery, harness_uplift, micro_rsi, publish_pack)."
  @moduledoc """
  Operator CLI for Uplift Factory 2.0 Engines 1-4:

      mix uplift_factory.v2 self_play --out /tmp/sp [--domain data_reconciliation] [--generations 2]
      mix uplift_factory.v2 red_team --task-json task.json --out report.json
      mix uplift_factory.v2 publish_pack --pack-dir /tmp/sp/exchange_pack --pack-id my-pack --title "My Pack" --out pack.json
      mix uplift_factory.v2 refine_cloak --jsonl trace.jsonl --out /tmp/ref [--mode lab_license_pack] [--org-term AcmeCorp]
      mix uplift_factory.v2 harness_uplift --out /tmp/hu [--hardware L4] [--distill]
      mix uplift_factory.v2 micro_rsi --jsonl trace.jsonl --deployment-id prod_agent --out /tmp/mrsi [--org-term AcmeCorp]
  """

  use Mix.Task

  alias UpliftFactory.Factory.{FrontierSelfPlay, HarnessUplift, MicroRsi, TraceRefinery}

  @impl Mix.Task
  def run([command | rest]) do
    case dispatch(command, rest) do
      {:ok, payload} ->
        IO.puts(Jason.encode!(payload, pretty: true))

      {:error, reason} ->
        Mix.raise("uplift_factory.v2 #{command} failed: #{reason}")
    end
  end

  def run([]) do
    Mix.raise(
      "Usage: mix uplift_factory.v2 <self_play|red_team|publish_pack|refine_cloak|harness_uplift|micro_rsi> [options]"
    )
  end

  @doc false
  @spec dispatch(String.t(), [String.t()]) :: {:ok, map()} | {:error, String.t()}
  def dispatch("self_play", args) do
    {opts, _, _} =
      OptionParser.parse(args,
        strict: [out: :string, slug: :string, domain: :string, generations: :integer]
      )

    with {:ok, out} <- fetch_required(opts, :out) do
      FrontierSelfPlay.run_demo(
        out: out,
        slug: Keyword.get(opts, :slug, "frontier_zpd_demo"),
        domain: Keyword.get(opts, :domain, "data_reconciliation"),
        generations: Keyword.get(opts, :generations, 2)
      )
    end
  end

  def dispatch("red_team", args) do
    {opts, _, _} = OptionParser.parse(args, strict: [task_json: :string, out: :string])

    with {:ok, task_json} <- fetch_required(opts, :task_json),
         {:ok, out} <- fetch_required(opts, :out) do
      FrontierSelfPlay.red_team_task(task_json, out)
    end
  end

  def dispatch("publish_pack", args) do
    {opts, _, _} =
      OptionParser.parse(args,
        strict: [
          pack_dir: :string,
          pack_id: :string,
          title: :string,
          category: :string,
          category_label: :string,
          proposer_model: :string,
          out: :string
        ]
      )

    with {:ok, pack_dir} <- fetch_required(opts, :pack_dir),
         {:ok, pack_id} <- fetch_required(opts, :pack_id),
         {:ok, title} <- fetch_required(opts, :title),
         {:ok, out} <- fetch_required(opts, :out) do
      FrontierSelfPlay.publish_pack(
        pack_dir: pack_dir,
        pack_id: pack_id,
        title: title,
        category: Keyword.get(opts, :category, "frontier_self_play"),
        category_label: Keyword.get(opts, :category_label, "Frontier Self-Play (Path 2F)"),
        proposer_model: Keyword.get(opts, :proposer_model, "CompositionalMutator"),
        out: out
      )
    end
  end

  def dispatch("refine_cloak", args) do
    {opts, _, _} =
      OptionParser.parse(args,
        strict: [
          jsonl: :string,
          out: :string,
          mode: :string,
          org_term: [:string, :keep],
          blocked_tool: [:string, :keep]
        ]
      )

    with {:ok, jsonl} <- fetch_required(opts, :jsonl),
         {:ok, out} <- fetch_required(opts, :out) do
      TraceRefinery.refine_cloak(
        jsonl: jsonl,
        out: out,
        mode: Keyword.get(opts, :mode, "private_diffusion"),
        org_terms: Keyword.get_values(opts, :org_term),
        blocked_tools: Keyword.get_values(opts, :blocked_tool)
      )
    end
  end

  def dispatch("harness_uplift", args) do
    {opts, _, _} =
      OptionParser.parse(args, strict: [out: :string, hardware: :string, distill: :boolean])

    with {:ok, out} <- fetch_required(opts, :out) do
      HarnessUplift.run_demo(
        out: out,
        hardware: Keyword.get(opts, :hardware, "L4"),
        distill: Keyword.get(opts, :distill, false)
      )
    end
  end

  def dispatch("micro_rsi", args) do
    {opts, _, _} =
      OptionParser.parse(args,
        strict: [
          jsonl: :string,
          out: :string,
          deployment_id: :string,
          domain: :string,
          cycle_index: :integer,
          min_cluster_size: :integer,
          org_term: [:string, :keep],
          blocked_tool: [:string, :keep]
        ]
      )

    with {:ok, out} <- fetch_required(opts, :out) do
      case Keyword.get(opts, :jsonl) do
        nil ->
          MicroRsi.run_demo(
            out: out,
            deployment_id: Keyword.get(opts, :deployment_id, "acme_billing_agent"),
            domain: Keyword.get(opts, :domain, "billing_ops")
          )

        jsonl ->
          MicroRsi.run_cloak(
            jsonl: jsonl,
            out: out,
            deployment_id: Keyword.get(opts, :deployment_id, "cloak_prod_agent"),
            domain: Keyword.get(opts, :domain, "cloak_agent_ops"),
            cycle_index: Keyword.get(opts, :cycle_index, 1),
            min_cluster_size: Keyword.get(opts, :min_cluster_size, 1),
            org_terms: Keyword.get_values(opts, :org_term),
            blocked_tools: Keyword.get_values(opts, :blocked_tool)
          )
      end
    end
  end

  def dispatch(other, _args), do: {:error, "unknown v2 command: #{other}"}

  defp fetch_required(opts, key) do
    case Keyword.get(opts, key) do
      value when is_binary(value) and value != "" -> {:ok, value}
      _ -> {:error, "missing required --#{key |> to_string() |> String.replace("_", "-")} option"}
    end
  end
end
