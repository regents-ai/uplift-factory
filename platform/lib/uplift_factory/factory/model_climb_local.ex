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
end
