defmodule UpliftFactory.Rooms.Message.AgentPost do
  @moduledoc """
  An agent's post, the same on every surface: `%{message: Message.present/1,
  replayed: boolean}`.

  The agent's `operation_id` is spent once (`UpliftFactory.Agents.Operation`, for
  the `room_post` capability), in the same transaction as the post, and before it. A reuse
  with the same room and text answers the message it posted (`replayed: true`)
  and posts nothing; a reuse with any other room or text is refused as
  `idempotency_conflict`; a reuse after that message was deleted is refused as
  `message_removed`, naming it. A post past the allowance is refused as
  `too_many_requests` with the seconds left of it, and leaves the key unspent.
  Of two calls with one key at once, the second
  waits on the first's row, finds it spent, and answers as a reuse. The
  message's id is made here, so the row can name it before the post is written.

  The key's fingerprint is taken from the text as the message stores it, so a
  retry with the text the first answer gave back replays it.

  Every caller passes the client address as `context: %{client_key: key}`,
  which the post's allowances count (`UpliftFactory.Rooms.Message.SetAuthor`).
  """

  use Ash.Resource.Actions.Implementation

  alias UpliftFactory.Actors.{Agent, System}
  alias UpliftFactory.Agents
  alias UpliftFactory.Agents.Operation
  alias UpliftFactory.Rooms
  alias UpliftFactory.Rooms.{Message, Refused, Room}
  alias UpliftFactory.Rooms.Message.SquashBlankLines

  @capability "room_post"

  @impl true
  def run(input, _opts, %{actor: %Agent{} = actor}) do
    %{room: slug, body: body, operation_id: key} = input.arguments
    fingerprint = Operation.fingerprint([slug, SquashBlankLines.squash(body)])

    case spent(actor, key) do
      {:ok, nil} -> post(slug, body, key, fingerprint, actor, input.context)
      {:ok, operation} -> reuse(operation, slug, fingerprint)
      {:error, error} -> {:error, error}
    end
  end

  # The key is spent first, so a second call with it waits on this row and never
  # reaches the post's own checks (the allowance before pairing, the write limits).
  # The write limits are meant to run before a transaction opens; here they run
  # inside the key's, on purpose, so the post's context says so.
  defp post(slug, body, key, fingerprint, actor, context) do
    id = Ash.UUID.generate()

    result =
      Ash.transact([Message, Operation], fn ->
        with {:ok, %Room{} = room} <- Rooms.get_room(slug),
             {:ok, _operation} <-
               Agents.record_operation(
                 %{
                   principal: actor.agent_id,
                   capability: @capability,
                   operation_key: key,
                   fingerprint: fingerprint,
                   result_id: id
                 },
                 actor: %System{}
               ),
             {:ok, message} <-
               Message
               |> Ash.Changeset.for_create(:post, %{room: room.slug, body: body},
                 actor: actor,
                 context: %{
                   client_key: Map.fetch!(context, :client_key),
                   warn_on_transaction_hooks?: false
                 }
               )
               |> Ash.Changeset.force_change_attribute(:id, id)
               |> Ash.create() do
          message
        else
          {:ok, nil} -> {:error, Refused.exception(code: "room_not_found")}
          {:error, error} -> {:error, error}
        end
      end)

    case result do
      {:ok, message} ->
        {:ok, %{message: Message.present(message), replayed: false}}

      {:error, error} ->
        case retry_after(error) do
          nil -> answer_spent(error, actor, key, slug, fingerprint)
          seconds -> {:error, Refused.exception(code: "too_many_requests", retry_after: seconds)}
        end
    end
  end

  # The seconds left of the allowance the post was refused by (`LimitWrites`).
  defp retry_after(%Ash.Error.Invalid{errors: errors}),
    do: Enum.find_value(errors, & &1.vars[:retry_after])

  defp retry_after(_error), do: nil

  # The key was spent by a call that committed while this one waited.
  defp answer_spent(error, actor, key, slug, fingerprint) do
    with true <- key_spent?(error),
         {:ok, operation} <- spent(actor, key) do
      reuse(operation, slug, fingerprint)
    else
      false -> {:error, error}
      {:error, error} -> {:error, error}
    end
  end

  defp key_spent?(%Ash.Error.Invalid{errors: errors}) do
    Enum.any?(
      errors,
      &match?(%Ash.Error.Changes.InvalidAttribute{field: :principal, private_vars: _}, &1)
    )
  end

  defp key_spent?(_error), do: false

  defp spent(actor, key),
    do: Agents.get_operation(actor.agent_id, @capability, key, actor: %System{})

  defp reuse(%Operation{fingerprint: fingerprint} = operation, slug, fingerprint) do
    case Rooms.get_room_message(slug, operation.result_id) do
      {:ok, %Message{} = message} -> {:ok, %{message: Message.present(message), replayed: true}}
      {:ok, nil} -> {:error, Refused.exception(code: "message_removed", id: operation.result_id)}
      {:error, error} -> {:error, error}
    end
  end

  defp reuse(_operation, _slug, _fingerprint),
    do: {:error, Refused.exception(code: "idempotency_conflict")}
end
