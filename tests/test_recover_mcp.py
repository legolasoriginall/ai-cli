import recover_mcp_server as mcp


def test_initialize_and_protocol_negotiation():
    req = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}}
    response = mcp.handle_request(req)
    assert response["result"]["protocolVersion"] == "2024-11-05"
    assert response["result"]["serverInfo"]["name"] == "ai-cli-recover"
    assert response["result"]["capabilities"]["tools"] == {}

    unknown = {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": "9999-99-99"}}
    response2 = mcp.handle_request(unknown)
    assert response2["result"]["protocolVersion"] in mcp.SUPPORTED_PROTOCOL_VERSIONS


def test_notifications_initialized_and_cancelled_no_response():
    assert mcp.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    assert mcp.handle_request({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}}) is None
    assert mcp.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized", "id": 1}) is None


def test_ping():
    assert mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "ping"})["result"] == {}


def test_tools_list():
    response = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = {tool["name"] for tool in response["result"]["tools"]}
    assert "protect" in names
    assert "recover" in names
    assert "recover_report" in names
    assert "reconstruct" in names


def test_invalid_params_and_unknown_tool():
    bad_params = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": []})
    assert bad_params["error"]["code"] == -32602
    unknown_tool = mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "nope", "arguments": {}}})
    assert unknown_tool["error"]["code"] == -32602
    missing_required = mcp.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "protect", "arguments": {}}})
    assert missing_required["error"]["code"] == -32602
    bad_args = mcp.handle_request({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "protect", "arguments": []}})
    assert bad_args["error"]["code"] == -32602


def test_unknown_method_and_invalid_request():
    unknown = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "nope"})
    assert unknown["error"]["code"] == -32601
    invalid = mcp.handle_request({"jsonrpc": "1.0", "id": 1, "method": "ping"})
    assert invalid["error"]["code"] == -32600
    invalid2 = mcp.handle_request([])
    assert invalid2["error"]["code"] == -32600


def test_tool_execution_error_is_isError_not_crash():
    response = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "protect", "arguments": {"path": "/nonexistent/file"}}})
    assert response["result"]["isError"] is True


def test_mcp_recover_audit_verify():
    response = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "recover_audit_verify", "arguments": {}}})
    assert "content" in response["result"]
