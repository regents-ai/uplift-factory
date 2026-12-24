defmodule UpliftFactory.Epistemic.ReviewerCalibration do
  @moduledoc """
  Two-session blind reviewer calibration and runnable-verification-check gate
  for `UpliftFactory.Epistemic`.

  Enforces two core lessons:
  1. Every blind failure-mode reviewer MUST supply an independently runnable
     verification check (`command` + `expected_exit_code` + `expected_assertion`),
     never a prose-only objection.
  2. Reviewers are calibrated across two strictly separate blind sessions:
     - Session A (defective candidate): must identify the defect (`broken`) and
       emit a runnable check that reproduces it.
     - Session B (repaired candidate): the exact same check (verified by SHA-256
       digest) must pass AND the reviewer must clear the repair (`cleared`).
  3. Tracks per-reviewer true-positive and false-positive (over-objection) rates
     and automatically flags or retires noisy reviewers that reject valid repairs.
  """

  @allowed_executables MapSet.new(~w(
    python python3 pytest mix elixir bash sh zsh cargo node npm npx uv ruby go make
    env git diff sha256sum shasum tar jq rg grep awk sed test true false
  ))
  @env_assign_re ~r/\A[A-Za-z_][A-Za-z0-9_]*=[^\s]+\z/
  @exec_path_re ~r{\A(?:\./|/)[^\s]+\z}

  @default_max_fpr 0.25
  @default_min_tpr 0.70
  @default_min_trials_retire 2

  @doc """
  Validates that `check` is a concrete, independently runnable verification check
  rather than a prose-only objection.
  """
  @spec validate_verification_check(term()) :: {:ok, map()} | {:error, String.t()}
  def validate_verification_check(check) when is_map(check) do
    c = stringify_keys(check)
    command = c |> Map.get("command", "") |> to_string() |> String.trim()
    assertion = c |> Map.get("expected_assertion", "") |> to_string() |> String.trim()
    exit_code = Map.get(c, "expected_exit_code")
    script = c |> Map.get("script", "") |> to_string() |> String.trim()

    cond do
      command == "" ->
        {:error, "verification_check.command is required (prose-only objections are rejected)"}

      not runnable_command?(command) ->
        {:error,
         "verification_check.command must be an independently runnable command/script, not prose"}

      not is_integer(exit_code) ->
        {:error, "verification_check.expected_exit_code must be an integer"}

      assertion == "" ->
        {:error, "verification_check.expected_assertion is required"}

      true ->
        normalized =
          %{
            "command" => command,
            "expected_exit_code" => exit_code,
            "expected_assertion" => assertion
          }
          |> maybe_put_script(script)

        {:ok, Map.put(normalized, "check_sha256", check_digest(normalized))}
    end
  end

  def validate_verification_check(_other),
    do: {:error, "verification_check map is required (prose-only objections are rejected)"}

  defp maybe_put_script(map, ""), do: map
  defp maybe_put_script(map, script), do: Map.put(map, "script", script)

  @doc "Canonical SHA-256 digest binding Session A and Session B to the exact same check."
  @spec check_digest(map()) :: String.t()
  def check_digest(check) when is_map(check) do
    c = stringify_keys(check)

    canonical =
      Jason.encode!(%{
        command: String.trim(to_string(Map.get(c, "command", ""))),
        expected_assertion: String.trim(to_string(Map.get(c, "expected_assertion", ""))),
        expected_exit_code: Map.get(c, "expected_exit_code"),
        script: String.trim(to_string(Map.get(c, "script", "")))
      })

    "sha256:" <> (:sha256 |> :crypto.hash(canonical) |> Base.encode16(case: :lower))
  end

  @doc """
  Scores a two-session blind calibration trial (Session A defective candidate,
  Session B repaired candidate) and returns the updated reviewer calibration map.
  """
  @spec record_trial(map(), map(), keyword()) :: {:ok, map(), map()} | {:error, String.t()}
  def record_trial(calibrations, trial, opts \\ [])
      when is_map(calibrations) and is_map(trial) do
    t = stringify_keys(trial)
    reviewer_id = t |> Map.get("reviewer_id", "") |> to_string() |> String.trim()
    session_a = stringify_keys(Map.get(t, "session_a") || %{})
    session_b = stringify_keys(Map.get(t, "session_b") || %{})

    with :ok <- require_non_empty(reviewer_id, "reviewer_id"),
         :ok <- validate_distinct_sessions(session_a, session_b),
         {:ok, check_a} <- validate_verification_check(Map.get(session_a, "verification_check")),
         {:ok, check_b} <-
           validate_same_check(check_a, Map.get(session_b, "verification_check")) do
      scored = score_two_session_trial(reviewer_id, t, session_a, session_b, check_a, check_b)
      updated_reviewer = merge_reviewer_stats(calibrations, reviewer_id, scored, opts)
      next_calibrations = Map.put(calibrations, reviewer_id, updated_reviewer)
      {:ok, next_calibrations, Map.put(scored, "reviewer_stats", updated_reviewer)}
    end
  end

  @doc "Returns true when `reviewer_id` has been retired for excessive false positives or low recall."
  @spec retired?(map(), String.t()) :: boolean()
  def retired?(calibrations, reviewer_id) when is_map(calibrations) and is_binary(reviewer_id) do
    case Map.get(calibrations, reviewer_id) do
      %{"status" => "retired"} -> true
      %{status: :retired} -> true
      _ -> false
    end
  end

  def retired?(_calibrations, _reviewer_id), do: false

  defp validate_distinct_sessions(sa, sb) do
    id_a = sa |> Map.get("session_id", "") |> to_string() |> String.trim()
    id_b = sb |> Map.get("session_id", "") |> to_string() |> String.trim()

    cond do
      id_a == "" or id_b == "" ->
        {:error, "both session_a.session_id and session_b.session_id are required"}

      id_a == id_b ->
        {:error,
         "two-session calibration requires separate blind sessions (session_a != session_b)"}

      true ->
        :ok
    end
  end

  defp validate_same_check(check_a, nil), do: {:ok, check_a}

  defp validate_same_check(check_a, raw_b) do
    with {:ok, check_b} <- validate_verification_check(raw_b) do
      if check_a["check_sha256"] == check_b["check_sha256"] do
        {:ok, check_b}
      else
        {:error, "session_b must execute the exact same verification_check emitted in session_a"}
      end
    end
  end

  defp score_two_session_trial(reviewer_id, t, sa, sb, check_a, _check_b) do
    a_caught =
      Map.get(sa, "joint_status") == "broken" and Map.get(sa, "check_reproduced_defect") == true

    b_check_passed = Map.get(sb, "check_passed_on_repair") == true
    b_cleared = Map.get(sb, "joint_status") == "cleared"

    {tp, fn_count} = if a_caught, do: {1, 0}, else: {0, 1}
    {tn, fp} = if b_check_passed and b_cleared, do: {1, 0}, else: {0, 1}

    %{
      "trial_id" => Map.get(t, "trial_id") || Ash.UUID.generate(),
      "reviewer_id" => reviewer_id,
      "failure_mode" => to_string(Map.get(t, "failure_mode", "general")),
      "session_a_id" => Map.get(sa, "session_id"),
      "session_b_id" => Map.get(sb, "session_id"),
      "check_sha256" => check_a["check_sha256"],
      "session_a_reproduced_defect" => a_caught,
      "session_b_check_passed" => b_check_passed,
      "session_b_cleared_repair" => b_cleared,
      "over_objected" => b_check_passed and not b_cleared,
      "tp" => tp,
      "fn" => fn_count,
      "tn" => tn,
      "fp" => fp,
      "recorded_at" => DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601()
    }
  end

  defp merge_reviewer_stats(calibrations, reviewer_id, scored, opts) do
    max_fpr = Keyword.get(opts, :max_false_positive_rate, @default_max_fpr)
    min_tpr = Keyword.get(opts, :min_true_positive_rate, @default_min_tpr)
    min_trials = Keyword.get(opts, :min_trials_for_retirement, @default_min_trials_retire)

    prev = stringify_keys(Map.get(calibrations, reviewer_id) || %{})
    trials = int_or(prev["trials"], 0) + 1
    tp = int_or(prev["tp"], 0) + scored["tp"]
    fn_c = int_or(prev["fn"], 0) + scored["fn"]
    tn = int_or(prev["tn"], 0) + scored["tn"]
    fp = int_or(prev["fp"], 0) + scored["fp"]
    over_obj = int_or(prev["over_objections"], 0) + if(scored["over_objected"], do: 1, else: 0)

    tpr = Float.round(tp / max(1, tp + fn_c), 4)
    fpr = Float.round(fp / max(1, fp + tn), 4)

    {status, reason} =
      cond do
        trials >= min_trials and fpr > max_fpr ->
          {"retired",
           "retired_high_false_positive_rate (fpr=#{fpr} > #{max_fpr}, over_objections=#{over_obj})"}

        trials >= min_trials and tpr < min_tpr ->
          {"retired", "retired_low_true_positive_rate (tpr=#{tpr} < #{min_tpr})"}

        fp > 0 ->
          {"flagged", "flagged_over_objection (fp=#{fp}, fpr=#{fpr})"}

        true ->
          {"active", nil}
      end

    history =
      (List.wrap(prev["recent_trials"]) ++ [Map.drop(scored, ["reviewer_stats"])])
      |> Enum.take(-20)

    %{
      "reviewer_id" => reviewer_id,
      "trials" => trials,
      "tp" => tp,
      "fn" => fn_c,
      "tn" => tn,
      "fp" => fp,
      "over_objections" => over_obj,
      "true_positive_rate" => tpr,
      "false_positive_rate" => fpr,
      "status" => status,
      "retired_reason" => reason,
      "recent_trials" => history,
      "updated_at" => scored["recorded_at"]
    }
  end

  defp runnable_command?(command) do
    tokens = String.split(String.trim(command))
    first = Enum.find(tokens, fn tok -> not Regex.match?(@env_assign_re, tok) end)

    case first do
      nil ->
        false

      bin ->
        MapSet.member?(@allowed_executables, bin) or Regex.match?(@exec_path_re, bin)
    end
  end

  defp require_non_empty("", field), do: {:error, "#{field} must be non-empty"}
  defp require_non_empty(_val, _field), do: :ok

  defp stringify_keys(map) when is_map(map),
    do: Map.new(map, fn {k, v} -> {to_string(k), v} end)

  defp stringify_keys(_), do: %{}

  defp int_or(v, _default) when is_integer(v), do: v
  defp int_or(_v, default), do: default
end
