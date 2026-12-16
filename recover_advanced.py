"""Advanced recovery: watch, hardlink versioning, encrypted backups,
AI reconstruction, checkpoint/resume, self-test.

Extends recover.py. Pure stdlib + optional Pillow/openssl.
"""

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from recover import (
    backups_prune,
    backup_dir_for,
    protect,
    recover,
    sha256_of,
    verify,
)

ENCRYPTION_SALT = b"ai-cli-recover"


# ---------- 1. Best-effort reconstruction + optional AI inpainting ----------

def reconstruct(
    src_path: str,
    dst_path: str | None = None,
    ai_inpaint: bool = False,
    inpainter: Callable[..., Any] | None = None,
    inpaint_model: str | None = None,
) -> dict[str, Any]:
    """Best-effort reconstruction of a damaged file.

    Order:
      1. Restore from backup (original!) if available.
      2. Salvage readable bytes.
      3. Optionally AI-inpaint a damaged image (requires Pillow + inpainting model).
    Honest: truly missing data cannot be recovered without redundancy.
    `inpainter` is an optional callable(image, mask)->image for testing/custom models.
    """
    src = Path(src_path).expanduser()
    dst = Path(dst_path).expanduser() if dst_path else src

    # 1. backup recovery first — exact original if retained backup matches.
    backups = list_backups(str(src))
    if backups:
        r = recover(str(src))
        if r.get("ok"):
            if src != dst:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            return {"ok": True, "method": "backup", **r, "restored": str(dst)}

    # salvage readable bytes
    try:
        data = src.read_bytes()
    except OSError as exc:
        return {"ok": False, "error": f"cannot read: {exc}"}

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(data)
    out = {
        "ok": True,
        "method": "salvage",
        "read_bytes": len(data),
        "note": "missing data cannot be recreated without backup",
        "original_guaranteed": False,
    }

    # 2. Optional AI inpainting ONLY for damaged images. Always honest.
    if ai_inpaint and _is_damaged_image(dst):
        inpainted = _ai_inpaint(dst, inpainter=inpainter, model=inpaint_model)
        if inpainted:
            out["method"] = "ai-inpaint"
            out["inpainting_mode"] = "injected" if inpainter is not None else "huggingface"
        out["note"] = "AI reconstruction is plausible, NOT guaranteed original"
        out["original_guaranteed"] = False
        out["warning"] = "AI inpainting cannot prove restoration of original pixels/data; original guarantee is only retained-backup recovery"  # noqa: E501
    return out


def _is_damaged_image(path: Path) -> bool:
    """True only for image-like files that are damaged/unreadable/truncated."""
    try:
        from PIL import Image, ImageFile

        # A damaged image is exactly where optional inpainting may help.
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        with Image.open(path) as img:
            img.verify()
        with Image.open(path) as img:
            img.load()
        # PIL can load some truncated images; retained verify() truncation still says damaged.
        return verify(str(path)).get("ok") is False
    except Exception:  # noqa: BLE001
        return True


def _ai_inpaint(image_path: Path, inpainter: Callable[..., Any] | None = None, model: str | None = None) -> bool:
    """Best-effort optional AI inpainting; gracefully no-ops if unavailable.

    Requires Pillow + a Hugging Face inpainting model, unless `inpainter` is injected.
    `AI_INPAINT_MODEL` or `model` selects model. Not guaranteed to restore original pixels.
    """
    try:
        from PIL import Image, ImageFile

        ImageFile.LOAD_TRUNCATED_IMAGES = True
        with Image.open(image_path) as opened:
            img = opened.convert("RGB")
            img.load()

        # No reliable knowledge of which pixels are missing. Full-image mask is honest best-effort.
        mask = Image.new("L", img.size, 255)
        if inpainter is not None:
            # Callable(image, mask) -> PIL image / dict(image=...); for testing or custom local models.
            out = inpainter(img, mask)
            if isinstance(out, dict):
                result_image = out.get("image") or out
            elif isinstance(out, (list, tuple)) and out:
                first = out[0]
                result_image = first.get("image") if isinstance(first, dict) and first.get("image") else first
            else:
                result_image = out
        else:
            from transformers import pipeline

            inpaint = pipeline(
                "image-inpainting",
                model=model or os.environ.get("AI_INPAINT_MODEL", "runwayml/stable-diffusion-inpainting"),
            )  # type: ignore[call-overload]
            generated = inpaint(prompt="reconstruct damaged image", image=img, mask_image=mask)
            first = generated[0] if isinstance(generated, (list, tuple)) and generated else generated
            result_image = first.get("image") if isinstance(first, dict) and first.get("image") else first

        if hasattr(result_image, "save"):
            result_image.save(image_path)
            return True
    except Exception:  # noqa: BLE001
        return False
    return False


# ---------- 2. Continuous real-time protection (pure-Python polling) ----------

def _prune_encrypted(directory: Path, keep: int) -> None:
    """Retention for encrypted scheduled backups."""
    if keep < 1 or not directory.exists():
        return
    files = sorted(directory.glob("*.enc"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[keep:]:
        try:
            old.unlink()
        except OSError:
            pass


def watch(
    path: str,
    interval: float = 1.0,
    once: bool = False,
    callback: Callable[[list[str]], Any] | None = None,
    keep: int = 10,
    encrypt_password: str | None = None,
    encrypted_dir: str | os.PathLike[str] | None = None,
    password_env: str = "AI_WATCH_PASSWORD",
) -> None:
    """Watch a directory; auto versioned hardlinked backup any changed/new file.

    Scheduled protection combines hardlinks + retention + optional encryption.
    Password comes from arg or env `AI_WATCH_PASSWORD`, never stored.
    """
    root = Path(path).expanduser()
    known: dict[str, tuple[int, int]] = {}
    keep = max(1, int(keep))

    def snapshot_once() -> list[str]:
        nonlocal known
        if root.is_file():
            files = [root]
        else:
            files = [p for p in root.rglob("*") if p.is_file()]
        current: dict[str, tuple[int, int]] = {}
        for f in files:
            try:
                stat = f.stat()
                current[str(f)] = (stat.st_mtime_ns, stat.st_size)
            except OSError:
                continue
        changed = [name for name, meta in current.items() if known.get(name) != meta]
        if known:
            for name in changed:
                try:
                    meta = protect_hardlinked(name, keep=keep)
                    password = encrypt_password or os.environ.get(password_env)
                    if password:
                        key = backup_dir_for(Path(name))
                        enc_dir = Path(encrypted_dir).expanduser() if encrypted_dir else key / "_encrypted"
                        enc_dir.mkdir(parents=True, exist_ok=True)
                        encrypted_name = f"{meta['version']}-{Path(name).name}.enc"
                        result = encrypt_backup(meta["backup"], password, str(enc_dir / encrypted_name))
                        if result.get("ok"):
                            _prune_encrypted(enc_dir, keep)
                except Exception:  # noqa: BLE001
                    pass
        known = current
        return changed

    snapshot_once()
    if once:
        return
    while True:
        time.sleep(max(0.05, float(interval)))
        changed = snapshot_once()
        if callback and callback(changed) is True:
            break


# ---------- 3. Space-efficient versioning (hard-linked, rsnapshot-style) ----------

def protect_hardlinked(path: str, keep: int | None = None) -> dict[str, Any]:
    """Versioned backup that hard-links unchanged files to save disk space."""
    src = Path(path).expanduser()
    if not src.is_file():
        return protect(str(src), keep=keep)

    key = backup_dir_for(src)
    key.mkdir(parents=True, exist_ok=True)
    version = time.time_ns()
    while (key / str(version)).exists():
        version += 1
    dest_dir = key / str(version)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name

    data_hash = sha256_of(src)
    # Find an existing identical backup and hard-link to it instead of copying.
    existing = None
    for vdir in key.iterdir():
        if vdir == dest_dir or not vdir.is_dir():
            continue
        meta_f = vdir / "meta.json"
        candidate = vdir / src.name
        if meta_f.exists() and candidate.exists():
            try:
                meta = json.loads(meta_f.read_text(encoding="utf-8"))
                if meta.get("sha256") == data_hash:
                    existing = candidate
                    break
            except (OSError, ValueError):
                continue

    if existing is not None:
        os.link(existing, dest)
        method = "hardlink"
    else:
        shutil.copy2(src, dest)
        method = "copy"

    meta = {
        "original": str(src.resolve()),
        "backup": str(dest),
        "version": version,
        "size": src.stat().st_size,
        "sha256": data_hash,
        "method": method,
    }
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


# ---------- 4. Checkpoint / resume ----------

CHECKPOINT_FILE = Path(
    os.environ.get("AI_CHECKPOINT_FILE", os.path.expanduser("~/.ai-cli/checkpoint.json"))
)


def checkpoint(state: dict[str, Any], name: str = "autopilot", checkpoint_file: str | os.PathLike[str] | None = None) -> dict[str, Any]:  # noqa: E501
    """Write a checkpoint atomically. Returns the serialized checkpoint."""
    path = Path(checkpoint_file).expanduser() if checkpoint_file else CHECKPOINT_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"name": name, "timestamp": int(time.time()), "state": state}
    tmp = path.with_name(path.name + f".tmp.{os.getpid()}.{time.time_ns()}")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass
    return data


def load_checkpoint(name: str = "autopilot", checkpoint_file: str | os.PathLike[str] | None = None) -> dict[str, Any] | None:  # noqa: E501
    path = Path(checkpoint_file).expanduser() if checkpoint_file else CHECKPOINT_FILE
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("name") != name:
            return None
        state = data.get("state")
        return state if isinstance(state, dict) else None
    except (OSError, ValueError):
        return None


def clear_checkpoint(checkpoint_file: str | os.PathLike[str] | None = None) -> None:
    path = Path(checkpoint_file).expanduser() if checkpoint_file else CHECKPOINT_FILE
    try:
        path.unlink()
    except OSError:
        pass


def archive_checkpoint(status: str = "done", checkpoint_file: str | os.PathLike[str] | None = None) -> str | None:
    """Archive active checkpoint instead of silently deleting history."""
    path = Path(checkpoint_file).expanduser() if checkpoint_file else CHECKPOINT_FILE
    if not path.exists():
        return None
    stamp = time.time_ns()
    safe_status = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in status) or "archived"
    target = path.with_name(f"{path.stem}.{safe_status}.{stamp}{path.suffix or '.json'}")
    try:
        os.replace(path, target)
        return str(target)
    except OSError:
        return None


# ---------- 5. Encrypted backups (openssl, honest key handling) ----------

def _run_openssl(args: list[str], password: str, timeout: int = 60) -> subprocess.CompletedProcess[bytes]:
    """Run openssl with the passphrase on an inherited pipe fd.

    The password never appears in argv (visible via `ps`) or in the child
    environment. openssl reads the first line from the passed fd.
    """
    read_fd, write_fd = os.pipe()
    try:
        try:
            os.write(write_fd, (password + "\n").encode("utf-8"))
        finally:
            os.close(write_fd)
        return subprocess.run(
            ["openssl", *args, "-pass", f"fd:{read_fd}"],
            capture_output=True,
            timeout=timeout,
            check=False,
            pass_fds=(read_fd,),
        )
    finally:
        os.close(read_fd)


def encrypt_backup(src_path: str, password: str, dst_path: str | None = None) -> dict[str, Any]:
    """Encrypt a file backup with openssl AES-256-CBC. Password from arg/env, never stored."""
    src = Path(src_path).expanduser()
    dst = Path(dst_path).expanduser() if dst_path else src.with_suffix(src.suffix + ".enc")
    if not src.exists():
        return {"ok": False, "error": "not found"}
    try:
        result = _run_openssl(
            ["enc", "-aes-256-cbc", "-pbkdf2", "-salt", "-in", str(src), "-out", str(dst)],
            password,
        )
        if result.returncode != 0:
            return {"ok": False, "error": result.stderr.decode("utf-8", "ignore")[:200]}
        return {"ok": True, "encrypted": str(dst)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


def decrypt_backup(src_path: str, password: str, dst_path: str) -> dict[str, Any]:
    src = Path(src_path).expanduser()
    dst = Path(dst_path).expanduser()
    if not src.exists():
        return {"ok": False, "error": "not found"}
    try:
        result = _run_openssl(
            ["enc", "-d", "-aes-256-cbc", "-pbkdf2", "-in", str(src), "-out", str(dst)],
            password,
        )
        if result.returncode != 0:
            return {"ok": False, "error": result.stderr.decode("utf-8", "ignore")[:200]}
        return {"ok": True, "decrypted": str(dst)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": str(exc)}


# ---------- 6. End-to-end recovery self-test ----------

def recover_self_test(tmp_dir: str) -> dict[str, Any]:
    """protect -> corrupt -> recover -> verify end-to-end."""
    import tempfile
    base = Path(tmp_dir or tempfile.mkdtemp())
    base.mkdir(parents=True, exist_ok=True)
    target = base / "selftest.txt"
    original = b"ai-cli recover self test payload " + os.urandom(16).hex().encode()
    target.write_bytes(original)

    protect(str(target))
    # corrupt
    target.write_bytes(original[: len(original) // 2] + b"CORRUPTED")
    # recover
    r = recover(str(target))
    restored = target.read_bytes() == original
    v = verify(str(target))
    return {
        "ok": r.get("ok") and restored,
        "recovered": r.get("ok"),
        "matches_original": restored,
        "verify_ok": v.get("ok"),
        "matches_backup": v.get("matches_backup"),
    }
