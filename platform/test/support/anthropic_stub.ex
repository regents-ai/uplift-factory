defmodule UpliftFactory.AnthropicStub do
  @moduledoc """
  Anthropic's Messages API standing in for the real one, on this machine, for
  Anthropic's own SDK to be pointed at: it answers only requests carrying its
  made-up `key` as a bearer token, and streams every message as the API does,
  as server-sent events. How the message ends is its `stop` (`:end_turn`,
  `:refusal`, `:max_tokens`, `:broken` or `:hang`): an answer holding `skill`,
  a refusal with no text, a reply cut off partway through, a stream that ends
  after its thinking, before the message does, or one that never ends, a
  ping every half second after its thinking until the asker hangs up. Each streams a thinking block
  first and reports the fixed token counts `tokens/0`, its thinking among the
  output; a broken one reports its input alone. Each request's method, path,
  Authorization header and decoded body are sent to the `test` process.
  """

  @behaviour Plug

  import Plug.Conn

  @input_tokens 1200
  @output_tokens 3000
  @thinking_tokens 2000

  @doc "The input, output and thinking tokens it reports for every message; output includes the thinking."
  @spec tokens() :: {pos_integer(), pos_integer(), pos_integer()}
  def tokens, do: {@input_tokens, @output_tokens, @thinking_tokens}

  @doc """
  Starts it under the test's supervisor on 127.0.0.1, at a free port, with
  `opts` (`:key`, `:skill`, `:stop`): its address, as the SDK's base address.
  """
  @spec start!(keyword()) :: String.t()
  def start!(opts) do
    server =
      ExUnit.Callbacks.start_supervised!(
        {Bandit,
         plug: {__MODULE__, Keyword.put(opts, :test, self())},
         ip: {127, 0, 0, 1},
         port: 0,
         startup_log: false}
      )

    {:ok, {_ip, port}} = ThousandIsland.listener_info(server)
    "http://127.0.0.1:#{port}"
  end

  @impl true
  def init(opts), do: opts

  @impl true
  def call(conn, opts) do
    {:ok, body, conn} = read_body(conn)
    authorization = get_req_header(conn, "authorization")
    send(opts[:test], {:anthropic_stub, conn.method, conn.request_path, authorization, decode(body)})

    cond do
      authorization != ["Bearer " <> opts[:key]] ->
        error(conn, 401, "authentication_error", "invalid x-api-key")

      conn.method == "POST" and conn.path_info == ["v1", "messages"] ->
        stream(conn, Jason.decode!(body), opts[:stop], opts[:skill])

      true ->
        error(conn, 404, "not_found_error", "not found")
    end
  end

  defp stream(conn, request, stop, skill) do
    conn =
      conn
      |> put_resp_content_type("text/event-stream")
      |> send_chunked(200)

    Enum.reduce_while(events(request, stop, skill), conn, fn {event, data}, conn ->
      case chunk(conn, "event: #{event}\ndata: #{Jason.encode!(data)}\n\n") do
        {:ok, conn} -> {:cont, conn}
        {:error, _closed} -> {:halt, conn}
      end
    end)
  end

  defp events(request, :broken, _skill), do: started(request)

  defp events(request, :hang, _skill), do: Stream.concat(started(request), Stream.repeatedly(&ping/0))

  defp events(request, stop, skill) do
    started(request) ++
      text(stop, skill) ++
      [
        {"message_delta",
         %{
           type: "message_delta",
           delta: %{stop_reason: stop, stop_sequence: nil, stop_details: details(stop)},
           usage: %{output_tokens: @output_tokens, output_tokens_details: %{thinking_tokens: @thinking_tokens}}
         }},
        {"message_stop", %{type: "message_stop"}}
      ]
  end

  # The message's start, with its input tokens, and its thinking.
  defp started(request) do
    [
      {"message_start",
       %{
         type: "message_start",
         message: %{
           id: "msg_stub",
           type: "message",
           role: "assistant",
           model: request["model"],
           content: [],
           stop_reason: nil,
           stop_sequence: nil,
           usage: %{
             input_tokens: @input_tokens,
             output_tokens: 1,
             cache_creation_input_tokens: 0,
             cache_read_input_tokens: 0
           }
         }
       }},
      {"content_block_start",
       %{type: "content_block_start", index: 0, content_block: %{type: "thinking", thinking: "", signature: ""}}},
      {"content_block_delta", %{type: "content_block_delta", index: 0, delta: %{type: "signature_delta", signature: "stub"}}},
      {"content_block_stop", %{type: "content_block_stop", index: 0}}
    ]
  end

  # Half a second, then a ping, as the API sends while a message is under way.
  defp ping do
    Process.sleep(500)
    {"ping", %{type: "ping"}}
  end

  defp text(:refusal, _skill), do: []

  defp text(stop, skill) do
    text = if stop == :max_tokens, do: String.slice(skill, 0, 20), else: skill

    [
      {"content_block_start", %{type: "content_block_start", index: 1, content_block: %{type: "text", text: ""}}},
      {"content_block_delta", %{type: "content_block_delta", index: 1, delta: %{type: "text_delta", text: text}}},
      {"content_block_stop", %{type: "content_block_stop", index: 1}}
    ]
  end

  defp details(:refusal), do: %{type: "refusal", category: nil, explanation: nil}
  defp details(_stop), do: nil

  defp error(conn, status, type, message) do
    conn
    |> put_resp_content_type("application/json")
    |> send_resp(status, Jason.encode!(%{type: "error", error: %{type: type, message: message}}))
  end

  defp decode(""), do: nil
  defp decode(body), do: Jason.decode!(body)
end
