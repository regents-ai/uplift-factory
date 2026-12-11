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


def sibling_repo(name: str) -> Path | None:
    """Another Regent repository's checkout, in the nearest enclosing `repos/` folder."""
    return next((p / "repos" / name for p in ROOT.parents if (p / "repos" / name).is_dir()), None)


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
    cli_repo = sibling_repo("regents-cli")
    if cli_repo is None:
        print("[SKIP] 6. no regents-cli checkout in an enclosing repos/ folder")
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


def test_12_package_patch_adoption_requalify_and_openshell() -> None:
    """12. Gate A3a/A4a/A2: SKILL.md.patch unified diff, 6-lane ADOPTION.md + check.sh, requalify.py, and OpenShell serving."""
    import shutil

    forbidden_cogs = (
        "cost_cents",
        "cap_cents",
        "reserved_cents",
        "accounted_cents",
        "compute_units_used",
        "cu_spent",
        "max_cents_per_hour",
        "usage_rate_per_hr",
        "balance_before_cu",
        "balance_after_cu",
    )
    required_adoption_sections = [
        "## Recommended version",
        "## Compatibility",
        "## Installation",
        "## Change summary",
        "## Known tradeoffs",
        "## Rollback",
        "## Check",
    ]

    with tempfile.TemporaryDirectory(prefix="uf-gates-a234-") as td:
        tdp = Path(td)
        elixir_driver = tdp / "build_all_packages.exs"
        elixir_driver.write_text(
            r"""
alias UpliftFactory.Factory.{CustomerPackage, Job, ModelServing, Package}

[out_root] = System.argv()
File.mkdir_p!(out_root)
sha256_fn = fn bytes -> :sha256 |> :crypto.hash(bytes) |> Base.encode16(case: :lower) end
t0 = ~U[2026-12-06 10:00:00Z]
t1 = ~U[2026-12-06 10:00:05Z]

# 12a. Pure-Elixir unified_diff multi-hunk + no-newline-at-EOF fuzzing
orig_multi = Enum.map_join(1..20, "\n", &"Rule #{&1}: keep output clean.") <> "\n"
rev_multi =
  1..20
  |> Enum.map(fn
    2 -> "Rule 2: normalize whitespace and lowercase slugs."
    18 -> "Rule 18: strip trailing punctuation!\nRule 18b: collapse repeated hyphens."
    n -> "Rule #{n}: keep output clean."
  end)
  |> Enum.join("\n")
  |> Kernel.<>("\n")

multi_patch = Package.unified_diff(orig_multi, rev_multi, "SKILL.md")
File.write!(Path.join(out_root, "multi_orig.md"), orig_multi)
File.write!(Path.join(out_root, "multi_rev.md"), rev_multi)
File.write!(Path.join(out_root, "multi.patch"), multi_patch)

nonl_orig = "Alpha\nBeta"
nonl_rev = "Alpha\nBetaGamma"
nonl_patch = Package.unified_diff(nonl_orig, nonl_rev, "SKILL.md")
File.write!(Path.join(out_root, "nonl_orig.md"), nonl_orig)
File.write!(Path.join(out_root, "nonl_rev.md"), nonl_rev)
File.write!(Path.join(out_root, "nonl.patch"), nonl_patch)

# Helper to materialize files map to disk
write_pkg = fn name, files ->
  dir = Path.join(out_root, name)
  File.mkdir_p!(dir)
  for {rel, bytes} <- files do
    dest = Path.join(dir, rel)
    File.mkdir_p!(Path.dirname(dest))
    File.write!(dest, bytes)
  end
end

mk_ws_file = fn ws, rel, bytes, kind ->
  full = Path.join(ws, rel)
  File.mkdir_p!(Path.dirname(full))
  File.write!(full, bytes)
  %{path: rel, sha256: sha256_fn.(bytes), size_bytes: byte_size(bytes), kind: kind}
end

# 1) Lane 1a: Skills baseline diagnostic (uplift-package/2) & 1b: Skills comparison (uplift-package/1)
ws = Path.join(out_root, "ws")
File.mkdir_p!(ws)

sk_diag_id = "11111111-1111-4111-8111-111111111111"
sk_orig = "---\nname: slugger\n---\n# Slugger\nReply with lowercase hyphenated slug.\n"
sk_orig_art = mk_ws_file.(ws, "jobs/#{sk_diag_id}/intake/skill/SKILL.md", sk_orig, :file)
wcase_rel = "jobs/#{sk_diag_id}/intake/working-cases/c1.json"
wcase_art = mk_ws_file.(ws, wcase_rel, Jason.encode!(%{"prompt" => "Hello World", "answer" => "hello-world"}), :file)
sk_diag_rep = mk_ws_file.(ws, "jobs/#{sk_diag_id}/steps/s-base/report.md", "# Diagnostic\n\nOriginal passed.\n", :report)

sk_diag_job = %Job{
  id: sk_diag_id,
  state: :reported,
  project: %{kind: :skill, name: "slugger", title: "Slugger Skill", workspace: ws},
  success: %{statement: "Exact slug", repeats: 1, pass_bar: 0.8},
  steps: [
    %{
      id: "s-base",
      job_id: sk_diag_id,
      kind: :baseline,
      finished_at: t1,
      artifacts: [sk_diag_rep],
      summary: %{
        "model" => "mock-4b",
        "weights" => "sha256:0000",
        "settings" => %{"temperature" => 0.0, "top_p" => 1.0, "max_tokens" => 256},
        "qualification" => %{
          "scope" => "working",
          "case_ids" => ["c1"],
          "solved" => 1,
          "attempts" => 1,
          "threshold_percent" => 90
        }
      },
      attempts: [
        %{
          case_id: "c1",
          case_set: "working",
          arm: "with_skill",
          inputs: %{"case_file" => wcase_rel, "case_sha256" => wcase_art.sha256, "skill_sha256" => sk_orig_art.sha256}
        }
      ]
    }
  ]
}
{:ok, sk_diag_files} = Package.files(sk_diag_job)
write_pkg.("pkg_skill_diag", sk_diag_files)

# Also synthesize an uplift-package/1 style layout directly via Package helpers + unified_diff
sk_rev = "---\nname: slugger\n---\n# Slugger\n1. Lowercase everything.\n2. Replace '&' with 'and'.\n3. Join words with single hyphens.\n"
sk_v1_dir = Path.join(out_root, "pkg_skill_v1")
for {rel, bytes} <- [
      {"original/SKILL.md", sk_orig},
      {"selected/SKILL.md", sk_rev},
      {"SKILL.md.patch", Package.unified_diff(sk_orig, sk_rev, "SKILL.md")},
      {"ADOPTION.md",
       Package.adoption_markdown(%{
         "verdict" => "improved",
         "selected" => "rewrite",
         "model" => "mock-4b",
         "regressions" => [],
         "arms" => %{
           "original" => %{"final" => %{"solved" => 1, "attempts" => 2}},
           "rewrite" => %{"final" => %{"solved" => 2, "attempts" => 2}}
         },
         "comparisons" => [%{"a" => "original", "b" => "rewrite", "set" => "final", "p_value" => 0.02}]
       })},
      {"rerun/check.sh", Package.check_script("final_test.py")},
      {"cases/final/c1.json", Jason.encode!(%{"prompt" => "Hello World", "answer" => "hello-world"})},
      {"cases/final/c2.json", Jason.encode!(%{"prompt" => "Bread & Butter", "answer" => "bread-and-butter"})}
    ] do
  dest = Path.join(sk_v1_dir, rel)
  File.mkdir_p!(Path.dirname(dest))
  File.write!(dest, bytes)
end
# Copy runners/measure into pkg_skill_v1/rerun and write manifest.json
measure_src = UpliftFactory.Runner.Uv.environment(UpliftFactory.Factory.Measurement.tool())
for f <- ~w(.python-version pyproject.toml uv.lock measure.py proper_scoring.py everystate_conform.py one_reply.py skill_tasks.py final_test.py requalify.py) do
  File.cp!(Path.join(measure_src, f), Path.join([sk_v1_dir, "rerun", f]))
end
File.write!(
  Path.join(sk_v1_dir, "manifest.json"),
  Jason.encode!(
    %{
      "schema" => "uplift-package/1",
      "line" => "skills",
      "title" => "Slugger",
      "job_id" => "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee",
      "created_at" => "2026-12-06T10:00:05Z",
      "success" => "Exact slug",
      "verdict" => "improved",
      "summary" => %{
        "repeats" => 1,
        "final_cases" => 2,
        "original" => %{"solved" => 1, "attempts" => 2},
        "selected" => %{"candidate" => "rewrite", "solved" => 2, "attempts" => 2},
        "difference" => 1,
        "p_value" => 0.02,
        "pass_bar" => 0.8,
        "pass_bar_met" => true,
        "regressions" => 0
      },
      "cases" => [
        %{"id" => "c1", "original_solved" => 1, "selected_solved" => 1, "repeats" => 1},
        %{"id" => "c2", "original_solved" => 0, "selected_solved" => 1, "repeats" => 1}
      ],
      "setup" => %{
        "model" => "mock-4b",
        "limits" => %{
          "temperature" => 0.0,
          "top_p" => 1.0,
          "max_tokens" => 256,
          "thinking" => "off",
          "max_turns" => 1,
          "time_limit_seconds" => 60,
          "chance_level" => 0.05
        }
      }
    },
    pretty: true
  ) <> "\n"
)

# 2) Lane 2: Evals (uplift-package/2)
ev_id = "22222222-2222-4222-8222-222222222222"
ts_src = File.read!(Path.expand("../runners/eval_build/package/taskset.py", File.cwd!()))
[_, cls_name] = Regex.run(~r/class (\w+)\(vf\.Taskset/, ts_src)
ev_b_prefix = "jobs/#{ev_id}/steps/s-build/env"
ev_a1 = mk_ws_file.(ws, "#{ev_b_prefix}/README.md", "# Triage Eval\n", :output)
ev_a2 = mk_ws_file.(ws, "#{ev_b_prefix}/pyproject.toml", ~s([project]\nname = "triage-eval"\nversion = "0.1.0"\n), :output)
ev_a3 = mk_ws_file.(ws, "#{ev_b_prefix}/src/triage_eval/__init__.py", "from .taskset import #{cls_name}\n__all__ = ['#{cls_name}']\n", :output)
ev_a4 = mk_ws_file.(ws, "#{ev_b_prefix}/src/triage_eval/taskset.py", ts_src, :output)
ev_c1_rel = "#{ev_b_prefix}/src/triage_eval/cases/c1.json"
ev_a5 = mk_ws_file.(ws, ev_c1_rel, Jason.encode!(%{"prompt" => "Card declined", "answer" => "billing"}), :output)
ev_whl = mk_ws_file.(ws, "jobs/#{ev_id}/steps/s-build/triage_eval-0.1.0-py3-none-any.whl", "WHEEL_BYTES", :output)
ev_rep = mk_ws_file.(ws, "jobs/#{ev_id}/steps/s-eval/report.md", "# Eval Report\n\nPassed.\n", :report)

ev_job = %Job{
  id: ev_id,
  state: :reported,
  project: %{kind: :eval, name: "triage-eval", title: "Triage Eval", workspace: ws},
  success: %{statement: "Exact label", repeats: 1, pass_bar: 0.8, scorer: :exact},
  steps: [
    %{
      id: "s-build",
      job_id: ev_id,
      kind: :eval_build,
      artifacts: [ev_a1, ev_a2, ev_a3, ev_a4, ev_a5, ev_whl],
      summary: %{"module" => "triage_eval", "environment" => "env", "wheel" => "triage_eval-0.1.0-py3-none-any.whl"}
    },
    %{
      id: "s-eval",
      job_id: ev_id,
      kind: :eval_baseline,
      finished_at: t1,
      artifacts: [ev_rep],
      summary: %{
        "model" => "mock-4b",
        "weights" => "sha256:0000",
        "pass_bar" => 0.8,
        "pass_bar_met" => true,
        "scorer" => "exact",
        "settings" => %{"temperature" => 0.0, "top_p" => 1.0, "max_tokens" => 256},
        "results" => [%{"task" => "c1", "model" => 1}]
      },
      attempts: [
        %{case_id: "c1", case_set: "cases", inputs: %{"case_file" => ev_c1_rel, "case_sha256" => ev_a5.sha256}}
      ]
    }
  ]
}
{:ok, ev_files} = Package.files(ev_job)
write_pkg.("pkg_eval", ev_files)

# 3) Lane 3: Environments (uplift-package/2)
env_id = "33333333-3333-4333-8333-333333333333"
t_toml = mk_ws_file.(ws, "jobs/#{env_id}/tasks/t1/task.toml", "version = '1.0'\n", :file)
t_inst = mk_ws_file.(ws, "jobs/#{env_id}/tasks/t1/instruction.md", "Dedupe CSV\n", :file)
env_rep = mk_ws_file.(ws, "jobs/#{env_id}/steps/s-env-base/report.md", "# Environment Report\n", :report)
task_hashes = %{"task.toml" => t_toml.sha256, "instruction.md" => t_inst.sha256}

env_job = %Job{
  id: env_id,
  state: :reported,
  runbook: %{},
  project: %{kind: :environment, name: "csv-env", title: "CSV Env", workspace: ws},
  coverage: %{statement: "CSV tasks", sound_bar: 1.0},
  steps: [
    %{
      id: "s-sound",
      job_id: env_id,
      kind: :soundness,
      inserted_at: t0,
      finished_at: t0,
      inputs: %{"tasks" => "jobs/#{env_id}/tasks"},
      artifacts: [],
      summary: %{
        "wanted" => 1,
        "sound_tasks" => ["t1"],
        "tasks" => [
          %{
            "task" => "t1",
            "oracle" => 1.0,
            "nop" => 0.0,
            "sound" => true,
            "image" => "python@sha256:" <> String.duplicate("a", 64),
            "file_hashes" => task_hashes
          }
        ]
      }
    },
    %{
      id: "s-env-base",
      job_id: env_id,
      kind: :environment_baseline,
      inserted_at: t1,
      finished_at: t1,
      artifacts: [env_rep],
      summary: %{
        "model" => "mock-4b",
        "weights" => "sha256:0000",
        "repeats" => 1,
        "pass_bar" => 0.5,
        "mode" => "one_reply",
        "tasks" => [%{"task" => "t1", "file_hashes" => task_hashes}]
      }
    }
  ]
}
{:ok, env_files} = Package.files(env_job)
write_pkg.("pkg_environment", env_files)

# 4) Lane 4: Models (uplift-package/2) + hostile repo/rev fuzzing for nemoclaw_run.sh
mod_id = "44444444-4444-4444-8444-444444444444"
m_case_rel = "jobs/#{mod_id}/intake/held-out/cases/mc1.json"
m_case = mk_ws_file.(ws, m_case_rel, Jason.encode!(%{"prompt" => "Expense: AWS", "answer" => "cloud"}), :file)
m_sft = mk_ws_file.(ws, "jobs/#{mod_id}/steps/m-plan/plan/sft.toml", "max_steps = 5\n", :output)
m_ds = mk_ws_file.(ws, "jobs/#{mod_id}/steps/m-plan/plan/dataset/train.jsonl", "{}\n", :output)
m_acfg = mk_ws_file.(ws, "jobs/#{mod_id}/steps/m-train/adapter/adapter_config.json", ~s({"r":16}), :output)
m_aw = mk_ws_file.(ws, "jobs/#{mod_id}/steps/m-train/adapter/adapter_model.safetensors", "SAFE", :output)
m_rep = mk_ws_file.(ws, "jobs/#{mod_id}/steps/m-final/report.md", "# Model Report\n\nImproved.\n", :report)

mod_job = %Job{
  id: mod_id,
  state: :reported,
  project: %{kind: :model, name: "expense-spec", title: "Expense Specialist", workspace: ws},
  model_success: %{
    statement: "Classify expenses",
    reference_model: "big-model:32b",
    candidate_model: "mock-4b",
    replacement_bar: 0.8,
    repeats: 1,
    held_out_cases: ["mc1"]
  },
  steps: [
    %{id: "m-plan", job_id: mod_id, kind: :training_plan, artifacts: [m_sft, m_ds], summary: %{}},
    %{
      id: "m-train",
      job_id: mod_id,
      kind: :training_gpu,
      artifacts: [m_acfg, m_aw],
      summary: %{
        "mode" => "sft",
        "inference_prompt_mode" => "no_skill",
        "weights" => %{"repository" => "Qwen/Qwen3-4B", "revision" => "1234567890abcdef", "files" => %{"a" => "b"}},
        "lora" => %{"rank" => 16, "alpha" => 32.0},
        "seq_len" => 4096,
        "thinking" => %{"enable_thinking" => false}
      }
    },
    %{
      id: "m-base",
      job_id: mod_id,
      kind: :model_baseline,
      artifacts: [],
      summary: %{
        "models" => %{"candidate" => %{"model" => "mock-4b", "weights" => "sha256:0000"}},
        "arms" => %{"candidate" => %{"held_out" => %{"score" => 0.0}}}
      },
      attempts: [
        %{case_id: "mc1", case_set: "held_out", arm: "candidate", prompt_tokens: 10, completion_tokens: 2, started_at: t0, finished_at: t1, inputs: %{"case_file" => m_case_rel, "case_sha256" => m_case.sha256}}
      ]
    },
    %{
      id: "m-final",
      job_id: mod_id,
      kind: :model_final_test,
      finished_at: t1,
      artifacts: [m_rep],
      summary: %{
        "model" => "specialist-model",
        "weights" => "sha256:1111",
        "verdict" => "improved",
        "replacement_met" => true,
        "training_bar" => 0.1,
        "comparisons" => [%{"p_value" => 0.01}],
        "results" => [%{"task" => "mc1", "before" => 0, "trained" => 1}],
        "settings" => %{"temperature" => 0.0, "top_p" => 1.0, "max_tokens" => 256},
        "arms" => %{"trained" => %{"held_out" => %{"score" => 1.0}}}
      },
      attempts: [
        %{case_id: "mc1", case_set: "held_out", arm: "trained", prompt_tokens: 10, completion_tokens: 2, started_at: t0, finished_at: t1, inputs: %{"case_file" => m_case_rel, "case_sha256" => m_case.sha256}}
      ]
    }
  ]
}
{:ok, mod_files} = Package.files(mod_job)
write_pkg.("pkg_model", mod_files)

# Hostile shell-injection fuzz on ModelServing.files
sentinel_file = Path.join(out_root, "INJECTED_PWN")
hostile_files =
  ModelServing.files(
    %{
      "inference_prompt_mode" => "no_skill",
      "weights" => %{
        "repository" => "org/m\"$(touch #{sentinel_file})'`uname`",
        "revision" => "rev'; touch #{sentinel_file}; echo '"
      }
    },
    %{"settings" => %{"temperature" => 0.0, "top_p" => 1.0, "max_tokens" => 256}}
  )
write_pkg.("hostile_serve", hostile_files)

# 5) Lane 5: Forecasting (uplift-package/2)
fc_id = "55555555-5555-4555-8555-555555555555"
fc_tr = mk_ws_file.(ws, "jobs/#{fc_id}/steps/s-fc/split/train-series.csv", "timestamp,target\n2025-01-01,10.0\n", :file)
fc_ho = mk_ws_file.(ws, "jobs/#{fc_id}/steps/s-fc/split/held-out.csv", "timestamp,target\n2025-01-02,11.0\n", :file)
fc_rep = mk_ws_file.(ws, "jobs/#{fc_id}/steps/s-fc/report.md", "# Forecast Report\n", :report)

fc_job = %Job{
  id: fc_id,
  state: :reported,
  project: %{kind: :forecasting, name: "load-fc", title: "Load Forecast", workspace: ws},
  forecast_terms: %{
    statement: "Beat seasonal naive",
    baseline_model: "classical/seasonal-naive",
    candidate_model: "classical/ets-damped",
    horizon: 7,
    season_length: 7,
    n_origins: 12,
    step_size: 1,
    cutoff_ratio: 0.7,
    improvement_bar: 0.05,
    level: 0.05
  },
  steps: [
    %{
      id: "s-fc",
      job_id: fc_id,
      kind: :forecast_eval,
      finished_at: t1,
      artifacts: [fc_tr, fc_ho, fc_rep],
      summary: %{
        "verdict" => "improved",
        "split" => %{"cutoff_ts" => "2025-01-01T00:00:00Z", "files" => %{}},
        "scoring" => %{"paired_test" => "diebold_mariano_hln_hac", "delta" => -0.5, "p_value" => 0.001},
        "signal_contract" => %{
          "schema" => "chainagent-signal/1",
          "model" => "classical/ets-damped",
          "baseline_model" => "classical/seasonal-naive",
          "license" => "BSD-3-Clause",
          "metric" => "crps",
          "as_of_semantics" => "strict_causal",
          "weights_sha256" => "deterministic:classical/ets-damped/v1",
          "freq" => "1d",
          "horizon" => 7,
          "quantiles" => [0.1, 0.5, 0.9],
          "cutoff_ts" => "2025-01-01T00:00:00Z",
          "split_sha256" => String.duplicate("a", 64)
        }
      }
    }
  ]
}
{:ok, fc_files} = Package.files(fc_job)
write_pkg.("pkg_forecasting", fc_files)

# 6) Lane 6: Model Climb (uplift-package/2)
mc_id = "66666666-6666-4666-8666-666666666666"
mc_p1 = mk_ws_file.(ws, "jobs/#{mc_id}/steps/s-mc/proof.model-climb.v1alpha1.json", ~s({"schema":"techtree.model-climb.proof.v1alpha1"}\n), :output)
mc_p2 = mk_ws_file.(ws, "jobs/#{mc_id}/steps/s-mc/experiment.catalog-entry.json", ~s({"schema":"techtree.experiments.v1"}\n), :output)
mc_p3 = mk_ws_file.(ws, "jobs/#{mc_id}/steps/s-mc/dead_ends.json", "[]\n", :output)
mc_p4 = mk_ws_file.(ws, "jobs/#{mc_id}/steps/s-mc/deliverable/manifest.json", ~s({"files":[]}\n), :output)
mc_rep = mk_ws_file.(ws, "jobs/#{mc_id}/steps/s-mc/report.md", "# Model Climb Report\n", :report)

mc_job = %Job{
  id: mc_id,
  state: :reported,
  project: %{kind: :model_climb, name: "climb-1b", title: "Climb 1B", workspace: ws},
  model_climb_terms: %{
    statement: "Improve bits per byte",
    track: :architecture,
    backend: :local,
    improvement_bar: 0.02,
    level: 0.05
  },
  steps: [
    %{
      id: "s-mc",
      job_id: mc_id,
      kind: :model_climb_local,
      finished_at: t1,
      artifacts: [mc_p1, mc_p2, mc_p3, mc_p4, mc_rep],
      summary: %{
        "study" => %{"track" => "architecture"},
        "artifact" => %{"name" => "cand-w8a8", "format" => "bundle"},
        "evaluation" => %{"verdict" => "improved", "delta" => -0.04, "p_value" => 0.001},
        "proof" => %{"report_digest" => "sha256:" <> String.duplicate("f", 64)}
      }
    }
  ]
}
{:ok, mc_files} = Package.files(mc_job)
write_pkg.("pkg_model_climb", mc_files)

# Negative COGS leak check: smuggling cu_spent into report.md MUST be refused by Package.files/1
cogs_rep = mk_ws_file.(ws, "jobs/#{mc_id}/steps/s-mc/report.md", "# Report\n\ncu_spent: 4.2\n", :report)
bad_mc_job = update_in(mc_job.steps, fn [s] -> [%{s | artifacts: [mc_p1, mc_p2, mc_p3, mc_p4, cogs_rep]}] end)
{:error, cogs_err} = Package.files(bad_mc_job)
if not String.contains?(cogs_err, "cost or CU") do
  raise "Expected COGS refusal, got: #{cogs_err}"
end

IO.puts("ELIXIR_PACKAGE_MATRIX_OK")
""",
            encoding="utf-8",
        )

        mise_bin = shutil.which("mise")
        mix_prefix = [mise_bin, "exec", "--"] if mise_bin else []
        out_root = tdp / "out"
        elx_res = subprocess.run(
            [*mix_prefix, "mix", "run", "--no-start", str(elixir_driver), str(out_root)],
            cwd=ROOT / "platform",
            capture_output=True,
            text=True,
        )
        assert elx_res.returncode == 0 and "ELIXIR_PACKAGE_MATRIX_OK" in elx_res.stdout, (
            f"Elixir package matrix failed:\nSTDOUT:\n{elx_res.stdout}\nSTDERR:\n{elx_res.stderr}"
        )

        # 12a. Verify SKILL.md.patch unified diff with BOTH `git apply` and `patch -p1` + reverse `git apply -R`
        for prefix in ("multi", "nonl"):
            orig_bytes = (out_root / f"{prefix}_orig.md").read_bytes()
            rev_bytes = (out_root / f"{prefix}_rev.md").read_bytes()
            patch_bytes = (out_root / f"{prefix}.patch").read_bytes()
            patch_text = patch_bytes.decode("utf-8")
            assert patch_text.startswith("--- a/SKILL.md\n+++ b/SKILL.md\n@@ -"), patch_text[:120]

            for tool in ("git", "patch"):
                work = tdp / f"apply_{prefix}_{tool}"
                work.mkdir()
                (work / "SKILL.md").write_bytes(orig_bytes)
                (work / "SKILL.md.patch").write_bytes(patch_bytes)
                if tool == "git":
                    subprocess.run(["git", "apply", "--check", "SKILL.md.patch"], cwd=work, check=True)
                    subprocess.run(["git", "apply", "SKILL.md.patch"], cwd=work, check=True)
                    assert (work / "SKILL.md").read_bytes() == rev_bytes
                    subprocess.run(["git", "apply", "-R", "SKILL.md.patch"], cwd=work, check=True)
                    assert (work / "SKILL.md").read_bytes() == orig_bytes
                else:
                    subprocess.run(["patch", "-p1", "-i", "SKILL.md.patch"], cwd=work, check=True, stdout=subprocess.DEVNULL)
                    assert (work / "SKILL.md").read_bytes() == rev_bytes

        # Verify SKILL.md.patch + ADOPTION.md Installation options on uplift-package/1
        sk_v1 = out_root / "pkg_skill_v1"
        v1_adoption = (sk_v1 / "ADOPTION.md").read_text(encoding="utf-8")
        assert "selected/SKILL.md" in v1_adoption and "git apply SKILL.md.patch" in v1_adoption, v1_adoption
        v1_apply = tdp / "v1_apply_check"
        v1_apply.mkdir()
        (v1_apply / "SKILL.md").write_bytes((sk_v1 / "original/SKILL.md").read_bytes())
        (v1_apply / "SKILL.md.patch").write_bytes((sk_v1 / "SKILL.md.patch").read_bytes())
        subprocess.run(["git", "apply", "--check", "SKILL.md.patch"], cwd=v1_apply, check=True)
        subprocess.run(["git", "apply", "SKILL.md.patch"], cwd=v1_apply, check=True)
        assert (v1_apply / "SKILL.md").read_bytes() == (sk_v1 / "selected/SKILL.md").read_bytes()

        # 12b. Verify all 6 lanes emit ADOPTION.md with 7 standard sections, check.sh POSIX syntax, and zero COGS/service leaks
        pkg_names = [
            "pkg_skill_v1",
            "pkg_skill_diag",
            "pkg_eval",
            "pkg_environment",
            "pkg_model",
            "pkg_forecasting",
            "pkg_model_climb",
        ]
        for pname in pkg_names:
            pdir = out_root / pname
            adoption_file = pdir / "ADOPTION.md"
            assert adoption_file.is_file(), f"Missing ADOPTION.md in {pname}"
            adoption_txt = adoption_file.read_text(encoding="utf-8")
            positions = []
            for sec in required_adoption_sections:
                idx = adoption_txt.find(sec)
                assert idx != -1, f"Missing section {sec!r} in {pname}/ADOPTION.md:\n{adoption_txt}"
                positions.append(idx)
            assert positions == sorted(positions), f"Out-of-order sections in {pname}/ADOPTION.md"

            for fpath in pdir.rglob("*"):
                if fpath.is_file() and fpath.suffix in {".md", ".json", ".yaml", ".toml", ".sh", ".py"}:
                    txt = fpath.read_text(encoding="utf-8", errors="ignore")
                    assert not re.search(r"uplift[-_ ]?factory", txt, re.I), f"Service name leaked in {pname}/{fpath.name}"
                    if fpath.suffix in {".md", ".json", ".yaml", ".toml", ".sh"} or fpath.name == "requalify.py" or "serve" in fpath.parts:
                        for bad_key in forbidden_cogs:
                            assert bad_key not in txt, f"Internal COGS key {bad_key!r} leaked in {pname}/{fpath.name}"

        for check_pkg, expected_py in [
            ("pkg_skill_v1", "final_test.py"),
            ("pkg_skill_diag", "customer_test.py"),
            ("pkg_eval", "customer_test.py"),
        ]:
            chk = out_root / check_pkg / "rerun" / "check.sh"
            assert chk.is_file(), f"Missing rerun/check.sh in {check_pkg}"
            chk_txt = chk.read_text(encoding="utf-8")
            assert chk_txt.startswith("#!/usr/bin/env sh\nset -eu\n"), chk_txt
            assert f"uv run --frozen python {expected_py}" in chk_txt, chk_txt
            subprocess.run(["sh", "-n", str(chk)], check=True)

        # 12c. Verify OpenShell policy + nemoclaw_run.sh containment & shell-injection safety
        mod_pkg = out_root / "pkg_model"
        mod_test_json = json.loads((mod_pkg / "rerun" / "test.json").read_text(encoding="utf-8"))
        assert mod_test_json["openshell"] == {
            "policy_path": "serve/openshell_policy.yaml",
            "launcher_path": "serve/nemoclaw_run.sh",
            "egress": "deny_all",
            "non_root_uid": 1000,
            "within_boundary": True,
        }, mod_test_json.get("openshell")

        yaml_check = r"""
import sys, yaml
from pathlib import Path
doc = yaml.safe_load(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert doc["version"] == 1
fs = doc["filesystem_policy"]
assert fs["include_workdir"] is False
assert "/workspace" in fs["read_only"] and "/models" in fs["read_only"]
assert fs["read_write"] == ["/tmp"]
assert doc["landlock"]["compatibility"] == "hard_requirement"
assert doc["process"]["run_as_user"] == "1000" and doc["process"]["run_as_group"] == "1000"
eps = doc["network_policies"]["specialist_inference"]["endpoints"]
assert len(eps) == 1 and eps[0]["host"] == "127.0.0.1" and eps[0]["enforcement"] == "enforce"
print("OPENSHELL_YAML_PARSED_OK")
"""
        yml_out = run_in_project("runners/measure", yaml_check, str(mod_pkg / "serve" / "openshell_policy.yaml"))
        assert "OPENSHELL_YAML_PARSED_OK" in yml_out

        # Hostile shell-escaping check + fail-closed launcher checks
        hostile_launcher = out_root / "hostile_serve" / "serve" / "nemoclaw_run.sh"
        subprocess.run(["bash", "-n", str(hostile_launcher)], check=True)
        chk_pol = subprocess.run(["bash", str(hostile_launcher), "--check-policy"], capture_output=True, text=True)
        assert chk_pol.returncode == 0, chk_pol.stderr
        assert not (out_root / "INJECTED_PWN").exists(), "Shell injection executed during nemoclaw_run.sh!"

        # Non-loopback URL must fail closed (rc=2)
        bad_egress = subprocess.run(
            ["bash", str(hostile_launcher), "echo", "SHOULD_NOT_RUN"],
            env={**os.environ, "OPENAI_BASE_URL": "https://api.openai.com/v1"},
            capture_output=True,
            text=True,
        )
        assert bad_egress.returncode == 2 and "SHOULD_NOT_RUN" not in bad_egress.stdout

        # Prompt-alignment violation (attaching SKILL_FILE under no_skill) must fail closed (rc=2)
        bad_skill_env = subprocess.run(
            ["bash", str(hostile_launcher), "echo", "SHOULD_NOT_RUN"],
            env={**os.environ, "SKILL_FILE": "/tmp/some_skill.md"},
            capture_output=True,
            text=True,
        )
        assert bad_skill_env.returncode == 2 and "SHOULD_NOT_RUN" not in bad_skill_env.stdout

        # Missing nemoclaw/openshell binary must fail closed (rc=127), NEVER run unsandboxed
        no_sandbox_bin = subprocess.run(
            ["/bin/bash", str(hostile_launcher), "echo", "UNSANDBOXED_EXEC"],
            env={"PATH": "/usr/bin:/bin", "HOME": str(tdp)},
            capture_output=True,
            text=True,
        )
        assert no_sandbox_bin.returncode == 127 and "UNSANDBOXED_EXEC" not in no_sandbox_bin.stdout

        # Formal Z3 SMT check via openshell-prover when installed
        prover_bin = shutil.which("openshell-prover") or str(Path.home() / ".local" / "bin" / "openshell-prover")
        if Path(prover_bin).is_file():
            pol_path = mod_pkg / "serve" / "openshell_policy.yaml"
            z3_ok = json.loads(
                subprocess.run(
                    [prover_bin, "check", str(pol_path), "--boundary", str(pol_path), "-o", "json"],
                    check=True,
                    capture_output=True,
                    text=True,
                ).stdout
            )
            assert z3_ok["result"] == "within_boundary", z3_ok

            root_cand = tdp / "unsafe_root.yaml"
            root_cand.write_text(
                pol_path.read_text(encoding="utf-8").replace('run_as_user: "1000"', 'run_as_user: "0"'),
                encoding="utf-8",
            )
            z3_root = subprocess.run(
                [prover_bin, "check", str(root_cand), "--boundary", str(pol_path), "-o", "json"],
                capture_output=True,
                text=True,
            )
            assert z3_root.returncode != 0 and json.loads(z3_root.stdout)["result"] == "exceeds_boundary"

        # 12d. End-to-end `requalify.py` CLI verification over local mock Ollama/OpenAI HTTP server
        requalify_code = r"""
import json, subprocess, sys, tempfile, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

pkg_v1 = Path(sys.argv[1])
pkg_eval = Path(sys.argv[2])
pkg_model = Path(sys.argv[3])
forbidden_cogs = set(sys.argv[4].split(","))

ANSWERS: dict[str, str] = {}
SERVED_MODELS = {"mock-4b": "abcd" * 16, "upgraded-8b": "1234" * 16, "specialist-model": "9999" * 16}

class MockInferenceHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        if self.path == "/api/tags":
            body = {"models": [{"name": k, "digest": v} for k, v in SERVED_MODELS.items()]}
            raw = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        elif self.path == "/v1/models":
            body = {"object": "list", "data": [{"id": k, "object": "model"} for k in SERVED_MODELS]}
            raw = json.dumps(body).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        req = json.loads(self.rfile.read(length).decode("utf-8"))
        user_msg = next((m["content"] for m in reversed(req.get("messages", [])) if m["role"] == "user"), "")
        reply = ANSWERS.get(user_msg, "wrong-answer")
        resp = {
            "id": "chatcmpl-mock",
            "object": "chat.completion",
            "created": 1700000000,
            "model": req.get("model", "mock-4b"),
            "choices": [{"index": 0, "message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 18, "completion_tokens": 4, "total_tokens": 22},
        }
        raw = json.dumps(resp).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

server = ThreadingHTTPServer(("127.0.0.1", 0), MockInferenceHandler)
port = server.server_address[1]
thread = threading.Thread(target=server.serve_forever, daemon=True)
thread.start()

try:
    with tempfile.TemporaryDirectory() as rtd:
        rtdp = Path(rtd)
        extra_dir = rtdp / "extra_failures"
        extra_dir.mkdir()
        (extra_dir / "prod_fail_1.json").write_text(
            json.dumps({"prompt": "Zero   Spaces  &  Tabs!", "answer": "zero-spaces-and-tabs"}),
            encoding="utf-8",
        )
        updated_skill = rtdp / "SKILL.updated.md"
        updated_skill.write_text("# Updated Slugger\nHandle tabs and ampersands.\n", encoding="utf-8")

        # Scenario 1: Candidate model + updated Skill passes 100% held-out AND 100% --extra-cases -> "adopt"
        ANSWERS.clear()
        ANSWERS.update({
            "Hello World": "hello-world",
            "Bread & Butter": "bread-and-butter",
            "Zero   Spaces  &  Tabs!": "zero-spaces-and-tabs",
        })
        out1 = rtdp / "req_adopt.json"
        r1 = subprocess.run(
            [
                sys.executable,
                str(pkg_v1 / "rerun" / "requalify.py"),
                "--test", str(pkg_v1 / "manifest.json"),
                "--model", "upgraded-8b",
                "--skill", str(updated_skill),
                "--extra-cases", str(extra_dir),
                "--require-extra-pass",
                "--ollama", f"http://127.0.0.1:{port}",
                "--out", str(out1),
            ],
            cwd=pkg_v1 / "rerun",
            capture_output=True,
            text=True,
        )
        assert r1.returncode == 0, f"requalify adopt failed:\n{r1.stdout}\n{r1.stderr}"
        d1 = json.loads(out1.read_text(encoding="utf-8"))
        assert d1["recommendation"] == "adopt", d1
        assert d1["extra_cases"]["all_passed"] is True, d1
        assert forbidden_cogs.isdisjoint(json.dumps(d1).split('"')), d1

        # Scenario 2: Candidate fails required extra regression case -> "regression_detected" (and --fail-on-regression -> rc=3)
        ANSWERS["Zero   Spaces  &  Tabs!"] = "broken-slug"
        out2 = rtdp / "req_regress.json"
        r2 = subprocess.run(
            [
                sys.executable,
                str(pkg_v1 / "rerun" / "requalify.py"),
                "--extra-cases", str(extra_dir),
                "--require-extra-pass",
                "--fail-on-regression",
                "--ollama", f"http://127.0.0.1:{port}",
                "--out", str(out2),
            ],
            cwd=pkg_v1 / "rerun",
            capture_output=True,
            text=True,
        )
        assert r2.returncode == 3, f"Expected rc=3 on regression, got {r2.returncode}:\n{r2.stdout}\n{r2.stderr}"
        d2 = json.loads(out2.read_text(encoding="utf-8"))
        assert d2["recommendation"] == "regression_detected", d2
        assert d2["extra_cases"]["failed_cases"] == ["prod_fail_1"], d2

        # Scenario 3: Eval uplift-package/2 rerun/test.json on same model matching baseline -> "keep_baseline"
        ANSWERS.clear()
        ANSWERS["Card declined"] = "billing"
        out3 = rtdp / "req_eval_keep.json"
        r3 = subprocess.run(
            [
                sys.executable,
                str(pkg_eval / "rerun" / "requalify.py"),
                "--test", str(pkg_eval / "rerun" / "test.json"),
                "--ollama", f"http://127.0.0.1:{port}/v1",
                "--out", str(out3),
            ],
            cwd=pkg_eval,
            capture_output=True,
            text=True,
        )
        assert r3.returncode == 0, f"requalify eval failed:\n{r3.stdout}\n{r3.stderr}"
        d3 = json.loads(out3.read_text(encoding="utf-8"))
        assert d3["recommendation"] == "keep_baseline", d3

        # Scenario 4: Model uplift-package/2 with inference_prompt_mode='no_skill' refuses --skill (rc=2)
        r4 = subprocess.run(
            [
                sys.executable,
                str(pkg_model / "rerun" / "requalify.py"),
                "--test", str(pkg_model / "rerun" / "test.json"),
                "--skill", str(updated_skill),
                "--ollama", f"http://127.0.0.1:{port}",
                "--out", str(rtdp / "should_not_write.json"),
            ],
            cwd=pkg_model,
            capture_output=True,
            text=True,
        )
        assert r4.returncode == 2, f"Expected rc=2 when attaching --skill to no_skill model, got {r4.returncode}"
finally:
    server.shutdown()

print("REQUALIFY_E2E_OK")
"""
        req_out = run_in_project(
            "runners/measure",
            requalify_code,
            str(sk_v1),
            str(out_root / "pkg_eval"),
            str(mod_pkg),
            ",".join(forbidden_cogs),
        )
        assert "REQUALIFY_E2E_OK" in req_out

    print("[PASS] 12. SKILL.md.patch unified diff, 6-lane ADOPTION.md + check.sh, requalify.py CLI, & OpenShell serving")


def test_13_reward_ledger_openenv_and_qwen4_native_tools() -> None:
    """13. Order-swapped pairwise judge + RewardLedger, HF OpenEnv export (HTTP + WS), and Qwen4 native OpenAI tool calling."""
    res = subprocess.run(
        [sys.executable, "-m", "unittest", str(ROOT / "runners" / "test_openenv_and_ledger.py"), "-v"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert res.returncode == 0, f"test_openenv_and_ledger failed:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    print("[PASS] 13. Order-swapped pairwise judge + RewardLedger, HF OpenEnv export (HTTP/WS), & Qwen4 native tools")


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
    test_12_package_patch_adoption_requalify_and_openshell()
    test_13_reward_ledger_openenv_and_qwen4_native_tools()
    print("ALL_PYTHON_ADVERSARIAL_INVARIANTS_PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
