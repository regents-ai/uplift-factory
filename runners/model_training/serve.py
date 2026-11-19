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
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from weights import FILES, GENERATION, TENSORS, NotHere, digest_of, pinned, source
# Making the model from 8 GB of tensors takes Ollama under a minute here.
CREATE_TIMEOUT = 1800


class NotRunning(Exception):
    """Ollama does not answer at its address."""


def generation(files: dict[str, Path]) -> bytes:
    """The weights' generation settings, with the tokenizer's end token among the end tokens."""
    settings = json.loads(files[GENERATION].read_text())
    end = json.loads(files["tokenizer_config.json"].read_text())["eos_token"]
    tokens = json.loads(files["tokenizer.json"].read_text())["added_tokens"]
    end_id = next(token["id"] for token in tokens if token["content"] == end)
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
    model = pinned(proof["repository"])
    files: dict[str, str] = {}

    for file in FILES:
        files[file] = proof["files"][file]
        upload(ollama, files[file], paths[file].read_bytes())

    settings = generation(paths)
    files[GENERATION] = "sha256:" + hashlib.sha256(settings).hexdigest()
    upload(ollama, files[GENERATION], settings)

    tensor_file = tensors or paths[TENSORS]
    files[TENSORS] = digest_of(tensors) if tensors else proof["files"][TENSORS]
    upload(ollama, files[TENSORS], tensor_file)

    published = json.loads(settings)
    body = {
        "model": name,
        "files": files,
        "renderer": model["renderer"],
        "parser": model["parser"],
        "parameters": {"temperature": published["temperature"], "top_p": published["top_p"]},
        "stream": False,
    }
    data = json.dumps(body).encode()
    with request(ollama, "/api/create", method="POST", data=data, size=len(data), timeout=CREATE_TIMEOUT) as response:
        status = json.load(response)
    if status.get("status") != "success":
        raise RuntimeError(f"Ollama did not make {name}: {status}")
    return weights_digest(ollama, name)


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
