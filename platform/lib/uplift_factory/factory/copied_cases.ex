defmodule UpliftFactory.Factory.CopiedCases do
  @moduledoc """
  Whether a revision of a Skill copied its job's working cases. The plain
  rewrite (`UpliftFactory.Factory.Rewrite`) and SkillOpt's revision
  (`UpliftFactory.Factory.Improvement`) learn from the working cases, and a
  revision is rules and guidance for tasks like them, never the cases
  themselves: a revised SKILL.md that holds a working case's prompt or right
  answer, and the Skill as it arrived does not, copied it. Such a revision is
  refused as a candidate: its step records what it copied (`copied`), the
  selection does not measure it (`UpliftFactory.Factory.Selection`), and the
  report says so.

  The texts are compared after the same normalising: Unicode NFKC, lower
  case, and every run of white space one space. A prompt counts wherever it
  appears; an answer only whole, with no letter or digit either side of it,
  so an answer inside a longer word is not a copy.
  """

  alias UpliftFactory.Factory.Job.CaseFiles
  alias UpliftFactory.Factory.{SkillTerms, Workspace}

  @parts ~w(prompt answer)

  @doc """
  What the revised Skill in `folder` copied from `job`'s working cases: each
  case and part (`"prompt"` or `"answer"`) its SKILL.md holds and the Skill as
  it arrived does not, in the cases' order. The job is loaded with its project.
  """
  @spec copied(UpliftFactory.Factory.Job.t(), Path.t()) :: [%{String.t() => String.t()}]
  def copied(%{project: %{workspace: workspace}} = job, folder) do
    original = skill(Path.join(workspace, Workspace.intake(job.id, "skill")))
    revised = skill(folder)

    workspace
    |> Path.join(SkillTerms.folder(job.id, :working))
    |> CaseFiles.files()
    |> Enum.map(&CaseFiles.read/1)
    |> Enum.reject(&is_nil/1)
    |> Enum.flat_map(fn case_file ->
      for part <- @parts,
          copied?(revised, original, case_file[part], part),
          do: %{"case" => case_file["id"], "part" => part}
    end)
  end

  @doc "Whether the revision a step's `summary` records was refused for copying working cases."
  @spec refused?(map()) :: boolean()
  def refused?(summary), do: not match?(%{"copied" => []}, summary)

  @doc ~S|What a revision copied, in words: "the prompts of a, b; the answer of how-we-ship".|
  @spec words([map()]) :: String.t()
  def words(copies) do
    @parts
    |> Enum.map(fn part -> {part, for(%{"part" => ^part, "case" => id} <- copies, do: id)} end)
    |> Enum.reject(fn {_part, ids} -> ids == [] end)
    |> Enum.map_join("; ", fn
      {part, [id]} -> "the #{part} of #{id}"
      {part, ids} -> "the #{part}s of #{Enum.join(ids, ", ")}"
    end)
  end

  defp copied?(revised, original, text, "answer") do
    norm = normalise(text)

    if checkable_answer?(norm) do
      pattern = pattern(norm, "answer")
      Regex.match?(pattern, revised) and not Regex.match?(pattern, original)
    else
      false
    end
  end

  defp copied?(revised, original, text, "prompt") do
    norm = normalise(text)

    if norm == "" do
      false
    else
      pattern = pattern(norm, "prompt")
      Regex.match?(pattern, revised) and not Regex.match?(pattern, original)
    end
  end

  # Short generic classification/boolean labels (e.g., "yes", "no", "refund",
  # "billing", "tier 2") are part of the task's output vocabulary and valid
  # Skill rules must be allowed to name them. Only flag answers that are long
  # enough to be case-specific or contain case-specific numeric/identifier data.
  defp checkable_answer?(""), do: false

  defp checkable_answer?(norm) do
    String.length(norm) >= 24 or
      Enum.count_until(String.split(norm), 4) == 4 or
      Regex.match?(~r/\d+\.\d+|\d{4,}/, norm) or
      String.contains?(norm, "@")
  end

  defp pattern(text, "prompt"), do: Regex.compile!(Regex.escape(text), "u")

  defp pattern(text, "answer"),
    do: Regex.compile!("(?<![\\p{L}\\p{N}])" <> Regex.escape(text) <> "(?![\\p{L}\\p{N}])", "u")

  # A Skill folder's SKILL.md, normalised. The folder is the job's own, in its
  # project's workspace.
  # sobelow_skip ["Traversal.FileModule"]
  defp skill(folder), do: folder |> Path.join("SKILL.md") |> File.read!() |> normalise()

  defp normalise(text) do
    text
    |> :unicode.characters_to_nfkc_binary()
    |> String.replace(~r/\p{Cf}/u, "")
    |> String.downcase()
    |> String.split()
    |> Enum.join(" ")
  end
end
