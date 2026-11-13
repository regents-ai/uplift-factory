defmodule UpliftFactoryWeb.TrailingSlashTest do
  # Regression: the router matched /account/ and /notes/ as /account and /notes,
  # and the page then looked up its title under the slash address and crashed.
  use ExUnit.Case, async: true

  import Plug.Conn, only: [get_resp_header: 2, put_req_header: 3]
  import Phoenix.ConnTest, only: [assert_error_sent: 2]
  import Plug.Test, only: [conn: 2]

  test "a page address with a slash at the end is the site's not-found page" do
    for path <- ["/account/", "/notes/", "/about/", "/llms.txt/"] do
      response = request(path, "text/html")
      assert response.status == 404
      assert response.resp_body =~ "Not found"
    end
  end

  # The router reads "/%70rivacy" as /privacy, but a page is filed under the
  # address it is served at, so another spelling of it is the missing page.
  test "ODD_ADDRESS: a page address spelled another way is the site's not-found page" do
    for path <- ["/%70rivacy", "/%61pp", "/%61bout"] do
      {404, _headers, body} = assert_error_sent 404, fn -> request(path, "text/html") end
      assert body =~ "Not found"
    end
  end

  test "an API address with a slash at the end is the API's not-found answer" do
    response = request("/api/v1/rooms/", "*/*")
    assert response.status == 404
    assert [content_type] = get_resp_header(response, "content-type")
    assert content_type =~ "application/json"
    assert %{"error" => %{"code" => "not_found"}} = Jason.decode!(response.resp_body)
  end

  test "the homepage keeps its slash" do
    assert request("/", "text/html").status == 200
  end

  defp request(path, accept) do
    :get
    |> conn(path)
    |> put_req_header("accept", accept)
    |> UpliftFactoryWeb.Endpoint.call(UpliftFactoryWeb.Endpoint.init([]))
  end
end
