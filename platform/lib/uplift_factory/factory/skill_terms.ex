defmodule UpliftFactory.Factory.SkillTerms do
  @moduledoc """
  What a Skill job agrees beside its success (`UpliftFactory.Factory.Success`):
  how its cases are split, and the rules its selection and its final test
  follow. Kept on its job (`UpliftFactory.Factory.Job`, `:agree_skill`) and,
  like the agreement, never changed.

  The cases are split once, at agreement, into three sets, each in its own
  folder of the job's intake (`folder/2`): the working cases, the only ones the
  baseline measures and the improvements learn from; the selection cases, on
  which the candidates are measured to choose one; and the final cases,
  untouched until the job's one final test. The split is seeded by the job's
  id (`seed`): the cases are ordered by the sha256 of the seed, a colon and
  their id, the first of them, the agreed final share of all of them rounded,
  are the final cases, the next, the selection share rounded, the selection
  cases, and the rest the working cases (`split/4`, `sizes/3`). `split_sha256` is the
  sha256 of the split itself (`digest/2`), so anyone can recompute and check
  it.

  The selection rule (`measure`, `candidates`): the candidate that solves the
  most attempts at the selection cases is chosen, a tie going to the earlier in
  `candidates`, the original, then the plain rewrite, then SkillOpt's revision;
  so a revision is chosen over the original only when it solves more. A
  revision that copied a working case's prompt or answer is refused and not
  measured (`UpliftFactory.Factory.CopiedCases`). The
  final test's verdict: improved when the chosen revision solves more attempts
  at the final cases than the original, by more than chance (the chance test's
  p value below `level`); inconclusive within chance; not improved when the
  original was kept, or the revision did worse by more than chance.

  With the split, the agreement records how large a difference its final test
  can tell from chance, from the number of final cases and the agreed repeats
  (`smallest_difference` and `sure_difference`, `UpliftFactory.Factory.Sizing`):
  a small final test is warned of, not refused.

  It also records the improver that revises the Skill, the plain rewrite's
  model and SkillOpt's optimiser (`improver`, `UpliftFactory.Factory.Improver`).
  """

  use Ash.Resource, data_layer: :embedded

  alias UpliftFactory.Factory.{Measurement, Sizing, Workspace}

  @candidates ["original", "rewrite", "skillopt"]

  attributes do
    attribute :seed, :string, allow_nil?: false, public?: true
    attribute :working, {:array, :string}, allow_nil?: false, public?: true
    attribute :selection, {:array, :string}, allow_nil?: false, public?: true
    attribute :final, {:array, :string}, allow_nil?: false, public?: true
    attribute :split_sha256, :string, allow_nil?: false, public?: true

    attribute :measure, :atom,
      allow_nil?: false,
      public?: true,
      constraints: [one_of: [:solved_attempts]]

    attribute :candidates, {:array, :string}, allow_nil?: false, public?: true
    attribute :level, :float, allow_nil?: false, public?: true
    attribute :smallest_difference, :integer, public?: true
    attribute :sure_difference, :integer, public?: true

    attribute :rounds, :integer,
      allow_nil?: false,
      default: 1,
      public?: true,
      constraints: [min: 1]

    attribute :edit_budget, :integer,
      allow_nil?: false,
      default: 4,
      public?: true,
      constraints: [min: 1]

    attribute :improver, UpliftFactory.Factory.Improver, allow_nil?: false, public?: true
  end

  @doc """
  The terms agreed for the job `job_id` on the cases `ids`: their split by the
  `selection` and `final` shares, its digest, the rules, the sizing of a
  final test whose cases are each asked `repeats` times, and the `improver`
  that revises the Skill (`UpliftFactory.Factory.Improver.agreed/1`).
  """
  @spec agreed(String.t(), [String.t()], float(), float(), pos_integer(), map(), keyword()) ::
          map()
  def agreed(job_id, ids, selection, final, repeats, improver, opts \\ []) do
    split = split(job_id, ids, selection, final)

    split
    |> Map.merge(%{
      seed: job_id,
      split_sha256: digest(job_id, split),
      measure: :solved_attempts,
      candidates: @candidates,
      level: Measurement.level(),
      rounds: Keyword.get(opts, :rounds, 1),
      edit_budget: Keyword.get(opts, :edit_budget, 4),
      improver: improver
    })
    |> Map.merge(Sizing.sizing(length(split.final), repeats, Measurement.level()))
  end

  @doc """
  The cases `ids` split by `seed`, with the `selection` and `final` shares:
  each set's ids, sorted.
  """
  @spec split(String.t(), [String.t()], float(), float()) :: %{atom() => [String.t()]}
  def split(seed, ids, selection, final) do
    sizes = sizes(length(ids), selection, final)
    ordered = Enum.sort_by(ids, &:crypto.hash(:sha256, seed <> ":" <> &1))
    {final_ids, rest} = Enum.split(ordered, sizes.final)
    {selection_ids, working_ids} = Enum.split(rest, sizes.selection)

    %{
      working: Enum.sort(working_ids),
      selection: Enum.sort(selection_ids),
      final: Enum.sort(final_ids)
    }
  end

  @doc """
  How many of `count` cases each set gets at the `selection` and `final`
  shares: each share of them rounded, and the rest working cases.
  """
  @spec sizes(non_neg_integer(), float(), float()) :: %{atom() => integer()}
  def sizes(count, selection, final) do
    final_count = round(count * final)
    selection_count = round(count * selection)

    %{
      working: count - selection_count - final_count,
      selection: selection_count,
      final: final_count
    }
  end

  @doc """
  The sha256 of a split: its seed and each set's ids, as JSON with its keys in
  order (`final`, `seed`, `selection`, `working`).
  """
  @spec digest(String.t(), %{atom() => [String.t()]}) :: String.t()
  def digest(seed, split) do
    [
      {"final", split.final},
      {"seed", seed},
      {"selection", split.selection},
      {"working", split.working}
    ]
    |> Jason.OrderedObject.new()
    |> Jason.encode!()
    |> then(&:crypto.hash(:sha256, &1))
    |> Base.encode16(case: :lower)
  end

  @doc """
  The folder of the job `job_id`'s intake holding its cases of `set`
  (`:working`, `:selection` or `:final`), or those dropped since (`:dropped`),
  relative to its workspace.
  """
  @spec folder(String.t(), :working | :selection | :final | :dropped) :: Path.t()
  def folder(job_id, set), do: Workspace.intake(job_id, "#{set}-cases")
end
