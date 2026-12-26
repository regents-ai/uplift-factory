defmodule UpliftFactory.Epistemic.IncidentClassifier do
  @moduledoc """
  Deterministic run-incident classifier for `UpliftFactory.Epistemic`.

  Classifies every observed operational or evaluation incident into exactly one
  of four buckets so Skills stay lean and deterministic runtime bugs graduate
  into code guards instead of bloating prose instructions:

  - `"environment_guard"` — deterministic runtime/wrapper invariant (stale poll,
    intact archive overwritten on SSH drop, leaked worker, parser crash).
  - `"skill_edit"` — repeatable model judgment error requiring a Skill rule edit.
  - `"regression_case"` — Skill already encodes the rule, or edge case should be
    locked into paired-contrast regression tests without changing Skill prose.
  - `"no_op"` — transient external blip recovered automatically with zero impact.
  """

  @valid_buckets ~w(skill_edit environment_guard regression_case no_op)

  @env_guard_kinds ~w(
    stale_poll_replacement
    intact_archive_restart
    orphaned_worker_leak
    ssh_drop_archive_loss
    timeout_race
    parser_crash
    schema_mismatch
    uncalibrated_oracle
    detached_runner_env_drift
    stale_frontier_build
    shared_vm_cpu_contention
  )

  @doc "Classifies an observed run incident into `{skill_edit, environment_guard, regression_case, no_op}`."
  @spec classify(map()) :: {:ok, map()} | {:error, String.t()}
  def classify(raw) when is_map(raw) do
    inc = stringify_keys(raw)
    summary = inc |> Map.get("summary", "") |> to_string() |> String.trim()

    if summary == "" do
      {:error, "incident.summary is required"}
    else
      {bucket, guard_id, shrink_skill?, rationale} = decide_bucket(inc)

      {:ok,
       %{
         "incident_id" => Map.get(inc, "incident_id") || Ash.UUID.generate(),
         "bucket" => bucket,
         "summary" => summary,
         "kind" => to_string(Map.get(inc, "kind", "unspecified")),
         "deterministic" => Map.get(inc, "deterministic") == true,
         "recommended_guard_id" => guard_id,
         "shrink_skill_prose" => shrink_skill?,
         "rationale" => rationale,
         "recorded_at" =>
           Map.get(inc, "recorded_at") ||
             DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601()
       }}
    end
  end

  def classify(_other), do: {:error, "incident must be a map"}

  @doc "Returns the allowed incident classification buckets."
  @spec valid_buckets() :: [String.t()]
  def valid_buckets, do: @valid_buckets

  defp decide_bucket(inc) do
    explicit = inc |> Map.get("bucket", "") |> to_string() |> String.trim()
    kind = inc |> Map.get("kind", "") |> to_string() |> String.trim()
    summary_low = inc |> Map.get("summary", "") |> to_string() |> String.downcase()
    deterministic? = Map.get(inc, "deterministic") == true
    recovered_cleanly? = Map.get(inc, "recovered_cleanly") == true
    already_in_skill? = Map.get(inc, "rule_already_in_skill") == true
    repeatable? = Map.get(inc, "repeatable", true) != false

    cond do
      explicit in @valid_buckets ->
        {explicit, infer_guard(kind, summary_low), explicit == "environment_guard",
         "Explicitly classified as #{explicit}."}

      kind in @env_guard_kinds or deterministic? or env_guard_signal?(summary_low) ->
        guard_id = infer_guard(kind, summary_low)

        {"environment_guard", guard_id, true,
         "Deterministic runtime invariant (#{guard_id}); graduate to code guard and remove redundant Skill prose."}

      recovered_cleanly? and not repeatable? ->
        {"no_op", nil, false,
         "Transient blip recovered cleanly with zero downstream impact; do not bloat Skill or tests."}

      already_in_skill? ->
        {"regression_case", nil, false,
         "Rule is already stated in SKILL.md; lock this incident in as a paired-contrast regression case."}

      true ->
        {"skill_edit", nil, false,
         "Repeatable judgment failure not covered by a deterministic wrapper invariant; propose a targeted Skill edit."}
    end
  end

  defp env_guard_signal?(text) do
    String.contains?(text, "stale poll") or
      String.contains?(text, "poll older than launch") or
      String.contains?(text, "intact archive") or
      String.contains?(text, "ssh drop") or
      String.contains?(text, "orphaned worker") or
      String.contains?(text, "zombie worker") or
      String.contains?(text, "uncalibrated oracle") or
      String.contains?(text, "histogram bin") or
      String.contains?(text, "command not found") or
      String.contains?(text, "silence timeout") or
      String.contains?(text, "stale frontier") or
      String.contains?(text, "obsolete build")
  end

  defp infer_guard("stale_poll_replacement", _text), do: "poll_freshness_guard"
  defp infer_guard("intact_archive_restart", _text), do: "intact_archive_recovery_guard"
  defp infer_guard("ssh_drop_archive_loss", _text), do: "intact_archive_recovery_guard"
  defp infer_guard("uncalibrated_oracle", _text), do: "oracle_calibration_guard"
  defp infer_guard("detached_runner_env_drift", _text), do: "detached_remote_runner_guard"
  defp infer_guard("stale_frontier_build", _text), do: "frontier_freshness_guard"
  defp infer_guard("shared_vm_cpu_contention", _text), do: "vm_cpu_concurrency_guard"

  defp infer_guard(_kind, text) do
    cond do
      String.contains?(text, "poll") ->
        "poll_freshness_guard"

      String.contains?(text, "archive") or String.contains?(text, "ssh") ->
        "intact_archive_recovery_guard"

      String.contains?(text, "oracle") or String.contains?(text, "histogram") or
          String.contains?(text, "calibrat") ->
        "oracle_calibration_guard"

      String.contains?(text, "command not found") or String.contains?(text, "silence timeout") or
          String.contains?(text, "setsid") ->
        "detached_remote_runner_guard"

      String.contains?(text, "frontier") or String.contains?(text, "obsolete build") ->
        "frontier_freshness_guard"

      true ->
        "runtime_invariant_guard"
    end
  end

  defp stringify_keys(map), do: Map.new(map, fn {k, v} -> {to_string(k), v} end)
end
