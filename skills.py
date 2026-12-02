"""Skills for ai-cli — reusable instruction packages the agent can load.

A skill is a directory containing a ``SKILL.md`` file with YAML-ish front
matter. The format is compatible with the widely used Claude/OpenClaw skill
convention, so existing skill folders can be copied in unchanged:

    skills/<name>/
        SKILL.md          <- required: front matter + instructions
        scripts/...       <- optional: helper scripts (paths substituted)
        reference/...     <- optional: extra docs

SKILL.md:

    ---
    name: nginx-triage
    description: Diagnose a failing nginx: config test, logs, ports.
    when_to_use: nginx returns 502; site down; "nginx won't start"
    metadata:
      requires:
        bins: [nginx]
        os: [linux]
    ---

    # nginx triage
    ...instructions the model reads...

How skills are used
-------------------
1. **Discovery** — every run scans the skill directories and injects a short
   catalogue (name + description) into the system prompt, so the local model
   knows what exists.
2. **Activation** — the model (or the user, with ``ai skills run <name>``)
   loads the full body; the agent then follows those instructions.
3. **Variables** — ``{SKILL_DIR}``, ``{AI_BIN}``, ``{CWD}`` and ``{HOME}`` are
   substituted in the body, so a skill can point at its own scripts.

Environment:
    AI_SKILLS_DIR   colon-separated extra skill directories
    AI_SKILLS_OFF   set to 1 to disable skill injection entirely
"""

from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

BUILTIN_DIR = Path(__file__).resolve().parent / "skills"
USER_DIR = Path(os.path.expanduser("~/.ai-cli/skills"))

MAX_DESCRIPTION = 100
MAX_BODY_CHARS = 12000


def skill_dirs() -> list[Path]:
    """Directories scanned for skills, highest priority first."""
    dirs: list[Path] = []
    extra = os.environ.get("AI_SKILLS_DIR", "")
    for chunk in extra.split(":"):
        if chunk.strip():
            dirs.append(Path(chunk).expanduser())
    dirs.append(USER_DIR)
    dirs.append(BUILTIN_DIR)
    # Editable installs (`pip install -e .`): data files land in site-packages
    # under lib/ai-cli/skills, not next to this module.
    try:
        import sysconfig

        paths = sysconfig.get_paths()
        for candidate in (
            Path(paths.get("data", "")) / "lib" / "ai-cli" / "skills",
            Path(paths.get("purelib", "")) / "ai_cli_skills",
            Path(paths.get("purelib", "")) / "ai-cli" / "skills",
            Path(paths.get("purelib", "")) / "ai" / "skills",
        ):
            if candidate.is_dir():
                dirs.append(candidate)
    except Exception:
        pass
    seen: list[Path] = []
    for d in dirs:
        if d not in seen:
            seen.append(d)
    return seen


def _parse_front_matter(text: str) -> tuple[dict, str]:
    """Split ``---`` front matter from the body. Tiny YAML subset parser.

    Handles ``key: value``, arbitrarily nested maps by indentation, inline flow
    lists (``bins: [nginx, systemctl]``) and block lists (``- item``). Any other
    syntax degrades to a raw string instead of raising: a skill must still load
    even when its front matter uses YAML we do not implement.
    """
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    end = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() in ("---", "..."):
            end = idx
            break
    if end is None:
        return {}, text

    meta: dict = {}
    # Each entry: (indent, container). Indent -1 is the root.
    stack: list[tuple[int, object]] = [(-1, meta)]
    pending: list[tuple[dict, str]] = []  # keys awaiting a map-or-list decision

    def current() -> object:
        return stack[-1][1]

    def close_pending() -> None:
        while pending:
            holder, key = pending.pop()
            value = holder.get(key)
            if isinstance(value, dict) and not value:
                # Nothing nested arrived: `key:` with no children is empty.
                holder[key] = ""

    for raw in lines[1:end]:
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        line = raw.strip()

        if line.startswith("- "):
            holder, key = pending[-1] if pending else (None, None)
            if holder is not None:
                if not isinstance(holder[key], list):
                    holder[key] = []
                holder[key].append(_scalar(line[2:]))
                # List items belong to that key, not to a nested map.
                stack = [(i, c) for (i, c) in stack if not (i >= indent and c is holder[key])]
            continue

        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()

        # Pop until the parent is strictly less indented than this line.
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = current()
        if not isinstance(parent, dict):
            continue

        pending = [(h, k) for (h, k) in pending if h is not parent] if pending else []
        if value:
            parent[key] = _scalar(value)
        else:
            parent[key] = {}
            pending.append((parent, key))
            stack.append((indent, parent[key]))

    close_pending()
    body = "\n".join(lines[end + 1:]).lstrip("\n")
    return meta, body


def _scalar(value: str):
    value = value.strip()
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [part.strip().strip("'\"") for part in inner.split(",") if part.strip()]
    if value in ("true", "True"):
        return True
    if value in ("false", "False"):
        return False
    if value in ("''", '""'):
        return ""
    return value.strip("'\"")


def _binary_available(binary: str) -> bool:
    """True when `binary` runs from PATH, or is the running ai launcher itself.

    Skills that require `ai` must not report "unavailable" just because the
    user invoked it by full path (or the installer put it outside PATH).
    """
    if shutil.which(binary):
        return True
    if binary == "ai":
        # `ai` is always available: this very process is running inside ai-cli.
        # Do not probe sys.argv/PATH: under a bare `python -m pytest`, git hooks
        # or a container without an installed launcher, argv[0] is `pytest` and
        # PATH has no `ai`, which would make every skill look unavailable.
        return True
    return False


@dataclass
class Skill:
    name: str
    description: str
    body: str
    path: Path
    when_to_use: str = ""
    metadata: dict = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    @property
    def short(self) -> str:
        desc = " ".join(self.description.split())
        if len(desc) > MAX_DESCRIPTION:
            desc = desc[: MAX_DESCRIPTION - 1].rstrip() + "…"
        return desc

    def constraints(self) -> list[str]:
        """Human-readable unmet requirements (missing binaries, wrong OS)."""
        meta = self.metadata or {}
        req = meta.get("requires") if isinstance(meta, dict) else None
        if isinstance(req, dict) and isinstance(req.get("metadata"), dict):
            req = req["metadata"].get("requires", req)
        out: list[str] = []
        if not isinstance(req, dict):
            return out
        bins = req.get("bins") or []
        if isinstance(bins, str):
            bins = [bins]
        for binary in bins:
            if not _binary_available(str(binary)):
                out.append(f"missing binary: {binary}")
        oses = req.get("os") or []
        if isinstance(oses, str):
            oses = [oses]
        if oses and "linux" not in [str(o).lower() for o in oses]:
            out.append("not for this OS")
        return out

    def render(self) -> str:
        """Body with {VARS} substituted and paths absolutised."""
        home = os.path.expanduser("~")
        cwd = os.getcwd()
        ai_bin = shutil.which("ai") or "ai"
        values = {
            "SKILL_DIR": str(self.path),
            "SKILL_NAME": self.name,
            "AI_BIN": ai_bin,
            "CWD": cwd,
            "HOME": home,
        }
        body = self.body
        for key, value in values.items():
            body = body.replace("{" + key + "}", value)
        if len(body) > MAX_BODY_CHARS:
            body = body[:MAX_BODY_CHARS] + "\n\n[truncated: skill too long]"
        return body


def load_skill(path: Path) -> Skill | None:
    md = path / "SKILL.md"
    if not md.is_file():
        return None
    try:
        text = md.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    meta, body = _parse_front_matter(text)
    name = str(meta.get("name") or path.name).strip() or path.name
    if not re.fullmatch(r"[A-Za-z0-9._-]+", name):
        name = path.name
    description = str(meta.get("description") or "").strip()
    problems = []
    if not description:
        problems.append("no description in front matter")
    if not body.strip():
        problems.append("empty body")
    metadata = meta.get("metadata") if isinstance(meta.get("metadata"), dict) else {}
    return Skill(
        name=name,
        description=description,
        body=body,
        path=path,
        when_to_use=str(meta.get("when_to_use") or "").strip(),
        metadata=metadata,
        problems=problems,
    )


def discover() -> dict[str, Skill]:
    """All skills found on disk, keyed by name (first match wins)."""
    found: dict[str, Skill] = {}
    for directory in skill_dirs():
        if not directory.is_dir():
            continue
        for entry in sorted(directory.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            skill = load_skill(entry)
            if skill and skill.name not in found:
                found[skill.name] = skill
    return found


def get(name: str) -> Skill | None:
    name = name.strip().lower()
    skills = discover()
    if name in skills:
        return skills[name]
    for key, skill in skills.items():
        if key.lower() == name:
            return skill
    return None


def matching(query: str, limit: int = 3) -> list[Skill]:
    """Rank skills by keyword overlap with a task description."""
    words = {w for w in re.split(r"[^a-z0-9]+", query.lower()) if len(w) > 2}
    if not words:
        return []
    scored: list[tuple[int, Skill]] = []
    for skill in discover().values():
        haystack = f"{skill.name} {skill.description} {skill.when_to_use}".lower()
        score = sum(1 for w in words if w in haystack)
        if score:
            scored.append((score, skill))
    scored.sort(key=lambda pair: (-pair[0], pair[1].name))
    return [skill for _, skill in scored[:limit]]


def catalogue() -> str:
    """One-line-per-skill index, injected into the system prompt."""
    skills = discover()
    if not skills or os.environ.get("AI_SKILLS_OFF") == "1":
        return ""
    lines = ["Available skills (say LOAD_SKILL <name> to load one):"]
    for name in sorted(skills):
        skill = skills[name]
        blocked = skill.constraints()
        suffix = f" [unavailable: {', '.join(blocked)}]" if blocked else ""
        lines.append(f"- {name}: {skill.short}{suffix}")
    return "\n".join(lines)


def build_system(base: str = "", query: str = "") -> str:
    """System prompt with the skill catalogue (and maybe a matched skill)."""
    parts = [base.strip()] if base.strip() else []
    cat = catalogue()
    if cat:
        parts.append(cat)
        hit = matching(query, limit=1)
        if hit:
            skill = hit[0]
            parts.append(
                f'Most relevant skill: "{skill.name}". Load it with LOAD_SKILL '
                f"{skill.name} before acting."
            )
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# Installation of external skills
# ---------------------------------------------------------------------------


def install(source: Path, force: bool = False) -> Path:
    """Copy a skill directory into ~/.ai-cli/skills/<name>."""
    if not (source / "SKILL.md").is_file():
        raise ValueError(f"{source} does not contain SKILL.md")
    skill = load_skill(source)
    name = skill.name if skill else source.name
    dest = USER_DIR / name
    if dest.exists():
        if not force:
            raise FileExistsError(f"skill '{name}' already installed (use --force)")
        shutil.rmtree(dest)
    USER_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source, dest)
    return dest


def uninstall(name: str) -> bool:
    skill = get(name)
    if not skill:
        return False
    if skill.path.parent != USER_DIR:
        raise PermissionError(f"'{skill.name}' is built in; remove it from the repo")
    shutil.rmtree(skill.path)
    return True
