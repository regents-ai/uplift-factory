defmodule UpliftFactory.Factory.Package do
  @moduledoc """
  A reported job's package for its customer: what was tested, the
  result, and what they need to repeat it on their own computer.
  One folder and one `.tar.gz` of it, written under the job's own folder of
  the workspace, `jobs/<job>/package/<name>/` and
  `jobs/<job>/package/<name>.tar.gz`, named by the project and the start of the
  job's id (`name/1`). Every entry of the archive is under one folder of that
  name, so it unpacks into that folder alone. The Skills layout inside it is
  fixed by the manifest's schema. The other lines use `uplift-package/2`
  (`UpliftFactory.Factory.CustomerPackage`):

      manifest.json      what the package holds and the result (`uplift-package/1`)
      ADOPTION.md        which Skill version to use, compatibility, install, tradeoffs and rollback
      report.md          the customer's before-and-after report (`UpliftFactory.Factory.FinalTest`)
      original/          the Skill as the customer gave it
      selected/          the Skill the job selected, the same as original/ when it was kept
      cases/final/       the final cases with their right answers
      rerun/README.md    how to repeat the final test, in plain words, with its one command
      rerun/...          what that command needs: the pinned measuring tool's files and lock
                         (`runners/measure`), with its `final_test.py`

  `manifest.json` is UTF-8 JSON, its keys in the order the contract gives
  them: the schema, the line, the project's title (nothing else of the
  project or its customer), the job, when its final test finished, the agreed
  success, the verdict, the summary of the final test, each candidate at the
  selection, each final case, the setup (the model, the tools, the limits
  every attempt ran within and the split's sizes and digest), and every other
  file with its sha256 and size, by path.

  It holds only the customer's own material and public tools: no working or
  selection case, nothing of another customer, nothing of what the work cost
  this service, no path, host or secret of this machine, and nothing of this
  service's own name or code. A package whose
  files name the workspaces, the runners or this user's home folder is
  refused, as is one whose files name this service (`uplift-factory`,
  `uplift_factory`, `UpliftFactory` or `Uplift Factory`, in any case), and one
  whose files come to more than its line's limit. The archive is the same, byte for byte,
  each time it is built from the same job: its entries in order, each dated at
  the final test's finish, owned by no one, with the same permissions.
  """

  require Ash.Query

  alias UpliftFactory.Actors.System

  alias UpliftFactory.Factory.{
    Attempt,
    CustomerPackage,
    FinalTest,
    Job,
    Measurement,
    SkillTerms,
    Workspace
  }

  alias UpliftFactory.Runner.Uv

  @schema "uplift-package/1"
  @most_bytes 5_000_000
  @model_bytes 128 * 1024 * 1024
  @model_climb_bytes 256 * 1024 * 1024
  # The measuring tool's files the rerun needs, from `runners/measure`.
  @rerun ~w(.python-version pyproject.toml uv.lock measure.py proper_scoring.py everystate_conform.py one_reply.py skill_tasks.py final_test.py)
  # Each tool a Skills job runs, as the customer knows it: its name and maker.
  @tools %{
    "skillevaluator" => {"SkillEvaluator", "NVIDIA"},
    "verifiers" => {"Verifiers", "Prime Intellect"},
    "uplift-factory-skill-improvement" => {"Plain rewrite", "Techtree"},
    "personal-colab-skills" => {"Personal Colab Skills revision", "Techtree"},
    "skillopt" => {"SkillOpt", "Microsoft"}
  }

  @doc "The folder, relative to the workspace, the job `job_id`'s package is written in."
  @spec folder(String.t()) :: Path.t()
  def folder(job_id), do: Path.join(["jobs", job_id, "package"])

  @doc "The package's name: its project's name and the first eight characters of the job's id."
  @spec name(Job.t()) :: String.t()
  def name(job), do: "#{job.project.name}-#{String.slice(job.id, 0, 8)}"

  @doc """
  The package of the job `job`, loaded with its project and its steps'
  artifacts: each file's path in the package and its contents, in order of
  path, or why it cannot be a package.
  """
  # Every path read is the job's own, in its workspace, or the pinned runners'.
  # sobelow_skip ["Traversal.FileModule"]
  @spec files(Job.t()) :: {:ok, [{Path.t(), binary()}]} | {:error, String.t()}
  def files(%Job{state: :reported, project: %{kind: :skill}} = job) do
    if final_step(job).kind == :baseline do
      with {:ok, files} <- CustomerPackage.files(job, @most_bytes),
           do: checked(files, @most_bytes)
    else
      contents = Enum.sort(order_receipt(job) ++ contents(job))
      checked([{"manifest.json", manifest(job, contents)} | contents], @most_bytes)
    end
  end

  def files(%Job{state: :reported} = job) do
    limit = limit(job)

    with {:ok, files} <- CustomerPackage.files(job, limit), do: checked(files, limit)
  end

  def files(%Job{id: id, state: state}),
    do: {:error, "Job #{id} is #{state}: only a reported job has a package"}

  @doc false
  def order_receipt(%{
        id: id,
        external_order_id: order,
        runbook: %{manual_started_at: %DateTime{}}
      })
      when is_binary(order),
      do: [{"rerun/order.json", Jason.encode!(%{order_id: order, job_id: id})}]

  def order_receipt(_job), do: []

  @doc "The step that wrote the report and keeps the package's record."
  def final_step(%Job{project: %{kind: :skill}} = job),
    do: step(job, :final_test) || step(job, :baseline)

  def final_step(%Job{project: %{kind: :eval}} = job), do: step(job, :eval_baseline)
  def final_step(%Job{project: %{kind: :model}} = job), do: step(job, :model_final_test)
  def final_step(%Job{project: %{kind: :forecasting}} = job), do: step(job, :forecast_eval)

  def final_step(%Job{project: %{kind: :model_climb}, steps: steps}) do
    steps
    |> Enum.filter(&(&1.kind in [:model_climb_local, :model_climb_gpu]))
    |> Enum.max_by(& &1.finished_at, DateTime, fn -> nil end)
  end

  def final_step(%Job{project: %{kind: :environment}, steps: steps}) do
    steps
    |> Enum.filter(fn step ->
      step.kind in [:environment_baseline, :soundness] and
        Enum.any?(step.artifacts, &String.ends_with?(&1.path, "/report.md"))
    end)
    |> Enum.max_by(& &1.finished_at, DateTime, fn -> nil end)
  end

  defp limit(%Job{project: %{kind: :model}}), do: @model_bytes
  defp limit(%Job{project: %{kind: :model_climb}}), do: @model_climb_bytes
  defp limit(_job), do: @most_bytes

  defp checked(files, limit) do
    files = Enum.sort(files)
    size = files |> Enum.map(&byte_size(elem(&1, 1))) |> Enum.sum()

    cond do
      named = Enum.find(files, &names_this_machine?/1) ->
        {:error, "#{elem(named, 0)} in the package names a folder of this machine"}

      named = Enum.find(files, &names_this_service?/1) ->
        {:error, "#{elem(named, 0)} in the package names this service"}

      named = Enum.find(files, &exposes_internal_cost?/1) ->
        {:error, "#{elem(named, 0)} in the package exposes internal cost or CU telemetry"}

      size > limit ->
        {:error,
         "The package's files come to #{megabytes(size)} MB, over the #{limit_label(limit)} a package may hold"}

      true ->
        {:ok, files}
    end
  end

  @doc """
  Writes `files` as the folder `dir` and as the archive `archive`, whose
  entries all sit under one folder with `dir`'s own name, each dated `mtime`,
  in seconds since 1970.
  """
  # Both paths are the job's own, in its workspace.
  # sobelow_skip ["Traversal.FileModule"]
  @spec write!([{Path.t(), binary()}], Path.t(), Path.t(), integer()) :: :ok
  def write!(files, dir, archive, mtime) do
    for {path, data} <- files do
      file = Path.join(dir, path)
      File.mkdir_p!(Path.dirname(file))
      File.write!(file, data)
    end

    top = Path.basename(dir)

    entries =
      Enum.map(files, fn {path, data} -> {String.to_charlist(Path.join(top, path)), data} end)

    :ok = :erl_tar.create(String.to_charlist(archive), entries, [:compressed, mtime: mtime])
  end

  # Everything but the manifest.
  # sobelow_skip ["Traversal.FileModule"]
  defp contents(job) do
    workspace = job.project.workspace
    final = step(job, :final_test)
    report = Enum.find(final.artifacts, &(&1.kind == :report))
    runners = Uv.environment(Measurement.tool())

    qualification = step(job, :baseline).summary["qualification"]

    receipt =
      if qualification,
        do: [{"rerun/qualification.json", Jason.encode!(qualification, pretty: true) <> "\n"}],
        else: []

    receipt ++
      copied("original", Path.join(workspace, Workspace.intake(job.id, "skill"))) ++
      copied("selected", Path.join(workspace, step(job, :selection).summary["skill"])) ++
      copied("cases/final", Path.join(workspace, SkillTerms.folder(job.id, :final))) ++
      [
        {"ADOPTION.md", adoption_markdown(final.summary)},
        {"report.md", File.read!(Path.join(workspace, report.path))},
        {"rerun/README.md", readme(job, final.summary)}
      ] ++ Enum.map(@rerun, &{"rerun/" <> &1, File.read!(Path.join(runners, &1))})
  end

  @doc "Customer adoption card Markdown matching the Techtree project page rows."
  @spec adoption_markdown(map() | nil) :: String.t()
  def adoption_markdown(nil) do
    adoption_lines([
      {"Version", "Keep your original Skill."},
      {"Install", "Nothing to install."},
      {"Changes", "None."},
      {"Tradeoffs", "None. Nothing changes."},
      {"Rollback", "Nothing to undo."},
      {"Check", "Run the command in rerun/README.md to repeat the test."}
    ])
  end

  def adoption_markdown(
        %{
          "verdict" => "improved",
          "selected" => selected,
          "model" => model,
          "regressions" => regressions
        } = final
      )
      when selected != "original" do
    p_val = p_value(final, selected)

    worse =
      case length(regressions) do
        0 -> "No test case got worse."
        1 -> "1 test case got worse. See Cases."
        cases -> "#{cases} test cases got worse. See Cases."
      end

    chance = if is_number(p_val) and p_val < 0.05, do: "", else: " The gain could be chance."

    adoption_lines([
      {"Version", "Use the revised Skill. It is in selected/ in the download."},
      {"Compatibility", "Tested with #{model}. Test again before using another model."},
      {"Install", "Replace your SKILL.md with the copy in selected/."},
      {"Changes", "Compare original/ and selected/ in the download to see each edit."},
      {"Tradeoffs", worse <> chance},
      {"Rollback", "Put back the copy in original/."},
      {"Check", "Run the command in rerun/README.md to repeat the test."}
    ])
  end

  def adoption_markdown(%{"model" => model}) do
    adoption_lines([
      {"Version", "Keep your original Skill."},
      {"Compatibility", "Tested with #{model}. Test again before using another model."},
      {"Install", "Nothing to install."},
      {"Changes", "None."},
      {"Tradeoffs", "None. Nothing changes."},
      {"Rollback", "Nothing to undo."},
      {"Check", "Run the command in rerun/README.md to repeat the test."}
    ])
  end

  defp adoption_lines(rows) do
    body = Enum.map_join(rows, "\n", fn {term, text} -> "- **#{term}:** #{text}" end)
    "# Adoption Card\n\n#{body}\n"
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp copied(prefix, dir),
    do: Enum.map(Workspace.files(dir), &{Path.join(prefix, &1), File.read!(Path.join(dir, &1))})

  defp names_this_machine?({_path, data}) do
    runners = :uplift_factory |> Application.fetch_env!(:factory_runners) |> Path.expand()
    String.contains?(data, [Workspace.root(), runners, Elixir.System.user_home!()])
  end

  # Byte by byte, so a file that is not text is read as it is.
  defp names_this_service?({_path, data}), do: Regex.match?(~r/uplift[-_ ]?factory/i, data)

  @doc "Returns true when `value` contains any factory-internal cost or CU key."
  @spec has_internal_cost_key?(term()) :: boolean()
  def has_internal_cost_key?(value) when is_map(value) do
    Enum.any?(value, fn {k, v} ->
      internal_cost_key?(k) or has_internal_cost_key?(v)
    end)
  end

  def has_internal_cost_key?(value) when is_list(value),
    do: Enum.any?(value, &has_internal_cost_key?/1)

  def has_internal_cost_key?(_value), do: false

  defp internal_cost_key?(key) do
    name = to_string(key)

    name == "colab" or
      Regex.match?(
        ~r/(?:_cents\z|\Amax_cents_per_hour\z|\Acompute_units|_cu\z|\Ausage_rate_per_hr\z|\Amax_cu\z|\Abudget_tripped\z|\Acost\z|_cost\z|\Acost_(?!per_1k_usd)|cogs)/i,
        name
      )
  end

  @metadata_json ~w(
    manifest.json
    rerun/test.json
    rerun/qualification.json
    proof.model-climb.v1alpha1.json
    experiment.catalog-entry.json
    dead_ends.json
    deliverable/manifest.json
  )

  defp exposes_internal_cost?({path, data}) when is_binary(data) do
    cond do
      path in @metadata_json ->
        case Jason.decode(data) do
          {:ok, decoded} -> has_internal_cost_key?(decoded)
          _ -> false
        end

      String.ends_with?(path, ".md") ->
        Regex.match?(
          ~r/\b(?:compute_units_used|cost_cents|reserved_cents|accounted_cents|cap_cents|max_cents_per_hour|usage_rate_per_hr|balance_before_cu|balance_after_cu)\b/i,
          data
        )

      true ->
        false
    end
  end

  defp manifest(%Job{success: success, skill_terms: terms} = job, contents) do
    final_step = step(job, :final_test)
    final = final_step.summary
    selected = final["selected"]
    spent = FinalTest.spent(job)

    object([
      {"schema", @schema},
      {"line", "skills"},
      {"title", job.project.title},
      {"job_id", job.id},
      {"created_at",
       final_step.finished_at |> DateTime.truncate(:second) |> DateTime.to_iso8601()},
      {"success", success.statement},
      {"verdict", final["verdict"]},
      {"summary",
       object([
         {"repeats", success.repeats},
         {"final_cases", length(final["results"])},
         {"original",
          object([
            {"solved", solved(final, "original")},
            {"attempts", attempts(final, "original")}
          ])},
         {"selected",
          object([
            {"candidate", selected},
            {"solved", solved(final, selected)},
            {"attempts", attempts(final, selected)}
          ])},
         {"difference", solved(final, selected) - solved(final, "original")},
         {"p_value", p_value(final, selected)},
         {"pass_bar", final["pass_bar"]},
         {"pass_bar_met", final["pass_bar_met"]},
         {"regressions", length(final["regressions"])},
         {"attempts", spent.attempts},
         {"retries", spent.retries}
       ])},
      {"selection", Enum.map(terms.candidates, &candidate(step(job, :selection).summary, &1))},
      {"cases",
       Enum.map(
         final["results"],
         &object([
           {"id", &1["task"]},
           {"original_solved", &1["original"]},
           {"selected_solved", &1[selected]},
           {"repeats", success.repeats}
         ])
       )},
      {"setup",
       object([
         {"model", final["model"]},
         {"tools", tools(job)},
         {"limits", limits(final_step, terms.level)},
         {"split",
          object([
            {"working", length(terms.working)},
            {"selection", length(terms.selection)},
            {"final", length(terms.final)},
            {"digest", terms.split_sha256}
          ])}
       ])},
      {"files",
       Enum.map(
         contents,
         fn {path, data} ->
           object([{"path", path}, {"sha256", sha256(data)}, {"size_bytes", byte_size(data)}])
         end
       )}
    ])
    |> Jason.encode!(pretty: true)
    |> Kernel.<>("\n")
  end

  defp solved(final, arm), do: final["arms"][arm]["final"]["solved"]
  defp attempts(final, arm), do: final["arms"][arm]["final"]["attempts"]

  # Only the original ran: nothing to compare.
  defp p_value(_final, "original"), do: nil
  defp p_value(final, selected), do: FinalTest.comparison(final, selected)["p_value"]

  # A candidate at the selection: its solved attempts, or 0/0 when it was refused.
  defp candidate(selection, name) do
    measured = selection["arms"][name]["selection"] || %{}

    object([
      {"candidate", name},
      {"solved", measured["solved"] || 0},
      {"attempts", measured["attempts"] || 0},
      {"refused", name in selection["refused"]},
      {"selected", name == selection["selected"]}
    ])
  end

  # Each tool the job's steps ran, by name, once.
  defp tools(job) do
    job.steps
    |> Enum.reject(&(&1.kind == :skill_rerun))
    |> Enum.map(fn %{tool: tool, tool_version: version} ->
      {name, maker} = Map.fetch!(@tools, tool)
      {name, maker, version}
    end)
    |> Enum.uniq()
    |> Enum.sort()
    |> Enum.map(fn {name, maker, version} ->
      object([{"name", name}, {"maker", maker}, {"version", version}])
    end)
  end

  # What every attempt of the final test ran within, as one of them recorded it.
  defp limits(final_step, level) do
    step_id = final_step.id

    %Attempt{config: config} =
      Attempt
      |> Ash.Query.filter(step_id == ^step_id)
      |> Ash.Query.limit(1)
      |> Ash.read_one!(actor: %System{})

    object([
      {"temperature", config["temperature"]},
      {"top_p", config["top_p"]},
      {"max_tokens", config["max_tokens"]},
      {"thinking", if(config["thinking"], do: "on", else: "off")},
      {"max_turns", config["max_turns"]},
      {"time_limit_seconds", config["time_limit_seconds"]},
      {"chance_level", level}
    ])
  end

  # `rerun/README.md`: how to repeat the final test, in plain words.
  defp readme(%Job{success: success} = job, final) do
    cases = length(final["results"])
    name = name(job)
    model = final["model"]

    versions =
      if final["selected"] == "original",
        do: "your original Skill, which the job kept,",
        else:
          "your original Skill and the Skill the job selected (#{FinalTest.label(final["selected"])}),"

    arms = if final["selected"] == "original", do: 1, else: 2

    """
    # Rerun

    This folder repeats the final test on your own computer: #{versions} each on the #{cases} final cases in `cases/final/`, every case asked #{success.repeats} times with each, with the same model and settings as our test. It needs nothing but this package and the two programs below.

    ## Requirements

    - Ollama (https://ollama.com), running on this computer, with the model the test used: `ollama pull #{model}`
    - uv (https://docs.astral.sh/uv/), which fetches the right Python and the pinned measuring tool the first time it runs
    - An internet connection for that first run only. The model runs on your computer, so nothing else leaves it.

    ## Command

    The package unpacks into one folder, `#{name}`, which holds all of it. From the folder you unpacked it in:

        cd #{name}/rerun
        uv run --frozen python final_test.py

    If Ollama is not at http://127.0.0.1:11434, add `--ollama <its address>`.

    ## Output

    It asks the model #{cases * success.repeats * arms} times, one attempt at a time, each within the same time limit as ours, trying an attempt again, up to three tries, when it ends in an error or runs out of time. Then it prints each case's solved attempts beside ours, the totals, how sure the difference is, and the verdict by the agreed rule, and writes them, with every reply, to `rerun/result.json`.

    The model's answers vary from one asking to the next, so your numbers will differ somewhat from ours: a difference of a few attempts either way is expected, and the verdict can change when the result was close to the line.
    """
  end

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp object(pairs), do: Jason.OrderedObject.new(pairs)

  defp sha256(data), do: :sha256 |> :crypto.hash(data) |> Base.encode16(case: :lower)

  defp megabytes(bytes), do: :erlang.float_to_binary(bytes / 1_000_000, decimals: 1)
  defp limit_label(@most_bytes), do: "5 MB"
  defp limit_label(@model_climb_bytes), do: "256 MiB"
  defp limit_label(_limit), do: "128 MiB"
end
