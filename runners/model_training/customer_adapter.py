"""Merge the included LoRA adapter into the recorded base model for local evaluation."""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_DATASETS_OFFLINE"] = "1"

import serve
from weights import NotHere, digest_of, verified_source

RERUN = Path(__file__).resolve().parent.parent


def load(paths: dict[str, Path], proof: dict):
    import torch
    from transformers import AutoModelForCausalLM

    # Stage only verified files, exactly as the job did before training.
    with tempfile.TemporaryDirectory(prefix="techtree-weights-") as directory:
        for name, path in paths.items():
            (Path(directory) / name).symlink_to(path)
        model = AutoModelForCausalLM.from_pretrained(
            directory, local_files_only=True, use_safetensors=True,
            trust_remote_code=False, dtype=torch.bfloat16,
        )
        if any(digest_of(path) != proof["files"][name] for name, path in paths.items()):
            raise NotHere("The source files changed while loading weights")
    model.name_or_path = proof["repository"]
    model.config.name_or_path = proof["repository"]
    return model.to("mps") if torch.backends.mps.is_available() else model


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434, help="local Ollama port")
    args = parser.parse_args()

    config = json.loads((RERUN / "test.json").read_bytes())
    source = config["source_weights"]
    if not config["source_verified"]:
        print("This older job recorded a source name and revision but no file hashes. "
              "Run a new verified job to recreate both model aliases from its package.", file=sys.stderr)
        return 2
    repo = source["repository"]
    address = f"http://127.0.0.1:{args.port}"
    before, after = config["models"]
    paths, proof = verified_source(repo, source)
    with serve.request(address, "/api/tags") as response:
        existing = {model["name"]: f"sha256:{model['digest']}" for model in json.load(response)["models"]}
    for model in (before, after):
        if model["name"] in existing and existing[model["name"]] != model["weights"]:
            raise ValueError(f"{model['name']} is already in use with different weights")
    if before["name"] not in existing:
        if serve.serve(address, before["name"], paths, proof) != before["weights"]:
            raise ValueError("The recreated base does not match the model evaluated before training")
    if after["name"] in existing:
        print(f"Ready: {before['name']} and {after['name']}")
        return 0

    from peft import PeftModel

    base = load(paths, proof)
    merged = PeftModel.from_pretrained(
        base, RERUN.parent / "adapter", local_files_only=True
    ).merge_and_unload()
    merged.generation_config.do_sample = True
    with tempfile.TemporaryDirectory(prefix="techtree-merge-") as scratch:
        output = Path(scratch)
        merged.save_pretrained(output, max_shard_size="16GB", safe_serialization=True)
        paths, proof = verified_source(repo, proof)
        digest = serve.serve(address, after["name"], paths, proof, tensors=output / serve.TENSORS)
    if digest != after["weights"]:
        raise ValueError("The merged model does not match the recorded trained model")
    print(f"Ready: {before['name']} and {after['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
