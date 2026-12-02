"""The weights this runner trains and serves, each pinned to one revision, and where they are.

Weights are read from this machine's Hugging Face cache alone, where the set-up step put
them (`hf download <repo> --revision <revision>`); nothing here downloads.
"""

from __future__ import annotations

import hashlib
import json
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
REQUIRED_FILES = ("config.json", "tokenizer_config.json")
TENSORS = "model.safetensors"
TENSOR_INDEX = "model.safetensors.index.json"
GENERATION = "generation_config.json"


class NotHere(Exception):
    """The weights are not pinned here, or not on this machine."""


def pinned(repo: str) -> dict:
    if repo not in MODELS:
        raise NotHere(f"{repo} is not among the weights this runner trains: {', '.join(MODELS)}")
    return MODELS[repo]


def model_settings(repo: str) -> dict:
    """Return pinned model metadata, or sensible chat/renderer defaults for other cached HF models."""
    if repo in MODELS:
        return MODELS[repo]
    lower = repo.lower()
    if "nemotron-3-nano" in lower:
        return {
            "renderer": "nemotron-3-nano",
            "parser": "nemotron-3-nano",
            "chat_template_kwargs": {"enable_thinking": False},
        }
    if "qwen3" in lower:
        return {
            "renderer": None,
            "parser": None,
            "template": (
                "{{range .Messages}}<|im_start|>{{.Role}}\n{{.Content}}<|im_end|>\n{{end}}"
                "<|im_start|>assistant\n<think>\n\n</think>\n\n"
            ),
            "chat_template_kwargs": {"enable_thinking": False},
        }
    return {
        "renderer": None,
        "parser": None,
        "chat_template_kwargs": {},
    }


def managed_revision(repo: str) -> str | None:
    tiers = json.loads(Path(__file__).with_name("managed_tiers.json").read_bytes())
    return next((cfg["revision"] for cfg in tiers.values() if cfg["candidate_weights"] == repo), None)


def snapshot(repo: str, revision: str | None = None) -> Path:
    """The folder of `repo`'s revision in this machine's Hugging Face cache."""
    resolved_rev = revision or (MODELS[repo]["revision"] if repo in MODELS else None)
    try:
        return Path(snapshot_download(repo, revision=resolved_rev, local_files_only=True))
    except LocalEntryNotFoundError as missing:
        rev_flag = f" --revision {resolved_rev}" if resolved_rev else ""
        raise NotHere(
            f"{repo}{f' at {resolved_rev}' if resolved_rev else ''} is not on this machine; "
            f"fetch it once with: uv run --frozen hf download {repo}{rev_flag}"
        ) from missing


def digest_of(path: Path) -> str:
    with path.open("rb") as file:
        return "sha256:" + hashlib.file_digest(file, "sha256").hexdigest()


def _checked_file(folder: Path, blobs: Path, shared_blobs: Path, name: str) -> Path:
    try:
        path = (folder / name).resolve(strict=True)
    except (OSError, RuntimeError) as missing:
        raise NotHere(f"The snapshot is missing {name}") from missing
    shared = (
        path.parent.parent == shared_blobs
        and path.parent.name == path.name[:2]
        and len(path.name) == 64
        and all(char in "0123456789abcdef" for char in path.name)
    )
    if not path.is_file() or not (path == folder / name or path.parent == blobs or shared):
        raise NotHere(f"The snapshot has an unsafe path for {name}")
    return path


def source(repo: str, revision: str | None = None) -> tuple[dict[str, Path], dict]:
    """Resolve snapshot inputs from the local HF cache with full path-safety and SHA-256 verification."""
    pin = MODELS.get(repo)
    target_rev = pin["revision"] if pin is not None else (revision or managed_revision(repo))
    folder = snapshot(repo, revision=target_rev).resolve()
    cache_name = "models--" + repo.replace("/", "--")
    if (folder.parent.name, folder.parents[1].name) != ("snapshots", cache_name) or (
        target_rev is not None and folder.name != target_rev
    ):
        raise NotHere("The model cache did not resolve to its pinned snapshot")
    resolved_revision = folder.name
    blobs = folder.parents[1] / "blobs"
    shared_blobs = folder.parents[2] / "blobs"
    files: dict[str, Path] = {}

    if pin is not None:
        for name in (*FILES, GENERATION, TENSORS):
            files[name] = _checked_file(folder, blobs, shared_blobs, name)
        digests = {name: digest_of(path) for name, path in files.items()}
        if digests[TENSORS] != "sha256:" + pin["tensors_sha256"]:
            raise NotHere("The pinned snapshot's tensor file failed its SHA-256 check")
        return files, {"repository": repo, "revision": resolved_revision, "files": digests}

    # Unpinned HF model in local cache: verify all present config/tokenizer/safetensors files.
    for name in REQUIRED_FILES:
        files[name] = _checked_file(folder, blobs, shared_blobs, name)
    for name in (*FILES, GENERATION, TENSOR_INDEX):
        if name not in files and (folder / name).exists():
            files[name] = _checked_file(folder, blobs, shared_blobs, name)
    shards = sorted(p.name for p in folder.iterdir() if p.name.endswith(".safetensors"))
    if not shards:
        raise NotHere(f"The snapshot for {repo} contains no .safetensors weight files")
    for shard in shards:
        files[shard] = _checked_file(folder, blobs, shared_blobs, shard)

    digests = {name: digest_of(path) for name, path in files.items()}
    return files, {"repository": repo, "revision": resolved_revision, "files": digests}


def verified_source(repo: str, expected: dict | None) -> tuple[dict[str, Path], dict]:
    """Recheck the bytes recorded by the baseline before loading them for training."""
    if not isinstance(expected, dict) or repo != expected.get("repository"):
        raise NotHere("Training needs the source weights recorded by a verified baseline")
    files, proof = source(repo, revision=expected.get("revision"))
    if proof != expected:
        raise NotHere("The source files have changed since the baseline")
    return files, proof
