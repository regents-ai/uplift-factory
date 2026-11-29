"""Merge the included LoRA adapter into the recorded base model for local evaluation."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["HF_DATASETS_OFFLINE"] = "1"

import serve
from weights import verified_source

RERUN = Path(__file__).resolve().parent.parent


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

    result = serve.merge_and_serve_adapter(
        RERUN.parent / "adapter",
        repo,
        proof,
        after["name"],
        address,
        max_shard_size="16GB",
    )
    if result["served"]["weights"] != after["weights"]:
        raise ValueError("The merged model does not match the recorded trained model")
    print(f"Ready: {before['name']} and {after['name']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
