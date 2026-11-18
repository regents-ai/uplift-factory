"""The weights this runner trains and serves, each pinned to one revision, and where they are.

Weights are read from this machine's Hugging Face cache alone, where the set-up step put
them (`hf download <repo> --revision <revision>`); nothing here downloads.
"""

from __future__ import annotations

from pathlib import Path

from huggingface_hub import snapshot_download
from huggingface_hub.errors import LocalEntryNotFoundError

MODELS = {
    "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16": {
        # NVIDIA's latest revision on 18 November 2026, of 20 March 2026.
        "revision": "dfaf35de3e30f1867dd8dbc38a7fc9fb52d3914f",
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
