"""The step's allowance: the most its improver's requests may cost, in cents
(`--allowance-cents`), which the factory gave the step when it queued it: what the
project's spend cap had free then, never more than the step's estimate.

Every request to the improver goes through `Allowance.send`, which keeps the running
totals the step's report gives (`report`) whatever its caller does with an error: what
each request used, at the improver's price (`--price-prompt`, `--price-completion`, in
cents a million tokens).

A request is refused before it is sent (`Refused`) when what the requests so far have
used, the most those still being answered can use, and this request's most would come
to more than the allowance. A request's most is its prompt's bytes (a token is at least
a byte) and room for its framing, at the prompt's price, and its reply's token limit at
the completion's price. One rule for every protocol: an improver priced at nothing is
never refused.

What a request used is what the improver reported. One it did not answer at all
(`improver.Unavailable`) used nothing. One whose reply broke off (`improver.Broken`)
used what the API had reported by then, and its most for what it had not reported. One
that failed any other way used its most. Each request in the report says which of its
tokens were counted at their most (`worst_case`).
"""

from __future__ import annotations

import argparse
import threading
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

import improver

# Room for a request's framing around its text, its roles and turns: its bytes count
# every token of the text itself.
FRAMING_TOKENS = 256


class Refused(BaseException):
    """The allowance cannot cover the next request, and it is not sent.

    A BaseException, as KeyboardInterrupt is: SkillOpt catches every Exception its
    optimiser raises and carries on, and a refusal ends its run."""


@dataclass(frozen=True)
class Price:
    """Cents a million prompt and completion tokens."""

    prompt: Decimal
    completion: Decimal

    def cents(self, tokens: dict[str, int]) -> Decimal:
        used = tokens["prompt_tokens"] * self.prompt + tokens["completion_tokens"] * self.completion
        return used / 1_000_000


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--allowance-cents", type=Decimal, required=True)
    parser.add_argument("--price-prompt", type=Decimal, required=True)
    parser.add_argument("--price-completion", type=Decimal, required=True)


def from_args(args: argparse.Namespace) -> Allowance:
    return Allowance(args.allowance_cents, Price(args.price_prompt, args.price_completion))


class Allowance:
    def __init__(self, cents: Decimal, price: Price) -> None:
        self.cents = cents
        self.price = price
        self.requests: list[dict] = []
        self.refused = 0
        # The most the requests still being answered can cost.
        self.held = Decimal(0)
        self.lock = threading.Lock()

    def spent(self) -> Decimal:
        return sum((self.price.cents(request["tokens"]) for request in self.requests), Decimal(0))

    def send(self, prompt: str, max_tokens: int, request: Callable[[], improver.Reply]) -> improver.Reply:
        """Makes `request`, whose prompt is `prompt` and whose reply may use up to
        `max_tokens`, when the allowance covers its most, and records what it used."""
        most = {"prompt_tokens": len(prompt.encode()) + FRAMING_TOKENS, "completion_tokens": max_tokens}
        worst = self.price.cents(most)
        with self.lock:
            left = self.cents - self.spent() - self.held
            if worst > left:
                self.refused += 1
                raise Refused(
                    f"the step's allowance is too small: its next request could cost up to {worst:.2f} cents, "
                    f"and {left:.2f} of its {plain(self.cents)} cents are left"
                )
            self.held += worst

        used, worst_case, error = most, list(most), None
        try:
            reply = request()
            used, worst_case = reply.tokens, []
            return reply
        except improver.Unavailable as unavailable:
            used, worst_case, error = {"prompt_tokens": 0, "completion_tokens": 0}, [], str(unavailable)
            raise
        except improver.Broken as broken:
            used = {**most, **broken.reported}
            worst_case = [name for name in most if name not in broken.reported]
            error = str(broken)
            raise
        except BaseException as failure:
            error = f"{type(failure).__name__}: {failure}"
            raise
        finally:
            with self.lock:
                self.held -= worst
                self.requests.append(
                    {"max_tokens": max_tokens, "tokens": used, "worst_case": worst_case}
                    | ({"error": error} if error else {})
                )

    def report(self) -> dict:
        """The improver's tokens, every request's together, what they cost against the
        allowance, how many were sent and refused, and each one sent."""
        tokens = {"prompt_tokens": 0, "completion_tokens": 0}
        for request in self.requests:
            for name, count in request["tokens"].items():
                tokens[name] = tokens.get(name, 0) + count
        return {
            "tokens": {"calls": len(self.requests), **tokens},
            "allowance": {
                "cents": plain(self.cents),
                "spent_cents": plain(self.spent()),
                "sent": len(self.requests),
                "refused": self.refused,
            },
            "requests": self.requests,
        }


def plain(cents: Decimal) -> str:
    """`cents` written out in full, without trailing zeros: 650, 6.48."""
    return format(cents.normalize(), "f")
