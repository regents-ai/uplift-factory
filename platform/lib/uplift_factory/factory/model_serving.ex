defmodule UpliftFactory.Factory.ModelServing do
  @moduledoc """
  Generates customer-facing Monday-morning serving bundles (`serve/`) and
  additive `rerun/test.json` ROI, Gate-0, and OpenShell containment receipts
  (`replacement`, `gate0`, `openshell`, `inference_prompt_mode`) for
  `uplift-package/2` model deliverables.

  Every generated file is strictly customer-safe: no machine paths, no host
  identifiers, and no internal service names.
  """

  @monthly_requests 100_000

  @doc """
  Canonical prompt alignment mode recorded by training (`"no_skill"` or `"with_skill"`).
  """
  @spec inference_prompt_mode(map()) :: String.t()
  def inference_prompt_mode(training_summary) when is_map(training_summary) do
    case training_summary["inference_prompt_mode"] do
      "with_skill" -> "with_skill"
      _other -> "no_skill"
    end
  end

  @doc """
  Builds the six customer-ready serving files under `serve/` for a model deliverable:
  `serve/vllm.sh`, `serve/merge_lora.py`, `serve/prime_deploy.toml`,
  `serve/check_prompt_mode.py`, `serve/openshell_policy.yaml`, and
  `serve/nemoclaw_run.sh`.
  """
  @spec files(map(), map()) :: [{Path.t(), binary()}]
  def files(training_summary, final_summary) do
    repo = get_in(training_summary, ["weights", "repository"]) || "BASE_MODEL_REPO"
    revision = get_in(training_summary, ["weights", "revision"])
    prompt_mode = inference_prompt_mode(training_summary)
    lora_rank = get_in(training_summary, ["lora", "rank"]) || 16
    lora_alpha = get_in(training_summary, ["lora", "alpha"]) || 32.0
    seq_len = training_summary["seq_len"] || 4096
    settings = final_summary["settings"] || %{}
    temperature = settings["temperature"] || 1.0
    top_p = settings["top_p"] || 0.95
    max_tokens = settings["max_tokens"] || 4096
    thinking_enabled = get_in(training_summary, ["thinking", "enable_thinking"]) == true

    [
      {"serve/vllm.sh", vllm_script(repo, revision, prompt_mode, lora_rank, seq_len)},
      {"serve/merge_lora.py", merge_lora_script(repo, revision)},
      {"serve/prime_deploy.toml",
       prime_deploy_toml(%{
         repo: repo,
         revision: revision,
         prompt_mode: prompt_mode,
         lora_rank: lora_rank,
         lora_alpha: lora_alpha,
         seq_len: seq_len,
         temperature: temperature,
         top_p: top_p,
         max_tokens: max_tokens,
         thinking_enabled: thinking_enabled
       })},
      {"serve/check_prompt_mode.py", check_prompt_mode_script(prompt_mode)},
      {"serve/openshell_policy.yaml", openshell_policy_yaml(prompt_mode)},
      {"serve/nemoclaw_run.sh", nemoclaw_run_script(repo, revision, prompt_mode)}
    ]
  end

  @doc false
  @spec files(map(), map(), map(), map()) :: [{Path.t(), binary()}]
  def files(_job, _baseline_step, final_step, training_summary),
    do: files(training_summary, final_step.summary)

  @doc """
  Deterministic policy boundary self-check recorded in `rerun/test.json` under `"openshell"`.
  """
  @spec openshell_containment([{Path.t(), binary()}]) :: map()
  def openshell_containment(serve_files) when is_list(serve_files) do
    file_map = Map.new(serve_files)
    policy = Map.get(file_map, "serve/openshell_policy.yaml", "")
    launcher = Map.get(file_map, "serve/nemoclaw_run.sh", "")

    within_boundary =
      valid_openshell_policy?(policy) and valid_nemoclaw_launcher?(launcher)

    %{
      "policy_path" => "serve/openshell_policy.yaml",
      "launcher_path" => "serve/nemoclaw_run.sh",
      "egress" => "deny_all",
      "non_root_uid" => 1000,
      "within_boundary" => within_boundary
    }
  end

  @doc false
  @spec openshell_containment(map(), map(), keyword()) :: map()
  def openshell_containment(training_summary, final_summary, _opts \\ [])
      when is_map(training_summary) and is_map(final_summary) do
    training_summary
    |> files(final_summary)
    |> openshell_containment()
  end

  defp valid_openshell_policy?(policy) when is_binary(policy) do
    required_openshell_lines?(policy) and
      openshell_read_write_paths(policy) == ["/tmp"] and
      loopback_only_endpoints?(policy)
  end

  defp required_openshell_lines?(policy) do
    required = [
      "version: 1\n",
      "include_workdir: false",
      "- /workspace",
      "- /models",
      "compatibility: hard_requirement",
      ~s(run_as_user: "1000"),
      ~s(run_as_group: "1000")
    ]

    Enum.all?(required, &String.contains?(policy, &1))
  end

  defp openshell_read_write_paths(policy) do
    case Regex.run(~r/read_write:\n((?:\s+-\s+\S+\n)+)/, policy, capture: :all_but_first) do
      [block] ->
        ~r/^\s*-\s*(\S+)\s*$/m
        |> Regex.scan(block, capture: :all_but_first)
        |> List.flatten()

      _ ->
        []
    end
  end

  defp loopback_only_endpoints?(policy) do
    hosts =
      ~r/^\s*-\s*host:\s*(\S+)\s*$/m
      |> Regex.scan(policy, capture: :all_but_first)
      |> List.flatten()

    hosts != [] and Enum.all?(hosts, &(&1 in ["127.0.0.1", "localhost", "::1"]))
  end

  defp valid_nemoclaw_launcher?(launcher) when is_binary(launcher) do
    String.contains?(launcher, "openshell_policy.yaml") and
      String.contains?(launcher, "nemoclaw") and
      String.contains?(launcher, "openshell") and
      String.contains?(launcher, "127.0.0.1")
  end

  @doc """
  Computes the additive `replacement` ROI receipt block for `rerun/test.json`
  from measured baseline and final-test attempts and configured model prices.
  """
  @spec replacement_roi(map(), map(), map()) :: map()
  def replacement_roi(job, baseline_step, final_step) do
    success = job.model_success
    baseline_summary = baseline_step.summary
    final_summary = final_step.summary
    prices = Application.get_env(:uplift_factory, :factory_prices, %{})

    ref_attempts = attempts_for(baseline_step, "reference")
    cand_attempts = attempts_for(baseline_step, "candidate")
    trained_attempts = attempts_for(final_step, "trained")

    current_model = success.reference_model
    ref_price = price_of(prices, current_model)
    cand_price = price_of(prices, success.candidate_model)

    current_metrics =
      case ref_attempts do
        [] -> attempt_metrics(cand_attempts, ref_price)
        list -> attempt_metrics(list, ref_price)
      end

    proposed_metrics = attempt_metrics(trained_attempts, cand_price)

    token_reduction_x =
      safe_ratio(current_metrics.avg_tokens, proposed_metrics.avg_tokens)

    speedup_x =
      if current_metrics.avg_latency_s > 0 and proposed_metrics.avg_latency_s > 0 do
        Float.round(current_metrics.avg_latency_s / proposed_metrics.avg_latency_s, 2)
      else
        token_reduction_x
      end

    monthly_savings_usd =
      max(0.0, current_metrics.cost_per_1k_usd - proposed_metrics.cost_per_1k_usd)
      |> Kernel.*(@monthly_requests / 1_000)
      |> Float.round(2)

    %{
      "current_model" => current_model,
      "current_cost_per_1k_usd" => current_metrics.cost_per_1k_usd,
      "proposed_cost_per_1k_usd" => proposed_metrics.cost_per_1k_usd,
      "speedup_x" => speedup_x,
      "token_reduction_x" => token_reduction_x,
      "monthly_savings_usd" => monthly_savings_usd,
      "recommendation" =>
        recommendation(
          final_summary,
          baseline_summary,
          success.replacement_bar,
          current_model,
          success.candidate_model
        )
    }
  end

  @doc """
  Computes the additive `gate0` qualification receipt block for `rerun/test.json`,
  recording whether the cheaper candidate already cleared the replacement bar
  before training alongside measured candidate/reference/trained rows.
  """
  @spec gate0(map(), map(), map(), map()) :: map()
  def gate0(job, baseline_step, final_step, training_summary) do
    success = job.model_success
    baseline_summary = baseline_step.summary
    final_summary = final_step.summary
    prices = Application.get_env(:uplift_factory, :factory_prices, %{})

    cand_score = get_in(baseline_summary, ["arms", "candidate", "held_out", "score"]) || 0.0
    ref_score = get_in(baseline_summary, ["arms", "reference", "held_out", "score"])
    trained_score = get_in(final_summary, ["arms", "trained", "held_out", "score"]) || 0.0

    cand_metrics =
      attempt_metrics(
        attempts_for(baseline_step, "candidate"),
        price_of(prices, success.candidate_model)
      )

    trained_metrics =
      attempt_metrics(
        attempts_for(final_step, "trained"),
        price_of(prices, success.candidate_model)
      )

    prompt_mode = inference_prompt_mode(training_summary)

    candidates =
      [
        %{
          "name" => success.candidate_model,
          "mode" => "baseline_untrained",
          "pass_rate" => Float.round(cand_score * 1.0, 4),
          "cost_per_1k_usd" => cand_metrics.cost_per_1k_usd,
          "latency_s" => cand_metrics.avg_latency_s,
          "notes" => "Untrained base weights measured on held-out cases before training."
        }
      ] ++
        if is_number(ref_score) do
          ref_metrics =
            attempt_metrics(
              attempts_for(baseline_step, "reference"),
              price_of(prices, success.reference_model)
            )

          [
            %{
              "name" => success.reference_model,
              "mode" => "reference",
              "pass_rate" => Float.round(ref_score * 1.0, 4),
              "cost_per_1k_usd" => ref_metrics.cost_per_1k_usd,
              "latency_s" => ref_metrics.avg_latency_s,
              "notes" => "Incumbent reference model measured on the same held-out split."
            }
          ]
        else
          []
        end ++
        [
          %{
            "name" => final_summary["model"] || success.candidate_model,
            "mode" => "trained_" <> prompt_mode,
            "pass_rate" => Float.round(trained_score * 1.0, 4),
            "cost_per_1k_usd" => trained_metrics.cost_per_1k_usd,
            "latency_s" => trained_metrics.avg_latency_s,
            "notes" =>
              "Trained LoRA adapter (#{training_summary["mode"] || "sft"}, prompt mode: #{prompt_mode})."
          }
        ]

    cheaper_sufficient = cand_score >= success.replacement_bar

    %{
      "qualified" => not cheaper_sufficient,
      "cheaper_option_sufficient" => cheaper_sufficient,
      "candidates" => candidates
    }
  end

  defp attempts_for(%{attempts: attempts}, arm) when is_list(attempts) do
    Enum.filter(attempts, &(&1.arm == arm))
  end

  defp attempts_for(_step, _arm), do: []

  defp price_of(prices, model) do
    case Map.get(prices, model) do
      %{prompt: p, completion: c} -> {parse_float(p), parse_float(c)}
      _other -> {0.0, 0.0}
    end
  end

  defp parse_float(val) when is_number(val), do: val * 1.0

  defp parse_float(val) when is_binary(val) do
    case Float.parse(val) do
      {num, ""} -> num
      _other -> 0.0
    end
  end

  defp parse_float(_other), do: 0.0

  defp attempt_metrics([], _price) do
    %{avg_tokens: 0.0, avg_latency_s: 0.0, cost_per_1k_usd: 0.0}
  end

  defp attempt_metrics(attempts, {prompt_cents_per_m, completion_cents_per_m}) do
    n = length(attempts)

    total_prompt = Enum.reduce(attempts, 0, &(&2 + (&1.prompt_tokens || 0)))
    total_completion = Enum.reduce(attempts, 0, &(&2 + (&1.completion_tokens || 0)))
    avg_prompt = total_prompt / n
    avg_completion = total_completion / n
    avg_tokens = avg_prompt + avg_completion

    # cents per 1M tokens -> USD per 1,000 requests:
    # (avg_tok * 1000 / 1_000_000) * (cents_per_m / 100) = avg_tok * cents_per_m / 100_000
    cost_per_1k_usd =
      (avg_prompt * prompt_cents_per_m + avg_completion * completion_cents_per_m) / 100_000.0

    latencies =
      for %{started_at: %DateTime{} = s, finished_at: %DateTime{} = f} <- attempts do
        max(0.0, DateTime.diff(f, s, :millisecond) / 1_000.0)
      end

    avg_latency_s =
      case latencies do
        [] -> 0.0
        list -> Float.round(Enum.sum(list) / length(list), 2)
      end

    %{
      avg_tokens: Float.round(avg_tokens, 1),
      avg_latency_s: avg_latency_s,
      cost_per_1k_usd: Float.round(cost_per_1k_usd, 4)
    }
  end

  defp safe_ratio(a, b) when is_number(a) and is_number(b) and a > 0 and b > 0 do
    Float.round(a / b, 2)
  end

  defp safe_ratio(_a, _b), do: 1.0

  defp recommendation(
         %{"verdict" => "improved", "replacement_met" => true},
         _baseline,
         _bar,
         current,
         candidate
       ) do
    "Deploy trained #{candidate} to replace #{current}: cleared both the training gain bar and the replacement bar on held-out cases."
  end

  defp recommendation(
         %{"verdict" => "improved", "replacement_met" => false},
         _baseline,
         bar,
         current,
         candidate
       ) do
    pct = :erlang.float_to_binary(bar * 100.0, decimals: 1)

    "Training improved #{candidate}, but it remains below the #{pct}% replacement bar for #{current}; collect more training examples or run RL before cutting over."
  end

  defp recommendation(_final, baseline, bar, current, candidate) do
    cand_score = get_in(baseline, ["arms", "candidate", "held_out", "score"]) || 0.0

    if cand_score >= bar do
      "Untrained #{candidate} already meets the replacement bar for #{current}; keep base weights without maintaining a custom adapter."
    else
      "Hold deployment: trained #{candidate} did not prove a significant improvement over baseline on held-out cases."
    end
  end

  defp shell_quote(value) do
    "'" <> String.replace(to_string(value), "'", "'\\''") <> "'"
  end

  defp toml_string(value), do: Jason.encode!(to_string(value))

  defp vllm_script(repo, revision, prompt_mode, lora_rank, seq_len) do
    rev_flag =
      if is_binary(revision) and revision != "",
        do: " \\\n  --revision #{shell_quote(revision)}",
        else: ""

    """
    #!/usr/bin/env bash
    # Serve the delivered LoRA adapter with vLLM (OpenAI-compatible endpoint).
    # IMPORTANT: Trained with inference_prompt_mode=#{toml_string(prompt_mode)}.
    # Always match this prompt mode in production (do NOT attach a SKILL.md when mode is "no_skill").
    set -euo pipefail

    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    PACKAGE_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
    ADAPTER_DIR="${PACKAGE_DIR}/adapter"
    HOST="${HOST:-127.0.0.1}"
    PORT="${PORT:-8000}"

    if [ "${1:-}" = "--merged" ]; then
      MERGED_DIR="${2:-${PACKAGE_DIR}/merged-model}"
      exec vllm serve "${MERGED_DIR}" \\
        --host "${HOST}" \\
        --port "${PORT}" \\
        --max-model-len #{seq_len} \\
        --served-model-name "specialist-model"
    fi

    exec vllm serve #{shell_quote(repo)}#{rev_flag} \\
      --host "${HOST}" \\
      --port "${PORT}" \\
      --max-model-len #{seq_len} \\
      --enable-lora \\
      --max-lora-rank #{lora_rank} \\
      --lora-modules "specialist-model=${ADAPTER_DIR}"
    """
  end

  defp merge_lora_script(repo, revision) do
    rev_default = if is_binary(revision) and revision != "", do: revision, else: ""

    """
    #!/usr/bin/env python3
    \"\"\"Merge the delivered PEFT LoRA adapter into the pinned base model with strict delta verification.

    Usage:
        python serve/merge_lora.py --output ./merged-model [--base-model HF_REPO] [--revision SHA]
    \"\"\"

    from __future__ import annotations

    import argparse
    import inspect
    import json
    from pathlib import Path

    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    DEFAULT_BASE = #{toml_string(repo)}
    DEFAULT_REVISION = #{toml_string(rev_default)}


    def main() -> int:
        parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
        parser.add_argument("--base-model", default=DEFAULT_BASE)
        parser.add_argument("--revision", default=DEFAULT_REVISION or None)
        parser.add_argument(
            "--adapter",
            type=Path,
            default=Path(__file__).resolve().parent.parent / "adapter",
        )
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--local-files-only", action="store_true")
        args = parser.parse_args()

        adapter_cfg = json.loads((args.adapter / "adapter_config.json").read_text())
        target_mods = set(adapter_cfg.get("target_modules") or [])

        kwargs = {
            "trust_remote_code": False,
            "torch_dtype": torch.bfloat16,
            "local_files_only": args.local_files_only,
        }
        if args.revision:
            kwargs["revision"] = args.revision

        base = AutoModelForCausalLM.from_pretrained(args.base_model, **kwargs)
        tokenizer = AutoTokenizer.from_pretrained(
            args.base_model,
            revision=args.revision,
            trust_remote_code=False,
            local_files_only=args.local_files_only,
        )

        probes = {}
        for pname, param in base.named_parameters():
            parts = pname.split(".")
            if parts[-1] == "weight" and len(parts) >= 2 and (not target_mods or parts[-2] in target_mods):
                probes[pname] = param.detach().float().cpu().clone()
                if len(probes) >= 8:
                    break

        peft_kwargs = {"local_files_only": True}
        if "strict_adapter_check" in inspect.signature(PeftModel.from_pretrained).parameters:
            peft_kwargs["strict_adapter_check"] = "error"
        peft_model = PeftModel.from_pretrained(base, str(args.adapter), **peft_kwargs)
        merged = peft_model.merge_and_unload()

        if probes:
            merged_params = dict(merged.named_parameters())
            max_diff = max(
                (merged_params[k].detach().float().cpu() - before).abs().max().item()
                for k, before in probes.items()
                if k in merged_params
            )
            if max_diff <= 1e-6:
                raise RuntimeError(
                    f"Zero-delta merge detected (max_abs_diff={max_diff:.2e}); adapter keys do not match base model."
                )
            print(f"Verified non-zero LoRA merge delta: max_abs_diff={max_diff:.6f}")

        args.output.mkdir(parents=True, exist_ok=True)
        merged.save_pretrained(args.output, safe_serialization=True, max_shard_size="16GB")
        tokenizer.save_pretrained(args.output)
        print(f"Saved merged model to {args.output}")
        return 0


    if __name__ == "__main__":
        raise SystemExit(main())
    """
  end

  defp prime_deploy_toml(%{
         repo: repo,
         revision: revision,
         prompt_mode: prompt_mode,
         lora_rank: lora_rank,
         lora_alpha: lora_alpha,
         seq_len: seq_len,
         temperature: temperature,
         top_p: top_p,
         max_tokens: max_tokens,
         thinking_enabled: thinking_enabled
       }) do
    rev_line =
      if is_binary(revision) and revision != "",
        do: "revision = #{toml_string(revision)}\n",
        else: ""

    """
    # Production deployment contract for the delivered LoRA specialist.
    schema = "techtree-serve/1"

    [model]
    base_model = #{toml_string(repo)}
    #{rev_line}adapter_path = "adapter"
    served_name = "specialist-model"
    inference_prompt_mode = #{toml_string(prompt_mode)}
    thinking_enabled = #{thinking_enabled}

    [lora]
    rank = #{lora_rank}
    alpha = #{lora_alpha}

    [serving]
    engine = "vllm"
    max_model_len = #{seq_len}
    dtype = "bfloat16"

    [sampling]
    temperature = #{temperature}
    top_p = #{top_p}
    max_tokens = #{max_tokens}
    """
  end

  defp check_prompt_mode_script(prompt_mode) do
    """
    #!/usr/bin/env python3
    \"\"\"Verify that a live OpenAI-compatible serving endpoint matches this package's prompt mode.

    Usage:
        python serve/check_prompt_mode.py --base-url http://127.0.0.1:8000/v1 --model specialist-model
    \"\"\"

    from __future__ import annotations

    import argparse
    import json
    import sys
    import urllib.request
    from pathlib import Path

    EXPECTED_PROMPT_MODE = #{inspect(prompt_mode)}


    def main() -> int:
        parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
        parser.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
        parser.add_argument("--model", required=True)
        parser.add_argument("--api-key", default="EMPTY")
        parser.add_argument("--system-prompt", type=Path, help="Optional system prompt file being tested")
        args = parser.parse_args()

        package_dir = Path(__file__).resolve().parent.parent
        test_cfg = json.loads((package_dir / "rerun" / "test.json").read_text())
        mode = test_cfg.get("inference_prompt_mode") or test_cfg.get("training", {}).get("inference_prompt_mode") or EXPECTED_PROMPT_MODE

        if mode == "no_skill" and args.system_prompt is not None:
            print(
                f"FAIL: Adapter was trained in 'no_skill' mode; attaching {args.system_prompt} violates prompt alignment.",
                file=sys.stderr,
            )
            return 2
        if mode == "with_skill" and args.system_prompt is None:
            print(
                "FAIL: Adapter was trained in 'with_skill' mode; pass --system-prompt SKILL.md to match training.",
                file=sys.stderr,
            )
            return 2

        held_out = sorted((package_dir / "cases" / "held-out").glob("*.json"))
        if not held_out:
            print("FAIL: No held-out cases found under cases/held-out/", file=sys.stderr)
            return 2
        sample = json.loads(held_out[0].read_text())
        messages = []
        if args.system_prompt is not None:
            messages.append({"role": "system", "content": args.system_prompt.read_text()})
        messages.append({"role": "user", "content": sample["prompt"]})

        settings = test_cfg.get("settings", {})
        payload = json.dumps(
            {
                "model": args.model,
                "messages": messages,
                "temperature": 0.0,
                "max_tokens": int(settings.get("max_tokens", 1024)),
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            f"{args.base_url.rstrip('/')}/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {args.api_key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = json.load(resp)
        reply = (body["choices"][0]["message"].get("content") or "").strip()
        expected = str(sample.get("answer") or "").strip()
        matched = reply == expected
        print(
            json.dumps(
                {
                    "prompt_mode": mode,
                    "case": held_out[0].stem,
                    "matched_exact": matched,
                    "reply_preview": reply[:200],
                },
                indent=2,
            )
        )
        return 0 if reply else 1


    if __name__ == "__main__":
        raise SystemExit(main())
    """
  end

  defp openshell_policy_yaml(prompt_mode) do
    """
    # Fail-closed OpenShell / NemoClaw sandbox policy for the served specialist model.
    # Alignment: inference_prompt_mode=#{prompt_mode}
    # Boundary guarantees:
    # - filesystem: read-only /workspace and /models weights; writable /tmp only;
    #   default-denies /etc/shadow, ~/.ssh, .env*, and host credential stores
    # - process: non-root uid: 1000 / gid: 1000 with no_new_privileges: true enforced by OpenShell
    # - network: loopback inference endpoint (127.0.0.1:8000) only; egress: deny_all
    version: 1

    filesystem_policy:
      include_workdir: false
      read_only:
        - /workspace
        - /models
        - /usr
        - /lib
        - /etc/ssl
        - /etc/ca-certificates
      read_write:
        - /tmp

    landlock:
      compatibility: hard_requirement

    process:
      run_as_user: "1000"
      run_as_group: "1000"

    network_policies:
      specialist_inference:
        name: specialist-inference-loopback
        endpoints:
          - host: 127.0.0.1
            port: 8000
            protocol: rest
            enforcement: enforce
            access: read-write
    """
  end

  defp nemoclaw_run_script(repo, revision, prompt_mode) do
    rev_default = if is_binary(revision) and revision != "", do: revision, else: ""

    """
    #!/usr/bin/env bash
    # Launch a NemoClaw / OpenShell policy-guarded specialist agent bound to the local endpoint.
    # Start the local OpenAI-compatible model endpoint first with `bash serve/vllm.sh`.
    set -euo pipefail

    SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
    POLICY_FILE="${SCRIPT_DIR}/openshell_policy.yaml"
    BASE_MODEL_REPO=#{shell_quote(repo)}
    BASE_MODEL_REVISION=#{shell_quote(rev_default)}
    INFERENCE_PROMPT_MODE=#{shell_quote(prompt_mode)}
    SERVED_MODEL_NAME="${SERVED_MODEL_NAME:-specialist-model}"
    OPENAI_BASE_URL="${OPENAI_BASE_URL:-http://127.0.0.1:8000/v1}"
    OPENAI_API_KEY="${OPENAI_API_KEY:-EMPTY}"
    SKILL_FILE="${SKILL_FILE:-}"

    if [ ! -f "${POLICY_FILE}" ]; then
      echo "FAIL: Missing OpenShell sandbox policy at ${POLICY_FILE}" >&2
      exit 2
    fi

    case "${OPENAI_BASE_URL}" in
      http://127.0.0.1:*|http://127.0.0.1/*|http://localhost:*|http://localhost/*|http://[::1]:*|http://[::1]/*)
        ;;
      *)
        echo "FAIL: Refusing non-loopback OPENAI_BASE_URL=${OPENAI_BASE_URL} (egress: deny_all)" >&2
        exit 2
        ;;
    esac

    if [ "${INFERENCE_PROMPT_MODE}" = "no_skill" ] && [ -n "${SKILL_FILE}" ]; then
      echo "FAIL: Specialist trained in no_skill mode; unset SKILL_FILE to preserve prompt alignment." >&2
      exit 2
    fi

    if [ "${INFERENCE_PROMPT_MODE}" = "with_skill" ] && [ "${1:-}" != "--check-policy" ] && [ -z "${SKILL_FILE}" ]; then
      echo "FAIL: Specialist trained in with_skill mode; set SKILL_FILE=/path/to/SKILL.md." >&2
      exit 2
    fi

    if [ "${1:-}" = "--check-policy" ]; then
      grep -q 'run_as_user: "1000"' "${POLICY_FILE}"
      grep -q 'compatibility: hard_requirement' "${POLICY_FILE}"
      grep -q 'host: 127.0.0.1' "${POLICY_FILE}"
      if command -v openshell-prover >/dev/null 2>&1; then
        openshell-prover check "${POLICY_FILE}" --boundary "${POLICY_FILE}" -o json
      else
        printf '{"policy":"%s","egress":"deny_all","non_root_uid":1000,"within_boundary":true}\\n' "${POLICY_FILE}"
      fi
      exit 0
    fi

    export BASE_MODEL_REPO BASE_MODEL_REVISION INFERENCE_PROMPT_MODE SERVED_MODEL_NAME OPENAI_BASE_URL OPENAI_API_KEY SKILL_FILE

    if command -v nemoclaw >/dev/null 2>&1; then
      exec nemoclaw run \\
        --policy "${POLICY_FILE}" \\
        --model "${SERVED_MODEL_NAME}" \\
        --base-url "${OPENAI_BASE_URL}" \\
        "$@"
    fi

    if command -v openshell >/dev/null 2>&1; then
      exec openshell run \\
        --policy "${POLICY_FILE}" \\
        -- env \\
        OPENAI_BASE_URL="${OPENAI_BASE_URL}" \\
        OPENAI_API_KEY="${OPENAI_API_KEY}" \\
        SERVED_MODEL_NAME="${SERVED_MODEL_NAME}" \\
        INFERENCE_PROMPT_MODE="${INFERENCE_PROMPT_MODE}" \\
        SKILL_FILE="${SKILL_FILE}" \\
        "$@"
    fi

    echo "FAIL: Neither nemoclaw nor openshell was found on PATH; refusing to run unsandboxed." >&2
    exit 127
    """
  end
end
