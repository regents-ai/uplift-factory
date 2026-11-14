defmodule UpliftFactory.ImproverStub do
  @moduledoc """
  A hosted improver standing in for a paid one, on this machine: an
  OpenAI-compatible address that answers only requests carrying its made-up
  `key` as a bearer token, lists its one `model`, and answers every chat
  completion with `skill` and the fixed token counts `tokens/0`. Each request's
  method, path and Authorization header are sent to the `test` process.
  """

  @behaviour Plug

  import Plug.Conn

  @prompt_tokens 1200
  @completion_tokens 800

  @doc "The prompt and completion tokens it reports for every chat completion."
  @spec tokens() :: {pos_integer(), pos_integer()}
  def tokens, do: {@prompt_tokens, @completion_tokens}

  @doc """
  Starts it under the test's supervisor on 127.0.0.1, at a free port, with
  `opts` (`:key`, `:model`, `:skill`): its OpenAI-compatible address.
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
    "http://127.0.0.1:#{port}/v1"
  end

  @impl true
  def init(opts), do: opts

  @impl true
  def call(conn, opts) do
    authorization = get_req_header(conn, "authorization")
    send(opts[:test], {:improver_stub, conn.method, conn.request_path, authorization})

    if authorization == ["Bearer " <> opts[:key]],
      do: answer(conn, opts),
      else: send_resp(conn, 401, ~s({"error": "no key"}))
  end

  defp answer(%{method: "GET", path_info: ["v1", "models"]} = conn, opts),
    do: json(conn, %{"object" => "list", "data" => [%{"id" => opts[:model], "object" => "model"}]})

  defp answer(%{method: "POST", path_info: ["v1", "chat", "completions"]} = conn, opts) do
    json(conn, %{
      "id" => "stub",
      "object" => "chat.completion",
      "model" => opts[:model],
      "choices" => [
        %{
          "index" => 0,
          "message" => %{"role" => "assistant", "content" => opts[:skill]},
          "finish_reason" => "stop"
        }
      ],
      "usage" => %{
        "prompt_tokens" => @prompt_tokens,
        "completion_tokens" => @completion_tokens,
        "total_tokens" => @prompt_tokens + @completion_tokens
      }
    })
  end

  defp answer(conn, _opts), do: send_resp(conn, 404, ~s({"error": "not found"}))

  defp json(conn, body) do
    conn
    |> put_resp_content_type("application/json")
    |> send_resp(200, Jason.encode!(body))
  end
end
