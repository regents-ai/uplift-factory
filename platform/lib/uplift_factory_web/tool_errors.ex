defmodule UpliftFactoryWeb.ToolErrors do
  @moduledoc """
  What a hosted MCP tool says when its action refuses: the JSON the same refusal
  answers over HTTP, `{"error": {"code", "message", "hint"}}`, as the tool error's
  text (`AshAi.ToToolError`). A room's refusals take the rooms API's words
  (`UpliftFactoryWeb.RoomsController.refusal/1`), with the deleted message's `id`
  or the seconds in `retry_after` where the API sends them; a message left for the
  team takes the messages API's (`UpliftFactoryWeb.MessagesController.refusal/1`),
  with `details` for input it cannot take and the seconds in `retry_after` past
  its allowance; a connected app's
  identity refusal takes the site's own code and words, the library's
  `too_many_requests` with `retry_after` when it was asked to wait, or, when no
  answer came, the words every Regent site gives it.

  Input a tool's action cannot take is refused before AshAi runs it
  (`check_input/3`, the server's `tool_argument_transformer`), with the code the
  same input gets over HTTP: a room read's `room_not_found`, `invalid_limit`,
  `invalid_author_kind` or `invalid_cursor`, a room post's `invalid_message`
  with the same `details`, a pairing's `invalid_request` in the library's words
  (`RegentMCPAgents.pairing_input_refusal/0`), and another identity tool's
  `identity_request_refused`.
  A room read's input that is not an object, or names an input the read has
  not, is `invalid_input`. As AshAi reads it, a call without `input` sends none,
  which is how a tool listed with no inputs is called.
  """

  alias UpliftFactoryWeb.{FormErrors, MessagesController, RoomsController}

  @doc """
  Casts a hosted tool's `input` as its action takes it. Input it takes goes on to
  AshAi unchanged; any other is refused as `{:error, text}` with the HTTP code.
  """
  @spec check_input(AshAi.Tool.t(), term(), map()) :: {:ok, term()} | {:error, String.t()}
  def check_input(%AshAi.Tool{resource: resource, action: %{name: action}}, arguments, _context) do
    with %{} <- arguments,
         %{} = input <- arguments["input"] || %{},
         %{valid?: true} <- Ash.ActionInput.for_action(resource, action, input) do
      {:ok, arguments}
    else
      %Ash.ActionInput{errors: errors} ->
        {:error, refused(action, Ash.Error.Invalid.exception(errors: errors))}

      _not_an_object ->
        {:error, refused(action, Ash.Error.Invalid.exception(errors: []))}
    end
  end

  defp refused(:room_messages, error), do: room(RoomsController.page_refusal(error))

  defp refused(:agent_post, error),
    do: room("invalid_message", %{details: FormErrors.details(error)})

  defp refused(:agent_leave, error),
    do: message("invalid_message", %{details: FormErrors.details(error)})

  defp refused(:pair_identity, _error),
    do: Jason.encode!(%{error: RegentMCPAgents.pairing_input_refusal()})

  defp refused(_identity, _error), do: Jason.encode!(RegentMCPAgents.Tools.refusal())

  @doc "The rooms API's refusal `code`, with `extra` fields, as a tool error's text."
  @spec room(String.t(), map()) :: String.t()
  def room(code, extra \\ %{}) do
    {_status, message, hint} = RoomsController.refusal(code)
    Jason.encode!(%{error: Map.merge(%{code: code, message: message, hint: hint}, extra)})
  end

  @doc "The messages API's refusal `code`, with `extra` fields, as a tool error's text."
  @spec message(String.t(), map()) :: String.t()
  def message(code, extra \\ %{}) do
    {_status, message, hint} = MessagesController.refusal(code)
    Jason.encode!(%{error: Map.merge(%{code: code, message: message, hint: hint}, extra)})
  end
end

defimpl AshAi.ToToolError, for: UpliftFactory.Messages.Refused do
  def to_tool_error(%{code: "too_many_requests", retry_after: seconds}),
    do: UpliftFactoryWeb.ToolErrors.message("too_many_requests", %{retry_after: seconds})

  def to_tool_error(%{code: code}), do: UpliftFactoryWeb.ToolErrors.message(code)
end

defimpl AshAi.ToToolError, for: UpliftFactory.Rooms.Refused do
  def to_tool_error(%{code: "message_removed", id: id}),
    do: UpliftFactoryWeb.ToolErrors.room("message_removed", %{id: id})

  def to_tool_error(%{code: "too_many_requests", retry_after: seconds}),
    do: UpliftFactoryWeb.ToolErrors.room("too_many_requests", %{retry_after: seconds})

  def to_tool_error(%{code: code}), do: UpliftFactoryWeb.ToolErrors.room(code)
end

defimpl AshAi.ToToolError, for: UpliftFactory.Rooms.Message.PostedBeforePairing do
  def to_tool_error(_error), do: UpliftFactoryWeb.ToolErrors.room("posted_before_pairing")
end

defimpl AshAi.ToToolError, for: UpliftFactory.Rooms.Message.GuestPostsLimited do
  def to_tool_error(%{retry_after: seconds}),
    do: UpliftFactoryWeb.ToolErrors.room("guest_posts_limited", %{retry_after: seconds})
end

defimpl AshAi.ToToolError, for: UpliftFactory.Agents.Connection.Refused do
  def to_tool_error(%{error: %{} = error, retry_after: retry_after}),
    do: Jason.encode!(%{error: with_retry(error, retry_after)})

  def to_tool_error(%{wait: seconds}) when is_integer(seconds) do
    %{error: error} = RegentMCPAgents.Tools.wait(seconds)
    Jason.encode!(%{error: Map.put(error, :retry_after, seconds)})
  end

  def to_tool_error(_no_answer), do: Jason.encode!(RegentMCPAgents.Tools.refusal())

  defp with_retry(error, retry_after) when is_binary(retry_after) do
    case Integer.parse(retry_after) do
      {seconds, ""} -> Map.put(error, "retry_after", seconds)
      _not_seconds -> error
    end
  end

  defp with_retry(error, _none), do: error
end
