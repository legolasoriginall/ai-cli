"""MCP (Model Context Protocol) client for ai-cli — access to infinite tools.

Supports two transports:
  - stdio: spawn a local MCP server command and talk JSON-RPC over stdin/stdout
  - http:  talk to a remote MCP server over HTTP POST

No third-party dependencies — pure stdlib.

Config: ~/.local/share/ai-cli/mcp.json
{
  "servers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/root"]
    },
    "remote": { "url": "http://127.0.0.1:3000/mcp" }
  }
}

Usage:
  ai mcp list          -> list configured servers and their tools
  ai mcp call <server> <tool> '{"arg":"value"}'
"""

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

MCP_CONFIG = Path(
    os.environ.get(
        "AI_MCP_CONFIG",
        os.path.expanduser("~/.local/share/ai-cli/mcp.json"),
    )
)


def load_config() -> dict:
    if not MCP_CONFIG.exists():
        return {"servers": {}}
    try:
        data = json.loads(MCP_CONFIG.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"servers": {}}
    except (OSError, ValueError):
        return {"servers": {}}


def save_config(config: dict) -> str:
    MCP_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    MCP_CONFIG.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return str(MCP_CONFIG)


def add_server(name: str, command: str = "", args: list | None = None, url: str = "") -> str:
    config = load_config()
    config.setdefault("servers", {})[name] = (
        {"url": url} if url else {"command": command, "args": args or []}
    )
    return save_config(config)


class MCPClient:
    def __init__(self, name: str, spec: dict, timeout: int = 60):
        self.name = name
        self.spec = spec
        self.timeout = timeout
        self.id = 0

    def _next_id(self) -> int:
        self.id += 1
        return self.id

    def _transport(self, payload: dict) -> dict:
        if "url" in self.spec:
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                self.spec["url"],
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))

        command = self.spec.get("command", "")
        args = self.spec.get("args", [])
        if not command:
            raise RuntimeError(f"server '{self.name}' has no command or url")
        proc = subprocess.run(
            [command] + args,
            input=json.dumps(payload) + "\n",
            capture_output=True,
            text=True,
            timeout=self.timeout,
        )
        lines = [line for line in proc.stdout.splitlines() if line.strip()]
        if not lines:
            detail = proc.stderr.strip()[:300] or "no output"
            raise RuntimeError(f"MCP server '{self.name}' returned nothing: {detail}")
        for line in lines:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if "result" in msg or "error" in msg:
                return msg
        raise RuntimeError(f"MCP server '{self.name}' returned no valid response")

    def request(self, method: str, params: dict | None = None) -> dict:
        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": method,
        }
        if params is not None:
            payload["params"] = params
        result = self._transport(payload)
        if "error" in result:
            raise RuntimeError(f"MCP error: {result['error']}")
        return result.get("result", {})

    def initialize(self) -> dict:
        return self.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "ai-cli", "version": "3.7.0"},
        })

    def list_tools(self) -> list:
        result = self.request("tools/list")
        return result.get("tools", [])

    def call_tool(self, name: str, arguments: dict | None = None) -> dict:
        return self.request("tools/call", {"name": name, "arguments": arguments or {}})


def get_client(name: str) -> MCPClient:
    servers = load_config().get("servers", {})
    if name not in servers:
        raise RuntimeError(f"MCP server '{name}' not configured")
    return MCPClient(name, servers[name])


def list_servers() -> list:
    return list(load_config().get("servers", {}).keys())
