#!/usr/bin/env python3
"""MCP (Model Context Protocol) recovery server for ai-cli.

Exposes recovery tools over stdio JSON-RPC so any MCP client can call:
  protect, backup, recover, verify, salvage, verify_all, recover_all,
  reconstruct, recover_test, recover_report, protect_smart, protect_hard

Hardened JSON-RPC:
  - notifications never receive responses
  - `notifications/initialized` / `notifications/cancelled` are accepted
  - `ping` returns {}
  - protocol version negotiation uses SUPPORTED_PROTOCOL_VERSIONS
  - invalid params / unknown methods / unknown tools return JSON-RPC errors
  - tool execution errors are returned as MCP isError content, not crashes

Run: python3 recover_mcp_server.py
"""

from __future__ import annotations

import json
import sys
from typing import Any

import recover as rec

try:
    import recover_advanced as ra
except ImportError:
    ra = None  # type: ignore[assignment]

SERVER_NAME = "ai-cli-recover"
SERVER_VERSION = "5.17.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18")
DEFAULT_PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {"name": "protect", "description": "Snapshot a file/dir before changing it; optional keep retention",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "keep": {"type": "integer"}}, "required": ["path"]}},  # noqa: E501
    {"name": "backup", "description": "Make a versioned backup; optional keep retention",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "keep": {"type": "integer"}}, "required": ["path"]}},  # noqa: E501
    {"name": "recover", "description": "Restore a file/dir from backup to original; optional version; audit rollback-ready",  # noqa: E501
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "version": {"type": "integer"}}, "required": ["path"]}},  # noqa: E501
    {"name": "verify", "description": "Check file integrity (magic bytes + truncation + any retained backup hash)",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "salvage", "description": "Copy readable bytes from a damaged source",
     "inputSchema": {"type": "object", "properties": {"src": {"type": "string"}, "dst": {"type": "string"}}, "required": ["src", "dst"]}},  # noqa: E501
    {"name": "verify_all", "description": "Verify every backed-up original + backup",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "recover_all", "description": "Restore every backed-up file once; audit each restore",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "recover_test", "description": "End-to-end self-test; full=true tests cancellation/resume, rollback, retention, encryption, hardlinks, directory restore, corrupted image, optional inpainting, MCP",  # noqa: E501
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "full": {"type": "boolean"}}}},
    {"name": "recover_report", "description": "Restoration history + hash before/after + rollback-ready audit + hash-chain verification",  # noqa: E501
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "limit": {"type": "integer"}}}},
    {"name": "recover_audit_verify", "description": "Verify append-only hash-chained restoration audit",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}}},
    {"name": "reconstruct", "description": "Best-effort damaged reconstruction; optional AI inpainting for damaged images; never claims original",  # noqa: E501
     "inputSchema": {"type": "object", "properties": {"src": {"type": "string"}, "dst": {"type": "string"}, "ai_inpaint": {"type": "boolean"}}, "required": ["src"]}},  # noqa: E501
    {"name": "protect_smart", "description": "Incremental backup of changed files by hash",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "protect_hard", "description": "Hard-linked space-efficient versioned backup; optional keep retention",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}, "keep": {"type": "integer"}}, "required": ["path"]}},  # noqa: E501
]


def call_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    path = args.get("path", ".")
    if name in ("protect", "backup"):
        return rec.protect(path, keep=args.get("keep"))
    if name == "recover":
        version = args.get("version")
        return rec.recover(path, version=version)
    if name == "verify":
        return rec.verify(path)
    if name == "salvage":
        return rec.salvage(args["src"], args["dst"])
    if name == "verify_all":
        return rec.verify_all(path)
    if name == "recover_all":
        return rec.recover_all(path)
    if name == "recover_test" and ra is not None:
        if args.get("full", False):
            import recover_full_test
            return recover_full_test.recover_full_test(path)
        return ra.recover_self_test(path)
    if name == "recover_report":
        return rec.recover_report(args.get("path"), limit=args.get("limit"))
    if name == "recover_audit_verify":
        return rec.recover_audit_verify(args.get("path"))
    if name == "reconstruct" and ra is not None:
        return ra.reconstruct(args["src"], args.get("dst"), ai_inpaint=bool(args.get("ai_inpaint", False)))
    if name == "protect_smart":
        return rec.protect_smart(path)
    if name == "protect_hard" and ra is not None:
        return ra.protect_hardlinked(path, keep=args.get("keep"))
    raise ValueError(f"unknown tool: {name}")


def send(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _error(rid: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}
    if data is not None:
        payload["error"]["data"] = data
    return payload


def _negotiated_version(params: dict[str, Any]) -> str:
    requested = params.get("protocolVersion")
    if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
        return requested
    return SUPPORTED_PROTOCOL_VERSIONS[-1] if requested is not None else DEFAULT_PROTOCOL_VERSION


def _is_notification(req: dict[str, Any]) -> bool:
    return "id" not in req


def handle_request(req: Any) -> dict[str, Any] | None:
    """Handle one JSON-RPC request. Returns response payload or None for notifications."""
    if not isinstance(req, dict):
        return _error(None, -32600, "Invalid Request")

    rid = req.get("id")
    method = req.get("method")
    params = req.get("params", {})

    if req.get("jsonrpc") != "2.0":
        return _error(rid, -32600, "Invalid Request: jsonrpc must be '2.0'")
    if not isinstance(method, str) or not method:
        return _error(rid, -32600, "Invalid Request: method required")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _error(rid, -32602, "Invalid params: params must be an object")

    notification = _is_notification(req)

    # Notifications: no response.
    if method.startswith("notifications/"):
        return None

    if method == "ping":
        return None if notification else {"jsonrpc": "2.0", "id": rid, "result": {}}

    if method == "initialize":
        result = {
            "protocolVersion": _negotiated_version(params),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
        return None if notification else {"jsonrpc": "2.0", "id": rid, "result": result}

    if method == "tools/list":
        return None if notification else {"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}}

    if method == "tools/call":
        name = params.get("name")
        args = params.get("arguments", {})
        if not isinstance(name, str) or not name:
            return _error(rid, -32602, "Invalid params: tool name required")
        if args is None:
            args = {}
        if not isinstance(args, dict):
            return _error(rid, -32602, "Invalid params: arguments must be an object")
        # Required arguments per advertised inputSchema.
        tool_def = next((t for t in TOOLS if t["name"] == name), None)
        if tool_def is None:
            return _error(rid, -32602, f"Unknown tool: {name}")
        required = tool_def.get("inputSchema", {}).get("required", [])
        missing = [key for key in required if key not in args]
        if missing:
            return _error(rid, -32602, "Invalid params: missing required arguments", {"missing": missing})
        try:
            result = call_tool(name, args)
            payload = {"jsonrpc": "2.0", "id": rid, "result": {"content": [
                {"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}}
            return None if notification else payload
        except Exception as exc:  # noqa: BLE001
            payload = {"jsonrpc": "2.0", "id": rid, "result": {
                "content": [{"type": "text", "text": str(exc)}], "isError": True}}
            return None if notification else payload

    return None if notification else _error(rid, -32601, f"Method not found: {method}")


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            send(_error(None, -32700, "Parse error"))
            continue
        try:
            response = handle_request(req)
            if response is not None:
                send(response)
        except Exception as exc:  # noqa: BLE001
            rid = req.get("id") if isinstance(req, dict) else None
            send(_error(rid, -32603, "Internal error", str(exc)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
