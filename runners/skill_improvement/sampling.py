"""How the model is asked to revise a Skill: the plain rewrite (`rewrite.py`) and
SkillOpt's optimiser (`improve.py`).

Both sample as nemotron-3-nano publishes it (temperature 1, top p 0.95), the
measurements' own, with its thinking on: at temperature 0 its thinking repeats one
sentence word for word until the token limit runs out. The reply may use 6,144 tokens
for the thinking and two for each byte of the original SKILL.md (a token is at least a
byte), room for a Skill twice the original's length.
"""

TEMPERATURE = 1.0
TOP_P = 0.95
SEED = 42
THINKING_TOKENS = 6144


def max_tokens(skill: str) -> int:
    """The thinking's allowance and a SKILL.md twice as long as `skill`."""
    return THINKING_TOKENS + 2 * len(skill.encode())
