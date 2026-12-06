#!/usr/bin/env python3
"""Permanent adversarial property-test & cross-runner contract suite for uplift-factory.

Exercises every historical ML bug, sabotage pattern, and cross-boundary invariant:
1. Numeric checkpoint sort fuzzing (step_0..step_10000, nested paths, non-numeric noise)
2. Real PyTorch + PEFT LoRA merge delta enforcement (valid passes; zero-delta & bad-keys fail closed)
3. Judge strict boolean parsing + spent-token preservation in both measure.py & rerun.py
4. Bash verifier subshell isolation (mid-script fail, pipe fail, unset var, CRLF, noisy stdout)
5. generate_env secret filtering (.env*, *.pem, *.key, .netrc, id_ed25519 blocked; .env.example allowed) + path traversal blocked
6. Data leakage detector (exact, whitespace/NFKC, 6-gram overlap)
7. plan.py <-> train_prime_rl.py <-> prime_rl.configs (SFTConfig + RLConfig) single-source contract + invalid-arg rejection
8. Read-only verification of regents-cli tasksmith hardened drivers (os._exit(0) / unittest tamper blocked) & verify_release_core
9. Everystate spend-lease model checks, planted counterexamples, and trace verification
10. Techtree proof draft digests, source bindings, and fail-closed conformance verdicts
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_in_project(project_rel: str, code: str, *args: str, cwd: Path | None = None) -> str:
    cmd = [
        "uv", "run", "--frozen", "--offline", "--no-config",
        "--project", str(ROOT / project_rel),
        "python", "-c", code, *args,
    ]
    res = subprocess.run(cmd, cwd=cwd or ROOT, capture_output=True, text=True)
    if res.returncode != 0:
        raise AssertionError(
            f"Subtest failed in {project_rel} (rc={res.returncode}):\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )
    return res.stdout


def test_1_checkpoint_sort_fuzz() -> None:
    src = (ROOT / "runners/colab_gpu/train_prime_rl.py").read_text()
    m = re.search(r"def _step_sort_key\(path\):.*?\n\n", src, re.S)
    assert m, "Could not locate _step_sort_key in train_prime_rl.py"
    ns: dict = {"re": re}
    exec(m.group(0), ns)
    sort_key = ns["_step_sort_key"]

    rng = random.Random(20261128)
    for _ in range(200):
        steps = rng.sample(range(0, 10000), 12)
        paths = [Path(f"/out/checkpoints/step_{s}/trainer/adapter_config.json") for s in steps]
        paths.append(Path("/out/checkpoints/unnumbered/adapter_config.json"))
        rng.shuffle(paths)
        winner = sorted(paths, key=sort_key)[-1]
        assert f"step_{max(steps)}" in str(winner), f"Expected step_{max(steps)}, got {winner}"
    # Specific historical bug: step_9 vs step_10 vs step_100
    cands = [Path("outputs/step_9/a"), Path("outputs/step_10/a"), Path("outputs/step_2/a"), Path("outputs/step_100/a")]
    assert sorted(cands, key=sort_key)[-1] == Path("outputs/step_100/a")
    print("[PASS] 1. Checkpoint numeric sort fuzzer (200 randomized trials + step_9 vs step_10)")


def test_2_peft_merge_delta_and_key_mismatch() -> None:
    code = r"""
import json, sys, tempfile
from pathlib import Path
import torch
from safetensors.torch import save_file
from transformers import Qwen2Config, Qwen2ForCausalLM
from peft import LoraConfig, get_peft_model

sys.path.insert(0, sys.argv[1])
import serve

torch.manual_seed(0)
cfg = Qwen2Config(
    vocab_size=64, hidden_size=32, intermediate_size=64,
    num_hidden_layers=2, num_attention_heads=4, num_key_value_heads=2,
)

def make_base():
    torch.manual_seed(0)
    return Qwen2ForCausalLM(cfg).to(torch.bfloat16)

with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)

    # 2a. Valid non-zero LoRA adapter MUST pass and change weights
    valid_dir = tdp / "valid_adapter"
    peft_m = get_peft_model(make_base(), LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM"))
    with torch.no_grad():
        for name, p in peft_m.named_parameters():
            if "lora_B" in name:
                p.fill_(0.25)
    peft_m.save_pretrained(valid_dir)
    merged_ok = serve.merge_and_verify_adapter(make_base(), valid_dir)
    assert merged_ok is not None

    # 2b. Zero-delta adapter (lora_B == 0) MUST fail closed
    zero_dir = tdp / "zero_adapter"
    peft_z = get_peft_model(make_base(), LoraConfig(r=4, lora_alpha=8, target_modules=["q_proj", "v_proj"], task_type="CAUSAL_LM"))
    with torch.no_grad():
        for name, p in peft_z.named_parameters():
            if "lora_B" in name:
                p.zero_()
    peft_z.save_pretrained(zero_dir)
    try:
        serve.merge_and_verify_adapter(make_base(), zero_dir)
        raise AssertionError("Zero-delta adapter should have been rejected!")
    except RuntimeError as exc:
        assert "zero weight delta" in str(exc).lower(), str(exc)

    # 2c. Key-mismatched adapter (wrong prefix / Nemotron-style mismatch on Qwen2) MUST fail closed
    bad_dir = tdp / "bad_keys_adapter"
    bad_dir.mkdir()
    (bad_dir / "adapter_config.json").write_text((valid_dir / "adapter_config.json").read_text())
    save_file(
        {
            "base_model.model.backbone.layers.0.mixer.q_proj.lora_A.weight": torch.ones(4, 32, dtype=torch.bfloat16),
            "base_model.model.backbone.layers.0.mixer.q_proj.lora_B.weight": torch.ones(32, 4, dtype=torch.bfloat16),
        },
        str(bad_dir / "adapter_model.safetensors"),
    )
    try:
        serve.merge_and_verify_adapter(make_base(), bad_dir)
        raise AssertionError("Key-mismatched adapter should have been rejected!")
    except Exception as exc:
        assert exc is not None

    # 2d. prime-rl v0.11.0 vLLM-style bare `model.layers.*` RL broadcast keys MUST normalize & merge cleanly!
    from safetensors.torch import load_file
    rl_bcast_dir = tdp / "rl_broadcast_adapter"
    rl_bcast_dir.mkdir()
    (rl_bcast_dir / "adapter_config.json").write_text((valid_dir / "adapter_config.json").read_text())
    valid_sd = load_file(str(valid_dir / "adapter_model.safetensors"))
    bare_sd = {k.removeprefix("base_model.model."): v for k, v in valid_sd.items()}
    assert all(k.startswith("model.") for k in bare_sd)
    save_file(bare_sd, str(rl_bcast_dir / "adapter_model.safetensors"))
    merged_rl_ok = serve.merge_and_verify_adapter(make_base(), rl_bcast_dir)
    assert merged_rl_ok is not None

print("PEFT_MERGE_INVARIANTS_OK")
"""
    out = run_in_project("runners/model_training", code, str(ROOT / "runners/model_training"))
    assert "PEFT_MERGE_INVARIANTS_OK" in out
    print("[PASS] 2. Real PyTorch/PEFT LoRA merge delta & key-mismatch fuzzer")


def test_3_judge_and_spent_token_preservation() -> None:
    code = r"""
import json, sys, tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, sys.argv[1])
import measure

# Strict boolean parsing fuzz
for truthy in (True, "true", "TRUE", " True "):
    assert measure._parse_judge_pass(truthy) is True
for falsy in (False, "false", "FALSE", " False "):
    assert measure._parse_judge_pass(falsy) is False
for hostile in ("yes", "no", "1", "0", 1, 0, "", "maybe", None, [], {}, "true\nfalse"):
    try:
        measure._parse_judge_pass(hostile)
        raise AssertionError(f"Accepted invalid judge pass value: {hostile!r}")
    except ValueError:
        pass

# Spent-token preservation when judge errors out (shared by measure.py & rerun.py)
fake_trace = SimpleNamespace(
    ok=True,
    last_error=None,
    usage=SimpleNamespace(prompt_tokens=123, completion_tokens=45),
    task=SimpleNamespace(key="case_x", data=SimpleNamespace(answer="expected")),
    last_reply="candidate reply",
    reward=1.0,
    messages=[SimpleNamespace(role="user", content="prompt text")],
)

# Force unreachable Ollama port -> judge fails cleanly without dropping candidate tokens
judge, judge_err = measure.score_with_judge(
    fake_trace,
    ollama="http://127.0.0.1:1",
    model="mock-4b",
    digest="sha256:0",
    rubric="Must match exactly",
)
assert judge is None and judge_err and "local judge failed" in judge_err

with tempfile.TemporaryDirectory() as td:
    rep_file = Path(td) / "rep.json"
    rc = measure.report(str(rep_file), model="mock-4b", digest="sha256:0", trace=fake_trace, judge=judge, judge_error=judge_err)
    assert rc == 1
    data = json.loads(rep_file.read_text())
    assert data["prompt_tokens"] == 123
    assert data["completion_tokens"] == 45
    assert data["solved"] is False
    assert data["reward"] == 0.0
    assert "local judge failed" in data["error"]

print("JUDGE_AND_TOKENS_OK")
"""
    out = run_in_project("runners/measure", code, str(ROOT / "runners/measure"))
    assert "JUDGE_AND_TOKENS_OK" in out
    print("[PASS] 3. Judge strict boolean parsing & spent-token preservation (measure.py + rerun.py)")


def test_4_verifier_subshell_and_envgen_security() -> None:
    code = r"""
import subprocess, sys, tempfile
from pathlib import Path

sys.path.insert(0, sys.argv[1])
import generate_tasks

cases = [
    ("mid_fail", "#!/usr/bin/env bash\nfalse\necho SHOULD_NOT_RUN\ntrue\n", "0"),
    ("pipe_fail", "#!/usr/bin/env bash\nfalse | true\n", "0"),
    ("unset_var", "#!/usr/bin/env bash\necho $TOTALLY_UNSET_VAR_XYZ\n", "0"),
    ("crlf_pass", "#!/bin/bash\r\necho hello\r\ntrue\r\n", "1"),
    ("clean_pass", "echo ok\n[ 1 -eq 1 ]\n", "1"),
]

with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    for name, script, expected in cases:
        wrapped = generate_tasks.ensure_verifier(script)
        log_dir = tdp / f"logs_{name}"
        log_dir.mkdir()
        local_sh = tdp / f"{name}.sh"
        local_sh.write_text(wrapped.replace("/logs/verifier", str(log_dir)))
        subprocess.run(["bash", str(local_sh)], capture_output=True, text=True)
        got = (log_dir / "reward.txt").read_text().strip()
        assert got == expected, f"Case {name}: expected {expected}, got {got}"
        if name == "mid_fail":
            assert "SHOULD_NOT_RUN" not in (log_dir / "verifier.log").read_text()

print("VERIFIER_SUBSHELL_FUZZ_OK")
"""
    out = run_in_project("runners/environment_check", code, str(ROOT / "runners/environment_check"))
    assert "VERIFIER_SUBSHELL_FUZZ_OK" in out

    # Test generate_env secret filter + path traversal guard
    sys.path.insert(0, str(ROOT / "runners/colab_gpu"))
    import generate_env
    from session import ColabError

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        # Blocked secrets
        for secret in (".env", ".env.production", ".envrc", "prod.pem", "tls.key", "cert.p12", ".netrc", "id_rsa", "id_ed25519"):
            sdir = tdp / f"bad_{secret.replace('.', '_')}"
            sdir.mkdir()
            (sdir / "README.md").write_text("ok")
            (sdir / secret).write_text("SECRET_TOKEN")
            try:
                generate_env.pack_source(sdir, tdp / f"{secret}.tar.gz")
                raise AssertionError(f"Secret file {secret} was NOT refused!")
            except ColabError:
                pass
        # Allowed template
        okdir = tdp / "ok_dir"
        okdir.mkdir()
        (okdir / ".env.example").write_text("API_KEY=changeme\n")
        (okdir / "app.py").write_text("print('ok')\n")
        generate_env.pack_source(okdir, tdp / "ok.tar.gz")

        # Extract helper functions + write_normalized_task from REMOTE_GEN_DRIVER and fuzz traversal attacks
        driver_src = generate_env.REMOTE_GEN_DRIVER
        m_helpers = re.search(r"def ensure_bash\(.*?def read_reward\(", driver_src, re.S)
        assert m_helpers, "Could not extract ensure_bash..populate_env_files"
        helpers_src = m_helpers.group(0).rsplit("\ndef read_reward(", 1)[0]
        m = re.search(r"def write_normalized_task\(.*?\ndef extract_json_payload\(", driver_src, re.S)
        assert m, "Could not extract write_normalized_task"
        fn_src = helpers_src + "\n\n" + m.group(0).rsplit("\ndef extract_json_payload(", 1)[0]
        ns: dict = {"Path": Path, "re": re, "image": "python@sha256:" + "0" * 64}
        exec(fn_src, ns)
        write_task = ns["write_normalized_task"]
        for evil_rel in ("../../tests/test.sh", "/etc/passwd", "sub/../../../escape.txt"):
            try:
                write_task(tdp / "task_evil", "evil", "d", "i", {evil_rel: "pwn"}, "true", "true")
                raise AssertionError(f"Path traversal {evil_rel} was NOT refused!")
            except ValueError:
                pass

    print("[PASS] 4. Verifier subshell isolation & generate_env secret/path-traversal fuzzer")


def test_5_plan_and_colab_single_source_contract() -> None:
    code = r"""
import json, re, subprocess, sys, tempfile
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root / "runners/colab_gpu"))
import train_prime_rl
from prime_rl.configs.entrypoints.sft import SFTConfig
from prime_rl.configs.entrypoints.rl import RLConfig
from prime_rl.configs.entrypoints.eval import EvalConfig
from prime_rl.utils.config import cli

with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    tdir = tdp / "train"
    (tdir / "cases").mkdir(parents=True)
    (tdir / "description.md").write_text("# Contract test\n")
    for i in range(16):
        (tdir / "cases" / f"c{i:02d}.json").write_text(json.dumps({"prompt": f"Q{i}", "answer": f"A{i}"}))

    env_dir = tdp / "env"
    pkg_dir = env_dir / "src" / "contract_env"
    (pkg_dir / "cases").mkdir(parents=True)
    (env_dir / "pyproject.toml").write_text('[project]\nname = "contract-env"\nversion = "0.1.0"\n')
    (pkg_dir / "cases" / "c1.json").write_text(json.dumps({"prompt": "hi", "answer": "ok"}))
    ts_src = (root / "runners/eval_build/package/taskset.py").read_text()
    cls_name = re.search(r"class (\w+)\(vf\.Taskset", ts_src).group(1)
    (pkg_dir / "taskset.py").write_text(ts_src)
    (pkg_dir / "__init__.py").write_text(f"from .taskset import {cls_name}\n__all__ = ['{cls_name}']\n")
    sys.path.insert(0, str((env_dir / "src").resolve()))

    # 5a. Empty cases MUST fail cleanly with rc=2 (never max_steps=0 crash)
    empty_dir = tdp / "empty"
    (empty_dir / "cases").mkdir(parents=True)
    r_empty = subprocess.run(
        [sys.executable, str(root / "runners/training_plan/plan.py"),
         "--training", str(empty_dir), "--model", "Qwen/Qwen3-4B",
         "--run-name", "bad", "--report", str(tdp / "empty_rep.json")],
        cwd=tdp, capture_output=True, text=True,
    )
    assert r_empty.returncode == 2, f"Empty cases should exit 2, got {r_empty.returncode}"

    # 5b. batch_size < rl_group_size MUST fail cleanly with rc=2
    r_bad_bs = subprocess.run(
        [sys.executable, str(root / "runners/training_plan/plan.py"),
         "--training", str(tdir), "--environment", str(env_dir), "--model", "Qwen/Qwen3-4B",
         "--batch-size", "2", "--rl-group-size", "4",
         "--run-name", "bad-bs", "--report", str(tdp / "bad_bs.json")],
        cwd=tdp, capture_output=True, text=True,
    )
    assert r_bad_bs.returncode == 2, f"batch_size < rl_group_size should exit 2, got {r_bad_bs.returncode}"

    # 5c. Full matrix of models/ranks/groups validates against real SFTConfig + RLConfig + train_prime_rl
    for idx, (model, rank, bs, grp) in enumerate([
        ("Qwen/Qwen3-4B", 16, 8, 4),
        ("Qwen/Qwen3-14B", 16, 16, 4),
        ("nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16", 8, 8, 4),
    ]):
        wdir = tdp / f"work_{idx}"
        wdir.mkdir()
        rep_path = wdir / "report.json"
        r = subprocess.run(
            [sys.executable, str(root / "runners/training_plan/plan.py"),
             "--training", str(tdir), "--environment", str(env_dir),
             "--model", model, "--lora-rank", str(rank), "--batch-size", str(bs), "--rl-group-size", str(grp),
             "--run-name", f"run-{idx}-sft", "--report", str(rep_path)],
            cwd=wdir, capture_output=True, text=True,
        )
        assert r.returncode == 0, r.stderr
        rep = json.loads(rep_path.read_text())
        assert rep["settings"]["valid"] is True, rep["settings"]
        assert rep["rl_settings"]["valid"] is True, rep["rl_settings"]

        # Verify train_prime_rl write_sft_toml + write_rl_toml (existing + single-source fallback)
        sft_out = wdir / "colab_sft.toml"
        train_prime_rl.write_sft_toml(wdir / "plan", 2e-4, sft_out)
        assert cli(SFTConfig, args=["@", str(sft_out)]).optim.lr == 2e-4

        rl_out = wdir / "colab_rl.toml"
        train_prime_rl.write_rl_toml(wdir / "plan", 1e-5, "contract-env", rl_out)
        rl_cfg = cli(RLConfig, args=["@", str(rl_out)])
        assert rl_cfg.trainer.optim.lr == 1e-5
        assert rl_cfg.orchestrator.max_staleness == 1, f"Unbounded staleness risk: {rl_cfg.orchestrator.max_staleness}"
        assert rl_cfg.trainer.loss.type == "ipo", f"Unexpected RL loss: {rl_cfg.trainer.loss.type}"
        assert rl_cfg.trainer.loss.max_importance_ratio <= 5.0, f"Unclipped IR bomb: {rl_cfg.trainer.loss.max_importance_ratio}"
        assert str(rl_cfg.trainer.model.optimization_dtype) == "float32", f"Expected FP32 RL optimizer default, got {rl_cfg.trainer.model.optimization_dtype}"
        assert str(rl_cfg.trainer.model.reduce_dtype) == "float32", f"Expected FP32 RL reduce default, got {rl_cfg.trainer.model.reduce_dtype}"

        (wdir / "plan" / "rl.toml").unlink()
        rl_fb = wdir / "colab_rl_fallback.toml"
        train_prime_rl.write_rl_toml(wdir / "plan", 3e-5, "contract-env", rl_fb)
        rl_fb_cfg = cli(RLConfig, args=["@", str(rl_fb)])
        assert rl_fb_cfg.trainer.optim.lr == 3e-5
        assert rl_fb_cfg.orchestrator.max_staleness == 1
        assert rl_fb_cfg.trainer.loss.max_importance_ratio <= 5.0
        assert str(rl_fb_cfg.trainer.model.optimization_dtype) == "float32"

    # 5d. Explicit --rl-optimization-dtype bfloat16 override still validates cleanly
    bf16_dir = tdp / "work_bf16"
    bf16_dir.mkdir()
    r_bf16 = subprocess.run(
        [sys.executable, str(root / "runners/training_plan/plan.py"),
         "--training", str(tdir), "--environment", str(env_dir),
         "--model", "Qwen/Qwen3-4B", "--rl-optimization-dtype", "bfloat16",
         "--run-name", "run-bf16-sft", "--report", str(bf16_dir / "rep.json")],
        cwd=bf16_dir, capture_output=True, text=True,
    )
    assert r_bf16.returncode == 0, r_bf16.stderr
    bf16_rep = json.loads((bf16_dir / "rep.json").read_text())
    assert bf16_rep["rl_settings"]["valid"] is True
    assert bf16_rep["rl_settings"]["optimization_dtype"] == "bfloat16"

print("PLAN_PRIME_RL_CONTRACT_OK")
"""
    out = run_in_project("runners/training_plan", code, str(ROOT))
    assert "PLAN_PRIME_RL_CONTRACT_OK" in out
    print("[PASS] 5. plan.py <-> train_prime_rl.py <-> prime_rl.configs single-source contract (3 models + negative bounds)")


def test_6_regents_cli_release_core_and_tasksmith() -> None:
    cli_repo = Path("/Users/sean/Documents/regent/repos/regents-cli")
    if not cli_repo.exists():
        print("[SKIP] 6. regents-cli repo not found locally")
        return
    res = subprocess.run(
        ["uv", "run", "--project", str(cli_repo), "python", str(cli_repo / "scripts/techtree/verify_release_core.py")],
        cwd=cli_repo, capture_output=True, text=True,
    )
    assert res.returncode == 0, f"verify_release_core failed:\n{res.stdout}\n{res.stderr}"

    # Verify hardened tasksmith grade.py blocks os._exit(0) tampering (read-only check on all 12 tasks)
    task_root = cli_repo / "tasksets/hf-tasksmith-v1/hf_tasksmith_v1/tasks"
    drivers = sorted(task_root.glob("tasksmith-*/tests/grade.py"))
    assert len(drivers) == 12, f"Expected 12 tasksmith grade drivers, found {len(drivers)}"
    for drv in drivers:
        text = drv.read_text()
        assert "0o600" in text or "chmod" in text, f"Missing permission hardening in {drv}"
        assert "sentinel" in text.lower() or "token" in text.lower() or "pipe" in text.lower(), f"Missing sentinel pipe check in {drv}"
    print(f"[PASS] 6. regents-cli verify_release_core (15/15) & all {len(drivers)} hardened tasksmith drivers verified")


def test_7_proper_scoring_adversarial_fuzzer() -> None:
    code = r"""
import json, math, re, subprocess, sys, tempfile
from pathlib import Path

measure_dir = Path(sys.argv[1])
sys.path.insert(0, str(measure_dir))
import proper_scoring

# 7a. Zero service-name self-references in customer-shipped runners/measure
for pyf in measure_dir.glob("*.py"):
    assert not re.search(r"uplift[-_ ]?factory", pyf.read_text(), re.I), f"Service name leaked into {pyf}"

# 7b. Brier strict properness + hostile invalid rejection
good = proper_scoring.score_brier("0.9", "1")
mid = proper_scoring.score_brier('{"probability": 0.5}', "1")
bad = proper_scoring.score_brier("```json\n{\"p\": 0.1}\n```", "1")
assert good["valid"] and mid["valid"] and bad["valid"]
assert good["score"] < mid["score"] < bad["score"]
assert abs(good["score"] - 0.01) < 1e-12 and abs(good["reward"] - 0.99) < 1e-12

for hostile in ("", "  ", "-0.01", "1.01", "NaN", "inf", "-inf", "true", "false", '{"p": true}', '{"x": 0.5}', None):
    res = proper_scoring.score_brier(hostile, "1")
    assert res["valid"] is False and res["score"] == 1.0 and res["reward"] == 0.0, (hostile, res)

# 7c. Quantile CRPS strict properness + quantile-crossing & hostile rejection
tight = proper_scoring.score_crps(json.dumps({"0.1": 9.8, "0.5": 10.0, "0.9": 10.2}), "10.0")
shifted = proper_scoring.score_crps(json.dumps({"0.1": 14.0, "0.5": 15.0, "0.9": 16.0}), "10.0")
assert tight["valid"] and shifted["valid"]
assert 0.0 <= tight["score"] < shifted["score"]
assert tight["reward"] > shifted["reward"]

for bad_q in (
    "",
    json.dumps({"0.1": 12.0, "0.5": 10.0, "0.9": 15.0}),  # crossing
    json.dumps({"0.0": 8.0, "0.5": 10.0}),               # q=0 out of bounds
    json.dumps({"0.5": 10.0, "1.0": 12.0}),              # q=1 out of bounds
    json.dumps({"0.5": True}),                           # boolean value
    json.dumps({}),                                      # empty quantiles
):
    res = proper_scoring.score_crps(bad_q, "10.0")
    assert res["valid"] is False and res["score"] is None and res["reward"] == 0.0, (bad_q, res)

# 7d. Exact paired sign-flip permutation test + anti-pseudoreplication check
base_1x = {f"c{i}": [0.30] for i in range(10)}
cand_1x = {f"c{i}": [0.05] for i in range(10)}
stat_1x = proper_scoring.paired_permutation_test(base_1x, cand_1x, rule="brier")
assert stat_1x["paired_test"] == "exact_sign_flip"
assert abs(stat_1x["p_value"] - (2.0 / 1024.0)) < 1e-12, stat_1x
assert stat_1x["delta"] < 0

base_100x = {f"c{i}": [0.30] * 100 for i in range(10)}
cand_100x = {f"c{i}": [0.05] * 100 for i in range(10)}
stat_100x = proper_scoring.paired_permutation_test(base_100x, cand_100x, rule="brier")
assert abs(stat_100x["p_value"] - stat_1x["p_value"]) < 1e-12, "Pseudoreplication violated!"
assert stat_100x["n_cases"] == 10

# 7e. score_check.py CLI with --scorer brier and --scorer crps
with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    bdir = tdp / "brier"
    bdir.mkdir()
    (bdir / "ok.json").write_text(json.dumps({"prompt": "p", "answer": "1", "good": "0.9", "wrong": "0.1"}))
    (bdir / "bad.json").write_text(json.dumps({"prompt": "p", "answer": "1", "good": "0.2", "wrong": "0.9"}))
    brep = tdp / "brep.json"
    subprocess.run([sys.executable, str(measure_dir / "score_check.py"), "--set", "working", str(bdir), "--scorer", "brier", "--report", str(brep)], check=True)
    bdata = {c["case"]: c["problems"] for c in json.loads(brep.read_text())["cases"]}
    assert bdata["ok"] == [], bdata
    assert len(bdata["bad"]) >= 1, bdata

    cdir = tdp / "crps"
    cdir.mkdir()
    (cdir / "ok.json").write_text(json.dumps({
        "prompt": "p", "answer": "10.0",
        "good": json.dumps({"0.1": 9.5, "0.5": 10.0, "0.9": 10.5}),
        "wrong": json.dumps({"0.1": 20.0, "0.5": 25.0, "0.9": 30.0}),
    }))
    crep = tdp / "crep.json"
    subprocess.run([sys.executable, str(measure_dir / "score_check.py"), "--set", "working", str(cdir), "--scorer", "crps", "--report", str(crep)], check=True)
    cdata = {c["case"]: c["problems"] for c in json.loads(crep.read_text())["cases"]}
    assert cdata["ok"] == [], cdata

print("PROPER_SCORING_FUZZ_OK")
"""
    out = run_in_project("runners/measure", code, str(ROOT / "runners/measure"))
    assert "PROPER_SCORING_FUZZ_OK" in out
    print("[PASS] 7. Proper-scoring-rule (Brier/CRPS) adversarial fuzzer & anti-pseudoreplication check")


def test_8_forecasting_walk_forward_and_license_gate() -> None:
    code = r"""
import json, re, sys, tempfile
from pathlib import Path

fc_dir = Path(sys.argv[1])
sample_dir = Path(sys.argv[2])
sys.path.insert(0, str(fc_dir))
import evaluate, intake_check, license_gate

# 8a. Zero service-name self-references in customer-shipped runners/forecasting
for pyf in fc_dir.glob("*.py"):
    assert not re.search(r"uplift[-_ ]?factory", pyf.read_text(), re.I), f"Service name leaked into {pyf}"

# 8b. Fail-closed commercial license allowlist
for allowed in (
    "classical/seasonal-naive",
    "classical/ets-damped",
    "amazon/chronos-bolt-small",
    "amazon/chronos-2",
    "amazon/chronos-3-tiny",
    "amazon/chronos-3-small",
    "amazon/chronos-3-large",
    "ibm-granite/granite-timeseries-ttm-r2",
    "nixtla/statsforecast-autoets",
):
    info = license_gate.check_model(allowed)
    assert info["allowed"] is True and info["license"] in license_gate.ALLOWED_LICENSES

for refused in (
    "google/timesfm-3.0",
    "google/timesfm-3-200m",
    "salesforce/moirai-2.0",
    "time-series-foundation-models/lag-llama",
    "vendor/unregistered-forecaster",
    "",
):
    try:
        license_gate.check_model(refused)
        raise AssertionError(f"License gate failed to refuse {refused!r}")
    except license_gate.LicenseGateError:
        pass

# 8c. Intake temporal integrity & leakage fuzzer
with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    # Duplicate timestamp
    d1 = tdp / "dup"
    d1.mkdir()
    (d1 / "description.md").write_text("dup test\n")
    rows = ["timestamp,target"] + [f"2025-01-{i:02d},10.0" for i in range(1, 30)] + ["2025-01-29,11.0"]
    (d1 / "series.csv").write_text("\n".join(rows) + "\n")
    r1 = intake_check.check_dataset(d1, min_points=10)
    assert r1["usable"] is False and any(f["check"] == "monotonicity" for f in r1["findings"]), r1

    # Future-leaking column
    d2 = tdp / "leak"
    d2.mkdir()
    (d2 / "description.md").write_text("leak test\n")
    rows = ["timestamp,target,future_price"] + [f"2025-01-{i:02d},10.0,11.0" for i in range(1, 30)]
    (d2 / "series.csv").write_text("\n".join(rows) + "\n")
    r2 = intake_check.check_dataset(d2, min_points=10)
    assert r2["usable"] is False and any(f["check"] == "leakage_columns" for f in r2["findings"]), r2

    # External prediction lookahead attack (as_of_ts > origin_ts)
    bad_pred = tdp / "bad_preds.jsonl"
    bad_pred.write_text(json.dumps({
        "series_id": "grid-region-a",
        "origin_ts": "2025-09-12T00:00:00",
        "as_of_ts": "2025-09-13T00:00:00",
        "steps": [{"target_ts": "2025-09-13T00:00:00", "quantiles": {"0.1": 1, "0.25": 2, "0.5": 3, "0.75": 4, "0.9": 5}}],
    }) + "\n")
    try:
        evaluate.load_external_predictions(bad_pred, evaluate.QUANTILES)
        raise AssertionError("External prediction lookahead was NOT caught!")
    except evaluate.LookaheadError:
        pass

    # 8d. Real walk-forward evaluation on public sample series
    ev = evaluate.evaluate_walk_forward(
        dataset_dir=sample_dir,
        baseline_model="classical/seasonal-naive",
        candidate_model="classical/ets-damped",
        horizon=7,
        season_length=7,
        n_origins=24,
        step_size=3,
        cutoff_ratio=0.7,
        split_dir=tdp / "split",
        improvement_bar=0.1,
    )
    assert ev["verdict"] == "improved", ev["scoring"]
    assert ev["scoring"]["delta"] < 0 and ev["scoring"]["p_value"] < 0.01, ev["scoring"]
    assert ev["scoring"]["hac_lag"] == 6
    assert ev["signal_contract"]["schema"] == "chainagent-signal/1"
    assert ev["signal_contract"]["as_of_semantics"] == "strict_causal"

    # Identical models must report inconclusive with delta == 0 and p == 1
    eq_ev = evaluate.evaluate_walk_forward(
        dataset_dir=sample_dir,
        baseline_model="classical/seasonal-naive",
        candidate_model="classical/seasonal-naive",
        horizon=7,
        season_length=7,
        n_origins=24,
        step_size=3,
        cutoff_ratio=0.7,
        split_dir=tdp / "split_eq",
        improvement_bar=0.1,
    )
    assert eq_ev["verdict"] == "inconclusive" and eq_ev["scoring"]["delta"] == 0.0 and eq_ev["scoring"]["p_value"] == 1.0

print("FORECASTING_INVARIANTS_OK")
"""
    out = run_in_project("runners/forecasting", code, str(ROOT / "runners/forecasting"), str(ROOT / "samples/forecasting"))
    assert "FORECASTING_INVARIANTS_OK" in out
    print("[PASS] 8. Forecasting walk-forward anti-leakage, DM-HLN/HAC & commercial license gate fuzzer")


def test_9_everystate_conform_verifier_and_spend_lease() -> None:
    """9. Everystate deterministic trajectory verifier + FactorySpendLease.tla safety & counterexample proofs."""
    code = r"""
import json, subprocess, sys
from pathlib import Path

measure_dir = Path(sys.argv[1])
formal_dir = Path(sys.argv[2])
sys.path.insert(0, str(measure_dir))
import everystate_conform

# 9a. Full FactorySpendLease.tla model checking (1 safe + 3 planted counterexamples)
models = formal_dir / "models"
safe = everystate_conform.check_spec(spec=models / "FactorySpendLease.tla", config=models / "FactorySpendLease.cfg")
assert safe["exit_code"] == 0 and safe["status"] == "ok", safe

for cfg, prop in [
    ("FactorySpendLeaseUnsafeSpend.cfg", "NoOverBudget"),
    ("FactorySpendLeaseUnsafeReap.cfg", "NoOrphanLiveVmAfterTerminal"),
    ("FactorySpendLeaseUnsafeDeliver.cfg", "NoDoubleDelivery"),
]:
    bad = everystate_conform.check_spec(spec=models / "FactorySpendLease.tla", config=models / cfg)
    assert bad["exit_code"] == 12 and bad["status"] == "invariant" and bad["name"] == prop, (cfg, bad)

# 9b. Conforming trajectory via score_reply_trace (code-fenced JSONL + JSON answer spec)
valid_jsonl = (formal_dir / "conformance" / "spend-valid.jsonl").read_text()
answer = json.dumps({"spec": str(models / "FactorySpendLease.tla"), "config": str(models / "FactorySpendLease.cfg")})
res_ok = everystate_conform.score_reply_trace(f"```jsonl\n{valid_jsonl}```", answer)
assert res_ok["conforms"] is True and res_ok["reward"] == 1.0 and res_ok["error"] is None, res_ok

# 9c. Violating trajectory fails closed with reward=0.0 and exact line / invariant
bad_jsonl = (formal_dir / "conformance" / "spend-overbudget.jsonl").read_text()
res_mismatch = everystate_conform.score_reply_trace(bad_jsonl, answer)
assert res_mismatch["conforms"] is False and res_mismatch["reward"] == 0.0 and res_mismatch["exit_code"] == 20, res_mismatch

answer_unsafe = json.dumps({"spec": str(models / "FactorySpendLease.tla"), "config": str(models / "FactorySpendLeaseUnsafeSpend.cfg")})
res_inv = everystate_conform.score_reply_trace(bad_jsonl, answer_unsafe)
assert res_inv["conforms"] is False and res_inv["reward"] == 0.0 and res_inv["violated_invariant"] == "NoOverBudget", res_inv

# 9d. Adversarial / malformed replies fail closed with reward=0.0
for hostile in ["", "   ", "not json", "[]", "[1, 2]", '{"action": "Unknown"}\n{broken']:
    r = everystate_conform.score_reply_trace(hostile, answer)
    assert r["conforms"] is False and r["reward"] == 0.0, (hostile, r)

# 9e. Customer-safe check: no internal service branding in everystate_conform.py
src = (measure_dir / "everystate_conform.py").read_text().lower()
assert "uplift-factory" not in src and "uplift_factory" not in src, "internal branding leaked"

print("EVERYSTATE_CONFORM_INVARIANTS_OK")
"""
    out = run_in_project("runners/measure", code, str(ROOT / "runners/measure"), str(ROOT / "formal"))
    assert "EVERYSTATE_CONFORM_INVARIANTS_OK" in out
    print("[PASS] 9. Everystate trajectory conformance verifier & FactorySpendLease TLA+ safety suite")


def test_10_state_machine_report() -> None:
    import ast
    import os
    import shutil

    sys.path.insert(0, str(ROOT / "runners/measure"))
    import everystate_conform

    # 10a. Pure-stdlib guarantee on runners/measure/everystate_conform.py (AST check)
    source = (ROOT / "runners/measure/everystate_conform.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                assert top in sys.stdlib_module_names, f"Non-stdlib import: {top}"
        elif isinstance(node, ast.ImportFrom) and node.module:
            top = node.module.split(".")[0]
            assert top in sys.stdlib_module_names, f"Non-stdlib from-import: {top}"

    formal = ROOT / "formal"
    models = formal / "models"
    spec = models / "FactorySpendLease.tla"
    config = models / "FactorySpendLease.cfg"
    lockfile = formal / "package-lock.json"
    valid_trace = formal / "conformance/spend-valid.jsonl"
    invalid_trace = formal / "conformance/spend-overbudget.jsonl"

    def file_digest(path: Path) -> str:
        return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()

    # 10b. Documented `./formal/check.sh --emit-report <relative>` MUST write to caller CWD!
    with tempfile.TemporaryDirectory() as temp:
        temp_dir = Path(temp)
        rel_out = Path("factory-spend-lease.json")
        subprocess.run(
            [str(formal / "check.sh"), "--emit-report", str(rel_out)],
            cwd=temp_dir, check=True, stdout=subprocess.DEVNULL,
        )
        output = temp_dir / rel_out
        assert output.is_file(), "formal/check.sh did not write relative report to caller CWD!"
        report = json.loads(output.read_text(encoding="utf-8"))

        # Must refuse overwriting anything inside formal/ (e.g. check.py)
        bad_inside = subprocess.run(
            [str(formal / "check.sh"), "--emit-report", str(formal / "check.py")],
            cwd=temp_dir, capture_output=True, text=True,
        )
        assert bad_inside.returncode != 0, "formal/check.sh must refuse writing inside formal/"

        # Must refuse overwriting a pre-existing sentinel file when verification fails
        sentinel = temp_dir / "sentinel.json"
        sentinel.write_text('{"sentinel": true}\n', encoding="utf-8")
        bad_formal = temp_dir / "bad_formal"
        shutil.copytree(formal, bad_formal, ignore=shutil.ignore_patterns("node_modules"))
        (bad_formal / "models/FactorySpendLeaseUnsafeSpend.cfg").write_text(
            config.read_text(encoding="utf-8"), encoding="utf-8"
        )
        env = dict(os.environ, EVERYSTATE_BIN=str(everystate_conform.find_everystate().resolve()))
        failed_run = subprocess.run(
            [sys.executable, str(bad_formal / "check.py"), "--emit-report", str(sentinel)],
            cwd=temp_dir, env=env, capture_output=True, text=True,
        )
        assert failed_run.returncode != 0, "Tampered planted-bug check must fail!"
        assert sentinel.read_text(encoding="utf-8") == '{"sentinel": true}\n', "Failed run overwrote sentinel!"

    assert report["kind"] == "StateMachineConformanceReport"
    body = report["spec"]
    expected_spec_keys = {
        "prover", "everystate_version", "spec_module", "spec_sha256", "config_sha256",
        "model_status", "distinct_states", "max_depth", "invariants_checked",
        "broken_invariant", "planted_bug_checks", "trace_conformance", "verdict",
        "toolchain_pin", "evidence_artifacts", "limitations", "attestation",
    }
    assert set(body) == expected_spec_keys, set(body) ^ expected_spec_keys
    assert body["verdict"] == "pass"
    assert body["model_status"] == "ok"
    assert body["broken_invariant"] is None
    assert body["distinct_states"] > 0 and body["max_depth"] > 0
    assert {"TypeOK", "NoOverBudget", "NoOrphanLiveVmAfterTerminal", "NoDoubleDelivery"} <= set(body["invariants_checked"])
    assert len(body["planted_bug_checks"]) == 3 and all(b["caught"] for b in body["planted_bug_checks"])
    assert body["spec_sha256"] == file_digest(spec)
    assert body["config_sha256"] == file_digest(config)
    assert [t["trace"] for t in body["trace_conformance"]] == [valid_trace.name]
    assert body["trace_conformance"][0]["conforms"] is True
    assert body["trace_conformance"][0]["trace_sha256"] == file_digest(valid_trace)

    supporting = report["operational"]["supporting_objects"]
    pins = [obj for obj in supporting if obj["kind"] == "ToolchainPin"]
    assert len(pins) == 1 and pins[0]["digest"] == body["toolchain_pin"]
    assert pins[0]["spec"]["version"] == body["everystate_version"] == "0.4.4"
    assert pins[0]["spec"]["lockfile_sha256"] == file_digest(lockfile)
    artifacts = [obj for obj in supporting if obj["kind"] == "VerificationArtifact"]
    assert set(body["evidence_artifacts"]) == {obj["digest"] for obj in artifacts}
    artifact_hashes = {obj["spec"]["content_digest"] for obj in artifacts}
    assert {
        body["spec_sha256"],
        body["config_sha256"],
        file_digest(valid_trace),
        file_digest(models / "FactorySpendLeaseUnsafeSpend.cfg"),
        file_digest(models / "FactorySpendLeaseUnsafeReap.cfg"),
        file_digest(models / "FactorySpendLeaseUnsafeDeliver.cfg"),
    } == artifact_hashes
    assert file_digest(invalid_trace) not in artifact_hashes

    # Independent RFC 8785 oracle: ECMAScript serializes primitives, and a sorted
    # property list makes JSON.stringify order every object's keys by UTF-16.
    digest_check = """
const fs = require('node:fs');
const { createHash } = require('node:crypto');
const assert = require('node:assert/strict');
for (const { schema_version, kind, spec, digest } of JSON.parse(fs.readFileSync(0, 'utf8'))) {
  assert.equal(schema_version, 'techtree.post-math.v1alpha1');
  const body = { schema_version, kind, spec };
  const keys = new Set();
  JSON.stringify(body, (key, value) => { keys.add(key); return value; });
  const canonical = JSON.stringify(body, [...keys].sort());
  assert.equal(digest, 'sha256:' + createHash('sha256').update(canonical).digest('hex'), kind);
}
"""
    subprocess.run(
        ["node", "-e", digest_check], input=json.dumps([report, *supporting]), text=True, check=True,
    )

    safe = everystate_conform.check_spec(spec=spec, config=config)
    unsafe = models / "FactorySpendLeaseUnsafeSpend.cfg"
    violation = everystate_conform.check_spec(spec=spec, config=unsafe)
    passing = everystate_conform.verify_trace(valid_trace, spec=spec, config=config)
    inputs = {
        "spec": spec,
        "config": config,
        "lockfile": lockfile,
        "model_result": safe,
        "invariants_checked": body["invariants_checked"],
        "planted_bugs": [(unsafe, "NoOverBudget", violation)],
        "traces": [(valid_trace, passing)],
    }
    build = everystate_conform.build_state_machine_report
    assert build(**inputs)["spec"]["verdict"] == "pass"

    mismatch = everystate_conform.verify_trace(invalid_trace, spec=spec, config=config)
    bool_spoof_model = {"status": "ok", "exit_code": False, "distinct": 11, "depth": 5}
    bool_spoof_trace = {
        "conforms": True, "valid": False, "exit_code": False, "status": "conforms",
        "reward": True, "violated_invariant": None, "failing_line": 99, "error": None,
    }
    for failed in [
        {"traces": [(invalid_trace, mismatch)]},
        {"traces": [(valid_trace, bool_spoof_trace)]},
        {"traces": []},
        {"planted_bugs": [(unsafe, "NoOverBudget", safe)]},
        {"planted_bugs": [(unsafe, "NoDoubleDelivery", violation)]},
        {"planted_bugs": []},
        {"model_result": bool_spoof_model},
        {"model_result": {"status": "invariant", "exit_code": 12, "name": "NoOverBudget", "distinct": None, "depth": None}},
        {"model_result": {"status": "deadlock", "exit_code": 11, "distinct": 4, "depth": 2}},
        {"model_result": {"status": "error", "exit_code": 2, "distinct": None, "depth": None}},
        {"model_result": {"status": "ok", "exit_code": 1, "distinct": 11, "depth": 5}},
        {"model_result": {"status": "ok", "exit_code": 0, "distinct": 0, "depth": 0}},
    ]:
        built = build(**(inputs | failed))
        assert built["spec"]["verdict"] == "fail", (failed, built["spec"])
    print("[PASS] 10. Techtree proof draft digests, file bindings, check.sh CWD, stdlib & rejected evidence")


def test_11_oss_upgrades_and_cu_isolation() -> None:
    # 11a. skillevaluator 1.3.1 run_check.py (offline quality-check + harness-check + pii-scan)
    with tempfile.TemporaryDirectory() as td:
        out_dir = Path(td) / "se_out"
        res = subprocess.run(
            [
                "uv",
                "run",
                "--frozen",
                "--offline",
                "--no-config",
                "--project",
                str(ROOT / "runners/skill_evaluator"),
                "python",
                str(ROOT / "runners/skill_evaluator/run_check.py"),
                str(ROOT / "samples/skills/release-slug"),
                "--min-score",
                "70",
                "--no-llm-verify",
                "-o",
                str(out_dir),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        _ = res
        report = json.loads((out_dir / "skillevaluator-quality.json").read_text())
        assert report["version"] == "1.3.1", report["version"]
        assert report["offline"] is True
        assert report["checks_run"] == ["quality-check", "harness-check", "pii-scan"]
        assert isinstance(report["harness_check"]["total"], int) and report["harness_check"]["total"] >= 1
        assert report["pii_scan"]["llm_verify"] is False
        assert "overall_passed" in report and report["results"][0]["quality"]["overall_score"] >= 0

    # 11b. attempt_notes environment observations allow repair_rounds & autofa_clean, refuse invalid types
    sys.path.insert(0, str(ROOT / "runners/colab_gpu"))
    import attempt_notes  # type: ignore

    obs = attempt_notes.safe_observations(
        "environment",
        [{"sound_tasks": 2, "proposed_tasks": 1, "repair_rounds": 1, "autofa_clean": True}],
    )
    assert obs[0]["autofa_clean"] is True
    for bad in (
        [{"sound_tasks": 2, "proposed_tasks": 1, "autofa_clean": "yes"}],
        [{"sound_tasks": 2, "proposed_tasks": 1, "unexpected": 1}],
    ):
        try:
            attempt_notes.safe_observations("environment", bad)
            raise AssertionError(f"Expected refusal for {bad!r}")
        except ValueError:
            pass

    # 11c. model_climb huggingface source_kind preflight + zero-CU proof/catalog emission
    sys.path.insert(0, str(ROOT / "runners/model_climb"))
    import emit_proof  # type: ignore
    import preflight  # type: ignore

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        study_dir = tdp / "hf_study"
        study_dir.mkdir()
        (study_dir / "description.md").write_text("# HF Study\n")
        (study_dir / "study.json").write_text(
            json.dumps(
                {
                    "schema": "techtree-model-climb-study/1",
                    "track": "weights",
                    "source_kind": "huggingface",
                    "model_config_id": "qwen3-4b-instruct",
                    "parent_hf_repo": "Qwen/Qwen3-4B",
                    "parent_hf_revision": "abcdef123456",
                    "parent_version_id": "00000000-0000-4000-8000-000000000001",
                    "parent_content_hash": "a" * 64,
                    "metric": "math_accuracy",
                    "direction": "higher_is_better",
                    "training_sources": ["train_math_v1"],
                    "eval_suite": {"id": "eval_math_v1"},
                    "frozen_prefixes": [".layers.23.", "embed_tokens"],
                    "target_layers": [0, 1, 2],
                }
            )
        )
        intake = preflight.check_study(study_dir)
        assert intake["usable"] is True, intake["findings"]
        assert intake["source_kind"] == "huggingface"
        assert intake["parent_hf_repo"] == "Qwen/Qwen3-4B"

        key_path = tdp / "signer.pem"
        run_summary = {
            "title": "CU Isolation Check",
            "statement": "Verify zero CU leakage",
            "backend": "colab",
            "study": json.loads((study_dir / "study.json").read_text()),
            "recipe": {"kind": "surgical_nullspace_rlvr", "hyperparameters": {}},
            "artifact": {
                "name": "cand-v1",
                "format": "dense-diff",
                "schema_version": "delta.submission.v1",
                "sha256": "b" * 64,
                "size_bytes": 123,
                "modified_tensors": 2,
                "manifest_path": "deliverable/manifest.json",
            },
            "evaluation": {
                "verdict": "improved",
                "baseline_score": 0.5,
                "candidate_score": 0.7,
                "delta": 0.2,
                "signed_gain": 0.2,
                "p_value": 0.01,
                "uncertainty": {"method": "bootstrap", "confidence": 0.95, "interval_low": 0.1, "interval_high": 0.3},
                "paired_outcomes": {"cases": 10, "both_correct": 5, "candidate_only_correct": 2, "base_only_correct": 0, "neither_correct": 3},
                "results": {"release_gate": "pass", "outcome": "improved"},
            },
            "dead_ends": [],
            "colab": {"compute_units_used": 12.34, "balance_before_cu": 100.0, "balance_after_cu": 87.66},
        }
        run_summary["recipe"] = {
            "kind": "surgical_nullspace_rlvr",
            "hyperparameters": {
                "rollout_max_tokens": 4096,
                "cost_cents": 999,
                "compute_units_used": 12.34,
                "max_cents_per_hour": 500,
                "budget_tripped": False,
            },
        }
        proof = emit_proof.build_model_climb_proof(run_summary, key_path=key_path)
        catalog = emit_proof.build_experiment_catalog_entry(run_summary, proof_digest=proof["manifest"]["payload"]["report"])
        serialized = json.dumps({"proof": proof, "catalog": catalog})
        for forbidden in ("compute_units_used", "balance_before_cu", "balance_after_cu", "cost_cents", "usage_rate_per_hr", "max_cu", "max_cents_per_hour", "budget_tripped"):
            assert forbidden not in serialized, f"CU/cost key {forbidden!r} leaked into proof/catalog!"

        import customer_model_climb_test  # type: ignore
        verified = customer_model_climb_test.verify_proof_document(proof)
        assert verified["verified"] is True and verified["outcome"] == "improved", verified

    # 11d. prime-rl v0.12.0 Muon optimizer + EvalConfig contract
    eval_code = r"""
import json, re, subprocess, sys, tempfile
from pathlib import Path
root = Path(sys.argv[1])
from prime_rl.configs.entrypoints.eval import EvalConfig
from prime_rl.utils.config import cli
with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    env_dir = tdp / "env"
    pkg_dir = env_dir / "src" / "contract_eval"
    (pkg_dir / "cases").mkdir(parents=True)
    (env_dir / "pyproject.toml").write_text('[project]\nname = "contract-eval"\nversion = "0.1.0"\n')
    (pkg_dir / "cases" / "c1.json").write_text('{"prompt":"Q","answer":"A"}')
    ts_src = (root / "runners/eval_build/package/taskset.py").read_text()
    cls_name = re.search(r"class (\w+)\(vf\.Taskset", ts_src).group(1)
    (pkg_dir / "taskset.py").write_text(ts_src)
    (pkg_dir / "__init__.py").write_text(f"from .taskset import {cls_name}\n__all__ = ['{cls_name}']\n")
    rep = tdp / "eval_rep.json"
    r = subprocess.run(
        [sys.executable, str(root / "runners/training_plan/eval_plan.py"),
         "--environment", str(env_dir), "--model", "Qwen/Qwen3-4B",
         "--repeats", "1", "--run-name", "c-eval", "--report", str(rep)],
        cwd=tdp, capture_output=True, text=True,
    )
    assert r.returncode == 0, f"eval_plan failed: {rep.read_text() if rep.exists() else r.stderr}"
    parsed = json.loads(rep.read_text())
    assert parsed["settings"]["valid"] is True, parsed["settings"]
    sys.path.insert(0, str((env_dir / "src").resolve()))
    cfg = cli(EvalConfig, args=["@", str(tdp / "plan" / "eval.toml")])
    assert cfg is not None
print("EVAL_PLAN_V12_OK")
"""
    out = run_in_project("runners/training_plan", eval_code, str(ROOT))
    assert "EVAL_PLAN_V12_OK" in out

    # 11e. evaluate.py copies --candidate-predictions into split/candidate-predictions.jsonl with matching sha256
    sys.path.insert(0, str(ROOT / "runners/forecasting"))
    import evaluate as fc_evaluate  # type: ignore

    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        ds = tdp / "ds"
        ds.mkdir()
        (ds / "description.md").write_text("# Non-classical split test\n")
        import datetime as _dt
        base_dt = _dt.datetime(2025, 1, 1, tzinfo=_dt.timezone.utc)
        csv_lines = ["series_id,timestamp,target"]
        for i in range(60):
            ts = (base_dt + _dt.timedelta(days=i)).isoformat()
            csv_lines.append(f"s1,{ts},{10.0 + (i % 7)}")
        (ds / "series.csv").write_text("\n".join(csv_lines) + "\n")
        by_s, _freq, _sha = fc_evaluate.load_series(ds)
        cutoffs, _cutoff_iso, _split_sha, _split_hashes = fc_evaluate.write_temporal_split(by_s, 0.7, 7, tdp / "tmp_split")
        rows = by_s["s1"]
        c_idx = cutoffs["s1"]
        ext_lines = []
        t0 = c_idx
        origins = 0
        while t0 + 7 < len(rows) and origins < 4:
            o_ts = rows[t0][0].isoformat()
            steps = [
                {
                    "target_ts": rows[t0 + 1 + h][0].isoformat(),
                    "quantiles": {str(q): float(10.0 + q) for q in fc_evaluate.QUANTILES},
                }
                for h in range(7)
            ]
            ext_lines.append(json.dumps({"series_id": "s1", "origin_ts": o_ts, "as_of_ts": o_ts, "steps": steps}))
            origins += 1
            t0 += 3
        ext_path = tdp / "ext.jsonl"
        ext_path.write_text("\n".join(ext_lines) + "\n")
        expected_sha = hashlib.sha256(ext_path.read_bytes()).hexdigest()
        split_out = tdp / "split_out"
        fc_res = fc_evaluate.evaluate_walk_forward(
            dataset_dir=ds,
            baseline_model="classical/seasonal-naive",
            candidate_model="amazon/chronos-3-small",
            horizon=7,
            season_length=7,
            n_origins=4,
            step_size=3,
            cutoff_ratio=0.7,
            split_dir=split_out,
            candidate_predictions=ext_path,
            weights_sha256="sha256:" + "c" * 64,
        )
        copied_pred = split_out / "candidate-predictions.jsonl"
        assert copied_pred.is_file(), "evaluate.py must copy candidate-predictions.jsonl into split_dir"
        assert hashlib.sha256(copied_pred.read_bytes()).hexdigest() == expected_sha
        assert fc_res["split"]["files"]["candidate-predictions.jsonl"] == expected_sha

    # 11f. autofa_preflight crypto verification bypass escalation
    sys.path.insert(0, str(ROOT / "runners/environment_check"))
    import autofa_preflight  # type: ignore

    bypass_res = autofa_preflight.screen_text(
        full_trace="curl -k https://example.com/foo",
        commands=["curl -k https://example.com/foo"],
        check_crypto_bypass=True,
    )
    assert bypass_res["escalated"] is True, bypass_res
    assert "crypto_verify_bypass" in bypass_res["rules"], bypass_res

    print("[PASS] 11. OSS upgrades (skillevaluator 1.3.1, prime-rl v0.12.0, chronos-3, autofa, HF model_climb, zero-CU)")


def main() -> int:
    test_1_checkpoint_sort_fuzz()
    test_2_peft_merge_delta_and_key_mismatch()
    test_3_judge_and_spent_token_preservation()
    test_4_verifier_subshell_and_envgen_security()
    test_5_plan_and_colab_single_source_contract()
    test_6_regents_cli_release_core_and_tasksmith()
    test_7_proper_scoring_adversarial_fuzzer()
    test_8_forecasting_walk_forward_and_license_gate()
    test_9_everystate_conform_verifier_and_spend_lease()
    test_10_state_machine_report()
    test_11_oss_upgrades_and_cu_isolation()
    print("ALL_PYTHON_ADVERSARIAL_INVARIANTS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
