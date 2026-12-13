"""The improver: the model that revises a Skill, for the plain rewrite (`rewrite.py`)
and SkillOpt's optimiser (`improve.py`, through `optimiser.py`).

The factory names it by its protocol (`--improver-protocol`), its address, its model
and, when it needs a key, the name of the environment variable that holds the key
(`--improver-key-env`); the key itself is read from that variable here and sent only
to the improver's address. Each protocol is asked its own way:

- `openai_compatible`: chat completions at an OpenAI-compatible address, the key as a
  bearer token, with the sampling given; a setting not given is not sent, and the
  improver's own default applies.
- `anthropic`: Anthropic's Messages API, through Anthropic's own SDK, streamed, with
  the effort given and no sampling, which the API does not take (`ask_anthropic`, the
  one request the plain rewrite and SkillOpt's optimiser both make). Its thinking
  counts against the reply's token limit and is billed as completion. The SDK tries
  nothing again: a request the factory pays for is made once.

A request the improver did not answer at all raises `Unavailable`. A streamed reply
that broke off once the API had begun it raises `Broken`, with the tokens the API had
reported by then. The step's allowance (`allowance`) counts what each one used.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass

import anthropic
from anthropic.lib.streaming import MessageStream

TIMEOUT_SECONDS = 1200
PROTOCOLS = ("openai_compatible", "anthropic")
EFFORTS = ("low", "medium", "high", "xhigh", "max")


class Unavailable(Exception):
    """The improver cannot be asked: its key is not set, it is not reachable, it refused, or it lacks the model."""


class Broken(Exception):
    """The improver's streamed reply broke off after the API had begun it. `reported`
    holds the tokens the API had reported by then: none, the prompt's alone once the
    message had started, or both once the API had said how much it wrote."""

    def __init__(self, reason: str, reported: dict[str, int]) -> None:
        super().__init__(reason)
        self.reported = reported


@dataclass(frozen=True)
class Improver:
    protocol: str
    address: str
    model: str
    key: str | None
    max_tokens: int

    def headers(self) -> dict[str, str]:
        auth = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        return {"Content-Type": "application/json", **auth}


@dataclass(frozen=True)
class Reply:
    """One reply: its text, why it is not a whole answer (`stopped`, None when it is),
    the tokens it used as the improver reported them, and the reply as it came."""

    text: str
    stopped: str | None
    tokens: dict[str, int]
    message: dict


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--improver-protocol", choices=PROTOCOLS, required=True)
    parser.add_argument("--improver-address", required=True)
    parser.add_argument("--improver-model", required=True)
    parser.add_argument("--improver-key-env")
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("--temperature", type=float)
    parser.add_argument("--effort", choices=EFFORTS)


def from_args(args: argparse.Namespace) -> Improver:
    """The improver the arguments name, its key read from the variable they name. An
    OpenAI-compatible one is checked to serve its model (`GET <address>/models`)."""
    key = None
    if args.improver_key_env:
        key = os.environ.get(args.improver_key_env)
        if not key:
            raise Unavailable(f"The improver's key is not set: {args.improver_key_env} is empty or missing")
    improver = Improver(
        args.improver_protocol, args.improver_address.rstrip("/"), args.improver_model, key, args.max_tokens
    )
    if improver.protocol == "openai_compatible":
        served(improver)
    return improver


def served(improver: Improver) -> None:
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


def ask(improver: Improver, content: str, settings: dict) -> Reply:
    """One request: `content` as the user's message, with `settings`' that are given."""
    given = {name: value for name, value in settings.items() if value is not None}
    if improver.protocol == "anthropic":
        return ask_anthropic(improver, content, given)
    return ask_openai_compatible(improver, content, given)


def ask_openai_compatible(improver: Improver, content: str, sampling: dict) -> Reply:
    body = {
        "model": improver.model,
        "messages": [{"role": "user", "content": content}],
        "max_tokens": improver.max_tokens,
        **sampling,
    }
    request = urllib.request.Request(
        f"{improver.address}/chat/completions", data=json.dumps(body).encode(), headers=improver.headers()
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            reply = json.load(response)
    except urllib.error.HTTPError as error:
        raise Unavailable(f"The improver at {improver.address} refused the request: HTTP {error.code}") from None
    choice = reply["choices"][0]
    stopped = cut_off(improver) if choice["finish_reason"] == "length" else None
    tokens = {name: reply["usage"][name] for name in ("prompt_tokens", "completion_tokens")}
    return Reply(choice["message"]["content"] or "", stopped, tokens, choice["message"])


def ask_anthropic(improver: Improver, content: str, settings: dict, system: str | None = None) -> Reply:
    """One streamed request to Anthropic's Messages API: `content` as the user's message,
    after `system` when one is given, at the effort in `settings`, with the improver's
    reply limit and no sampling. Refused before the reply began, or not reachable, it
    raises `Unavailable`; broken off after, `Broken`."""
    ws_id = os.environ.get("ANTHROPIC_WORKSPACE_ID", "").strip()
    extra_headers = {"anthropic-workspace-id": ws_id} if ws_id else None
    client = anthropic.Anthropic(
        api_key=improver.key,
        base_url=improver.address,
        max_retries=0,
        timeout=TIMEOUT_SECONDS,
        default_headers=extra_headers,
    )
    request = {
        "model": improver.model,
        "max_tokens": improver.max_tokens,
        "output_config": {"effort": settings["effort"]},
        "messages": [{"role": "user", "content": content}],
    }
    try:
        with client.messages.stream(**request, **({"system": system} if system else {})) as stream:
            message = streamed(stream)
    except anthropic.APIStatusError as error:
        raise Unavailable(
            f"The improver at {improver.address} refused the request: HTTP {error.status_code}"
        ) from None
    except anthropic.APIConnectionError:
        raise Unavailable(f"The improver is not reachable at {improver.address}") from None

    match message.stop_reason:
        case "end_turn":
            stopped = None
        case "max_tokens":
            stopped = cut_off(improver)
        case "refusal":
            stopped = "the improver declined to answer (refusal)"
        case other:
            stopped = f"the improver stopped before its answer was whole ({other})"
    text = "".join(block.text for block in message.content if block.type == "text")
    return Reply(text, stopped, anthropic_tokens(message.usage), message.model_dump(mode="json"))


def streamed(stream: MessageStream) -> anthropic.types.Message:
    """The message `stream` carries, read whole. Once the stream is open the request was
    answered, so any failure while reading it, or a stream that ends before its message
    does, raises `Broken` with what the API had reported: the prompt's tokens once the
    message started, and all of them once it said how much it wrote."""
    reported: dict[str, int] = {}
    try:
        for event in stream:
            if event.type == "message_start":
                reported = {"prompt_tokens": event.message.usage.input_tokens}
            elif event.type == "message_delta":
                reported = anthropic_tokens(stream.current_message_snapshot.usage)
        message = stream.get_final_message()
    except Exception as error:  # noqa: BLE001 - whatever broke the stream, what it used is counted
        raise Broken(f"the improver's reply broke off: {type(error).__name__}: {error}", reported) from error
    if message.stop_reason is None:
        raise Broken("the improver's reply ended before its message did", reported)
    return message


def anthropic_tokens(usage: anthropic.types.Usage) -> dict[str, int]:
    """The tokens Anthropic reported: its input as the prompt and its output, thinking
    included, as the completion, then the thinking alone and the prompt cache's, each
    when reported. The factory asks for no caching, so those are none."""
    details = usage.output_tokens_details
    reported = {
        "thinking_tokens": details.thinking_tokens if details else None,
        "cache_creation_input_tokens": usage.cache_creation_input_tokens,
        "cache_read_input_tokens": usage.cache_read_input_tokens,
    }
    return {
        "prompt_tokens": usage.input_tokens,
        "completion_tokens": usage.output_tokens,
        **{name: value for name, value in reported.items() if value is not None},
    }


def cut_off(improver: Improver) -> str:
    return f"the improver's reply was cut off at {improver.max_tokens} tokens"
