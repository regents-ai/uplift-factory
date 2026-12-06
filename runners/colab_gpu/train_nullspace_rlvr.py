"""Surgical Weight-Space vLLM-RLVR + Null-Space Projection + Multi-Seed Shrinkage Soup
driver on ephemeral Google Colab NVIDIA GPUs (`L4`, `G4`, `A100`, `H100`, `auto`).

Workflow:
  1. Offline pre-GPU soundness & leakage check (`runners/model_climb/preflight.py`) —
     fails at 0 CU if parent hashes, frozen prefixes, or training/eval splits fail.
  2. Allocates an ephemeral Colab GPU via `ColabSession(gpu=..., max_cu=...)` with
     write-ahead `spend.json`, live CU hard-brake, and guaranteed `colab stop`.
  3. Runs batched `vLLM` `processed_logprobs` on-policy RLVR rollouts (default
     `--max-tokens 4096` to eliminate long-CoT math truncation) updating only the
     target mid-to-late output projections (`layers.11..22`) with ARC/MMLU activation
     null-space projection while keeping Layer 23, `embed_tokens`, final `norm`, and
     vision tensors bit-for-bit frozen.
  4. Synthesizes multi-seed soups + anchor shrinkage candidates, evaluates on the
     official `delta public-eval` vLLM + WASI suite, selects the strictly best
     verified candidate, builds a lossless `delta.submission.v1` `dense-diff` patch,
     verifies exact bit-for-bit `reconstruct()` equality across all tensors + `delta validate`.
  5. Downloads the verified patch via `ColabSession.download_chunked()`, emits a
     signed `techtree.model-climb.proof.v1alpha1` proof + `techtree.experiments.v1`
     catalog entry + `dead_ends.json`, and writes `model_climb.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any

from session import VALID_GPU_CHOICES, ColabError, ColabSession

MODEL_CLIMB_RUNNER = Path(__file__).resolve().parent.parent / "model_climb"
BUILTIN_RECIPES_DIR = MODEL_CLIMB_RUNNER / "recipes"
if str(MODEL_CLIMB_RUNNER) not in sys.path:
    sys.path.insert(0, str(MODEL_CLIMB_RUNNER))

from emit_proof import build_experiment_catalog_entry, build_model_climb_proof  # noqa: E402
from preflight import check_study  # noqa: E402

REMOTE_RLVR_DRIVER = r'''
import hashlib, json, os, shutil, subprocess, sys, time
from pathlib import Path

WORK = Path("/content/uf_mc_weights")
META = json.loads((WORK / "meta.json").read_text())
STUDY = META["study"]
SOURCE_KIND = STUDY.get("source_kind", "deltaleague")
OUT = WORK / "outputs"
OUT.mkdir(parents=True, exist_ok=True)


def run(cmd, *, cwd=None, env=None, check=True):
    print("+", " ".join(map(str, cmd)), flush=True)
    proc = subprocess.run(cmd, cwd=cwd, env=env, text=True)
    if check and proc.returncode != 0:
        raise RuntimeError(f"Command failed ({proc.returncode}): {' '.join(map(str, cmd))}")
    return proc


gpu_raw = subprocess.check_output(
    ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
    text=True,
).strip().splitlines()[0]
print(f"GPU: {gpu_raw}", flush=True)

env = dict(os.environ)
env.pop("UV_SYSTEM_PYTHON", None)
env["PATH"] = f"/content/vllm312/bin:/usr/local/cuda/bin:{Path.home() / '.local/bin'}:{env.get('PATH', '')}"
env["PYTHONUNBUFFERED"] = "1"
env["VLLM_ENABLE_V1_MULTIPROCESSING"] = "0"

if not shutil.which("uv", path=env["PATH"]):
    run(["bash", "-lc", "curl -LsSf https://astral.sh/uv/install.sh | sh"], env=env)

vpy = Path("/content/vllm312/bin/python")
dl_dir = WORK / "deltaleague"
eval_delta = Path("/content/eval312/bin/delta")

if SOURCE_KIND == "huggingface":
    if not vpy.exists():
        run(["uv", "venv", "--python", "3.12", "/content/vllm312"], env=env)
        run(
            [
                "uv", "pip", "install", "--python", str(vpy),
                "vllm",
                "transformers>=5.22.1",
                "peft>=0.18.0",
                "verifiers==0.5.0",
                "datasets>=4.0.0",
                "safetensors>=0.7.0",
                "huggingface_hub",
                "accelerate",
            ],
            env=env,
        )
    parent_dir = WORK / "parent_model"
    if not (parent_dir / "model.safetensors").exists():
        dl_code = f"""
from huggingface_hub import snapshot_download
from pathlib import Path
import shutil
snap = Path(snapshot_download(repo_id={STUDY["parent_hf_repo"]!r}, revision={STUDY["parent_hf_revision"]!r}))
dst = Path({str(parent_dir)!r})
if dst.exists():
    shutil.rmtree(dst)
shutil.copytree(snap, dst, symlinks=False)
print("HF_PARENT_READY", dst)
"""
        run([str(vpy), "-c", dl_code], env=env)
else:
    if not dl_dir.exists():
        run(["git", "clone", "--depth", "1", "https://github.com/ilblackdragon/deltaleague.git", str(dl_dir)], env=env)
    if not vpy.exists():
        run(["uv", "venv", "--python", "3.12", "/content/vllm312"], env=env)
        run(
            [
                "uv", "pip", "install", "--python", str(vpy),
                "vllm",
                "ninja",
                "transformers==5.22.1",
                "peft>=0.18.0",
                "verifiers==0.5.0",
                "tokenizers==0.23.3",
                "safetensors==0.8.0",
                "flash-linear-attention==0.6.0",
                "pyarrow",
                "wasmtime==50.0.1",
                "datasets==4.8.5",
                "typer==0.16.0",
                "httpx==0.28.1",
                "filelock",
            ],
            env=env,
        )
        run(["uv", "pip", "install", "--python", str(vpy), "--no-deps", str(dl_dir)], env=env)
    if not eval_delta.exists():
        run(["uv", "venv", "--python", "3.12", "/content/eval312"], env=env)
        run(["uv", "pip", "install", "--python", "/content/eval312/bin/python", f"{dl_dir}[public-eval]"], env=env)
    env["PYTHONPATH"] = f"{dl_dir}:{env.get('PYTHONPATH', '')}"
    parent_dir = WORK / "parent_model"
    if not (parent_dir / "model.safetensors").exists():
        run([str(eval_delta), "model", "pull", STUDY["parent_version_id"], "--output", str(parent_dir)], env=env)

# 3. Execute surgical null-space RLVR recipe payload (train + eval + soup)
recipe_dir = WORK / "recipe"
entry = recipe_dir / META.get("recipe_entry", "run_nullspace_rlvr_recipe.py")
if not entry.is_file():
    raise RuntimeError(f"Missing recipe entrypoint inside uploaded payload: {entry}")

recipe_out = OUT / "recipe_result.json"
run(
    [
        str(vpy), "-u", str(entry),
        "--parent-dir", str(parent_dir),
        "--study", str(WORK / "study.json"),
        "--meta", str(WORK / "meta.json"),
        "--output-dir", str(OUT),
        "--result-json", str(recipe_out),
    ],
    cwd=str(recipe_dir),
    env=env,
)

res = json.loads(recipe_out.read_text())
winner_ckpt = Path(res["winner_checkpoint"])
if not (winner_ckpt / "model.safetensors").is_file():
    raise RuntimeError(f"Winner checkpoint missing model.safetensors: {winner_ckpt}")

# 4. Build lossless dense-diff patch + bit-for-bit reconstruct() equality check
patch_dir = OUT / "deliverable"
if patch_dir.exists():
    shutil.rmtree(patch_dir)
patch_dir.mkdir(parents=True)

if SOURCE_KIND == "huggingface":
    build_code = f"""
import hashlib, json
from pathlib import Path
import torch
from safetensors import safe_open
from safetensors.torch import load_file, save_file

def file_hash(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while buf := f.read(4 << 20):
            h.update(buf)
    return h.hexdigest()

parent_dir = Path({str(parent_dir)!r})
winner_dir = Path({str(winner_ckpt)!r})
patch_dir = Path({str(patch_dir)!r})
frozen_prefixes = {list(STUDY.get("frozen_prefixes", ["embed_tokens", "lm_head", ".norm.weight"]))!r}

parent_st = parent_dir / "model.safetensors"
winner_st = winner_dir / "model.safetensors"

patch_tensors, mapping, violations = {{}}, {{}}, []
with safe_open(str(parent_st), framework="pt") as before, safe_open(str(winner_st), framework="pt") as after:
    assert set(before.keys()) == set(after.keys()), "tensor inventory mismatch"
    for idx, name in enumerate(sorted(before.keys())):
        a, b = before.get_tensor(name), after.get_tensor(name)
        assert a.shape == b.shape and a.dtype == b.dtype, f"shape/dtype mismatch on {{name}}"
        if not torch.equal(a, b):
            if any(p in name for p in frozen_prefixes):
                violations.append(name)
            vk = f"t{{idx}}.values"
            patch_tensors[vk] = b.contiguous()
            mapping[name] = {{"values": vk}}
        del a, b

if violations:
    raise RuntimeError(f"Frozen tensor invariant violated: {{violations}}")
if not patch_tensors:
    raise RuntimeError("Zero-delta candidate rejected: no modified tensors")

weights_path = patch_dir / "weights.safetensors"
save_file(patch_tensors, str(weights_path))
del patch_tensors

# Verify bit-for-bit reconstruct() equality
reconstructed = load_file(str(parent_st))
patch_loaded = load_file(str(weights_path))
for orig_name, spec in mapping.items():
    reconstructed[orig_name] = patch_loaded[spec["values"]]
expected = load_file(str(winner_st))
for k in expected:
    assert torch.equal(reconstructed[k], expected[k]), f"bit-for-bit reconstruct mismatch on {{k}}"
del reconstructed, patch_loaded, expected

manifest = {{
    "schema_version": "hf.dense-diff.v1",
    "format": "dense-diff",
    "operation": "replace",
    "parent_hf_repo": {STUDY.get("parent_hf_repo", "")!r},
    "parent_hf_revision": {STUDY.get("parent_hf_revision", "")!r},
    "parent_version_id": {STUDY["parent_version_id"]!r},
    "parent_content_hash": {STUDY["parent_content_hash"]!r},
    "model_config_id": {STUDY["model_config_id"]!r},
    "tensors": mapping,
    "artifacts": [{{
        "name": weights_path.name,
        "sha256": file_hash(weights_path),
        "size_bytes": weights_path.stat().st_size,
    }}],
}}
(patch_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\\n")

summary = {{
    "schema_version": "hf.dense-diff.v1",
    "modified_tensors": len(mapping),
    "weights_sha256": manifest["artifacts"][0]["sha256"],
    "weights_bytes": weights_path.stat().st_size,
    "frozen_violations": 0,
}}
Path({str(OUT / "patch_meta.json")!r}).write_text(json.dumps(summary, indent=2) + "\\n")
print("PATCH_VERIFIED", json.dumps(summary), flush=True)
"""
    run([str(vpy), "-c", build_code], env=env)
else:
    build_code = f"""
import json, sys
from pathlib import Path
import torch
from safetensors import safe_open
from safetensors.torch import load_file, save_file

sys.path.insert(0, {str(dl_dir)!r})
from delta_cli.artifacts import file_hash, reconstruct, validate_manifest

parent_dir = Path({str(parent_dir)!r})
winner_dir = Path({str(winner_ckpt)!r})
patch_dir = Path({str(patch_dir)!r})
frozen_prefixes = {list(STUDY.get("frozen_prefixes", [".layers.23.", "embed_tokens", ".norm.weight", "visual"]))!r}

meta = json.loads((parent_dir / "delta-model.json").read_text())
parent_st = parent_dir / "model.safetensors"
winner_st = winner_dir / "model.safetensors"

patch_tensors, mapping, violations = {{}}, {{}}, []
with safe_open(str(parent_st), framework="pt") as before, safe_open(str(winner_st), framework="pt") as after:
    assert set(before.keys()) == set(after.keys()), "tensor inventory mismatch"
    for idx, name in enumerate(sorted(before.keys())):
        a, b = before.get_tensor(name), after.get_tensor(name)
        assert a.shape == b.shape and a.dtype == b.dtype, f"shape/dtype mismatch on {{name}}"
        if not torch.equal(a, b):
            if any(p in name for p in frozen_prefixes):
                violations.append(name)
            vk = f"t{{idx}}.values"
            patch_tensors[vk] = b.contiguous()
            mapping[name] = {{"values": vk}}
        del a, b

if violations:
    raise RuntimeError(f"Frozen tensor invariant violated: {{violations}}")
if not patch_tensors:
    raise RuntimeError("Zero-delta candidate rejected: no modified tensors")

weights_path = patch_dir / "weights.safetensors"
save_file(patch_tensors, str(weights_path))
del patch_tensors

manifest = {{
    "schema_version": "delta.submission.v1",
    "format": "dense-diff",
    "operation": "replace",
    "reconstruction_version": "delta-reconstruct-v1",
    "parent_version_id": str(meta["id"]),
    "parent_content_hash": meta["content_hash"],
    "model_config_id": meta["model_id"],
    "tensors": mapping,
    "artifacts": [{{
        "name": weights_path.name,
        "sha256": file_hash(weights_path),
        "size_bytes": weights_path.stat().st_size,
    }}],
}}
(patch_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\\n")
validate_manifest(manifest)

reconstructed = reconstruct(parent_st, weights_path, manifest)
expected = load_file(str(winner_st))
for k in expected:
    assert torch.equal(reconstructed[k], expected[k]), f"bit-for-bit reconstruct mismatch on {{k}}"
del reconstructed, expected

summary = {{
    "schema_version": "delta.submission.v1",
    "modified_tensors": len(mapping),
    "weights_sha256": manifest["artifacts"][0]["sha256"],
    "weights_bytes": weights_path.stat().st_size,
    "frozen_violations": 0,
}}
Path({str(OUT / "patch_meta.json")!r}).write_text(json.dumps(summary, indent=2) + "\\n")
print("PATCH_VERIFIED", json.dumps(summary), flush=True)
"""
    run([str(vpy), "-c", build_code], env=env)
    run([str(eval_delta), "validate", str(patch_dir)], env=env)
print("REMOTE_RLVR_COMPLETE", flush=True)
'''


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while buf := fh.read(4 << 20):
            h.update(buf)
    return h.hexdigest()


def run_nullspace_rlvr(args: argparse.Namespace) -> dict[str, Any]:
    study_dir = args.study.resolve()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Pre-GPU soundness gate (fails at 0 CU!)
    intake = check_study(study_dir)
    if not intake["usable"]:
        raise ColabError(f"Pre-GPU soundness gate failed (0 CU spent): {intake['findings']}")
    if intake["track"] != "weights":
        raise ColabError(f"train_nullspace_rlvr requires track='weights', got {intake['track']!r}")

    study = json.loads((study_dir / "study.json").read_text(encoding="utf-8"))
    study["study_sha256"] = intake["study_sha256"]

    if args.recipe_dir:
        recipe_dir = args.recipe_dir.resolve()
    elif (study_dir / "recipe").is_dir():
        recipe_dir = (study_dir / "recipe").resolve()
    else:
        recipe_dir = BUILTIN_RECIPES_DIR.resolve()
    if not recipe_dir.is_dir():
        raise ColabError(f"Missing recipe directory for Colab weights climb: {recipe_dir}")

    meta = {
        "study": study,
        "statement": args.statement,
        "improvement_bar": args.improvement_bar,
        "level": args.level,
        "rollout_max_tokens": args.max_tokens,
        "seeds": [int(s.strip()) for s in args.seeds.split(",") if s.strip()],
        "rounds": args.rounds,
        "shrinkage_alphas": [float(a.strip()) for a in args.shrinkage_alphas.split(",") if a.strip()],
        "recipe_entry": args.recipe_entry,
    }

    work_remote = "/content/uf_mc_weights"
    driver_local = out_dir / "_remote_rlvr_driver.py"
    driver_local.write_text(REMOTE_RLVR_DRIVER, encoding="utf-8")
    meta_local = out_dir / "_meta.json"
    meta_local.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    with ColabSession(
        gpu=args.gpu,
        prefix="uf-mc-rlvr",
        state_dir=out_dir,
        max_cu=args.max_cu,
    ) as session:
        session.exec_python(
            f"from pathlib import Path; Path({work_remote!r}).mkdir(parents=True, exist_ok=True)",
            echo=False,
        )
        session.upload(study_dir / "study.json", f"{work_remote}/study.json")
        session.upload(meta_local, f"{work_remote}/meta.json")
        session.upload_chunked(recipe_dir, f"{work_remote}/recipe_upload", chunk_mb=50)
        session.exec_python(
            f"import shutil; from pathlib import Path; "
            f"dst = Path({work_remote + '/recipe'!r}); "
            f"shutil.rmtree(dst, ignore_errors=True); "
            f"shutil.move({work_remote + '/recipe_upload/' + recipe_dir.name!r}, str(dst))",
            echo=False,
        )
        session.run_driver(driver_local, work_remote, poll_seconds=15.0)

        # Download verified dense-diff deliverable via SHA-256 chunked transfer
        deliverable_local = out_dir / "deliverable"
        session.download_chunked(f"{work_remote}/outputs/deliverable", deliverable_local)
        session.download(f"{work_remote}/outputs/recipe_result.json", out_dir / "recipe_result.json")
        session.download(f"{work_remote}/outputs/patch_meta.json", out_dir / "patch_meta.json")

    colab_telemetry = session.telemetry()

    # Re-verify downloaded deliverable manifest SHA-256 locally
    manifest = json.loads((deliverable_local / "manifest.json").read_text(encoding="utf-8"))
    for art in manifest["artifacts"]:
        p = deliverable_local / art["name"]
        if p.stat().st_size != art["size_bytes"] or _sha256_file(p) != art["sha256"]:
            raise ColabError(f"Downloaded deliverable integrity check failed for {art['name']}")

    recipe_res = json.loads((out_dir / "recipe_result.json").read_text(encoding="utf-8"))
    patch_meta = json.loads((out_dir / "patch_meta.json").read_text(encoding="utf-8"))

    dead_ends: list[dict[str, Any]] = list(recipe_res.get("dead_ends", []))
    if (study_dir / "dead_ends.json").is_file():
        raw_de = json.loads((study_dir / "dead_ends.json").read_text(encoding="utf-8"))
        prior = raw_de.get("dead_ends", raw_de) if isinstance(raw_de, dict) else raw_de
        seen_ids = {d.get("id") for d in dead_ends}
        for d in prior:
            if d.get("id") not in seen_ids:
                dead_ends.append(d)
    (out_dir / "dead_ends.json").write_text(json.dumps({"dead_ends": dead_ends}, indent=2) + "\n", encoding="utf-8")

    run_summary: dict[str, Any] = {
        "schema": "techtree-model-climb-run/1",
        "title": args.title or study.get("title") or f"Null-Space RLVR: {study['model_config_id']}",
        "statement": args.statement,
        "backend": "colab",
        "study": study,
        "recipe": {
            "kind": "surgical_nullspace_rlvr",
            "hyperparameters": {
                "rollout_max_tokens": args.max_tokens,
                "rounds": args.rounds,
                "seeds": meta["seeds"],
                "shrinkage_alphas": meta["shrinkage_alphas"],
            },
        },
        "artifact": {
            "name": recipe_res["winner_name"],
            "format": "dense-diff",
            "schema_version": patch_meta.get("schema_version", "delta.submission.v1"),
            "sha256": patch_meta["weights_sha256"],
            "size_bytes": patch_meta["weights_bytes"],
            "modified_tensors": patch_meta["modified_tensors"],
            "manifest_path": "deliverable/manifest.json",
        },
        "evaluation": recipe_res["evaluation"],
        "dead_ends": dead_ends,
        "colab": colab_telemetry,
    }

    proof = build_model_climb_proof(run_summary, key_path=args.key)
    (out_dir / "proof.model-climb.v1alpha1.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    report_digest = proof["manifest"]["payload"]["report"]
    catalog_entry = build_experiment_catalog_entry(run_summary, proof_digest=report_digest)
    (out_dir / "experiment.catalog-entry.json").write_text(json.dumps(catalog_entry, indent=2) + "\n", encoding="utf-8")

    run_summary["proof"] = {
        "path": "proof.model-climb.v1alpha1.json",
        "schema_version": proof["schema_version"],
        "report_digest": report_digest,
        "payload_digest": proof["manifest"]["payload_digest"],
        "signer_key_id": proof["manifest"]["payload"]["signer"]["key_id"],
        "catalog_entry_path": "experiment.catalog-entry.json",
    }

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(run_summary, indent=2) + "\n", encoding="utf-8")
    return run_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Surgical Null-Space vLLM-RLVR runner on ephemeral Colab GPU.")
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--recipe-dir", type=Path, default=None)
    parser.add_argument("--recipe-entry", default="run_nullspace_rlvr_recipe.py")
    parser.add_argument("--statement", required=True)
    parser.add_argument("--title", default=None)
    parser.add_argument("--gpu", choices=VALID_GPU_CHOICES, default="auto")
    parser.add_argument("--max-cu", type=float, default=60.0)
    parser.add_argument("--max-tokens", type=int, default=4096)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--seeds", default="101,202")
    parser.add_argument("--shrinkage-alphas", default="0.65,0.50")
    parser.add_argument("--improvement-bar", type=float, default=0.0)
    parser.add_argument("--level", type=float, default=0.05)
    parser.add_argument("--key", type=Path, default=Path("signer_ed25519.key.pem"))
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)

    run_nullspace_rlvr(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
