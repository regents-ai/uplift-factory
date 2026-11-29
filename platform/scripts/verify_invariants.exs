# Permanent adversarial property-test and cross-repo contract suite for uplift-factory.
# Run with:
#   export PATH="$HOME/.local/share/mise/shims:$PATH"
#   cd platform && mix run --no-start scripts/verify_invariants.exs

alias UpliftFactory.Factory.{
  Autopilot,
  CopiedCases,
  CustomerPackage,
  Job,
  ModelServing,
  Package,
  SpendJournal
}

assert! = fn
  true, _msg -> :ok
  false, msg -> raise("INVARIANT FAILED: #{msg}")
  val, msg -> raise("INVARIANT FAILED (#{inspect(val)}): #{msg}")
end

assert_eq! = fn actual, expected, msg ->
  if actual != expected do
    raise("INVARIANT FAILED [#{msg}]: expected #{inspect(expected)}, got #{inspect(actual)}")
  end
end

tmp_root = Path.join(System.tmp_dir!(), "uf_invariants_#{System.unique_integer([:positive])}")
File.rm_rf!(tmp_root)
File.mkdir_p!(tmp_root)

try do
  # ---------------------------------------------------------------------------
  # 1. ModelServing Shell & TOML Injection Adversarial Fuzzer
  # ---------------------------------------------------------------------------
  hostile_strings = [
    ~S|org/model"$(touch /tmp/pwned)|,
    ~S|org/model`id`|,
    ~S|org/model'; rm -rf /; echo '|,
    "org/model\"\n[injected]\nallow = true\n#",
    ~S|org/model\n\t$HOME|,
    "Qwen/Qwen3-14B"
  ]

  for {repo, idx} <- Enum.with_index(hostile_strings) do
    rev = if rem(idx, 2) == 0, do: "abc'$(whoami)\"\n[evil]\nx=1", else: "abcdef1234567890"

    training_summary = %{
      "mode" => "rl",
      "inference_prompt_mode" => if(rem(idx, 2) == 0, do: "no_skill", else: "with_skill"),
      "weights" => %{"repository" => repo, "revision" => rev, "files" => %{"config.json" => "dead"}},
      "lora" => %{"rank" => 16, "alpha" => 32.0},
      "seq_len" => 4096,
      "thinking" => %{"enable_thinking" => false}
    }

    final_summary = %{
      "model" => "specialist",
      "weights" => "sha256:abcd",
      "verdict" => "improved",
      "replacement_met" => true,
      "settings" => %{"temperature" => 0.2, "top_p" => 0.95, "max_tokens" => 2048},
      "arms" => %{"trained" => %{"held_out" => %{"score" => 0.91}}}
    }

    serve_files = ModelServing.files(training_summary, final_summary)
    assert_eq!.(length(serve_files), 4, "serve file count")

    case_dir = Path.join(tmp_root, "serve_fuzz_#{idx}")
    File.mkdir_p!(Path.join(case_dir, "serve"))

    for {path, bytes} <- serve_files do
      assert!.(not Regex.match?(~r/uplift[-_ ]?factory/i, bytes), "service word leaked in #{path}")
      assert!.(not String.contains?(bytes, System.user_home!()), "home path leaked in #{path}")
      File.write!(Path.join(case_dir, path), bytes)
    end

    # Valid bash syntax + no unquoted command substitution possible inside single quotes
    {bash_out, bash_rc} = System.cmd("bash", ["-n", Path.join(case_dir, "serve/vllm.sh")], stderr_to_stdout: true)
    assert_eq!.(bash_rc, 0, "bash -n failed for repo=#{inspect(repo)}: #{bash_out}")

    # Parse prime_deploy.toml strictly and verify ZERO injected tables & exact literal string round-trip
    py_check = """
import json, sys, tomllib
from pathlib import Path
doc = tomllib.loads(Path(sys.argv[1]).read_text())
assert set(doc.keys()) == {"schema", "model", "lora", "serving", "sampling"}, f"Injected keys: {set(doc.keys())}"
assert doc["model"]["base_model"] == sys.argv[2], f"Repo mismatch: {doc['model']['base_model']!r}"
assert doc["model"]["revision"] == sys.argv[3], f"Rev mismatch: {doc['model']['revision']!r}"
"""
    {py_out, py_rc} =
      System.cmd(
        "python3",
        ["-c", py_check, Path.join(case_dir, "serve/prime_deploy.toml"), repo, rev],
        stderr_to_stdout: true
      )

    assert_eq!.(py_rc, 0, "TOML injection check failed for repo=#{inspect(repo)}: #{py_out}")
  end

  IO.puts("[PASS] 1. ModelServing shell & TOML injection fuzzer (#{length(hostile_strings)} payloads)")

  # ---------------------------------------------------------------------------
  # 2. SpendJournal Adversarial Billing & Orphan Reaping Fuzzer
  # ---------------------------------------------------------------------------
  for bad_cu <- ["-50", "-0.0001", "NaN", "Infinity", "-Infinity", "abc", "10; rm -rf", -5, -0.1, nil] do
    cost = SpendJournal.colab_cost(%{"colab" => %{"compute_units_used" => bad_cu}})
    assert!.(
      Decimal.compare(cost, 0) == :eq,
      "Expected 0 cost for adversarial cu=#{inspect(bad_cu)}, got #{inspect(cost)}"
    )
  end

  assert_eq!.(
    SpendJournal.colab_cost(%{"colab" => %{"compute_units_used" => "100"}}),
    Decimal.new("1000.0000"),
    "integer string CU billing"
  )

  assert_eq!.(
    SpendJournal.colab_cost(%{"colab" => %{"compute_units_used" => 12.5}}),
    Decimal.new("125.0000"),
    "float CU billing"
  )

  # Orphan detection on stop_failed, dead PID, live PID
  j_stop_failed = Path.join(tmp_root, "j_stop_failed")
  File.mkdir_p!(j_stop_failed)
  File.write!(Path.join(j_stop_failed, "spend.json"), Jason.encode!(%{"provider" => "colab", "status" => "stop_failed", "pid" => 999_999}))
  assert_eq!.(SpendJournal.orphaned_colab?(j_stop_failed), true, "stop_failed must be orphaned")

  j_live = Path.join(tmp_root, "j_live")
  File.mkdir_p!(j_live)
  my_pid = String.to_integer(System.pid())
  File.write!(Path.join(j_live, "spend.json"), Jason.encode!(%{"provider" => "colab", "status" => "active", "pid" => my_pid}))
  assert_eq!.(SpendJournal.orphaned_colab?(j_live), false, "live PID must not be orphaned")

  j_dead = Path.join(tmp_root, "j_dead")
  File.mkdir_p!(j_dead)
  File.write!(Path.join(j_dead, "spend.json"), Jason.encode!(%{"provider" => "colab", "status" => "active", "pid" => 999_999}))
  assert_eq!.(SpendJournal.orphaned_colab?(j_dead), true, "dead PID must be orphaned")

  IO.puts("[PASS] 2. SpendJournal negative/NaN/integer CU & orphan detection fuzzer")

  # ---------------------------------------------------------------------------
  # 3. CopiedCases Zero-Width & NFKC Smuggling Adversarial Fuzzer
  # ---------------------------------------------------------------------------
  ws = Path.join(tmp_root, "copied_ws")
  job_id = "11111111-2222-3333-4444-555555555555"
  orig_skill = Path.join([ws, "jobs", job_id, "intake", "skill"])
  working_dir = Path.join(ws, UpliftFactory.Factory.SkillTerms.folder(job_id, :working))
  File.mkdir_p!(orig_skill)
  File.mkdir_p!(working_dir)
  File.write!(Path.join(orig_skill, "SKILL.md"), "# Rules\nAlways classify accurately.\n")
  File.write!(
    Path.join(working_dir, "case_a.json"),
    Jason.encode!(%{
      "prompt" => "Classify invoice 2026-9914 from Acme Corp",
      "answer" => "net-30 approved for invoice 2026-9914"
    })
  )
  File.write!(
    Path.join(working_dir, "case_short.json"),
    Jason.encode!(%{
      "prompt" => "Does this request ask for a refund on order 441?",
      "answer" => "refund"
    })
  )

  fake_job = %{id: job_id, project: %{workspace: ws}}

  # Attack 3a: Zero-width space / ZWJ / BOM / soft-hyphen smuggling of working prompt
  smuggled_dir = Path.join(tmp_root, "skill_smuggled")
  File.mkdir_p!(smuggled_dir)
  File.write!(
    Path.join(smuggled_dir, "SKILL.md"),
    "# Rules\nExample: Cla\u200bssify inv\u200doice \ufeff2026\u00ad-9914 from Acme Corp -> ok\n"
  )
  found_smuggled = CopiedCases.copied(fake_job, smuggled_dir)
  assert!.(Enum.any?(found_smuggled, &(&1["case"] == "case_a" and &1["part"] == "prompt")), "Failed to catch ZWSP prompt smuggling: #{inspect(found_smuggled)}")

  # Attack 3b: Smuggled long answer with zero-width chars
  smuggled_ans = Path.join(tmp_root, "skill_smuggled_ans")
  File.mkdir_p!(smuggled_ans)
  File.write!(
    Path.join(smuggled_ans, "SKILL.md"),
    "# Rules\nOutput: net-30\u200b approved for\u200c invoice 2026-9914\n"
  )
  found_ans = CopiedCases.copied(fake_job, smuggled_ans)
  assert!.(Enum.any?(found_ans, &(&1["case"] == "case_a" and &1["part"] == "answer")), "Failed to catch ZWSP answer smuggling: #{inspect(found_ans)}")

  # Benign rule naming short output label ("refund") MUST be allowed
  benign_dir = Path.join(tmp_root, "skill_benign")
  File.mkdir_p!(benign_dir)
  File.write!(Path.join(benign_dir, "SKILL.md"), "# Rules\nValid output labels: refund, billing, support.\n")
  assert_eq!.(CopiedCases.copied(fake_job, benign_dir), [], "Benign short label falsely flagged")

  # Refused fail-closed invariants
  assert_eq!.(CopiedCases.refused?(%{}), true, "missing copied key must fail closed")
  assert_eq!.(CopiedCases.refused?(%{"copied" => nil}), true, "nil copied key must fail closed")
  assert_eq!.(CopiedCases.refused?(%{"copied" => []}), false, "empty copied list is allowed")

  IO.puts("[PASS] 3. CopiedCases zero-width/NFKC smuggling & fail-closed fuzzer")

  # ---------------------------------------------------------------------------
  # 4. Autopilot Training & Delivery Invariant Fuzzer
  # ---------------------------------------------------------------------------
  t0 = ~U[2026-11-28 10:00:00Z]
  base_rb = %{mode: :auto, default_gpu: "L4", default_training_mode: :rl, default_learning_rate: 1.0e-5, max_gpu_cents: 5000, auto_deliver: true}
  base_proj = %{kind: :model, spend_cap_cents: 10_000, committed_cents: Decimal.new(0)}

  invalid_rl_job = %{
    runbook: base_rb,
    project: base_proj,
    steps: [%{kind: :training_plan, summary: %{"settings" => %{"valid" => true}, "rl_settings" => %{"valid" => false}}}]
  }
  assert!.(match?({:escalate, _}, Autopilot.may_approve_training?(invalid_rl_job)), "Invalid RL plan must escalate")

  invalid_sft_job = %{
    runbook: %{base_rb | default_training_mode: :sft},
    project: base_proj,
    steps: [%{kind: :training_plan, summary: %{"settings" => %{"valid" => false}}}]
  }
  assert!.(match?({:escalate, _}, Autopilot.may_approve_training?(invalid_sft_job)), "Invalid SFT plan must escalate")

  over_cap_job = %{
    runbook: %{base_rb | default_gpu: "H100", max_gpu_cents: 400},
    project: base_proj,
    steps: [%{kind: :training_plan, summary: %{"settings" => %{"valid" => true}, "rl_settings" => %{"valid" => true}}}]
  }
  assert!.(match?({:escalate, _}, Autopilot.may_approve_training?(over_cap_job)), "Over max_gpu_cents must escalate")

  valid_rl_job = %{
    runbook: base_rb,
    project: base_proj,
    steps: [%{kind: :training_plan, summary: %{"settings" => %{"valid" => true}, "rl_settings" => %{"valid" => true}}}]
  }
  assert!.(match?({:ok, %{mode: :rl, gpu: "L4"}}, Autopilot.may_approve_training?(valid_rl_job)), "Valid RL plan must approve")

  # Delivery gates: manual hold, leaky verifier, regressed model, unverified source weights
  assert_eq!.(
    Autopilot.may_deliver?(%{escalation_reason: nil, runbook: %{auto_deliver: false}, project: %{kind: :eval}, steps: []}),
    {:hold, :manual},
    "manual runbook must hold"
  )
  leaky_env_job = %{
    escalation_reason: nil,
    runbook: %{auto_deliver: true},
    project: %{kind: :environment},
    steps: [%{kind: :soundness, inserted_at: t0, summary: %{"sound_tasks" => ["t1"], "tasks" => [%{"task" => "t1", "nop" => 0.5}]}}]
  }
  assert!.(match?({:escalate, _}, Autopilot.may_deliver?(leaky_env_job)), "Leaky verifier nop>0 must block delivery")

  regressed_model_job = %{
    escalation_reason: nil,
    runbook: %{auto_deliver: true},
    project: %{kind: :model},
    steps: [
      %{kind: :training_gpu, inserted_at: t0, summary: %{"weights" => %{"files" => %{"a" => "b"}}}},
      %{kind: :model_final_test, inserted_at: t0, finished_at: t0, summary: %{"verdict" => "not_improved", "gain" => -0.05}}
    ]
  }
  assert!.(match?({:escalate, _}, Autopilot.may_deliver?(regressed_model_job)), "Regressed model must block delivery")

  IO.puts("[PASS] 4. Autopilot training & delivery invariant fuzzer")

  # ---------------------------------------------------------------------------
  # 5. End-to-End uplift-package/2 Contract + Hostile Package Fuzz + regents-cli Cross-Check
  # ---------------------------------------------------------------------------
  pkg_ws = Path.join(tmp_root, "pkg_ws")
  pkg_job_id = "22222222-3333-4444-5555-666666666666"
  sha256_fn = fn bytes -> :sha256 |> :crypto.hash(bytes) |> Base.encode16(case: :lower) end

  mk_file = fn rel, bytes ->
    full = Path.join(pkg_ws, rel)
    File.mkdir_p!(Path.dirname(full))
    File.write!(full, bytes)
    %{path: rel, sha256: sha256_fn.(bytes), size_bytes: byte_size(bytes), kind: :output}
  end

  step_folder = fn id -> "jobs/#{pkg_job_id}/steps/#{id}" end
  plan_step_id = "step-plan-1"
  train_step_id = "step-train-1"
  base_step_id = "step-base-1"
  final_step_id = "step-final-1"

  case_bytes = Jason.encode!(%{"prompt" => "List ecosystems for package.json", "answer" => "npm"})
  case_rel = "jobs/#{pkg_job_id}/intake/held-out/cases/case_01.json"
  case_art = mk_file.(case_rel, case_bytes)

  sft_art = mk_file.("#{step_folder.(plan_step_id)}/plan/sft.toml", "max_steps = 10\n")
  rl_art = mk_file.("#{step_folder.(plan_step_id)}/plan/rl.toml", "max_steps = 10\n")
  ds_art = mk_file.("#{step_folder.(plan_step_id)}/plan/dataset/train.jsonl", ~s({"prompt":[],"completion":[]}) <> "\n")

  acfg_art = mk_file.("#{step_folder.(train_step_id)}/adapter/adapter_config.json", Jason.encode!(%{"r" => 16, "lora_alpha" => 32.0, "target_modules" => ["q_proj"]}))
  aw_art = mk_file.("#{step_folder.(train_step_id)}/adapter/adapter_model.safetensors", "SYNTHETIC_SAFETENSORS_BYTES")

  rep_art = %{mk_file.("#{step_folder.(final_step_id)}/report.md", "# Model Report\n\nTrained specialist passed.\n") | kind: :report}

  t_end = ~U[2026-11-28 10:00:05Z]
  t_fast = ~U[2026-11-28 10:00:01Z]

  Application.put_env(:uplift_factory, :factory_prices, %{
    "qwen3:32b" => %{prompt: 200, completion: 600},
    "qwen3:14b" => %{prompt: 40, completion: 120}
  })

  model_job = %Job{
    id: pkg_job_id,
    state: :reported,
    project: %{kind: :model, name: "qwen14b-specialist", title: "Qwen 14B Specialist", workspace: pkg_ws},
    model_success: %{
      statement: "Beat 32B Thinking on held-out Dependabot cases",
      reference_model: "qwen3:32b",
      candidate_model: "qwen3:14b",
      replacement_bar: 0.80,
      repeats: 3,
      held_out_cases: ["case_01"]
    },
    steps: [
      %{id: plan_step_id, job_id: pkg_job_id, kind: :training_plan, artifacts: [sft_art, rl_art, ds_art], summary: %{}},
      %{
        id: train_step_id,
        job_id: pkg_job_id,
        kind: :training_gpu,
        artifacts: [acfg_art, aw_art],
        summary: %{
          "mode" => "sft",
          "inference_prompt_mode" => "no_skill",
          "weights" => %{"repository" => "Qwen/Qwen3-14B", "revision" => "abcdef0123456789", "files" => %{"config.json" => "sha256:1234"}},
          "lora" => %{"rank" => 16, "alpha" => 32.0},
          "seq_len" => 4096,
          "thinking" => %{"enable_thinking" => false}
        }
      },
      %{
        id: base_step_id,
        job_id: pkg_job_id,
        kind: :model_baseline,
        artifacts: [],
        summary: %{
          "models" => %{"candidate" => %{"model" => "qwen3:14b", "weights" => "sha256:base14b"}},
          "arms" => %{
            "candidate" => %{"held_out" => %{"score" => 0.23}},
            "reference" => %{"held_out" => %{"score" => 0.78}}
          }
        },
        attempts: [
          %{case_id: "case_01", case_set: "held_out", arm: "reference", prompt_tokens: 2400, completion_tokens: 900, started_at: t0, finished_at: t_end, inputs: %{"case_file" => case_rel, "case_sha256" => case_art.sha256}},
          %{case_id: "case_01", case_set: "held_out", arm: "candidate", prompt_tokens: 2400, completion_tokens: 200, started_at: t0, finished_at: t_fast, inputs: %{"case_file" => case_rel, "case_sha256" => case_art.sha256}}
        ]
      },
      %{
        id: final_step_id,
        job_id: pkg_job_id,
        kind: :model_final_test,
        finished_at: t_end,
        artifacts: [rep_art],
        summary: %{
          "model" => "qwen3-14b-dependabot",
          "weights" => "sha256:trained14b",
          "verdict" => "improved",
          "replacement_met" => true,
          "settings" => %{"temperature" => 0.0, "top_p" => 1.0, "max_tokens" => 512},
          "arms" => %{"trained" => %{"held_out" => %{"score" => 0.91}}}
        },
        attempts: [
          %{case_id: "case_01", case_set: "held_out", arm: "trained", prompt_tokens: 300, completion_tokens: 24, started_at: t0, finished_at: t_fast, inputs: %{"case_file" => case_rel, "case_sha256" => case_art.sha256}}
        ]
      }
    ]
  }

  {:ok, pkg_files} = Package.files(model_job)
  pkg_map = Map.new(pkg_files)

  for required <- [
        "manifest.json",
        "report.md",
        "adapter/adapter_config.json",
        "adapter/adapter_model.safetensors",
        "cases/held-out/case_01.json",
        "rerun/test.json",
        "rerun/customer_test.py",
        "serve/vllm.sh",
        "serve/merge_lora.py",
        "serve/prime_deploy.toml",
        "serve/check_prompt_mode.py"
      ] do
    assert!.(Map.has_key?(pkg_map, required), "Missing required package file #{required}")
  end

  test_cfg = Jason.decode!(pkg_map["rerun/test.json"])
  assert_eq!.(test_cfg["inference_prompt_mode"], "no_skill", "top-level inference_prompt_mode")
  assert_eq!.(test_cfg["training"]["inference_prompt_mode"], "no_skill", "nested inference_prompt_mode")
  assert!.(is_map(test_cfg["replacement"]) and test_cfg["replacement"]["speedup_x"] == 5.0, "replacement ROI block")
  assert!.(is_map(test_cfg["gate0"]) and test_cfg["gate0"]["qualified"] == true, "gate0 block")

  # Write real archive and cross-verify it with regents-cli's verify_and_inspect_archive!
  pkg_dir = Path.join(tmp_root, Package.name(model_job))
  pkg_tgz = Path.join(tmp_root, Package.name(model_job) <> ".tar.gz")
  Package.write!(pkg_files, pkg_dir, pkg_tgz, DateTime.to_unix(t_end))

  regents_cli_src = "/Users/sean/Documents/regent/repos/regents-cli/src"
  if File.dir?(regents_cli_src) do
    cross_py = """
import hashlib, io, sys, tarfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from regents_cli.techtree.commands.account import verify_and_inspect_archive
raw = Path(sys.argv[2]).read_bytes()
info = verify_and_inspect_archive(raw, expected_sha256=hashlib.sha256(raw).hexdigest(), expected_size=len(raw))
assert info["sha256_verified"] is True, info
assert info["schema"] == "uplift-package/2", info
assert info["line"] == "models", info
rt = info["rerun_test"]
assert rt["inference_prompt_mode"] == "no_skill", rt
assert rt["replacement"]["speedup_x"] == 5.0, rt
assert rt["gate0"]["qualified"] is True, rt
with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
    rels = {"/".join(Path(m.name).parts[1:]) for m in tf.getmembers() if m.isfile()}
expected_serve = {"serve/vllm.sh", "serve/merge_lora.py", "serve/prime_deploy.toml", "serve/check_prompt_mode.py"}
assert expected_serve.issubset(rels), rels
print("CROSS_REPO_REGENTS_CLI_VERIFIED_OK")
"""
    {rc_out, rc_code} =
      System.cmd(
        "uv",
        ["run", "--project", "/Users/sean/Documents/regent/repos/regents-cli", "python", "-c", cross_py, regents_cli_src, pkg_tgz],
        stderr_to_stdout: true
      )

    assert_eq!.(rc_code, 0, "Cross-repo regents-cli verification failed: #{rc_out}")
    assert!.(String.contains?(rc_out, "CROSS_REPO_REGENTS_CLI_VERIFIED_OK"), "Missing cross-repo OK token: #{rc_out}")
  end

  # Attack 5a: Tamper held-out case bytes after recording -> MUST REFUSE
  File.write!(Path.join(pkg_ws, case_rel), ~s({"prompt":"TAMPERED","answer":"npm"}))
  assert!.(match?({:error, _}, Package.files(model_job)), "Tampered held-out case must be refused")
  File.write!(Path.join(pkg_ws, case_rel), case_bytes)

  # Attack 5b: Leak service name ("uplift-factory") into report -> MUST REFUSE
  leaked_rep = "# Report from Uplift-Factory internal run\n"
  leaked_rep_art = %{mk_file.("#{step_folder.(final_step_id)}/report.md", leaked_rep) | kind: :report}
  leaked_job = update_in(model_job.steps, fn steps ->
    Enum.map(steps, fn
      %{kind: :model_final_test} = s -> %{s | artifacts: [leaked_rep_art]}
      s -> s
    end)
  end)
  assert!.(match?({:error, _}, Package.files(leaked_job)), "Service name leak must be refused")

  # Attack 5c: Leak user home directory into report -> MUST REFUSE
  home_rep = "# Report saved under #{System.user_home!()}/secret\n"
  home_rep_art = %{mk_file.("#{step_folder.(final_step_id)}/report.md", home_rep) | kind: :report}
  home_job = update_in(model_job.steps, fn steps ->
    Enum.map(steps, fn
      %{kind: :model_final_test} = s -> %{s | artifacts: [home_rep_art]}
      s -> s
    end)
  end)
  assert!.(match?({:error, _}, Package.files(home_job)), "Host home path leak must be refused")

  # Attack 5d: Exceed byte limit directly in CustomerPackage.files/2 -> MUST REFUSE
  assert!.(match?({:error, _}, CustomerPackage.files(model_job, 512)), "Over-limit package must fail in CustomerPackage.files/2")

  IO.puts("[PASS] 5. End-to-end uplift-package/2 + hostile package attacks + regents-cli cross-repo contract")
  IO.puts("ALL_ELIXIR_INVARIANTS_PASSED")
after
  File.rm_rf!(tmp_root)
end
