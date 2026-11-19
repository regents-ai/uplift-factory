"""The weights this runner trains and serves, each pinned to one revision, and where they are.

Weights are read from this machine's Hugging Face cache alone, where the set-up step put
them (`hf download <repo> --revision <revision>`); nothing here downloads.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from huggingface_hub import snapshot_download
from huggingface_hub.errors import LocalEntryNotFoundError

MODELS = {
    "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16": {
        # NVIDIA's latest revision on 18 November 2026, of 20 March 2026.
        "revision": "dfaf35de3e30f1867dd8dbc38a7fc9fb52d3914f",
        "tensors_sha256": "55d4e2519456c4a9bddf596b0748d630e3b2ce6ff6f4c2b7ed3e07e2b00dad42",
        # Ollama's renderer and parser for this model's chats, as Ollama's own build of it
        # (`nemotron-3-nano:4b`) names them.
        "renderer": "nemotron-3-nano",
        "parser": "nemotron-3-nano",
        # The chat template's settings for a training row. With thinking off, the
        # template renders the prompt and its answer turn as one text that begins with
        # the prompt as the model is asked it, so only the answer is trained on; the
        # answer turn holds the answer alone, as the plan's rows do.
        "chat_template_kwargs": {"enable_thinking": False},
    }
}

FILES = ("config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "chat_template.jinja")
TENSORS = "model.safetensors"
GENERATION = "generation_config.json"


class NotHere(Exception):
    """The weights are not pinned here, or not on this machine."""


def pinned(repo: str) -> dict:
    if repo not in MODELS:
        raise NotHere(f"{repo} is not among the weights this runner trains: {', '.join(MODELS)}")
    return MODELS[repo]


def snapshot(repo: str) -> Path:
    """The folder of `repo`'s pinned revision in this machine's Hugging Face cache."""
    revision = pinned(repo)["revision"]
    try:
        return Path(snapshot_download(repo, revision=revision, local_files_only=True))
    except LocalEntryNotFoundError as missing:
        raise NotHere(
            f"{repo} at {revision} is not on this machine; fetch it once with: "
            f"uv run --frozen hf download {repo} --revision {revision}"
        ) from missing


def digest_of(path: Path) -> str:
    with path.open("rb") as file:
        return "sha256:" + hashlib.file_digest(file, "sha256").hexdigest()


def source(repo: str) -> tuple[dict[str, Path], dict]:
    """Resolve only the pinned snapshot's inputs. The cache's names alone do not verify bytes."""
    pin = pinned(repo)
    folder = snapshot(repo).resolve()
    cache_name = "models--" + repo.replace("/", "--")
    if (folder.name, folder.parent.name, folder.parents[1].name) != (pin["revision"], "snapshots", cache_name):
        raise NotHere("The model cache did not resolve to its pinned snapshot")
    blobs = folder.parents[1] / "blobs"
    shared_blobs = folder.parents[2] / "blobs"
    files = {}
    for name in (*FILES, GENERATION, TENSORS):
        try:
            path = (folder / name).resolve(strict=True)
        except (OSError, RuntimeError) as missing:
            raise NotHere(f"The pinned snapshot is missing {name}") from missing
        shared = (
            path.parent.parent == shared_blobs
            and path.parent.name == path.name[:2]
            and len(path.name) == 64
            and all(char in "0123456789abcdef" for char in path.name)
        )
        if not path.is_file() or not (path == folder / name or path.parent == blobs or shared):
            raise NotHere(f"The pinned snapshot has an unsafe path for {name}")
        files[name] = path

    digests = {name: digest_of(path) for name, path in files.items()}
    if digests[TENSORS] != "sha256:" + pin["tensors_sha256"]:
        raise NotHere("The pinned snapshot's tensor file failed its SHA-256 check")
    return files, {"repository": repo, "revision": pin["revision"], "files": digests}


def verified_source(repo: str, expected: dict | None) -> tuple[dict[str, Path], dict]:
    """Recheck the bytes recorded by the baseline before loading them for training."""
    if not isinstance(expected, dict) or repo != expected.get("repository"):
        raise NotHere("Training needs the source weights recorded by a verified baseline")
    files, proof = source(repo)
    if proof != expected:
        raise NotHere("The source files have changed since the baseline")
    return files, proof
