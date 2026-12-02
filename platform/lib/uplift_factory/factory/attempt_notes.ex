defmodule UpliftFactory.Factory.AttemptNotes do
  @moduledoc "Private before/after receipts from managed search. Candidate contents stay in the step workspace."
  alias UpliftFactory.Actors.System
  alias UpliftFactory.Factory

  def bind_order(%{"order_id" => id} = inputs) when is_binary(id), do: inputs

  def bind_order(inputs) do
    job = Factory.get_job!(inputs["job_id"], actor: %System{})
    Map.put(inputs, "order_id", job.external_order_id)
  end

  def attach(summary, dir) do
    with {:ok, notes} <- read(dir),
         true <- references_match?(summary["rounds"] || [], notes) do
      if notes == [], do: summary, else: Map.put(summary, "attempt_notes", notes)
    else
      _ -> Map.put(summary, "attempt_notes_invalid", true)
    end
  end

  defp references_match?(rounds, notes) do
    refs =
      for %{"plan" => plan, "result" => %{} = result} <- notes,
          into: MapSet.new(),
          do: {Jason.decode!(plan["body"])["attempt_id"], plan["sha256"], result["sha256"]}

    Enum.all?(rounds, fn
      %{"note" => %{"attempt_id" => id, "plan_sha256" => plan, "result_sha256" => result}} ->
        MapSet.member?(refs, {id, plan, result})

      row ->
        not Map.has_key?(row, "family")
    end)
  end

  # All paths come from the private step directory and validated UUIDs or digests.
  # sobelow_skip ["Traversal.FileModule"]
  def read(dir) do
    root = Path.join(dir, ".attempt-notes")

    case File.ls(root) do
      {:ok, files} -> collect(root, files)
      {:error, :enoent} -> {:ok, []}
      _ -> :error
    end
  end

  defp collect(root, files) do
    files
    |> Enum.filter(&match?({:ok, _}, Ecto.UUID.cast(&1)))
    |> Enum.reduce_while({:ok, []}, fn id, {:ok, rows} ->
      case receipt(root, id) do
        {:ok, time, row} -> {:cont, {:ok, [{time, row} | rows]}}
        :unstarted -> {:cont, {:ok, rows}}
        :error -> {:halt, :error}
      end
    end)
    |> case do
      {:ok, rows} -> {:ok, rows |> Enum.sort() |> Enum.map(&elem(&1, 1))}
      :error -> :error
    end
  end

  defp receipt(root, id) do
    with {:ok, plan, %{"attempt_id" => ^id, "started_at" => time} = input} <-
           capsule(root, id, "plan.json"),
         true <-
           artifact?(root, input["incumbent_sha256"]) and
             artifact?(root, input["test_inputs_sha256"]),
         {:ok, result} <- result(root, id, plan["sha256"]) do
      {:ok, time, %{"plan" => plan, "result" => result}}
    else
      {:error, :enoent} ->
        if File.exists?(Path.join([root, id, "result.json"])), do: :error, else: :unstarted

      _ ->
        :error
    end
  end

  defp result(root, id, sha) do
    case capsule(root, id, "result.json") do
      {:ok, envelope, %{"plan_sha256" => ^sha} = measured} ->
        if Enum.all?(~w(proposed_sha256 retained_sha256), &artifact?(root, measured[&1])),
          do: {:ok, envelope},
          else: :error

      {:error, :enoent} ->
        {:ok, nil}

      _ ->
        :error
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp capsule(root, id, filename) do
    with {:ok, bytes} <- File.read(Path.join([root, id, filename])),
         {:ok, %{"body" => body, "sha256" => sha} = envelope} <- Jason.decode(bytes),
         true <- is_binary(body) and digest(body) == sha,
         {:ok, %{} = receipt} <- Jason.decode(body) do
      {:ok, envelope, receipt}
    end
  end

  # sobelow_skip ["Traversal.FileModule"]
  defp artifact?(root, sha) when is_binary(sha) and byte_size(sha) == 64 do
    with true <- Regex.match?(~r/\A[0-9a-f]{64}\z/, sha),
         {:ok, bytes} <- File.read(Path.join([root, "artifacts", sha])) do
      digest(bytes) == sha
    else
      _ -> false
    end
  end

  defp artifact?(_, _), do: false
  defp digest(bytes), do: :sha256 |> :crypto.hash(bytes) |> Base.encode16(case: :lower)
end
