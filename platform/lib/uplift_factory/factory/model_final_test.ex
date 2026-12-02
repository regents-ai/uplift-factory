defmodule UpliftFactory.Factory.ModelFinalTest do
  @moduledoc """
  A model job's final test, once its training has run
  (`UpliftFactory.Factory.Training`): the trained model, as Ollama serves it on
  this machine, on the held-out cases alone, which training never saw, each
  case asked the agreed number of times, one attempt at a time, through
  Verifiers with the same harness and settings as the baseline
  (`UpliftFactory.Factory.Measurement`). It is priced as the candidate model
  it was trained from. It needs no key and costs nothing; the tool reaches
  only this machine's own addresses.

  The attempts must observe the model name and weight digest recorded by
  training. If that evidence is missing or differs, the job fails before
  producing a before-and-after report.

  The trained model is compared with the candidate as the baseline measured it
  before training (`UpliftFactory.Factory.ModelBaseline`), case by case, by
  the same Cochran-Mantel-Haenszel test. The training question's verdict
  (`verdict/3`): inconclusive when the difference is within chance, improved
  when it is not and the trained model's share of solved attempts rose by at
  least the agreed training bar, and not improved otherwise. The replacement
  question: the bar is met when the trained model solves at least the agreed
  share of the held-out attempts.

  The step's summary keeps the trained model's score and the candidate's
  before it, the comparison, how many attempts at each case each solved, the
  cases solved fewer times after training (`regressions`), the verdict, the
  gain and both bars; `trained.json` keeps every reply, and each attempt's
  folder every message. Then it writes the customer's before-and-after
  report, `report.md`, in plain words, with no path of this machine: what was
  agreed, what ran, what trained, on what and for how long, each held-out
  case before and after, how sure the difference is, both answers, the
  adapter with its sha256, and its limits, among them that this was a small
  local run on a Mac, not a GPU run with prime-rl. Once it has run, the job is
  `reported`.
  """

  @behaviour UpliftFactory.Factory.Measuring

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory
  alias UpliftFactory.Factory.{FinalTest, Measurement, ModelBaseline, Workspace}

  @measured "trained.json"
  @report "report.md"
  @arm "trained"

  @impl true
  def tool, do: Measurement.tool()

  # The held-out cases, relative to the workspace, the trained model, the
  # candidate it was trained from, the repeats and Ollama's address.
  @impl true
  def inputs(job) do
    %{steps: steps} = Ash.load!(job, :steps, actor: %System{})
    training = Enum.find(steps, &(&1.kind in [:training, :training_gpu]))
    success = job.model_success

    %{
      "held_out" => Path.join(Workspace.intake(job.id, "held-out"), "cases"),
      "trained" => training.summary["served"]["model"],
      "candidate" => success.candidate_model,
      "repeats" => success.repeats,
      "ollama" => Application.fetch_env!(:uplift_factory, :factory_ollama)[:address]
    }
  end

  @impl true
  def design(inputs) do
    %{
      "runner" => "measure.py",
      "ollama" => inputs["ollama"],
      "repeats" => inputs["repeats"],
      "sets" => [Measurement.tasks(ModelBaseline.set(), inputs["held_out"])],
      "arms" => [Measurement.arm(@arm, inputs["trained"], priced_as: inputs["candidate"])]
    }
  end

  @impl true
  def report(dir, job, measurement) do
    training = training_step(job)
    baseline_summary = step(job, :model_baseline).summary
    source = baseline_summary["model_source"]["source"]

    baseline_digest =
      get_in(baseline_summary, ["models", "candidate", "weights"]) ||
        get_in(baseline_summary, ["model_source", "served", "weights"])

    trained_from = training.summary["weights"]
    observed = Measurement.model(measurement)

    with true <- is_map(source) and source == trained_from,
         {:ok, _digest} <-
           verify_observed_weights(observed, training.summary["served"], baseline_digest) do
      write_report(dir, job, measurement, observed, training)
    else
      false -> {:error, "Training did not use the model source recorded by the baseline"}
      {:error, reason} -> {:error, reason}
    end
  end

  defp verify_observed_weights(
         %{"model" => model, "weights" => "sha256:" <> hex = digest},
         %{"model" => model, "weights" => digest},
         baseline_digest
       )
       when byte_size(hex) == 64 do
    if is_binary(baseline_digest) and digest == baseline_digest do
      {:error, "The trained model digest is identical to the baseline weights (zero-delta merge)"}
    else
      {:ok, digest}
    end
  end

  defp verify_observed_weights(_observed, _served, _baseline_digest) do
    {:error, "The final test did not observe the model weights recorded by training"}
  end

  # `dir` is the step's own folder, built from the project's checked name and ids.
  # sobelow_skip ["Traversal.FileModule"]
  defp write_report(dir, job, measurement, observed, training) do
    measured = measurement |> Measurement.measured() |> Map.merge(observed)
    Measurement.write!(dir, @measured, measured)

    success = job.model_success
    baseline = step(job, :model_baseline).summary
    summary = Measurement.summary(measured)
    before = solved_by_case(baseline["results"], "candidate")
    after_training = solved_by_case(summary["results"], @arm)

    comparison =
      Measurement.compare(
        ModelBaseline.set(),
        {"candidate", counts(before, success.repeats)},
        {@arm, counts(after_training, success.repeats)}
      )

    before_score = baseline["arms"]["candidate"][ModelBaseline.set()]
    score = summary["arms"][@arm][ModelBaseline.set()]
    gain = score["score"] - before_score["score"]

    summary =
      Map.merge(summary, %{
        "before" => before_score,
        "comparisons" => [comparison],
        "results" => Enum.map(summary["results"], &Map.put(&1, "before", before[&1["task"]])),
        "regressions" => for({id, solved} <- after_training, solved < before[id], do: id),
        "gain" => gain,
        "training_bar" => success.training_bar,
        "verdict" => verdict(comparison, gain, success.training_bar),
        "replacement_bar" => success.replacement_bar,
        "replacement_met" => score["score"] >= success.replacement_bar
      })

    File.write!(Path.join(dir, @report), markdown(job, summary, training))
    {:ok, summary, @report}
  end

  @impl true
  def finish(job), do: Factory.finish_model_final_test!(job, actor: %System{})

  @doc """
  The training question's verdict from the trained model's `comparison` with
  the candidate before training and its `gain` in the share of held-out
  attempts solved, by the agreed `training_bar`: `"inconclusive"` within
  chance, `"improved"` beyond chance with a gain of at least the bar, and
  `"not_improved"` otherwise.
  """
  @spec verdict(map(), float(), float()) :: String.t()
  def verdict(%{"within_chance" => true}, _gain, _training_bar), do: "inconclusive"
  def verdict(_comparison, gain, training_bar) when gain >= training_bar, do: "improved"
  def verdict(_comparison, _gain, _training_bar), do: "not_improved"

  @doc ~S|The trained model's solved held-out attempts: "30 of 33 attempts (90.9%)".|
  @spec solved(map()) :: String.t()
  def solved(summary), do: Measurement.solved(summary, @arm, ModelBaseline.set())

  @doc ~S|The candidate's solved held-out attempts before training: "29 of 33 attempts (87.9%)".|
  @spec before(map()) :: String.t()
  def before(%{"before" => %{"solved" => solved, "attempts" => attempts, "score" => score}}),
    do: "#{solved} of #{attempts} attempts (#{percent(score)})"

  @doc "The trained model compared with the candidate before training."
  @spec comparison(map()) :: map()
  def comparison(%{"comparisons" => [comparison]}), do: comparison

  defp step(job, kind), do: Enum.find(job.steps, &(&1.kind == kind))

  defp training_step(job), do: Enum.find(job.steps, &(&1.kind in [:training, :training_gpu]))

  defp solved_by_case(results, arm), do: Map.new(results, &{&1["task"], &1[arm]})

  defp counts(solved, repeats), do: Map.new(solved, fn {id, count} -> {id, {count, repeats}} end)

  # The customer's report, in plain words: no path of this machine.
  defp markdown(%{project: project, model_success: success} = job, final, training) do
    %{training_approval: approval} = job
    run = training.summary
    held_out = length(success.held_out_cases)
    baseline = step(job, :model_baseline).summary

    """
    # #{project.title}

    Before-and-after report on your model, #{Calendar.strftime(DateTime.utc_now(), "%Y-%m-%d")}.

    ## Agreement

    What success means, as agreed by #{success.agreed_by} on #{Calendar.strftime(success.agreed_at, "%Y-%m-%d")}, before anything ran:

    > #{success.statement}

    - Your #{length(success.training_cases) + held_out} cases were split once, by a fixed shuffle anyone can repeat, into #{length(success.training_cases)} training cases and #{held_out} held-out cases. Only the training cases were used to train; the held-out cases were kept apart to measure the model before and after.
    - Each held-out case was asked #{times(success.repeats)} before training and as many after, as the model's answers vary from one asking to the next.
    - Training: after training, #{success.candidate_model} solves at least #{percent(success.training_bar)} more of the held-out attempts than it did before, by more than chance.
    - Replacement: the trained model solves at least #{percent(success.replacement_bar)} of the held-out attempts, enough to replace #{success.reference_model}.

    ## What ran

    1. Checks. Your cases were checked, then found fit to train and measure a small model on.
    2. Starting point. The original model was loaded from the pinned weights and solved #{ModelBaseline.measured(baseline, "candidate")} at the held-out cases.
    3. Training. #{trained(run, approval)}
    4. Final test. The trained model on the #{held_out} held-out cases, which training never saw.

    Every test ran on our own machine, through Prime Intellect's Verifiers #{Measurement.tool().version}, with the same settings before and after training. No hosted model was asked.

    ## Results

    #{results(final, success.repeats)}

    #{regressed(final["regressions"])}

    ## Confidence

    #{confidence(comparison(final))}

    ## Verdict

    **#{FinalTest.verdict_words(final["verdict"])}.** #{reading(final, success)}

    #{replacement(final, success, baseline)}

    ## Adapter

    #{adapter(run)}

    ## Limits

    - #{training_limit(run)}
    - #{headroom(final["before"])}
    - The training answers hold the answer alone, with the model's thinking off; the model was measured, before and after, with its thinking on.
    - These results speak to these #{held_out} held-out cases and this model only; other work can differ.
    - The model's answers vary from one asking to the next, so asking again gives somewhat different numbers.
    - This is a Techtree-run evaluation, not an independent audit.

    ## Next steps

    #{next_steps(final)}

    ## Versions

    - Trained with #{versions(run["versions"])}, on #{run["machine"]["chip"]} with #{run["machine"]["memory_gib"]} GB of memory.
    - Measured with Verifiers #{Measurement.tool().version}: the model's own sampling (temperature #{final["settings"]["temperature"]}, top p #{final["settings"]["top_p"]}), at most #{final["settings"]["max_tokens"]} tokens per reply, the model's thinking on.
    - Baseline and training used the same source tensor file, #{run["weights"]["files"]["model.safetensors"]}.
    - Ollama's manifest digests for the original model and the trained model are #{baseline["models"]["candidate"]["weights"]} and #{final["weights"]}.
    """
  end

  defp trained(run, approval) do
    %{"lora" => lora, "seconds" => seconds, "losses" => losses} = run

    loss_sentence =
      case losses do
        [first | _rest] ->
          " Its training loss went from #{loss(first)} at the first step to #{loss(List.last(losses))} at the last."

        [] ->
          ""
      end

    colab_sentence =
      case run do
        %{"backend" => "colab", "colab" => %{"gpu" => gpu, "compute_units_used" => cu}} ->
          " Run via prime-rl #{run["prime_rl"]["release"]} (#{run["mode"]}) on Colab #{gpu} (#{if cu, do: "#{cu} CU", else: "unmeasured CU"})."

        _local ->
          ""
      end

    "Approved by #{approval.approved_by} on #{Calendar.strftime(approval.approved_at, "%Y-%m-%d")}. " <>
      "A LoRA adapter (rank #{lora["rank"]}, alpha #{trim(lora["alpha"])}) was trained on the same source weights as the baseline, `#{run["weights"]["repository"]}`, " <>
      "with the #{run["cases"]} training cases: #{run["steps"]} steps of #{run["batch_size"]} cases each, #{run["rows"]} in all, about #{trim(Float.round(run["passes"], 1))} passes over the cases, " <>
      "at a learning rate of #{rate(run["optimizer"]["learning_rate"])}. Training took #{seconds(seconds["train"])}, and #{seconds(seconds["total"])} with loading the model and serving the trained one." <>
      loss_sentence <> colab_sentence
  end

  defp training_limit(%{"backend" => "managed_colab_peft"} = run),
    do:
      "Training used PEFT on #{run["machine"]["chip"]}. Trials were selected on validation rows withheld from fitting, drawn solely from the training split. The search stopped at #{run["stop_reason"]}. Its accounted cost was #{run["accounted_cents"]} cents against a #{run["cap_cents"]}-cent cap."

  defp training_limit(%{"backend" => "colab", "machine" => %{"chip" => chip}}),
    do:
      "This run trained with Prime Intellect's prime-rl on an ephemeral Colab #{chip} GPU; longer schedules or different hyperparameters can give a different result."

  defp training_limit(_run),
    do:
      "This was a small local training run on a Mac's own GPU, with Hugging Face's TRL and PEFT, to show the whole line working. It was not a GPU run with Prime Intellect's prime-rl, which a full training run uses; a longer run on other hardware can give a different result."

  # Each held-out case, solved before and after training, with the totals.
  defp results(final, repeats) do
    rows =
      final["results"]
      |> Enum.sort_by(& &1["task"])
      |> Enum.map_join("\n", fn result ->
        "| #{result["task"]} | #{result["before"]} of #{repeats} | #{result[@arm]} of #{repeats} | #{signed(result[@arm] - result["before"])} |"
      end)

    """
    Attempts solved at each held-out case:

    | Case | Before | After | Change |
    | --- | --- | --- | --- |
    #{rows}
    | All | #{totals(final["before"])} | #{totals(final["arms"][@arm][ModelBaseline.set()])} | #{signed(comparison(final)["difference"])} |\
    """
  end

  defp totals(%{"solved" => solved, "attempts" => attempts, "score" => score}),
    do: "#{solved} of #{attempts} (#{percent(score)})"

  defp regressed([]),
    do: "Regressions: none; no held-out case was solved less often than before training."

  defp regressed(regressions),
    do:
      "Regressions, the held-out cases solved less often than before training: #{Enum.join(Enum.sort(regressions), ", ")}."

  defp confidence(%{"difference" => 0}),
    do:
      "The model solved as many held-out attempts after training as before, so there is no difference to weigh."

  defp confidence(comparison) do
    "If training had changed nothing, a difference of #{count(abs(comparison["difference"]), "attempt", "attempts")} or more, either way, " <>
      "would turn up by chance #{chance(comparison["p_value"])} times. The agreed line is #{in_100(Measurement.level())} in 100: " <>
      if(comparison["within_chance"],
        do: "this difference is within chance.",
        else: "this difference is beyond chance."
      ) <>
      " (The chance test compares before and after case by case: a Cochran-Mantel-Haenszel test.)"
  end

  defp reading(%{"verdict" => "inconclusive", "comparisons" => [%{"difference" => 0}]}, _success),
    do:
      "The trained model solved as many attempts at the held-out cases as before training: " <>
        "these cases cannot tell it from the model before training."

  defp reading(%{"verdict" => "inconclusive"} = final, _success),
    do:
      "The trained model #{moved(comparison(final)["difference"])} at the held-out cases than before training, but a difference that size is within what asking again alone produces: " <>
        "these cases cannot tell it from the model before training."

  defp reading(%{"verdict" => "improved", "gain" => gain} = final, success),
    do:
      "The trained model #{moved(comparison(final)["difference"])} at the held-out cases than before training, more than asking again alone produces: " <>
        "#{percent(gain)} more of the attempts, meeting the agreed #{percent(success.training_bar)} more."

  defp reading(%{"verdict" => "not_improved", "gain" => gain} = final, success)
       when gain > 0,
       do:
         "The trained model #{moved(comparison(final)["difference"])} at the held-out cases than before training, more than asking again alone produces, " <>
           "but #{percent(gain)} more of the attempts falls short of the agreed #{percent(success.training_bar)} more."

  defp reading(%{"verdict" => "not_improved"} = final, _success),
    do:
      "The trained model #{moved(comparison(final)["difference"])} at the held-out cases than before training, more than asking again alone produces: " <>
        "training made it worse at this work."

  defp replacement(final, success, baseline) do
    verdict = if final["replacement_met"], do: "meets", else: "does not meet"

    "The trained model #{verdict} the replacement bar of #{percent(success.replacement_bar)}: it solved #{solved(final)} at the held-out cases. " <>
      reference(baseline, success.reference_model)
  end

  defp reference(%{"models" => %{"reference" => %{"not_measured" => _reason}}}, reference),
    do: "#{reference} was not measured on our machine, so the two are not compared."

  defp reference(baseline, reference),
    do:
      "Before training, #{reference} solved #{ModelBaseline.measured(baseline, "reference")} at the same cases."

  defp adapter(%{"adapter" => adapter, "weights" => weights}) do
    files =
      adapter["files"]
      |> Enum.sort()
      |> Enum.map_join("\n", fn {name, file} ->
        "| #{name} | #{file["size_bytes"]} | #{file["sha256"]} |"
      end)

    """
    The trained adapter is the deliverable: it goes on `#{weights["repository"]}` at revision #{weights["revision"]}, the weights it was trained on.

    | File | Bytes | sha256 |
    | --- | --- | --- |
    #{files}\
    """
  end

  defp headroom(%{"solved" => attempts, "attempts" => attempts}),
    do:
      "Before training, the model already solved all #{attempts} held-out attempts, so these cases leave training no room to show a gain."

  defp headroom(%{"solved" => solved, "attempts" => attempts}),
    do:
      "Before training, the model already solved #{solved} of the #{attempts} held-out attempts, so training could add at most #{count(attempts - solved, "attempt", "attempts")}."

  defp next_steps(%{"verdict" => "improved"}),
    do:
      "The trained model did better than before by the agreed margin and by more than chance on these cases. " <>
        "To see whether it holds on other work, measure it on fresh cases in a new job."

  defp next_steps(%{
         "verdict" => "inconclusive",
         "before" => %{"solved" => all, "attempts" => all}
       }),
       do:
         "The model already solved every held-out attempt before training. " <>
           "To see what training adds, a new job needs cases the model does not already solve."

  defp next_steps(%{"verdict" => "inconclusive"}),
    do:
      "For a clearer answer, a new job with more cases, or more repeats, can tell a smaller difference from chance; a longer training run may also move the model further."

  defp next_steps(%{"verdict" => "not_improved"}),
    do:
      "Training again, longer, at another learning rate or with more training cases, is a new job, measured the same way on its own held-out cases."

  defp moved(difference) when difference > 0,
    do: "solved #{count(difference, "attempt", "attempts")} more"

  defp moved(difference), do: "solved #{count(-difference, "attempt", "attempts")} fewer"

  defp versions(%{"prime-rl" => release}), do: "Prime Intellect prime-rl #{release}"

  defp versions(versions) do
    [
      {"Hugging Face TRL", "trl"},
      {"PEFT", "peft"},
      {"Transformers", "transformers"},
      {"Accelerate", "accelerate"},
      {"Datasets", "datasets"},
      {"PyTorch", "torch"}
    ]
    |> Enum.filter(fn {_name, package} -> Map.has_key?(versions, package) end)
    |> Enum.map_join(", ", fn {name, package} -> "#{name} #{versions[package]}" end)
  end

  defp seconds(seconds) when seconds < 120, do: "#{round(seconds)} seconds"
  defp seconds(seconds), do: "#{Float.round(seconds / 60, 1)} minutes"

  defp rate(rate), do: :erlang.float_to_binary(rate / 1, [{:decimals, 12}, :compact])

  defp loss(%{"loss" => loss}), do: :erlang.float_to_binary(loss / 1, decimals: 4)

  defp trim(number) when is_float(number),
    do: number |> Float.to_string() |> String.trim_trailing(".0")

  defp trim(number), do: Integer.to_string(number)

  defp chance(p) when p < 0.001, do: "fewer than 1 in 1,000"
  defp chance(p), do: "about #{in_100(p)} in 100"

  defp in_100(share),
    do: (share * 100.0) |> :erlang.float_to_binary(decimals: 1) |> String.trim_trailing(".0")

  defp signed(difference) when difference > 0, do: "+#{difference}"
  defp signed(difference), do: Integer.to_string(difference)

  defp count(1, one, _many), do: "1 #{one}"
  defp count(count, _one, many), do: "#{count} #{many}"

  defp times(1), do: "once"
  defp times(count), do: "#{count} times"

  defp percent(share), do: Measurement.percent(share)
end
