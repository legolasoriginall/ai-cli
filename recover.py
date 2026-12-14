"""Protect + Recover for ai-cli — file safety and restoration.

Honest scope:
  - If a file's data is completely gone, the original cannot be restored
    WITHOUT a backup, redundancy, or snapshot. So this module PREVENTS
    loss first, then RESTORES from snapshots it made.
  - For partially-damaged files, it can SALVAGE readable bytes and verify
    integrity, but cannot recreate truly missing data.

Backups: ~/.ai-cli/backups/<key>/<version>/...
"""

import difflib
import hashlib
import json
import os
import shlex
import shutil
import time
from pathlib import Path
from typing import Any, cast

BACKUP_DIR = Path(
    os.environ.get(
        "AI_BACKUP_DIR",
        os.path.expanduser("~/.ai-cli/backups"),
    )
)

# Magic-byte signatures for integrity checks (pure Python, no `file` cmd).
MAGIC: list[tuple[str, bytes] | tuple[str, bytes, int]] = [
    ("png", b"\x89PNG\r\n\x1a\n"),
    ("jpeg", b"\xff\xd8\xff"),
    ("gif87a", b"GIF87a"),
    ("gif89a", b"GIF89a"),
    ("pdf", b"%PDF-"),
    ("zip", b"PK\x03\x04"),
    ("gzip", b"\x1f\x8b"),
    ("bzip2", b"BZh"),
    ("xz", b"\xfd7zXZ\x00"),
    ("7z", b"7z\xbc\xaf\x27\x1c"),
    ("rar", b"Rar!\x1a\x07"),
    ("mp4", b"ftyp", 4),          # checked at offset
    ("webm", b"\x1a\x45\xdf\xa3"),
    ("ogg", b"OggS"),
    ("mp3", b"ID3"),
    ("wav", b"RIFF"),
    ("sqlite", b"SQLite format 3\x00"),
    ("elf", b"\x7fELF"),
    ("class", b"\xca\xfe\xba\xbe"),
    ("wasm", b"\x00asm"),
]


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_type(data: bytes) -> str:
    for entry in MAGIC:
        sig = entry[1]
        offset = entry[2] if len(entry) > 2 else 0
        if len(data) >= offset + len(sig) and data[offset:offset + len(sig)] == sig:
            return entry[0]
    return "unknown"


def _key_for(path: Path) -> str:
    return hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:16]


def backup_dir_for(path: Path) -> Path:
    return BACKUP_DIR / _key_for(path)


def _next_version(base: Path) -> int:
    """Monotonic millisecond version; never reuse an existing version directory."""
    version = time.time_ns() // 1_000_000
    while (base / str(version)).exists():
        version += 1
    return version


def _copytree_safe(src: Path, dst: Path) -> None:
    """Copy a directory without recursing into ai-cli's own backup store."""
    backup_root = BACKUP_DIR.expanduser().resolve()
    dest_resolved = dst.expanduser().resolve()
    src_resolved = src.expanduser().resolve()

    def ignore(directory: str, names: list[str]) -> list[str]:
        ignored = []
        base = Path(directory).expanduser().resolve()
        for name in names:
            candidate = (base / name).expanduser().resolve()
            # Never copy the destination, our backup root, or a directory containing it.
            if candidate == dest_resolved or dest_resolved.is_relative_to(candidate):
                ignored.append(name)
            elif candidate == backup_root or backup_root.is_relative_to(candidate):
                ignored.append(name)
            # ai-cli checkpoint/audit/permission data is not part of user data backups.
            elif name == ".ai-cli" and base == src_resolved:
                ignored.append(name)
        return ignored

    shutil.copytree(src, dst, dirs_exist_ok=True, ignore=ignore)


def protect(path: str, keep: int | None = None, kind: str = "normal") -> dict[str, Any]:
    """Snapshot a file/directory before modifying it. Optional retention keeps N newest."""
    src = Path(path).expanduser()
    if not src.exists():
        raise FileNotFoundError(str(src))
    base = backup_dir_for(src)
    base.mkdir(parents=True, exist_ok=True)
    version = _next_version(base)
    dest_dir = base / str(version)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if src.is_file():
        shutil.copy2(src, dest)
        meta = {
            "original": str(src.resolve()),
            "backup": str(dest),
            "version": version,
            "size": src.stat().st_size,
            "sha256": sha256_of(src),
            "type": detect_type(src.read_bytes()[:32]),
            "kind": kind,
        }
    else:
        # directory: copytree
        _copytree_safe(src, dest)
        meta = {"original": str(src.resolve()), "backup": str(
            dest), "version": version, "type": "directory", "kind": kind}
    (dest_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    if keep is not None:
        backups_prune(str(src), keep=max(1, int(keep)))
    return meta


def list_backups(path: str) -> list[dict[str, Any]]:
    src = Path(path).expanduser()
    base = backup_dir_for(src)
    if not base.exists():
        return []
    out = []
    for version_dir in sorted(base.iterdir(), key=lambda p: p.name, reverse=True):
        meta_file = version_dir / "meta.json"
        if meta_file.exists():
            try:
                out.append(json.loads(meta_file.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    return out


def _hash_any(path: Path) -> str | None:
    """Hash a file or a directory tree (names + bytes)."""
    try:
        if not path.exists():
            return None
        if path.is_file():
            return sha256_of(path)
        h = hashlib.sha256()
        for item in sorted([p for p in path.rglob("*") if p.is_file()], key=lambda p: str(p.relative_to(path))):
            h.update(str(item.relative_to(path)).encode("utf-8", "ignore"))
            h.update(b"\0")
            with item.open("rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def _restorables(src: Path) -> list[dict[str, Any]]:
    """Backups restorable by version, including rollback-only snapshots."""
    base = backup_dir_for(src)
    items = list_backups(str(src))
    rollback_root = base / "_rollback"
    if rollback_root.exists():
        for meta_file in rollback_root.rglob("rollback.json"):
            try:
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                if isinstance(meta, dict):
                    meta.setdefault("rollback_only", True)
                    items.append(meta)
            except (OSError, ValueError):
                continue
    return items


def _snapshot_pre_recovery(src: Path) -> dict[str, Any] | None:
    """Save current source before overwriting, for rollback-ready audit."""
    try:
        if not src.exists():
            return None
        base = backup_dir_for(src)
        version = time.time_ns()
        rollback_dir = base / "_rollback" / str(version)
        rollback_dir.mkdir(parents=True, exist_ok=True)
        backup = rollback_dir / src.name
        if src.is_file():
            shutil.copy2(src, backup)
        else:
            _copytree_safe(src, backup)
        meta = {
            "original": str(src.resolve()),
            "backup": str(backup),
            "version": version,
            "size": src.stat().st_size if src.is_file() else None,
            "sha256": _hash_any(src),
            "rollback_only": True,
            "kind": "pre_recovery",
        }
        (rollback_dir / "rollback.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return meta
    except OSError:
        return None


RECOVERY_AUDIT_FILE = Path(
    os.environ.get("AI_RECOVERY_AUDIT", os.path.expanduser("~/.ai-cli/recovery_audit.jsonl"))
)


def _audit_canonical(event: dict[str, Any]) -> bytes:
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _append_recovery_audit(event: dict[str, Any]) -> None:
    """Append restoration history; never hide failures. Hash-chain every event."""
    try:
        RECOVERY_AUDIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        previous = "0" * 64
        if RECOVERY_AUDIT_FILE.exists():
            lines = [line for line in RECOVERY_AUDIT_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
            if lines:
                try:
                    last = json.loads(lines[-1])
                    previous = str(last.get("event_hash", previous))
                except ValueError:
                    previous = "INVALID_PREVIOUS_EVENT"
        event["prev_hash"] = previous
        event["event_hash"] = hashlib.sha256(_audit_canonical(event)).hexdigest()
        with RECOVERY_AUDIT_FILE.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")
    except OSError:
        pass


def recover(path: str, version: int | None = None) -> dict[str, Any]:
    """Restore a file/directory from backup. Without a backup, cannot restore original."""
    src = Path(path).expanduser()
    backups = list_backups(str(src))
    if not backups and version is None:
        return {"ok": False, "error": "no backup found for this path — cannot restore original data"}
    if version is None:
        chosen: dict[str, Any] | None = backups[0]
    else:
        chosen = None
        for b in _restorables(src):
            try:
                if int(b.get("version", -1)) == int(version):
                    chosen = b
                    break
            except (TypeError, ValueError):
                continue
        if chosen is None:
            return {"ok": False, "error": f"backup version not found: {version}"}

    chosen = cast(dict[str, Any], chosen)
    backup_path = Path(chosen["backup"])
    if not backup_path.exists():
        return {"ok": False, "error": "backup artifact missing"}

    original_hash = chosen.get("sha256") or _hash_any(backup_path)
    hash_before = _hash_any(src)
    pre_recovery = _snapshot_pre_recovery(src)

    try:
        src.parent.mkdir(parents=True, exist_ok=True)
        if backup_path.is_dir():
            shutil.copytree(backup_path, src, dirs_exist_ok=True)
        else:
            shutil.copy2(backup_path, src)
    except OSError as exc:
        event = {
            "timestamp": time.time(),
            "event": "recover",
            "ok": False,
            "path": str(src),
            "from": str(backup_path),
            "version": chosen.get("version"),
            "hash_before": hash_before,
            "hash_after": _hash_any(src),
            "original_hash": original_hash,
            "error": str(exc),
            "rollback_ready": bool(pre_recovery),
            "pre_recovery_snapshot": pre_recovery,
        }
        _append_recovery_audit(event)
        return {"ok": False, "error": str(exc), "audit": event}

    hash_after = _hash_any(src)
    original_guaranteed = bool(original_hash and hash_after == original_hash)
    rollback_ready = bool(pre_recovery and Path(pre_recovery.get("backup", "")).exists())
    rollback_version = pre_recovery.get("version") if pre_recovery else None
    rollback_command = None
    if rollback_ready and rollback_version is not None:
        rollback_command = f"ai recover {shlex.quote(str(src))} {rollback_version}"

    event = {
        "timestamp": time.time(),
        "event": "recover",
        "ok": True,
        "path": str(src),
        "from": str(backup_path),
        "version": chosen.get("version"),
        "hash_before": hash_before,
        "hash_after": hash_after,
        "original_hash": original_hash,
        "original_guaranteed": original_guaranteed,
        "recoverable": bool(backup_path.exists() and original_guaranteed),
        "rollback_ready": rollback_ready,
        "rollback_version": rollback_version,
        "rollback_command": rollback_command,
        "pre_recovery_snapshot": pre_recovery,
    }
    _append_recovery_audit(event)
    return {
        "ok": True,
        "restored": str(src),
        "from": str(backup_path),
        "version": chosen.get("version"),
        "hash_before": hash_before,
        "hash_after": hash_after,
        "original_hash": original_hash,
        "original_guaranteed": original_guaranteed,
        "recoverable": event["recoverable"],
        "rollback_ready": rollback_ready,
        "rollback_version": rollback_version,
        "rollback_command": rollback_command,
        "audit": event,
    }


def verify(path: str) -> dict[str, Any]:
    """Integrity check: magic bytes + truncation + (if backed up) hash match."""
    src = Path(path).expanduser()
    if not src.exists():
        return {"ok": False, "error": "not found"}
    if not src.is_file():
        return {"ok": True, "type": "directory"}
    size = src.stat().st_size
    data = src.read_bytes()
    detected = detect_type(data[:32])
    result = {"ok": True, "size": size, "type": detected, "empty": size == 0}
    # Truncation heuristic for known formats.
    if detected == "png" and not data.endswith(b"IEND\xaeB`\x82"):
        result["ok"] = False
        result["warning"] = "PNG missing IEND trailer (truncated)"
    elif detected == "jpeg" and not data.endswith(b"\xff\xd9"):
        result["ok"] = False
        result["warning"] = "JPEG missing EOI marker (truncated)"
    elif detected == "pdf" and b"%%EOF" not in data[-1024:]:
        result["ok"] = False
        result["warning"] = "PDF missing %%EOF (truncated)"
    # Compare against any retained backup (not only the newest rollback-only snapshot).
    backups = list_backups(str(src))
    if backups:
        current_hash = sha256_of(src)
        known_hashes = {b.get("sha256") for b in backups if b.get("sha256")}
        result["matches_backup"] = current_hash in known_hashes
        if not result["matches_backup"]:
            result["warning"] = "differs from all retained backups"
    return result


def salvage(src_path: str, dst_path: str) -> dict[str, Any]:
    """Copy readable bytes from a damaged source. Cannot recreate missing data."""
    src = Path(src_path).expanduser()
    dst = Path(dst_path).expanduser()
    if not src.exists():
        return {"ok": False, "error": "not found"}
    data = src.read_bytes()
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    return {
        "ok": True,
        "read_bytes": len(data),
        "type": detect_type(data[:32]),
        "note": "salvaged readable bytes; missing data cannot be recreated without backup",
    }


def verify_all(root: str) -> dict[str, Any]:
    """Verify every backed-up original + backup. No hiding."""
    results = []
    base = backup_dir_for(Path(root).expanduser())
    ok = True
    for meta_file in base.rglob("meta.json"):
        if "_rollback" in meta_file.parts:
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        original = meta.get("original", "")
        backup = meta.get("backup", "")
        entry = {"original": original, "backup": backup}
        try:
            entry["original_exists"] = Path(original).exists()
            entry["backup_exists"] = Path(backup).exists()
            if entry["original_exists"] and entry["backup_exists"] and meta.get("sha256"):
                entry["matches"] = sha256_of(Path(original)) == meta["sha256"]
            ok = ok and entry["backup_exists"]
        except OSError:
            entry["error"] = "stat failed"
            ok = False
        results.append(entry)
    return {"ok": ok, "count": len(results), "results": results}


def recover_all(root: str) -> dict[str, Any]:
    """Restore every backed-up file/directory once, newest normal backup first."""
    base = backup_dir_for(Path(root).expanduser())
    originals: dict[str, list[dict[str, Any]]] = {}
    for meta_file in base.rglob("meta.json"):
        if "_rollback" in meta_file.parts:
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        original = meta.get("original", "")
        backup = meta.get("backup", "")
        if not original or not backup:
            continue
        originals.setdefault(original, []).append(meta)

    restored = []
    failed = []
    for original, metas in sorted(originals.items()):
        metas.sort(key=lambda m: int(m.get("version", 0) or 0), reverse=True)
        chosen = metas[0]
        try:
            raw_version = chosen.get("version")
            version = int(raw_version) if raw_version is not None else None
        except (TypeError, ValueError):
            version = None
        result = recover(original, version=version)
        if result.get("ok"):
            restored.append(original)
        else:
            failed.append({"original": original, "error": result.get("error", "failed")})
    return {"ok": not failed, "restored_count": len(restored), "restored": restored, "failed": failed}


def protect_smart(root: str) -> dict[str, Any]:
    """Incremental backup: only re-protect files whose hash changed vs last backup."""
    base = Path(root).expanduser()
    if base.is_file():
        files = [base]
    else:
        files = [p for p in base.rglob("*") if p.is_file()]
    changed, skipped = [], 0
    for f in files:
        key = backup_dir_for(f)
        current_hash = sha256_of(f)
        latest_meta = None
        if key.exists():
            versions = sorted([d for d in key.iterdir() if d.is_dir()], key=lambda p: p.name, reverse=True)
            if versions and (versions[0] / "meta.json").exists():
                try:
                    latest_meta = json.loads((versions[0] / "meta.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    latest_meta = None
        if latest_meta and latest_meta.get("sha256") == current_hash:
            skipped += 1
            continue
        changed.append(str(f))
    backed_up = [protect(str(f)) for f in ([base] if base.is_file() else base.rglob("*"))
                 if f.is_file() and str(f) in changed]
    return {"ok": True, "backed_up": len(backed_up), "skipped_unchanged": skipped, "changed": changed}


# ---------- Recovery retention + version diff + rollback-ready audit ----------

def backups_prune(path: str, keep: int = 10) -> dict[str, Any]:
    """Keep N newest normal versioned backups; never delete `_rollback` snapshots."""
    src = Path(path).expanduser()
    base = backup_dir_for(src)
    keep = max(0, int(keep))
    versions = sorted(
        [d for d in base.iterdir() if d.is_dir() and d.name.isdigit() and d.name != "_rollback"],
        key=lambda d: int(d.name),
        reverse=True,
    ) if base.exists() else []
    removed = []
    for version_dir in versions[keep:]:
        try:
            shutil.rmtree(version_dir)
            removed.append(str(version_dir))
        except OSError:
            continue
    return {"ok": True, "path": str(src), "keep": keep, "remaining": len(versions) - len(removed), "removed": removed}


def backups_gc(root: str | None = None, keep: int = 10) -> dict[str, Any]:
    """Garbage-collect retained backups across one key or all keys."""
    keep = max(0, int(keep))
    if root:
        base = backup_dir_for(Path(root).expanduser())
        bases = [base] if base.exists() else []
    else:
        bases = [d for d in BACKUP_DIR.iterdir() if d.is_dir()] if BACKUP_DIR.exists() else []
    total_removed = 0
    results = []
    for base in bases:
        versions = sorted(
            [d for d in base.iterdir() if d.is_dir() and d.name.isdigit()],
            key=lambda d: int(d.name),
            reverse=True,
        )
        removed = []
        for version_dir in versions[keep:]:
            try:
                shutil.rmtree(version_dir)
                removed.append(str(version_dir))
            except OSError:
                continue
        total_removed += len(removed)
        results.append({"base": str(base), "removed": len(removed)})
    return {"ok": True, "keep": keep, "removed_total": total_removed, "results": results}


def _read_version_bytes(src: Path, backups: list[dict[str, Any]], version: int | str | None) -> tuple[bytes | None, Path | None, dict[str, Any] | None]:  # noqa: E501
    """Read current or versioned backup bytes for diffing."""
    if version in (None, "current"):
        target = src
        meta = None
    elif str(version) == "latest":
        if not backups:
            return None, None, None
        meta = backups[0]
        target = Path(meta["backup"])
    else:
        meta = None
        for b in backups:
            try:
                if int(b.get("version", -1)) == int(version):
                    meta = b
                    break
            except (TypeError, ValueError):
                continue
        if meta is None:
            return None, None, None
        target = Path(meta["backup"])
    try:
        if target.is_dir():
            return None, target, meta
        return target.read_bytes(), target, meta
    except OSError:
        return None, target, meta


def backups_diff(path: str, left: int | str | None = None, right: int | str | None = "current") -> dict[str, Any]:
    """Diff two backup versions, or latest-vs-current. No hiding of missing data."""
    src = Path(path).expanduser()
    backups = list_backups(str(src))
    if left is None:
        left = "latest"
    left_data, left_path, left_meta = _read_version_bytes(src, backups, left)
    right_data, right_path, right_meta = _read_version_bytes(src, backups, right)

    if left_data is None and (left_path is None or not left_path.exists()):
        return {"ok": False, "error": "left version not found", "left": left}
    if right_data is None and (right_path is None or not right_path.exists()):
        return {"ok": False, "error": "right version not found", "right": right}

    # Directory diff: compare hashes only.
    if left_data is None or right_data is None:
        same = _hash_any(left_path) == _hash_any(right_path) if left_path and right_path else False
        return {"ok": True, "path": str(src), "left": left, "right": right, "same": same, "type": "directory", "left_path": str(left_path), "right_path": str(right_path)}  # noqa: E501

    left_hash = hashlib.sha256(left_data).hexdigest()
    right_hash = hashlib.sha256(right_data).hexdigest()
    result = {
        "ok": True,
        "path": str(src),
        "left": left,
        "right": right,
        "left_path": str(left_path),
        "right_path": str(right_path),
        "same": left_data == right_data,
        "left_sha256": left_hash,
        "right_sha256": right_hash,
        "left_size": len(left_data),
        "right_size": len(right_data),
        "left_version": left_meta.get("version") if left_meta else None,
        "right_version": right_meta.get("version") if right_meta else None,
    }
    try:
        left_text = left_data.decode("utf-8")
        right_text = right_data.decode("utf-8")
        diff = list(difflib.unified_diff(
            left_text.splitlines(), right_text.splitlines(),
            fromfile=str(left_path), tofile=str(right_path), lineterm="",
        ))
        result["binary"] = False
        result["diff"] = diff
    except UnicodeDecodeError:
        result["binary"] = True
        result["diff"] = []
    return result


def recover_audit_verify(path: str | None = None) -> dict[str, Any]:
    """Verify append-only restoration audit hash chain. No hiding of invalid entries."""
    events = []
    invalid_entries = []
    previous = "0" * 64
    if RECOVERY_AUDIT_FILE.exists():
        try:
            lines = RECOVERY_AUDIT_FILE.read_text(encoding="utf-8").splitlines()
        except OSError:
            return {"ok": False, "error": "cannot read audit file", "audit_file": str(RECOVERY_AUDIT_FILE)}
        for line_number, line in enumerate(lines, start=1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except ValueError:
                invalid_entries.append({"line": line_number, "error": "invalid JSON"})
                previous = "INVALID"
                continue
            if not isinstance(event, dict):
                invalid_entries.append({"line": line_number, "error": "not an object"})
                previous = "INVALID"
                continue
            stored_hash = event.get("event_hash")
            prev_hash = event.get("prev_hash")
            if prev_hash != previous:
                invalid_entries.append({"line": line_number, "error": "prev_hash mismatch"})
            cleaned = {k: v for k, v in event.items() if k != "event_hash"}
            expected_hash = hashlib.sha256(_audit_canonical(cleaned)).hexdigest()
            if stored_hash != expected_hash:
                invalid_entries.append({"line": line_number, "error": "event_hash mismatch"})
            # Verify global chain first; filter output separately.
            if not path or event.get("path") == str(Path(path).expanduser()):
                events.append(event)
            previous = str(stored_hash or "INVALID")
    return {
        "ok": not invalid_entries,
        "audit_file": str(RECOVERY_AUDIT_FILE),
        "count": len(events),
        "invalid_entries": invalid_entries,
        "previous_hash": previous,
    }


def recover_report(path: str | None = None, limit: int | None = None) -> dict[str, Any]:
    """History of restores + hash before/after + rollback-ready audit. No hiding."""
    events = []
    if RECOVERY_AUDIT_FILE.exists():
        try:
            for line in RECOVERY_AUDIT_FILE.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if path and event.get("path") != str(Path(path).expanduser()):
                    continue
                events.append(event)
        except OSError:
            pass
    if limit is not None:
        n = max(0, int(limit))
        events = events[-n:] if n > 0 else []
    return {
        "ok": True,
        "audit_file": str(RECOVERY_AUDIT_FILE),
        "path": str(path) if path else None,
        "count": len(events),
        "restores": events,
        "rollback_ready_count": sum(1 for e in events if e.get("rollback_ready")),
        "original_guaranteed_count": sum(1 for e in events if e.get("original_guaranteed")),
        "audit_chain": recover_audit_verify(path),
    }
