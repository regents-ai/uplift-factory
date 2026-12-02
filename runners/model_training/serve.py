"""Serves pinned weights through Ollama on this machine, as a model of its own.

    python serve.py --weights HF_REPO --name NAME --ollama ADDRESS [--report FILE]

HF_REPO is weights `weights.MODELS` pins, read from this machine's Hugging Face cache;
nothing is downloaded. NAME is made in Ollama at ADDRESS, through Ollama's own API, from
the weights' configuration, tokenizer, chat template and tensors, unquantized, with
Ollama's own renderer and parser for the model and the sampling its makers publish.
The set-up step serves the weights training starts from this way; the training step
serves a trained model the same way, with its trained tensors in place of these
(`serve(..., tensors=FILE)`), so the two differ in their tensors alone.

One file is changed on the way. Ollama ends a reply only at the generation settings'
end tokens; NVIDIA's settings name `</s>` alone, while the chat template ends each turn
with the tokenizer's own end token, `<|im_end|>`. That token is added to them, as
Ollama's own build of the model has it; without it a reply runs on to the token limit.

Prints the model and its weights' digest as Ollama reports them. When the weights are
not on this machine or Ollama is not running, it says which on its last line and exits
with status 2.
"""

from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from weights import FILES, GENERATION, TENSOR_INDEX, TENSORS, NotHere, digest_of, model_settings, source, verified_source
# Making the model from 8 GB of tensors takes Ollama under a minute here.
CREATE_TIMEOUT = 1800


class NotRunning(Exception):
    """Ollama does not answer at its address."""


def generation(files: dict[str, Path]) -> bytes | None:
    """The weights' generation settings, with the tokenizer's end token among the end tokens."""
    if GENERATION not in files:
        return None
    settings = json.loads(files[GENERATION].read_text())
    tok_cfg = json.loads(files["tokenizer_config.json"].read_text())
    end = tok_cfg.get("eos_token")
    if isinstance(end, dict):
        end = end.get("content")
    if end and "tokenizer.json" in files:
        tokens = json.loads(files["tokenizer.json"].read_text()).get("added_tokens", [])
        end_id = next((token["id"] for token in tokens if token["content"] == end), None)
        if end_id is not None and "eos_token_id" in settings:
            ends = settings["eos_token_id"] if isinstance(settings["eos_token_id"], list) else [settings["eos_token_id"]]
            settings["eos_token_id"] = ends if end_id in ends else ends + [end_id]
    return (json.dumps(settings, indent=2) + "\n").encode()


def request(ollama: str, path: str, *, method: str = "GET", data=None, size: int | None = None, timeout: int = 60):
    sent = urllib.request.Request(f"{ollama}{path}", data=data, method=method)
    if size is not None:
        sent.add_header("Content-Length", str(size))
    try:
        return urllib.request.urlopen(sent, timeout=timeout)
    except urllib.error.HTTPError:
        raise
    except (urllib.error.URLError, OSError) as error:
        raise NotRunning(f"Ollama is not running at {ollama}") from error


def upload(ollama: str, digest: str, content: bytes | Path) -> None:
    """Gives Ollama one file by its digest, unless it has it already."""
    try:
        request(ollama, f"/api/blobs/{digest}", method="HEAD")
        return
    except urllib.error.HTTPError as missing:
        if missing.code != 404:
            raise
    if isinstance(content, Path):
        with content.open("rb") as file:
            request(ollama, f"/api/blobs/{digest}", method="POST", data=file, size=content.stat().st_size, timeout=CREATE_TIMEOUT)
    else:
        request(ollama, f"/api/blobs/{digest}", method="POST", data=content, size=len(content))


def weights_digest(ollama: str, name: str) -> str:
    """The `sha256:` digest Ollama reports for `name`'s weights, as the measurement reads it."""
    with request(ollama, "/api/tags") as response:
        models = json.load(response)["models"]
    return "sha256:" + next(entry["digest"] for entry in models if entry["name"] == name)


def serve(ollama: str, name: str, paths: dict[str, Path], proof: dict, tensors: Path | None = None) -> str:
    """Makes the Ollama model from the verified files and gives its manifest digest."""
    model = model_settings(proof["repository"])
    files: dict[str, str] = {}

    for file in FILES:
        if file in paths:
            files[file] = proof["files"][file]
            upload(ollama, files[file], paths[file].read_bytes())

    settings = generation(paths)
    published: dict = {}
    if settings is not None:
        files[GENERATION] = "sha256:" + hashlib.sha256(settings).hexdigest()
        upload(ollama, files[GENERATION], settings)
        published = json.loads(settings)

    if tensors is not None and tensors.is_dir():
        shard_paths = sorted(p for p in tensors.iterdir() if p.name.endswith(".safetensors"))
        if not shard_paths:
            raise RuntimeError(f"Merged output folder {tensors} contains no .safetensors files")
        for shard in shard_paths:
            files[shard.name] = digest_of(shard)
            upload(ollama, files[shard.name], shard)
        index_path = tensors / TENSOR_INDEX
        if index_path.exists():
            files[TENSOR_INDEX] = digest_of(index_path)
            upload(ollama, files[TENSOR_INDEX], index_path)
    elif tensors is not None:
        files[TENSORS] = digest_of(tensors)
        upload(ollama, files[TENSORS], tensors)
    else:
        for fname, fpath in sorted(paths.items()):
            if fname.endswith(".safetensors") or fname == TENSOR_INDEX:
                files[fname] = proof["files"][fname]
                upload(ollama, files[fname], fpath)

    body: dict = {
        "model": name,
        "files": files,
        "parameters": {
            "temperature": published.get("temperature", 1.0),
            "top_p": published.get("top_p", 0.95),
        },
        "stream": False,
    }
    if model.get("template"):
        body["template"] = model["template"]
    if model.get("renderer"):
        body["renderer"] = model["renderer"]
    if model.get("parser"):
        body["parser"] = model["parser"]
    data = json.dumps(body).encode()
    with request(ollama, "/api/create", method="POST", data=data, size=len(data), timeout=CREATE_TIMEOUT) as response:
        status = json.load(response)
    if status.get("status") != "success":
        raise RuntimeError(f"Ollama did not make {name}: {status}")
    return weights_digest(ollama, name)


def merge_and_verify_adapter(base, adapter_dir: Path | str, *, min_abs_diff: float = 1e-6):
    """Loads `adapter_dir` onto `base` with strict key checking, merges, and asserts a non-zero delta."""
    from peft import PeftModel
    from safetensors.torch import load_file, save_file

    adapter_path = Path(adapter_dir)
    adapter_cfg = json.loads((adapter_path / "adapter_config.json").read_text())
    target_mods = set(adapter_cfg.get("target_modules") or [])
    probes = {}
    for pname, param in base.named_parameters():
        parts = pname.split(".")
        if parts[-1] == "weight" and len(parts) >= 2 and (not target_mods or parts[-2] in target_mods):
            probes[pname] = param.detach().float().cpu().clone()
            if len(probes) >= 8:
                break

    # Normalize prime-rl v0.11.0 vLLM-style bare `model.layers.*` RL broadcast keys in a staging copy
    # so strict_adapter_check="error" accepts legitimate RL adapters while still rejecting real mismatches.
    sf_path = adapter_path / "adapter_model.safetensors"
    load_dir = adapter_path
    norm_tmp: tempfile.TemporaryDirectory | None = None
    if sf_path.exists():
        sd = load_file(str(sf_path))
        if sd and all(k.startswith("model.") for k in sd):
            norm_tmp = tempfile.TemporaryDirectory(prefix="techtree-peft-norm-")
            load_dir = Path(norm_tmp.name)
            (load_dir / "adapter_config.json").write_bytes((adapter_path / "adapter_config.json").read_bytes())
            save_file({f"base_model.model.{k}": v for k, v in sd.items()}, str(load_dir / "adapter_model.safetensors"))

    try:
        peft_kwargs: dict = {"local_files_only": True}
        if "strict_adapter_check" in inspect.signature(PeftModel.from_pretrained).parameters:
            peft_kwargs["strict_adapter_check"] = "error"
        merged = PeftModel.from_pretrained(base, str(load_dir), **peft_kwargs).merge_and_unload()
    finally:
        if norm_tmp is not None:
            norm_tmp.cleanup()

    if probes:
        merged_params = dict(merged.named_parameters())
        diffs = [
            (merged_params[k].detach().float().cpu() - before).abs().max().item()
            for k, before in probes.items()
            if k in merged_params
        ]
        max_diff = max(diffs) if diffs else 0.0
        if max_diff <= min_abs_diff:
            raise RuntimeError(
                f"LoRA merge produced zero weight delta (max_abs_diff={max_diff:.2e}); "
                "adapter keys may not match base model"
            )
    merged.generation_config.do_sample = True
    return merged


def merge_and_serve_adapter(
    adapter_dir: Path | str,
    repo: str,
    source_proof: dict,
    name: str,
    ollama: str,
    *,
    max_shard_size: str = "16GB",
) -> dict:
    """Verifies source weights, merges `adapter_dir` with non-zero delta enforcement, and serves via Ollama."""
    import torch
    from transformers import AutoModelForCausalLM

    paths, proof = verified_source(repo, source_proof)
    with tempfile.TemporaryDirectory(prefix="techtree-weights-") as local:
        for fname, path in paths.items():
            (Path(local) / fname).symlink_to(path)
        base = AutoModelForCausalLM.from_pretrained(
            local,
            local_files_only=True,
            trust_remote_code=False,
            use_safetensors=True,
            dtype=torch.bfloat16,
        )
        if any(digest_of(path) != proof["files"][fname] for fname, path in paths.items()):
            raise NotHere("The source files changed while loading weights")

    merged = merge_and_verify_adapter(base, adapter_dir)
    scratch = Path(tempfile.mkdtemp(prefix="techtree-merge-"))
    try:
        merged.save_pretrained(scratch, max_shard_size=max_shard_size, safe_serialization=True)
        paths, proof = verified_source(repo, proof)
        merged_tensors = scratch / TENSORS
        digest = serve(
            ollama,
            name,
            paths,
            proof,
            tensors=merged_tensors if merged_tensors.exists() else scratch,
        )
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return {"served": {"model": name, "weights": digest}, "weights": proof}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--weights", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--ollama", required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()

    try:
        paths, proof = source(args.weights)
        digest = serve(args.ollama, args.name, paths, proof)
    except (NotHere, NotRunning) as missing:
        print(missing, file=sys.stderr)
        return 2
    if args.report:
        args.report.write_text(json.dumps({"source": proof, "served": {"model": args.name, "weights": digest}}) + "\n")
    print(f"{args.name} {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
