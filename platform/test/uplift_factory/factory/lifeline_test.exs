defmodule UpliftFactory.Factory.LifelineTest do
  # Invariant: Oban's Lifeline, which goes by time alone over every queue, takes
  # a running job back for one whose machine stopped only once no factory tool
  # of it could still be at work: after every kind's time limit, every
  # improver's for each improving step, and the time a tool stopped there has
  # before it is killed. A long step is never run twice at once, and a dead one
  # is still taken back.
  use ExUnit.Case, async: true

  alias UpliftFactory.Factory.Step
  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Runner.Uv

  test "Oban starts Lifeline waiting out every factory tool" do
    settings = UpliftFactory.Application.oban(Application.fetch_env!(:uplift_factory, Oban))
    # As a machine that runs its queues starts it, not as the tests' Oban.
    conf = Oban.Config.new(Keyword.put(settings, :testing, :disabled))

    assert {Oban.Lifeline, lifeline} = List.keyfind(conf.plugins, Oban.Lifeline, 0)
    rescue_after = Keyword.fetch!(lifeline, :rescue_after)

    for kind <- Ash.Resource.Info.attribute(Step, :kind).constraints[:one_of] do
      assert Kind.module(kind).tool().time_limit + Uv.stop_within() < rescue_after
    end

    for {_name, improver} <- Application.fetch_env!(:uplift_factory, :factory_improvers),
        {_step, time_limit} <- improver.time_limits do
      assert time_limit + Uv.stop_within() < rescue_after
    end
  end
end
