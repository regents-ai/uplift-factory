defmodule UpliftFactory.Factory.SkillDiet do
  @moduledoc """
  Skill Diet & Code-Graduation (`skill_diet_v1`) validation and packaging helper.

  Splits bloated `SKILL.md` / `AGENTS.md` / `CLAUDE.md` files into:
  - Deterministic runtime/wrapper/hook checks (`graduated_guards`)
  - Pruned dead or over-triggering prose rules
  - Irreducible high-leverage judgment rules kept in `pruned_SKILL.md`

  Enforces customer-safe delivery hygiene (no internal CU/COGS/margin keys,
  no internal factory branding, and plain-English copy only).
  """

  alias UpliftFactory.Factory.Package

  @schema_version "skill_diet_v1"
  @valid_verdicts ~w(adopt_diet_and_code_guards graduate_to_environment_check adopt_skill_diet keep_current_skill)
  @forbidden_public_re ~r/(?:fail[- ]?closed|failing\s+closed|uplift[-_ ]?factory)/i

  @doc "Validates a `skill_diet_v1` JSON map for customer delivery."
  @spec validate_customer_safe(term()) :: :ok | {:error, String.t()}
  def validate_customer_safe(payload) when is_map(payload) do
    cond do
      Map.get(payload, "schema_version") != @schema_version ->
        {:error, "expected schema_version=#{@schema_version}"}

      Map.get(payload, "verdict") not in @valid_verdicts ->
        {:error, "invalid skill_diet_v1 verdict"}

      Package.has_internal_cost_key?(payload) ->
        {:error, "skill_diet_v1 payload exposes internal cost or compute-unit key"}

      has_forbidden_copy?(payload) ->
        {:error, "skill_diet_v1 payload contains banned public phrasing or internal service name"}

      not is_binary(Map.get(payload, "rollback_command")) or
          String.trim(Map.get(payload, "rollback_command")) == "" ->
        {:error, "skill_diet_v1 payload requires a non-empty rollback_command"}

      true ->
        :ok
    end
  end

  def validate_customer_safe(_other), do: {:error, "skill_diet_v1 payload must be a map"}

  @doc "Returns the canonical allowed verdicts for `skill_diet_v1`."
  @spec valid_verdicts() :: [String.t()]
  def valid_verdicts, do: @valid_verdicts

  defp has_forbidden_copy?(val) when is_binary(val), do: Regex.match?(@forbidden_public_re, val)

  defp has_forbidden_copy?(val) when is_map(val),
    do: Enum.any?(Map.values(val), &has_forbidden_copy?/1)

  defp has_forbidden_copy?(val) when is_list(val), do: Enum.any?(val, &has_forbidden_copy?/1)
  defp has_forbidden_copy?(_val), do: false
end
