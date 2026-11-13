# The real SkillEvaluator check and the real baseline against local Ollama run
# only when asked for, with the pinned wheels already in this machine's uv cache:
# `mix test --include skill_evaluator`, `mix test --include ollama`.
ExUnit.start(exclude: [:skill_evaluator, :ollama])
Ecto.Adapters.SQL.Sandbox.mode(UpliftFactory.Repo, :manual)
# Every run starts from the rows migrations put there, whatever an earlier run left.
UpliftFactory.RealCommits.empty!()
