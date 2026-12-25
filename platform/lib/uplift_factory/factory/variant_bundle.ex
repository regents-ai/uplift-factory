defmodule UpliftFactory.Factory.VariantBundle do
  @moduledoc """
  Portable Multi-Variant Skill Bundle (`skill_variant_bundle_v1`) builder and
  deterministic `(model, effort, harness)` selector.

  Produces customer-safe package entries:
  - `variants/manifest.json`
  - `variants/select-skill.mjs`
  - `variants/<variant_id>/SKILL.md`
  - `variants/<variant_id>/adoption_gate.json`

  A single Skill + Env job can ship multiple per-`(model, effort)` tuned
  variants (for example `media-use_Astra_6_3_high` and
  `media-use_Astra_6_3_low`, both billed in `frontier`) alongside a
  zero-dependency router script.
  """

  alias UpliftFactory.Factory.{AdoptionGate, Package}

  @schema_version "skill_variant_bundle_v1"
  @forbidden_public_re ~r/(?:fail[- ]?closed|failing\s+closed|uplift[-_ ]?factory)/i
  @routing_order ~w(
    exact_model_effort_harness
    exact_model_effort
    exact_model_any_effort
    same_tier_fallback
    default_variant
  )

  @selector_mjs """
  #!/usr/bin/env node
  import fs from "node:fs";
  import path from "node:path";
  import { fileURLToPath } from "node:url";

  const here = path.dirname(fileURLToPath(import.meta.url));
  const manifestPath = path.join(here, "manifest.json");
  const norm = (v) => String(v || "").trim().toLowerCase();

  export function selectVariant(manifest, { model = "", effort = "default", harness = "", tier = "" } = {}) {
    const list = Array.isArray(manifest.variants) ? manifest.variants : [];
    if (list.length === 0) return null;
    const m = norm(model), e = norm(effort || "default"), h = norm(harness), t = norm(tier);
    const hit =
      (h && list.find((v) => norm(v.target_model) === m && norm(v.target_effort) === e && norm(v.target_harness) === h)) ||
      (m && list.find((v) => norm(v.target_model) === m && norm(v.target_effort) === e)) ||
      (m && list.find((v) => norm(v.target_model) === m)) ||
      (t && list.find((v) => norm(v.model_tier) === t)) ||
      list.find((v) => v.variant_id === manifest.default_variant_id) ||
      list[0];
    return hit;
  }

  if (process.argv[1] && fs.realpathSync(process.argv[1]) === fs.realpathSync(fileURLToPath(import.meta.url))) {
    const args = process.argv.slice(2);
    const flag = (k) => { const i = args.indexOf(k); return i >= 0 && i + 1 < args.length ? args[i + 1] : ""; };
    const manifest = JSON.parse(fs.readFileSync(manifestPath, "utf8"));
    const variant = selectVariant(manifest, { model: flag("--model"), effort: flag("--effort") || "default", harness: flag("--harness"), tier: flag("--tier") });
    if (!variant) process.exit(1);
    const resolvedPath = path.join(path.dirname(here), variant.skill_path);
    if (args.includes("--print")) process.stdout.write(fs.readFileSync(resolvedPath, "utf8"));
    else process.stdout.write(JSON.stringify({ variant, resolved_path: resolvedPath }, null, 2) + "\\n");
  }
  """

  @doc "Builds customer-safe `variants/*` file entries and manifest for one or more Skill variants."
  @spec build_files(String.t(), [map()]) ::
          {:ok, map(), [{Path.t(), binary()}]} | {:error, String.t()}
  def build_files(_skill_name, []), do: {:error, "at least one variant is required"}

  def build_files(skill_name, variants) when is_list(variants) do
    {entries, variant_files} =
      Enum.map_reduce(variants, [], fn raw, acc ->
        {entry, files} = build_single_variant(skill_name, raw)
        {entry, acc ++ files}
      end)

    default_id = hd(entries)["variant_id"]

    manifest = %{
      "schema_version" => @schema_version,
      "generated_at" => DateTime.utc_now() |> DateTime.truncate(:second) |> DateTime.to_iso8601(),
      "skill_name" => skill_name || "skill",
      "default_variant_id" => default_id,
      "routing_order" => @routing_order,
      "selector_script" => "variants/select-skill.mjs",
      "variant_count" => length(entries),
      "variants" => entries
    }

    with :ok <- validate_bundle_customer_safe(manifest, variants) do
      manifest_json = Jason.encode!(manifest, pretty: true) <> "\n"

      all_files =
        [
          {"variants/manifest.json", manifest_json},
          {"variants/select-skill.mjs", @selector_mjs}
          | variant_files
        ]
        |> Enum.sort_by(&elem(&1, 0))

      {:ok, manifest, all_files}
    end
  end

  @doc "Selects the best matching variant from a `skill_variant_bundle_v1` manifest."
  @spec select_variant(map(), map()) :: {:ok, map(), String.t()} | :error
  def select_variant(%{"variants" => variants} = manifest, query)
      when is_list(variants) and variants != [] and is_map(query) do
    q = Map.new(query, fn {k, v} -> {to_string(k), v} end)
    m = norm(q["model"])
    e = norm(q["effort"] || "default")
    h = norm(q["harness"])
    t = norm(q["tier"])

    find_variant_by_priority(variants, manifest["default_variant_id"], {m, e, h, t})
  end

  def select_variant(_, _), do: :error

  defp build_single_variant(skill_name, raw) do
    item = Map.new(raw, fn {k, v} -> {to_string(k), v} end)
    gate = item["adoption_gate"]
    model = pick_field(item, gate, "target_model", "unknown")
    effort = pick_field(item, gate, "target_effort", "default")
    harness = pick_field(item, gate, "target_harness", "claude-code")
    tier = pick_field(item, gate, "model_tier", "mid_level")
    vid = pick_variant_id(item, gate, skill_name, model, effort)
    skill_md = to_string(item["skill_md"] || "")
    skill_path = "variants/#{vid}/SKILL.md"
    gate_path = if is_map(gate), do: "variants/#{vid}/adoption_gate.json", else: nil

    files =
      [{skill_path, skill_md}] ++
        if is_map(gate), do: [{gate_path, Jason.encode!(gate, pretty: true) <> "\n"}], else: []

    entry = %{
      "variant_id" => vid,
      "target_model" => model,
      "target_effort" => effort,
      "model_tier" => tier,
      "target_harness" => harness,
      "skill_path" => skill_path,
      "gate_path" => gate_path,
      "skill_sha256" => "sha256:" <> sha256(skill_md),
      "skill_words" => skill_md |> String.split(~r/\s+/, trim: true) |> length(),
      "verdict" => pick_field(gate, item, "verdict", "inconclusive"),
      "mean_gain" => gate_or_item(gate, item, "mean_gain"),
      "worst_case_regression" => gate_or_item(gate, item, "worst_case_regression")
    }

    {entry, files}
  end

  defp pick_field(primary, secondary, key, fallback) do
    val = gate_or_item(primary, secondary, key)
    if is_nil(val) or val == "", do: fallback, else: to_string(val)
  end

  defp gate_or_item(primary, secondary, key) do
    first = if is_map(primary), do: primary[key], else: nil
    if is_nil(first) and is_map(secondary), do: secondary[key], else: first
  end

  defp pick_variant_id(item, gate, skill_name, model, effort) do
    gate_or_item(item, gate, "variant_id") ||
      AdoptionGate.skill_variant_id(skill_name, model, effort)
  end

  defp find_variant_by_priority(variants, default_id, {m, e, h, t}) do
    matchers = [
      {"exact_model_effort_harness",
       fn v -> h != "" and matches_me?(v, m, e) and norm(v["target_harness"]) == h end},
      {"exact_model_effort", fn v -> m != "" and matches_me?(v, m, e) end},
      {"exact_model_any_effort", fn v -> m != "" and norm(v["target_model"]) == m end},
      {"same_tier_fallback", fn v -> t != "" and norm(v["model_tier"]) == t end},
      {"default_variant", fn v -> v["variant_id"] == default_id end}
    ]

    Enum.find_value(matchers, {:ok, hd(variants), "default_variant"}, fn {reason, pred} ->
      case Enum.find(variants, pred) do
        nil -> nil
        found -> {:ok, found, reason}
      end
    end)
  end

  defp matches_me?(v, m, e), do: norm(v["target_model"]) == m and norm(v["target_effort"]) == e

  defp validate_bundle_customer_safe(manifest, variants) do
    cond do
      Package.has_internal_cost_key?(manifest) ->
        {:error, "variant bundle manifest exposes internal cost/CU key"}

      has_forbidden_copy?(manifest) ->
        {:error, "variant bundle manifest contains forbidden internal phrasing"}

      true ->
        Enum.reduce_while(variants, :ok, &validate_variant_gate/2)
    end
  end

  defp validate_variant_gate(raw, :ok) do
    item = Map.new(raw, fn {k, v} -> {to_string(k), v} end)

    case item["adoption_gate"] do
      %{} = gate ->
        case AdoptionGate.validate_customer_safe(gate) do
          :ok -> {:cont, :ok}
          {:error, _} = err -> {:halt, err}
        end

      _ ->
        {:cont, :ok}
    end
  end

  defp has_forbidden_copy?(v) when is_binary(v), do: Regex.match?(@forbidden_public_re, v)
  defp has_forbidden_copy?(v) when is_map(v), do: Enum.any?(Map.values(v), &has_forbidden_copy?/1)
  defp has_forbidden_copy?(v) when is_list(v), do: Enum.any?(v, &has_forbidden_copy?/1)
  defp has_forbidden_copy?(_), do: false

  defp norm(nil), do: ""
  defp norm(v), do: v |> to_string() |> String.trim() |> String.downcase()

  defp sha256(data), do: :sha256 |> :crypto.hash(data) |> Base.encode16(case: :lower)
end
