"""The improver: the model that revises a Skill, for the plain rewrite (`rewrite.py`)
and SkillOpt's optimiser (`improve.py`), at any OpenAI-compatible address.

The factory names it by its address, its model and, when it needs a key, the name of
the environment variable that holds the key (`--improver-key-env`); the key itself is
read from that variable here and sent only to the improver's address, as a bearer
token. Its sampling and token limit are the factory's: a setting not given is not
sent, and the improver's own default applies.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

TIMEOUT_SECONDS = 1200


class Unavailable(Exception):
    """The improver cannot be asked: its key is not set, it is not reachable, it refused, or it lacks the model."""


@dataclass(frozen=True)
class Improver:
    address: str
    model: str
    key: str | None
    max_tokens: int

    def headers(self) -> dict[str, str]:
        auth = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        return {"Content-Type": "application/json", **auth}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--improver-address", required=True)
    parser.add_argument("--improver-model", required=True)
    parser.add_argument("--improver-key-env")
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("--temperature", type=float)


def from_args(args: argparse.Namespace) -> Improver:
    """The improver the arguments name, its key read from the variable they name, and
    checked to serve its model (`GET <address>/models`)."""
    key = None
    if args.improver_key_env:
        key = os.environ.get(args.improver_key_env)
        if not key:
            raise Unavailable(f"The improver's key is not set: {args.improver_key_env} is empty or missing")
    improver = Improver(args.improver_address.rstrip("/"), args.improver_model, key, args.max_tokens)
    request = urllib.request.Request(f"{improver.address}/models", headers=improver.headers())
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            models = [entry["id"] for entry in json.load(response)["data"]]
    except urllib.error.HTTPError as error:
        raise Unavailable(f"The improver at {improver.address} refused the request: HTTP {error.code}") from None
    except (urllib.error.URLError, OSError):
        raise Unavailable(f"The improver is not reachable at {improver.address}") from None
    if improver.model not in models:
        raise Unavailable(f"The improver at {improver.address} has no model {improver.model}")
    return improver


def ask(improver: Improver, content: str, sampling: dict) -> dict:
    """One chat completion: `content` as the user's message, with `sampling`'s
    settings that are given."""
    body = {
        "model": improver.model,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": improver.max_tokens,
        **{name: value for name, value in sampling.items() if value is not None},
    }
    request = urllib.request.Request(
        f"{improver.address}/chat/completions", data=json.dumps(body).encode(), headers=improver.headers()
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise Unavailable(f"The improver at {improver.address} refused the request: HTTP {error.code}") from None
