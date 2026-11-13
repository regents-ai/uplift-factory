ExUnit.start()
Ecto.Adapters.SQL.Sandbox.mode(UpliftFactory.Repo, :manual)
# Every run starts from the rows migrations put there, whatever an earlier run left.
UpliftFactory.RealCommits.empty!()
