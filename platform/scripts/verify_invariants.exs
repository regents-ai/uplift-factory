# Permanent adversarial property-test and cross-repo contract suite for uplift-factory.
# Run with:
#   export PATH="$HOME/.local/share/mise/shims:$PATH"
#   cd platform && mix run --no-start scripts/verify_invariants.exs

alias UpliftFactory.Factory.{
  Autopilot,
  CopiedCases,
  CustomerPackage,
  Forecasting,
  Job,
  ManagedOrder,
  Measurement,
  ModelClimbGpu,
  ModelClimbLocal,
  ModelServing,
  OrderBridge,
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
      "weights" => %{
        "repository" => repo,
        "revision" => rev,
        "files" => %{"config.json" => "dead"}
      },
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
    assert_eq!.(length(serve_files), 6, "serve file count")
    openshell_meta = ModelServing.openshell_containment(serve_files)

    assert_eq!.(
      openshell_meta,
      %{
        "policy_path" => "serve/openshell_policy.yaml",
        "launcher_path" => "serve/nemoclaw_run.sh",
        "egress" => "deny_all",
        "non_root_uid" => 1000,
        "within_boundary" => true
      },
      "openshell containment receipt"
    )

    case_dir = Path.join(tmp_root, "serve_fuzz_#{idx}")
    File.mkdir_p!(Path.join(case_dir, "serve"))

    for {path, bytes} <- serve_files do
      assert!.(
        not Regex.match?(~r/uplift[-_ ]?factory/i, bytes),
        "service word leaked in #{path}"
      )

      assert!.(not String.contains?(bytes, System.user_home!()), "home path leaked in #{path}")
      File.write!(Path.join(case_dir, path), bytes)
    end

    # Valid bash syntax + no unquoted command substitution possible inside single quotes
    for script_rel <- ["serve/vllm.sh", "serve/nemoclaw_run.sh"] do
      {bash_out, bash_rc} =
        System.cmd("bash", ["-n", Path.join(case_dir, script_rel)], stderr_to_stdout: true)

      assert_eq!.(
        bash_rc,
        0,
        "bash -n failed for #{script_rel} repo=#{inspect(repo)}: #{bash_out}"
      )
    end

    {policy_out, policy_rc} =
      System.cmd(
        "bash",
        [Path.join(case_dir, "serve/nemoclaw_run.sh"), "--check-policy"],
        stderr_to_stdout: true
      )

    assert_eq!.(policy_rc, 0, "nemoclaw_run.sh --check-policy failed: #{policy_out}")
    assert!.(not File.exists?("/tmp/pwned"), "Hostile command substitution executed!")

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

  IO.puts(
    "[PASS] 1. ModelServing shell & TOML injection fuzzer (#{length(hostile_strings)} payloads)"
  )

  # ---------------------------------------------------------------------------
  # 2. SpendJournal Adversarial Billing & Orphan Reaping Fuzzer
  # ---------------------------------------------------------------------------
  for bad_cu <- [
        "-50",
        "-0.0001",
        "NaN",
        "Infinity",
        "-Infinity",
        "abc",
        "10; rm -rf",
        -5,
        -0.1,
        nil
      ] do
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

  File.write!(
    Path.join(j_stop_failed, "spend.json"),
    Jason.encode!(%{"provider" => "colab", "status" => "stop_failed", "pid" => 999_999})
  )

  assert_eq!.(SpendJournal.orphaned_colab?(j_stop_failed), true, "stop_failed must be orphaned")

  j_live = Path.join(tmp_root, "j_live")
  File.mkdir_p!(j_live)
  my_pid = String.to_integer(System.pid())

  File.write!(
    Path.join(j_live, "spend.json"),
    Jason.encode!(%{"provider" => "colab", "status" => "active", "pid" => my_pid})
  )

  assert_eq!.(SpendJournal.orphaned_colab?(j_live), false, "live PID must not be orphaned")

  j_dead = Path.join(tmp_root, "j_dead")
  File.mkdir_p!(j_dead)

  File.write!(
    Path.join(j_dead, "spend.json"),
    Jason.encode!(%{"provider" => "colab", "status" => "active", "pid" => 999_999})
  )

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

  assert!.(
    Enum.any?(found_smuggled, &(&1["case"] == "case_a" and &1["part"] == "prompt")),
    "Failed to catch ZWSP prompt smuggling: #{inspect(found_smuggled)}"
  )

  # Attack 3b: Smuggled long answer with zero-width chars
  smuggled_ans = Path.join(tmp_root, "skill_smuggled_ans")
  File.mkdir_p!(smuggled_ans)

  File.write!(
    Path.join(smuggled_ans, "SKILL.md"),
    "# Rules\nOutput: net-30\u200b approved for\u200c invoice 2026-9914\n"
  )

  found_ans = CopiedCases.copied(fake_job, smuggled_ans)

  assert!.(
    Enum.any?(found_ans, &(&1["case"] == "case_a" and &1["part"] == "answer")),
    "Failed to catch ZWSP answer smuggling: #{inspect(found_ans)}"
  )

  # Benign rule naming short output label ("refund") MUST be allowed
  benign_dir = Path.join(tmp_root, "skill_benign")
  File.mkdir_p!(benign_dir)

  File.write!(
    Path.join(benign_dir, "SKILL.md"),
    "# Rules\nValid output labels: refund, billing, support.\n"
  )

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

  base_rb = %{
    mode: :auto,
    default_gpu: "L4",
    default_training_mode: :rl,
    default_learning_rate: 1.0e-5,
    max_gpu_cents: 5000,
    auto_deliver: true
  }

  base_proj = %{kind: :model, spend_cap_cents: 10_000, committed_cents: Decimal.new(0)}

  invalid_rl_job = %{
    runbook: base_rb,
    project: base_proj,
    steps: [
      %{
        kind: :training_plan,
        summary: %{"settings" => %{"valid" => true}, "rl_settings" => %{"valid" => false}}
      }
    ]
  }

  assert!.(
    match?({:escalate, _}, Autopilot.may_approve_training?(invalid_rl_job)),
    "Invalid RL plan must escalate"
  )

  invalid_sft_job = %{
    runbook: %{base_rb | default_training_mode: :sft},
    project: base_proj,
    steps: [%{kind: :training_plan, summary: %{"settings" => %{"valid" => false}}}]
  }

  assert!.(
    match?({:escalate, _}, Autopilot.may_approve_training?(invalid_sft_job)),
    "Invalid SFT plan must escalate"
  )

  over_cap_job = %{
    runbook: %{base_rb | default_gpu: "H100", max_gpu_cents: 400},
    project: base_proj,
    steps: [
      %{
        kind: :training_plan,
        summary: %{"settings" => %{"valid" => true}, "rl_settings" => %{"valid" => true}}
      }
    ]
  }

  assert!.(
    match?({:escalate, _}, Autopilot.may_approve_training?(over_cap_job)),
    "Over max_gpu_cents must escalate"
  )

  valid_rl_job = %{
    runbook: base_rb,
    project: base_proj,
    steps: [
      %{
        kind: :training_plan,
        summary: %{"settings" => %{"valid" => true}, "rl_settings" => %{"valid" => true}}
      }
    ]
  }

  assert!.(
    match?({:ok, %{mode: :rl, gpu: "L4"}}, Autopilot.may_approve_training?(valid_rl_job)),
    "Valid RL plan must approve"
  )

  # Delivery gates: manual hold, leaky verifier, regressed model, unverified source weights
  assert_eq!.(
    Autopilot.may_deliver?(%{
      escalation_reason: nil,
      runbook: %{auto_deliver: false},
      project: %{kind: :eval},
      steps: []
    }),
    {:hold, :manual},
    "manual runbook must hold"
  )

  leaky_env_job = %{
    escalation_reason: nil,
    runbook: %{auto_deliver: true},
    project: %{kind: :environment},
    steps: [
      %{
        kind: :soundness,
        inserted_at: t0,
        summary: %{"sound_tasks" => ["t1"], "tasks" => [%{"task" => "t1", "nop" => 0.5}]}
      }
    ]
  }

  assert!.(
    match?({:escalate, _}, Autopilot.may_deliver?(leaky_env_job)),
    "Leaky verifier nop>0 must block delivery"
  )

  regressed_model_job = %{
    escalation_reason: nil,
    runbook: %{auto_deliver: true},
    project: %{kind: :model},
    steps: [
      %{
        kind: :training_gpu,
        inserted_at: t0,
        summary: %{"weights" => %{"files" => %{"a" => "b"}}}
      },
      %{
        kind: :model_final_test,
        inserted_at: t0,
        finished_at: t0,
        summary: %{"verdict" => "not_improved", "gain" => -0.05}
      }
    ]
  }

  assert!.(
    match?({:escalate, _}, Autopilot.may_deliver?(regressed_model_job)),
    "Regressed model must block delivery"
  )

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

  ds_art =
    mk_file.(
      "#{step_folder.(plan_step_id)}/plan/dataset/train.jsonl",
      ~s({"prompt":[],"completion":[]}) <> "\n"
    )

  acfg_art =
    mk_file.(
      "#{step_folder.(train_step_id)}/adapter/adapter_config.json",
      Jason.encode!(%{"r" => 16, "lora_alpha" => 32.0, "target_modules" => ["q_proj"]})
    )

  aw_art =
    mk_file.(
      "#{step_folder.(train_step_id)}/adapter/adapter_model.safetensors",
      "SYNTHETIC_SAFETENSORS_BYTES"
    )

  rep_art = %{
    mk_file.(
      "#{step_folder.(final_step_id)}/report.md",
      "# Model Report\n\nTrained specialist passed.\n"
    )
    | kind: :report
  }

  t_end = ~U[2026-11-28 10:00:05Z]
  t_fast = ~U[2026-11-28 10:00:01Z]

  Application.put_env(:uplift_factory, :factory_prices, %{
    "qwen3:32b" => %{prompt: 200, completion: 600},
    "qwen3:14b" => %{prompt: 40, completion: 120}
  })

  model_job = %Job{
    id: pkg_job_id,
    state: :reported,
    project: %{
      kind: :model,
      name: "qwen14b-specialist",
      title: "Qwen 14B Specialist",
      workspace: pkg_ws
    },
    model_success: %{
      statement: "Beat 32B Thinking on held-out Dependabot cases",
      reference_model: "qwen3:32b",
      candidate_model: "qwen3:14b",
      replacement_bar: 0.80,
      repeats: 3,
      held_out_cases: ["case_01"]
    },
    steps: [
      %{
        id: plan_step_id,
        job_id: pkg_job_id,
        kind: :training_plan,
        artifacts: [sft_art, rl_art, ds_art],
        summary: %{}
      },
      %{
        id: train_step_id,
        job_id: pkg_job_id,
        kind: :training_gpu,
        artifacts: [acfg_art, aw_art],
        summary: %{
          "mode" => "sft",
          "inference_prompt_mode" => "no_skill",
          "weights" => %{
            "repository" => "Qwen/Qwen3-14B",
            "revision" => "abcdef0123456789",
            "files" => %{"config.json" => "sha256:1234"}
          },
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
          %{
            case_id: "case_01",
            case_set: "held_out",
            arm: "reference",
            prompt_tokens: 2400,
            completion_tokens: 900,
            started_at: t0,
            finished_at: t_end,
            inputs: %{"case_file" => case_rel, "case_sha256" => case_art.sha256}
          },
          %{
            case_id: "case_01",
            case_set: "held_out",
            arm: "candidate",
            prompt_tokens: 2400,
            completion_tokens: 200,
            started_at: t0,
            finished_at: t_fast,
            inputs: %{"case_file" => case_rel, "case_sha256" => case_art.sha256}
          }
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
          %{
            case_id: "case_01",
            case_set: "held_out",
            arm: "trained",
            prompt_tokens: 300,
            completion_tokens: 24,
            started_at: t0,
            finished_at: t_fast,
            inputs: %{"case_file" => case_rel, "case_sha256" => case_art.sha256}
          }
        ]
      }
    ]
  }

  {:ok, pkg_files} = Package.files(model_job)
  pkg_map = Map.new(pkg_files)

  for required <- [
        "manifest.json",
        "ADOPTION.md",
        "report.md",
        "adapter/adapter_config.json",
        "adapter/adapter_model.safetensors",
        "cases/held-out/case_01.json",
        "rerun/test.json",
        "rerun/customer_test.py",
        "rerun/requalify.py",
        "serve/vllm.sh",
        "serve/merge_lora.py",
        "serve/prime_deploy.toml",
        "serve/check_prompt_mode.py",
        "serve/openshell_policy.yaml",
        "serve/nemoclaw_run.sh"
      ] do
    assert!.(Map.has_key?(pkg_map, required), "Missing required package file #{required}")
  end

  test_cfg = Jason.decode!(pkg_map["rerun/test.json"])
  assert_eq!.(test_cfg["inference_prompt_mode"], "no_skill", "top-level inference_prompt_mode")
  assert_eq!.(test_cfg["openshell"]["within_boundary"], true, "openshell within_boundary")
  assert_eq!.(test_cfg["openshell"]["egress"], "deny_all", "openshell egress deny_all")
  assert_eq!.(test_cfg["openshell"]["non_root_uid"], 1000, "openshell non_root_uid 1000")

  assert_eq!.(
    test_cfg["training"]["inference_prompt_mode"],
    "no_skill",
    "nested inference_prompt_mode"
  )

  assert!.(
    is_map(test_cfg["replacement"]) and test_cfg["replacement"]["speedup_x"] == 5.0,
    "replacement ROI block"
  )

  assert!.(is_map(test_cfg["gate0"]) and test_cfg["gate0"]["qualified"] == true, "gate0 block")

  # Write real archive and cross-verify it with regents-cli's verify_and_inspect_archive!
  pkg_dir = Path.join(tmp_root, Package.name(model_job))
  pkg_tgz = Path.join(tmp_root, Package.name(model_job) <> ".tar.gz")
  Package.write!(pkg_files, pkg_dir, pkg_tgz, DateTime.to_unix(t_end))

  # regents-cli's checkout, in the nearest enclosing `repos/` folder. The two cross-repo
  # checks below need it, so the run stops here when there is none.
  regents_cli =
    __DIR__
    |> Path.split()
    |> Enum.scan(&Path.join(&2, &1))
    |> Enum.reverse()
    |> Enum.map(&Path.join([&1, "repos", "regents-cli"]))
    |> Enum.find(&File.dir?/1) ||
      raise "No regents-cli checkout in a repos/ folder above #{__DIR__}; the cross-repo checks cannot run."

  regents_cli_src = Path.join(regents_cli, "src")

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
  expected_serve = {"serve/vllm.sh", "serve/merge_lora.py", "serve/prime_deploy.toml", "serve/check_prompt_mode.py", "serve/openshell_policy.yaml", "serve/nemoclaw_run.sh"}
  assert expected_serve.issubset(rels), rels
  print("CROSS_REPO_REGENTS_CLI_VERIFIED_OK")
  """

  {rc_out, rc_code} =
    System.cmd(
      "uv",
      [
        "run",
        "--project",
        regents_cli,
        "python",
        "-c",
        cross_py,
        regents_cli_src,
        pkg_tgz
      ],
      stderr_to_stdout: true
    )

  assert_eq!.(rc_code, 0, "Cross-repo regents-cli verification failed: #{rc_out}")

  assert!.(
    String.contains?(rc_out, "CROSS_REPO_REGENTS_CLI_VERIFIED_OK"),
    "Missing cross-repo OK token: #{rc_out}"
  )

  # Attack 5a: Tamper held-out case bytes after recording -> MUST REFUSE
  File.write!(Path.join(pkg_ws, case_rel), ~s({"prompt":"TAMPERED","answer":"npm"}))

  assert!.(
    match?({:error, _}, Package.files(model_job)),
    "Tampered held-out case must be refused"
  )

  File.write!(Path.join(pkg_ws, case_rel), case_bytes)

  # Attack 5b: Leak service name ("uplift-factory") into report -> MUST REFUSE
  leaked_rep = "# Report from Uplift-Factory internal run\n"

  leaked_rep_art = %{
    mk_file.("#{step_folder.(final_step_id)}/report.md", leaked_rep)
    | kind: :report
  }

  leaked_job =
    update_in(model_job.steps, fn steps ->
      Enum.map(steps, fn
        %{kind: :model_final_test} = s -> %{s | artifacts: [leaked_rep_art]}
        s -> s
      end)
    end)

  assert!.(match?({:error, _}, Package.files(leaked_job)), "Service name leak must be refused")

  # Attack 5c: Leak user home directory into report -> MUST REFUSE
  home_rep = "# Report saved under #{System.user_home!()}/secret\n"
  home_rep_art = %{mk_file.("#{step_folder.(final_step_id)}/report.md", home_rep) | kind: :report}

  home_job =
    update_in(model_job.steps, fn steps ->
      Enum.map(steps, fn
        %{kind: :model_final_test} = s -> %{s | artifacts: [home_rep_art]}
        s -> s
      end)
    end)

  assert!.(match?({:error, _}, Package.files(home_job)), "Host home path leak must be refused")

  # Attack 5d: Exceed byte limit directly in CustomerPackage.files/2 -> MUST REFUSE
  assert!.(
    match?({:error, _}, CustomerPackage.files(model_job, 512)),
    "Over-limit package must fail in CustomerPackage.files/2"
  )

  IO.puts(
    "[PASS] 5. End-to-end uplift-package/2 + hostile package attacks + regents-cli cross-repo contract"
  )

  # ---------------------------------------------------------------------------
  # 6. Proper Scoring Rules (Brier / CRPS) & Exact Paired Permutation Test
  # ---------------------------------------------------------------------------
  assert_eq!.(Measurement.proper_scorer?("brier"), true, "brier proper scorer")
  assert_eq!.(Measurement.proper_scorer?("crps"), true, "crps proper scorer")
  assert_eq!.(Measurement.proper_scorer?("exact"), false, "exact not proper scorer")

  brier_args =
    Measurement.attempt_args(
      %{"set_kind" => "tasks", "set" => "cases", "case" => "c1", "skill" => nil},
      %{
        "runner" => "measure.py",
        "model" => "m",
        "ollama" => "http://127.0.0.1:11434",
        "temperature" => 1.0,
        "top_p" => 0.95,
        "max_tokens" => 512,
        "scorer" => "brier"
      },
      tmp_root
    )

  assert!.(
    "--scorer" in brier_args and "brier" in brier_args,
    "attempt_args passes --scorer brier"
  )

  base_1x = Map.new(1..10, &{"c#{&1}", [0.30]})
  cand_1x = Map.new(1..10, &{"c#{&1}", [0.05]})
  perm_1x = Measurement.paired_permutation_test(base_1x, cand_1x, rule: "brier")
  assert_eq!.(perm_1x["paired_test"], "exact_sign_flip", "exact sign flip for n<=14")
  assert!.(abs(perm_1x["p_value"] - 2 / 1024) < 1.0e-12, "exact p-value 2/1024")
  assert!.(perm_1x["delta"] < 0 and perm_1x["within_chance"] == false, "significant improvement")

  base_100x = Map.new(1..10, &{"c#{&1}", List.duplicate(0.30, 100)})
  cand_100x = Map.new(1..10, &{"c#{&1}", List.duplicate(0.05, 100)})
  perm_100x = Measurement.paired_permutation_test(base_100x, cand_100x, rule: "brier")

  assert!.(
    abs(perm_100x["p_value"] - perm_1x["p_value"]) < 1.0e-12,
    "anti-pseudoreplication invariant"
  )

  IO.puts(
    "[PASS] 6. Proper scoring rules (Brier/CRPS) & exact anti-pseudoreplication permutation test"
  )

  # ---------------------------------------------------------------------------
  # 7. Forecasting License Gate, Autopilot, uplift-package/2 + Customer Rerun + regents-cli
  # ---------------------------------------------------------------------------
  for ok_model <- [
        "classical/seasonal-naive",
        "classical/ets-damped",
        "amazon/chronos-bolt-small",
        "ibm-granite/granite-timeseries-ttm-r2"
      ] do
    assert_eq!.(Forecasting.allowed_model?(ok_model), true, "allowed model #{ok_model}")
  end

  for bad_model <- ["google/timesfm-3.0", "salesforce/moirai-2.0", "vendor/unknown", ""] do
    assert_eq!.(Forecasting.allowed_model?(bad_model), false, "refused model #{bad_model}")
  end

  fc_ws = Path.join(tmp_root, "fc_ws")
  fc_job_id = "33333333-4444-5555-6666-777777777777"
  fc_step_id = "step-fc-eval-1"
  fc_step_dir = Path.join([fc_ws, "jobs", fc_job_id, "steps", fc_step_id])
  File.mkdir_p!(fc_step_dir)

  fc_runner_dir = Path.expand("../../runners/forecasting", __DIR__)
  fc_sample_dir = Path.expand("../../samples/forecasting", __DIR__)
  fc_eval_json = Path.join(fc_step_dir, "forecast_eval.json")

  {fc_out, fc_rc} =
    System.cmd(
      "uv",
      [
        "run",
        "--frozen",
        "--offline",
        "--no-config",
        "--project",
        fc_runner_dir,
        "python",
        Path.join(fc_runner_dir, "evaluate.py"),
        "--dataset",
        fc_sample_dir,
        "--baseline",
        "classical/seasonal-naive",
        "--candidate",
        "classical/ets-damped",
        "--horizon",
        "7",
        "--season-length",
        "7",
        "--n-origins",
        "24",
        "--step-size",
        "3",
        "--cutoff-ratio",
        "0.7",
        "--improvement-bar",
        "0.1",
        "--split-dir",
        Path.join(fc_step_dir, "split"),
        "--report",
        fc_eval_json
      ],
      stderr_to_stdout: true
    )

  assert_eq!.(fc_rc, 0, "forecasting evaluate.py failed: #{fc_out}")
  fc_summary = fc_eval_json |> File.read!() |> Jason.decode!() |> Map.drop(["origins"])

  assert_eq!.(
    Forecasting.valid_signal_contract?(fc_summary["signal_contract"]),
    true,
    "valid signal_contract"
  )

  fc_mk_art = fn rel, kind ->
    full = Path.join(fc_ws, rel)
    bytes = File.read!(full)
    %{path: rel, sha256: sha256_fn.(bytes), size_bytes: byte_size(bytes), kind: kind}
  end

  fc_rep_rel = "jobs/#{fc_job_id}/steps/#{fc_step_id}/report.md"

  File.write!(
    Path.join(fc_ws, fc_rep_rel),
    "# Forecasting Report\n\nWalk-forward CRPS improved.\n"
  )

  fc_rep_art = fc_mk_art.(fc_rep_rel, :report)
  fc_train_art = fc_mk_art.("jobs/#{fc_job_id}/steps/#{fc_step_id}/split/train-series.csv", :file)
  fc_held_art = fc_mk_art.("jobs/#{fc_job_id}/steps/#{fc_step_id}/split/held-out.csv", :file)

  fc_job = %Job{
    id: fc_job_id,
    state: :reported,
    runbook: %{auto_deliver: true},
    project: %{
      kind: :forecasting,
      name: "grid-load-forecast",
      title: "Grid Load Forecast",
      workspace: fc_ws
    },
    forecast_terms: %{
      statement: "Beat seasonal naive on held-out CRPS",
      baseline_model: "classical/seasonal-naive",
      candidate_model: "classical/ets-damped",
      horizon: 7,
      season_length: 7,
      n_origins: 24,
      step_size: 3,
      cutoff_ratio: 0.7,
      improvement_bar: 0.1,
      level: 0.05
    },
    steps: [
      %{
        id: fc_step_id,
        job_id: fc_job_id,
        kind: :forecast_eval,
        inserted_at: t0,
        finished_at: t_end,
        artifacts: [fc_rep_art, fc_train_art, fc_held_art],
        summary: fc_summary
      }
    ]
  }

  assert_eq!.(
    Autopilot.may_deliver?(fc_job),
    {:ok, :deliver},
    "Autopilot approves valid forecasting job"
  )

  bad_lic_job =
    update_in(fc_job.steps, fn [s] ->
      [%{s | summary: put_in(s.summary, ["signal_contract", "model"], "google/timesfm-3.0")}]
    end)

  assert!.(
    match?({:escalate, _}, Autopilot.may_deliver?(bad_lic_job)),
    "Autopilot blocks non-commercial license"
  )

  assert!.(
    match?({:error, _}, Package.files(bad_lic_job)),
    "CustomerPackage refuses non-commercial license"
  )

  {:ok, fc_pkg_files} = Package.files(fc_job)
  fc_pkg_dir = Path.join(tmp_root, Package.name(fc_job))
  fc_pkg_tgz = Path.join(tmp_root, Package.name(fc_job) <> ".tar.gz")
  Package.write!(fc_pkg_files, fc_pkg_dir, fc_pkg_tgz, DateTime.to_unix(t_end))

  # Run customer_forecast_test.py directly inside the unpacked customer package!
  {rerun_out, rerun_rc} =
    System.cmd(
      "uv",
      ["run", "--frozen", "--offline", "--no-config", "python", "customer_forecast_test.py"],
      cd: Path.join(fc_pkg_dir, "rerun"),
      stderr_to_stdout: true
    )

  assert_eq!.(rerun_rc, 0, "Customer forecasting rerun failed: #{rerun_out}")

  assert!.(
    String.contains?(rerun_out, "verdict=improved"),
    "Expected improved customer rerun: #{rerun_out}"
  )

  fc_cross_py = """
  import hashlib, sys
  from pathlib import Path
  sys.path.insert(0, sys.argv[1])
  from regents_cli.techtree.commands.account import verify_and_inspect_archive
  raw = Path(sys.argv[2]).read_bytes()
  info = verify_and_inspect_archive(raw, expected_sha256=hashlib.sha256(raw).hexdigest(), expected_size=len(raw))
  assert info["sha256_verified"] is True, info
  assert info["schema"] == "uplift-package/2", info
  assert info["line"] == "forecasting", info
  rt = info["rerun_test"]
  assert rt["signal_contract"]["schema"] == "chainagent-signal/1", rt
  assert rt["scoring"]["paired_test"] == "diebold_mariano_hln_hac", rt
  print("FORECASTING_CROSS_REPO_VERIFIED_OK")
  """

  {fcr_out, fcr_rc} =
    System.cmd(
      "uv",
      [
        "run",
        "--project",
        regents_cli,
        "python",
        "-c",
        fc_cross_py,
        regents_cli_src,
        fc_pkg_tgz
      ],
      stderr_to_stdout: true
    )

  assert_eq!.(fcr_rc, 0, "Cross-repo forecasting regents-cli check failed: #{fcr_out}")

  assert!.(
    String.contains?(fcr_out, "FORECASTING_CROSS_REPO_VERIFIED_OK"),
    "Missing cross-repo token"
  )

  IO.puts(
    "[PASS] 7. Forecasting license gate, Autopilot, uplift-package/2, customer rerun & regents-cli cross-check"
  )

  # ---------------------------------------------------------------------------
  # 8. Everystate Trace Conformance Receipt, Autopilot & CustomerPackage Invariants
  # ---------------------------------------------------------------------------
  alias UpliftFactory.Factory.Measurement

  valid_single = %{
    "rule" => "everystate-conform",
    "conforms" => true,
    "valid" => true,
    "reward" => 1.0,
    "exit_code" => 0,
    "status" => "conforms",
    "steps" => 5
  }

  valid_invariant_fail = %{
    "rule" => "everystate-conform",
    "conforms" => false,
    "valid" => false,
    "reward" => 0.0,
    "exit_code" => 12,
    "status" => "invariant",
    "violated_invariant" => "NoOverBudget",
    "failing_line" => 3,
    "steps" => 2,
    "error" => "invariant violated (NoOverBudget) at line 3"
  }

  valid_aggregate = %{
    "rule" => "everystate-conform",
    "conforms" => false,
    "traces_conforming" => 1,
    "traces_checked" => 2
  }

  assert_eq!.(Measurement.valid_conformance?(valid_single), true, "valid single receipt passes")

  assert_eq!.(
    Measurement.valid_single_conformance?(valid_single),
    true,
    "valid single passes single check"
  )

  assert_eq!.(
    Measurement.valid_conformance?(valid_invariant_fail),
    true,
    "valid invariant fail passes"
  )

  assert_eq!.(Measurement.valid_conformance?(valid_aggregate), true, "valid aggregate passes")

  assert_eq!.(
    Measurement.valid_single_conformance?(valid_aggregate),
    false,
    "aggregate rejected as single-attempt receipt"
  )

  contradictory_receipts = [
    %{
      "rule" => "everystate-conform",
      "conforms" => false,
      "status" => "error",
      "exit_code" => 12
    },
    %{
      "rule" => "everystate-conform",
      "conforms" => false,
      "status" => "error",
      "exit_code" => 20
    },
    %{
      "rule" => "everystate-conform",
      "conforms" => false,
      "status" => "error",
      "exit_code" => -1
    },
    %{
      "rule" => "everystate-conform",
      "conforms" => false,
      "status" => "mismatch",
      "exit_code" => 20,
      "violated_invariant" => "NoOverBudget"
    },
    %{
      "rule" => "everystate-conform",
      "conforms" => false,
      "status" => "invariant",
      "exit_code" => 12
    },
    %{
      "rule" => "everystate-conform",
      "conforms" => false,
      "status" => "invalid",
      "exit_code" => -1,
      "failing_line" => 3
    },
    %{
      "rule" => "everystate-conform",
      "conforms" => false,
      "traces_conforming" => 1,
      "traces_checked" => 2,
      "status" => "invariant",
      "exit_code" => 12,
      "violated_invariant" => "NoOverBudget"
    },
    %{"rule" => "everystate-conform", "conforms" => false, "exit_code" => 20},
    %{"rule" => "everystate-conform", "conforms" => true, "status" => "conforms"}
  ]

  Enum.each(contradictory_receipts, fn bad ->
    assert_eq!.(
      Measurement.valid_conformance?(bad),
      false,
      "Contradictory receipt must fail: #{inspect(bad)}"
    )
  end)

  # Scrubbing private paths in public_conformance/1
  scrubbed =
    Measurement.public_conformance(
      Map.put(valid_invariant_fail, "error", "TLA+ spec not found: /Users/sean/secret.tla")
    )

  assert_eq!.(scrubbed["error"], "Invalid trace", "private error paths scrubbed")

  assert_eq!.(
    Measurement.public_conformance(valid_invariant_fail)["error"],
    "invariant violated (NoOverBudget) at line 3",
    "safe diagnostic preserved"
  )

  # Autopilot delivery gates for both :eval and :model with everystate-conform
  eval_missing_conf = %{
    escalation_reason: nil,
    runbook: %{auto_deliver: true},
    project: %{kind: :eval},
    steps: [
      %{
        kind: :eval_baseline,
        inserted_at: t0,
        finished_at: t0,
        summary: %{"scorer" => "everystate-conform"}
      }
    ]
  }

  assert!.(
    match?({:escalate, _}, Autopilot.may_deliver?(eval_missing_conf)),
    "Autopilot blocks eval missing conformance"
  )

  eval_mismatched_scorer = %{
    escalation_reason: nil,
    runbook: %{auto_deliver: true},
    project: %{kind: :eval},
    steps: [
      %{
        kind: :eval_baseline,
        inserted_at: t0,
        finished_at: t0,
        summary: %{"scorer" => "exact", "conformance" => valid_single}
      }
    ]
  }

  assert!.(
    match?({:escalate, _}, Autopilot.may_deliver?(eval_mismatched_scorer)),
    "Autopilot blocks mismatched scorer+conformance"
  )

  model_bad_conf = %{
    escalation_reason: nil,
    runbook: %{auto_deliver: true},
    project: %{kind: :model},
    steps: [
      %{
        kind: :training_gpu,
        inserted_at: t0,
        summary: %{"weights" => %{"files" => %{"a" => "b"}}}
      },
      %{
        kind: :model_final_test,
        inserted_at: t0,
        finished_at: t0,
        summary: %{"verdict" => "improved", "scorer" => "everystate-conform"}
      }
    ]
  }

  assert!.(
    match?({:escalate, _}, Autopilot.may_deliver?(model_bad_conf)),
    "Autopilot blocks model missing conformance"
  )

  # CustomerPackage rejects smuggled conformance on forecasting jobs!
  smuggled_fc_job =
    update_in(fc_job.steps, fn [s] ->
      [%{s | summary: Map.put(s.summary, "conformance", valid_single)}]
    end)

  assert!.(
    match?({:error, _}, Package.files(smuggled_fc_job)),
    "CustomerPackage refuses smuggled conformance on forecasting"
  )

  IO.puts(
    "[PASS] 8. Everystate conformance receipt validation, scrubbing, Autopilot & CustomerPackage anti-smuggling"
  )

  # ---------------------------------------------------------------------------
  # 9. Techtree 3-Rail Bridge Contract (Skills + Environments + Skill2Env + Promo Caps)
  # ---------------------------------------------------------------------------
  assert_eq!.(ManagedOrder.pilot_offer?("skills-pilot-x402-v1"), true, "skills x402 offer")
  assert_eq!.(ManagedOrder.pilot_offer?("skills-pilot-card-v1"), true, "skills card offer")
  assert_eq!.(ManagedOrder.pilot_offer?("environments-pilot-v3"), true, "env pilot offer")
  assert_eq!.(ManagedOrder.pilot_offer?("environments-uplift-v1"), true, "env uplift offer")
  assert_eq!.(ManagedOrder.pilot_offer?("unknown-uplift-v9"), false, "unknown uplift rejected")
  assert_eq!.(ManagedOrder.environment_offer?("environments-uplift-v1"), true, "env offer helper")
  assert_eq!.(ManagedOrder.environment_offer?("skills-pilot-x402-v1"), false, "skill not env")

  base_bridge_order = %{
    "manual_started_at" => "2026-12-14T12:00:00Z",
    "preferred_model" => "gemini-4-neon",
    "target_effort" => "high",
    "api_provider" => "gemini",
    "api_model" => "gemini-4-neon",
    "evaluation_mode" => "frontier_api",
    "env_mode" => "synthesized_skill2env",
    "synthesize_env" => true,
    "case_format" => "rubric",
    "repo_url" => "https://github.com/regents-ai/example",
    "payment_rail" => "stripe_checkout",
    "coupled_env_snapshots" => true,
    "success" => "Pass held-out verification"
  }

  # $1 Stripe promo card order MUST allow $20 (2_000 cents) internal COGS cap
  card_promo_order =
    Map.merge(base_bridge_order, %{
      "offer" => "skills-pilot-card-v1",
      "kind" => "skill",
      "quote_cents" => 100,
      "cogs_cap_cents" => 2_000,
      "runbook" => %{"auto_deliver" => false, "max_gpu_cents" => 2_000}
    })

  {:ok, card_runbook} = ManagedOrder.runbook(card_promo_order)
  assert_eq!.(card_runbook.max_gpu_cents, 2_000, "skills card $1 promo gets $20 COGS cap")
  assert_eq!.(card_runbook.target_effort, "high", "target_effort preserved")
  assert_eq!.(card_runbook.api_provider, "gemini", "api_provider preserved")
  assert_eq!.(card_runbook.api_model, "gemini-4-neon", "api_model preserved")
  assert_eq!.(card_runbook.evaluation_mode, "frontier_api", "evaluation_mode preserved")
  assert_eq!.(card_runbook.env_mode, "synthesized_skill2env", "env_mode preserved")
  assert_eq!.(card_runbook.synthesize_env, true, "synthesize_env preserved")
  assert_eq!.(card_runbook.case_format, "rubric", "case_format preserved")

  assert_eq!.(
    card_runbook.repo_url,
    "https://github.com/regents-ai/example",
    "repo_url preserved"
  )

  assert_eq!.(card_runbook.payment_rail, "stripe_checkout", "payment_rail preserved")
  assert_eq!.(card_runbook.coupled_env_snapshots, true, "coupled_env_snapshots preserved")

  # Over-cap skills order MUST fail closed
  assert_eq!.(
    ManagedOrder.runbook(
      card_promo_order
      |> Map.put("cogs_cap_cents", 2_001)
      |> Map.put("runbook", %{"auto_deliver" => false, "max_gpu_cents" => 2_001})
    ),
    {:error, :invalid_manual_start_or_price},
    "skills COGS cap > $20 rejected"
  )

  # Dynamic-price Environment Uplift ($10 promo and $899 standard, $75 COGS cap)
  for {quote_cents, cap_cents} <- [{1_000, 7_500}, {89_900, 7_500}] do
    env_order =
      Map.merge(base_bridge_order, %{
        "offer" => "environments-uplift-v1",
        "kind" => "environment",
        "quote_cents" => quote_cents,
        "cogs_cap_cents" => cap_cents,
        "runbook" => %{"auto_deliver" => false, "max_gpu_cents" => cap_cents},
        "env_mode" => "repo2rlenv",
        "synthesize_env" => false,
        "case_format" => "harbor"
      })

    {:ok, env_rb} = ManagedOrder.runbook(env_order)
    assert_eq!.(env_rb.managed_offer, "environments-uplift-v1", "env offer stored")
    assert_eq!.(env_rb.max_gpu_cents, cap_cents, "env COGS cap stored")
    assert_eq!.(env_rb.env_mode, "repo2rlenv", "env_mode stored")
    assert_eq!.(env_rb.case_format, "harbor", "case_format stored")
  end

  assert_eq!.(
    ManagedOrder.runbook(%{
      "offer" => "environments-uplift-v1",
      "kind" => "environment",
      "quote_cents" => 1_000,
      "cogs_cap_cents" => 7_501,
      "success" => "Oracle 1.0, no-op 0.0",
      "runbook" => %{"auto_deliver" => false, "max_gpu_cents" => 7_501},
      "manual_started_at" => "2026-12-14T12:00:00Z"
    }),
    {:error, :invalid_manual_start_or_price},
    "env COGS cap > $75 rejected"
  )

  assert_eq!.(
    ManagedOrder.runbook(%{
      "offer" => "environments-uplift-v1",
      "kind" => "environment",
      "quote_cents" => 90_000,
      "cogs_cap_cents" => 7_500,
      "success" => "Oracle 1.0, no-op 0.0",
      "runbook" => %{"auto_deliver" => false, "max_gpu_cents" => 7_500},
      "manual_started_at" => "2026-12-14T12:00:00Z"
    }),
    {:error, :invalid_manual_start_or_price},
    "env quote > $899 rejected"
  )

  # OrderBridge.check_pilot_material/2: Skill2Env zero-case vs supplied cases vs environment archive
  s2e_dir = Path.join(tmp_root, "bridge_s2e")
  File.mkdir_p!(s2e_dir)
  File.write!(Path.join(s2e_dir, "SKILL.md"), "# Skill\nDo exact work.\n")

  assert_eq!.(
    OrderBridge.check_pilot_material(
      %{skills_pilot_success: "ok", synthesize_env: true, env_mode: "synthesized_skill2env"},
      s2e_dir
    ),
    :ok,
    "Skill2Env accepts bare SKILL.md without cases/"
  )

  assert_eq!.(
    OrderBridge.check_pilot_material(
      %{skills_pilot_success: "ok", synthesize_env: false, env_mode: "supplied_cases"},
      s2e_dir
    ),
    {:error, :missing_pilot_cases},
    "Supplied-cases skill still requires cases/"
  )

  empty_dir = Path.join(tmp_root, "bridge_empty")
  File.mkdir_p!(empty_dir)

  assert_eq!.(
    OrderBridge.check_pilot_material(
      %{skills_pilot_success: "ok", synthesize_env: true},
      empty_dir
    ),
    {:error, :missing_skill_md},
    "Skill2Env still requires SKILL.md"
  )

  assert_eq!.(
    OrderBridge.check_pilot_material(%{managed_offer: "environments-uplift-v1"}, empty_dir),
    {:error, :missing_environment_material},
    "Empty environment bundle rejected"
  )

  env_repo_dir = Path.join(tmp_root, "bridge_env_repo")
  File.mkdir_p!(env_repo_dir)
  File.write!(Path.join(env_repo_dir, "README.md"), "# Repo under test\n")

  assert_eq!.(
    OrderBridge.check_pilot_material(%{managed_offer: "environments-uplift-v1"}, env_repo_dir),
    :ok,
    "Non-empty environment repo bundle accepted"
  )

  # Internal cost-key guard verification
  assert_eq!.(
    Package.has_internal_cost_key?(%{
      "order_id" => "abc",
      "nested" => %{"cogs_cap_cents" => 2_000}
    }),
    true,
    "internal cost key caught"
  )

  assert_eq!.(
    Package.has_internal_cost_key?(%{
      "order_id" => "abc",
      "offer" => "environments-uplift-v1",
      "payment_rail" => "stripe_checkout"
    }),
    false,
    "customer-safe fields allowed"
  )

  IO.puts(
    "[PASS] 9. Techtree 3-rail bridge contract (Skills + Environments + Skill2Env + promo COGS caps)"
  )

  # ---------------------------------------------------------------------------
  # 10. Model-Climb :inference track routing & placebo report invariants
  # ---------------------------------------------------------------------------
  inf_args =
    ModelClimbGpu.args(
      %{
        "track" => "inference",
        "study" => "jobs/j1/intake/model_climb",
        "title" => "Inference Opt",
        "statement" => "Test norm-topk",
        "gpu" => "G4",
        "max_cu" => 100.0,
        "rollout_max_tokens" => 4096,
        "improvement_bar" => 3.0,
        "level" => 0.05
      },
      tmp_root,
      Path.join(tmp_root, "inf_out")
    )

  assert!.(
    String.ends_with?(hd(inf_args), "run_inference_opt.py"),
    "track=inference must route to run_inference_opt.py, got #{inspect(hd(inf_args))}"
  )

  assert!.(
    "--max-tokens" in inf_args and "4096" in inf_args,
    "track=inference passes --max-tokens"
  )

  inf_ws = Path.join(tmp_root, "inf_ws")
  inf_job_id = "33333333-4444-5555-6666-777777777777"
  inf_intake = Path.join([inf_ws, "jobs", inf_job_id, "intake", "model_climb"])
  File.mkdir_p!(inf_intake)
  File.write!(Path.join(inf_intake, "description.md"), "Inference climb study.\n")

  inf_md =
    ModelClimbLocal.markdown(
      %{
        id: inf_job_id,
        project: %{title: "Inference Opt", workspace: inf_ws},
        model_climb_terms: %{
          agreed_by: "tester",
          agreed_at: t0,
          statement: "Dynamic norm-topk with placebo audit",
          track: :inference,
          backend: :local,
          gpu: nil,
          improvement_bar: 3.0,
          level: 0.05
        }
      },
      %{
        "study" => %{
          "track" => "inference",
          "model_config_id" => "qwen4-alexandria-k16-dynamic",
          "parent_version_id" => "v1",
          "parent_content_hash" => "abc",
          "metric" => "accuracy_percent",
          "direction" => "higher_is_better"
        },
        "evaluation" => %{
          "verdict" => "not_improved",
          "baseline_score" => 75.0,
          "candidate_score" => 82.0,
          "delta" => 7.0,
          "signed_gain" => 7.0,
          "p_value" => 0.01,
          "results" => %{"release_gate" => "fail", "outcome" => "uplift"},
          "uncertainty" => %{
            "method" => "bootstrap",
            "confidence" => 0.95,
            "interval_low" => 2.0,
            "interval_high" => 12.0
          },
          "paired_outcomes" => %{
            "cases" => 40,
            "both_correct" => 30,
            "candidate_only_correct" => 8,
            "base_only_correct" => 0,
            "neither_correct" => 2
          },
          "breakdown_rows" => []
        },
        "artifact" => %{
          "name" => "hook",
          "schema_version" => "techtree.inference-hook.v1",
          "format" => "inference-hook",
          "size_bytes" => 1024,
          "modified_tensors" => 0,
          "sha256" => "deadbeef"
        },
        "proof" => %{
          "path" => "proof.model-climb.v1alpha1.json",
          "schema_version" => "techtree.model-climb.proof.v1alpha1",
          "report_digest" => "sha256:rep",
          "payload_digest" => "sha256:pay",
          "signer_key_id" => "k1",
          "catalog_entry_path" => "catalog_entry.json"
        },
        "efficiency" => %{
          "has_telemetry" => true,
          "baseline" => %{
            "mean_output_tokens" => 1030.0,
            "median_thinking_tokens" => 780.0,
            "truncations" => 0,
            "raw_tok_per_s" => 82.0,
            "wall_seconds_per_solved" => 16.8
          },
          "candidate" => %{
            "mean_output_tokens" => 845.0,
            "median_thinking_tokens" => 610.0,
            "truncations" => 0,
            "raw_tok_per_s" => 77.8,
            "wall_seconds_per_solved" => 11.47
          },
          "deltas" => %{
            "output_tokens_pct" => -17.96,
            "raw_tok_per_s_pct" => -5.12,
            "wall_seconds_per_solved_pct" => -31.73
          }
        },
        "footprint" => %{
          "valid" => true,
          "accounting" => %{
            "total_storage_bytes" => 21_500_000_000,
            "backbone_storage_bytes" => 9_980_000_000,
            "embedding_table_bytes" => 11_520_000_000,
            "gpu_vram_bytes" => 22_500_000_000,
            "cpu_ram_bytes" => 2_000_000_000,
            "active_params" => 3_000_000_000,
            "total_params" => 35_000_000_000
          }
        },
        "placebo_audit" => %{
          "passed" => false,
          "total_arms" => 0,
          "total_placebos" => 0,
          "promoted_placebos" => 0,
          "placebo_false_discovery_rate" => nil,
          "findings" => ["missing placebo_schedule.json"]
        }
      }
    )

  assert!.(
    String.contains?(inf_md, "## Efficiency & Footprint Accounting"),
    "efficiency section rendered"
  )

  assert!.(String.contains?(inf_md, "## Placebo Control Audit"), "placebo audit section rendered")
  assert!.(String.contains?(inf_md, "FDR `n/a`"), "nil FDR rendered as n/a")
  assert!.(String.contains?(inf_md, "missing placebo_schedule.json"), "placebo findings rendered")

  IO.puts(
    "[PASS] 10. Model-Climb :inference track routing & fail-closed placebo markdown invariants"
  )

  IO.puts("ALL_ELIXIR_INVARIANTS_PASSED")
after
  File.rm_rf!(tmp_root)
end
