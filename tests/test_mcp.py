from pathlib import Path
from typing import Any

import mcp_client as mcp


def test_load_empty_config(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mcp, "MCP_CONFIG", tmp_path / "none.json")
    assert mcp.load_config() == {"servers": {}}


def test_add_server_command(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mcp, "MCP_CONFIG", tmp_path / "mcp.json")
    mcp.add_server("fs", command="npx", args=["-y", "server-filesystem"])
    cfg = mcp.load_config()
    assert cfg["servers"]["fs"]["command"] == "npx"
    assert cfg["servers"]["fs"]["args"] == ["-y", "server-filesystem"]


def test_add_server_url(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mcp, "MCP_CONFIG", tmp_path / "mcp.json")
    mcp.add_server("remote", url="http://localhost:3000/mcp")
    assert mcp.load_config()["servers"]["remote"]["url"] == "http://localhost:3000/mcp"


def test_list_servers(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mcp, "MCP_CONFIG", tmp_path / "mcp.json")
    mcp.add_server("a", command="x")
    # A resolvable URL: add_server validates the destination to block SSRF.
    mcp.add_server("b", url="http://127.0.0.1:3000/mcp")
    assert sorted(mcp.list_servers()) == ["a", "b"]


def test_get_client_unknown(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(mcp, "MCP_CONFIG", tmp_path / "mcp.json")
    try:
        mcp.get_client("missing")
    except RuntimeError as exc:
        assert "not configured" in str(exc)
    else:
        assert False, "expected RuntimeError"


def test_mcp_client_request(tmp_path: Path, monkeypatch: Any) -> None:
    """Test JSON-RPC request construction with a fake transport."""
    client = mcp.MCPClient("test", {"command": "none"})
    seen: dict[str, Any] = {}

    def fake_transport(payload: dict[str, Any]) -> dict[str, Any]:
        seen.update(payload)
        return {"jsonrpc": "2.0", "id": payload["id"], "result": {"ok": True}}

    client._transport = fake_transport  # type: ignore[method-assign]
    assert client.request("tools/list") == {"ok": True}
    assert seen["method"] == "tools/list"
    assert seen["jsonrpc"] == "2.0"


def test_mcp_initialize(tmp_path: Path, monkeypatch: Any) -> None:
    client = mcp.MCPClient("test", {"command": "none"})
    client._transport = lambda payload: {  # type: ignore[method-assign]
        "jsonrpc": "2.0", "id": payload["id"],
        "result": {"serverInfo": {"name": "fake", "version": "1"}},
    }
    assert client.initialize()["serverInfo"]["name"] == "fake"


def test_mcp_error_response() -> None:
    client = mcp.MCPClient("test", {"command": "none"})
    client._transport = lambda payload: {"error": {"code": -1, "message": "bad"}}  # type: ignore[method-assign]
    try:
        client.request("tools/list")
    except RuntimeError as exc:
        assert "MCP error" in str(exc)
    else:
        assert False, "expected RuntimeError"


def test_mcp_call_tool() -> None:
    client = mcp.MCPClient("test", {"command": "none"})
    client._transport = lambda payload: {  # type: ignore[method-assign]
        "result": {"content": [{"type": "text", "text": "ECHO:hi"}]}
    }
    out = client.call_tool("echo", {"text": "hi"})
    assert out["content"][0]["text"] == "ECHO:hi"
