defmodule UpliftFactory.Factory.SkillOptPinTest do
  # Invariant: the pinned SkillOpt still asks its optimiser where the factory
  # replaces it (`runners/skill_improvement/optimiser.py`), so every request it
  # makes goes through the factory's own code and the step's allowance.
  # - Its reflection, merges and choice of edits each call the one function
  #   `skillopt.model.chat_optimizer`, which, with the OpenAI-compatible
  #   backend, calls `chat_optimizer` of its openai_compatible_backend module,
  #   looked up as it is called.
  # - That function takes what the factory's optimiser takes: the same
  #   parameters, in the same order, with the same defaults.
  # - Installed, the factory's optimiser is what those callers reach: with no
  #   allowance at a price, their first request is refused.
  # Runs in the improvement step's own pinned environment, as its tool does.
  use ExUnit.Case, async: true

  alias UpliftFactory.Factory.Improvement
  alias UpliftFactory.Runner.Uv

  @check """
  import inspect
  import sys
  from decimal import Decimal
  from pathlib import Path

  sys.path.insert(0, sys.argv[1])

  import skillopt.model
  import skillopt.model.openai_compatible_backend as backend
  from skillopt.gradient import aggregate, reflect
  from skillopt.optimizer import clip

  import allowance
  import improver
  import optimiser


  def parameters(function):
      return [(p.name, p.kind, p.default) for p in inspect.signature(function).parameters.values()]


  for caller in (reflect, aggregate, clip):
      assert caller.chat_optimizer is skillopt.model.chat_optimizer, (
          f"{caller.__name__} no longer asks skillopt.model.chat_optimizer"
      )

  replaced = parameters(backend.chat_optimizer)
  ours = parameters(optimiser.Optimiser.__call__)[1:]
  assert replaced == ours, f"SkillOpt's chat_optimizer takes {replaced}; optimiser.Optimiser takes {ours}"
  assert parameters(skillopt.model.chat_optimizer) == replaced, (
      f"SkillOpt's dispatcher takes {parameters(skillopt.model.chat_optimizer)}, its backend {replaced}"
  )

  skillopt.model.set_optimizer_backend("openai_compatible")
  chosen = improver.Improver("anthropic", "http://127.0.0.1:9", "a-model", "made-up-key", 100)
  nothing = allowance.Allowance(Decimal(0), allowance.Price(Decimal(1), Decimal(1)), Path("spend.json").resolve())
  optimiser.install(chosen, nothing, {"effort": "high"})
  try:
      reflect.chat_optimizer(system="a system prompt", user="a user prompt")
  except allowance.Refused:
      pass
  else:
      raise AssertionError("SkillOpt's optimiser call did not reach the factory's optimiser")
  assert nothing.refused == 1 and nothing.requests == []
  """

  @tag tmp_dir: true
  test "the pinned SkillOpt asks its optimiser through the one function the factory replaces", %{tmp_dir: tmp_dir} do
    tool = Improvement.tool()
    check = Path.join(tmp_dir, "check.py")
    File.write!(check, @check)

    result = Uv.run(tool, [check, Uv.environment(tool)], tmp_dir, [])
    assert result.exit_status == 0, result.output
  end
end
