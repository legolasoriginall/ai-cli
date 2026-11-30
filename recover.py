"""Protect + Recover for ai-cli — file safety and restoration.

Honest scope:
  - If a file's data is completely gone, the original cannot be restored
    WITHOUT a backup, redundancy, or snapshot. So this module PREVENTS
    loss first, then RESTORES from snapshots it made.
  - For partially-damaged files, it can SALVAGE readable bytes and verify
    integrity, but cannot recreate truly missing data.

Backups: ~/.ai-cli/backups/<key>/<version>/...
"""

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

BACKUP_DIR = Path(
    os.environ.get(
        "AI_BACKUP_DIR",
        os.path.expanduser("~/.ai-cli/backups"),
    )
)

# Magic-byte signatures for integrity checks (pure Python, no `file` cmd).
MAGIC = [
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


def protect(path: str) -> dict:
    """Snapshot a file before modifying it. Returns version info."""
    src = Path(path).expanduser()
    if not src.exists():
        raise FileNotFoundError(str(src))
    version = int(time.time() * 1000)
    dest_dir = backup_dir_for(src) / str(version)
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
        }
        (dest_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return meta
    # directory: copytree
    shutil.copytree(src, dest, dirs_exist_ok=True)
    meta = {"original": str(src.resolve()), "backup": str(dest), "version": version, "type": "directory"}
    (dest_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return meta


def list_backups(path: str) -> list:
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


def recover(path: str, version: int | None = None) -> dict:
    """Restore a file from a backup. Without a backup, cannot restore original."""
    src = Path(path).expanduser()
    backups = list_backups(str(src))
    if not backups:
        return {"ok": False, "error": "no backup found for this path — cannot restore original data"}
    chosen = backups[0]
    if version is not None:
        for b in backups:
            if b.get("version") == version:
                chosen = b
                break
    backup_path = Path(chosen["backup"])
    if not backup_path.exists():
        return {"ok": False, "error": "backup artifact missing"}
    src.parent.mkdir(parents=True, exist_ok=True)
    if backup_path.is_dir():
        shutil.copytree(backup_path, src, dirs_exist_ok=True)
    else:
        shutil.copy2(backup_path, src)
    return {"ok": True, "restored": str(src), "from": str(backup_path), "version": chosen.get("version")}


def verify(path: str) -> dict:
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
    # Compare against backup if one exists.
    backups = list_backups(str(src))
    if backups:
        current_hash = sha256_of(src)
        backup_hash = backups[0].get("sha256")
        result["matches_backup"] = current_hash == backup_hash
        if not result["matches_backup"]:
            result["warning"] = "differs from latest backup"
    return result


def salvage(src_path: str, dst_path: str) -> dict:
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


def verify_all(root: str) -> dict:
    """Verify every backed-up original + backup. No hiding."""
    results = []
    base = backup_dir_for(Path(root).expanduser())
    ok = True
    for meta_file in base.rglob("meta.json"):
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


def recover_all(root: str) -> dict:
    """Restore every backed-up file under a path."""
    restored = []
    base = backup_dir_for(Path(root).expanduser())
    for meta_file in base.rglob("meta.json"):
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        original = meta.get("original", "")
        backup = meta.get("backup", "")
        if not original or not backup:
            continue
        try:
            src = Path(backup)
            dst = Path(original)
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True)
            elif src.exists():
                shutil.copy2(src, dst)
            restored.append(original)
        except OSError as exc:
            restored.append(f"FAILED {original}: {exc}")
    return {"ok": True, "restored_count": len(restored), "restored": restored}


def protect_smart(root: str) -> dict:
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
    backed_up = [protect(str(f)) for f in (base if base.is_file() else base.rglob("*")) if f.is_file() and str(f) in changed]
    return {"ok": True, "backed_up": len(backed_up), "skipped_unchanged": skipped, "changed": changed}
