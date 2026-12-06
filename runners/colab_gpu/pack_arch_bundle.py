"""Capacity-Packing (U8-Safe Native W8A8 FP8 + DeltaNet BF16 Shielding + Frequency-Weighted
Hybrid INT6/INT5 Embedding) & All-Domain STE-W8A8 Scalar Calibration driver on ephemeral
Google Colab NVIDIA GPUs (`L4`, `G4`, `A100`, `H100`, `auto`).

Workflow:
  1. Offline pre-GPU intake & soundness gate (`runners/model_climb/preflight.py`) —
     checks byte cap, audit count/tolerance, speed cap, and zero-leakage splits at 0 CU.
  2. Allocates an ephemeral Colab GPU via `ColabSession(gpu=..., max_cu=...)` with
     write-ahead `spend.json`, live CU hard-brake, and guaranteed `colab stop`.
  3. Runs the 4-stage architecture-packing & STE-W8A8 calibration recipe inside the VM,
     enforces bundle byte cap, runs the official 1,000-position Phase B audit
     (`delta_cli.arch.harness` + exact UTF-8 roundtrip + `check_safetensors(finite=True)`
     + `delta validate`), and computes 10,000-resample within-domain paired bootstrap CIs.
  4. Downloads the verified `delta.submission.v2` bundle via `ColabSession.download_chunked()`,
     verifies every artifact SHA-256 locally, emits a signed `techtree.model-climb.proof.v1alpha1`
     proof + `techtree.experiments.v1` catalog entry + `dead_ends.json`, and writes `model_climb.json`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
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

REMOTE_ARCH_DRIVER = r'''
import json, os, shutil, subprocess
from pathlib import Path

WORK = Path("/content/uf_mc_arch")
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
eval_delta = Path("/content/vllm312/bin/delta")

if SOURCE_KIND == "huggingface":
    if not vpy.exists():
        run(["uv", "venv", "--python", "3.12", "/content/vllm312"], env=env)
        run(
            [
                "uv", "pip", "install", "--python", str(vpy),
                "torch",
                "transformers>=5.22.1",
                "datasets>=4.0.0",
                "safetensors>=0.7.0",
                "huggingface_hub",
                "accelerate",
            ],
            env=env,
        )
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
                "tokenizers==0.23.3",
                "safetensors==0.8.0",
                "flash-linear-attention==0.6.0",
                "datasets==4.8.5",
                "typer==0.16.0",
                "httpx==0.28.1",
                "filelock",
            ],
            env=env,
        )
        run(["uv", "pip", "install", "--python", str(vpy), "--no-deps", str(dl_dir)], env=env)
    env["PYTHONPATH"] = f"{dl_dir}:{env.get('PYTHONPATH', '')}"

recipe_dir = WORK / "recipe"
entry = recipe_dir / META.get("recipe_entry", "run_arch_pack_recipe.py")
if not entry.is_file():
    raise RuntimeError(f"Missing architecture packing recipe entrypoint: {entry}")

recipe_out = OUT / "recipe_result.json"
bundle_dir = OUT / "deliverable"
if bundle_dir.exists():
    shutil.rmtree(bundle_dir)
bundle_dir.mkdir(parents=True)

run(
    [
        str(vpy), "-u", str(entry),
        "--study", str(WORK / "study.json"),
        "--meta", str(WORK / "meta.json"),
        "--bundle-dir", str(bundle_dir),
        "--result-json", str(recipe_out),
    ],
    cwd=str(recipe_dir),
    env=env,
)

# Enforce bundle byte cap, finite safetensors, manifest integrity!
byte_cap = int(STUDY["bundle_byte_cap"])
tot_bytes = sum(p.stat().st_size for p in bundle_dir.iterdir() if p.is_file() and p.name != "manifest.json")
if tot_bytes > byte_cap:
    raise RuntimeError(f"Bundle exceeds byte cap: {tot_bytes:,} > {byte_cap:,}")

if SOURCE_KIND == "huggingface":
    verify_code = f"""
import hashlib, json
from pathlib import Path
import torch
from safetensors import safe_open

bdir = Path({str(bundle_dir)!r})
m = json.loads((bdir / "manifest.json").read_text())
assert m["schema_version"] in ("hf.quant-pack.v1", "delta.submission.v2"), m["schema_version"]
h = hashlib.sha256()
for art in sorted(m["artifacts"], key=lambda a: a["name"]):
    p = bdir / art["name"]
    assert p.is_file() and p.stat().st_size == art["size_bytes"]
    h.update(art["sha256"].encode("utf-8"))
    if p.suffix == ".safetensors":
        with safe_open(str(p), framework="pt") as sf:
            for k in sf.keys():
                t = sf.get_tensor(k)
                assert torch.isfinite(t.to(torch.float32)).all(), f"Non-finite tensor {{k}}"
summary = {{
    "schema_version": m["schema_version"],
    "bundle_sha256": h.hexdigest(),
    "bundle_bytes": sum(a["size_bytes"] for a in m["artifacts"]),
    "file_count": len(m["artifacts"]),
}}
Path({str(OUT / "bundle_meta.json")!r}).write_text(json.dumps(summary, indent=2) + "\\n")
print("ARCH_BUNDLE_VERIFIED", json.dumps(summary), flush=True)
"""
    run([str(vpy), "-c", verify_code], env=env)
else:
    run([str(eval_delta), "validate", str(bundle_dir)], env=env)
    verify_code = f"""
import json, sys
from pathlib import Path
sys.path.insert(0, {str(dl_dir)!r})
from delta_cli.artifacts import bundle_hash, validate_bundle_manifest
from delta_cli.arch.bundle import check_safetensors

bdir = Path({str(bundle_dir)!r})
m = json.loads((bdir / "manifest.json").read_text())
validate_bundle_manifest(m)
check_safetensors(bdir, m["artifacts"], finite=True)
summary = {{
    "schema_version": m.get("schema_version", "delta.submission.v2"),
    "bundle_sha256": bundle_hash(m["artifacts"]),
    "bundle_bytes": sum(a["size_bytes"] for a in m["artifacts"]),
    "file_count": len(m["artifacts"]),
}}
Path({str(OUT / "bundle_meta.json")!r}).write_text(json.dumps(summary, indent=2) + "\\n")
print("ARCH_BUNDLE_VERIFIED", json.dumps(summary), flush=True)
"""
    run([str(vpy), "-c", verify_code], env=env)
print("REMOTE_ARCH_PACK_COMPLETE", flush=True)
'''


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while buf := fh.read(4 << 20):
            h.update(buf)
    return h.hexdigest()


def run_arch_pack(args: argparse.Namespace) -> dict[str, Any]:
    study_dir = args.study.resolve()
    out_dir = args.out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    intake = check_study(study_dir)
    if not intake["usable"]:
        raise ColabError(f"Pre-GPU soundness gate failed (0 CU spent): {intake['findings']}")
    if intake["track"] != "architecture":
        raise ColabError(f"pack_arch_bundle requires track='architecture', got {intake['track']!r}")

    study = json.loads((study_dir / "study.json").read_text(encoding="utf-8"))
    study["study_sha256"] = intake["study_sha256"]

    if args.recipe_dir:
        recipe_dir = args.recipe_dir.resolve()
    elif (study_dir / "recipe").is_dir():
        recipe_dir = (study_dir / "recipe").resolve()
    else:
        recipe_dir = BUILTIN_RECIPES_DIR.resolve()
    if not recipe_dir.is_dir():
        raise ColabError(f"Missing recipe directory for Colab architecture climb: {recipe_dir}")

    meta = {
        "study": study,
        "statement": args.statement,
        "improvement_bar": args.improvement_bar,
        "level": args.level,
        "bf16_ba": args.bf16_ba,
        "embed_hybrid_bits": args.embed_hybrid_bits,
        "ste_steps": args.ste_steps,
        "audit_count": args.audit_count or int(study.get("audit_count", 1000)),
        "recipe_entry": args.recipe_entry,
    }

    work_remote = "/content/uf_mc_arch"
    driver_local = out_dir / "_remote_arch_driver.py"
    driver_local.write_text(REMOTE_ARCH_DRIVER, encoding="utf-8")
    meta_local = out_dir / "_meta.json"
    meta_local.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    with ColabSession(
        gpu=args.gpu,
        prefix="uf-mc-arch",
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

        deliverable_local = out_dir / "deliverable"
        session.download_chunked(f"{work_remote}/outputs/deliverable", deliverable_local)
        session.download(f"{work_remote}/outputs/recipe_result.json", out_dir / "recipe_result.json")
        session.download(f"{work_remote}/outputs/bundle_meta.json", out_dir / "bundle_meta.json")

    colab_telemetry = session.telemetry()

    manifest = json.loads((deliverable_local / "manifest.json").read_text(encoding="utf-8"))
    for art in manifest["artifacts"]:
        p = deliverable_local / art["name"]
        if p.stat().st_size != art["size_bytes"] or _sha256_file(p) != art["sha256"]:
            raise ColabError(f"Downloaded bundle integrity check failed for {art['name']}")

    recipe_res = json.loads((out_dir / "recipe_result.json").read_text(encoding="utf-8"))
    bundle_meta = json.loads((out_dir / "bundle_meta.json").read_text(encoding="utf-8"))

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
        "title": args.title or study.get("title") or f"Architecture Pack: {study['model_config_id']}",
        "statement": args.statement,
        "backend": "colab",
        "study": study,
        "recipe": {
            "kind": "capacity_pack_ste_w8a8",
            "hyperparameters": {
                "bf16_ba": args.bf16_ba,
                "embed_hybrid_bits": args.embed_hybrid_bits,
                "ste_steps": args.ste_steps,
                "audit_count": meta["audit_count"],
                "bundle_byte_cap": study["bundle_byte_cap"],
            },
        },
        "artifact": {
            "name": recipe_res["winner_name"],
            "format": "bundle",
            "schema_version": bundle_meta.get("schema_version", "delta.submission.v2"),
            "sha256": bundle_meta["bundle_sha256"],
            "size_bytes": bundle_meta["bundle_bytes"],
            "modified_tensors": int(recipe_res.get("calibrated_tensors", 115)),
            "manifest_path": "deliverable/manifest.json",
        },
        "evaluation": recipe_res["evaluation"],
        "dead_ends": dead_ends,
        "colab": colab_telemetry,
    }
    if recipe_res.get("efficiency_summary"):
        run_summary["efficiency_summary"] = recipe_res["efficiency_summary"]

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
    parser = argparse.ArgumentParser(description="Capacity-Packing & STE-W8A8 Architecture runner on Colab GPU.")
    parser.add_argument("--study", required=True, type=Path)
    parser.add_argument("--recipe-dir", type=Path, default=None)
    parser.add_argument("--recipe-entry", default="run_arch_pack_recipe.py")
    parser.add_argument("--statement", required=True)
    parser.add_argument("--title", default=None)
    parser.add_argument("--gpu", choices=VALID_GPU_CHOICES, default="auto")
    parser.add_argument("--max-cu", type=float, default=60.0)
    parser.add_argument("--bf16-ba", action="store_true", default=True)
    parser.add_argument("--embed-hybrid-bits", default="6/5")
    parser.add_argument("--ste-steps", type=int, default=180)
    parser.add_argument("--audit-count", type=int, default=None)
    parser.add_argument("--improvement-bar", type=float, default=0.0)
    parser.add_argument("--level", type=float, default=0.05)
    parser.add_argument("--key", type=Path, default=Path("signer_ed25519.key.pem"))
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args(argv)

    run_arch_pack(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
