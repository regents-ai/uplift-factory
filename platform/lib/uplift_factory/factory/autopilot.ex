defmodule UpliftFactory.Factory.Autopilot do
  @moduledoc """
  Invariant-gated automation worker for jobs carrying `runbook.mode == :auto`.

  Runs on Oban's `:factory` queue whenever `Job.Notices` observes an auto-mode
  job entering a gate (`:awaiting_review`, `:awaiting_training_approval`, or
  `:reported`). Advances only when deterministic safety contracts hold; any
  violation records `escalation_reason` on the job instead of shipping or
  burning compute.
  """

  use Oban.Worker,
    queue: :factory,
    max_attempts: 3,
    unique: [period: 120, keys: [:job_id, :state], states: [:available, :scheduled, :retryable]]

  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  alias UpliftFactory.Factory.{
    Forecasting,
    Measurement,
    OrderBridge,
    SpecializationVerification,
    SpendJournal
  }

  @training_gpu_limit_ms :timer.hours(4)

  @doc "True when `job` has an active `:auto` runbook with no open escalation."
  @spec auto?(struct()) :: boolean()
  def auto?(%{runbook: %{mode: :auto}, escalation_reason: nil}), do: true
  def auto?(_job), do: false

  @doc """
  Checks hard invariants before auto-approving a model job's Colab GPU training.
  Requires `job` loaded with `[:project, :steps]` and `project` loaded with
  `:committed_cents`.
  """
  @spec may_approve_training?(struct()) :: {:ok, map()} | {:escalate, String.t()}
  def may_approve_training?(%{runbook: %{mode: :auto} = rb, project: project} = job) do
    estimate = SpendJournal.colab_estimate(rb.default_gpu, @training_gpu_limit_ms)
    remaining = Decimal.sub(Decimal.new(project.spend_cap_cents), project.committed_cents)
    plan_step = Enum.find(job.steps, &(&1.kind == :training_plan))

    cond do
      not valid_training_plan?(plan_step, rb.default_training_mode) ->
        {:escalate, "Training plan missing or invalid; operator approval required"}

      Decimal.gt?(estimate, Decimal.new(rb.max_gpu_cents)) ->
        {:escalate,
         "GPU training estimate (#{Decimal.to_string(estimate)}c) exceeds runbook max_gpu_cents (#{rb.max_gpu_cents}c)"}

      Decimal.lt?(remaining, estimate) ->
        {:escalate,
         "Remaining project spend cap (#{Decimal.to_string(remaining)}c) does not cover GPU training estimate (#{Decimal.to_string(estimate)}c)"}

      true ->
        {:ok,
         %{
           learning_rate: rb.default_learning_rate,
           backend: :colab,
           gpu: rb.default_gpu,
           mode: rb.default_training_mode,
           approved_by: "runbook:auto"
         }}
    end
  end

  def may_approve_training?(_job), do: {:escalate, "Job runbook is not in :auto mode"}

  defp valid_training_plan?(%{summary: %{} = summary}, mode) do
    not Map.has_key?(summary, "error") and
      get_in(summary, ["settings", "valid"]) == true and
      (mode != :rl or get_in(summary, ["rl_settings", "valid"]) == true)
  end

  defp valid_training_plan?(_plan_step, _mode), do: false

  @doc """
  Checks hard delivery invariants for a `:reported` job before `OrderBridge`
  uploads a customer package. Requires `job` loaded with `[:project, :steps]`.

  Every eligible delivery passes through the decoupled `SpecializationVerification`
  zero-tolerance single-flaw hard veto gate.
  """
  @spec may_deliver?(struct()) :: {:ok, :deliver} | {:hold, :manual} | {:escalate, String.t()}
  def may_deliver?(job) do
    case check_delivery_eligibility(job) do
      {:ok, :deliver} -> independent_auditor_gate(job)
      other -> other
    end
  end

  defp independent_auditor_gate(job) do
    case SpecializationVerification.audit_job(job) do
      {:ok, _doc} ->
        {:ok, :deliver}

      {:veto, doc} ->
        count = get_in(doc, ["flaw_gate", "flaw_count"]) || 1
        reason = get_in(doc, ["auditor", "veto_reason"]) || "single-flaw gate rejected run"
        {:escalate, "Independent auditor hard veto (#{count} flaw(s)): #{reason}"}
    end
  end

  defp check_delivery_eligibility(%{escalation_reason: reason}) when is_binary(reason),
    do: {:escalate, reason}

  defp check_delivery_eligibility(
         %{
           state: :reported,
           project: %{kind: kind},
           runbook: %{managed_offer: offer, manual_started_at: %DateTime{}}
         } = job
       )
       when is_binary(offer) and kind in [:eval, :environment, :model, :forecasting, :model_climb] do
    expected = %{
      eval: [:eval_baseline, :agent_bench, :trace_autofa],
      environment: [:soundness, :environment_baseline],
      model: [:model_final_test, :codebase_rl],
      forecasting: [:forecast_eval],
      model_climb: [:model_climb_local, :model_climb_gpu]
    }

    if Enum.any?(
         job.steps,
         &(&1.kind in Map.fetch!(expected, kind) and not is_nil(&1.finished_at) and
             is_map(&1.summary) and not Map.has_key?(&1.summary, "error"))
       ),
       do: {:ok, :deliver},
       else: {:escalate, "The managed order has no completed lane report."}
  end

  defp check_delivery_eligibility(
         %{
           state: :reported,
           project: %{kind: :skill},
           runbook: %{manual_started_at: %DateTime{}, auto_deliver: false}
         } = job
       ) do
    if completed_pilot_report?(job.steps),
      do: {:ok, :deliver},
      else: {:escalate, "The pilot has no completed report to stage."}
  end

  defp check_delivery_eligibility(
         %{
           state: :reported,
           project: %{kind: :skill},
           runbook: %{auto_deliver: true, skills_pilot_success: statement}
         } = job
       )
       when is_binary(statement) do
    if completed_pilot_report?(job.steps),
      do: {:ok, :deliver},
      else: {:escalate, "Skills pilot has no completed report"}
  end

  defp check_delivery_eligibility(
         %{
           state: :reported,
           project: %{kind: kind},
           runbook: %{manual_started_at: %DateTime{}, auto_deliver: false}
         } = job
       )
       when kind in [:eval, :environment, :model, :forecasting, :model_climb],
       do: check_line_delivery(kind, job.steps)

  defp check_delivery_eligibility(%{runbook: %{auto_deliver: true}, project: %{kind: kind}} = job) do
    check_line_delivery(kind, job.steps)
  end

  defp check_delivery_eligibility(_job), do: {:hold, :manual}

  @doc "Whether a pilot has a completed diagnostic or held-out comparison."
  def completed_pilot_report?(steps) do
    Enum.any?(steps, fn
      %{kind: :final_test, finished_at: %DateTime{}, summary: %{"verdict" => v}} ->
        v in ["improved", "not_improved", "inconclusive"]

      %{kind: :baseline, finished_at: %DateTime{}, summary: %{"qualification" => receipt}} ->
        UpliftFactory.Factory.Baseline.saturated?(receipt)

      _other ->
        false
    end)
  end

  @impl Oban.Worker
  def perform(%Oban.Job{args: %{"job_id" => job_id}}) do
    actor = %System{}

    case Factory.get_job(job_id, load: [:steps, project: :committed_cents], actor: actor) do
      {:ok, job} -> evaluate(job, actor)
      {:error, _not_found} -> :ok
    end
  end

  defp evaluate(
         %{state: :awaiting_success, runbook: %{managed_offer: "models-pilot-v3"}} = job,
         actor
       ) do
    qualified = Enum.any?(job.steps, &(&1.kind == :qualify and &1.summary["fit"] == true))

    with true <- qualified,
         {:ok, tier} <- UpliftFactory.Factory.ManagedModels.terms(job.runbook.model_tier) do
      terms =
        tier
        |> Map.take([
          :candidate_model,
          :candidate_weights,
          :reference_model,
          :training_bar,
          :replacement_bar
        ])
        |> Map.merge(%{
          statement: job.runbook.order_success,
          held_out: 1 / 3,
          repeats: 3,
          agreed_by: "Founder confirmed paid order"
        })

      advanced(Factory.agree_model(job, terms, actor: actor))
    else
      _ -> advanced(Factory.fail_job(job, actor: actor))
    end
  end

  defp evaluate(
         %{state: :awaiting_training_approval, runbook: %{managed_offer: "models-pilot-v3"}} = job,
         actor
       ) do
    with {:ok, tier} <- UpliftFactory.Factory.ManagedModels.terms(job.runbook.model_tier),
         %{summary: %{"model_source" => %{"source" => source}}} <-
           Enum.find(job.steps, &(&1.kind == :model_baseline)),
         true <-
           source["revision"] == tier.revision and source["repository"] == tier.candidate_weights do
      advanced(
        Factory.approve_training(
          job,
          %{
            learning_rate: job.runbook.default_learning_rate,
            backend: :colab,
            gpu: tier.gpu,
            mode: :sft,
            approved_by: "Founder confirmed paid order"
          },
          actor: actor
        )
      )
    else
      _ -> advanced(Factory.fail_job(job, actor: actor))
    end
  end

  defp evaluate(
         %{
           state: :awaiting_success,
           runbook: %{managed_offer: offer, manual_started_at: %DateTime{}},
           project: %{kind: kind}
         } = job,
         actor
       )
       when is_binary(offer) and kind in [:eval, :environment, :forecasting] do
    search = Enum.find(job.steps, &(&1.kind == :managed_search and &1.finished_at))

    result =
      if search,
        do: managed_agreement(job, search, actor),
        else: Factory.start_managed_search(job, actor: actor)

    advanced(result)
  end

  defp evaluate(%{state: :awaiting_tasks, runbook: %{managed_offer: offer}} = job, actor)
       when is_binary(offer) do
    if UpliftFactory.Factory.ManagedOrder.environment_offer?(offer) do
      search = Enum.find(job.steps, &(&1.kind == :managed_search))

      if Enum.any?(job.steps, &(&1.kind in [:task_check, :soundness])) do
        advanced(Factory.fail_job(job, actor: actor))
      else
        path =
          Path.join([
            job.project.workspace,
            UpliftFactory.Factory.Step.Run.folder(search),
            "tasks"
          ])

        advanced(Factory.supply_tasks(job, path, actor: actor))
      end
    else
      :ok
    end
  end

  defp evaluate(
         %{
           state: :awaiting_success,
           escalation_reason: nil,
           project: %{kind: :skill},
           runbook: %{mode: :auto, skills_pilot_success: statement}
         } = job,
         actor
       )
       when is_binary(statement) do
    terms = %{
      statement: statement,
      cases: Path.join([job.project.workspace, "jobs", job.id, "intake", "pilot-cases"]),
      selection: 0.25,
      final: 0.25,
      pass_bar: 0.75,
      repeats: 3,
      agreed_by: "Customer purchased Skills pilot"
    }

    case Factory.agree_skill(job, terms, actor: actor) do
      {:ok, _agreed} ->
        :ok

      {:error, %Ash.Error.Invalid{errors: errors} = error} ->
        if errors != [] and Enum.all?(errors, &(Map.get(&1, :field) in [:cases, :final])) do
          Factory.fail_job!(job, actor: actor)
          :ok
        else
          {:error, error}
        end

      {:error, reason} ->
        {:error, reason}
    end
  end

  defp evaluate(%{state: :awaiting_review, project: %{kind: :eval}} = job, actor) do
    if auto?(job) do
      case Enum.find(job.steps, &(&1.kind == :case_check)) do
        %{summary: %{"usable" => true, "cases" => total}} when is_integer(total) and total > 0 ->
          Factory.review_cases!(
            job,
            %{
              reviewed_by: "runbook:auto",
              notes: "Auto-approved: all #{total} intake cases usable",
              rejected: []
            },
            actor: actor
          )

        %{summary: %{"usable" => usable, "total" => total}}
        when is_integer(usable) and is_integer(total) and usable == total and total > 0 ->
          Factory.review_cases!(
            job,
            %{
              reviewed_by: "runbook:auto",
              notes: "Auto-approved: all #{total} intake cases usable",
              rejected: []
            },
            actor: actor
          )

        _unusable ->
          Factory.escalate_job!(
            job,
            "Intake reported unusable cases; manual case review required",
            actor: actor
          )
      end
    end

    :ok
  end

  defp evaluate(%{state: :awaiting_training_approval, project: %{kind: :model}} = job, actor) do
    if auto?(job) do
      case may_approve_training?(job) do
        {:ok, args} ->
          Factory.approve_training!(job, args, actor: actor)

        {:escalate, reason} ->
          Factory.escalate_job!(job, reason, actor: actor)
      end
    end

    :ok
  end

  defp evaluate(%{state: :reported, external_order_id: order_id, delivered_at: nil} = job, actor)
       when is_binary(order_id) do
    case may_deliver?(job) do
      {:ok, :deliver} ->
        enqueue_delivery(job.id, order_id)

      {:escalate, reason} ->
        if is_nil(job.escalation_reason) do
          Factory.escalate_job!(job, reason, actor: actor)
        end

        :ok

      {:hold, :manual} ->
        :ok
    end
  end

  defp evaluate(_job, _actor), do: :ok

  defp managed_agreement(job, search, actor) do
    agreed = %{statement: job.runbook.order_success, agreed_by: "Founder confirmed paid order"}

    case job.project.kind do
      :eval ->
        Factory.agree_eval(job, Map.merge(agreed, %{pass_bar: 0.75, repeats: 3}), actor: actor)

      :environment ->
        Factory.agree_environment(job, Map.merge(agreed, %{tasks: 1, sound_bar: 1.0, repeats: 1}),
          actor: actor
        )

      :forecasting ->
        Factory.agree_forecasting(
          job,
          Map.merge(agreed, %{
            candidate_model: search.summary["winner"]["candidate_model"],
            cutoff_ratio: 0.8
          }),
          actor: actor
        )
    end
  end

  defp advanced({:ok, _job}), do: :ok
  defp advanced({:error, reason}), do: {:error, reason}

  defp enqueue_delivery(job_id, order_id) do
    if OrderBridge.enabled?() do
      case OrderBridge.enqueue_delivery(job_id, order_id) do
        {:ok, _job} -> :ok
        {:error, reason} -> {:error, reason}
      end
    else
      :ok
    end
  end

  defp check_line_delivery(:environment, steps) do
    soundness = latest_step(steps, :soundness)

    cond do
      is_nil(soundness) or not is_map(soundness.summary) ->
        {:escalate, "Environment job has no soundness receipt; blocked auto-delivery"}

      leaky_verifier?(soundness.summary) ->
        {:escalate, "Leaky verifier detected (nop > 0) in soundness check; blocked auto-delivery"}

      soundness.summary["sound_tasks"] in [nil, []] ->
        {:escalate, "Zero sound tasks produced; blocked auto-delivery"}

      true ->
        {:ok, :deliver}
    end
  end

  defp check_line_delivery(:skill, steps) do
    case latest_step(steps, :final_test) do
      %{finished_at: %DateTime{}, summary: summary} when is_map(summary) ->
        if skill_worse?(summary),
          do: {:escalate, "Final test verdict is worse than original; blocked auto-delivery"},
          else: {:ok, :deliver}

      _other ->
        {:escalate, "Skill job has no finished final test; blocked auto-delivery"}
    end
  end

  defp check_line_delivery(:model, steps) do
    case latest_step(steps, :codebase_rl) do
      %{finished_at: %DateTime{}, summary: summary} when is_map(summary) ->
        if Map.has_key?(summary, "error"),
          do: {:escalate, "Codebase RL step recorded an error; blocked auto-delivery"},
          else: {:ok, :deliver}

      _ ->
        check_standard_model_delivery(steps)
    end
  end

  defp check_line_delivery(:eval, steps) do
    case latest_step(steps, :agent_bench) || latest_step(steps, :eval_baseline) do
      %{finished_at: %DateTime{}, summary: summary} when is_map(summary) ->
        if Map.has_key?(summary, "error"),
          do: {:escalate, "Eval step recorded an error; blocked auto-delivery"},
          else: conformance_gate(summary, "Eval baseline")

      _other ->
        {:escalate, "Eval job has no finished baseline; blocked auto-delivery"}
    end
  end

  defp check_line_delivery(:forecasting, steps) do
    case latest_step(steps, :forecast_eval) do
      %{finished_at: %DateTime{}, summary: summary} when is_map(summary) ->
        cond do
          Map.has_key?(summary, "error") ->
            {:escalate, "Forecasting evaluation recorded an error; blocked auto-delivery"}

          not Forecasting.valid_signal_contract?(summary["signal_contract"]) ->
            {:escalate,
             "Forecasting job lacks a valid commercial-license signal_contract; blocked auto-delivery"}

          is_number(get_in(summary, ["scoring", "delta"])) and
              get_in(summary, ["scoring", "delta"]) > 0 ->
            {:escalate,
             "Forecasting candidate regressed on CRPS vs baseline; blocked auto-delivery"}

          true ->
            {:ok, :deliver}
        end

      _other ->
        {:escalate,
         "Forecasting job has no finished walk-forward evaluation; blocked auto-delivery"}
    end
  end

  defp check_line_delivery(:model_climb, steps) do
    final =
      steps
      |> Enum.filter(&(&1.kind in [:model_climb_local, :model_climb_gpu]))
      |> Enum.max_by(& &1.finished_at, DateTime, fn -> nil end)

    case final do
      %{finished_at: %DateTime{}, summary: summary} when is_map(summary) ->
        cond do
          Map.has_key?(summary, "error") ->
            {:escalate, "Model-Climb run recorded an error; blocked auto-delivery"}

          not is_binary(get_in(summary, ["proof", "report_digest"])) ->
            {:escalate,
             "Model-Climb job lacks a signed proof report digest; blocked auto-delivery"}

          get_in(summary, ["evaluation", "results", "outcome"]) == "regression" ->
            {:escalate, "Model-Climb candidate regressed vs pinned parent; blocked auto-delivery"}

          true ->
            {:ok, :deliver}
        end

      _other ->
        {:escalate, "Model-Climb job has no finished climb step; blocked auto-delivery"}
    end
  end

  defp check_standard_model_delivery(steps) do
    final = latest_step(steps, :model_final_test)
    training = Enum.find(steps, &(&1.kind in [:training, :training_gpu]))

    cond do
      is_nil(final) or is_nil(final.finished_at) ->
        {:escalate, "Model job has no finished final test; blocked auto-delivery"}

      model_worse?(final.summary) ->
        {:escalate, "Model final test verdict is worse than baseline; blocked auto-delivery"}

      is_nil(training) or not is_map(get_in(training.summary, ["weights", "files"])) ->
        {:escalate, "Model training lacks verified source weight hashes; blocked auto-delivery"}

      true ->
        conformance_gate(final.summary, "Model final test")
    end
  end

  defp conformance_gate(summary, label) when is_map(summary) do
    scorer = Map.get(summary, "scorer")
    has_conformance? = Map.has_key?(summary, "conformance")

    cond do
      has_conformance? and scorer not in [nil, "everystate-conform"] ->
        {:escalate, "#{label} has a trace conformance receipt mismatched with its scorer"}

      has_conformance? and not Measurement.valid_conformance?(summary["conformance"]) ->
        {:escalate, "#{label} has an invalid trace conformance receipt"}

      scorer == "everystate-conform" and not has_conformance? ->
        {:escalate, "#{label} is missing its trace conformance receipt"}

      true ->
        {:ok, :deliver}
    end
  end

  defp conformance_gate(_summary, _label), do: {:ok, :deliver}

  defp skill_worse?(%{"verdict" => "worse"}), do: true

  defp skill_worse?(%{
         "verdict" => "not_improved",
         "selected" => selected,
         "comparisons" => comparisons
       })
       when is_binary(selected) and selected != "original" and is_list(comparisons) do
    Enum.any?(comparisons, fn cmp ->
      cmp["task_set"] == "final" and cmp["arms"] == ["original", selected] and
        is_number(cmp["difference"]) and cmp["difference"] < 0
    end)
  end

  defp skill_worse?(_summary), do: false

  defp model_worse?(%{"verdict" => "worse"}), do: true

  defp model_worse?(%{"verdict" => "not_improved", "gain" => gain})
       when is_number(gain) and gain < 0,
       do: true

  defp model_worse?(_summary), do: false

  defp leaky_verifier?(%{"tasks" => tasks}) when is_list(tasks) do
    Enum.any?(tasks, fn task ->
      nop = task["nop"]
      is_number(nop) and nop > 0
    end)
  end

  defp leaky_verifier?(_summary), do: false

  defp latest_step(steps, kind) do
    steps
    |> Enum.filter(&(&1.kind == kind))
    |> Enum.max_by(& &1.inserted_at, DateTime, fn -> nil end)
  end
end
