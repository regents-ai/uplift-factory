# The real SkillEvaluator check, the real eval case check and the real chains
# against local Ollama, the real environment checks and the environment chain on
# Docker run only when asked for, with the pinned wheels already in this
# machine's uv cache: `mix test --include skill_evaluator`, `mix test --include
# environment_check`, `mix test --include eval_build`, `mix test --include
# training_plan`, `mix test --include ollama`, `mix test --include docker`; the
# Models chain through training on this Mac, `mix test --include model_training`.
ExUnit.start(
  exclude: [
    :skill_evaluator,
    :eval_build,
    :training_plan,
    :environment_check,
    :ollama,
    :docker,
    :model_training
  ]
)
Ecto.Adapters.SQL.Sandbox.mode(UpliftFactory.Repo, :manual)
# Every run starts from the rows migrations put there, whatever an earlier run left.
UpliftFactory.RealCommits.empty!()
