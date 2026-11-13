# The real SkillEvaluator check, the real eval case check and the real chains
# against local Ollama and the real environment checks run only when asked for,
# with the pinned wheels already in this machine's uv cache: `mix test --include
# skill_evaluator`, `mix test --include environment_check`,
# `mix test --include eval_build`, `mix test --include ollama`.
ExUnit.start(exclude: [:skill_evaluator, :eval_build, :environment_check, :ollama])
Ecto.Adapters.SQL.Sandbox.mode(UpliftFactory.Repo, :manual)
# Every run starts from the rows migrations put there, whatever an earlier run left.
UpliftFactory.RealCommits.empty!()
