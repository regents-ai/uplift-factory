defmodule UpliftFactory.Factory.AnthropicImproverTest do
  # Invariant: an Anthropic improver, `opus-5-5-xhigh`, is asked through
  # Anthropic's own SDK with its effort and no sampling, and costs the tokens
  # it reports; nothing paid is ever called here: Anthropic's Messages API is a
  # stand-in on this machine (`UpliftFactory.AnthropicStub`) that answers only
  # its made-up key, at the address the factory's entry gives the SDK.
  # - The agreement is refused, and nothing runs, when its key is not set, when
  #   the factory has no price for its model, or when an entry sets a setting
  #   its protocol does not have or lacks its effort.
  # - The plain rewrite streams one request with the key, the entry's effort,
  #   its reply limit and no sampling, and costs its reported tokens at 4 and 20
  #   dollars a million, its thinking among the output.
  # - A refusal, a reply cut off at its limit and a reply that breaks off each
  #   fail the rewrite and its job at once, saying which, and keep what the reply
  #   cost: a broken one its reported input and its whole reply limit. Nothing is
  #   asked again. A rewrite whose allowance does not cover its request fails
  #   with nothing sent.
  # - SkillOpt's optimiser asks the improver the same way, with SkillOpt's own
  #   prompts, while the model Ollama serves (a stand-in here,
  #   `UpliftFactory.OllamaStub`) answers the cases; no other model is asked.
  #   Every request's tokens are recorded, a broken one's as the rewrite's, and
  #   SkillOpt carries on past it. At the step's allowance it stops, with the
  #   best Skill so far; a refusal ends its run and fails the step and its job,
  #   keeping what it cost.
  # - The package's report names the model and its effort, and holds neither
  #   the key, nor its variable's name, nor the address.
  use ExUnit.Case, async: false

  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{Job, Package, Step}
  alias UpliftFactory.{AnthropicStub, OllamaStub, Owner, PlannedBaseline, StepJobs}

  @actor %UpliftFactory.Actors.System{}
  @name "opus-5-5-xhigh"
  @model "claude-opus-5-5"
  @key_env "ANTHROPIC_IMPROVER_TEST_KEY"
  @key "made-up-key-not-a-real-one"
  @skill "---\nname: release-slug\ndescription: Turns a release title into its slug.\n---\n\nRevised by the stand-in.\n"

  setup context do
    :ok = Ecto.Adapters.SQL.Sandbox.checkout(UpliftFactory.Repo)
    address = AnthropicStub.start!(key: @key, skill: @skill, stop: Map.get(context, :stop, :end_turn))

    # The model the job measures, answering every case with the same wrong reply.
    model = Application.fetch_env!(:uplift_factory, :factory_ollama)[:model]
    ollama = OllamaStub.start!(model: model, reply: "not-a-slug")
    put_env(:factory_ollama, &Keyword.put(&1, :address, ollama))

    # The factory's own entry, its address the stand-in's and its key in a
    # variable of this test's own.
    put_env(:factory_improvers, &Map.update!(&1, @name, fn entry -> %{entry | address: address, key_env: @key_env} end))
    System.put_env(@key_env, @key)
    on_exit(fn -> System.delete_env(@key_env) end)
    %{address: address, model: model, project: project(10_000)}
  end

  test "an Anthropic improver is agreed only with its key, its price and its own settings", %{project: project} do
    job = project.id |> Factory.open_skill!(PlannedBaseline.skill(), actor: @actor) |> Factory.finish_intake!(actor: @actor)

    System.delete_env(@key_env)
    assert refused(job) =~ "The improver's key is not set: #{@key_env}"
    System.put_env(@key_env, @key)

    put_env(:factory_prices, &Map.delete(&1, @model))
    assert refused(job) =~ "The factory has no price for #{@model}"
    put_env(:factory_prices, &Map.put(&1, @model, %{prompt: "400", completion: "2000"}))

    for {setting, value} <- [temperature: 1.0, top_p: 0.95, seed: 42] do
      put_env(:factory_improvers, &put_in(&1, [@name, setting], value))
      assert refused(job) =~ "An anthropic improver has no #{setting}"
      put_env(:factory_improvers, &Map.update!(&1, @name, fn entry -> Map.delete(entry, setting) end))
    end

    put_env(:factory_improvers, &put_in(&1, [@name, :effort], nil))
    assert refused(job) =~ "An anthropic improver needs its effort"
    put_env(:factory_improvers, &put_in(&1, [@name, :effort], :xhigh))

    put_env(:factory_improvers, &put_in(&1, ["local", :effort], :high))
    assert refused(Factory.agree_skill(job, terms("local"), actor: @actor)) =~ "An openai_compatible improver has no effort"

    assert %Job{state: :awaiting_success, skill_terms: nil} = Factory.get_job!(job.id, actor: @actor)
    refute_received {:anthropic_stub, _method, _path, _authorization, _body}

    job = Factory.agree_skill!(job, terms(@name), actor: @actor)

    assert %{protocol: :anthropic, model: @model, effort: :xhigh, key_env: @key_env, thinking_tokens: 64_000, temperature: nil, top_p: nil, seed: nil} =
             Map.from_struct(job.skill_terms.improver)

    refute inspect(job) =~ @key
  end

  @tag capture_log: true
  test "a rewrite the spend cap does not cover is not queued, and nothing is asked" do
    project = project(100)
    job = project |> PlannedBaseline.agreed!(terms(@name)) |> PlannedBaseline.checked!()

    # One reply of up to 64,000 tokens and the Skill twice at 20 dollars a million: over a dollar.
    error = assert_raise Ash.Error.Invalid, fn -> Factory.finish_baseline!(job, actor: @actor) end
    assert Exception.message(error) =~ "spend cap does not cover even one of this step's requests"
    refute_received {:anthropic_stub, _method, _path, _authorization, _body}
  end

  test "the plain rewrite streams one request with its key, effort and reply limit, no sampling, and costs its reported tokens",
       %{project: project} do
    job = rewritten!(project)
    step = PlannedBaseline.step(job, :rewrite)
    skill_bytes = byte_size(File.read!(Path.join(PlannedBaseline.skill(), "SKILL.md")))

    assert_received {:anthropic_stub, "POST", "/v1/messages", ["Bearer " <> @key], body}
    refute_received {:anthropic_stub, _method, _path, _authorization, _body}

    assert %{"model" => @model, "output_config" => %{"effort" => "xhigh"}, "stream" => true} = body
    assert body["max_tokens"] == 64_000 + 2 * skill_bytes
    assert body["max_tokens"] == step.inputs["limit"]["completion_tokens"]
    for setting <- ~w(temperature top_p top_k thinking), do: refute(Map.has_key?(body, setting))

    assert step.summary["improver"] == %{
             "model" => @model,
             "settings" => %{"effort" => "xhigh", "max_tokens" => body["max_tokens"]},
             "tokens" => Map.put(reported(), "calls", 1),
             "allowance" => %{
               "cents" => step.allowance_cents |> Decimal.normalize() |> Decimal.to_string(:normal),
               "spent_cents" => "6.48",
               "sent" => 1,
               "refused" => 0
             },
             "requests" => [%{"max_tokens" => body["max_tokens"], "tokens" => reported(), "worst_case" => []}]
           }

    # 1200 input tokens at 400 cents a million and 3000 output tokens, thinking
    # included, at 2000: 6.48 cents.
    assert Decimal.equal?(step.cost_cents, Decimal.new("6.48"))
    assert Decimal.equal?(Factory.get_job!(job.id, load: :cost_cents, actor: @actor).cost_cents, Decimal.new("6.48"))
    assert %Job{state: :improvement} = Factory.get_job!(job.id, actor: @actor)
    assert File.read!(Path.join([project.workspace, Step.Run.folder(step), "rewrite", "SKILL.md"])) == @skill

    refute inspect(step) =~ @key
    for file <- written(project, step), do: refute(File.read!(file) =~ @key)
  end

  @tag stop: :refusal
  test "a refusal fails the rewrite and its job at once, and keeps what it cost", %{project: project} do
    job = rewritten!(project)
    step = PlannedBaseline.step(job, :rewrite)

    assert_received {:anthropic_stub, "POST", "/v1/messages", _authorization, _body}
    refute_received {:anthropic_stub, _method, _path, _authorization, _body}
    assert %Job{state: :failed} = Factory.get_job!(job.id, actor: @actor)
    assert step.summary["error"] == "the improver declined to answer (refusal)"
    assert Decimal.equal?(step.cost_cents, Decimal.new("6.48"))
    refute File.exists?(Path.join([project.workspace, Step.Run.folder(step), "rewrite"]))
  end

  @tag stop: :max_tokens
  test "a reply cut off at its limit fails the rewrite and its job at once, and keeps what it cost", %{project: project} do
    job = rewritten!(project)
    step = PlannedBaseline.step(job, :rewrite)

    assert_received {:anthropic_stub, "POST", "/v1/messages", _authorization, _body}
    refute_received {:anthropic_stub, _method, _path, _authorization, _body}
    assert %Job{state: :failed} = Factory.get_job!(job.id, actor: @actor)
    assert step.summary["error"] == "the improver's reply was cut off at #{step.inputs["limit"]["completion_tokens"]} tokens"
    assert Decimal.equal?(step.cost_cents, Decimal.new("6.48"))
  end

  @tag stop: :broken
  test "a reply that breaks off fails the rewrite at once, counting its reported input and its whole reply limit",
       %{project: project} do
    job = rewritten!(project)
    step = PlannedBaseline.step(job, :rewrite)
    limit = step.inputs["limit"]["completion_tokens"]
    {input, _output, _thinking} = AnthropicStub.tokens()

    assert_received {:anthropic_stub, "POST", "/v1/messages", _authorization, _body}
    refute_received {:anthropic_stub, _method, _path, _authorization, _body}
    assert %Job{state: :failed} = Factory.get_job!(job.id, actor: @actor)
    assert step.summary["error"] == "the improver's reply ended before its message did"

    assert [%{"tokens" => %{"prompt_tokens" => ^input, "completion_tokens" => ^limit}, "worst_case" => ["completion_tokens"]}] =
             step.summary["improver"]["requests"]

    assert Decimal.equal?(step.cost_cents, cents(input, limit))
    refute File.exists?(Path.join([project.workspace, Step.Run.folder(step), "rewrite"]))
  end

  @tag capture_log: true
  test "a rewrite whose allowance does not cover its request fails at once, and nothing is sent", %{project: project} do
    job = project |> PlannedBaseline.agreed!(terms(@name)) |> PlannedBaseline.checked!() |> Factory.finish_baseline!(actor: @actor)
    :ok = job |> PlannedBaseline.step(:rewrite) |> Ash.Seed.update!(%{allowance_cents: 1}) |> StepJobs.run!()
    step = PlannedBaseline.step(job, :rewrite)

    refute_received {:anthropic_stub, _method, _path, _authorization, _body}
    assert %Job{state: :failed} = Factory.get_job!(job.id, actor: @actor)
    assert step.summary["error"] =~ "the step's allowance is too small"
    assert step.summary["improver"]["allowance"] == %{"cents" => "1", "spent_cents" => "0", "sent" => 0, "refused" => 1}
    assert Decimal.equal?(step.cost_cents, 0)
  end

  test "SkillOpt's optimiser asks the improver with its effort and no sampling, the cases go to the measured model alone, and every request is recorded",
       %{project: project, model: model} do
    :ok = project |> improving!() |> StepJobs.run!()
    step = improved(project)
    asked = asked()

    # Each with SkillOpt's own prompt, the entry's effort, its room for thinking
    # and all SkillOpt asks for, and no sampling.
    assert asked != []
    assert step.inputs["limit"]["completion_tokens"] == 64_000 + 16_384

    for body <- asked do
      assert %{"model" => @model, "output_config" => %{"effort" => "xhigh"}, "stream" => true, "max_tokens" => 80_384} = body
      assert is_binary(body["system"])
      for setting <- ~w(temperature top_p top_k thinking), do: refute(Map.has_key?(body, setting))
    end

    assert [_ | _] = answered = answered()
    assert Enum.uniq(answered) == [model]

    calls = length(asked)
    improver = step.summary["improver"]
    assert improver["settings"] == %{"effort" => "xhigh", "max_tokens" => 80_384}
    tokens = for {name, count} <- reported(), into: %{"calls" => calls}, do: {name, calls * count}
    assert improver["tokens"] == tokens
    assert improver["requests"] == List.duplicate(%{"max_tokens" => 80_384, "tokens" => reported(), "worst_case" => []}, calls)
    assert %{"sent" => ^calls, "refused" => 0} = improver["allowance"]

    # 6.48 cents a request.
    assert Decimal.equal?(step.cost_cents, Decimal.mult(calls, Decimal.new("6.48")))
    assert Factory.get_job!(step.job_id, actor: @actor).state == :selection
  end

  test "SkillOpt stops at the step's allowance, with the best Skill so far" do
    # Prompts free, so a request's most is its reply limit's, 160.768 cents, and
    # each reply costs 6. The allowance covers one request at its most and not a
    # second after it: what the cap has free once the recorded rewrite cost 0.4.
    put_env(:factory_prices, &Map.put(&1, @model, %{prompt: "0", completion: "2000"}))
    project = project(165)
    :ok = project |> improving!() |> StepJobs.run!()
    step = improved(project)

    assert Decimal.equal?(step.allowance_cents, Decimal.new("164.6"))
    assert [_one] = asked()
    assert %{"sent" => 1, "refused" => 1, "spent_cents" => "6"} = step.summary["improver"]["allowance"]
    assert %{"finished" => 0, "kept" => 0} = step.summary["rounds"]
    assert Decimal.equal?(step.cost_cents, 6)

    # The best Skill so far: no round finished, so the original.
    candidate = Path.join([project.workspace, Step.Run.folder(step), "candidate", "SKILL.md"])
    assert File.read!(candidate) == File.read!(Path.join(PlannedBaseline.skill(), "SKILL.md"))
    assert %{"changed" => false} = step.summary
    assert Factory.get_job!(step.job_id, actor: @actor).state == :selection
  end

  @tag stop: :refusal
  test "a refusal ends SkillOpt's run and fails its step and job at once, keeping what it cost", %{project: project} do
    :ok = project |> improving!() |> StepJobs.run!()
    step = improved(project)

    # The run asks nothing after it.
    assert [_refused] = asked()
    assert %Job{state: :failed} = Factory.get_job!(step.job_id, actor: @actor)
    assert step.summary["error"] == "the improver declined to answer (refusal)"
    assert %{"sent" => 1, "refused" => 0} = step.summary["improver"]["allowance"]
    assert Decimal.equal?(step.cost_cents, Decimal.new("6.48"))
    refute File.exists?(Path.join([project.workspace, Step.Run.folder(step), "candidate"]))
  end

  @tag stop: :broken
  test "a reply that breaks off in SkillOpt's run counts its reported input and its whole reply limit, and the run carries on",
       %{project: project} do
    :ok = project |> improving!() |> StepJobs.run!()
    step = improved(project)
    calls = length(asked())
    {input, _output, _thinking} = AnthropicStub.tokens()

    assert calls > 0
    assert Enum.all?(step.summary["improver"]["requests"], &match?(%{"tokens" => %{"prompt_tokens" => ^input, "completion_tokens" => 80_384}, "worst_case" => ["completion_tokens"], "error" => "the improver's reply ended before its message did"}, &1))
    assert length(step.summary["improver"]["requests"]) == calls
    assert Decimal.equal?(step.cost_cents, Decimal.mult(calls, cents(input, 80_384)))
    assert %{"changed" => false} = step.summary
    assert Factory.get_job!(step.job_id, actor: @actor).state == :selection
  end

  test "the package's report names the model and its effort, and holds nothing of the key, its variable or the address",
       %{project: project, address: address} do
    job = project |> PlannedBaseline.agreed!(terms(@name)) |> PlannedBaseline.checked!()
    PlannedBaseline.measure!(project, PlannedBaseline.step(job, :baseline), &(&1.arm == "with_skill"))
    # Both revisions recorded as their runs record them.
    job = PlannedBaseline.revised!(project, Factory.get_job!(job.id, actor: @actor))
    PlannedBaseline.measure!(project, PlannedBaseline.step(job, :selection), &(&1.arm == "rewrite"))
    job = Factory.get_job!(job.id, actor: @actor)
    PlannedBaseline.measure!(project, PlannedBaseline.step(job, :final_test), &(&1.arm == "rewrite"))

    assert {:ok, package} = Factory.build_package(job.id, actor: @actor)
    archive = project.workspace |> Path.join(package.path) |> File.read!()
    name = Package.name(Factory.get_job!(job.id, load: :project, actor: @actor))
    {:ok, entries} = :erl_tar.extract({:binary, archive}, [:compressed, :memory])
    files = Map.new(entries, fn {entry, data} -> {entry |> List.to_string() |> String.trim_leading(name <> "/"), data} end)

    assert files["report.md"] =~ "A plain rewrite: #{@model} at extra-high effort, asked once"

    tar = :zlib.gunzip(archive)
    for secret <- [@key, @key_env, address], do: refute(tar =~ secret)
  end

  # A job of `project` agreed with the Anthropic improver, its scoring check and
  # baseline recorded and its rewrite run once against the stand-in.
  defp rewritten!(project) do
    job = project |> PlannedBaseline.agreed!(terms(@name)) |> PlannedBaseline.checked!() |> Factory.finish_baseline!(actor: @actor)
    :ok = job |> PlannedBaseline.step(:rewrite) |> StepJobs.run!()
    job
  end

  # A job of `project` agreed with the Anthropic improver, its scoring check,
  # baseline and plain rewrite recorded: its improvement step, queued.
  defp improving!(project) do
    job = project |> PlannedBaseline.agreed!(terms(@name)) |> PlannedBaseline.checked!() |> Factory.finish_baseline!(actor: @actor)
    project |> PlannedBaseline.rewritten!(job) |> PlannedBaseline.step(:improvement)
  end

  # The improvement step of `project`'s one job, as it is now.
  defp improved(project) do
    [job] = Factory.get_project!(project.name, load: :jobs, actor: @actor).jobs
    PlannedBaseline.step(job, :improvement)
  end

  # Every request the Anthropic stand-in answered, with the key, in order; nothing else was sent to it.
  defp asked do
    receive do
      {:anthropic_stub, "POST", "/v1/messages", ["Bearer " <> @key], body} -> [body | asked()]
    after
      0 ->
        refute_received {:anthropic_stub, _method, _path, _authorization, _body}
        []
    end
  end

  # The model of every chat completion the Ollama stand-in answered.
  defp answered do
    receive do
      {:ollama_stub, model} -> [model | answered()]
    after
      0 -> []
    end
  end

  # The tokens the Anthropic stand-in reports for a whole reply, as the improver's report keeps them.
  defp reported do
    {input, output, thinking} = AnthropicStub.tokens()

    %{
      "prompt_tokens" => input,
      "completion_tokens" => output,
      "thinking_tokens" => thinking,
      "cache_creation_input_tokens" => 0,
      "cache_read_input_tokens" => 0
    }
  end

  # `input` tokens at 400 cents a million and `output` at 2000.
  defp cents(input, output), do: Decimal.div(Decimal.add(input * 400, output * 2000), 1_000_000)

  defp terms(improver), do: Map.put(PlannedBaseline.terms(), :improver, improver)

  defp refused(%Job{} = job), do: refused(Factory.agree_skill(job, terms(@name), actor: @actor))

  defp refused({:error, %Ash.Error.Invalid{} = error}), do: Exception.message(error)

  defp written(project, step),
    do: [project.workspace, Step.Run.folder(step), "**"] |> Path.join() |> Path.wildcard(match_dot: true) |> Enum.filter(&File.regular?/1)

  # Changes the application's `key` with `change` for this test alone.
  defp put_env(key, change) do
    previous = Application.fetch_env!(:uplift_factory, key)
    Application.put_env(:uplift_factory, key, change.(previous))
    on_exit(fn -> Application.put_env(:uplift_factory, key, previous) end)
  end

  defp project(spend_cap_cents) do
    name = "anthropic-improver-test-#{Ecto.UUID.generate()}"
    project = Factory.open_project!(name, :skill, Owner.params(%{spend_cap_cents: spend_cap_cents}), actor: @actor)
    on_exit(fn -> File.rm_rf!(project.workspace) end)
    project
  end
end
