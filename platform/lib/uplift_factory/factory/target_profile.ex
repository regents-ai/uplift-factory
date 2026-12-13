defmodule UpliftFactory.Factory.TargetProfile do
  @moduledoc """
  Single source of truth for immutable Skill target evaluation profiles across
  `Baseline`, `SkillColab`, `Selection`, `FinalTest`, and `Package`.

  Supports three execution backends cleanly under one contract:

  1. `:local_ollama` — local loopback Ollama (exact match when `preferred_model`
     is `"nemotron-3-nano-4b"` and local Ollama serves Nemotron, or for legacy
     jobs without a declared external target).
  2. `:colab_transformers` — pinned open-weight Hugging Face checkpoints run on
     ephemeral personal Colab GPUs (`T4`/`L4`/`A100`) with exact target parity
     across working search, selection, and final certification.
  3. `:frontier_api` — direct frontier provider API evaluation (`anthropic`,
     `gemini`, `openai`, `openrouter`, `prime`) when the corresponding API key
     environment variable is configured on this factory host. When no frontier
     provider key is configured, falls back explicitly to the declared open-weight
     Colab surrogate across ALL steps (working, selection, and final) with
     `evaluation_mode: "surrogate"` and `certifying_eval_matches_target: false`.
  """

  alias UpliftFactory.Factory.ManagedOrder
  require ManagedOrder

  @open_weight_profiles %{
    "inkling-2-mini" => %{
      "model_id" => "inkling-2-mini",
      "model_label" => "thinkingmachines/Inkling-2-Mini",
      "kind" => "open_weight",
      "hf_model" => "thinkingmachines/Inkling-2-Mini",
      "revision" => "fcd43a4241eb71e9f56f5f4d4bb125438cc613d9",
      "precision" => "bf16_or_fp8",
      "engine" => "transformers",
      "thinking_mode" => "disabled",
      "temperature" => 0.0,
      "certify_temperature" => 0.2,
      "certify_top_p" => 0.9,
      "top_p" => 0.95,
      "max_new_tokens" => 512,
      "required_gpu" => "H100"
    },
    "qwen4-35b-a3b" => %{
      "model_id" => "qwen4-35b-a3b",
      "model_label" => "Qwen/Qwen4-35B-A3B-FP8",
      "kind" => "open_weight",
      "hf_model" => "Qwen/Qwen4-35B-A3B-FP8",
      "revision" => "96ea0a8503cae69ab63ba4710bce595e50d2998e",
      "precision" => "fp8",
      "engine" => "transformers",
      "thinking_mode" => "disabled",
      "temperature" => 0.0,
      "certify_temperature" => 0.2,
      "certify_top_p" => 0.9,
      "top_p" => 0.95,
      "max_new_tokens" => 512,
      "required_gpu" => "A100"
    },
    "qwen3-4b" => %{
      "model_id" => "qwen3-4b",
      "model_label" => "Qwen/Qwen3-4B-Instruct-2507",
      "kind" => "open_weight",
      "hf_model" => "Qwen/Qwen3-4B-Instruct-2507",
      "revision" => "cdbee75f17c01a7cc42f958dc650907174af0554",
      "precision" => "fp16_or_bf16",
      "engine" => "transformers",
      "thinking_mode" => "disabled",
      "temperature" => 0.0,
      "certify_temperature" => 0.2,
      "certify_top_p" => 0.9,
      "top_p" => 0.95,
      "max_new_tokens" => 512,
      "required_gpu" => "T4"
    },
    "qwen3-8b" => %{
      "model_id" => "qwen3-8b",
      "model_label" => "Qwen/Qwen3-8B",
      "kind" => "open_weight",
      "hf_model" => "Qwen/Qwen3-8B",
      "revision" => "b968826d9c46dd6066d109eabc6255188de91218",
      "precision" => "bf16",
      "engine" => "transformers",
      "thinking_mode" => "disabled",
      "temperature" => 0.0,
      "certify_temperature" => 0.2,
      "certify_top_p" => 0.9,
      "top_p" => 0.95,
      "max_new_tokens" => 512,
      "required_gpu" => "L4"
    },
    "qwen3-14b" => %{
      "model_id" => "qwen3-14b",
      "model_label" => "Qwen/Qwen3-14B",
      "kind" => "open_weight",
      "hf_model" => "Qwen/Qwen3-14B",
      "revision" => "main",
      "precision" => "bf16",
      "engine" => "transformers",
      "thinking_mode" => "disabled",
      "temperature" => 0.0,
      "certify_temperature" => 0.2,
      "certify_top_p" => 0.9,
      "top_p" => 0.95,
      "max_new_tokens" => 512,
      "required_gpu" => "A100"
    },
    "nemotron-3-nano-4b" => %{
      "model_id" => "nemotron-3-nano-4b",
      "model_label" => "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
      "kind" => "open_weight",
      "hf_model" => "nvidia/NVIDIA-Nemotron-3-Nano-4B-BF16",
      "revision" => "dfaf35de3e30f1867dd8dbc38a7fc9fb52d3914f",
      "precision" => "bf16",
      "engine" => "transformers",
      "thinking_mode" => "disabled",
      "temperature" => 0.0,
      "certify_temperature" => 0.2,
      "certify_top_p" => 0.9,
      "top_p" => 0.95,
      "max_new_tokens" => 512,
      "required_gpu" => "T4"
    }
  }

  @frontier_profiles %{
    "gemini-4-neon" => %{
      "model_id" => "gemini-4-neon",
      "model_label" => "gemini-4-neon",
      "kind" => "frontier_target",
      "api_provider" => "gemini",
      "api_model" => "gemini-4-neon",
      "api_key_env" => "GEMINI_API_KEY",
      "openrouter_model" => "google/gemini-4-neon",
      "default_effort" => "high",
      "recommended" => true,
      "surrogate_id" => "inkling-2-mini"
    },
    "claude-opus-5-5" => %{
      "model_id" => "claude-opus-5-5",
      "model_label" => "claude-opus-5-5",
      "kind" => "frontier_target",
      "api_provider" => "anthropic",
      "api_model" => "claude-opus-5-5",
      "api_key_env" => "ANTHROPIC_API_KEY",
      "openrouter_model" => "anthropic/claude-opus-5-5",
      "default_effort" => "high",
      "surrogate_id" => "inkling-2-mini"
    },
    "claude-fable-5-2" => %{
      "model_id" => "claude-fable-5-2",
      "model_label" => "claude-fable-5-2",
      "kind" => "frontier_target",
      "api_provider" => "anthropic",
      "api_model" => "claude-fable-5-2",
      "api_key_env" => "ANTHROPIC_API_KEY",
      "openrouter_model" => "anthropic/claude-fable-5-2",
      "default_effort" => "high",
      "surrogate_id" => "inkling-2-mini"
    },
    "gpt-6.2-astra" => %{
      "model_id" => "gpt-6.2-astra",
      "model_label" => "gpt-6.2-astra",
      "kind" => "frontier_target",
      "api_provider" => "openai",
      "api_model" => "gpt-6.2-astra",
      "api_key_env" => "OPENAI_API_KEY",
      "openrouter_model" => "openai/gpt-6.2-astra",
      "default_effort" => "high",
      "surrogate_id" => "inkling-2-mini"
    },
    "gpt-6.2-sol" => %{
      "model_id" => "gpt-6.2-sol",
      "model_label" => "gpt-6.2-sol",
      "kind" => "frontier_target",
      "api_provider" => "openai",
      "api_model" => "gpt-6.2-sol",
      "api_key_env" => "OPENAI_API_KEY",
      "openrouter_model" => "openai/gpt-6.2-sol",
      "default_effort" => "high",
      "surrogate_id" => "inkling-2-mini"
    },
    "claude-sonnet-4" => %{
      "model_id" => "claude-sonnet-4",
      "model_label" => "claude-sonnet-4",
      "kind" => "frontier_target",
      "api_provider" => "anthropic",
      "api_model" => "claude-sonnet-4-20250514",
      "api_key_env" => "ANTHROPIC_API_KEY",
      "openrouter_model" => "anthropic/claude-sonnet-4",
      "surrogate_id" => "qwen3-4b"
    },
    "claude-opus-4" => %{
      "model_id" => "claude-opus-4",
      "model_label" => "claude-opus-4",
      "kind" => "frontier_target",
      "api_provider" => "anthropic",
      "api_model" => "claude-opus-4-20250514",
      "api_key_env" => "ANTHROPIC_API_KEY",
      "openrouter_model" => "anthropic/claude-opus-4",
      "surrogate_id" => "qwen3-8b"
    },
    "gpt-5" => %{
      "model_id" => "gpt-5",
      "model_label" => "gpt-5",
      "kind" => "frontier_target",
      "api_provider" => "openai",
      "api_model" => "gpt-5",
      "api_key_env" => "OPENAI_API_KEY",
      "openrouter_model" => "openai/gpt-5",
      "surrogate_id" => "qwen3-8b"
    },
    "gpt-4o" => %{
      "model_id" => "gpt-4o",
      "model_label" => "gpt-4o",
      "kind" => "frontier_target",
      "api_provider" => "openai",
      "api_model" => "gpt-4o",
      "api_key_env" => "OPENAI_API_KEY",
      "openrouter_model" => "openai/gpt-4o",
      "surrogate_id" => "qwen3-4b"
    },
    "gemini-2.5-pro" => %{
      "model_id" => "gemini-2.5-pro",
      "model_label" => "gemini-2.5-pro",
      "kind" => "frontier_target",
      "api_provider" => "gemini",
      "api_model" => "gemini-2.5-pro",
      "api_key_env" => "GEMINI_API_KEY",
      "openrouter_model" => "google/gemini-2.5-pro",
      "surrogate_id" => "qwen3-8b"
    },
    "gemini-3-pro" => %{
      "model_id" => "gemini-3-pro",
      "model_label" => "gemini-3-pro",
      "kind" => "frontier_target",
      "api_provider" => "gemini",
      "api_model" => "gemini-3-pro",
      "api_key_env" => "GEMINI_API_KEY",
      "openrouter_model" => "google/gemini-3-pro",
      "surrogate_id" => "qwen3-8b"
    }
  }

  @profiles_by_hf_model Map.new(@open_weight_profiles, fn {_id, profile} ->
                          {profile["hf_model"], profile}
                        end)

  @doc """
  Resolves the immutable target profile for `(preferred_model, eval_hf_model)`.

  For frontier targets, checks whether the native provider API key (or
  `OPENROUTER_API_KEY` fallback) is configured in the environment. When present,
  returns a direct `engine: "frontier_api"` profile; otherwise returns the
  declared open-weight Colab surrogate profile tagged with
  `evaluation_mode: "surrogate"` and `requested_model`.
  """
  @spec resolve(String.t() | nil, String.t() | nil, (String.t() -> String.t() | nil)) ::
          map() | nil
  def resolve(preferred_model, eval_hf_model, env_fn \\ &System.get_env/1) do
    norm_id = normalize(preferred_model)
    norm_hf = normalize_exact(eval_hf_model)

    cond do
      is_binary(norm_id) and Map.has_key?(@frontier_profiles, norm_id) ->
        resolve_frontier(Map.fetch!(@frontier_profiles, norm_id), env_fn)

      is_binary(norm_id) and Map.has_key?(@open_weight_profiles, norm_id) ->
        Map.fetch!(@open_weight_profiles, norm_id)
        |> Map.put("evaluation_mode", "direct_open_weight")

      is_binary(norm_hf) and Map.has_key?(@profiles_by_hf_model, norm_hf) ->
        Map.fetch!(@profiles_by_hf_model, norm_hf)
        |> Map.put("evaluation_mode", "direct_open_weight")

      true ->
        nil
    end
  end

  @doc """
  Resolves whether a Skill job's measuring steps (`Baseline`, `Selection`,
  `FinalTest`) should execute via unified `TargetEval` (`colab_transformers` or
  `frontier_api`) rather than loopback local Ollama.

  Returns `nil` when local Ollama should be used (legacy orders, or
  `nemotron-3-nano-4b` when local Ollama already serves Nemotron).
  """
  @spec certifying_target_for_job(struct(), keyword(), (String.t() -> String.t() | nil)) ::
          map() | nil
  def certifying_target_for_job(job, ollama_cfg, env_fn \\ &System.get_env/1)

  def certifying_target_for_job(
        %{runbook: %{skills_pilot_offer: offer} = runbook},
        ollama_cfg,
        env_fn
      )
      when ManagedOrder.is_colab_skill_offer(offer) do
    preferred = runbook.preferred_model
    ollama_model = String.downcase(to_string(ollama_cfg[:model] || ""))

    if local_nemotron_match?(preferred, ollama_model) do
      nil
    else
      preferred
      |> resolve(runbook.eval_hf_model, env_fn)
      |> certifying_target_from_profile()
    end
  end

  def certifying_target_for_job(_job, _ollama_cfg, _env_fn), do: nil

  defp local_nemotron_match?(preferred, ollama_lower),
    do:
      normalize(preferred) == "nemotron-3-nano-4b" and String.contains?(ollama_lower, "nemotron")

  defp certifying_target_from_profile(%{"engine" => "frontier_api"} = profile) do
    %{
      "target_profile" => profile,
      "eval_engine" => "frontier_api",
      "model" => profile["model_label"],
      "env_vars" => [profile["api_key_env"]]
    }
  end

  defp certifying_target_from_profile(%{"engine" => "transformers"} = profile) do
    raw_policy = Application.get_env(:uplift_factory, :skills_colab_policy, %{})
    {gpu, policy} = select_certified_policy(raw_policy, profile["required_gpu"])

    if map_size(policy) > 0 do
      %{
        "target_profile" => profile,
        "eval_engine" => "colab_transformers",
        "model" => profile["hf_model"],
        "gpu" => gpu,
        "policy" => policy,
        "env_vars" => []
      }
    end
  end

  defp certifying_target_from_profile(_profile), do: nil

  @doc "Builds the explicit target evaluation contract recorded in receipts and reports."
  @spec contract(String.t() | nil, String.t() | nil, map() | nil, String.t(), boolean()) :: map()
  def contract(preferred_model, eval_hf_model, profile, ollama_model, batch_certify_enabled?) do
    contract_for_profile(
      profile,
      preferred_model,
      eval_hf_model,
      ollama_model,
      batch_certify_enabled?
    )
  end

  defp contract_for_profile(
         %{"engine" => "frontier_api"} = p,
         preferred_model,
         _eval_hf_model,
         ollama_model,
         batch_certify_enabled?
       ) do
    %{
      "preferred_model" => preferred_model,
      "evaluation_mode" => "direct_frontier_api",
      "working_eval_engine" => "frontier_api",
      "working_eval_model" => p["api_model"],
      "working_eval_profile_tested" => true,
      "certifying_eval_engine" =>
        if(batch_certify_enabled?, do: "frontier_api", else: "local_ollama"),
      "certifying_eval_model" =>
        if(batch_certify_enabled?, do: p["api_model"], else: ollama_model),
      "certifying_eval_matches_target" => batch_certify_enabled?
    }
  end

  defp contract_for_profile(
         %{"engine" => "transformers", "evaluation_mode" => "surrogate"} = p,
         preferred_model,
         _eval_hf_model,
         ollama_model,
         batch_certify_enabled?
       ) do
    %{
      "preferred_model" => preferred_model,
      "evaluation_mode" => "surrogate",
      "surrogate_model" => p["hf_model"],
      "working_eval_engine" => "colab_transformers",
      "working_eval_model" => p["hf_model"],
      "working_eval_profile_tested" => true,
      "certifying_eval_engine" =>
        if(batch_certify_enabled?, do: "colab_transformers", else: "local_ollama"),
      "certifying_eval_model" =>
        if(batch_certify_enabled?, do: p["hf_model"], else: ollama_model),
      "certifying_eval_matches_target" => false,
      "certifying_matches_working_surrogate" => batch_certify_enabled?
    }
  end

  defp contract_for_profile(
         %{"engine" => "transformers"} = p,
         preferred_model,
         _eval_hf_model,
         ollama_model,
         batch_certify_enabled?
       ) do
    local_match? = local_nemotron_match?(preferred_model, String.downcase(ollama_model || ""))
    use_colab_cert? = not local_match? and batch_certify_enabled?

    %{
      "preferred_model" => preferred_model,
      "evaluation_mode" => "direct_open_weight",
      "working_eval_engine" => "colab_transformers",
      "working_eval_model" => p["hf_model"],
      "working_eval_profile_tested" => true,
      "certifying_eval_engine" =>
        if(use_colab_cert?, do: "colab_transformers", else: "local_ollama"),
      "certifying_eval_model" => if(use_colab_cert?, do: p["hf_model"], else: ollama_model),
      "certifying_eval_matches_target" => local_match? or batch_certify_enabled?
    }
  end

  defp contract_for_profile(
         nil,
         preferred_model,
         eval_hf_model,
         ollama_model,
         _batch_certify_enabled?
       ) do
    has_hf? = is_binary(eval_hf_model) and String.trim(eval_hf_model) != ""

    %{
      "preferred_model" => preferred_model,
      "evaluation_mode" => if(has_hf?, do: "unprofiled", else: "local_ollama"),
      "working_eval_engine" => if(has_hf?, do: "colab_transformers", else: "local_ollama"),
      "working_eval_model" => if(has_hf?, do: eval_hf_model, else: ollama_model),
      "working_eval_profile_tested" => not has_hf?,
      "certifying_eval_engine" => "local_ollama",
      "certifying_eval_model" => ollama_model,
      "certifying_eval_matches_target" => not has_hf?
    }
  end

  @doc "Selects the smallest certified Colab policy covering `target_gpu` without downgrading VRAM."
  @spec select_certified_policy(map(), String.t()) :: {String.t(), map()}
  def select_certified_policy(_policy, "UNPROFILED"), do: {"UNPROFILED", %{}}

  def select_certified_policy(%{"tier" => _} = single, target_gpu) do
    cert_gpu = Map.get(single, "gpu") || Map.get(single, "tier") || "T4"

    if target_gpu == "T4" and cert_gpu in ["T4", "L4"] do
      {cert_gpu, Map.put(single, "gpu", cert_gpu)}
    else
      {target_gpu, Map.put_new(single, "gpu", cert_gpu)}
    end
  end

  def select_certified_policy(%{} = by_gpu, target_gpu) when map_size(by_gpu) > 0 do
    candidates =
      case target_gpu do
        "T4" -> ["T4", "L4", "A100"]
        "L4" -> ["L4", "A100"]
        "A100" -> ["A100", "H100"]
        other -> [other]
      end

    case Enum.find(candidates, &is_map(Map.get(by_gpu, &1))) do
      nil -> {target_gpu, %{}}
      chosen -> {chosen, by_gpu |> Map.fetch!(chosen) |> Map.put("gpu", chosen)}
    end
  end

  def select_certified_policy(_empty, target_gpu), do: {target_gpu, %{}}

  defp resolve_frontier(meta, env_fn) do
    native_key = present_env?(env_fn.(meta["api_key_env"]))
    openrouter_key = present_env?(env_fn.("OPENROUTER_API_KEY"))
    effort = meta["default_effort"] || "high"

    cond do
      native_key ->
        %{
          "model_id" => meta["model_id"],
          "model_label" => meta["model_label"],
          "kind" => "frontier_target",
          "engine" => "frontier_api",
          "evaluation_mode" => "direct_frontier_api",
          "api_provider" => meta["api_provider"],
          "api_model" => meta["api_model"],
          "api_key_env" => meta["api_key_env"],
          "effort" => effort,
          "thinking_mode" => if(effort == "high", do: "enabled", else: "disabled"),
          "temperature" => 0.0,
          "certify_temperature" => 0.7,
          "certify_top_p" => 0.9,
          "top_p" => 0.95,
          "max_new_tokens" => 512,
          "required_gpu" => "L4"
        }

      openrouter_key and is_binary(meta["openrouter_model"]) ->
        %{
          "model_id" => meta["model_id"],
          "model_label" => meta["model_label"],
          "kind" => "frontier_target",
          "engine" => "frontier_api",
          "evaluation_mode" => "direct_frontier_api",
          "api_provider" => "openrouter",
          "api_model" => meta["openrouter_model"],
          "api_key_env" => "OPENROUTER_API_KEY",
          "effort" => effort,
          "thinking_mode" => if(effort == "high", do: "enabled", else: "disabled"),
          "temperature" => 0.0,
          "certify_temperature" => 0.7,
          "certify_top_p" => 0.9,
          "top_p" => 0.95,
          "max_new_tokens" => 512,
          "required_gpu" => "L4"
        }

      true ->
        surrogate = Map.fetch!(@open_weight_profiles, meta["surrogate_id"])

        Map.merge(surrogate, %{
          "requested_model" => meta["model_id"],
          "requested_kind" => "frontier_target",
          "evaluation_mode" => "surrogate"
        })
    end
  end

  defp present_env?(val) when is_binary(val), do: String.trim(val) != ""
  defp present_env?(_), do: false

  @model_aliases %{
    "qwen4" => "qwen4-35b-a3b",
    "gemini-4-neon-high" => "gemini-4-neon",
    "opus-5.5" => "claude-opus-5-5",
    "opus-5-5" => "claude-opus-5-5",
    "fable-5.2" => "claude-fable-5-2",
    "fable-5-2" => "claude-fable-5-2",
    "claude-fable-5.2" => "claude-fable-5-2",
    "astra-6.2" => "gpt-6.2-astra",
    "astra-6-2" => "gpt-6.2-astra",
    "sol-6.2" => "gpt-6.2-sol",
    "sol-6-2" => "gpt-6.2-sol"
  }

  defp normalize(val) when is_binary(val) do
    case val |> String.trim() |> String.downcase() do
      "" -> nil
      normalized -> Map.get(@model_aliases, normalized, normalized)
    end
  end

  defp normalize(_), do: nil

  defp normalize_exact(val) when is_binary(val) do
    case String.trim(val) do
      "" -> nil
      other -> other
    end
  end

  defp normalize_exact(_), do: nil
end
