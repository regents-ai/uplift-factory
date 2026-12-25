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
      SKILL.md.patch     unified diff from original/SKILL.md to selected/SKILL.md when revised
      report.md          the customer's before-and-after report (`UpliftFactory.Factory.FinalTest`)
      original/          the Skill as the customer gave it
      selected/          the Skill the job selected, the same as original/ when it was kept
      cases/final/       the final cases with their right answers
      rerun/README.md    how to repeat the final test, in plain words, with its one command
      rerun/check.sh     standalone POSIX CI check wrapper around `final_test.py`
      rerun/...          what that command needs: the pinned measuring tool's files and lock
                         (`runners/measure`), with `final_test.py` and `requalify.py`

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
    AdoptionGate,
    Attempt,
    CustomerPackage,
    FinalTest,
    Job,
    Measurement,
    SkillTerms,
    SpecializationVerification,
    VariantBundle,
    Workspace
  }

  alias UpliftFactory.Runner.Uv

  @schema "uplift-package/1"
  @most_bytes 5_000_000
  @model_bytes 128 * 1024 * 1024
  @model_climb_bytes 256 * 1024 * 1024
  # The measuring tool's files the rerun needs, from `runners/measure`.
  @rerun ~w(.python-version pyproject.toml uv.lock measure.py proper_scoring.py everystate_conform.py one_reply.py skill_tasks.py final_test.py requalify.py eval_rigor.py data_hygiene.py strategy_router.py independent_auditor.py)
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
      final = step(job, :final_test)

      with {:ok, sv_files} <- skill_verification_files(job, final) do
        contents = Enum.sort(order_receipt(job) ++ sv_files ++ contents(job))
        checked([{"manifest.json", manifest(job, contents)} | contents], @most_bytes)
      end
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

  def final_step(%Job{project: %{kind: :eval}} = job),
    do: step(job, :agent_bench) || step(job, :trace_autofa) || step(job, :eval_baseline)

  def final_step(%Job{project: %{kind: :model}} = job),
    do: step(job, :codebase_rl) || step(job, :model_final_test)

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
    orig_dir = Path.join(workspace, Workspace.intake(job.id, "skill"))
    sel_dir = Path.join(workspace, step(job, :selection).summary["skill"])

    receipt =
      if qualification,
        do: [{"rerun/qualification.json", Jason.encode!(qualification, pretty: true) <> "\n"}],
        else: []

    orig_files = copied("original", orig_dir)
    sel_files = copied("selected", sel_dir)
    patch_entry = skill_patch_entry(final.summary["selected"], orig_files, sel_files)
    env_files = coupled_env_files(job, workspace)

    receipt ++
      patch_entry ++
      orig_files ++
      sel_files ++
      env_files ++
      copied("cases/final", Path.join(workspace, SkillTerms.folder(job.id, :final))) ++
      [
        {"ADOPTION.md", adoption_markdown(final.summary)},
        {"report.md", File.read!(Path.join(workspace, report.path))},
        {"rerun/README.md", readme(job, final.summary)},
        {"rerun/check.sh", check_script("final_test.py")}
      ] ++ Enum.map(@rerun, &{"rerun/" <> &1, File.read!(Path.join(runners, &1))})
  end

  defp skill_patch_entry("original", _orig_files, _sel_files), do: []

  defp skill_patch_entry(selected, orig_files, sel_files) when is_binary(selected) do
    with {_, orig_skill} <- List.keyfind(orig_files, "original/SKILL.md", 0),
         {_, sel_skill} <- List.keyfind(sel_files, "selected/SKILL.md", 0),
         patch when patch != "" <- unified_diff(orig_skill, sel_skill, "SKILL.md") do
      [{"SKILL.md.patch", patch}]
    else
      _ -> []
    end
  end

  defp skill_patch_entry(_selected, _orig_files, _sel_files), do: []

  @doc "POSIX shell wrapper for `rerun/check.sh` invoking `entrypoint` inside `rerun/`."
  @spec check_script(String.t()) :: String.t()
  def check_script(entrypoint) when is_binary(entrypoint) do
    """
    #!/usr/bin/env sh
    set -eu

    SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
    cd "$SCRIPT_DIR"
    exec uv run --frozen python #{entrypoint} "$@"
    """
  end

  @doc """
  Standard unified diff (`--- a/<path>`, `+++ b/<path>`) built in pure Elixir
  via `List.myers_difference/2`, suitable for `git apply` and `patch -p1`.
  """
  @spec unified_diff(binary(), binary(), String.t()) :: binary()
  def unified_diff(old_text, new_text, path \\ "SKILL.md")

  def unified_diff(same, same, _path), do: ""

  def unified_diff(old_text, new_text, path)
      when is_binary(old_text) and is_binary(new_text) and is_binary(path) do
    old_lines = split_diff_lines(old_text)
    new_lines = split_diff_lines(new_text)
    flat_ops = index_diff_ops(List.myers_difference(old_lines, new_lines))
    ranges = hunk_ranges(flat_ops, 3)

    if ranges == [] do
      ""
    else
      hunks = Enum.map_join(ranges, "", &format_hunk(flat_ops, &1))
      "--- a/#{path}\n+++ b/#{path}\n" <> hunks
    end
  end

  defp split_diff_lines(""), do: []

  defp split_diff_lines(text) do
    if String.ends_with?(text, "\n") do
      text
      |> String.slice(0, byte_size(text) - 1)
      |> String.split("\n")
      |> Enum.map(&{&1, true})
    else
      parts = String.split(text, "\n")
      {init, [last]} = Enum.split(parts, length(parts) - 1)
      Enum.map(init, &{&1, true}) ++ [{last, false}]
    end
  end

  defp index_diff_ops(script) do
    {ops, _old_pos, _new_pos} =
      Enum.reduce(script, {[], 1, 1}, fn {tag, items}, {acc, old_pos, new_pos} ->
        step_diff_chunk(tag, items, acc, old_pos, new_pos)
      end)

    Enum.reverse(ops)
  end

  defp step_diff_chunk(:eq, items, acc, old_pos, new_pos) do
    Enum.reduce(items, {acc, old_pos, new_pos}, fn item, {list, o, n} ->
      {[{:eq, item, o, n} | list], o + 1, n + 1}
    end)
  end

  defp step_diff_chunk(:del, items, acc, old_pos, new_pos) do
    Enum.reduce(items, {acc, old_pos, new_pos}, fn item, {list, o, n} ->
      {[{:del, item, o, n} | list], o + 1, n}
    end)
  end

  defp step_diff_chunk(:ins, items, acc, old_pos, new_pos) do
    Enum.reduce(items, {acc, old_pos, new_pos}, fn item, {list, o, n} ->
      {[{:ins, item, o, n} | list], o, n + 1}
    end)
  end

  defp hunk_ranges(flat_ops, context) do
    max_idx = length(flat_ops) - 1

    flat_ops
    |> Enum.with_index()
    |> Enum.flat_map(fn
      {{:eq, _, _, _}, _idx} -> []
      {_change, idx} -> [{max(0, idx - context), min(max_idx, idx + context)}]
    end)
    |> merge_ranges()
  end

  defp merge_ranges([]), do: []

  defp merge_ranges([first | rest]) do
    rest
    |> Enum.reduce([first], fn {s, e}, [{cur_s, cur_e} | tail] ->
      if s <= cur_e + 1 do
        [{cur_s, max(cur_e, e)} | tail]
      else
        [{s, e}, {cur_s, cur_e} | tail]
      end
    end)
    |> Enum.reverse()
  end

  defp format_hunk(flat_ops, {start_idx, end_idx}) do
    slice = Enum.slice(flat_ops, start_idx..end_idx)
    old_ops = Enum.filter(slice, fn {tag, _, _, _} -> tag in [:eq, :del] end)
    new_ops = Enum.filter(slice, fn {tag, _, _, _} -> tag in [:eq, :ins] end)
    old_len = length(old_ops)
    new_len = length(new_ops)
    old_start = hunk_start(old_ops, 2)
    new_start = hunk_start(new_ops, 3)

    body =
      Enum.map_join(slice, "", fn {tag, {line, has_nl}, _, _} ->
        diff_prefix(tag) <>
          line <> "\n" <> if(has_nl, do: "", else: "\\ No newline at end of file\n")
      end)

    "@@ -#{old_start},#{old_len} +#{new_start},#{new_len} @@\n" <> body
  end

  defp hunk_start([], _pos), do: 0
  defp hunk_start([first | _], pos), do: elem(first, pos)

  defp diff_prefix(:eq), do: " "
  defp diff_prefix(:del), do: "-"
  defp diff_prefix(:ins), do: "+"

  @doc "Renders a 7-section customer `ADOPTION.md` document."
  @spec render_adoption_card([{String.t(), String.t()}]) :: String.t()
  def render_adoption_card(sections) when is_list(sections) do
    body =
      Enum.map_join(sections, "\n\n", fn {heading, text} ->
        "## #{heading}\n\n#{text}"
      end)

    "# Adoption Card\n\n#{body}\n"
  end

  @doc "Customer adoption card Markdown with the 7 standard adoption sections."
  @spec adoption_markdown(map() | nil) :: String.t()
  def adoption_markdown(nil) do
    render_adoption_card([
      {"Recommended version", "Keep your original Skill in original/SKILL.md."},
      {"Compatibility",
       "Re-run rerun/requalify.py before changing models or adding regression cases."},
      {"Installation", "Nothing to install; keep original/SKILL.md in place."},
      {"Change summary", "None."},
      {"Known tradeoffs", "None. Nothing changes in production."},
      {"Rollback", "Nothing to undo."},
      {"Check",
       "Run sh rerun/check.sh (or see rerun/README.md) to repeat the diagnostic, and uv run --frozen python requalify.py when your model or regression suite changes."}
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
        1 -> "1 test case got worse. See report.md."
        cases -> "#{cases} test cases got worse. See report.md."
      end

    chance = if is_number(p_val) and p_val < 0.05, do: "", else: " The gain could be chance."

    render_adoption_card([
      {"Recommended version",
       "Use the revised Skill in selected/SKILL.md (#{FinalTest.label(selected)})."},
      {"Compatibility",
       "Tested with #{model}. Requalify with rerun/requalify.py before switching models."},
      {"Installation",
       "Copy selected/SKILL.md over your SKILL.md, or apply the unified diff in place with git apply SKILL.md.patch (or patch -p1 < SKILL.md.patch)."},
      {"Change summary",
       "Review SKILL.md.patch or compare original/SKILL.md and selected/SKILL.md to inspect every line changed."},
      {"Known tradeoffs", worse <> chance},
      {"Rollback", "Restore original/SKILL.md (or run git apply -R SKILL.md.patch)."},
      {"Check",
       "Run sh rerun/check.sh (or cd rerun && uv run --frozen python final_test.py) to repeat the final test, and uv run --frozen python requalify.py when your model, Skill, or regression suite changes."}
    ])
  end

  def adoption_markdown(%{"selected" => selected, "model" => model} = final)
      when selected != "original" do
    verdict = FinalTest.verdict_words(final["verdict"] || "not_improved")

    render_adoption_card([
      {"Recommended version",
       "Keep your original Skill in original/SKILL.md (#{verdict} on the final split). The candidate in selected/SKILL.md and SKILL.md.patch are included for inspection."},
      {"Compatibility",
       "Tested with #{model}. Requalify with rerun/requalify.py before switching models."},
      {"Installation",
       "Keep original/SKILL.md in production. To inspect or trial the candidate locally, copy selected/SKILL.md or run git apply SKILL.md.patch."},
      {"Change summary",
       "No production change recommended; see SKILL.md.patch for the candidate diff."},
      {"Known tradeoffs", "None when keeping original/SKILL.md."},
      {"Rollback",
       "If trialing the candidate locally, restore original/SKILL.md (or run git apply -R SKILL.md.patch)."},
      {"Check",
       "Run sh rerun/check.sh (or cd rerun && uv run --frozen python final_test.py) to repeat the final test, and uv run --frozen python requalify.py when your model or regression suite changes."}
    ])
  end

  def adoption_markdown(%{"model" => model}) do
    render_adoption_card([
      {"Recommended version", "Keep your original Skill in original/SKILL.md."},
      {"Compatibility",
       "Tested with #{model}. Requalify with rerun/requalify.py before switching models."},
      {"Installation", "Nothing to install; keep your existing SKILL.md."},
      {"Change summary", "None."},
      {"Known tradeoffs", "None. Nothing changes in production."},
      {"Rollback", "Nothing to undo."},
      {"Check",
       "Run sh rerun/check.sh (or cd rerun && uv run --frozen python final_test.py) to repeat the final test, and uv run --frozen python requalify.py when your model or regression suite changes."}
    ])
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp copied(prefix, dir),
    do: Enum.map(Workspace.files(dir), &{Path.join(prefix, &1), File.read!(Path.join(dir, &1))})

  # Include customer-safe coupled Initial Env & Final Env snapshots when emitted by SkillColab.
  # Never copies working/selection splits into the package — only manifests, SkillEvaluator audits,
  # frozen_final metadata, and Final Env regression_probes.
  # sobelow_skip ["Traversal.FileModule"]
  defp coupled_env_files(job, workspace) do
    case step(job, :skill_colab) do
      %{id: step_id} ->
        env_root = Path.join([workspace, "jobs", job.id, "steps", step_id, "env"])

        for snap <- ["initial", "final"],
            snap_dir = Path.join(env_root, snap),
            File.dir?(snap_dir),
            rel <- Workspace.files(snap_dir),
            not String.starts_with?(rel, ["working/", "selection/", "ingested_traces"]) do
          {Path.join(["env", snap, rel]), File.read!(Path.join(snap_dir, rel))}
        end

      _ ->
        []
    end
  end

  defp names_this_machine?({_path, data}) do
    runners = :uplift_factory |> Application.fetch_env!(:factory_runners) |> Path.expand()
    String.contains?(data, [Workspace.root(), runners, Elixir.System.user_home!()])
  end

  # Byte by byte, so a file that is not text is read as it is.
  defp names_this_service?({_path, data}), do: Regex.match?(~r/uplift[-_ ]?factory/i, data)

  @doc "Returns true when `value` contains any factory-internal cost or CU key."
  @spec has_internal_cost_key?(term()) :: boolean()
  def has_internal_cost_key?(%{__struct__: mod})
      when mod in [DateTime, NaiveDateTime, Date, Time, Decimal, URI],
      do: false

  def has_internal_cost_key?(%_{} = struct),
    do: struct |> Map.from_struct() |> has_internal_cost_key?()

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
    rerun/sandbox_receipt.json
    rerun/specialization_verification.json
    rerun/adoption_gate_v1.json
    rerun/adoption_gate.json
    rerun/skill_diet.json
    cloak_model_pack.json
    cloak_install.json
    red_team_receipt.json
    openenv/manifest.json
    verifiers/manifest.json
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

      String.ends_with?(path, ".md") or String.ends_with?(path, ".yaml") or
          String.ends_with?(path, ".sh") ->
        Regex.match?(
          ~r/\b(?:compute_units_used|cu_spent|cost_cents|reserved_cents|accounted_cents|cap_cents|max_cents_per_hour|usage_rate_per_hr|balance_before_cu|balance_after_cu)\b/i,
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
    final_step = step(job, :final_test)
    eval_engine = get_in((final_step && final_step.plan) || %{}, ["target_eval_engine"])

    versions =
      if final["selected"] == "original",
        do: "your original Skill, which the job kept,",
        else:
          "your original Skill and the Skill the job selected (#{FinalTest.label(final["selected"])}),"

    arms = if final["selected"] == "original", do: 1, else: 2

    case eval_engine do
      "colab_transformers" ->
        """
        # Rerun

        This folder holds the sealed final cases (`cases/final/`) and both Skills (`original/` and `selected/`) needed to repeat the final test: #{versions} each on the #{cases} final cases, asked #{success.repeats} times per arm (#{cases * success.repeats * arms} total evaluations) against `#{model}` (`#{final["weights"]}`).

        ## Target Runtime

        - Pinned Hugging Face checkpoint: `#{model}` (`#{final["weights"]}`)
        - Precision & settings: see `manifest.json` (`setup.limits`) for exact temperature, top-p, max-tokens, and thinking-mode configuration.
        - To rerun locally against an OpenAI-compatible or Ollama server serving the same model, use `sh #{name}/rerun/check.sh` or `cd #{name}/rerun && uv run --frozen python final_test.py --ollama <address>`.
        """

      "frontier_api" ->
        """
        # Rerun

        This folder holds the sealed final cases (`cases/final/`) and both Skills (`original/` and `selected/`) needed to repeat the final test: #{versions} each on the #{cases} final cases, asked #{success.repeats} times per arm (#{cases * success.repeats * arms} total evaluations) directly against `#{model}` (`#{final["weights"]}`).

        ## Target Runtime

        - Provider model: `#{model}` (`#{final["weights"]}`)
        - Settings: see `manifest.json` (`setup.limits`) for exact temperature, top-p, max-tokens, and thinking-mode configuration.
        """

      _ ->
        """
        # Rerun

        This folder repeats the final test on your own computer: #{versions} each on the #{cases} final cases in `cases/final/`, every case asked #{success.repeats} times with each, with the same model and settings as our test. It needs nothing but this package and the two programs below.

        ## Requirements

        - Ollama (https://ollama.com), running on this computer, with the model the test used: `ollama pull #{model}`
        - uv (https://docs.astral.sh/uv/), which fetches the right Python and the pinned measuring tool the first time it runs
        - An internet connection for that first run only. The model runs on your computer, so nothing else leaves it.

        ## Command

        The package unpacks into one folder, `#{name}`, which holds all of it. From the folder you unpacked it in:

            sh #{name}/rerun/check.sh

        Or directly inside `rerun/`:

            cd #{name}/rerun
            uv run --frozen python final_test.py

        If Ollama is not at http://127.0.0.1:11434, add `--ollama <its address>`. When your model, Skill, or regression cases change later, run `uv run --frozen python requalify.py --help` inside `rerun/`.

        ## Output

        It asks the model #{cases * success.repeats * arms} times, one attempt at a time, each within the same time limit as ours, trying an attempt again, up to three tries, when it ends in an error or runs out of time. Then it prints each case's solved attempts beside ours, the totals, how sure the difference is, and the verdict by the agreed rule, and writes them, with every reply, to `rerun/result.json`.

        The model's answers vary from one asking to the next, so your numbers will differ somewhat from ours: a difference of a few attempts either way is expected, and the verdict can change when the result was close to the line.
        """
    end
  end

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  # sobelow_skip ["Traversal.FileModule"]
  defp skill_verification_files(job, final) do
    sandbox_bytes = SpecializationVerification.build_sandbox_receipt_bytes(job)
    report = Enum.find(final.artifacts, &(&1.kind == :report))
    report_bytes = File.read!(Path.join(job.project.workspace, report.path))

    digests = [
      %{
        "path" => "rerun/sandbox_receipt.json",
        "sha256" => "sha256:" <> sha256(sandbox_bytes),
        "kind" =>
          if(final.summary["verdict"] == "improved", do: "candidate_eval", else: "baseline_eval")
      },
      %{
        "path" => "report.md",
        "sha256" => "sha256:" <> sha256(report_bytes),
        "kind" => "candidate_eval"
      }
    ]

    sv_doc = SpecializationVerification.build_for_job(job, sandbox_receipt_digests: digests)

    if final.summary["verdict"] == "improved" and sv_doc["auditor"]["verdict"] == "hard_veto" do
      {:error,
       "Independent auditor hard veto blocked packaging: #{sv_doc["auditor"]["veto_reason"]}"}
    else
      sv_bytes = Jason.encode!(sv_doc, pretty: true) <> "\n"
      gate_doc = AdoptionGate.build_for_job(job)
      gate_bytes = Jason.encode!(gate_doc, pretty: true) <> "\n"
      variant_files = job_variant_bundle_files(job, gate_doc)

      {:ok,
       [
         {"rerun/adoption_gate_v1.json", gate_bytes},
         {"rerun/sandbox_receipt.json", sandbox_bytes},
         {"rerun/specialization_verification.json", sv_bytes}
       ] ++ variant_files}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp job_variant_bundle_files(job, gate_doc) do
    sel_step = step(job, :selection)
    sel_dir = sel_step && sel_step.summary["skill"]
    skill_path = sel_dir && Path.join([job.project.workspace, sel_dir, "SKILL.md"])

    with true <- is_binary(skill_path) and File.regular?(skill_path),
         {:ok, skill_md} <- File.read(skill_path),
         {:ok, _manifest, files} <-
           VariantBundle.build_files(job.project.name, [
             %{
               "target_model" => gate_doc["target_model"],
               "target_effort" => gate_doc["target_effort"],
               "model_tier" => gate_doc["model_tier"],
               "target_harness" => gate_doc["target_harness"],
               "variant_id" => gate_doc["variant_id"],
               "skill_md" => skill_md,
               "adoption_gate" => gate_doc
             }
           ]) do
      files
    else
      _ -> []
    end
  end

  defp object(pairs), do: Jason.OrderedObject.new(pairs)

  defp sha256(data), do: :sha256 |> :crypto.hash(data) |> Base.encode16(case: :lower)

  defp megabytes(bytes), do: :erlang.float_to_binary(bytes / 1_000_000, decimals: 1)
  defp limit_label(@most_bytes), do: "5 MB"
  defp limit_label(@model_climb_bytes), do: "256 MiB"
  defp limit_label(_limit), do: "128 MiB"
end
