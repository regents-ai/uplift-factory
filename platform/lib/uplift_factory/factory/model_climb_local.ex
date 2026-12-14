defmodule UpliftFactory.Factory.ModelClimbLocal do
  @moduledoc """
  A Model-Climb job's deterministic offline execution & proof step
  (`runners/model_climb/local_climb.py`): evaluates paired baseline vs candidate
  trials, computes stratified within-domain paired bootstrap 95% CIs and
  sign-flip permutation p-values, records dead-end hypotheses (`dead_ends.json`),
  signs a canonical RFC 8785 `techtree.model-climb.proof.v1alpha1` document +
  `techtree.experiments.v1` catalog entry, and writes `report.md`.
  """

  @behaviour UpliftFactory.Factory.Step.Kind

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{FinalTest, Workspace}
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "model-climb-local",
    version: "0.1.0",
    command: "python",
    environment: "model_climb",
    runner: Uv,
    time_limit: :timer.minutes(15),
    network: :none
  }

  @measured "model_climb.json"
  @report "report.md"

  @impl true
  def tool, do: @tool

  @impl true
  def inputs(%{model_climb_terms: terms} = job) do
    %{project: project} = Ash.load!(job, :project, actor: %System{})

    %{
      "study" => Workspace.intake(job.id, "model_climb"),
      "title" => project.title,
      "statement" => terms.statement,
      "track" => Atom.to_string(terms.track),
      "improvement_bar" => terms.improvement_bar,
      "level" => terms.level
    }
  end

  @impl true
  def args(inputs, workspace, dir) do
    [
      @tool |> Uv.environment() |> Path.join("local_climb.py"),
      "--study",
      Path.join(workspace, inputs["study"]),
      "--title",
      inputs["title"],
      "--statement",
      inputs["statement"],
      "--improvement-bar",
      Float.to_string(inputs["improvement_bar"]),
      "--level",
      Float.to_string(inputs["level"]),
      "--out-dir",
      dir,
      "--report",
      @measured
    ]
  end

  @impl true
  def reads(%{"study" => study}), do: [study]

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @impl true
  def report(dir, job, output) do
    case File.read(Path.join(dir, @measured)) do
      {:ok, json} ->
        data = Jason.decode!(json)
        File.write!(Path.join(dir, @report), markdown(job, data))
        {:ok, data, @report}

      {:error, :enoent} ->
        {:error, Kind.last_line(output, @tool)}
    end
  end

  @impl true
  def finish(job), do: Factory.finish_model_climb!(job, actor: %System{})

  @doc "Renders the customer-safe Model-Climb report shared by local and Colab GPU steps."
  # `workspace` is the project's own folder.
  # sobelow_skip ["Traversal.FileModule"]
  @spec markdown(map(), map()) :: String.t()
  def markdown(%{project: project, model_climb_terms: terms} = job, data) do
    study = data["study"]
    ev = data["evaluation"]
    art = data["artifact"]
    proof = data["proof"]
    unc = ev["uncertainty"]
    po = ev["paired_outcomes"]
    dead_ends = data["dead_ends"] || []
    efficiency_md = efficiency_section(data["efficiency"], data["footprint"])
    placebo_md = placebo_section(data["placebo_audit"])

    description =
      [project.workspace, Workspace.intake(job.id, "model_climb"), "description.md"]
      |> Path.join()
      |> File.read!()
      |> String.trim()

    rows_md =
      ev["breakdown_rows"]
      |> List.wrap()
      |> Enum.map_join("\n", fn row -> "| " <> Enum.join(row, " | ") <> " |" end)

    dead_ends_md =
      case dead_ends do
        [] ->
          "- None recorded for this run."

        entries ->
          Enum.map_join(entries, "\n", fn de ->
            "- `#{de["id"]}` — #{de["hypothesis"]} (#{de["metric_delta"] || "regressed"}): #{de["failure_mode"]}"
          end)
      end

    """
    # #{project.title}

    Model-Climb verification report, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d")}.

    ## Work

    #{description}

    ## Agreement

    What success means, as agreed by #{terms.agreed_by} on #{Calendar.strftime(terms.agreed_at, "%Y-%m-%d")}:

    > #{terms.statement}

    - Track: `#{terms.track}` (`#{study["model_config_id"]}`)
    - Pinned parent: #{parent_line(study)}
    - Metric: `#{study["metric"]}` (`#{study["direction"]}`)
    - Backend: `#{terms.backend}`#{if terms.gpu, do: " (Colab #{terms.gpu})", else: " (offline deterministic)"}
    - Improvement bar: >= #{terms.improvement_bar} (`p < #{terms.level}`)

    ## Results

    - Baseline score: `#{ev["baseline_score"]}`
    - Candidate score (`#{art["name"]}`): `#{ev["candidate_score"]}`
    - Delta (candidate - baseline): `#{ev["delta"]}` (signed gain `#{ev["signed_gain"]}`)
    - Paired #{unc["method"]} #{round(unc["confidence"] * 100)}% CI: `[#{unc["interval_low"]}, #{unc["interval_high"]}]`, `p = #{ev["p_value"]}`
    - Paired outcomes (`#{po["cases"]}` items): `both=#{po["both_correct"]}`, `candidate_only=#{po["candidate_only_correct"]}`, `base_only=#{po["base_only_correct"]}`, `neither=#{po["neither_correct"]}`

    | #{Enum.join(ev["breakdown_columns"] || ["Domain", "Baseline", "Candidate", "Delta"], " | ")} |
    | --- | ---: | ---: | ---: |
    #{rows_md}
    #{efficiency_md}#{placebo_md}
    ## Deliverable & Techtree Proof

    - Artifact: `#{art["name"]}` (`#{art["schema_version"]}` / `#{art["format"]}`, `#{art["size_bytes"]}` bytes, `#{art["modified_tensors"]}` modified tensors, sha256 `#{art["sha256"]}`)
    - Signed proof: `#{proof["path"]}` (`#{proof["schema_version"]}`)
    - Report digest: `#{proof["report_digest"]}`
    - Payload digest: `#{proof["payload_digest"]}`
    - Signer key id: `#{proof["signer_key_id"]}`
    - Catalog entry: `#{proof["catalog_entry_path"]}`

    ## Dead-End Hypothesis Ledger

    #{dead_ends_md}

    ## Verdict

    **#{FinalTest.verdict_words(ev["verdict"])}.** Release gate: `#{ev["results"]["release_gate"]}` (`outcome=#{ev["results"]["outcome"]}`).

    This is a Techtree-run Model-Climb verification; official competition platform scoring is authoritative.
    """
  end

  defp parent_line(%{
         "source_kind" => "huggingface",
         "parent_hf_repo" => repo,
         "parent_hf_revision" => rev
       }) do
    "`huggingface:#{repo}` (`#{rev}`)"
  end

  defp parent_line(study) do
    "`#{study["parent_version_id"]}` (content hash `#{study["parent_content_hash"]}`)"
  end

  defp efficiency_section(nil, nil), do: ""

  defp efficiency_section(eff, footprint) do
    eff_lines =
      case eff do
        %{"has_telemetry" => true, "baseline" => b, "candidate" => c, "deltas" => d} ->
          [
            "- Mean output tokens: baseline `#{b["mean_output_tokens"]}`, candidate `#{c["mean_output_tokens"]}` (`#{d["output_tokens_pct"]}%`)",
            "- Median thinking tokens: baseline `#{b["median_thinking_tokens"]}`, candidate `#{c["median_thinking_tokens"]}`",
            "- Truncations: baseline `#{b["truncations"]}`, candidate `#{c["truncations"]}`",
            "- Raw throughput (tok/s): baseline `#{b["raw_tok_per_s"]}`, candidate `#{c["raw_tok_per_s"]}` (`#{d["raw_tok_per_s_pct"]}%`)",
            "- Wall seconds per solved task: baseline `#{b["wall_seconds_per_solved"]}`, candidate `#{c["wall_seconds_per_solved"]}` (`#{d["wall_seconds_per_solved_pct"]}%`)"
          ]

        _ ->
          []
      end

    fp_lines =
      case footprint do
        %{"accounting" => acc} when map_size(acc) > 0 ->
          [
            "- Storage accounting: total `#{acc["total_storage_bytes"]}` B (backbone `#{acc["backbone_storage_bytes"]}` B + embedding/PLE table `#{acc["embedding_table_bytes"]}` B); GPU VRAM `#{acc["gpu_vram_bytes"]}` B, CPU RAM `#{acc["cpu_ram_bytes"]}` B, active params `#{acc["active_params"]}` / total `#{acc["total_params"]}`"
          ]

        _ ->
          []
      end

    case eff_lines ++ fp_lines do
      [] -> ""
      lines -> "\n\n## Efficiency & Footprint Accounting\n\n" <> Enum.join(lines, "\n")
    end
  end

  defp placebo_section(nil), do: ""

  defp placebo_section(audit) do
    status = if audit["passed"], do: "passed", else: "failed"
    arms = audit["total_arms"] || 0
    placebos = audit["total_placebos"] || 0
    promoted = audit["promoted_placebos"] || 0

    """


    ## Placebo Control Audit

    - Status: `#{status}`
    - Blinded arms: `#{arms}` (`#{placebos}` placebos, `#{promoted}` falsely promoted, FDR `#{format_placebo_fdr(audit["placebo_false_discovery_rate"])}`)#{format_placebo_findings(audit)}
    """
    |> String.trim_trailing()
  end

  defp format_placebo_fdr(nil), do: "n/a"
  defp format_placebo_fdr(val), do: to_string(val)

  defp format_placebo_findings(%{"findings" => list}) when is_list(list) and list != [] do
    "\n- Findings: " <> Enum.map_join(list, "; ", &to_string/1)
  end

  defp format_placebo_findings(%{"errors" => list}) when is_list(list) and list != [] do
    "\n- Findings: " <> Enum.map_join(list, "; ", &to_string/1)
  end

  defp format_placebo_findings(_audit), do: ""
end
