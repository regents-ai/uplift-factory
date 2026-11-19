defmodule UpliftFactory.Factory.CustomerPackageTest do
  # These handovers are built from deterministic, model-free step receipts.
  use ExUnit.Case, async: true

  alias UpliftFactory.Factory.{Job, Measurement, Package, Project, Step}
  alias UpliftFactory.Factory.Step.Run

  @finished ~U[2026-11-18 16:00:00Z]
  @digest "sha256:" <> String.duplicate("1", 64)

  @tag :tmp_dir
  test "an eval handover carries the reviewed source and wheel, not other files", %{tmp_dir: dir} do
    job = job(dir, :eval, success: %{statement: "Use the reviewed answer", repeats: 3})

    build =
      step(
        job,
        :eval_build,
        %{
          "module" => "test_eval",
          "environment" => "environment",
          "wheel" => "dist/test_eval.whl"
        },
        %{
          "environment/README.md" => "# Eval",
          "environment/pyproject.toml" => "[project]\nname = \"test-eval\"",
          "environment/src/test_eval/__init__.py" => "from .taskset import Cases",
          "environment/src/test_eval/taskset.py" => "class Cases: pass",
          "environment/src/test_eval/cases/kept.json" => "{}",
          "environment/src/test_eval/cases/rejected.json" => "{}",
          "dist/test_eval.whl" => "wheel",
          "validation/internal.log" => "internal"
        }
      )

    final =
      step(
        job,
        :eval_baseline,
        %{
          "model" => "test:one",
          "weights" => @digest,
          "pass_bar" => 0.8,
          "pass_bar_met" => true,
          "results" => [%{"task" => "kept"}],
          "settings" => %{}
        },
        %{
          "report.md" => "Wheel: `#{Run.folder(build)}/dist/test_eval.whl`."
        }
      )

    path = Path.join(Run.folder(build), "environment/src/test_eval/cases/kept.json")
    final = %{final | attempts: [attempt("cases", "kept", path, "{}")]}
    job = %{job | steps: [build, final]}
    assert {:ok, files} = Package.files(job)
    assert {:ok, ^files} = Package.files(job)
    files = Map.new(files)

    assert %{"line" => "evals", "verdict" => "pass_bar_met"} = manifest(files)
    assert files["report.md"] == "Wheel: `eval/test_eval.whl`."
    assert files["eval/test_eval.whl"] == "wheel"
    assert files["eval/source/src/test_eval/cases/kept.json"] == "{}"
    refute Map.has_key?(files, "eval/source/src/test_eval/cases/rejected.json")
    assert %{"cases" => ["kept"], "repeats" => 3} = Jason.decode!(files["rerun/test.json"])

    conflicting = %{final | attempts: [attempt("cases", "kept", path, "different")]}

    assert {:error, "The eval's measured cases do not match the built package"} =
             Package.files(%{job | steps: [build, conflicting]})

    File.write!(Path.join([dir, Run.folder(build), "dist/test_eval.whl"]), "other")
    assert {:error, "Cannot package eval/test_eval.whl:" <> _} = Package.files(job)
  end

  @tag :tmp_dir
  test "an environment handover carries sound tasks and refuses a link into another folder", %{
    tmp_dir: dir
  } do
    job = job(dir, :environment, coverage: %{statement: "Check the task", sound_bar: 1.0})
    tasks = "jobs/#{job.id}/intake/tasks-1"
    write(dir, "#{tasks}/keep/instruction.md", "Do the sound task")
    write(dir, "#{tasks}/drop/instruction.md", "Unsound")

    kept = %{
      "task" => "keep",
      "image" => "image@sha256:example",
      "file_hashes" => %{"instruction.md" => sha256("Do the sound task")}
    }

    soundness =
      step(
        job,
        :soundness,
        %{
          "sound_tasks" => ["keep"],
          "tasks" => [kept]
        },
        []
      )
      |> Map.put(:inputs, %{"tasks" => tasks})

    baseline =
      step(
        job,
        :environment_baseline,
        %{
          "model" => "test:one",
          "weights" => @digest,
          "mode" => "multi_turn",
          "repeats" => 2,
          "pass_bar" => 1.0,
          "tasks" => [kept]
        },
        %{
          "report.md" => "# Environment"
        }
      )

    job = %{job | steps: [soundness, baseline]}
    assert {:ok, files} = Package.files(job)
    files = Map.new(files)

    assert %{"line" => "environments", "verdict" => "completed"} = manifest(files)
    assert files["tasks/keep/instruction.md"] == "Do the sound task"
    refute Map.has_key?(files, "tasks/drop/instruction.md")
    assert %{"baseline" => %{"mode" => "multi_turn"}} = Jason.decode!(files["rerun/test.json"])

    write(dir, "#{tasks}/keep/instruction.md", "Changed after the baseline")
    assert {:error, "Cannot package tasks/keep/instruction.md:" <> _} = Package.files(job)
    write(dir, "#{tasks}/keep/instruction.md", "Do the sound task")

    stale = %{
      baseline
      | summary: Map.put(baseline.summary, "tasks", [Map.delete(kept, "file_hashes")])
    }

    assert {:error, "Cannot package task keep:" <> _} =
             Package.files(%{job | steps: [soundness, stale]})

    File.ln_s!(
      Path.join(dir, "#{tasks}/drop/instruction.md"),
      Path.join(dir, "#{tasks}/keep/leak")
    )

    assert {:error, "Cannot package task keep:" <> _} = Package.files(job)
  end

  @tag :tmp_dir
  test "a model handover carries the adapter, plan and held-out cases, never full weights", %{
    tmp_dir: dir
  } do
    job =
      job(dir, :model,
        model_success: %{statement: "Improve exact match", held_out_cases: ["check"], repeats: 2}
      )

    path = "jobs/#{job.id}/intake/held-out/cases/check.json"
    write(dir, path, "{}")

    training =
      step(
        job,
        :training,
        %{"weights" => %{"repository" => "repo/example", "revision" => "abc"}},
        %{
          "adapter/adapter_config.json" => "{}",
          "adapter/adapter_model.safetensors" => "adapter",
          "training-scratch/merged/model.safetensors" => "full weights"
        }
      )

    plan =
      step(job, :training_plan, %{}, %{
        "plan/sft.toml" => "[model]",
        "plan/dataset/train.jsonl" => "{}\n"
      })

    before =
      step(
        job,
        :model_baseline,
        %{"models" => %{"candidate" => %{"model" => "test:one", "weights" => @digest}}},
        []
      )

    after_training =
      step(
        job,
        :model_final_test,
        %{
          "settings" => %{},
          "model" => "test:two",
          "weights" => @digest,
          "verdict" => "inconclusive"
        },
        %{
          "report.md" => "# Models"
        }
      )

    tried = attempt("held_out", "check", path, "{}")
    before = %{before | attempts: [tried]}
    after_training = %{after_training | attempts: [tried]}
    job = %{job | steps: [training, plan, before, after_training]}

    assert {:ok, files} = Package.files(job)
    files = Map.new(files)

    assert %{"line" => "models", "verdict" => "inconclusive"} = manifest(files)
    assert files["adapter/adapter_model.safetensors"] == "adapter"
    assert files["plan/dataset/train.jsonl"] == "{}\n"
    assert files["cases/held-out/check.json"] == "{}"
    refute Enum.any?(Map.values(files), &(&1 == "full weights"))
    assert %{"source_weights" => %{"revision" => "abc"}} = Jason.decode!(files["rerun/test.json"])

    refute Measurement.case_unchanged?(Map.delete(tried.inputs, "case_sha256"), dir)
    assert Measurement.case_unchanged?(tried.inputs, dir)
    File.write!(Path.join(dir, path), ~s({"prompt":"replaced"}))
    refute Measurement.case_unchanged?(tried.inputs, dir)
    assert {:error, "Cannot package cases/held-out/check.json:" <> _} = Package.files(job)

    changed = %{
      after_training
      | attempts: [attempt("held_out", "check", path, ~s({"prompt":"replaced"}))]
    }

    assert {:error, "The recorded held-out cases changed between baseline and final test"} =
             Package.files(%{job | steps: [training, plan, before, changed]})
  end

  defp attempt(set, case_id, path, data) do
    %{
      case_set: set,
      case_id: case_id,
      inputs: %{"case" => case_id, "case_file" => path, "case_sha256" => sha256(data)}
    }
  end

  defp job(dir, kind, fields) do
    struct!(
      Job,
      [
        id: Ecto.UUID.generate(),
        state: :reported,
        project: %Project{kind: kind, workspace: dir, title: "A project", name: "project"}
      ] ++ fields
    )
  end

  defp step(job, kind, summary, outputs) do
    step = %Step{
      id: Ecto.UUID.generate(),
      job_id: job.id,
      kind: kind,
      summary: summary,
      inserted_at: @finished,
      finished_at: @finished
    }

    artifacts =
      for {leaf, data} <- outputs do
        path = Path.join(Run.folder(step), leaf)
        write(job.project.workspace, path, data)

        %{
          path: path,
          kind: if(leaf == "report.md", do: :report, else: :file),
          sha256: sha256(data),
          size_bytes: byte_size(data)
        }
      end

    %{step | artifacts: artifacts}
  end

  defp write(dir, path, bytes) do
    file = Path.join(dir, path)
    File.mkdir_p!(Path.dirname(file))
    File.write!(file, bytes)
  end

  defp manifest(files) do
    manifest = Jason.decode!(files["manifest.json"])
    assert manifest["schema"] == "uplift-package/2"

    assert manifest["files"] ==
             (for {path, data} <-
                    files |> Enum.reject(&(elem(&1, 0) == "manifest.json")) |> Enum.sort() do
                %{"path" => path, "size_bytes" => byte_size(data), "sha256" => sha256(data)}
              end)

    manifest
  end

  defp sha256(bytes), do: :sha256 |> :crypto.hash(bytes) |> Base.encode16(case: :lower)
end
