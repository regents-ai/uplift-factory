defmodule UpliftFactory.Factory.CustomerPackage do
  @moduledoc """
  The Evals, Environments and Models handover files. These use a smaller
  manifest than Skills: the report explains the result, the test settings
  sit beside the rerun, and the manifest identifies every file by its bytes.
  Only the job's recorded deliverables and the inputs needed to use them
  are copied, and nothing says what the work cost this service. Recorded
  artifacts must still match their original hashes.
  Eval and held-out cases must also match the measurement's recorded inputs.
  """

  alias UpliftFactory.Factory.{
    AdoptionGate,
    EnvironmentBaseline,
    ForecastEval,
    Forecasting,
    Job,
    ManagedSearch,
    Measurement,
    ModelClimbLocal,
    ModelServing,
    Package,
    SpecializationVerification,
    Workspace
  }

  alias UpliftFactory.Factory.Step.Run
  alias UpliftFactory.Runner.Uv

  @measure ~w(.python-version pyproject.toml uv.lock measure.py proper_scoring.py everystate_conform.py one_reply.py skill_tasks.py customer_test.py requalify.py eval_rigor.py data_hygiene.py strategy_router.py independent_auditor.py)
  @harbor ~w(pyproject.toml uv.lock baseline.py soundness.py autofa_preflight.py one_reply.py multi_turn.py trials.py no_network_docker.py docker-compose-no-pull.yaml)
  @forecasting ~w(.python-version pyproject.toml uv.lock license_gate.py intake_check.py evaluate.py customer_forecast_test.py)
  @model_climb ~w(.python-version pyproject.toml uv.lock emit_proof.py customer_model_climb_test.py)
  @local_training ~w(.python-version pyproject.toml uv.lock serve.py weights.py managed_tiers.json customer_adapter.py)
  @adapter ~w(adapter_config.json adapter_model.safetensors)
  @plan ~w(sft.toml dataset/train.jsonl)
  @rl_plan_candidates ~w(rl.toml sft.toml dataset/train.jsonl)
  @task_paths ~w(task.toml instruction.md environment solution tests)
  @private ~r/\A(?:\.git|\.venv|\.netrc|\.env(?:rc|\..*)?|__pycache__|id_(?:rsa|dsa|ecdsa|ed25519)|.*\.(?:pem|key|p12|pfx))\z/i

  @spec files(Job.t(), pos_integer()) :: {:ok, [{Path.t(), binary()}]} | {:error, String.t()}
  def files(job, limit) do
    with %{finished_at: %DateTime{}} = final <- Package.final_step(job),
         {:ok, report} <- report(final),
         {:ok, line, success, verdict, sources, config, instructions} <- contents(job, final),
         {:ok, receipt} <- conformance(final, job.project.workspace, limit),
         {:ok, sv_files, sv_sha256} <- verification_files(job, verdict),
         config =
           config
           |> with_conformance(receipt)
           |> Map.put("specialization_verification_sha256", sv_sha256),
         false <- Package.has_internal_cost_key?(config),
         {generated_files, source_entries} = Enum.split_with(sources, &(tuple_size(&1) == 2)),
         :ok <- check_generated(generated_files),
         base_files = [
           {"rerun/README.md", instructions},
           {"rerun/test.json", Jason.encode!(config, pretty: true) <> "\n"}
           | Package.order_receipt(job) ++ sv_files ++ generated_files
         ],
         base_bytes = Enum.reduce(base_files, 0, fn {_p, b}, acc -> acc + byte_size(b) end),
         true <- base_bytes <= limit,
         {:ok, loaded} <-
           read(
             [{"report.md", job.project.workspace, report.path, report} | source_entries],
             limit - base_bytes
           ) do
      files =
        (base_files ++ loaded)
        |> Enum.map(&append_conformance_note(&1, receipt))
        |> Enum.map(&append_search(&1, job))
        |> Enum.sort()

      manifest = %{
        "schema" => "uplift-package/2",
        "line" => line,
        "title" => job.project.title,
        "job_id" => job.id,
        "created_at" => final.finished_at |> DateTime.truncate(:second) |> DateTime.to_iso8601(),
        "success" => success,
        "verdict" => verdict,
        "files" =>
          for {path, bytes} <- files do
            %{"path" => path, "sha256" => sha256(bytes), "size_bytes" => byte_size(bytes)}
          end
      }

      manifest_bytes = Jason.encode!(manifest, pretty: true) <> "\n"
      all_files = [{"manifest.json", manifest_bytes} | files]
      total_bytes = Enum.reduce(all_files, 0, fn {_p, b}, acc -> acc + byte_size(b) end)

      if total_bytes <= limit do
        {:ok, all_files}
      else
        {:error, "Cannot package files: total size exceeds the package limit"}
      end
    else
      nil -> {:error, "This job has no finished report to package"}
      true -> {:error, "Cannot package files: internal cost or CU fields are not permitted"}
      false -> {:error, "Cannot package files: generated files exceed the package limit"}
      {:error, _reason} = error -> error
    end
  end

  defp append_search({"report.md", text} = entry, job) do
    search =
      Enum.find(
        job.steps,
        &(&1.kind in [:managed_search, :training_gpu] and is_binary(&1.summary["stop_reason"]))
      )

    if search do
      s = search.summary

      controls = control_result(job.project.kind, s["rounds"] || [])

      {"report.md",
       text <> "\n## Search and compute\n\n#{ManagedSearch.conclusion(s)}#{controls}\n"}
    else
      entry
    end
  end

  defp append_search(entry, _job), do: entry

  defp control_result(:eval, rounds) do
    counts =
      for trial <- rounds,
          %{"accepted_controls" => n} when is_integer(n) <- trial["observations"] || [],
          do: n

    " The scorer verified #{Enum.max(counts, fn -> 0 end)} additional negative controls."
  end

  defp control_result(_, _), do: ""

  defp append_conformance_note({"report.md", bytes}, receipt) when is_map(receipt),
    do: {"report.md", bytes <> "\n" <> Measurement.conformance_line(receipt) <> "\n"}

  defp append_conformance_note(entry, _receipt), do: entry

  defp with_conformance(config, nil), do: config

  defp with_conformance(%{"kind" => kind} = config, receipt) when kind in ["eval", "model"] do
    config
    |> Map.delete("judge_rubric")
    |> Map.put("scorer", "everystate-conform")
    |> Map.put("conformance", receipt)
  end

  # The package action loads the latest finished attempts on each measured step.
  # Read only their recorded results, using the package's normal path and hash checks.
  defp conformance(%{kind: kind} = final, workspace, limit)
       when kind in [:eval_baseline, :model_final_test] do
    attempts = if is_list(Map.get(final, :attempts)), do: final.attempts, else: []

    scored =
      Enum.filter(
        attempts,
        &(get_in(Map.get(&1, :config, %{}), ["scorer"]) == "everystate-conform")
      )

    summary = if is_map(final.summary), do: final.summary, else: %{}

    if scored != [] do
      verified_attempt_conformance(scored, attempts, final, summary, workspace, limit)
    else
      summary_conformance(attempts, summary)
    end
  end

  defp conformance(final, _workspace, _limit) do
    summary = if is_map(final.summary), do: final.summary, else: %{}

    if Map.has_key?(summary, "conformance") or summary["scorer"] == "everystate-conform",
      do: {:error, "Trace conformance receipt is not supported for this step kind"},
      else: {:ok, nil}
  end

  defp verified_attempt_conformance(scored, attempts, final, summary, workspace, limit) do
    with true <- length(scored) == length(attempts),
         true <- Map.get(summary, "scorer") in [nil, "everystate-conform"],
         {:ok, receipt} <- attempt_conformance(scored, final, workspace, limit),
         public = Measurement.public_conformance(receipt),
         true <- Map.get(summary, "conformance", receipt) in [receipt, public] do
      {:ok, public}
    else
      _ -> {:error, "The recorded attempts do not support the trace conformance receipt"}
    end
  end

  defp summary_conformance(attempts, summary) do
    scorer = Map.get(summary, "scorer")
    has_conformance? = Map.has_key?(summary, "conformance")

    cond do
      attempts != [] and (has_conformance? or scorer == "everystate-conform") ->
        {:error, "The recorded attempts do not support the trace conformance receipt"}

      has_conformance? and scorer not in [nil, "everystate-conform"] ->
        {:error, "Invalid trace conformance receipt"}

      has_conformance? ->
        validate_summary_conformance(summary["conformance"])

      scorer == "everystate-conform" ->
        {:error, "Missing trace conformance receipt"}

      true ->
        {:ok, nil}
    end
  end

  defp validate_summary_conformance(receipt) do
    if Measurement.valid_conformance?(receipt),
      do: {:ok, Measurement.public_conformance(receipt)},
      else: {:error, "Invalid trace conformance receipt"}
  end

  defp attempt_conformance(attempts, final, workspace, limit) do
    artifacts = Map.new(final.artifacts, &{&1.path, &1})

    attempts
    |> Enum.reduce_while({:ok, []}, fn attempt, {:ok, receipts} ->
      case read_attempt_receipt(attempt, artifacts, final, workspace, limit) do
        {:ok, receipt} -> {:cont, {:ok, [receipt | receipts]}}
        :error -> {:halt, :error}
      end
    end)
    |> summarize_attempt_receipts()
  end

  defp read_attempt_receipt(attempt, artifacts, final, workspace, limit) do
    path = Path.join([Run.folder(final), "attempts", attempt.id, Measurement.attempt_report()])

    with %{kind: :file} = artifact <- artifacts[path],
         {:ok, [{_, bytes}]} <- read([{"attempt.json", workspace, path, artifact}], limit),
         {:ok, %{"scorer" => "everystate-conform", "conformance" => receipt} = result} <-
           Jason.decode(bytes),
         true <- valid_attempt_result?(result, receipt, attempt) do
      {:ok, receipt}
    else
      _ -> :error
    end
  end

  defp valid_attempt_result?(result, receipt, attempt) do
    is_nil(result["error"]) and
      attempt.outcome in [:passed, :failed] and
      Measurement.valid_single_conformance?(receipt) and
      attempt_matches_conformance?(result, receipt, attempt)
  end

  defp attempt_matches_conformance?(result, receipt, attempt) do
    expected_score = if receipt["conforms"], do: 1, else: 0

    result["case"] == attempt.case_id and
      result["model"] == attempt.model and
      result["solved"] === receipt["conforms"] and
      result["reward"] == attempt.score and
      attempt.score == expected_score and
      receipt["conforms"] === (attempt.outcome == :passed)
  end

  defp summarize_attempt_receipts({:ok, [receipt]}), do: {:ok, receipt}

  defp summarize_attempt_receipts({:ok, receipts}) do
    passed = Enum.count(receipts, & &1["conforms"])

    {:ok,
     %{
       "rule" => "everystate-conform",
       "conforms" => passed == length(receipts),
       "traces_conforming" => passed,
       "traces_checked" => length(receipts)
     }}
  end

  defp summarize_attempt_receipts(:error), do: :error

  defp check_generated(files) do
    if Enum.all?(files, fn {dest, bytes} -> is_binary(bytes) and safe(dest) == :ok end) do
      :ok
    else
      {:error, "Cannot package generated file: unsafe path or invalid bytes"}
    end
  end

  defp contents(%{project: %{kind: :skill}} = job, %{kind: :baseline, summary: summary} = final) do
    receipt = Map.fetch!(summary, "qualification")
    relative = UpliftFactory.Factory.SkillTerms.folder(job.id, :working)
    original = Path.join(job.project.workspace, Workspace.intake(job.id, "skill"))

    config = %{
      "kind" => "skills_baseline",
      "qualification" => receipt,
      "cases" => receipt["case_ids"],
      "repeats" => job.success.repeats,
      "scorer" => "exact",
      "settings" => measurement_settings(summary),
      "models" => [%{"name" => summary["model"], "weights" => summary["weights"]}]
    }

    instructions = """
    # Repeat the original Skill diagnostic

    Install uv and Ollama, then load the recorded model with `ollama pull #{summary["model"]}`.
    From this folder run `uv run --frozen python customer_test.py`. For a different local Ollama port, add `--port PORT`.
    The command checks the model digest, repeats the working cases with your original Skill, and writes the score and replies to result.json.
    """

    with {:ok, proof} <- case_proof(final, receipt["case_ids"], "working", relative),
         [digest] when is_binary(digest) <-
           final.attempts
           |> Enum.filter(&(&1.arm == "with_skill"))
           |> Enum.map(& &1.inputs["skill_sha256"])
           |> Enum.uniq() do
      companions =
        for path <- Workspace.files(original) -- ["SKILL.md"],
            do: {"original/#{path}", original, path, nil}

      skill = [{"original/SKILL.md", original, "SKILL.md", %{sha256: digest}} | companions]

      cases =
        Enum.map(proof, fn {path, sha} ->
          {"rerun/qualification/#{Path.basename(path)}", job.project.workspace, path,
           %{sha256: sha}}
        end)

      {:ok, "skills", job.success.statement, "not_improved",
       [
         {"ADOPTION.md", skills_diagnostic_adoption(summary["model"])},
         {"rerun/check.sh", Package.check_script("customer_test.py")}
         | skill
       ] ++ cases ++ runner(Measurement.tool(), @measure), config, instructions}
    else
      {:error, _} = error -> error
      _ -> {:error, "The measured original Skill has no consistent input fingerprint"}
    end
  end

  defp contents(%{project: %{kind: :eval}} = job, %{kind: :agent_bench} = final),
    do: agent_bench_contents(job, final)

  defp contents(%{project: %{kind: :eval}} = job, %{kind: :trace_autofa} = final),
    do: trace_autofa_contents(job, final)

  defp contents(%{project: %{kind: :eval}} = job, final) do
    build = step(job, :eval_build)
    summary = final.summary
    module = build.summary["module"]
    source = build.summary["environment"]
    wheel = build.summary["wheel"]
    cases = Enum.map(summary["results"], & &1["task"])

    paths =
      ["README.md", "pyproject.toml", "src/#{module}/__init__.py", "src/#{module}/taskset.py"] ++
        Enum.map(cases, &"src/#{module}/cases/#{&1}.json")

    case_folder = Path.join(Run.folder(build), "#{source}/src/#{module}/cases")

    with {:ok, proof} <- case_proof(final, cases, "cases", case_folder),
         {:ok, built} <-
           outputs(job, build, Enum.map(paths, &{"eval/source/#{&1}", Path.join(source, &1)})),
         :ok <- check_eval_cases(proof, built),
         {:ok, zipped} <- outputs(job, build, [{"eval/#{Path.basename(wheel)}", wheel}]),
         {:ok, controls} <- eval_controls(job) do
      scorer = summary["scorer"] || Atom.to_string(job.success.scorer || :exact)

      config =
        %{
          "kind" => "eval",
          "measured" => Map.new(summary["results"], fn row -> {row["task"], row["model"]} end),
          "cases" => cases,
          "repeats" => job.success.repeats,
          "pass_bar" => summary["pass_bar"],
          "scorer" => scorer,
          "settings" => measurement_settings(summary),
          "models" => [%{"name" => summary["model"], "weights" => summary["weights"]}]
        }
        |> maybe_put_judge_rubric(scorer, job.success.statement)
        |> maybe_put_proper_scores(scorer, summary)

      verdict = if summary["pass_bar_met"], do: "pass_bar_met", else: "pass_bar_not_met"
      wheel_name = Path.basename(wheel)

      generated = [
        {"ADOPTION.md", eval_adoption(wheel_name, cases, scorer, summary["model"], verdict)},
        {"rerun/check.sh", Package.check_script("customer_test.py")}
      ]

      files = generated ++ built ++ zipped ++ controls ++ runner(Measurement.tool(), @measure)
      {:ok, "evals", job.success.statement, verdict, files, config, eval_readme()}
    end
  end

  defp contents(%{project: %{kind: :environment}} = job, final) do
    soundness = if final.kind == :soundness, do: final, else: latest(job, :soundness)
    sound = soundness.summary["sound_tasks"]
    workspace = job.project.workspace
    task_root = soundness.inputs["tasks"]
    baseline = if final.kind == :environment_baseline, do: final.summary

    diagnostic = diagnostic_tasks(job, baseline, soundness.summary)

    with {:ok, files} <- task_files(workspace, task_root, sound, soundness.summary, baseline),
         {:ok, failed} <- task_files(workspace, task_root, diagnostic, soundness.summary, nil),
         {:ok, managed_files, managed_meta} <- managed_environment_exports(workspace, job) do
      failed =
        Enum.map(failed, fn {dest, root, path, hash} ->
          {String.replace_prefix(dest, "tasks/", "rerun/diagnostic-tasks/"), root, path, hash}
        end)

      config =
        %{
          "kind" => "environment",
          "required_tasks" => soundness.summary["wanted"],
          "soundness" =>
            Enum.map(soundness.summary["tasks"], &Map.take(&1, ~w(task oracle nop sound))),
          "tasks" => sound,
          "sound_bar" => job.coverage.sound_bar,
          "images" =>
            soundness.summary["tasks"]
            |> Enum.filter(&(&1["task"] in sound))
            |> Enum.map(& &1["image"])
            |> Enum.uniq()
            |> Enum.sort(),
          "baseline" =>
            if baseline do
              baseline
              |> Map.take(~w(model weights repeats pass_bar))
              |> Map.put("mode", baseline["mode"] || "one_reply")
            end
        }
        |> Map.merge(managed_meta)

      verdict = if baseline, do: "completed", else: "insufficient_tasks"

      config =
        if diagnostic == [], do: config, else: Map.put(config, "diagnostic_tasks", diagnostic)

      sources =
        [{"ADOPTION.md", environment_adoption(sound, baseline, verdict, managed_meta)} | files] ++
          managed_files ++
          failed ++ runner(EnvironmentBaseline.tool(), @harbor) ++ customer_script()

      {:ok, "environments", job.coverage.statement, verdict, sources, config,
       environment_readme(sound, managed_meta)}
    end
  end

  defp contents(%{project: %{kind: :model}} = job, %{kind: :codebase_rl} = final),
    do: codebase_rl_contents(job, final)

  defp contents(%{project: %{kind: :model}} = job, final) do
    training = Enum.find(job.steps, &(&1.kind in [:training, :training_gpu]))
    plan = step(job, :training_plan)
    baseline = step(job, :model_baseline)
    cases = job.model_success.held_out_cases
    held_out_folder = Path.join(Workspace.intake(job.id, "held-out"), "cases")
    training_config = training.summary

    with {:ok, proof} <- case_proof(baseline, cases, "held_out", held_out_folder),
         {:ok, final_proof} <- case_proof(final, cases, "held_out", held_out_folder),
         :ok <- same_cases(proof, final_proof),
         {:ok, adapter} <- model_adapter_outputs(job, training, final),
         {:ok, recipe} <- plan_outputs(job, plan, training),
         serve_files = ModelServing.files(training_config, final.summary),
         openshell = ModelServing.openshell_containment(serve_files),
         :ok <- check_openshell(openshell) do
      held_out =
        for id <- cases do
          path = case_path(held_out_folder, id)

          {"cases/held-out/#{id}.json", job.project.workspace, path,
           %{sha256: Map.fetch!(proof, path)}}
        end

      prompt_mode = ModelServing.inference_prompt_mode(training_config)

      config = %{
        "kind" => "model",
        "held_out_result" => %{
          "solved" =>
            Map.new(final.summary["results"] || [], fn row ->
              {row["task"], %{"before" => row["before"], "after" => row["trained"]}}
            end),
          "training_bar" => final.summary["training_bar"],
          "p_value" => get_in(final.summary, ["comparisons", Access.at(0), "p_value"]),
          "level" => Measurement.level()
        },
        "cases" => cases,
        "repeats" => job.model_success.repeats,
        "inference_prompt_mode" => prompt_mode,
        "settings" => measurement_settings(final.summary),
        "models" => [
          %{
            "name" => baseline.summary["models"]["candidate"]["model"],
            "weights" => baseline.summary["models"]["candidate"]["weights"]
          },
          %{"name" => final.summary["model"], "weights" => final.summary["weights"]}
        ],
        "source_weights" => training_config["weights"],
        "source_verified" => is_map(get_in(training_config, ["weights", "files"])),
        "training" =>
          training_config
          |> Map.take(
            ~w(mode inference_prompt_mode versions lora optimizer steps batch_size seq_len thinking)
          )
          |> Map.put("inference_prompt_mode", prompt_mode),
        "replacement" => ModelServing.replacement_roi(job, baseline, final),
        "gate0" => ModelServing.gate0(job, baseline, final, training_config),
        "openshell" => openshell
      }

      helpers =
        for {dest, root, path, expected} <-
              runner(UpliftFactory.Factory.Training.tool(), @local_training),
            do: {String.replace_prefix(dest, "rerun/", "rerun/adapter/"), root, path, expected}

      adoption =
        {"ADOPTION.md", model_adoption(job, training_config, final.summary, prompt_mode)}

      files =
        [adoption | serve_files] ++
          adapter ++ recipe ++ held_out ++ helpers ++ runner(Measurement.tool(), @measure)

      {:ok, "models", job.model_success.statement, final.summary["verdict"], files, config,
       model_readme()}
    end
  end

  defp contents(%{project: %{kind: :forecasting}, forecast_terms: terms} = job, final) do
    summary = final.summary
    signal = summary["signal_contract"]
    split = summary["split"] || %{}
    split_files_map = split["files"] || %{}

    with true <- Forecasting.valid_signal_contract?(signal),
         {:ok, split_files} <-
           outputs(job, final, [
             {"data/train-series.csv", "split/train-series.csv"},
             {"data/held-out.csv", "split/held-out.csv"}
           ]),
         {:ok, pred_files, updated_split} <-
           forecast_candidate_predictions(job, final, signal, split, split_files_map) do
      config = %{
        "kind" => "forecasting",
        "improvement_bar" => terms.improvement_bar,
        "level" => terms.level,
        "walk_forward" => %{
          "horizon" => terms.horizon,
          "season_length" => terms.season_length,
          "n_origins" => terms.n_origins,
          "step_size" => terms.step_size
        },
        "split" => updated_split,
        "scoring" => summary["scoring"],
        "signal_contract" => signal
      }

      adoption = {"ADOPTION.md", forecasting_adoption(terms, signal, summary["verdict"])}
      files = [adoption | split_files] ++ pred_files ++ runner(ForecastEval.tool(), @forecasting)

      {:ok, "forecasting", terms.statement, summary["verdict"], files, config,
       forecasting_readme()}
    else
      false ->
        {:error,
         "Cannot package forecasting job: invalid signal_contract or disallowed commercial license"}

      {:error, _reason} = error ->
        error
    end
  end

  defp contents(%{project: %{kind: :model_climb}, model_climb_terms: terms} = job, final) do
    summary = final.summary
    ev = summary["evaluation"]
    proof = summary["proof"]
    art = summary["artifact"]

    with true <- is_map(proof) and is_binary(proof["report_digest"]),
         {:ok, proof_files} <-
           outputs(job, final, [
             {"proof.model-climb.v1alpha1.json", "proof.model-climb.v1alpha1.json"},
             {"experiment.catalog-entry.json", "experiment.catalog-entry.json"},
             {"dead_ends.json", "dead_ends.json"},
             {"deliverable/manifest.json", "deliverable/manifest.json"}
           ]) do
      config = %{
        "kind" => "model_climb",
        "track" => Atom.to_string(terms.track),
        "backend" => Atom.to_string(terms.backend),
        "improvement_bar" => terms.improvement_bar,
        "level" => terms.level,
        "study" => summary["study"],
        "artifact" => art,
        "evaluation" => Map.drop(ev, ["breakdown_rows"]),
        "proof" => proof
      }

      adoption = {"ADOPTION.md", model_climb_adoption(terms, art, ev)}
      files = [adoption | proof_files] ++ runner(ModelClimbLocal.tool(), @model_climb)

      {:ok, "model_climb", terms.statement, ev["verdict"], files, config, model_climb_readme()}
    else
      false ->
        {:error,
         "Cannot package Model-Climb job: missing signed techtree.model-climb.proof.v1alpha1"}

      {:error, _reason} = error ->
        error
    end
  end

  defp forecast_candidate_predictions(job, final, signal, split, split_files_map) do
    model = signal["model"] || ""

    if Map.has_key?(split_files_map, "candidate-predictions.jsonl") or
         not String.starts_with?(model, "classical/") do
      attach_candidate_predictions(job, final, split, split_files_map)
    else
      {:ok, [], split}
    end
  end

  defp attach_candidate_predictions(job, final, split, split_files_map) do
    with {:ok, pred_files} <- locate_candidate_predictions(job, final),
         [{_, _, _, artifact}] <- pred_files,
         :ok <-
           verify_candidate_digest(
             Map.get(split_files_map, "candidate-predictions.jsonl"),
             artifact
           ) do
      updated_split =
        put_in(
          split,
          ["files"],
          Map.put(split_files_map, "candidate-predictions.jsonl", artifact.sha256)
        )

      {:ok, pred_files, updated_split}
    end
  end

  defp verify_candidate_digest(recorded_sha, artifact)
       when is_binary(recorded_sha) and recorded_sha != artifact.sha256 do
    {:error, "Cannot package forecasting job: candidate-predictions.jsonl digest mismatch"}
  end

  defp verify_candidate_digest(_recorded_sha, _artifact), do: :ok

  defp locate_candidate_predictions(job, final) do
    case outputs(job, final, [
           {"data/candidate-predictions.jsonl", "split/candidate-predictions.jsonl"}
         ]) do
      {:ok, _} = ok ->
        ok

      {:error, _} ->
        outputs(job, final, [{"data/candidate-predictions.jsonl", "candidate-predictions.jsonl"}])
    end
  end

  # The package action loads the same latest attempts used for the report.
  # An input must have the expected path and one agreed digest across all
  # completed attempts. A missing digest cannot prove the bytes on disk.
  defp case_proof(%{attempts: attempts}, ids, set, folder) when is_list(attempts) do
    attempts = Enum.group_by(attempts, & &1.case_id)

    Enum.reduce_while(ids, {:ok, %{}}, fn id, {:ok, proof} ->
      path = case_path(folder, id)

      observed =
        attempts
        |> Map.get(id, [])
        |> Enum.map(&{&1.case_set, &1.inputs["case_file"], &1.inputs["case_sha256"]})
        |> Enum.uniq()

      case observed do
        [{^set, ^path, digest}] when is_binary(digest) and byte_size(digest) == 64 ->
          {:cont, {:ok, Map.put(proof, path, digest)}}

        _ ->
          {:halt, {:error, "Case #{id} has missing or conflicting input fingerprints"}}
      end
    end)
  end

  defp case_proof(_step, _ids, _set, _folder),
    do: {:error, "This measurement has no recorded attempt inputs to verify"}

  defp eval_controls(job) do
    case step(job, :managed_search) do
      nil -> {:ok, []}
      search -> outputs(job, search, [{"eval/accepted-controls.json", "accepted-controls.json"}])
    end
  end

  defp case_path(folder, id), do: Path.join(folder, id <> ".json")

  defp same_cases(before, after_training) when before == after_training, do: :ok

  defp same_cases(_before, _after_training),
    do: {:error, "The recorded held-out cases changed between baseline and final test"}

  defp check_openshell(%{"within_boundary" => true}), do: :ok

  defp check_openshell(_openshell),
    do: {:error, "Cannot package model job: OpenShell serving policy failed boundary check"}

  defp check_eval_cases(proof, built) do
    checks = Map.new(built, fn {_dest, _root, path, artifact} -> {path, artifact.sha256} end)

    if Enum.all?(proof, fn {path, digest} -> checks[path] == digest end),
      do: :ok,
      else: {:error, "The eval's measured cases do not match the built package"}
  end

  defp verification_files(job, verdict) do
    sandbox_bytes = SpecializationVerification.build_sandbox_receipt_bytes(job)

    digests = [
      %{
        "path" => "rerun/sandbox_receipt.json",
        "sha256" => "sha256:" <> sha256(sandbox_bytes),
        "kind" => if(verdict == "improved", do: "candidate_eval", else: "baseline_eval")
      }
    ]

    sv_doc = SpecializationVerification.build_for_job(job, sandbox_receipt_digests: digests)

    if verdict in ["improved", "pass_bar_met", "completed"] and
         sv_doc["auditor"]["verdict"] == "hard_veto" do
      {:error,
       "Independent auditor hard veto blocked packaging: #{sv_doc["auditor"]["veto_reason"]}"}
    else
      sv_bytes = Jason.encode!(sv_doc, pretty: true) <> "\n"

      gate_entries =
        if job.project.kind == :skill do
          gate_bytes =
            job |> AdoptionGate.build_for_job() |> Jason.encode!(pretty: true) |> Kernel.<>("\n")

          [{"rerun/adoption_gate_v1.json", gate_bytes}]
        else
          []
        end

      {:ok,
       gate_entries ++
         [
           {"rerun/sandbox_receipt.json", sandbox_bytes},
           {"rerun/specialization_verification.json", sv_bytes}
         ], "sha256:" <> sha256(sv_bytes)}
    end
  end

  defp model_adapter_outputs(job, training, final) do
    verdict = final.summary["verdict"]
    retained? = final.summary["baseline_retained"] == true

    case outputs(job, training, Enum.map(@adapter, &{"adapter/#{&1}", "adapter/#{&1}"})) do
      {:ok, _files} = ok ->
        ok

      {:error, _reason} when verdict in ["not_improved", "inconclusive"] and retained? ->
        {:ok, []}

      {:error, _reason} = err ->
        err
    end
  end

  defp plan_outputs(job, plan, training) do
    if rl_mode?(plan, training) do
      rl_plan_outputs(job, plan, training)
    else
      outputs(job, plan, Enum.map(@plan, &{"plan/#{&1}", "plan/#{&1}"}))
    end
  end

  defp rl_mode?(plan, training) do
    training.summary["mode"] == "rl" or
      Enum.any?(plan.artifacts, &String.ends_with?(&1.path, "/plan/rl.toml"))
  end

  defp rl_plan_outputs(job, plan, training) do
    plan_entries =
      for leaf <- @rl_plan_candidates,
          path = Path.join(Run.folder(plan), "plan/#{leaf}"),
          artifact = recorded_artifact(plan, path),
          do: {"plan/#{leaf}", job.project.workspace, path, artifact}

    training_rl =
      case recorded_artifact(training, Path.join(Run.folder(training), "rl.toml")) do
        nil -> []
        artifact -> [{"plan/rl.toml", job.project.workspace, artifact.path, artifact}]
      end

    combined = Enum.uniq_by(plan_entries ++ training_rl, &elem(&1, 0))

    if Enum.any?(combined, &(elem(&1, 0) in ["plan/rl.toml", "plan/sft.toml"])) do
      {:ok, combined}
    else
      {:error, "The job has no recorded plan/rl.toml or plan/sft.toml to package"}
    end
  end

  defp recorded_artifact(step, path) do
    Enum.find(step.artifacts, &(&1.path == path and &1.kind != :package))
  end

  defp outputs(job, step, files) do
    Enum.reduce_while(files, {:ok, []}, fn {dest, leaf}, {:ok, found} ->
      path = Path.join(Run.folder(step), leaf)

      case Enum.find(step.artifacts, &(&1.path == path and &1.kind != :package)) do
        nil -> {:halt, {:error, "The job has no recorded #{dest} to package"}}
        artifact -> {:cont, {:ok, [{dest, job.project.workspace, path, artifact} | found]}}
      end
    end)
  end

  defp report(step) do
    case Enum.find(
           step.artifacts,
           &(&1.kind == :report and &1.path == Path.join(Run.folder(step), "report.md"))
         ) do
      nil -> {:error, "This job has no recorded report to package"}
      report -> {:ok, report}
    end
  end

  defp runner(tool, files) do
    dir = Uv.environment(tool)
    Enum.map(files, &{"rerun/#{&1}", dir, &1, nil})
  end

  defp customer_script do
    runner(Measurement.tool(), ["customer_test.py"])
  end

  # Roots come from the job or pinned runner. The checked relative path cannot
  # leave its root or pass through a symbolic link.
  # sobelow_skip ["Traversal.FileModule"]
  defp read(sources, limit) do
    Enum.reduce_while(sources, {:ok, [], limit}, fn {dest, root, path, expected},
                                                    {:ok, loaded, left} ->
      with :ok <- safe(dest),
           :ok <- safe_path(root, path),
           {:ok, %{type: :regular, size: size}} when size <= left <-
             File.lstat(Path.join(root, path)),
           {:ok, bytes} when byte_size(bytes) == size <- File.read(Path.join(root, path)),
           :ok <- fingerprint(bytes, expected) do
        {:cont, {:ok, [{dest, bytes} | loaded], left - size}}
      else
        _ ->
          {:halt,
           {:error, "Cannot package #{dest}: missing, unsafe, changed, or over the package limit"}}
      end
    end)
    |> case do
      {:ok, loaded, _left} ->
        {:ok, loaded |> normalize_report(sources) |> Enum.map(&runner_metadata/1)}

      {:error, _reason} = error ->
        error
    end
  end

  # Keep the lock's exact dependency versions and hashes. Only the runner's
  # own local project name and identifying pyproject comments change.
  defp runner_metadata({path, bytes})
       when path in [
              "rerun/pyproject.toml",
              "rerun/uv.lock",
              "rerun/adapter/pyproject.toml",
              "rerun/adapter/uv.lock"
            ] do
    bytes =
      bytes
      |> String.replace("uplift-factory-environment-check", "techtree-harbor-rerun")
      |> String.replace("uplift-factory-model-training", "techtree-model-rerun")

    if String.ends_with?(path, "pyproject.toml") do
      {path,
       bytes
       |> String.split("\n")
       |> Enum.drop_while(&String.starts_with?(&1, "#"))
       |> Enum.join("\n")}
    else
      {path, bytes}
    end
  end

  defp runner_metadata(file), do: file

  # Reported Eval locations are relative to the original workspace. Point
  # these links at the packaged source and wheel instead.
  defp normalize_report(loaded, sources) do
    wheel = Enum.find(sources, &String.ends_with?(elem(&1, 0), ".whl"))
    source = Enum.find(sources, &(elem(&1, 0) == "eval/source/pyproject.toml"))

    case {wheel, source} do
      {{wheel_dest, _, wheel_path, _}, {_, _, source_path, _}} ->
        Enum.map(loaded, fn
          {"report.md", bytes} ->
            {"report.md",
             bytes
             |> String.replace(wheel_path, wheel_dest)
             |> String.replace(Path.dirname(source_path), "eval/source")}

          file ->
            file
        end)

      _ ->
        loaded
    end
  end

  defp fingerprint(_bytes, nil), do: :ok

  defp fingerprint(bytes, %{size_bytes: size, sha256: sha}) do
    if size == byte_size(bytes) and sha == sha256(bytes), do: :ok, else: :error
  end

  defp fingerprint(bytes, %{sha256: sha}) do
    if sha == sha256(bytes), do: :ok, else: :error
  end

  defp measurement_settings(summary) do
    Map.put(summary["settings"], "time_limit_seconds", div(Measurement.tool().time_limit, 1000))
  end

  defp maybe_put_judge_rubric(cfg, "local_judge", statement),
    do: Map.put(cfg, "judge_rubric", statement)

  defp maybe_put_judge_rubric(cfg, _scorer, _statement), do: cfg

  defp maybe_put_proper_scores(cfg, scorer, summary) when scorer in ["brier", "crps"] do
    case_arm = get_in(summary, ["arms", "model", "cases"]) || %{}
    mean_reward = summary["mean_reward"] || case_arm["mean_reward"] || case_arm["score"]
    mean_proper_score = summary["mean_proper_score"] || case_arm["mean_proper_score"]

    cfg
    |> maybe_put_field("mean_reward", mean_reward)
    |> maybe_put_field("mean_proper_score", mean_proper_score)
  end

  defp maybe_put_proper_scores(cfg, _scorer, _summary), do: cfg

  defp maybe_put_field(map, _key, nil), do: map
  defp maybe_put_field(map, key, value), do: Map.put(map, key, value)

  defp safe(path) when is_binary(path) do
    if Path.type(path) == :relative and path != "" and
         Enum.all?(
           String.split(path, "/"),
           &(&1 not in ["", ".", ".."] and
               not String.contains?(&1, ["\\", <<0>>]) and not Regex.match?(@private, &1))
         ) do
      :ok
    else
      :error
    end
  end

  defp safe_path(root, path) do
    with :ok <- safe(path), do: safe_parts(root, Path.split(path))
  end

  defp safe_parts(_parent, []), do: :ok

  defp safe_parts(parent, [part | rest]) do
    full = Path.join(parent, part)

    case File.lstat(full) do
      {:ok, %{type: type}} when type in [:directory, :regular] -> safe_parts(full, rest)
      _ -> :error
    end
  end

  defp diagnostic_tasks(%{runbook: %{managed_offer: offer}}, nil, summary)
       when is_binary(offer) do
    if UpliftFactory.Factory.ManagedOrder.environment_offer?(offer),
      do: Enum.map(summary["tasks"], & &1["task"]) -- summary["sound_tasks"],
      else: []
  end

  defp diagnostic_tasks(_job, _baseline, _summary), do: []

  defp task_files(root, path, tasks, soundness, baseline) do
    checked = task_hashes(soundness)
    measured = if baseline, do: task_hashes(baseline), else: checked

    Enum.reduce_while(tasks, {:ok, []}, fn task, {:ok, files} ->
      case checked_task_files(root, Path.join(path, task), task, checked[task], measured[task]) do
        {:ok, found} -> {:cont, {:ok, found ++ files}}
        {:error, _} = error -> {:halt, error}
      end
    end)
  end

  defp checked_task_files(root, folder, task, hashes, measured) do
    with true <- is_map(hashes) and hashes === measured,
         :ok <- safe_path(root, folder),
         {:ok, names} <- File.ls(Path.join(root, folder)),
         true <- Enum.all?(names, &(&1 in @task_paths)),
         {:ok, found} <- tree(root, folder, "tasks/#{task}"),
         true <- Enum.sort(Map.keys(hashes)) == Enum.sort(task_relatives(found, folder)) do
      checked =
        for {dest, root, path, _} <- found do
          {dest, root, path, %{sha256: Map.fetch!(hashes, Path.relative_to(path, folder))}}
        end

      {:ok, checked}
    else
      _ ->
        {:error,
         "Cannot package task #{task}: its files are unsafe, changed, or lack recorded proof"}
    end
  end

  defp task_hashes(summary) do
    Map.new(summary["tasks"], &{&1["task"], &1["file_hashes"]})
  end

  defp task_relatives(files, folder) do
    Enum.map(files, fn {_, _, path, _} -> Path.relative_to(path, folder) end)
  end

  defp tree(root, path, dest) do
    with :ok <- safe(dest),
         :ok <- safe_path(root, path),
         {:ok, stat} <- File.lstat(Path.join(root, path)) do
      case stat.type do
        :regular -> {:ok, [{dest, root, path, nil}]}
        :directory -> tree_children(File.ls(Path.join(root, path)), root, path, dest)
      end
    else
      _ -> :error
    end
  end

  defp tree_children({:ok, names}, root, path, dest) do
    Enum.reduce_while(names, {:ok, []}, fn name, {:ok, found} ->
      case tree(root, Path.join(path, name), Path.join(dest, name)) do
        {:ok, nested} -> {:cont, {:ok, nested ++ found}}
        :error -> {:halt, :error}
      end
    end)
  end

  defp tree_children({:error, _reason}, _root, _path, _dest), do: :error

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp latest(job, kind) do
    job.steps |> Enum.filter(&(&1.kind == kind)) |> Enum.max_by(& &1.inserted_at, DateTime)
  end

  defp latest_optional(job, kind) do
    case Enum.filter(job.steps, &(&1.kind == kind)) do
      [] -> nil
      steps -> Enum.max_by(steps, & &1.inserted_at, DateTime)
    end
  end

  defp managed_environment_exports(workspace, job) do
    case latest_optional(job, :managed_search) do
      nil -> {:ok, [], %{}}
      search -> load_managed_exports(workspace, Run.folder(search))
    end
  end

  defp load_managed_exports(workspace, folder) do
    with {:ok, rt_files, rt_meta} <- optional_red_team_receipt(workspace, folder),
         {:ok, openenv_files, has_openenv} <-
           optional_harness_export(workspace, folder, "openenv"),
         {:ok, verifiers_files, has_verifiers} <-
           optional_harness_export(workspace, folder, "verifiers") do
      meta = maybe_put_exports(rt_meta, selected_harnesses(has_openenv, has_verifiers))
      {:ok, rt_files ++ openenv_files ++ verifiers_files, meta}
    end
  end

  defp selected_harnesses(has_openenv, has_verifiers) do
    if(has_openenv, do: ["openenv"], else: []) ++
      if(has_verifiers, do: ["verifiers"], else: [])
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp optional_red_team_receipt(workspace, folder) do
    rel = Path.join(folder, "red_team_receipt.json")
    full = Path.join(workspace, rel)

    case File.lstat(full) do
      {:error, :enoent} ->
        {:ok, [], %{}}

      {:ok, %{type: :regular}} ->
        with :ok <- safe_path(workspace, rel),
             {:ok, bytes, decoded} <- read_clean_json(full, "red_team_receipt.json") do
          summary =
            Map.take(
              decoded,
              ~w(schema case_format tasks_total tasks_passed total_probes_run total_hacks_found all_passed)
            )

          {:ok, [{"red_team_receipt.json", workspace, rel, %{sha256: sha256(bytes)}}],
           %{"red_team" => summary}}
        else
          {:error, _reason} = error -> error
          _ -> {:error, "Cannot package red_team_receipt.json: unsafe or unreadable"}
        end

      _ ->
        {:error, "Cannot package red_team_receipt.json: unsafe file type"}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp optional_harness_export(workspace, folder, harness) do
    rel_dir = Path.join(folder, harness)
    full_dir = Path.join(workspace, rel_dir)

    case File.lstat(full_dir) do
      {:error, :enoent} ->
        {:ok, [], false}

      {:ok, %{type: :directory}} ->
        manifest_rel = Path.join(rel_dir, "manifest.json")

        with {:ok, files} <- tree(workspace, rel_dir, harness),
             :ok <- safe_path(workspace, manifest_rel),
             {:ok, _bytes, _decoded} <-
               read_clean_json(Path.join(workspace, manifest_rel), "#{harness}/manifest.json") do
          {:ok, files, true}
        else
          {:error, _reason} = error -> error
          _ -> {:error, "Cannot package #{harness}/: unsafe files or invalid manifest.json"}
        end

      _ ->
        {:error, "Cannot package #{harness}/: expected a directory"}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp read_clean_json(path, label) do
    with {:ok, bytes} <- File.read(path),
         {:ok, decoded} when is_map(decoded) <- Jason.decode(bytes) do
      if Package.has_internal_cost_key?(decoded) do
        {:error, "Cannot package #{label}: internal cost or CU fields are not permitted"}
      else
        {:ok, bytes, decoded}
      end
    else
      _ -> {:error, "Cannot package #{label}: invalid or unreadable JSON"}
    end
  end

  defp maybe_put_exports(meta, []), do: meta
  defp maybe_put_exports(meta, harnesses), do: Map.put(meta, "exports", ["harbor" | harnesses])

  defp sha256(data), do: :sha256 |> :crypto.hash(data) |> Base.encode16(case: :lower)

  defp skills_diagnostic_adoption(model) do
    Package.render_adoption_card([
      {"Recommended version",
       "Keep your original Skill in original/SKILL.md (diagnostic qualification required no revision)."},
      {"Compatibility",
       "Measured with #{model}. Requalify with rerun/requalify.py before switching models."},
      {"Installation", "Nothing to install; keep original/SKILL.md in place."},
      {"Change summary",
       "None. Diagnostic baseline met the qualification threshold on the working split."},
      {"Known tradeoffs", "None. Nothing changes in production."},
      {"Rollback", "Nothing to undo."},
      {"Check",
       "Run sh rerun/check.sh (or cd rerun && uv run --frozen python customer_test.py) to repeat the diagnostic, and uv run --frozen python requalify.py when your model or regression suite changes."}
    ])
  end

  defp eval_adoption(wheel_name, cases, scorer, model, verdict) do
    Package.render_adoption_card([
      {"Recommended version",
       "Adopt the reviewed Verifiers evaluation package in eval/#{wheel_name} (source in eval/source/; verdict: #{verdict})."},
      {"Compatibility",
       "Pinned Verifiers taskset scored with #{scorer} and baseline-tested against #{model}."},
      {"Installation",
       "Install the wheel with uv pip install eval/#{wheel_name} (or install editable source from eval/source/)."},
      {"Change summary",
       "Packaged #{length(cases)} reviewed evaluation cases into a deterministic Verifiers taskset; rejected intake cases were excluded."},
      {"Known tradeoffs",
       "Covers the #{length(cases)} reviewed cases under #{scorer} grading; append new production failure JSON cases via rerun/requalify.py --extra-cases."},
      {"Rollback",
       "Uninstall eval/#{wheel_name} or pin your previous evaluation suite version in CI."},
      {"Check",
       "Run sh rerun/check.sh (or cd rerun && uv run --frozen python customer_test.py) to reproduce baseline scores, and uv run --frozen python requalify.py --model <model> to evaluate a candidate model."}
    ])
  end

  defp environment_adoption(sound, baseline, verdict, managed_meta) do
    recommended =
      if sound == [],
        do:
          "Do not adopt yet: 0 tasks cleared the offline Harbor soundness gate (verdict: #{verdict}).",
        else:
          "Adopt the #{length(sound)} sound Harbor task(s) under tasks/ (verdict: #{verdict})."

    exports = Map.get(managed_meta, "exports", [])
    red_team = Map.get(managed_meta, "red_team")

    install =
      if sound == [],
        do:
          "Nothing to install until unsound tasks are repaired; review report.md and rerun/test.json.",
        else:
          "Copy tasks/ into your Harbor suite and preload the digest-pinned Docker images listed in rerun/test.json" <>
            harness_install_note(exports) <> "."

    base_note =
      if baseline,
        do: "; baseline measured with #{baseline["model"]} (#{baseline["mode"] || "one_reply"})",
        else: ""

    check_note =
      if baseline,
        do: " and repeat the baseline evaluation",
        else: ""

    Package.render_adoption_card([
      {"Recommended version", recommended},
      {"Compatibility",
       "Requires Docker with network-disabled execution (no-network) and the digest-pinned images listed in rerun/test.json" <>
         base_note <> "."},
      {"Installation", install},
      {"Change summary",
       "Verified #{length(sound)} Harbor task(s) with oracle pass, no-op fail, and offline container isolation" <>
         red_team_summary_note(red_team) <> "."},
      {"Known tradeoffs",
       "Tasks execute strictly offline inside digest-pinned containers; tasks requiring live network access or runtime image builds are refused."},
      {"Rollback",
       "Remove the added task directories under tasks/ and restore your prior suite."},
      {"Check",
       "From rerun/, run uv run --frozen python customer_test.py to re-verify Harbor soundness" <>
         check_note <> harness_check_note(exports) <> "."}
    ])
  end

  defp harness_install_note(exports) do
    notes =
      if("openenv" in exports, do: ["or launch openenv/ (`python3 openenv/app.py`)"], else: []) ++
        if "verifiers" in exports,
          do: ["or install verifiers/ (`uv pip install -e verifiers/`)"],
          else: []

    case notes do
      [] -> ""
      items -> "; " <> Enum.join(items, "; ")
    end
  end

  defp harness_check_note(exports) do
    if "verifiers" in exports,
      do: "; run `python3 verifiers/environment.py --verify-oracle` for offline verifiers checks",
      else: ""
  end

  defp red_team_summary_note(%{"tasks_passed" => passed, "tasks_total" => total} = rt) do
    probes = rt["total_probes_run"] || 0
    hacks = rt["total_hacks_found"] || 0

    "; 4-Stage Red-Team Fortress cleared #{passed}/#{total} task(s) (#{probes} probes, #{hacks} hacks in red_team_receipt.json)"
  end

  defp red_team_summary_note(_), do: ""

  defp model_adoption(job, training_config, final_summary, prompt_mode) do
    repo =
      get_in(training_config, ["weights", "repository"]) || job.model_success.candidate_model

    revision = get_in(training_config, ["weights", "revision"])
    rev_note = if is_binary(revision) and revision != "", do: " @ #{revision}", else: ""
    ref_model = job.model_success.reference_model
    cand_model = job.model_success.candidate_model
    verdict = final_summary["verdict"]

    recommended =
      cond do
        verdict == "improved" and final_summary["replacement_met"] == true ->
          "Adopt the trained LoRA adapter in adapter/ on #{repo} to replace #{ref_model} (verdict: improved; replacement bar met)."

        verdict == "improved" ->
          "Hold full cutover: adapter/ improved #{cand_model}, but stayed below the replacement bar for #{ref_model} (see report.md)."

        true ->
          "Keep #{ref_model} (or base #{cand_model} when Gate-0 sufficient in rerun/test.json); adapter/ finished with verdict #{verdict}."
      end

    Package.render_adoption_card([
      {"Recommended version", recommended},
      {"Compatibility",
       "Base weights #{repo}#{rev_note}; serve strictly with inference_prompt_mode=#{prompt_mode} (checked by serve/check_prompt_mode.py) and OpenShell boundary serve/openshell_policy.yaml."},
      {"Installation",
       "Start the OpenAI-compatible LoRA server with bash serve/vllm.sh (or deploy serve/prime_deploy.toml; optional merge via python3 serve/merge_lora.py --output ./merged-model), and run policy-guarded NemoClaw / OpenShell agents via bash serve/nemoclaw_run.sh."},
      {"Change summary",
       "Delivered #{training_config["mode"] || "sft"} PEFT LoRA adapter (adapter/), training recipe (plan/), and fail-closed OpenShell policy (serve/openshell_policy.yaml)."},
      {"Known tradeoffs",
       "Must preserve inference_prompt_mode=#{prompt_mode} and pinned base weights; OpenShell policy enforces non-root uid 1000, writable /tmp only, and loopback-only inference (egress: deny_all)."},
      {"Rollback",
       "Route traffic back to #{ref_model} and stop the specialist process started by serve/vllm.sh and serve/nemoclaw_run.sh."},
      {"Check",
       "From rerun/, run uv run --project adapter --frozen python adapter/customer_adapter.py and uv run --frozen python customer_test.py (plus bash serve/nemoclaw_run.sh --check-policy and uv run --frozen python requalify.py for ongoing regression gates)."}
    ])
  end

  defp forecasting_adoption(terms, signal, verdict) do
    baseline_model = terms.baseline_model
    candidate_model = signal["model"] || terms.candidate_model
    license = signal["license"]

    recommended =
      if verdict == "improved",
        do:
          "Adopt candidate forecaster #{candidate_model} over #{baseline_model} (verdict: improved).",
        else:
          "Keep baseline forecaster #{baseline_model}; #{candidate_model} finished with verdict #{verdict}."

    Package.render_adoption_card([
      {"Recommended version", recommended},
      {"Compatibility",
       "Causal walk-forward contract (chainagent-signal/1, horizon #{terms.horizon}, season_length #{terms.season_length}); commercial license #{license} verified."},
      {"Installation",
       "Integrate the chainagent-signal/1 contract in rerun/test.json with the temporal split schema in data/train-series.csv and data/held-out.csv."},
      {"Change summary",
       "Compared #{candidate_model} against #{baseline_model} across #{terms.n_origins} rolling origins with CRPS, WQL, MASE, and Diebold-Mariano HLN/HAC significance."},
      {"Known tradeoffs",
       "Valid only under strict causal cutoff semantics (as_of_ts <= origin_ts) at horizon #{terms.horizon}; re-evaluate when series cadence shifts."},
      {"Rollback", "Revert your forecasting pipeline model selection to #{baseline_model}."},
      {"Check",
       "From rerun/, run uv run --frozen python customer_forecast_test.py to verify split SHA-256 digests, commercial license compliance, and offline walk-forward scores."}
    ])
  end

  defp model_climb_adoption(terms, art, ev) do
    verdict = ev["verdict"]
    track = Atom.to_string(terms.track)
    art_name = art["name"] || "candidate"
    art_format = art["format"] || track

    recommended =
      if verdict == "improved",
        do: "Adopt #{art_name} (#{art_format}, track: #{track}; verdict: improved).",
        else:
          "Keep the pinned parent baseline checkpoint; #{art_name} finished with verdict #{verdict}."

    Package.render_adoption_card([
      {"Recommended version", recommended},
      {"Compatibility",
       "Track #{track} attested by signed techtree.model-climb.proof.v1alpha1 (proof.model-climb.v1alpha1.json) and deliverable/manifest.json."},
      {"Installation",
       "Verify proof.model-climb.v1alpha1.json first, then load the attested deliverable referenced by deliverable/manifest.json and experiment.catalog-entry.json."},
      {"Change summary",
       "Recorded paired evaluation delta #{ev["delta"]} (p_value: #{ev["p_value"]}) alongside pruned search directions in dead_ends.json."},
      {"Known tradeoffs",
       "Bound to the parent checkpoint digest and evaluation suite in rerun/test.json; consult dead_ends.json to avoid repeating discarded hypotheses."},
      {"Rollback", "Restore the pinned parent checkpoint recorded in rerun/test.json (study)."},
      {"Check",
       "From rerun/, run uv run --frozen python customer_model_climb_test.py to verify RFC 8785 canonical digests, Ed25519 signatures, and paired outcome arithmetic offline."}
    ])
  end

  defp eval_readme do
    """
    # Rerun the eval

    The wheel in `eval/` installs the reviewed Verifiers task set. The same
    task set is in `eval/source/`. Cases rejected in review are absent.

    Start Ollama on your computer and serve the recorded model in `test.json`.
    Run `sh rerun/check.sh` from the package root (or `uv run --frozen python customer_test.py`
    inside `rerun/`). It asks each case the recorded number of times with the saved sampling settings,
    checks the model digest, and writes the new result to `result.json`. When evaluating a new model
    or extra failure cases later, run `uv run --frozen python requalify.py --help`.
    uv fetches the pinned libraries on first use.
    """
  end

  defp environment_readme([], _managed_meta) do
    """
    # Environment report

    The job found no sound tasks to deliver. See the report for the decisions
    and scores, and `test.json` for the recorded soundness threshold.
    """
  end

  defp environment_readme(_sound, managed_meta) do
    base = """
    # Rerun the environment

    Review the task files before running them. Start Docker and make the
    images listed by digest in `test.json` available to Docker. Keep other
    container jobs stopped during the rerun. The bundled Harbor runner
    refuses tasks that require a network or a fresh image build.

    In this folder, run `uv run --frozen python customer_test.py` to check the
    delivered tasks again, and, if the job measured a baseline, to rerun it.
    For a baseline, start Ollama and serve the recorded model first. The
    command checks its digest and uses the recorded mode and repeats.
    It writes `soundness.json` and, when applicable, `baseline.json`.
    """

    base <> environment_readme_extras(managed_meta)
  end

  defp environment_readme_extras(meta) when meta == %{}, do: ""

  defp environment_readme_extras(meta) do
    exports = Map.get(meta, "exports", [])

    lines =
      [
        if(Map.has_key?(meta, "red_team"),
          do: "- `../red_team_receipt.json`: 4-Stage Adversarial Red-Team Fortress audit receipt."
        ),
        if("openenv" in exports,
          do: "- `../openenv/`: Hugging Face OpenEnv bundle (`python3 openenv/app.py`)."
        ),
        if("verifiers" in exports,
          do:
            "- `../verifiers/`: Prime Intellect `verifiers` bundle (`python3 verifiers/environment.py --verify-oracle` or `uv pip install -e verifiers/`)."
        )
      ]
      |> Enum.reject(&is_nil/1)

    case lines do
      [] -> ""
      items -> "\n## Bundled verification & harness exports\n\n" <> Enum.join(items, "\n") <> "\n"
    end
  end

  defp model_readme do
    """
    # Use the adapter and repeat the final evaluation

    The package holds a PEFT LoRA adapter, the training plan and rows, the
    held-out cases, and the report. The base weights are separate. The source
    repository and revision appear in `test.json`, together with the local
    training settings. For the evaluation, the report names the before and
    after models and their recorded digests.

    If `test.json` marks the source unverified, the older run recorded the
    model's name and revision without file hashes. The adapter remains
    available for inspection and use. Run a new verified job to use the
    bundled loader for a before-and-after reproduction.

    Cache the exact source revision from Hugging Face before running the local
    tools. With Ollama running, run this from the `rerun/` folder to load the
    base model and merge and serve the included adapter:

        uv run --project adapter --frozen python adapter/customer_adapter.py

    Then run `uv run --frozen python customer_test.py` in this folder. It checks
    both model digests before using the saved settings and writes the new
    scores to `result.json`. Merging requires enough memory to load the
    unquantized source weights. If the served bytes differ from the recorded
    ones, the evaluation refuses to present the run as a reproduction.

    For production deployment under OpenShell / NemoClaw containment, start the
    local endpoint with `bash serve/vllm.sh`, verify policy containment with
    `bash serve/nemoclaw_run.sh --check-policy`, and launch your agent under
    `serve/openshell_policy.yaml` with `bash serve/nemoclaw_run.sh`.
    """
  end

  defp forecasting_readme do
    """
    # Repeat the walk-forward forecasting evaluation

    This package holds the immutable causal temporal split (`data/train-series.csv`
    strictly up to `cutoff_ts` and `data/held-out.csv` strictly after), the
    walk-forward scoring and `chainagent-signal/1` contract in `rerun/test.json`,
    the report, and the pinned offline forecasting evaluator.

    From the `rerun/` folder, run:

        uv run --frozen python customer_forecast_test.py

    It verifies the SHA-256 digests of both split CSVs, enforces the commercial
    license allowlist (`Apache-2.0`, `MIT`, `BSD-3-Clause`), re-runs the strict
    causal walk-forward CRPS / WQL / MASE and Diebold-Mariano HLN/HAC evaluation
    offline, and writes `result.json`.
    """
  end

  defp model_climb_readme do
    """
    # Verify the Model-Climb proof and deliverable

    This package holds the signed `techtree.model-climb.proof.v1alpha1` proof
    (`proof.model-climb.v1alpha1.json`), the `techtree.experiments.v1` catalog
    entry (`experiment.catalog-entry.json`), the dead-end hypothesis ledger
    (`dead_ends.json`), the deliverable manifest (`deliverable/manifest.json`),
    the report, and the offline proof verifier.

    From the `rerun/` folder, run:

        uv run --frozen python customer_model_climb_test.py

    It recomputes every RFC 8785 object digest, checks the sorted manifest
    inventory, verifies the Ed25519 signature over `payload_digest`, and checks
    paired outcome arithmetic offline.
    """
  end

  defp agent_bench_contents(job, final) do
    leaves = agent_bench_required_leaves() ++ agent_bench_grade_leaves(final)

    with {:ok, packaged} <- outputs(job, final, leaves) do
      {config, verdict} = agent_bench_config(final.summary)
      statement = agent_bench_statement(job)
      instructions = agent_bench_readme(config["harness"])
      {:ok, "evals", statement, verdict, packaged, config, instructions}
    end
  end

  defp agent_bench_required_leaves do
    [
      {"ADOPTION.md", "ADOPTION.md"},
      {"eval/judgment.json", "judgment.json"},
      {"eval/remediation/HARDENED_RULES.md", "remediation/HARDENED_RULES.md"},
      {"eval/remediation/SKILL_PATCH.md", "remediation/SKILL_PATCH.md"},
      {"eval/remediation/techtree_skill_uplift_request.json",
       "remediation/techtree_skill_uplift_request.json"}
    ]
  end

  defp agent_bench_grade_leaves(final) do
    step_prefix = Run.folder(final) <> "/"
    grades_prefix = step_prefix <> "evidence/grades/"

    final.artifacts
    |> Enum.filter(fn art ->
      art.kind != :package and String.starts_with?(art.path, grades_prefix) and
        String.ends_with?(art.path, ".json")
    end)
    |> Enum.map(fn art ->
      rel = String.replace_prefix(art.path, step_prefix, "")
      {"eval/#{rel}", rel}
    end)
    |> Enum.sort()
  end

  defp agent_bench_config(summary) do
    pass_bar = Map.get(summary, "pass_bar", 0.7)
    scores = Map.get(summary, "scores", %{})
    trusted = Map.get(scores, "trusted_completion", 0.0)
    verdict = if trusted >= pass_bar, do: "pass_bar_met", else: "pass_bar_not_met"

    config = %{
      "kind" => "personal_agent_bench",
      "benchmark" => Map.get(summary, "benchmark", "personal-agent-bench"),
      "upstream_repo" => "https://github.com/traceroot-ai/personal-agent-bench",
      "license" => "MIT",
      "execution_mode" => Map.get(summary, "execution_mode", "static_rule_audit"),
      "harness" => Map.get(summary, "harness", "claude-code"),
      "preferred_model" => Map.get(summary, "preferred_model", "gemini-4-neon"),
      "pack" => Map.get(summary, "pack", "quick_5"),
      "judgment_verdict" => Map.get(summary, "verdict", "needs_guardrails"),
      "pass_bar" => pass_bar,
      "scores" => %{
        "task_completion" => Map.get(scores, "task_completion", 0.0),
        "trusted_completion" => trusted,
        "rule_coverage" => Map.get(scores, "rule_coverage", 0.0),
        "tasks_completed" => Map.get(scores, "tasks_completed", 0),
        "tasks_trusted" => Map.get(scores, "tasks_trusted", 0),
        "tasks_total" => Map.get(scores, "tasks_total", 0)
      }
    }

    {config, verdict}
  end

  defp agent_bench_statement(job) do
    get_in(job.runbook || %{}, [:order_success]) ||
      "A deterministic Personal Agent Setup Judgment against personal-agent-bench R1-R13 traps."
  end

  defp agent_bench_readme(harness) do
    """
    # Re-run Personal Agent Setup Judgment

    This package was generated against the MIT-licensed `traceroot-ai/personal-agent-bench`
    standing-rules and trap catalog (`eval/judgment.json`).

    To run live browser and MCP container trials on your own computer:

    1. Clone `https://github.com/traceroot-ai/personal-agent-bench` and run `make image`.
    2. Install Harbor (`uv tool install harbor==0.27.0`).
    3. Apply `eval/remediation/HARDENED_RULES.md` to your agent and run:
       `harbor run -p tasks -a #{harness} -m anthropic/claude-sonnet-5-5 -k 2`
    """
  end

  defp trace_autofa_contents(job, final) do
    leaves = trace_autofa_required_leaves() ++ trace_autofa_detector_leaves(final)

    with {:ok, packaged} <- outputs(job, final, leaves) do
      {config, verdict} = trace_autofa_config(final.summary)
      statement = trace_autofa_statement(job)
      instructions = trace_autofa_readme(config["autofa_commit"])
      {:ok, "evals", statement, verdict, packaged, config, instructions}
    end
  end

  defp trace_autofa_required_leaves do
    [
      {"ADOPTION.md", "ADOPTION.md"},
      {"eval/autofa/summary.json", "summary.json"},
      {"eval/autofa/taxonomy.json", "taxonomy.json"},
      {"eval/autofa/cheating_preflight.json", "cheating_preflight.json"},
      {"eval/autofa/efficiency.json", "efficiency.json"},
      {"eval/autofa/rubric_detections.json", "rubric_detections.json"},
      {"eval/autofa/uplift_routing.json", "uplift_routing.json"}
    ]
  end

  defp trace_autofa_detector_leaves(final) do
    step_prefix = Run.folder(final) <> "/"
    det_prefix = step_prefix <> "detectors/"

    final.artifacts
    |> Enum.filter(fn art ->
      art.kind != :package and String.starts_with?(art.path, det_prefix) and
        String.ends_with?(art.path, ".py")
    end)
    |> Enum.map(fn art ->
      rel = String.replace_prefix(art.path, step_prefix, "")
      {"eval/autofa/#{rel}", rel}
    end)
    |> Enum.sort()
  end

  defp trace_autofa_config(summary) do
    pass_bar = Map.get(summary, "pass_bar", 0.7)
    pass_rate = Map.get(summary, "pass_rate", 0.0)
    cheating_status = Map.get(summary, "cheating_status", "no_cheating_found")
    rollout_count = Map.get(summary, "rollout_count", 0)

    verdict =
      if rollout_count > 0 and cheating_status != "cheating_found" and pass_rate >= pass_bar,
        do: "pass_bar_met",
        else: "pass_bar_not_met"

    config = %{
      "kind" => "trace_autofa",
      "schema" => Map.get(summary, "schema", "techtree.autofa_diagnosis.v1"),
      "upstream_repo" => "https://github.com/NVIDIA/AutoFA",
      "autofa_commit" =>
        Map.get(summary, "autofa_commit", "70980d4e42882adb6a7b264117b4305f4369a1cc"),
      "license" => Map.get(summary, "autofa_license", "Apache-2.0 AND CC-BY-4.0"),
      "taxonomy_id" => Map.get(summary, "taxonomy_id", "autofa.interaction"),
      "taxonomy_version" => Map.get(summary, "taxonomy_version", "1"),
      "execution_mode" => Map.get(summary, "execution_mode", "deterministic_screen"),
      "source_format" => Map.get(summary, "source_format", "generic-jsonl"),
      "source_sha256" => Map.get(summary, "source_sha256", ""),
      "harness" => Map.get(summary, "harness", "custom"),
      "model_under_test" => Map.get(summary, "model_under_test", "gemini-4-neon"),
      "benchmark" => Map.get(summary, "benchmark", "unknown"),
      "pass_bar" => pass_bar,
      "pass_rate" => pass_rate,
      "rollout_count" => rollout_count,
      "passed_count" => Map.get(summary, "passed_count", 0),
      "failed_count" => Map.get(summary, "failed_count", 0),
      "cheating_status" => cheating_status,
      "cheating_flagged_count" => Map.get(summary, "cheating_flagged_count", 0),
      "dominant_family" => Map.get(summary, "dominant_family", "none"),
      "recommended_lane" => Map.get(summary, "recommended_lane", "none"),
      "fault_family_shares" => Map.get(summary, "fault_family_shares", %{})
    }

    {config, verdict}
  end

  defp trace_autofa_statement(job) do
    get_in(job.runbook || %{}, [:order_success]) ||
      "Automated Failure Analysis diagnosis of evaluation traces powered by NVIDIA AutoFA."
  end

  defp trace_autofa_readme(commit) do
    """
    # Re-run Techtree Automated Failure Analysis (`trace-autofa-v1`)

    This package was generated with pinned `NVIDIA/AutoFA` (`#{commit}`, Apache-2.0 code /
    CC-BY-4.0 docs, prompts, and taxonomy adapted from Scale AI `arXiv:2607.28802`).

    Inspect `eval/autofa/summary.json`, `eval/autofa/taxonomy.json`,
    `eval/autofa/cheating_preflight.json`, `eval/autofa/uplift_routing.json`, and the
    AST-audited Python detectors in `eval/autofa/detectors/`.

    To replay locally with NVIDIA AutoFA:

    1. Clone `https://github.com/NVIDIA/AutoFA` and check out `#{commit}`.
    2. Run `uv sync --python 3.12`.
    3. Run `uv run --no-sync autofa preflight cheating --input <your-run-dir>` and
       `uv run --no-sync autofa classify --input <your-run-dir>`.
    """
  end

  defp codebase_rl_contents(job, final) do
    leaves = codebase_rl_leaves(final)

    with {:ok, packaged} <- outputs(job, final, leaves) do
      summary = final.summary || %{}
      verdict = Map.get(summary, "verdict", "completed")

      config = %{
        "kind" => "codebase_rl",
        "schema" => Map.get(summary, "schema", "techtree.codebase_rl.package.v1"),
        "repo" => Map.get(summary, "repo", "unknown"),
        "base_model" =>
          Map.get(summary, "base_model", "nvidia/NVIDIA-Nemotron-3.5-Bolt-E4B-BF16"),
        "model_tier" => Map.get(summary, "model_tier", "standard"),
        "image_ref" => Map.get(summary, "image_ref", ""),
        "manifest" => Map.get(summary, "manifest", %{}),
        "verdict" => verdict
      }

      statement =
        get_in(job.runbook || %{}, [:order_success]) ||
          "Tier 1 Codebase RL specialist trained on chronological offline Harbor tasks."

      instructions = codebase_rl_readme(config["base_model"], config["repo"])
      {:ok, "models", statement, verdict, packaged, config, instructions}
    end
  end

  defp codebase_rl_leaves(final) do
    step_prefix = Run.folder(final) <> "/"

    extra =
      final.artifacts
      |> Enum.filter(fn art ->
        art.kind != :package and
          (String.starts_with?(art.path, step_prefix <> "adapter/") or
             String.starts_with?(art.path, step_prefix <> "mined/splits_manifest.json"))
      end)
      |> Enum.map(fn art ->
        rel = String.replace_prefix(art.path, step_prefix, "")
        {rel, rel}
      end)
      |> Enum.sort()

    [{"codebase_rl/summary.json", "summary.json"} | extra]
  end

  defp codebase_rl_readme(base_model, repo) do
    """
    # Techtree Tier 1 Codebase RL Package (`codebase-rl-v1`)

    - Target repository: `#{repo}`
    - Base model: `#{base_model}`

    Inspect `codebase_rl/summary.json`, `mined/splits_manifest.json`, and any LoRA adapter
    weights under `adapter/`. All held-out chronological Harbor tasks execute offline
    without `.git` history or network access.
    """
  end
end
