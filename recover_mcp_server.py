#!/usr/bin/env python3
"""MCP (Model Context Protocol) recovery server for ai-cli.

Exposes recovery tools over stdio JSON-RPC so any MCP client can call:
  protect, backup, recover, verify, salvage, verify_all, recover_all,
  reconstruct, recover_test

Run: python3 recover_mcp_server.py
"""

import json
import sys

import recover as rec

try:
    import recover_advanced as ra
except ImportError:
    ra = None

TOOLS = [
    {"name": "protect", "description": "Snapshot a file/dir before changing it",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "backup", "description": "Make a versioned backup",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "recover", "description": "Restore a file from backup to original",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "verify", "description": "Check file integrity (magic bytes + truncation + backup hash)",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "salvage", "description": "Copy readable bytes from a damaged source",
     "inputSchema": {"type": "object", "properties": {"src": {"type": "string"}, "dst": {"type": "string"}}, "required": ["src", "dst"]}},
    {"name": "verify_all", "description": "Verify every backed-up original + backup",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "recover_all", "description": "Restore every backed-up file",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "recover_test", "description": "End-to-end self-test protect->corrupt->recover->verify",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}}},
]


def call_tool(name: str, args: dict) -> dict:
    path = args.get("path", ".")
    if name in ("protect", "backup"):
        return rec.protect(path)
    if name == "recover":
        return rec.recover(path)
    if name == "verify":
        return rec.verify(path)
    if name == "salvage":
        return rec.salvage(args["src"], args["dst"])
    if name == "verify_all":
        return rec.verify_all(path)
    if name == "recover_all":
        return rec.recover_all(path)
    if name == "recover_test" and ra is not None:
        return ra.recover_self_test(path)
    raise ValueError(f"unknown tool: {name}")


def send(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main() -> int:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        method = req.get("method", "")
        rid = req.get("id")

        if method == "initialize":
            send({"jsonrpc": "2.0", "id": rid, "result": {
                "protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                "serverInfo": {"name": "ai-cli-recover", "version": "5.10.0"}}})
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": rid, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            params = req.get("params", {})
            try:
                result = call_tool(params.get("name", ""), params.get("arguments", {}) or {})
                send({"jsonrpc": "2.0", "id": rid, "result": {
                    "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]}})
            except Exception as exc:  # noqa: BLE001
                send({"jsonrpc": "2.0", "id": rid, "result": {
                    "content": [{"type": "text", "text": str(exc)}], "isError": True}})
        else:
            if rid is not None:
                send({"jsonrpc": "2.0", "id": rid, "result": {}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
