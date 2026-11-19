defmodule UpliftFactory.OllamaStub do
  @moduledoc """
  Ollama standing in for the real one, on this machine, as the model SkillOpt's
  improvement measures: it lists its one `model` with a made-up digest
  (`GET /api/tags`), and answers every chat completion at its OpenAI-compatible
  address with `reply`, which can be text or a function of the decoded request.
  Each chat completion's model is sent to the `test` process.
  """

  @behaviour Plug

  import Plug.Conn

  @doc """
  Starts it under the test's supervisor on 127.0.0.1, at a free port, with
  `opts` (`:model`, `:reply`): its address, as the factory's Ollama address.
  """
  @spec start!(keyword()) :: String.t()
  def start!(opts) do
    server =
      ExUnit.Callbacks.start_supervised!(
        {Bandit,
         plug: {__MODULE__, Keyword.put(opts, :test, self())},
         ip: {127, 0, 0, 1},
         port: 0,
         startup_log: false},
        id: __MODULE__
      )

    {:ok, {_ip, port}} = ThousandIsland.listener_info(server)
    "http://127.0.0.1:#{port}"
  end

  @impl true
  def init(opts), do: opts

  @impl true
  def call(conn, opts) do
    {:ok, body, conn} = read_body(conn)

    case {conn.method, conn.path_info} do
      {"GET", ["api", "tags"]} ->
        json(conn, %{
          "models" => [%{"name" => opts[:model], "digest" => String.duplicate("0", 64)}]
        })

      {"POST", ["v1", "chat", "completions"]} ->
        request = Jason.decode!(body)
        send(opts[:test], {:ollama_stub, request["model"]})
        reply = if is_function(opts[:reply], 1), do: opts[:reply].(request), else: opts[:reply]
        json(conn, completion(request, reply))

      _other ->
        send_resp(conn, 404, ~s({"error": "not found"}))
    end
  end

  defp completion(request, reply),
    do: %{
      "id" => "stub",
      "object" => "chat.completion",
      "created" => 0,
      "model" => request["model"],
      "choices" => [
        %{
          "index" => 0,
          "message" => %{"role" => "assistant", "content" => reply},
          "finish_reason" => "stop"
        }
      ],
      "usage" => %{"prompt_tokens" => 100, "completion_tokens" => 10, "total_tokens" => 110}
    }

  defp json(conn, body) do
    conn
    |> put_resp_content_type("application/json")
    |> send_resp(200, Jason.encode!(body))
  end
end
