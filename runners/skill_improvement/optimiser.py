"""SkillOpt's optimiser, asked through the factory's own improver code: every request it
makes is counted against the step's allowance (`allowance`), and an Anthropic improver
can be the optimiser.

SkillOpt offers no way to add an optimiser backend: `chat_optimizer` in
skillopt/model/__init__.py picks one of its own by name in a chain of ifs, and every
caller imports that function (`from skillopt.model import chat_optimizer`). With the
backend named `openai_compatible`, as the factory configures it, that function calls
`chat_optimizer` of skillopt/model/openai_compatible_backend.py, looked up as it is
called. `install` replaces that one function, at run time, with an `Optimiser`, and
changes nothing else: SkillOpt's target, which answers the tasks, is asked through its
own `chat_target`, untouched. Moving the SkillOpt pin means reading that function, its
signature and its callers again in the new commit.

With the factory's settings, SkillOpt asks its optimiser in five places, each for a
reply of at most 16,384 tokens:

- skillopt/gradient/reflect.py, `run_error_analyst_minibatch` and
  `run_success_analyst_minibatch`: an analysis of each group of failed cases, and of
  each group of solved ones;
- skillopt/gradient/aggregate.py, `_merge_batch` and `merge_patches`: a merge of each
  batch of proposals, and one of the failed and solved groups' merges;
- skillopt/optimizer/clip.py, `rank_and_select`: a choice among the merged edits when
  there are more than the edit budget.

Each is asked as the improver's protocol has it:

- `anthropic`: with `improver.ask_anthropic`, the plain rewrite's own request: streamed,
  at the improver's effort, with no sampling, tried once, its system prompt SkillOpt's.
  Its reply limit is `--max-tokens`, which the factory gives as the improver's room for
  thinking and the 16,384 tokens SkillOpt asks for, as thinking counts against it. A
  reply that is not whole, declined or cut off, ends the run (`Stopped`): the step
  fails, saying why.
- `openai_compatible`: by SkillOpt's own function, as without this, with the key handed
  to SkillOpt's optimiser client alone; its reply is at most what SkillOpt asks for and
  `--max-tokens`, whichever is less, as SkillOpt itself limits it.

A failed request, refused or broken off, is SkillOpt's to handle, as its own backend's
is: it carries on without that answer. Once a request is refused for the allowance, or
a reply is not whole, the run is over: any of SkillOpt's calls still queued is not sent
and raises the same again.
"""

from __future__ import annotations

import skillopt.model.openai_compatible_backend as backend

import improver
from allowance import Allowance, Refused


class Stopped(BaseException):
    """The improver's reply was not whole: it declined to answer, or was cut off.

    A BaseException, as `allowance.Refused` is: SkillOpt catches every Exception its
    optimiser raises and carries on, and this ends its run."""


class Optimiser:
    """SkillOpt's optimiser function, with the signature SkillOpt calls it with."""

    def __init__(self, chosen: improver.Improver, allowance: Allowance, settings: dict) -> None:
        self.chosen = chosen
        self.allowance = allowance
        self.settings = settings
        self.skillopts = backend.chat_optimizer
        self.ended: BaseException | None = None

    def __call__(
        self,
        system: str,
        user: str,
        max_completion_tokens: int = 16384,
        retries: int = 5,
        stage: str = "optimizer",
        reasoning_effort: str | None = None,
        timeout: float | None = None,
    ) -> tuple[str, dict[str, int]]:
        if self.ended:
            raise self.ended
        honesty = "Another agent will check over the work. Be honest."
        effective_system = system if honesty in (system or "") else f"{(system or '').strip()}\n{honesty}".strip()
        if self.chosen.protocol == "anthropic":
            limit = self.chosen.max_tokens

            def request() -> improver.Reply:
                return improver.ask_anthropic(self.chosen, user, self.settings, system=effective_system)
        else:
            limit = min(max_completion_tokens, self.chosen.max_tokens)

            def request() -> improver.Reply:
                text, usage = self.skillopts(
                    system=effective_system,
                    user=user,
                    max_completion_tokens=max_completion_tokens,
                    retries=retries,
                    stage=stage,
                    reasoning_effort=reasoning_effort,
                    timeout=timeout,
                )
                tokens = {name: usage[name] for name in ("prompt_tokens", "completion_tokens")}
                return improver.Reply(text, None, tokens, {})

        try:
            reply = self.allowance.send(effective_system + user, limit, request)
            if reply.stopped:
                raise Stopped(reply.stopped)
        except (Refused, Stopped) as end:
            self.ended = end
            raise
        return reply.text, reply.tokens


def install(chosen: improver.Improver, allowance: Allowance, settings: dict) -> Optimiser:
    """Makes `chosen` SkillOpt's optimiser for this run, each request within `allowance`,
    asked with its `settings`: the one place SkillOpt is changed."""
    if chosen.protocol == "openai_compatible":
        backend.configure_openai_compatible(optimizer_api_key=chosen.key or "")
    optimiser = Optimiser(chosen, allowance, settings)
    backend.chat_optimizer = optimiser
    return optimiser
