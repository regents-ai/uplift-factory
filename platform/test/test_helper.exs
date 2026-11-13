# The real SkillEvaluator check runs only when asked for, with the pinned wheels
# already in this machine's uv cache: `mix test --include skill_evaluator`.
ExUnit.start(exclude: [:skill_evaluator])
Ecto.Adapters.SQL.Sandbox.mode(UpliftFactory.Repo, :manual)
# Every run starts from the rows migrations put there, whatever an earlier run left.
UpliftFactory.RealCommits.empty!()
