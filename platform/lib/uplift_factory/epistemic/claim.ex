defmodule UpliftFactory.Epistemic.Claim do
  @moduledoc """
  Surviving primary candidate or sideways/dual breakthrough claim
  (`epistemic_claims`) enforcing B.6 Route-Around-the-Claimant verification:

  - Every claim MUST name `first_unjustified_step`.
  - `blind_review_packet/2` physically strips `claimant_id`, reasoning narrative,
    `first_unjustified_step`, and sibling reviews before dispatching to failure-mode
    reviewers.
  - `record_blind_review` rejects claimant self-review and duplicate reviewers
    across failure modes; only clearing all required failure modes advances the
    claim to `:pending_reproduction` (or `:sideways_cleared` for sideways leads).
  - `record_reproduction` rejects the claimant and all prior reviewers, requiring
    a fresh independent agent to confirm the claim from statement + artifact alone.
  """

  use Ash.Resource,
    domain: UpliftFactory.Epistemic,
    data_layer: AshPostgres.DataLayer,
    authorizers: [Ash.Policy.Authorizer]

  alias UpliftFactory.Epistemic.ReviewerCalibration

  @states [
    :pending_blind_review,
    :blind_review_failed,
    :sideways_cleared,
    :pending_reproduction,
    :reproduction_failed,
    :verified_promoted
  ]

  postgres do
    table "epistemic_claims"
    repo(UpliftFactory.Repo)
  end

  attributes do
    uuid_primary_key :id

    attribute :kind, :atom,
      allow_nil?: false,
      default: :primary,
      public?: true,
      constraints: [one_of: [:primary, :sideways_dual]]

    attribute :seed_id, :string, allow_nil?: false, public?: true, constraints: [max_length: 120]
    attribute :wave, :integer, allow_nil?: false, default: 1, public?: true

    attribute :mechanism_family, :string,
      allow_nil?: false,
      public?: true,
      constraints: [max_length: 120]

    attribute :claimant_id, :string,
      allow_nil?: false,
      public?: true,
      constraints: [max_length: 120]

    attribute :claim_statement, :string,
      allow_nil?: false,
      public?: true,
      constraints: [max_length: 2000]

    attribute :first_unjustified_step, :string,
      allow_nil?: false,
      public?: true,
      constraints: [min_length: 4, max_length: 1000]

    attribute :artifact_path, :string,
      allow_nil?: false,
      public?: true,
      constraints: [max_length: 512]

    attribute :artifact_sha256, :string,
      allow_nil?: false,
      public?: true,
      constraints: [max_length: 128]

    attribute :control_metrics, :map, allow_nil?: false, default: %{}, public?: true
    attribute :sideways_origin, :map, public?: true

    attribute :required_failure_modes, {:array, :string},
      allow_nil?: false,
      default: ["evaluator_exploit_or_leakage", "statistical_unit_mirage"],
      public?: true

    attribute :reviews, {:array, :map}, allow_nil?: false, default: [], public?: true
    attribute :reproduction, :map, public?: true

    attribute :state, :atom,
      allow_nil?: false,
      default: :pending_blind_review,
      public?: true,
      constraints: [one_of: @states]

    timestamps(public?: true)
  end

  relationships do
    belongs_to :campaign, UpliftFactory.Epistemic.Campaign, allow_nil?: false, public?: true
  end

  @doc "Builds a scrubbed payload for a blind failure-mode reviewer (no claimant or sibling info)."
  @spec blind_review_packet(%__MODULE__{}, String.t(), map()) ::
          {:ok, map()} | {:error, String.t()}
  def blind_review_packet(%__MODULE__{} = claim, failure_mode, shared_controls \\ %{}) do
    if failure_mode in (claim.required_failure_modes || []) do
      {:ok,
       %{
         "claim_id" => claim.id,
         "kind" => to_string(claim.kind),
         "assigned_failure_mode" => failure_mode,
         "claim_statement" => claim.claim_statement,
         "artifact_path" => claim.artifact_path,
         "artifact_sha256" => claim.artifact_sha256,
         "control_metrics" => claim.control_metrics,
         "shared_controls" => shared_controls
       }}
    else
      {:error, "failure_mode #{inspect(failure_mode)} is not assigned to claim #{claim.id}"}
    end
  end

  @doc "Builds a minimal reproduction packet containing ONLY artifact + claim statement + controls."
  @spec reproducer_packet(%__MODULE__{}, map()) :: {:ok, map()} | {:error, String.t()}
  def reproducer_packet(%__MODULE__{} = claim, shared_controls \\ %{}) do
    if claim.state in [:pending_reproduction, :sideways_cleared] do
      {:ok,
       %{
         "claim_id" => claim.id,
         "claim_statement" => claim.claim_statement,
         "artifact_path" => claim.artifact_path,
         "artifact_sha256" => claim.artifact_sha256,
         "shared_controls" => shared_controls
       }}
    else
      {:error, "claim #{claim.id} is #{claim.state}; must clear blind failure-mode reviews first"}
    end
  end

  actions do
    defaults [:read]

    read :for_campaign do
      argument :campaign_id, :uuid, allow_nil?: false
      filter expr(campaign_id == ^arg(:campaign_id))
      prepare build(sort: [inserted_at: :desc])
    end

    create :submit do
      accept [
        :campaign_id,
        :kind,
        :seed_id,
        :wave,
        :mechanism_family,
        :claimant_id,
        :claim_statement,
        :first_unjustified_step,
        :artifact_path,
        :artifact_sha256,
        :control_metrics,
        :sideways_origin,
        :required_failure_modes
      ]

      change fn changeset, _context ->
        modes = Ash.Changeset.get_attribute(changeset, :required_failure_modes) || []

        if modes |> Enum.uniq() |> length() < 2 do
          Ash.Changeset.add_error(changeset,
            field: :required_failure_modes,
            message: "route-around-the-claimant requires at least 2 distinct failure modes"
          )
        else
          changeset
        end
      end
    end

    update :record_blind_review do
      require_atomic? false
      argument :reviewer_id, :string, allow_nil?: false
      argument :failure_mode, :string, allow_nil?: false
      argument :joint_status, :string, allow_nil?: false
      argument :concrete_probe_run, :string, allow_nil?: false
      argument :failure_found, :string, allow_nil?: false
      argument :residual_uncertainty, :string, allow_nil?: false
      argument :verification_check, :map, allow_nil?: false
      argument :retired_reviewer_ids, {:array, :string}, default: []

      change fn changeset, _context ->
        reviewer_id = Ash.Changeset.get_argument(changeset, :reviewer_id)
        mode = Ash.Changeset.get_argument(changeset, :failure_mode)
        joint_status = Ash.Changeset.get_argument(changeset, :joint_status)
        raw_check = Ash.Changeset.get_argument(changeset, :verification_check)
        retired_ids = Ash.Changeset.get_argument(changeset, :retired_reviewer_ids) || []
        claim = changeset.data
        reviews = claim.reviews || []
        existing_reviewers = Enum.map(reviews, &Map.get(&1, "reviewer_id"))
        existing_modes = Enum.map(reviews, &Map.get(&1, "failure_mode"))

        case ReviewerCalibration.validate_verification_check(raw_check) do
          {:error, reason} ->
            Ash.Changeset.add_error(changeset, field: :reviews, message: reason)

          {:ok, validated_check} ->
            apply_blind_review(
              changeset,
              %{
                claim: claim,
                reviews: reviews,
                existing_reviewers: existing_reviewers,
                existing_modes: existing_modes,
                reviewer_id: reviewer_id,
                mode: mode,
                joint_status: joint_status,
                retired_ids: retired_ids,
                verification_check: validated_check
              }
            )
        end
      end
    end

    update :record_reproduction do
      require_atomic? false
      argument :reproducer_id, :string, allow_nil?: false
      argument :reproduced, :boolean, allow_nil?: false
      argument :measured_baseline, :map, allow_nil?: false
      argument :measured_candidate, :map, allow_nil?: false
      argument :discrepancy, :string, allow_nil?: false
      argument :verdict, :string, allow_nil?: false

      change fn changeset, _context ->
        reproducer_id = Ash.Changeset.get_argument(changeset, :reproducer_id)
        reproduced = Ash.Changeset.get_argument(changeset, :reproduced)
        verdict = Ash.Changeset.get_argument(changeset, :verdict)
        claim = changeset.data
        reviewer_ids = Enum.map(claim.reviews || [], &Map.get(&1, "reviewer_id"))

        cond do
          claim.state not in [:pending_reproduction, :sideways_cleared] ->
            Ash.Changeset.add_error(changeset,
              field: :state,
              message: "claim #{claim.id} must clear blind review before independent reproduction"
            )

          verdict not in ["promote", "reject", "inconclusive"] ->
            Ash.Changeset.add_error(changeset,
              field: :reproduction,
              message: "invalid reproduction verdict #{inspect(verdict)}"
            )

          reproducer_id == claim.claimant_id or reproducer_id in reviewer_ids ->
            Ash.Changeset.add_error(changeset,
              field: :reproduction,
              message: "reproducer must be a fresh agent disjoint from claimant and reviewers"
            )

          true ->
            repro = %{
              "reproducer_id" => reproducer_id,
              "reproduced" => reproduced,
              "measured_baseline" => Ash.Changeset.get_argument(changeset, :measured_baseline),
              "measured_candidate" => Ash.Changeset.get_argument(changeset, :measured_candidate),
              "discrepancy" => Ash.Changeset.get_argument(changeset, :discrepancy),
              "verdict" => verdict,
              "timestamp" => DateTime.utc_now() |> DateTime.to_iso8601()
            }

            next_state =
              if reproduced and verdict == "promote",
                do: :verified_promoted,
                else: :reproduction_failed

            changeset
            |> Ash.Changeset.force_change_attribute(:reproduction, repro)
            |> Ash.Changeset.force_change_attribute(:state, next_state)
        end
      end
    end
  end

  defp apply_blind_review(changeset, ctx) do
    case check_review_rules(ctx) do
      {:error, field, message} ->
        Ash.Changeset.add_error(changeset, field: field, message: message)

      :ok ->
        review = %{
          "reviewer_id" => ctx.reviewer_id,
          "failure_mode" => ctx.mode,
          "joint_status" => ctx.joint_status,
          "concrete_probe_run" => Ash.Changeset.get_argument(changeset, :concrete_probe_run),
          "failure_found" => Ash.Changeset.get_argument(changeset, :failure_found),
          "residual_uncertainty" => Ash.Changeset.get_argument(changeset, :residual_uncertainty),
          "verification_check" => ctx.verification_check,
          "timestamp" => DateTime.utc_now() |> DateTime.to_iso8601()
        }

        next_reviews = ctx.reviews ++ [review]
        next_state = compute_post_review_state(ctx.claim, next_reviews, ctx.joint_status)

        changeset
        |> Ash.Changeset.force_change_attribute(:reviews, next_reviews)
        |> Ash.Changeset.force_change_attribute(:state, next_state)
    end
  end

  defp check_review_rules(ctx) do
    with :ok <- check_review_state(ctx),
         :ok <- check_reviewer_eligibility(ctx) do
      check_review_mode(ctx)
    end
  end

  defp check_review_state(%{claim: claim, joint_status: joint_status}) do
    cond do
      claim.state not in [:pending_blind_review, :blind_review_failed] ->
        {:error, :state,
         "claim is in state #{claim.state}, not pending_blind_review or blind_review_failed"}

      joint_status not in ["cleared", "broken", "uncertain"] ->
        {:error, :reviews, "invalid joint_status #{inspect(joint_status)}"}

      true ->
        :ok
    end
  end

  defp check_reviewer_eligibility(%{claim: claim} = ctx) do
    cond do
      ctx.reviewer_id in ctx.retired_ids ->
        {:error, :reviews,
         "reviewer #{ctx.reviewer_id} is retired due to noisy over-objection calibration"}

      ctx.reviewer_id == claim.claimant_id ->
        {:error, :reviews, "route around the claimant: claimant cannot review own claim"}

      ctx.reviewer_id in ctx.existing_reviewers ->
        {:error, :reviews, "blind reviewers must be independent agents"}

      true ->
        :ok
    end
  end

  defp check_review_mode(%{claim: claim, mode: mode, existing_modes: existing_modes}) do
    cond do
      mode not in (claim.required_failure_modes || []) ->
        {:error, :reviews, "failure_mode #{mode} not assigned to this claim"}

      mode in existing_modes ->
        {:error, :reviews, "failure_mode #{mode} was already reviewed"}

      true ->
        :ok
    end
  end

  defp compute_post_review_state(claim, reviews, status) do
    cond do
      status == "broken" or Enum.any?(reviews, &(Map.get(&1, "joint_status") == "broken")) ->
        :blind_review_failed

      all_required_modes_cleared?(claim, reviews) ->
        if claim.kind == :sideways_dual, do: :sideways_cleared, else: :pending_reproduction

      true ->
        :pending_blind_review
    end
  end

  defp all_required_modes_cleared?(claim, reviews) do
    cleared =
      reviews
      |> Enum.filter(&(Map.get(&1, "joint_status") == "cleared"))
      |> Enum.map(&Map.get(&1, "failure_mode"))
      |> MapSet.new()

    required = MapSet.new(claim.required_failure_modes || [])
    MapSet.subset?(required, cleared)
  end

  policies do
    policy always() do
      authorize_if actor_attribute_equals(:role, :system)
      authorize_if RegentAgents.Checks.Admin
    end
  end
end
