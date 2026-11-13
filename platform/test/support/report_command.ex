defmodule UpliftFactory.ReportCommand do
  @moduledoc """
  Runs `mix uplift_factory.report` for a job inside a test, and gives the paths
  it printed by their labels. The command quiets the logger; the test's own
  level and shell come back when the test ends.
  """

  import ExUnit.Assertions, only: [assert_received: 1]
  import ExUnit.Callbacks, only: [on_exit: 1]

  @doc "The paths the command printed for the job `job_id`, under `labels`."
  @spec paths(String.t(), [String.t()]) :: %{String.t() => Path.t()}
  def paths(job_id, labels) do
    level = Logger.level()
    on_exit(fn -> Logger.configure(level: level) end)
    Mix.shell(Mix.Shell.Process)
    on_exit(fn -> Mix.shell(Mix.Shell.IO) end)

    Mix.Tasks.UpliftFactory.Report.run([job_id])
    assert_received {:mix_shell, :info, [output]}

    for line <- String.split(output, "\n"),
        [label, path] <- [String.split(line, ~r/\s+/, parts: 2)],
        label in labels,
        into: %{},
        do: {label, path}
  end
end
