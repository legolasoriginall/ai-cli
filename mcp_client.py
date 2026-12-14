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

import ipaddress
import json
import os
import socket
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, cast

MCP_CONFIG = Path(
    os.environ.get(
        "AI_MCP_CONFIG",
        os.path.expanduser("~/.local/share/ai-cli/mcp.json"),
    )
)

# Cloud metadata endpoints are the classic SSRF target: they hand out
# credentials to anything that can reach them.
_METADATA_HOSTS = {"metadata.google.internal", "metadata.goog", "instance-data"}
_METADATA_IPS = {"169.254.169.254", "fd00:ec2::254"}


class UnsafeURLError(ValueError):
    """Raised when an MCP URL would reach a disallowed destination."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so validation cannot be bypassed by a 30x."""

    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:  # noqa: E501
        raise UnsafeURLError(f"MCP server redirected to {newurl}; redirects are not followed")


def validate_url(url: str, allow_private: bool | None = None) -> str:
    """Reject MCP URLs that could be used for SSRF.

    Allowed by default: http/https to loopback or public addresses.
    Rejected: other schemes (file://, gopher://, dict://), cloud metadata
    endpoints, and — unless AI_MCP_ALLOW_PRIVATE=1 — private/link-local ranges,
    because an MCP server definition is often pasted in from a README.

    This resolves the hostname, so it is a real check rather than a string
    match. DNS rebinding between this check and the request is still possible;
    the mitigation for that is running untrusted MCP servers under a network
    namespace, not this function.
    """
    if allow_private is None:
        allow_private = os.environ.get("AI_MCP_ALLOW_PRIVATE", "") in ("1", "true", "yes")

    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURLError(f"unsupported URL scheme: {parsed.scheme or '(none)'}; only http/https")
    host = parsed.hostname or ""
    if not host:
        raise UnsafeURLError("URL has no host")
    if host.lower() in _METADATA_HOSTS:
        raise UnsafeURLError("refusing to contact a cloud metadata endpoint")

    addresses = []
    try:
        addresses = [ipaddress.ip_address(host)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
            addresses = list({ipaddress.ip_address(info[4][0]) for info in infos})
        except (socket.gaierror, ValueError):
            raise UnsafeURLError(f"cannot resolve host: {host}") from None

    for address in addresses:
        if str(address) in _METADATA_IPS:
            raise UnsafeURLError("refusing to contact a cloud metadata endpoint")
        if address.is_loopback:
            continue
        if not allow_private and (
            address.is_private or address.is_link_local or address.is_reserved
        ):
            raise UnsafeURLError(
                f"refusing to contact private address {address} "
                "(set AI_MCP_ALLOW_PRIVATE=1 to allow)"
            )
    return url


def load_config() -> dict[str, Any]:
    if not MCP_CONFIG.exists():
        return {"servers": {}}
    try:
        data = json.loads(MCP_CONFIG.read_text(encoding="utf-8"))
        return cast(dict[str, Any], data) if isinstance(data, dict) else {"servers": {}}
    except (OSError, ValueError):
        return {"servers": {}}


def save_config(config: dict[str, Any]) -> str:
    MCP_CONFIG.parent.mkdir(parents=True, exist_ok=True)
    MCP_CONFIG.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return str(MCP_CONFIG)


def add_server(name: str, command: str = "", args: list[str] | None = None, url: str = "") -> str:
    config = load_config()
    if url:
        # Validate before persisting so a bad entry cannot sit in the config
        # waiting to be used later.
        validate_url(url)
    config.setdefault("servers", {})[name] = (
        {"url": url} if url else {"command": command, "args": args or []}
    )
    return save_config(config)


class MCPClient:
    def __init__(self, name: str, spec: dict[str, Any], timeout: int = 60) -> None:
        self.name = name
        self.spec = spec
        self.timeout = timeout
        self.id = 0

    def _next_id(self) -> int:
        self.id += 1
        return self.id

    def _transport(self, payload: dict[str, Any]) -> dict[str, Any]:
        if "url" in self.spec:
            # Re-checked on every call: the config file can be edited by hand.
            url = validate_url(self.spec["url"])
            data = json.dumps(payload).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=data,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            # No redirects: a 302 to 169.254.169.254 would defeat validate_url.
            opener = urllib.request.build_opener(_NoRedirect)
            with opener.open(req, timeout=self.timeout) as resp:
                return cast(dict[str, Any], json.loads(resp.read().decode("utf-8")))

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
                return cast(dict[str, Any], msg)
        raise RuntimeError(f"MCP server '{self.name}' returned no valid response")

    def request(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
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
        return cast(dict[str, Any], result.get("result", {}))

    def initialize(self) -> dict[str, Any]:
        return self.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "ai-cli", "version": "3.7.0"},
        })

    def list_tools(self) -> list[Any]:
        result = self.request("tools/list")
        return cast(list[Any], result.get("tools", []))

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        return self.request("tools/call", {"name": name, "arguments": arguments or {}})


def get_client(name: str) -> MCPClient:
    servers = load_config().get("servers", {})
    if name not in servers:
        raise RuntimeError(f"MCP server '{name}' not configured")
    return MCPClient(name, servers[name])


def list_servers() -> list[str]:
    return cast(list[str], list(load_config().get("servers", {}).keys()))
