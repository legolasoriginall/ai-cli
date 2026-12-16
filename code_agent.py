"""Claude Code-style interactive coding agent for ai-cli.

`ai code` opens a REPL where you describe a task in plain language and the
model inspects the project with small tool calls (read, list, grep, bash,
write, edit). Every tool result is fed back to the model, so it can correct
itself.

Design rules kept deliberately tight:
  - no torch import (works with the lite installer and free cloud models);
  - command execution is delegated to autopilot (permission gate + audit);
  - file edits are backed up through recover before anything is written;
  - paths outside the project need an explicit `ai grant <path> <kind>`;
  - secrets are never printed back by this module.

The model produces fenced blocks; see CODE_SYSTEM for the exact protocol.
`--short` swaps in a much smaller protocol for weaker free models, and
`--json` / `--ndjson` expose the same loop as machine-readable events.
"""

from __future__ import annotations

import html as html_lib
import ipaddress
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, Callable, cast

import audit
import permissions
import recover
import sandbox as sandbox_mod
from autopilot import evaluate, run_command
from session import list_sessions, load_session, save_session

if TYPE_CHECKING:
    import evidence

CODE_SYSTEM = """You are an AI coding assistant working inside a terminal project.
Answer briefly and use tools when you need to inspect or change files.

A tool call is a fenced block whose language tag is the tool name,
or a ```json block with a structured payload:
```json
{"tool": "read", "path": "relative/path/to/file.py"}
```
```json
{"tool": "write", "path": "x.py", "content": "print('hi')"}
```
```json
{"tool": "edit", "path": "x.py", "old": "foo", "new": "bar"}
```
```json
{"tool": "bash", "command": "python3 -m pytest -q"}
```
```json
{"tool": "grep", "pattern": "TODO", "path": "src"}
```
```read
relative/path/to/file.py
```
```list
relative/directory
```
```grep
regex pattern
---
relative/path/or/directory   (optional, defaults to .)
```
```bash
python3 -m pytest -q
```
```batch
python3 -m pytest -q
python3 -m pyflakes app.py
```
```multiedit
path
---
old text
---
new text
===
path2
---
old text
---
new text
```
```mcp
server tool {"arg": "value"}
```
```apply_patch
*** Begin Patch
*** Update File: relative/path.py
@@
 unchanged context
-removed line
+added line
*** Add File: relative/new.py
+first line
*** Delete File: relative/gone.py
*** End Patch
```
```discover_tools
optional filter
```
```bg
python3 long_task.py
```
```jobs
```
```session_search
earlier bug fix
```
```websearch
python argparse best practices
```
```webfetch
https://example.com/docs
```
```todo
- [ ] step one
- [x] step two
```
```schedule
list
```
```schedule
create 15 check the build and report
```
```schedule
cancel <id>
```
```write
relative/path/to/file.py
---
full new file content
```
```edit
relative/path/to/file.py
---
exact text to find
---
replacement text
```

Workflow (inspired by AlphaCode): understand -> act -> observe -> verify.
Keep changes small and scoped. After changing files, run the relevant tests
with bash and read their real output before claiming success. If a check
fails, fix the cause and re-run it. Review your own diff with `git diff --stat`
when the project is a git repo. Keep changes small; do not bundle unrelated
edits or change the public API without being asked. Before reporting,
self-review: is the objective covered, is there evidence, is the diff scoped,
are edge cases handled? Report adjacent issues separately instead of fixing them
silently. Use `todo` for multi-step work and `webfetch` for public docs.

End with a short report containing three lines:
  Changed: <what you changed>
  Verified: <commands you ran and their real result>
  Remaining: <anything not done, or "none">

Rules:
- Use paths relative to the project directory; never absolute paths.
- Read a file before editing it. Never invent file contents.
- Use bash for checks or clearly safe commands. Destructive commands require
  user confirmation and are blocked without it.
- Never print API keys, tokens, passwords or other credentials.
- Plain prose with no tool block is treated as your final answer.
"""

# Compact protocol for small/free models: only read, write and bash.
CODE_SYSTEM_SHORT = """Coding assistant. Use fenced tool blocks:
```read
relative/path
```
```bash
command
```
```write
relative/path
---
full new file content
```
Relative paths only. Read a file before writing it. Never print secrets.
Plain prose = final answer. End with:
Changed: ...
Verified: ...
Remaining: ...
"""

HELP = """Commands:
  /help                 show this list
  /model <id>           change model for this session
  /provider <name>      change provider (local|opencode|blockrun)
  /cwd <path>           change the project directory
  /yes                  toggle automatic approval of dangerous commands
  /grant <path> [kind]  allow read|write outside the project
  /diff                 review changes (git diff --stat, then git diff)
  /plan                 ask the model for a short plan, load it into context
  /todo                 show the current step checklist
  /swarm "<goal>"       split a large goal across parallel agents
  /doctor               run the setup check
  /models               list free models
  /sessions             list saved coding sessions
  /session-search <q>   search past sessions, load hits into context
  /mcp                  list configured MCP servers and their tools
  /websearch <query>    search the public web, load hits into context
  /plugins              list installed plugins
  /tools [filter]       list the tools available to the model
  /jobs                 show background jobs and their output
  /schedule [list|create N prompt|cancel id]  manage scheduled tasks
  /initiative           ask the model for the next 1-3 steps
  /review               self-review the git diff before reporting
  /autopoke             toggle auto follow-up on unfinished reports
  /hooks                list configured lifecycle hooks
  /evidence             show verification evidence and stale checks
  /verify               alias of /evidence (verification status)
  /theme color|plain    toggle ANSI colours
  /poke                 ask the model to continue the last task
  /compact              shrink the conversation to the last few turns
  /clear                clear history and loaded context
  /skills [name]        list skills, or load one into the model context
  /memory [query]       recall facts; "add <text>" stores a new one
  /short                toggle the compact prompt (weak/free models)
  /resume <name>        load a saved session
  /exit                 save and quit (Ctrl+D works too)
"""

TOOL_KINDS = {
    "read", "list", "grep", "bash", "batch", "bg", "jobs", "webfetch",
    "websearch", "todo", "write", "edit", "multiedit", "apply_patch", "mcp",
    "session_search", "discover_tools", "schedule",
}
TOOL_DESCRIPTIONS = {
    "read": "Read a numbered file (up to 300 lines)",
    "list": "List a directory",
    "grep": "Regex search inside the project",
    "bash": "Run one gated shell command",
    "batch": "Run several gated commands in order",
    "bg": "Start a gated command in the background",
    "jobs": "Inspect background jobs and their output",
    "webfetch": "Fetch and clean a public web page",
    "websearch": "Keyless public web search",
    "todo": "Set or show the step checklist",
    "write": "Create or replace a file (backed up)",
    "edit": "Replace one exact text fragment (backed up)",
    "multiedit": "Apply several backed-up edits at once",
    "apply_patch": "Apply a unified patch with backup (add/update/delete)",
    "mcp": "Call a configured MCP server tool",
    "session_search": "Search past coding sessions",
    "discover_tools": "List the tools available in this agent",
    "schedule": "Create/list/cancel one-shot or recurring tasks",
}
CALL_COLORS = {
    "read": "36", "list": "34", "grep": "35", "bash": "31", "batch": "31",
    "bg": "31", "jobs": "31", "webfetch": "33", "websearch": "33",
    "todo": "32", "write": "32", "edit": "32", "multiedit": "32",
    "apply_patch": "32", "mcp": "36", "session_search": "34",
    "discover_tools": "34",
    "schedule": "35",
}
COLOR = {
    "enabled": bool(os.environ.get("AI_COLOR"))
    and not os.environ.get("NO_COLOR"),
}
JOBS: dict[str, dict[str, Any]] = {}
JOB_DIR = Path(tempfile.gettempdir()) / "ai-cli-jobs"
_BLOCK = re.compile(r"```([A-Za-z_][A-Za-z0-9_]*)[ \t]*\r?\n(.*?)```", re.DOTALL)
MAX_OUTPUT = 4000
MAX_LINES = 300
MAX_FILE_BYTES = 1_000_000
MAX_FETCH = 200_000
MAX_QUERY = 200
WEBSEARCH_HTML = "https://lite.duckduckgo.com/lite/?q={query}"
WEBSEARCH_HTML_ALT = "https://html.duckduckgo.com/html/?q={query}"
WEBSEARCH_API = "https://api.duckduckgo.com/?q={query}&format=json&no_html=1&skip_disambig=1"
SKIP_DIRS = {
    ".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv",
    "venv", "node_modules", "build", "dist", ".tox",
}


def paint(text: str, ansi: str) -> str:
    """Wrap text in ANSI colour only when colour output is enabled."""
    if not COLOR["enabled"]:
        return text
    return f"\033[{ansi}m{text}\033[0m"


@dataclass
class ToolCall:
    kind: str
    body: str


@dataclass(slots=True)
class State:
    model: str
    provider: str
    cwd: Path
    yes: bool = False
    session: str = "code"
    history: str = ""
    context: str = ""
    short: bool = False
    todo: str = ""
    last_goal: str = ""
    hooks: dict[str, Any] | None = None
    sandbox: sandbox_mod.SandboxPolicy | None = None
    auto_poke: bool = False
    pokes: int = 0
    ledger: evidence.Ledger | None = None
    guard: evidence.FailureGuard | None = None


class Emitter:
    """Collect (and optionally stream) machine-readable agent events."""

    def __init__(self, fmt: str, output: Callable[[str], None]) -> None:
        self.fmt = fmt
        self.output = output
        self.events: list[dict[str, Any]] = []
        self.had_error = False

    def emit(self, kind: str, **data: Any) -> None:
        event = {"type": kind, **data}
        self.events.append(event)
        if kind == "error":
            self.had_error = True
        if self.fmt == "ndjson":
            self.output(json.dumps(event, ensure_ascii=False))

    def finish(self) -> None:
        if self.fmt == "json":
            self.output(json.dumps({"events": self.events}, ensure_ascii=False))


def _json_tool_body(kind: str, payload: dict[str, Any]) -> str | None:
    """Map a structured JSON tool payload to the legacy text body format.

    Returns None when the payload cannot be mapped to a known tool
    body (the block then stays prose, like an unrecognised fence).
    A nested ``args`` object merges over top-level fields (its keys win),
    so payloads split between the two levels still map to one body.
    """
    nested = payload.get("args")
    args: dict[str, Any] = (
        {**payload, **nested} if isinstance(nested, dict) else payload
    )

    def _str(*keys: str) -> str:
        for key in keys:
            value = args.get(key)
            if isinstance(value, str) and value:
                return value
        return ""

    if kind == "write":
        path = _str("path", "file", "target")
        return f"{path}\n---\n{_str('content', 'text', 'body')}" if path else None
    if kind == "edit":
        path, old = _str("path", "file", "target"), _str("old", "old_text", "find")
        return f"{path}\n---\n{old}\n---\n{_str('new', 'new_text', 'replace')}" if path and old else None
    if kind in ("apply_patch", "multiedit"):
        return _str("patch", "diff", "content", "body") or None
    if kind == "mcp":
        server = _str("server")
        tool = _str("tool_name") or (_str("name") if _str("name") != kind else "")
        if not server or not tool:
            return None
        arguments = args.get("arguments", args.get("args", {}))
        return f"{server} {tool} {json.dumps(arguments)}"
    if kind == "batch":
        commands = args.get("commands")
        if isinstance(commands, list) and all(isinstance(c, str) for c in commands):
            return "\n".join(commands)
        return _str("command", "cmd", "text", "body") or None
    if kind in ("bash", "bg"):
        return _str("command", "cmd", "text", "body") or None
    if kind == "grep":
        pattern = _str("pattern", "query", "regex", "text")
        if not pattern:
            return None
        path = _str("path", "target", "dir")
        return f"{pattern}\n---\n{path}" if path else pattern
    return _json_tool_body_rest(kind, args, _str)


def _json_tool_body_rest(
    kind: str, args: dict[str, Any], _str: Callable[..., str]
) -> str | None:
    """Second half of _json_tool_body: the remaining tool kinds."""
    if kind == "schedule":
        direct = _str("command", "text", "body")
        if direct:
            return direct
        action = _str("action")
        if action == "create":
            return f"create {args.get('minutes', '')} {_str('prompt')}"
        if action == "cancel":
            return f"cancel {_str('id', 'job_id')}"
        return "list" if action == "list" else None
    if kind == "todo":
        items = args.get("items") or args.get("steps")
        if isinstance(items, list) and all(isinstance(i, str) for i in items):
            return "\n".join(items)
        return _str("text", "body", "todo")
    if kind in ("read", "list"):
        return _str("path", "target", "file", "dir")
    if kind == "webfetch":
        return _str("url", "target") or None
    if kind in ("websearch", "session_search"):
        return _str("query", "q", "text") or None
    if kind in ("jobs", "discover_tools"):
        return _str("filter", "text", "body")
    return _str("body", "text", "input", "command") or None


def _json_tool_call(body: str) -> ToolCall | None:
    """Parse a ```json tool-call block; None if not a known tool call."""
    try:
        payload = json.loads(body)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    kind_value = payload.get("tool", payload.get("name"))
    if not isinstance(kind_value, str) or kind_value.lower() not in TOOL_KINDS:
        return None
    kind = kind_value.lower()
    converted = _json_tool_body(kind, payload)
    if converted is None:
        return None
    return ToolCall(kind, converted)


def parse_tool_calls(text: str) -> tuple[str, list[ToolCall]]:
    """Split model text into prose and recognised tool blocks."""
    calls: list[ToolCall] = []
    prose: list[str] = []
    pos = 0
    for match in _BLOCK.finditer(text or ""):
        prose.append(text[pos:match.start()])
        kind = match.group(1).lower()
        if kind in TOOL_KINDS:
            calls.append(ToolCall(kind, match.group(2).strip("\n")))
        elif kind == "json":
            call = _json_tool_call(match.group(2))
            if call is not None:
                calls.append(call)
            else:
                prose.append(match.group(0))
        else:
            prose.append(match.group(0))
        pos = match.end()
    prose.append(text[pos:] if text else "")
    return "\n".join(p.strip() for p in prose if p.strip()).strip(), calls


def resolve_path(state: State, raw: str, kind: str) -> Path:
    """Resolve a model-supplied path inside the project, or require a grant."""
    raw = (raw or "").strip().strip('"`')
    if not raw:
        raise ValueError("empty path")
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = state.cwd / path
    path = path.resolve()
    try:
        path.relative_to(state.cwd.resolve())
    except ValueError:
        if not permissions.is_granted(str(path), kind):
            raise ValueError(f"outside project; allow it with: ai grant {path} {kind}")
    return path


def first_line(body: str) -> str:
    return body.splitlines()[0].strip() if body else ""


def rest_after_header(body: str) -> str:
    parts = body.split("\n---\n", 1)
    return parts[1] if len(parts) > 1 else ""


def tool_read(state: State, body: str) -> str:
    path = resolve_path(state, first_line(body), "read")
    if not permissions.os_access(str(path)):
        raise ValueError(f"not readable: {path}")
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    shown = [f"{i:>4} {line}" for i, line in enumerate(lines[:MAX_LINES], 1)]
    if len(lines) > MAX_LINES:
        shown.append(f"... {len(lines) - MAX_LINES} more lines")
    return "\n".join(shown) or "(empty file)"


def tool_list(state: State, body: str) -> str:
    path = resolve_path(state, first_line(body) or ".", "read")
    if not path.is_dir():
        raise ValueError(f"not a directory: {path}")
    entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
    return "\n".join(f"{'d' if e.is_dir() else 'f'}  {e.name}" for e in entries[:MAX_LINES])


def iter_files(path: Path) -> Iterator[Path]:
    """Walk a file or directory, skipping caches, venvs and huge files."""
    if path.is_file():
        yield path
        return
    for root, dirs, files in os.walk(path):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for name in files:
            if name.startswith("."):
                continue
            candidate = Path(root) / name
            try:
                if candidate.stat().st_size <= MAX_FILE_BYTES:
                    yield candidate
            except OSError:
                continue


def tool_grep(state: State, body: str) -> str:
    pattern = first_line(body)
    if not pattern:
        raise ValueError("grep needs a pattern on the first line")
    try:
        regex = re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid regex: {exc}") from exc
    path = resolve_path(state, rest_after_header(body) or ".", "read")
    if not path.exists():
        raise ValueError(f"not found: {path}")
    matches: list[str] = []
    for file in iter_files(path):
        try:
            lines = file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for number, line in enumerate(lines, 1):
            if regex.search(line):
                try:
                    shown = file.relative_to(state.cwd.resolve())
                except ValueError:
                    shown = file
                matches.append(f"{shown}:{number}: {line.strip()}")
                if len(matches) >= MAX_LINES:
                    return "\n".join(matches)[:MAX_OUTPUT]
    return "\n".join(matches)[:MAX_OUTPUT] or "(no matches)"


def safe_url(raw: str) -> bool:
    """Only public http(s) targets; no credentials, private or loopback IPs."""
    try:
        parts = urllib.parse.urlsplit((raw or "").strip())
    except ValueError:
        return False
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False
    if parts.username or parts.password or "@" in parts.netloc:
        return False
    host = parts.hostname.lower().strip("[]")
    candidates = []
    try:
        candidates.append(ipaddress.ip_address(host))
    except ValueError:
        try:
            for info in socket.getaddrinfo(host, parts.port or None):
                candidates.append(ipaddress.ip_address(info[4][0]))
        except (OSError, ValueError):
            return False
    return all(
        not ip.is_private and not ip.is_loopback and not ip.is_link_local
        and not ip.is_reserved and not ip.is_multicast
        for ip in candidates
    )


class GuardedRedirect(urllib.request.HTTPRedirectHandler):
    """Re-apply the SSRF check after every redirect."""

    def redirect_request(self, req: urllib.request.Request, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> urllib.request.Request | None:
        if not safe_url(newurl):
            raise ValueError("redirect to a blocked address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_text(url: str, timeout: int = 10) -> str:
    """Fetch a validated public URL and return decoded text."""
    if not safe_url(url):
        raise ValueError("blocked or invalid URL (public http(s) only, no credentials)")
    try:
        opener = urllib.request.build_opener(GuardedRedirect())
        request = urllib.request.Request(
            url, headers={"User-Agent": "ai-cli code agent/1.0"}
        )
        with opener.open(request, timeout=timeout) as response:
            data: bytes = response.read(MAX_FETCH)
            charset = response.headers.get_content_charset() or "utf-8"
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise ValueError(f"fetch failed: {exc}") from exc
    return data.decode(charset, errors="replace")


def clean_html(fragment: str) -> str:
    text = re.sub(r"<[^>]+>", " ", fragment or "")
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


def tool_webfetch(state: State, body: str) -> str:
    text = fetch_text(first_line(body).strip())
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
    return clean_html(text)[:MAX_OUTPUT] or "(empty page)"


def decode_ddg_url(url: str) -> str:
    """Unwrap DuckDuckGo's /l/?uddg= redirects into the real target."""
    raw = html_lib.unescape(url)
    target = urllib.parse.parse_qs(urllib.parse.urlsplit(raw).query).get("uddg", [""])[0]
    if target:
        return target
    return f"https:{raw}" if raw.startswith("//") else raw


def snippet_after(text: str, pos: int) -> str:
    match = re.search(r"result-snippet[^>]*>(.*?)</td>", text[pos:pos + 1000], re.S | re.I)
    return clean_html(match.group(1))[:200] if match else ""


def parse_ddg_html(text: str, limit: int = 5) -> list[str]:
    """Pull title/URL/snippet triples out of a DuckDuckGo result page."""
    results = []
    for match in re.finditer(r"<a\b([^>]*)>(.*?)</a>", text or "", re.S | re.I):
        attrs, inner = match.group(1), match.group(2)
        klass = re.search(r"class\s*=\s*['\"]([^'\"]*)['\"]", attrs, re.I)
        href = re.search(r"href\s*=\s*['\"]([^'\"]*)['\"]", attrs, re.I)
        if not (klass and href and re.search(r"result__a|result-link", klass.group(1))):
            continue
        title = clean_html(inner)
        if not title:
            continue
        line = f"- {title}\n  {decode_ddg_url(href.group(1))}"
        snippet = snippet_after(text, match.end())
        if snippet:
            line += f"\n  {snippet}"
        results.append(line)
        if len(results) >= limit:
            break
    return results


def parse_ddg_answer(text: str, limit: int = 3) -> list[str]:
    """Fallback parser for DuckDuckGo's keyless Instant Answer JSON."""
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return []
    results = []
    if data.get("AbstractText"):
        results.append(
            f"- {data.get('Heading', 'Answer')}\n  {data['AbstractText'][:300]}\n"
            f"  {data.get('AbstractURL', '')}"
        )
    for topic in (data.get("RelatedTopics") or [])[:limit]:
        if topic.get("Text") and topic.get("FirstURL"):
            results.append(f"- {topic['Text'][:300]}\n  {topic['FirstURL']}")
        if len(results) >= limit:
            break
    return results


def tool_websearch(state: State, body: str) -> str:
    query = (body or "").strip()
    if not query:
        raise ValueError("websearch needs a query")
    if len(query) > MAX_QUERY:
        raise ValueError(f"query too long (max {MAX_QUERY} chars)")
    encoded = urllib.parse.quote(query)
    for url, parser in (
        (WEBSEARCH_HTML.format(query=encoded), parse_ddg_html),
        (WEBSEARCH_HTML_ALT.format(query=encoded), parse_ddg_html),
        (WEBSEARCH_API.format(query=encoded), parse_ddg_answer),
    ):
        try:
            results = parser(fetch_text(url, timeout=12))
        except ValueError:
            continue
        if results:
            return "\n".join(results)[:MAX_OUTPUT]
    return "(no web results; check network or try a different query)"


def tool_todo(state: State, body: str) -> str:
    lines = [line for line in body.splitlines() if line.strip()][:30]
    if not lines:
        return state.todo or "(no todo)"
    state.todo = "\n".join(lines)[:MAX_OUTPUT]
    done = sum(1 for line in lines if line.lstrip().startswith(("- [x]", "- [X]")))
    return f"Todo updated: {done}/{len(lines)} steps checked."


def tool_batch(state: State, body: str) -> str:
    """Run several gated commands in order; stop at the first blocked one."""
    results = []
    for line in body.splitlines():
        command = line.strip()
        if not command:
            continue
        result = tool_bash(state, command)
        results.append(f"$ {command}\n{result}")
        if result.startswith("blocked:"):
            break
    return "\n".join(results)[:MAX_OUTPUT] or "(no commands)"


def tool_mcp(state: State, body: str) -> str:
    """Call a configured MCP server tool through `ai mcp call`."""
    parts = (body or "").strip().split(maxsplit=2)
    if len(parts) < 2:
        raise ValueError("mcp needs: server tool [json-arguments]")
    payload = parts[2] if len(parts) > 2 else "{}"
    try:
        json.loads(payload)
    except ValueError as exc:
        raise ValueError(f"mcp arguments must be valid JSON: {exc}") from exc
    command = (
        f"ai mcp call {shlex.quote(parts[0])} {shlex.quote(parts[1])} "
        f"{shlex.quote(payload)}"
    )
    return tool_bash(state, command)


def tool_session_search(state: State, body: str) -> str:
    """Search saved coding sessions and return short snippets."""
    query = (body or "").strip()
    if not query:
        raise ValueError("session_search needs a query")
    tokens = re.findall(r"[a-z0-9_]+", query.lower())
    key = query.lower()
    hits = []
    for row in list_sessions()[:30]:
        data = load_session(row["name"]) or {}
        history = data.get("history", "")
        low = history.lower()
        score = sum(1 for token in tokens if token in low)
        if score or (not tokens and key in low):
            tail = compact_history(history, 600).strip().replace("\n", " ")
            hits.append(f"{row['name']}: ...{tail[-400:]}")
        if len(hits) >= 8:
            break
    return "\n".join(hits)[:MAX_OUTPUT] or "(no matching sessions)"


def tool_discover(state: State, body: str) -> str:
    filt = (body or "").strip().lower()
    lines = [
        f"- {name}: {desc}"
        for name, desc in sorted(TOOL_DESCRIPTIONS.items())
        if not filt or filt in name or filt in desc.lower()
    ]
    return "\n".join(lines) or "(no matching tools)"


def tool_bg(state: State, body: str) -> str:
    command = (body or "").strip()
    if not command:
        raise ValueError("bg needs a command")
    decision = evaluate(command, assume_yes=state.yes)
    if not decision.allowed:
        audit.record("blocked", command, ok=False, meta={"reason": decision.reason, "source": "code-bg"})
        return f"blocked: {decision.reason}"
    JOB_DIR.mkdir(parents=True, exist_ok=True)
    job_id = f"job{len(JOBS) + 1}"
    log = JOB_DIR / f"{job_id}.log"
    handle = log.open("wb")
    effective_sandbox = state.sandbox if state.sandbox is not None else sandbox_mod.policy_from_env()
    process: subprocess.Popen[str]
    try:
        if effective_sandbox.enabled:
            process = sandbox_mod.popen_sandboxed(
                command, effective_sandbox, stdout=handle,
                stderr=subprocess.STDOUT, cwd=str(state.cwd),
            )
        else:
            process = subprocess.Popen(
                shlex.split(command), stdout=handle,
                stderr=subprocess.STDOUT, cwd=state.cwd, text=True,
            )
    except (OSError, sandbox_mod.SandboxUnavailable) as exc:
        handle.close()
        raise ValueError(f"bg failed: {exc}") from exc
    JOBS[job_id] = {"command": command, "process": process, "log": log}
    audit.record("shell", command, ok=True, meta={"source": "code-bg", "job": job_id})
    return f"Started {job_id}: {command} (inspect with /jobs or jobs tool)"


def tool_jobs(state: State, body: str = "") -> str:
    if not JOBS:
        return "(no background jobs)"
    lines = []
    for job_id, job in JOBS.items():
        status = job["process"].poll()
        label = "running" if status is None else f"exit {status}"
        tail = ""
        if job["log"].exists():
            tail = job["log"].read_text(encoding="utf-8", errors="replace")[-300:].strip()
        lines.append(f"{job_id} [{label}] {job['command']}\n  {tail}")
    return "\n".join(lines)[:MAX_OUTPUT]


def tool_schedule(state: State, body: str) -> str:
    """Manage one-shot/recurring tasks: 'create <minutes> <prompt>', 'list', 'cancel <id>'."""
    try:
        import schedule as sched
    except ImportError:
        return "error: schedule module unavailable in this install"
    parts = body.strip().split(maxsplit=1)
    action = parts[0].lower() if parts else "list"
    arg = parts[1].strip() if len(parts) > 1 else ""
    if action == "list":
        jobs = sched.list_jobs()
        return "\n".join(sched.format_job(j) for j in jobs) or "(no scheduled tasks)"
    if action == "cancel":
        return "Cancelled" if sched.cancel(arg) else f"No such job: {arg}"
    if action == "create":
        minutes, _, prompt = arg.partition(" ")
        try:
            value = float(minutes)
        except ValueError:
            return "error: usage is 'create <minutes> <prompt>'"
        if not prompt.strip():
            return "error: a prompt is required"
        job = sched.create(prompt.strip(), in_minutes=value, cwd=str(state.cwd))
        return f"Created {job['id']}: {sched.format_job(job)}"
    return "error: use create|list|cancel"


def tool_bash(state: State, command: str) -> str:
    command = command.strip()
    decision = evaluate(command, assume_yes=state.yes)
    if not decision.allowed:
        audit.record("blocked", command, ok=False, meta={"reason": decision.reason, "source": "code"})
        return f"blocked: {decision.reason}"
    effective_sandbox = state.sandbox if state.sandbox is not None else sandbox_mod.policy_from_env()
    output, code = run_command(command, cwd=str(state.cwd), sandbox=effective_sandbox)
    audit.record("shell", command, ok=(code == 0), meta={"exit": code, "source": "code"})
    return f"{output}\n[exit {code}]" if output else f"[exit {code}]"


def tool_write(state: State, body: str) -> str:
    path = resolve_path(state, first_line(body), "write")
    content = rest_after_header(body)
    if path.exists():
        recover.protect(str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return f"Wrote {len(content.encode('utf-8'))} bytes to {path} (backup saved)"


def tool_edit(state: State, body: str) -> str:
    parts = body.split("\n---\n", 2)
    if len(parts) != 3:
        raise ValueError("edit needs: path --- old text --- new text")
    path = resolve_path(state, first_line(parts[0]), "write")
    old, new = parts[1], parts[2]
    text = path.read_text(encoding="utf-8", errors="replace")
    if old not in text:
        raise ValueError("old text not found; read the file again")
    recover.protect(str(path))
    path.write_text(text.replace(old, new, 1), encoding="utf-8")
    return f"Edited {path} (backup saved)"


def tool_apply_patch(state: State, body: str) -> str:
    """Apply a unified apply_patch block, backing up every file it touches."""
    import patcher
    ops = patcher.parse_patch(body)
    staged: dict[Path, str] = {}
    reports = []
    for op in ops:
        path = resolve_path(state, op.path, "write")
        if op.kind == "delete":
            if not path.exists() and path not in staged:
                raise ValueError(f"cannot delete missing file: {op.path}")
            staged.pop(path, None)
            recover.protect(str(path))
            path.unlink(missing_ok=True)
            reports.append(f"Deleted {path}")
            continue
        if op.kind == "add":
            if path.exists() or path in staged:
                raise ValueError(f"cannot add existing file: {op.path}")
            content = patcher.apply_add(op.lines)
        else:  # update
            if path in staged:
                original = staged[path]
            elif path.exists():
                original = path.read_text(encoding="utf-8", errors="replace")
            else:
                raise ValueError(f"cannot update missing file: {op.path}")
            content = patcher.apply_update(original, op.hunks)
        staged[path] = content
        if path.exists():
            recover.protect(str(path))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        reports.append(f"{'Added' if op.kind == 'add' else 'Updated'} {path}")
    return "\n".join(reports)[:MAX_OUTPUT]


def tool_multiedit(state: State, body: str) -> str:
    """Apply several targeted edits, each backed up like a single edit."""
    chunks = [chunk.strip() for chunk in body.split("\n===\n") if chunk.strip()]
    if not chunks:
        raise ValueError("multiedit needs at least one path --- old --- new block")
    reports = []
    for chunk in chunks:
        parts = chunk.split("\n---\n", 2)
        if len(parts) != 3:
            raise ValueError("each block needs: path --- old text --- new text")
        reports.append(tool_edit(state, "\n---\n".join(parts)))
    return "\n".join(reports)[:MAX_OUTPUT]


def execute(state: State, call: ToolCall) -> str:
    """Run one tool call. Errors are returned as text so the model can retry."""
    try:
        if call.kind == "bash":
            return tool_bash(state, call.body)
        if call.kind == "batch":
            return tool_batch(state, call.body)
        if call.kind == "mcp":
            return tool_mcp(state, call.body)
        if call.kind == "discover_tools":
            return tool_discover(state, call.body)
        if call.kind == "bg":
            return tool_bg(state, call.body)
        if call.kind == "jobs":
            return tool_jobs(state, call.body)
        if call.kind == "schedule":
            return tool_schedule(state, call.body)
        if call.kind == "session_search":
            return tool_session_search(state, call.body)
        if call.kind == "multiedit":
            return tool_multiedit(state, call.body)
        if call.kind == "apply_patch":
            return tool_apply_patch(state, call.body)
        if call.kind == "list":
            return tool_list(state, call.body)
        if call.kind == "grep":
            return tool_grep(state, call.body)
        if call.kind == "webfetch":
            return tool_webfetch(state, call.body)
        if call.kind == "websearch":
            return tool_websearch(state, call.body)
        if call.kind == "todo":
            return tool_todo(state, call.body)
        if call.kind == "read":
            return tool_read(state, call.body)
        if call.kind == "write":
            return tool_write(state, call.body)
        if call.kind == "edit":
            return tool_edit(state, call.body)
    except (ValueError, OSError, RuntimeError) as exc:
        return f"error: {exc}"
    return "error: unknown tool"


def show_call(output: Callable[[str], None], call: ToolCall) -> None:
    label = {
        "read": "Read", "list": "List", "grep": "Grep",
        "webfetch": "Fetch", "websearch": "WebSearch",
        "todo": "Todo", "bash": "Bash", "batch": "Batch", "bg": "Bg",
        "jobs": "Jobs", "write": "Write", "edit": "Edit",
        "multiedit": "MultiEdit", "apply_patch": "ApplyPatch", "mcp": "MCP",
        "session_search": "SessionSearch", "discover_tools": "Tools",
        "schedule": "Schedule",
    }
    ansi = CALL_COLORS.get(call.kind, "37")
    detail = call.body.splitlines()[0] if call.body and call.kind != "bash" else call.body.strip()
    name = paint(label.get(call.kind, call.kind), ansi)
    output(f"  {paint('●', ansi)} {name}({detail[:100]})")


def show_result(output: Callable[[str], None], text: str) -> None:
    lines = text.splitlines()
    for line in lines[:40]:
        output("    " + line)
    if len(lines) > 40:
        output(f"    ... {len(lines) - 40} more lines")


def ask(state: State, generate: Callable[[dict[str, Any]], str], prompt: str, system: str = "") -> str:
    payload = {
        "prompt": prompt,
        "system": system or (CODE_SYSTEM_SHORT if state.short else CODE_SYSTEM),
        "history": "",
        "command_only": False,
        "max_new_tokens": 600,
        "temperature": 0.3,
        "top_p": 0.95,
        "model": state.model,
        "provider": state.provider,
        "session": "",
        "failover": True,
    }
    return generate(payload)


def show_diff(state: State, output: Callable[[str], None]) -> None:
    """Read-only diff review; never modifies the project or asks for approval."""
    import shlex

    cwd = shlex.quote(str(state.cwd))
    for command in ("git diff --stat", "git diff"):
        text, code = run_command(f"git -C {cwd} {command}")
        if code != 0:
            output("  Not a git repository (or git unavailable).")
            return
        if text.strip():
            show_result(output, text)


def cli_tool(state: State, output: Callable[[str], None], command: str, inject: bool = True) -> None:
    """Run an existing ai command through the same safety gate as model tools."""
    result = tool_bash(state, command)
    show_result(output, result)
    if inject:
        state.context += f"\n[{command}]\n{result[:MAX_OUTPUT]}\n"


def compact_history(history: str, keep: int = 2000) -> str:
    """Keep the tail of a long transcript so a long session stays usable."""
    if len(history) <= keep:
        return history
    return f"[... {len(history) - keep} earlier characters compacted ...]\n" + history[-keep:]


def call_target(call: ToolCall) -> str:
    return call.body.strip() if call.kind == "bash" else first_line(call.body)


def build_context(state: State, goal: str) -> str:
    """AlphaCode step 2: gather project, session, memory and skill context."""
    parts = [f"Project directory: {state.cwd}"]
    if state.todo:
        parts.append("Todo:\n" + state.todo)
    if state.ledger is not None:
        block = state.ledger.context_block()
        if block:
            parts.append(block)
    if state.context:
        parts.append(state.context)
    if state.history:
        parts.append("Previous conversation:\n" + compact_history(state.history, 2000))
    try:
        import memory
        recalled = memory.format_context(goal)
        if recalled:
            parts.append(recalled)
    except ImportError:
        pass
    if not state.short:
        try:
            import skills
            catalogue = skills.catalogue()
            if catalogue:
                parts.append(catalogue)
        except ImportError:
            pass
    parts.append(f"Task: {goal}")
    budget = 4000 if state.short else 12000
    return "\n\n".join(trim_context(parts, budget))


def trim_context(parts: list[str], budget: int) -> list[str]:
    """Keep as much optional context as fits, truncating the last block
    instead of dropping it wholesale so the budget is used fully."""
    project, task = parts[0], parts[-1]
    total = len(project) + len(task)
    if total > budget:
        project = project[: max(0, budget - len(task) - 20)] + "..."
        total = len(project) + len(task)
    kept = []
    for part in reversed(parts[1:-1]):
        if total + len(part) <= budget:
            kept.append(part)
            total += len(part)
            continue
        remaining = budget - total
        if remaining >= 200:
            kept.append(part[: remaining - 20] + "\n...[truncated]")
            total = budget
        break
    return [project] + list(reversed(kept)) + [task]


def persist(state: State, output: Callable[[str], None] | None = None) -> "Path":
    """Save the session continuously, not only when the REPL exits."""
    saved = save_session(
        state.session, state.history,
        {
            "model": state.model, "cwd": str(state.cwd), "context": state.context,
            "todo": state.todo, "short": state.short,
        },
    )
    path = Path(saved)
    if output:
        output(f"  Session saved: {path}")
    return path


POKE_CAP = 2  # AlphaCode auto_poke: at most two self-followups per turn
POKE_GOAL = "Continue the remaining work you listed. Do not repeat finished steps."
# Tools that change the working tree; any success revokes prior verification.
MUTATING_TOOLS = {"write", "edit", "multiedit", "apply_patch"}
# Read-only kinds (no filesystem/state mutation); consecutive runs of these
# may execute in parallel. Everything else stays strictly sequential.
READONLY_TOOLS = {"read", "list", "grep", "discover_tools", "jobs", "session_search"}


def _unfinished(prose: str) -> bool:
    """True when the report's Remaining: line names unfinished work."""
    for line in (prose or "").splitlines():
        if line.strip().lower().startswith("remaining:"):
            value = line.split(":", 1)[1].strip().lower()
            return value not in ("none", "n/a", "-", "")
    return False


def fire_hook(state: State, name: str, emit: Callable[..., None] | None, context: str = "") -> bool:
    """Run a lifecycle hook; return True when a pre_tool gate blocks the call."""
    if not state.hooks:
        return False
    try:
        import hooks as hooks_mod
    except ImportError:
        return False
    result = hooks_mod.run_hook(name, state.hooks, cwd=state.cwd,
                                context=context, yes=state.yes)
    if not result["ran"]:
        return False
    if emit:
        emit("hook", hook=name, ok=result["ok"], blocked=result["blocked"],
             output=result["output"])
    return cast(bool, result["blocked"])


def run_turn(state: State, generate: Callable[[dict[str, Any]], str], goal: str,
             output: Callable[[str], None], max_iter: int,
             emit: Callable[..., None] | None = None) -> None:
    """One agentic turn: alternate model replies and tool results."""
    state.last_goal = goal
    state.pokes = 0
    import evidence
    if state.ledger is None:
        state.ledger = evidence.Ledger()
    state.guard = evidence.FailureGuard()
    fire_hook(state, "turn_start", emit, goal)
    context = build_context(state, goal)
    for _ in range(max_iter):
        try:
            reply = ask(state, generate, context)
        except Exception as exc:  # noqa: BLE001 - report model errors, do not crash the REPL
            if emit:
                emit("error", error=str(exc))
            output(f"  model error: {exc}")
            fire_hook(state, "turn_end", emit, goal)
            return
        prose, calls = parse_tool_calls(reply)
        if not calls:
            output("\n" + (prose or "(no answer)"))
            if emit:
                emit("final", text=prose)
            state.history += f"User: {goal}\nAssistant: {prose}\n"
            if state.auto_poke and state.pokes < POKE_CAP and _unfinished(prose):
                state.pokes += 1
                goal = POKE_GOAL
                context = build_context(state, goal)
                continue
            fire_hook(state, "turn_end", emit, goal)
            return
        context += f"\n\nAssistant: {reply}"
        context, stopped = _run_calls(state, calls, output, emit, context)
        if stopped:
            note = (f"Stopping: the same command failed {evidence.FAILURE_LIMIT} "
                    f"times in a row. Change approach before retrying.")
            output("\n" + note)
            if emit:
                emit("error", error=note)
            fire_hook(state, "turn_end", emit, goal)
            return


def run_one_call(state: State, call: ToolCall, output: Callable[[str], None],
                 emit: Callable[..., None] | None) -> str:
    """Execute one tool call around its pre/post hooks; return its result."""
    show_call(output, call)
    if fire_hook(state, "pre_tool", emit, call_target(call)):
        result = "blocked by pre_tool hook"
    else:
        result = execute(state, call)
        fire_hook(state, "post_tool", emit, result[:2000])
    show_result(output, result)
    if emit:
        emit("tool", tool=call.kind, target=call_target(call), result=result)
    track_outcome(state, call, result)
    return result


def _readonly_runs(calls: list[ToolCall]) -> list[list[ToolCall]]:
    """Split calls into maximal read-only runs and singleton other calls."""
    runs: list[list[ToolCall]] = []
    current: list[ToolCall] = []
    for call in calls:
        if call.kind in READONLY_TOOLS:
            current.append(call)
            continue
        if current:
            runs.append(current)
            current = []
        runs.append([call])
    if current:
        runs.append(current)
    return runs


def _run_readonly_group(state: State, group: list[ToolCall],
                        output: Callable[[str], None],
                        emit: Callable[..., None] | None) -> list[tuple[ToolCall, str]]:
    """Run a read-only group: hooks/output sequential, execution parallel.

    show_call/show_result lines are buffered per call and flushed in the
    original per-call pairing after execution, so the output stream and the
    emit("tool", ...) order are byte-identical to sequential execution.
    """
    call_lines: list[list[str]] = [[] for _ in group]
    for lines, call in zip(call_lines, group):
        show_call(lines.append, call)
    blocked = [fire_hook(state, "pre_tool", emit, call_target(call)) for call in group]
    results = ["blocked by pre_tool hook" if block else "" for block in blocked]
    runnable = [i for i, block in enumerate(blocked) if not block]
    if runnable:
        with ThreadPoolExecutor(max_workers=min(4, len(group))) as pool:
            futures = {pool.submit(execute, state, group[i]): i for i in runnable}
            for future, index in futures.items():
                results[index] = future.result()
    result_lines: list[list[str]] = [[] for _ in group]
    for lines, result in zip(result_lines, results):
        show_result(lines.append, result)
    pairs: list[tuple[ToolCall, str]] = []
    for index, call in enumerate(group):
        if not blocked[index]:
            fire_hook(state, "post_tool", emit, results[index][:2000])
        for line in call_lines[index]:
            output(line)
        for line in result_lines[index]:
            output(line)
        if emit:
            emit("tool", tool=call.kind, target=call_target(call), result=results[index])
        track_outcome(state, call, results[index])
        pairs.append((call, results[index]))
        if state.guard is not None and state.guard.tripped:
            break
    return pairs


def _run_calls(state: State, calls: list[ToolCall], output: Callable[[str], None],
               emit: Callable[..., None] | None, context: str) -> tuple[str, bool]:
    """Run one reply's calls in order; parallelise read-only runs only.

    Returns (context, stopped) where stopped means the failure guard tripped
    after some call's tracked outcome, so later calls must not run.
    """
    for run in _readonly_runs(calls):
        pairs: list[tuple[ToolCall, str]]
        if len(run) > 1:  # maximal read-only run (see _readonly_runs)
            pairs = _run_readonly_group(state, run, output, emit)
        else:
            pairs = [(run[0], run_one_call(state, run[0], output, emit))]
        for call, result in pairs:
            context += f"\n[{call.kind} result]\n{result[:MAX_OUTPUT]}"
        if state.guard is not None and state.guard.tripped:
            return context, True
    return context, False


EXIT_MARK = re.compile(r"\[exit (-?\d+)\]\s*$")


def result_ok(result: str) -> bool:
    """Decide whether a tool result represents success.

    Tool results are plain text, so success has to be inferred: explicit
    ``error:``/``blocked:`` prefixes fail, and ``bash`` appends ``[exit N]``
    which is the authoritative signal for a shell command.
    """
    text = (result or "").strip()
    if not text:
        return True
    if text.startswith("error:") or text.startswith("blocked:"):
        return False
    match = EXIT_MARK.search(text)
    if match:
        return int(match.group(1)) == 0
    return True


def track_outcome(state: State, call: ToolCall, result: str) -> None:
    """Feed one tool result into the evidence ledger and failure guard."""
    import evidence
    ledger = state.ledger if state.ledger is not None else evidence.Ledger()
    state.ledger = ledger
    ok = result_ok(result)
    if call.kind in MUTATING_TOOLS and ok:
        ledger.touch()
    if call.kind == "bash":
        command = call.body.strip()
        if evidence.is_check(command):
            ledger.record(command, ok=ok)
        if state.guard is not None:
            state.guard.observe(command, ok)
    elif state.guard is not None:
        state.guard.observe(f"{call.kind}:{call_target(call)}", ok)


def show_skills(arg: str, state: State, output: Callable[[str], None]) -> None:
    try:
        import skills
    except ImportError:
        output("  Skills module is unavailable in this install.")
        return
    if not arg:
        catalogue = skills.catalogue()
        text = catalogue.replace("\n", "\n  ") if catalogue else "No skills installed."
        output("  " + text)
        return
    skill = skills.get(arg)
    if not skill:
        output(f"  No skill named '{arg}'.")
        return
    body = skill.body[:4000]
    state.context += f"\n[skill: {skill.name}]\n{body}\n"
    output(f"  Loaded skill '{skill.name}' into context ({len(body)} chars).")


def show_memory(arg: str, state: State, output: Callable[[str], None]) -> None:
    try:
        import memory
    except ImportError:
        output("  Memory module is unavailable in this install.")
        return
    if arg.startswith("add "):
        entry = memory.add(arg[4:])
        output(f"  Memory #{entry['id']} saved.")
        return
    items = memory.search(arg) if arg else memory.list_memories()[-8:]
    if not items:
        output("  No matching memories." if arg else "  No memories stored.")
        return
    for item in items:
        output(f"  #{item['id']} [{item['kind']}] {item['text'][:160]}")
    context = memory.format_context(arg)
    if context:
        state.context += "\n" + context


def slash_session_search(rest: str, state: State, output: Callable[[str], None]) -> None:
    if not rest.strip():
        output("  Usage: /session-search <query>")
        return
    result = tool_session_search(state, rest.strip())
    show_result(output, result)
    state.context += f"\n[session search: {rest.strip()}]\n{result[:MAX_OUTPUT]}\n"


def slash_websearch(rest: str, state: State, output: Callable[[str], None]) -> None:
    if not rest.strip():
        output("  Usage: /websearch <query>")
        return
    try:
        result = tool_websearch(state, rest.strip())
    except ValueError as exc:
        output(f"  error: {exc}")
        return
    show_result(output, result)
    state.context += f"\n[web search: {rest.strip()}]\n{result[:MAX_OUTPUT]}\n"


def slash_extras(cmd: str, rest: str, state: State, output: Callable[[str], None]) -> bool:
    if cmd == "/theme":
        choice = rest.strip().lower()
        if choice in ("color", "on"):
            COLOR["enabled"] = True
        elif choice in ("plain", "off"):
            COLOR["enabled"] = False
        elif choice == "auto":
            COLOR["enabled"] = sys.stdout.isatty() and not os.environ.get("NO_COLOR")
        else:
            output("  Usage: /theme color|plain|auto")
            return True
        output(f"  Theme: {'color' if COLOR['enabled'] else 'plain'}")
        return True
    if cmd == "/tools":
        show_result(output, tool_discover(state, rest))
        return True
    if cmd == "/jobs":
        show_result(output, tool_jobs(state))
        return True
    if cmd == "/schedule":
        show_result(output, tool_schedule(state, rest))
        return True
    if cmd == "/autopoke":
        state.auto_poke = not state.auto_poke
        output(f"  Auto-poke: {'on' if state.auto_poke else 'off'}")
        return True
    if cmd == "/hooks":
        import hooks as hooks_mod
        configured = state.hooks or {}
        names = [n for n in hooks_mod.HOOK_NAMES if configured.get(n)]
        if names:
            output("  Configured hooks: " + ", ".join(names))
            output(f"  pre_tool timeout: {configured.get('pre_tool_timeout_ms', 5000)} ms")
        else:
            output("  No lifecycle hooks configured (add a 'hooks' block in ~/.ai-cli.json).")
        return True
    if cmd in ("/evidence", "/verify"):
        show_evidence(state, output)
        return True
    return False


def show_evidence(state: State, output: Callable[[str], None]) -> None:
    """Print the verification ledger: fresh, stale and failed checks."""
    import evidence
    ledger = state.ledger if state.ledger is not None else evidence.Ledger()
    state.ledger = ledger
    output("  " + ledger.summary())
    for entry in ledger.entries[-10:]:
        if not entry.ok:
            mark = "FAILED"
        else:
            mark = "STALE" if entry.stale else "ok"
        output(f"  [{mark}] {entry.command[:110]}")


def slash_view(cmd: str, rest: str, state: State, output: Callable[[str], None]) -> bool:
    """Handle read-only / informational slash commands."""
    arg = rest.split()[0] if rest.split() else ""
    if slash_extras(cmd, rest, state, output):
        return True
    if cmd == "/help":
        output(HELP)
    elif cmd == "/diff":
        show_diff(state, output)
    elif cmd == "/compact":
        before = len(state.history)
        state.history = compact_history(state.history)
        output(f"  Compacted history: {before} -> {len(state.history)} chars.")
    elif cmd == "/clear":
        state.history = ""
        state.context = ""
        output("  History and context cleared.")
    elif cmd == "/short":
        state.short = not state.short
        output(f"  Compact prompt: {'on' if state.short else 'off'}")
    elif cmd == "/skills":
        show_skills(arg, state, output)
    elif cmd == "/memory":
        show_memory(rest, state, output)
    elif cmd == "/todo":
        output("  " + (state.todo.replace("\n", "\n  ") if state.todo else "No todo yet."))
    elif cmd == "/swarm" and rest.strip():
        cli_tool(state, output, f"ai swarm {shlex.quote(rest.strip())}")
    elif cmd in ("/doctor", "/models"):
        cli_tool(state, output, f"ai {cmd[1:]}")
    elif cmd == "/sessions":
        rows = list_sessions()
        if not rows:
            output("  No saved coding sessions.")
        for row in rows[:20]:
            output(f"  {row['name']}  ({row['turns']} turns, {row['updated']})")
    elif cmd == "/session-search":
        slash_session_search(rest, state, output)
    elif cmd == "/mcp":
        cli_tool(state, output, "ai mcp list")
    elif cmd == "/websearch":
        slash_websearch(rest, state, output)
    elif cmd == "/plugins":
        cli_tool(state, output, "ai plugins list", inject=False)
    else:
        return False
    return True


def make_plan(state: State, generate: Callable[[dict[str, Any]], str], goal: str,
              output: Callable[[str], None]) -> None:
    """AlphaCode step 3: produce a short checkable plan and keep it in context."""
    system = "Reply with a short numbered plan of at most 6 steps. No tool blocks."
    try:
        plan = ask(state, generate, f"Task: {goal}", system)
    except Exception as exc:  # noqa: BLE001 - a failed plan must not kill the REPL
        output(f"  plan error: {exc}")
        return
    state.context += f"\n[plan for {goal}]\n{plan[:MAX_OUTPUT]}\n"
    output("  Plan loaded into context:\n" + plan[:1000])


def self_review(state: State, generate: Callable[[dict[str, Any]], str] | None,
                output: Callable[[str], None]) -> None:
    """AlphaCode self-review: run git diff, ask the model to critique it."""
    if not generate:
        output("  /review needs a model in this context.")
        return
    cwd = shlex.quote(str(state.cwd))
    diff, code = run_command(f"git -C {cwd} diff")
    if code != 0 or not diff.strip():
        output("  No git diff to review (or git unavailable).")
        return
    show_result(output, diff)
    system = (
        "Review this diff for correctness and completeness. "
        "Reply with concrete issues only, or 'no issues'. No tool blocks."
    )
    try:
        verdict = ask(state, generate, f"Diff:\n{diff[:MAX_OUTPUT]}", system)
    except Exception as exc:  # noqa: BLE001 - advisory command must not kill the REPL
        output(f"  review error: {exc}")
        return
    state.context += f"\n[self-review of diff]\n{verdict[:MAX_OUTPUT]}\n"
    output("  Self-review loaded into context:\n" + verdict[:1000])


def slash_model(cmd: str, rest: str, state: State, output: Callable[[str], None],
                generate: Callable[[dict[str, Any]], str] | None) -> bool:
    """Slash commands that need a live model call."""
    if cmd == "/review":
        self_review(state, generate, output)
        return True
    if cmd == "/plan":
        if generate:
            make_plan(state, generate, rest.strip() or state.last_goal or "the task", output)
        else:
            output("  /plan needs a model in this context.")
        return True
    if cmd == "/initiative":
        if not generate:
            output("  /initiative needs a model in this context.")
            return True
        try:
            advice = ask(
                state, generate,
                f"Project: {state.cwd}\nRecent: {state.history[-1000:]}\n"
                "Suggest 1-3 concrete next steps.",
                "Reply with 1-3 short next steps. No tool blocks.",
            )
        except Exception as exc:  # noqa: BLE001 - advisory command must not kill the REPL
            output(f"  initiative error: {exc}")
            return True
        state.context += f"\n[initiative]\n{advice[:MAX_OUTPUT]}\n"
        output("  Next steps:\n" + advice[:1000])
        return True
    if cmd == "/poke":
        if not state.last_goal:
            output("  No previous task to continue.")
        elif generate:
            run_turn(state, generate, state.last_goal + " — continue and verify", output, 12)
        else:
            output("  /poke needs a model in this context.")
        return True
    return False


def apply_slash(line: str, state: State, output: Callable[[str], None],
                generate: Callable[[dict[str, Any]], str] | None = None) -> str:
    """Handle a slash command. Returns 'exit' to quit, 'ok' when handled."""
    parts = line.split()
    cmd = parts[0].lower() if parts else ""
    arg = parts[1] if len(parts) > 1 else ""
    split = line.split(maxsplit=1)
    rest = split[1] if len(split) > 1 else ""
    if cmd in ("/exit", "/quit"):
        return "exit"
    if slash_view(cmd, rest, state, output):
        return "ok"
    if slash_model(cmd, rest, state, output, generate):
        return "ok"
    if cmd == "/model" and arg:
        state.model = arg
        output(f"  Model: {arg}")
    elif cmd == "/provider" and arg:
        state.provider = arg
        output(f"  Provider: {arg}")
    elif cmd == "/cwd" and arg:
        path = Path(arg).expanduser().resolve()
        if path.is_dir():
            state.cwd = path
            output(f"  Directory: {path}")
        else:
            output(f"  Not a directory: {path}")
    elif cmd == "/yes":
        state.yes = not state.yes
        output(f"  Dangerous-command approval: {'on' if state.yes else 'off'}")
    elif cmd == "/grant" and arg:
        kind = parts[2] if len(parts) > 2 else "read"
        result = permissions.grant(arg, kind)
        output(f"  Grant: {result.get('path', arg)} ({kind})")
    elif cmd == "/resume" and arg:
        data = load_session(arg)
        if data:
            state.history = data.get("history", "")
            state.session = arg
            output(f"  Resumed '{arg}'.")
        else:
            output(f"  No session named '{arg}'.")
    else:
        output(f"  Unknown command: {cmd}. Type /help.")
    return "ok"


def banner(state: State) -> None:
    top = paint("╭─ ai code ───────────────────────────────────", "36")
    bottom = paint("╰─────────────────────────────────────────────", "36")
    output_banner = (
        f"{top}\n"
        f"│ model  {state.model}\n"
        f"│ dir    {state.cwd}\n"
        f"│ prompt {'short' if state.short else 'full'}\n"
        "│ /help for commands  ·  /exit to quit\n"
        f"{bottom}"
    )
    print(output_banner)


def build_generator(helper: str, python: str) -> Callable[[dict[str, Any]], str]:
    """Return a generate(payload) callable backed by ai_helper.py generate."""
    def generate(payload: dict[str, Any]) -> str:
        result = subprocess.run(
            [python, helper, "generate", json.dumps(payload, ensure_ascii=False)],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0 or not result.stdout.strip():
            raise RuntimeError(result.stderr.strip() or "model returned no answer")
        return result.stdout.strip()
    return generate


def load_resume(state: State, resume: str, output: Callable[[str], None]) -> None:
    """Load a saved session into the state, or say it was not found."""
    if not resume:
        return
    if resume == "latest":
        rows = list_sessions()
        if not rows:
            output("  No saved sessions — starting fresh.")
            return
        resume = rows[0]["name"]
    data = load_session(resume)
    if not data:
        output(f"  No saved session named '{resume}' — starting fresh.")
        return
    state.history = data.get("history", "")
    state.context = data.get("metadata", {}).get("context", "")
    state.session = resume
    meta = data.get("metadata", {})
    if meta.get("model"):
        state.model = meta["model"]
    state.todo = meta.get("todo", "")
    state.short = bool(meta.get("short", state.short))


def repl(state: State, generate: Callable[[dict[str, Any]], str], output: Callable[[str], None],
         max_iter: int, read: Callable[[str], str], emit: Callable[..., None] | None) -> None:
    """Interactive loop; shared by plain and machine-readable modes."""
    while True:
        try:
            line = read("❯ ").strip()
        except (EOFError, KeyboardInterrupt):
            output("")
            break
        if not line:
            continue
        if line.startswith("/"):
            if apply_slash(line, state, output, generate) == "exit":
                break
            continue
        run_turn(state, generate, line, output, max_iter, emit)
        persist(state, output)


def load_agent_config() -> tuple[dict[str, Any], bool]:
    """Load lifecycle hooks and the auto_poke feature flag from config.

    Both default to off/empty, so an unconfigured install behaves exactly as
    before. Any config read error is non-fatal.
    """
    hooks: dict[str, Any] = {}
    auto_poke = False
    try:
        import hooks as hooks_mod
        hooks = hooks_mod.load_hooks()
    except (ImportError, OSError, ValueError):
        pass
    try:
        import ai_config
        raw = ai_config.DEFAULT_PATH
        data = json.loads(raw.read_text(encoding="utf-8"))
        features = data.get("features", {}) if isinstance(data, dict) else {}
        auto_poke = bool(features.get("auto_poke", False))
    except (ImportError, OSError, ValueError, AttributeError):
        pass
    return hooks, auto_poke


def run_code_agent(
    generate: Callable[[dict[str, Any]], str],
    *,
    task: str = "",
    model: str = "",
    provider: str = "",
    yes: bool = False,
    max_iter: int = 12,
    input_fn: Callable[[str], str] | None = None,
    output: Callable[[str], None] = print,
    interactive: bool | None = None,
    cwd: Path | None = None,
    resume: str = "",
    short: bool = False,
    fmt: str = "",
    session: str = "",
    sandbox: sandbox_mod.SandboxPolicy | None = None,
) -> int:
    """Entry point. One-shot with a task or piped stdin; REPL on a TTY."""
    state = State(model=model, provider=provider, cwd=Path(cwd or Path.cwd()), yes=yes, short=short, sandbox=sandbox)
    if session:
        state.session = session
    state.hooks, state.auto_poke = load_agent_config()
    load_resume(state, resume, output)
    emitter = Emitter(fmt, output)
    sink = (lambda _s: None) if fmt else output
    if task:
        run_turn(state, generate, task, sink, max_iter, emitter.emit)
        path = persist(state)
        emitter.emit("session", path=str(path))
        emitter.finish()
        return 1 if emitter.had_error else 0
    is_tty = sys.stdin.isatty() if interactive is None else interactive
    if not is_tty:
        run_turn(state, generate, sys.stdin.read().strip(), sink, max_iter, emitter.emit)
        persist(state)
        emitter.finish()
        return 1 if emitter.had_error else 0
    if not fmt:
        banner(state)
    repl(state, generate, sink, max_iter, input_fn or input, emitter.emit)
    path = persist(state)
    emitter.emit("session", path=str(path))
    sink(f"Session saved: {path} (resume with: ai code /resume {state.session})")
    emitter.finish()
    return 1 if emitter.had_error else 0
