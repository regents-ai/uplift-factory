defmodule UpliftFactory.Factory.Measurement do
  @moduledoc """
  What every measuring step shares (`UpliftFactory.Factory.Measuring`): the
  pinned tool and the settings every attempt asks with, how a measurement is
  planned, how its attempts are summed into its report, and how its numbers
  read.

  A measurement asks each case of each case set `repeats` times in each arm.
  An arm is one way of asking: one model, and for a Skill, the SKILL.md sent as
  the system message first. Each ask is one `UpliftFactory.Factory.Attempt`,
  run on its own by the pinned tool (`runners/measure/measure.py`, or an
  eval's rerun through Verifiers' own `vf-run`, `runners/measure/rerun.py`)
  inside the same sandbox as every step, reaching only this machine's own
  addresses. Every attempt asks with the model's own sampling defaults
  (temperature 1, top p 0.95, as nemotron-3-nano publishes them), at most 4096
  tokens, the model's thinking left on.

  Planning first asks Ollama which of the arms' models it serves and by which
  weights (`served/3`, `runners/measure/served.py`); a model it does not serve
  stops the plan (`plan/3`), unless the arm says it is measured only when
  served. Each
  attempt's inputs (the case, its file's sha256, the Skill's) and settings (the
  tool and its version, the model, the sampling, the limits and the model's
  price) are kept with their own sha256.

  An arm's score on a set is the share of its attempts that solved their case,
  counting only the latest attempt at each case and repeat. Two arms on the
  same set are compared with the Cochran-Mantel-Haenszel test, each case its
  own stratum, with the continuity correction, two-sided: a difference with a
  p value of 0.05 or more is within what the repeats alone produce. With one
  repeat it is McNemar's test.

  An attempt's cost is its prompt and completion tokens, as the model reported
  them, at its model's price in cents per million tokens (`:factory_prices`).
  Before it starts, an attempt holds the most it can cost: its prompt's bytes
  (a token is at least a byte) and 1,024 more for the chat's framing at the
  prompt price, and its whole token limit at the completion price.
  """

  alias UpliftFactory.Factory.Step.Kind
  alias UpliftFactory.Factory.Workspace
  alias UpliftFactory.Runner.{Tool, Uv}

  @tool %Tool{
    name: "verifiers",
    version: "0.5.0",
    command: "python",
    environment: "measure",
    runner: Uv,
    time_limit: :timer.minutes(8),
    network: :loopback
  }

  @settings %{"temperature" => 1.0, "top_p" => 0.95, "max_tokens" => 4096, "thinking" => true}
  @level 0.05
  @test "Cochran-Mantel-Haenszel, tasks as strata, continuity-corrected, two-sided"
  @served "served.json"
  @attempt "attempt.json"
  @framing_tokens 1024
  @aggregate_receipt_keys ~w(rule conforms traces_checked traces_conforming)
  @single_receipt_keys ~w(rule conforms valid reward exit_code status violated_invariant failing_line steps error)

  defstruct [:plan, :attempts, :weights]

  @typedoc """
  A measurement once every attempt has finished: the step's plan, the latest
  attempt at each case, arm and repeat, and each measured model's weights.
  """
  @type t :: %__MODULE__{plan: map(), attempts: [struct()], weights: %{String.t() => String.t()}}

  @typedoc """
  What a measuring step asks (`c:UpliftFactory.Factory.Measuring.design/1`),
  with string keys: `"runner"`, `"measure.py"` or `"rerun.py"`; `"sets"`, each
  from `tasks/2` or `environment/3`, in order; `"arms"`, each from `arm/3`, in
  order; `"repeats"`; and `"ollama"`, the address the models are served at.
  """
  @type design :: map()

  @doc "The pinned tool every attempt runs, and its step's plan with it."
  @spec tool() :: Tool.t()
  def tool, do: @tool

  @doc "The settings every attempt asks with."
  @spec settings() :: map()
  def settings, do: @settings

  @doc "The chance test's level: a difference with a p value at or above it is within chance."
  @spec level() :: float()
  def level, do: @level

  @doc "A case set that is a folder of task files, relative to the workspace."
  @spec tasks(String.t(), Path.t()) :: map()
  def tasks(name, folder),
    do: %{"name" => name, "kind" => "tasks", "path" => folder, "folder" => folder}

  @doc """
  A case set that is a Verifiers environment package, relative to the
  workspace, whose cases are the files in `cases`.
  """
  @spec environment(String.t(), Path.t(), Path.t()) :: map()
  def environment(name, package, cases),
    do: %{"name" => name, "kind" => "environment", "path" => package, "folder" => cases}

  @doc """
  An arm: `model`, with the Skill folder `skill` (relative to the workspace)
  sent first when given. With `unserved`, the arm is measured only when Ollama
  serves its model, and is otherwise recorded as not measured for that reason.
  Its attempts cost what `model` costs (`:factory_prices`), or, with
  `priced_as`, what that model costs: a trained model is priced as the model
  it was trained from.
  """
  @spec arm(String.t(), String.t(), keyword()) :: map()
  def arm(name, model, options \\ []),
    do: %{
      "name" => name,
      "model" => model,
      "priced_as" => Keyword.get(options, :priced_as, model),
      "skill" => options[:skill],
      "unserved" => options[:unserved]
    }

  @doc """
  Asks Ollama which of the models `design`'s arms name it serves, running the
  tool in `dir`, the step's folder: each served model's weights by name, or
  why Ollama cannot be asked.
  """
  # `dir` is the step's own folder and `workspace` the project's, built from
  # its checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  @spec served(design(), Path.t(), Path.t()) :: {:ok, map()} | {:error, String.t()}
  def served(design, workspace, dir) do
    models = design["arms"] |> Enum.map(& &1["model"]) |> Enum.uniq()

    args =
      [served_runner(), "--ollama", design["ollama"], "--report", @served] ++ models

    result = @tool.runner.run(@tool, args, dir, [])

    output = Workspace.relative(result.output, workspace)
    File.write!(Path.join(dir, "output.log"), output)

    case {result.exit_status, File.read(Path.join(dir, @served))} do
      {:timeout, _report} -> {:error, Kind.timed_out(@tool)}
      {_status, {:ok, json}} -> {:ok, Jason.decode!(json)["models"]}
      {_status, {:error, :enoent}} -> {:error, Kind.last_line(output, @tool)}
    end
  end

  @doc """
  Plans the measurement `design` asks for, with the models Ollama serves
  (`served/3`): one attempt's attributes for each case, measured arm and
  repeat. Gives the plan, kept on the step, or why the measurement cannot
  start.
  """
  # `workspace` is the project's, built from its checked name.
  # sobelow_skip ["Traversal.FileModule"]
  @spec plan(design(), map(), Path.t()) :: {:ok, map(), [map()]} | {:error, String.t()}
  def plan(%{"harbor" => true} = design, served, _workspace) do
    with {:ok, [arm] = arms} <- arms(design["arms"], served, design["ollama"]),
         {:ok, prices} <- prices(arms) do
      price = prices[arm["priced_as"]]

      plan = %{
        "harbor" => true,
        "runner" => design["runner"],
        "ollama" => design["ollama"],
        "tasks" => design["tasks"],
        "sound_tasks" => design["sound_tasks"],
        "soundness" => design["soundness"],
        "mode" => design["mode"],
        "pass_bar" => design["pass_bar"],
        "repeats" => design["repeats"],
        "arms" => arms
      }

      attempts =
        for task <- design["sound_tasks"], repeat <- 1..design["repeats"] do
          harbor_attempt(plan, task, arm, repeat, price)
        end

      {:ok, plan, attempts}
    end
  end

  def plan(design, served, workspace) do
    with {:ok, arms} <- arms(design["arms"], served, design["ollama"]),
         {:ok, prices} <- prices(arms) do
      sets =
        Enum.map(design["sets"], fn set ->
          cases =
            workspace
            |> Path.join(set["folder"])
            |> File.ls!()
            |> Enum.filter(&(Path.extname(&1) == ".json"))
            |> Enum.map(&Path.rootname/1)
            |> Enum.sort()

          Map.put(set, "cases", cases)
        end)

      plan = %{
        "runner" => design["runner"],
        "ollama" => design["ollama"],
        "repeats" => design["repeats"],
        "scorer" => design["scorer"] || "exact",
        "judge_rubric" => design["judge_rubric"],
        "settings" => @settings,
        "sets" => sets,
        "arms" => arms
      }

      attempts =
        for set <- sets,
            id <- set["cases"],
            %{"not_measured" => nil} = arm <- arms,
            repeat <- 1..design["repeats"] do
          attempt(plan, set, id, arm, repeat, prices[arm["priced_as"]], workspace)
        end

      {:ok, plan, attempts}
    end
  end

  defp arms(arms, served, ollama) do
    Enum.reduce_while(arms, {:ok, []}, fn arm, {:ok, planned} ->
      case {served[arm["model"]], arm["unserved"]} do
        {nil, nil} ->
          {:halt,
           {:error,
            "Ollama at #{ollama} has no model #{arm["model"]}; pull it with: ollama pull #{arm["model"]}"}}

        {nil, reason} ->
          {:cont, {:ok, planned ++ [planned(arm, nil, reason)]}}

        {weights, _reason} ->
          {:cont, {:ok, planned ++ [planned(arm, weights, nil)]}}
      end
    end)
  end

  defp planned(arm, weights, not_measured),
    do:
      arm
      |> Map.take(["name", "model", "priced_as", "skill"])
      |> Map.merge(%{"weights" => weights, "not_measured" => not_measured})

  # Each measured arm's price, by the model it is priced as, in cents per million tokens.
  # Measurement always runs against local loopback Ollama, so any locally served
  # Ollama model not explicitly listed in :factory_prices defaults to zero token cost.
  defp prices(arms) do
    configured = Application.fetch_env!(:uplift_factory, :factory_prices)

    prices =
      arms
      |> Enum.filter(&is_nil(&1["not_measured"]))
      |> Enum.map(& &1["priced_as"])
      |> Enum.uniq()
      |> Map.new(fn model ->
        case configured[model] do
          %{prompt: prompt, completion: completion} ->
            {model, %{"prompt" => prompt, "completion" => completion}}

          nil ->
            {model, %{"prompt" => "0", "completion" => "0"}}
        end
      end)

    {:ok, prices}
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp attempt(plan, set, id, arm, repeat, price, workspace) do
    case_file = Path.join(set["folder"], id <> ".json")
    case_json = File.read!(Path.join(workspace, case_file))
    skill = arm["skill"] && File.read!(Path.join([workspace, arm["skill"], "SKILL.md"]))

    inputs = %{
      "set_kind" => set["kind"],
      "set" => set["path"],
      "case" => id,
      "case_file" => case_file,
      "case_sha256" => sha256(case_json),
      "skill" => arm["skill"],
      "skill_sha256" => skill && sha256(skill),
      "prompt_bytes" => byte_size(Jason.decode!(case_json)["prompt"]) + byte_size(skill || "")
    }

    config =
      Map.merge(@settings, %{
        "tool" => @tool.name,
        "tool_version" => @tool.version,
        "runner" => plan["runner"],
        "harness" => "one-reply",
        "max_turns" => 1,
        "model" => arm["model"],
        "ollama" => plan["ollama"],
        "scorer" => plan["scorer"] || "exact",
        "judge_rubric" => plan["judge_rubric"],
        "time_limit_seconds" => div(@tool.time_limit, 1000),
        "network" => Atom.to_string(@tool.network),
        "price" => price
      })

    %{
      case_set: set["name"],
      case_id: id,
      repeat: repeat,
      arm: arm["name"],
      model: arm["model"],
      skill_sha256: inputs["skill_sha256"],
      inputs: inputs,
      inputs_sha256: digest(inputs),
      config: config,
      config_sha256: digest(config)
    }
  end

  defp harbor_attempt(plan, task, arm, repeat, price) do
    inputs = %{
      "harbor" => true,
      "tasks" => plan["tasks"],
      "task" => task,
      "soundness" => plan["soundness"],
      "mode" => plan["mode"],
      "pass_bar" => plan["pass_bar"],
      "prompt_bytes" => 0
    }

    config = %{
      "tool" => "harbor",
      "tool_version" => "0.28.0",
      "runner" => plan["runner"],
      "harness" => plan["mode"],
      "model" => arm["model"],
      "ollama" => plan["ollama"],
      "max_tokens" => @settings["max_tokens"],
      "network" => "containers",
      "price" => price
    }

    %{
      case_set: "tasks",
      case_id: task,
      repeat: repeat,
      arm: arm["name"],
      model: arm["model"],
      skill_sha256: nil,
      inputs: inputs,
      inputs_sha256: digest(inputs),
      config: config,
      config_sha256: digest(config)
    }
  end

  @doc "The tool's arguments for one attempt, reading from `workspace` and writing into its own folder."
  @spec attempt_args(map(), map(), Path.t()) :: [String.t()]
  def attempt_args(inputs, config, workspace) do
    skill = if inputs["skill"], do: ["--skill", Path.join(workspace, inputs["skill"])], else: []

    scorer =
      if proper_scorer?(config["scorer"]) or config["scorer"] == "everystate-conform",
        do: ["--scorer", config["scorer"]],
        else: []

    judge =
      if config["scorer"] == "local_judge" and is_binary(config["judge_rubric"]),
        do: ["--judge-rubric", config["judge_rubric"]],
        else: []

    [
      @tool |> Uv.environment() |> Path.join(config["runner"]),
      "--" <> inputs["set_kind"],
      Path.join(workspace, inputs["set"]),
      "--case",
      inputs["case"]
    ] ++
      skill ++
      [
        "--model",
        config["model"],
        "--ollama",
        config["ollama"],
        "--temperature",
        Float.to_string(config["temperature"]),
        "--top-p",
        Float.to_string(config["top_p"]),
        "--max-tokens",
        Integer.to_string(config["max_tokens"])
      ] ++
      scorer ++
      judge ++
      [
        "--report",
        @attempt
      ]
  end

  @doc ~S|Whether `scorer` is a continuous strictly proper scoring rule ("brier" or "crps").|
  @spec proper_scorer?(String.t() | atom() | nil) :: boolean()
  def proper_scorer?(scorer) when scorer in ["brier", "crps", :brier, :crps], do: true
  def proper_scorer?(_scorer), do: false

  @doc """
  What one attempt's tool may read inside the workspaces, besides its own
  folder: its case set and, when its arm sends one, its Skill.
  """
  @spec attempt_reads(map(), Path.t()) :: [Path.t()]
  def attempt_reads(inputs, workspace),
    do: for(path <- [inputs["set"], inputs["skill"]], path, do: Path.join(workspace, path))

  @doc "Does the case still have the bytes this attempt was planned with?"
  @spec case_unchanged?(map(), Path.t()) :: boolean()
  # The case path is recorded by the planner, relative to the project workspace.
  # sobelow_skip ["Traversal.FileModule"]
  def case_unchanged?(%{"case" => id, "case_file" => file, "case_sha256" => digest}, workspace)
      when is_binary(id) and is_binary(file) and is_binary(digest) do
    with true <- Path.type(file) == :relative and Path.basename(file) == id <> ".json",
         {:ok, path} <- case_path(workspace, Path.split(file)),
         {:ok, data} <- File.read(path) do
      sha256(data) == digest
    else
      _ -> false
    end
  end

  def case_unchanged?(_inputs, _workspace), do: false

  # A replaced directory or file must not redirect the read outside the workspace.
  # sobelow_skip ["Traversal.FileModule"]
  defp case_path(parent, [part | rest]) when part not in [".", ".."] do
    path = Path.join(parent, part)

    case File.lstat(path) do
      {:ok, %{type: :regular}} when rest == [] -> {:ok, path}
      {:ok, %{type: :directory}} when rest != [] -> case_path(path, rest)
      _ -> :error
    end
  end

  defp case_path(_parent, _parts), do: :error

  @doc "The file each attempt's tool writes its result to, in the attempt's folder."
  @spec attempt_report() :: String.t()
  def attempt_report, do: @attempt

  @doc "The most an attempt with `inputs` and `config` can cost, in cents."
  @spec reservation(map(), map()) :: Decimal.t()
  def reservation(inputs, config),
    do: cost(config, inputs["prompt_bytes"] + @framing_tokens, config["max_tokens"])

  @doc "What `prompt_tokens` and `completion_tokens` cost at `config`'s price, in cents."
  @spec cost(map(), non_neg_integer(), non_neg_integer()) :: Decimal.t()
  def cost(%{"price" => price}, prompt_tokens, completion_tokens) do
    prompt_tokens
    |> Decimal.mult(Decimal.new(price["prompt"]))
    |> Decimal.add(Decimal.mult(completion_tokens, Decimal.new(price["completion"])))
    |> Decimal.div(1_000_000)
  end

  @doc """
  The measurement's report from its attempts, in the shape every measuring
  step keeps: Verifiers' version, the settings with the repeats, the number of
  cases in each set, each measured arm's solved attempts on each set, the test,
  each pair of arms compared on each set (the second against the first, in the
  plan's order), and every case's answer and each arm's solved attempts and
  replies.
  """
  @spec measured(t()) :: map()
  def measured(%__MODULE__{plan: plan, attempts: attempts}) do
    arms = for %{"not_measured" => nil, "name" => name} <- plan["arms"], do: name
    scorer = plan["scorer"] || "exact"

    tries =
      attempts |> Enum.sort_by(& &1.repeat) |> Enum.group_by(&{&1.arm, &1.case_set, &1.case_id})

    counts = fn arm, set -> counts(tries, arm, set) end

    if proper_scorer?(scorer) do
      measured_proper(plan, arms, tries, counts, scorer)
    else
      base = %{
        "verifiers" => @tool.version,
        "settings" => Map.put(plan["settings"], "repeats", plan["repeats"]),
        "tasks" => Map.new(plan["sets"], &{&1["name"], length(&1["cases"])}),
        "arms" =>
          Map.new(arms, fn arm ->
            {arm, Map.new(plan["sets"], &{&1["name"], score(counts.(arm, &1))})}
          end),
        "test" => @test,
        "comparisons" =>
          for set <- plan["sets"], {a, b} <- pairs(arms) do
            compare(set["name"], {a, counts.(a, set)}, {b, counts.(b, set)})
          end,
        "results" =>
          for set <- plan["sets"], id <- set["cases"] do
            [first | _tries] = tries[{hd(arms), set["name"], id}]

            arms
            |> Map.new(fn arm ->
              tried = tries[{arm, set["name"], id}]

              {arm,
               %{
                 "solved" => Enum.count(tried, &(&1.outcome == :passed)),
                 "replies" => Enum.map(tried, & &1.reply)
               }}
            end)
            |> Map.merge(%{"task_set" => set["name"], "task" => id, "answer" => first.answer})
          end
      }

      if scorer == "everystate-conform", do: Map.put(base, "scorer", scorer), else: base
    end
  end

  defp measured_proper(plan, arms, tries, counts, scorer) do
    rewards_fn = fn arm, set -> rewards_by_case(tries, arm, set) end

    %{
      "verifiers" => @tool.version,
      "scorer" => scorer,
      "settings" => Map.put(plan["settings"], "repeats", plan["repeats"]),
      "tasks" => Map.new(plan["sets"], &{&1["name"], length(&1["cases"])}),
      "arms" =>
        Map.new(arms, fn arm ->
          {arm,
           Map.new(plan["sets"], fn set ->
             {set["name"], proper_score_summary(counts.(arm, set), rewards_fn.(arm, set), scorer)}
           end)}
        end),
      "test" => "Paired sign-flip permutation test on case-averaged #{scorer} scores (two-sided)",
      "comparisons" =>
        for set <- plan["sets"], {a, b} <- pairs(arms) do
          compare_proper(set["name"], {a, rewards_fn.(a, set)}, {b, rewards_fn.(b, set)}, scorer)
        end,
      "results" =>
        for set <- plan["sets"], id <- set["cases"] do
          [first | _tries] = tries[{hd(arms), set["name"], id}]

          arms
          |> Map.new(fn arm ->
            tried = tries[{arm, set["name"], id}]

            {arm,
             %{
               "solved" => Enum.count(tried, &(&1.outcome == :passed)),
               "mean_reward" => mean_number(Enum.map(tried, &(&1.score || 0.0))),
               "replies" => Enum.map(tried, & &1.reply)
             }}
          end)
          |> Map.merge(%{"task_set" => set["name"], "task" => id, "answer" => first.answer})
        end
    }
  end

  @doc """
  The model a one-model measurement asked and its weights, as its report
  names them.
  """
  @spec model(t()) :: map()
  def model(%__MODULE__{plan: plan, weights: weights}) do
    model = hd(plan["arms"])["model"]
    %{"model" => model, "weights" => weights[model]}
  end

  @doc """
  Each measured model's weights, as its attempts saw them, or why the
  measurement cannot stand: a model whose weights changed between attempts.
  """
  @spec weights([struct()]) :: {:ok, map()} | {:error, String.t()}
  def weights(attempts) do
    attempts
    |> Enum.group_by(& &1.model, & &1.weights)
    |> Enum.reduce_while({:ok, %{}}, fn {model, seen}, {:ok, weights} ->
      case Enum.uniq(seen) do
        [one] -> {:cont, {:ok, Map.put(weights, model, one)}}
        _changed -> {:halt, {:error, "The weights of #{model} changed during the measurement"}}
      end
    end)
  end

  @doc """
  Arm `b` compared with arm `a` on `set`, from each case's solved attempts and
  attempts in each: the difference in solved attempts and whether it is within
  chance.
  """
  @spec compare(String.t(), {String.t(), map()}, {String.t(), map()}) :: map()
  def compare(set, {a, a_counts}, {b, b_counts}) do
    p = p_value(a_counts, b_counts)

    %{
      "task_set" => set,
      "arms" => [a, b],
      "difference" => solved_sum(b_counts) - solved_sum(a_counts),
      "p_value" => p,
      "within_chance" => p >= @level,
      "case_level" => case_level_compare(a_counts, b_counts)
    }
  end

  @doc """
  Case-clustered paired inference over independent task cases: collapses repeats within
  each case into one case pass rate before running a two-sided paired sign-flip
  permutation test and exact discordant-case McNemar test so repeated askings never
  inflate effective sample size.
  """
  @spec case_level_compare(map(), map()) :: map()
  def case_level_compare(a_counts, b_counts) do
    shared =
      a_counts
      |> Map.keys()
      |> Enum.filter(&Map.has_key?(b_counts, &1))
      |> Enum.sort()

    {a_rates, b_rates, improved, regressed, tied} =
      Enum.reduce(shared, {%{}, %{}, 0, 0, 0}, fn cid, {am, bm, imp, reg, tie} ->
        {sa, na} = Map.fetch!(a_counts, cid)
        {sb, nb} = Map.fetch!(b_counts, cid)
        ra = if na > 0, do: sa / na, else: 0.0
        rb = if nb > 0, do: sb / nb, else: 0.0

        {next_imp, next_reg, next_tie} =
          cond do
            rb > ra + 1.0e-12 -> {imp + 1, reg, tie}
            rb < ra - 1.0e-12 -> {imp, reg + 1, tie}
            true -> {imp, reg, tie + 1}
          end

        {Map.put(am, cid, [ra]), Map.put(bm, cid, [rb]), next_imp, next_reg, next_tie}
      end)

    perm =
      paired_permutation_test(a_rates, b_rates,
        rule: "pass_rate",
        direction: "higher_is_better"
      )

    n_cases = length(shared)

    %{
      "n_cases" => n_cases,
      "improved_cases" => improved,
      "regressed_cases" => regressed,
      "tied_cases" => tied,
      "baseline_rate" => perm["baseline_score"],
      "candidate_rate" => perm["candidate_score"],
      "delta_rate" => perm["delta"],
      "paired_test" => perm["paired_test"],
      "p_value" => perm["p_value"],
      "mcnemar_p_value" => exact_mcnemar_p_value(improved, regressed),
      "within_chance" => perm["within_chance"],
      "underpowered_for_005" => n_cases < 6
    }
  end

  @doc "Exact two-sided binomial (McNemar) p-value on discordant independent cases."
  @spec exact_mcnemar_p_value(non_neg_integer(), non_neg_integer()) :: float()
  def exact_mcnemar_p_value(improved, regressed) do
    n = improved + regressed

    if n <= 0 do
      1.0
    else
      k = min(improved, regressed)
      tail = Enum.reduce(0..k, 0, fn i, acc -> acc + n_choose_k(n, i) end) / :math.pow(2, n)
      min(1.0, 2.0 * tail)
    end
  end

  defp n_choose_k(n, k) when k < 0 or k > n, do: 0
  defp n_choose_k(_n, 0), do: 1
  defp n_choose_k(n, n), do: 1

  defp n_choose_k(n, k) do
    k = min(k, n - k)
    Enum.reduce(1..k, 1, fn i, acc -> div(acc * (n - k + i), i) end)
  end

  @doc """
  The Cochran-Mantel-Haenszel test of arms `a` and `b`, each case's solved
  attempts and attempts by case: how likely a difference at least this large
  is when the repeats alone make it.
  """
  @spec p_value(map(), map()) :: float()
  def p_value(a, b) do
    {deviation, variance} =
      Enum.reduce(a, {0.0, 0.0}, fn {key, {solved_a, n_a}}, {deviation, variance} ->
        {solved_b, n_b} = Map.fetch!(b, key)
        total = n_a + n_b
        solved = solved_a + solved_b

        {deviation + solved_b - n_b * solved / total,
         variance + n_a * n_b * solved * (total - solved) / (total * total * (total - 1))}
      end)

    if variance == 0 do
      # Every case came out the same in every attempt of both arms: no difference.
      1.0
    else
      # Two-sided, from the standard normal distribution: 2 (1 - Φ(z)) = erfc(z / √2).
      z = max(abs(deviation) - 0.5, 0.0) / :math.sqrt(variance)
      :math.erfc(z / :math.sqrt(2))
    end
  end

  @doc """
  Two-sided paired sign-flip permutation test on case-averaged continuous scores.

  Repeats within each case are averaged first (`d_i = mean(b_i) - mean(a_i)`) so
  correlated repeats never inflate sample size. Uses exact enumeration over all
  `2^n` sign flips when `n <= 14` and deterministic seeded Monte Carlo sign flips
  (`(extreme + 1) / (n_perm + 1)`) when `n > 14`.
  """
  @spec paired_permutation_test(
          %{String.t() => [number()]},
          %{String.t() => [number()]},
          keyword()
        ) :: map()
  def paired_permutation_test(a_by_case, b_by_case, opts \\ []) do
    rule = Keyword.get(opts, :rule, "brier")
    direction = Keyword.get(opts, :direction, "lower_is_better")
    seed = Keyword.get(opts, :seed, 20_261_130)
    n_perm = Keyword.get(opts, :n_perm, 10_000)

    shared =
      a_by_case
      |> Map.keys()
      |> Enum.filter(&Map.has_key?(b_by_case, &1))
      |> Enum.sort()

    {a_means, b_means, diffs} =
      Enum.reduce(shared, {[], [], []}, fn cid, {as, bs, ds} ->
        ma = mean_number(Map.fetch!(a_by_case, cid))
        mb = mean_number(Map.fetch!(b_by_case, cid))
        {[ma | as], [mb | bs], [mb - ma | ds]}
      end)

    n = length(diffs)
    base_avg = mean_number(a_means)
    cand_avg = mean_number(b_means)
    obs_delta = mean_number(diffs)
    {test_name, p_val} = sign_flip_p_value(diffs, n, abs(obs_delta), seed, n_perm)

    %{
      "rule" => rule,
      "direction" => direction,
      "baseline_score" => Float.round(base_avg, 6),
      "candidate_score" => Float.round(cand_avg, 6),
      "delta" => Float.round(obs_delta, 6),
      "paired_test" => test_name,
      "p_value" => p_val,
      "n_cases" => n,
      "within_chance" => p_val >= @level
    }
  end

  defp sign_flip_p_value(_diffs, 0, _obs_abs, _seed, _n_perm), do: {"exact_sign_flip", 1.0}

  defp sign_flip_p_value(_diffs, n, obs_abs, _seed, _n_perm) when obs_abs <= 1.0e-12 do
    name = if n <= 14, do: "exact_sign_flip", else: "seeded_sign_flip_permutation"
    {name, 1.0}
  end

  defp sign_flip_p_value(diffs, n, obs_abs, _seed, _n_perm) when n <= 14 do
    total = Bitwise.bsl(1, n)
    indexed = Enum.with_index(diffs)
    threshold = obs_abs - 1.0e-12
    extreme = Enum.count(0..(total - 1), &(abs(masked_sum(indexed, &1) / n) >= threshold))
    {"exact_sign_flip", extreme / total}
  end

  defp sign_flip_p_value(diffs, n, obs_abs, seed, n_perm) do
    threshold = obs_abs - 1.0e-12
    init = :rand.seed_s(:exsss, {seed, seed + 1, seed + 2})

    {extreme, _state} =
      Enum.reduce(1..n_perm, {0, init}, fn _step, {hits, state} ->
        {sum, next_state} = random_sign_sum(diffs, state)
        if abs(sum / n) >= threshold, do: {hits + 1, next_state}, else: {hits, next_state}
      end)

    {"seeded_sign_flip_permutation", (extreme + 1) / (n_perm + 1)}
  end

  defp masked_sum(indexed, mask) do
    Enum.reduce(indexed, 0.0, fn {d, i}, acc ->
      if Bitwise.band(mask, Bitwise.bsl(1, i)) != 0, do: acc + d, else: acc - d
    end)
  end

  defp random_sign_sum(diffs, state) do
    Enum.reduce(diffs, {0.0, state}, fn d, {acc, st} ->
      {bit, st2} = :rand.uniform_s(2, st)
      {if(bit == 1, do: acc + d, else: acc - d), st2}
    end)
  end

  @doc "A set's solved attempts and attempts, from each case's: its score."
  @spec score(map()) :: map()
  def score(counts) do
    solved = solved_sum(counts)
    attempts = counts |> Map.values() |> Enum.map(&elem(&1, 1)) |> Enum.sum()
    %{"solved" => solved, "attempts" => attempts, "score" => solved / attempts}
  end

  @doc "Writes `measured` as `file` in `dir`, as indented JSON."
  # `dir` is the step's own folder.
  # sobelow_skip ["Traversal.FileModule"]
  @spec write!(Path.t(), String.t(), map()) :: :ok
  def write!(dir, file, measured),
    do: File.write!(Path.join(dir, file), Jason.encode!(measured, pretty: true) <> "\n")

  @doc """
  A measurement's summary: the model, its weights, the settings, the number of
  tasks in each set, each arm's solved attempts on each set, the test and the
  comparisons between arms, and how many attempts at each task each arm solved.
  """
  @spec summary(map()) :: map()
  def summary(report) do
    arms = Map.keys(report["arms"])

    report
    |> Map.take(~w(model weights scorer settings tasks arms test comparisons conformance))
    |> Map.put(
      "results",
      Enum.map(report["results"], fn result ->
        Map.merge(
          Map.take(result, ~w(task_set task)),
          Map.new(arms, &{&1, result[&1]["solved"]})
        )
      end)
    )
  end

  @doc "Checks either a single-trace or an aggregate receipt supplied by the trace scorer."
  def valid_conformance?(receipt),
    do: valid_aggregate_conformance?(receipt) or valid_single_conformance?(receipt)

  @doc "Checks a multi-attempt aggregate trace conformance receipt."
  def valid_aggregate_conformance?(
        %{
          "rule" => "everystate-conform",
          "conforms" => conforms,
          "traces_conforming" => count,
          "traces_checked" => total
        } = r
      )
      when is_boolean(conforms) and is_integer(count) and is_integer(total) and total > 0 do
    map_size(r) == length(@aggregate_receipt_keys) and
      Map.keys(r) -- @aggregate_receipt_keys == [] and
      count >= 0 and count <= total and count == total == conforms
  end

  def valid_aggregate_conformance?(_receipt), do: false

  @doc "Checks a single-trace conformance receipt (never aggregate trace counts)."
  def valid_single_conformance?(%{"rule" => "everystate-conform", "conforms" => conforms} = r)
      when is_boolean(conforms) do
    expected_reward = if conforms, do: 1, else: 0

    Map.keys(r) -- @single_receipt_keys == [] and
      Map.get(r, "valid", conforms) === conforms and
      Map.get(r, "reward", expected_reward) == expected_reward and
      valid_status?(r, conforms) and
      valid_single_evidence?(r, conforms)
  end

  def valid_single_conformance?(_receipt), do: false

  defp valid_single_evidence?(r, conforms) do
    status = r["status"]

    valid_steps?(r["steps"], status) and
      valid_invariant?(r["violated_invariant"], conforms, status) and
      valid_failing_line?(r["failing_line"], conforms, status) and
      valid_error?(r["error"], conforms)
  end

  defp valid_error?(nil, _conforms), do: true
  defp valid_error?(error, false), do: is_binary(error)
  defp valid_error?(_error, _conforms), do: false

  defp valid_status?(receipt, conforms) do
    # A summarized receipt may omit both status and exit_code. When supplied,
    # both must be present and agree with conforms and with Everystate exit codes.
    case {conforms, Map.fetch(receipt, "status"), Map.fetch(receipt, "exit_code")} do
      {_, :error, :error} ->
        true

      {true, {:ok, "conforms"}, {:ok, 0}} ->
        true

      {false, {:ok, "invariant"}, {:ok, 12}} ->
        true

      {false, {:ok, "mismatch"}, {:ok, 20}} ->
        true

      {false, {:ok, "invalid"}, {:ok, -1}} ->
        true

      {false, {:ok, "error"}, {:ok, exit}} ->
        is_integer(exit) and exit not in [0, 12, 20, -1]

      _ ->
        false
    end
  end

  defp valid_steps?(nil, _status), do: true
  defp valid_steps?(_steps, "invalid"), do: false
  defp valid_steps?(steps, _status), do: is_integer(steps) and steps >= 0

  defp valid_invariant?(nil, _conforms, "invariant"), do: false
  defp valid_invariant?(nil, _conforms, _status), do: true

  defp valid_invariant?(invariant, false, status) when status in [nil, "invariant"] do
    is_binary(invariant) and Regex.match?(~r/\A[A-Za-z_][A-Za-z0-9_]*\z/, invariant)
  end

  defp valid_invariant?(_invariant, _conforms, _status), do: false

  defp valid_failing_line?(nil, _conforms, _status), do: true
  defp valid_failing_line?(_line, _conforms, "invalid"), do: false
  defp valid_failing_line?(line, false, _status), do: is_integer(line) and line > 0
  defp valid_failing_line?(_line, _conforms, _status), do: false

  @doc "Keeps local paths and quoted model output out of public verifier diagnostics."
  def public_conformance(%{"error" => error} = receipt) when is_binary(error) do
    line = receipt["failing_line"]
    invariant = receipt["violated_invariant"]

    cond do
      error in ["Empty trajectory reply", "Trace is empty", "Trace contains no observation rows"] ->
        receipt

      is_integer(line) and error == "non-conforming transition at line #{line}" ->
        receipt

      is_integer(line) and is_binary(invariant) and
          error == "invariant violated (#{invariant}) at line #{line}" ->
        receipt

      true ->
        Map.put(receipt, "error", "Invalid trace")
    end
  end

  def public_conformance(receipt), do: receipt

  @doc "A customer-facing line from a validated trace conformance receipt."
  def conformance_line(%{"traces_conforming" => count, "traces_checked" => total})
      when is_integer(count) and is_integer(total),
      do: "Trace conformance (everystate-conform): #{count} of #{total} traces conform."

  def conformance_line(receipt) when is_map(receipt) do
    verdict = conformance_verdict(receipt)
    location = conformance_location(receipt["failing_line"])
    count = conformance_steps(receipt["steps"])
    "Trace conformance (everystate-conform): #{verdict}#{location}#{count}."
  end

  defp conformance_verdict(%{"conforms" => true}), do: "conforms"

  defp conformance_verdict(%{"violated_invariant" => inv}) when is_binary(inv) and inv != "",
    do: "violated #{inv}"

  defp conformance_verdict(_receipt), do: "does not conform"

  defp conformance_location(line) when is_integer(line) and line > 0, do: " at line #{line}"
  defp conformance_location(_line), do: ""

  defp conformance_steps(1), do: " (1 step)"
  defp conformance_steps(n) when is_integer(n) and n >= 0, do: " (#{n} steps)"
  defp conformance_steps(_steps), do: ""

  @doc "The comparison of `arm` against `reference` on `set`."
  @spec comparison(map(), String.t(), String.t(), String.t()) :: map()
  def comparison(summary, set, reference, arm),
    do:
      Enum.find(
        summary["comparisons"],
        &(&1["task_set"] == set and &1["arms"] == [reference, arm])
      )

  @doc ~S|An arm's solved attempts on a set: "12 of 30 attempts (40.0%)".|
  @spec solved(map(), String.t(), String.t()) :: String.t()
  def solved(summary, arm, set) do
    %{"solved" => solved, "attempts" => attempts, "score" => score} = summary["arms"][arm][set]
    "#{solved} of #{attempts} attempts (#{percent(score)})"
  end

  @doc ~S|A comparison in a few words: "+9 attempts, more than chance (p = 0.008)".|
  @spec difference(map()) :: String.t()
  def difference(comparison),
    do: "#{change(comparison)}, #{verdict(comparison)} (#{p(comparison)})"

  @doc ~S|A comparison's change in solved attempts (or proper score delta): "+9 attempts", "+0.142 brier".|
  @spec change(map()) :: String.t()
  def change(%{"rule" => rule, "delta" => delta}) when is_binary(rule) and is_number(delta) do
    sign = if delta > 0, do: "+", else: ""
    "#{sign}#{:erlang.float_to_binary(delta / 1, decimals: 4)} #{rule}"
  end

  def change(%{"difference" => difference}) when difference > 0, do: "+" <> attempts(difference)
  def change(%{"difference" => difference}), do: attempts(difference)

  @doc ~S|A number of attempts: "1 attempt", "-3 attempts".|
  @spec attempts(integer()) :: String.t()
  def attempts(count) when abs(count) == 1, do: "#{count} attempt"
  def attempts(count), do: "#{count} attempts"

  @doc "Whether a comparison is within chance, in two or three words."
  @spec verdict(map()) :: String.t()
  def verdict(%{"within_chance" => true}), do: "within chance"
  def verdict(%{"within_chance" => false}), do: "more than chance"

  @doc ~S|A comparison's p value: "p = 0.412", or "p < 0.001".|
  @spec p(map()) :: String.t()
  def p(%{"p_value" => p}) when p < 0.001, do: "p < 0.001"
  def p(%{"p_value" => p}), do: "p = " <> :erlang.float_to_binary(p / 1, decimals: 3)

  @doc ~S|A share as a percentage: "40.0%".|
  @spec percent(number()) :: String.t()
  def percent(share), do: :erlang.float_to_binary(share * 100.0, decimals: 1) <> "%"

  defp counts(tries, arm, set) do
    Map.new(set["cases"], fn id ->
      tried = tries[{arm, set["name"], id}]
      {id, {Enum.count(tried, &(&1.outcome == :passed)), length(tried)}}
    end)
  end

  defp rewards_by_case(tries, arm, set) do
    Map.new(set["cases"], fn id ->
      tried = tries[{arm, set["name"], id}]
      {id, Enum.map(tried, &(&1.score || 0.0))}
    end)
  end

  defp proper_score_summary(counts, rewards, scorer) do
    all_rewards = rewards |> Map.values() |> List.flatten()
    mean_reward = mean_number(all_rewards)
    proper_values = Enum.flat_map(all_rewards, &reward_to_proper(&1, scorer))

    counts
    |> score()
    |> Map.merge(%{
      "score" => Float.round(mean_reward, 6),
      "mean_reward" => Float.round(mean_reward, 6),
      "mean_proper_score" =>
        if(proper_values == [], do: nil, else: Float.round(mean_number(proper_values), 6))
    })
  end

  defp compare_proper(set, {a, a_rewards}, {b, b_rewards}, "brier") do
    a_brier = Map.new(a_rewards, fn {k, rs} -> {k, Enum.map(rs, &(1.0 - &1))} end)
    b_brier = Map.new(b_rewards, fn {k, rs} -> {k, Enum.map(rs, &(1.0 - &1))} end)
    stats = paired_permutation_test(a_brier, b_brier, rule: "brier", direction: "lower_is_better")

    Map.merge(stats, %{
      "task_set" => set,
      "arms" => [a, b],
      "difference" => Float.round(-stats["delta"], 6)
    })
  end

  defp compare_proper(set, {a, a_rewards}, {b, b_rewards}, "crps") do
    all_positive? =
      Enum.all?(Map.values(a_rewards) ++ Map.values(b_rewards), fn rs ->
        Enum.all?(rs, &(&1 > 0.0))
      end)

    stats =
      if all_positive? do
        a_crps = Map.new(a_rewards, fn {k, rs} -> {k, Enum.map(rs, &(1.0 / &1 - 1.0))} end)
        b_crps = Map.new(b_rewards, fn {k, rs} -> {k, Enum.map(rs, &(1.0 / &1 - 1.0))} end)
        paired_permutation_test(a_crps, b_crps, rule: "crps", direction: "lower_is_better")
      else
        paired_permutation_test(a_rewards, b_rewards,
          rule: "crps_reward",
          direction: "higher_is_better"
        )
      end

    diff = if stats["direction"] == "lower_is_better", do: -stats["delta"], else: stats["delta"]

    Map.merge(stats, %{
      "task_set" => set,
      "arms" => [a, b],
      "difference" => Float.round(diff, 6)
    })
  end

  defp reward_to_proper(reward, "brier"), do: [1.0 - reward]
  defp reward_to_proper(reward, "crps") when reward > 0.0, do: [1.0 / reward - 1.0]
  defp reward_to_proper(_reward, "crps"), do: []

  defp mean_number([]), do: 0.0
  defp mean_number(values), do: Enum.sum(values) / length(values)

  defp solved_sum(counts), do: counts |> Map.values() |> Enum.map(&elem(&1, 0)) |> Enum.sum()

  defp pairs([]), do: []
  defp pairs([first | rest]), do: Enum.map(rest, &{first, &1}) ++ pairs(rest)

  defp served_runner, do: @tool |> Uv.environment() |> Path.join("served.py")

  defp sha256(content), do: :sha256 |> :crypto.hash(content) |> Base.encode16(case: :lower)

  @doc false
  def digest_map(map), do: digest(map)

  # The sha256 of a map as JSON with its keys in order at every level, so the
  # same inputs or settings always give the same digest.
  defp digest(map), do: map |> ordered() |> Jason.encode!() |> sha256()

  defp ordered(map) when is_map(map),
    do:
      map
      |> Enum.sort()
      |> Enum.map(fn {key, value} -> {key, ordered(value)} end)
      |> Jason.OrderedObject.new()

  defp ordered(list) when is_list(list), do: Enum.map(list, &ordered/1)
  defp ordered(value), do: value
end
