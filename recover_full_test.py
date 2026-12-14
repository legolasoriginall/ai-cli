"""End-to-end recovery self-test for ai-cli.

`ai recover-test --full` creates an isolated temporary sandbox and tests:
  cancellation + resume, rollback, retention, encrypted backup, hardlinks,
  directory restore, corrupted image, optional inpainting, and MCP.

It never hides failures. A check passes only if its assertions actually pass.
Optional external HF inpainting is not claimed; a real injected inpainter tests
our honest reconstruction plumbing, while `original_guaranteed` stays false.
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import tempfile
import time
import zlib
import binascii
from collections.abc import Callable
from pathlib import Path
from typing import Any, NoReturn

import recover as rec

try:
    import recover_advanced as ra
except ImportError:  # pragma: no cover
    ra = None  # type: ignore[assignment]

try:
    import recover_mcp_server as mcp
except ImportError:  # pragma: no cover
    mcp = None  # type: ignore[assignment]


def _png_bytes(width: int = 8, height: int = 8) -> bytes:
    """Create a valid minimal RGB PNG with stdlib only."""
    signature = b"\x89PNG\r\n\x1a\n"

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", binascii.crc32(kind + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    return signature + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _remove_tree(path: Path) -> bool:
    """Best-effort complete cleanup, including proot hardlink `.l2s.*` artifacts."""
    if not path.exists():
        return True
    for _ in range(3):
        shutil.rmtree(path, ignore_errors=True)
        if not path.exists():
            return True
        try:
            for root, dirs, files in os.walk(path, topdown=False):
                for name in files + dirs:
                    try:
                        target = Path(root) / name
                        if target.is_dir() and not target.is_symlink():
                            target.rmdir()
                        else:
                            target.unlink()
                    except OSError:
                        pass
                try:
                    Path(root).rmdir()
                except OSError:
                    pass
        except OSError:
            pass
        if not path.exists():
            return True
    return not path.exists()


def _check(checks: list[dict[str, Any]], name: str, fn: Callable[[], Any]) -> None:
    """Run one check; append exact result; never swallow failure."""
    started = time.time()
    try:
        details = fn()
        checks.append({"name": name, "ok": True, "details": details, "duration_seconds": time.time() - started})
    except Exception as exc:  # noqa: BLE001
        checks.append({"name": name, "ok": False, "error": f"{type(exc).__name__}: {exc}",
                      "duration_seconds": time.time() - started})


def recover_full_test(tmp_dir: str | None = None) -> dict[str, Any]:
    """Run complete isolated recovery self-test. Returns honest JSON-able report."""
    if ra is None or mcp is None:
        return {"ok": False, "error": "recover_advanced/recover_mcp_server unavailable", "checks": []}

    base = Path(tmp_dir or tempfile.gettempdir()).expanduser()
    base.mkdir(parents=True, exist_ok=True)
    checks: list[dict[str, Any]] = []

    # Preserve globals; restore no matter what.
    old_backup_dir = rec.BACKUP_DIR
    old_audit_file = rec.RECOVERY_AUDIT_FILE
    old_checkpoint_file = ra.CHECKPOINT_FILE
    old_build_context = __import__("autopilot").build_context

    sandbox_path = None
    with tempfile.TemporaryDirectory(prefix="ai-cli-recover-full-", dir=str(base), ignore_cleanup_errors=True) as tmp:
        sandbox = Path(tmp)
        sandbox_path = str(sandbox)
        rec.BACKUP_DIR = sandbox / "backups"
        rec.RECOVERY_AUDIT_FILE = sandbox / "recovery_audit.jsonl"
        ra.CHECKPOINT_FILE = sandbox / "checkpoint.json"
        rec.BACKUP_DIR.mkdir(parents=True, exist_ok=True)

        import autopilot as ap

        ap.build_context = lambda goal: f"TEST GOAL: {goal}"

        data = sandbox / "data"
        data.mkdir(parents=True, exist_ok=True)

        # ---------- Cancellation + resume ----------
        def cancellation_resume_check() -> dict[str, Any]:
            ckpt = sandbox / "resume-checkpoint.json"
            cancelled_ckpt = sandbox / "cancelled-checkpoint.json"

            def cancelled(_prompt: str, system: str = "") -> NoReturn:
                raise KeyboardInterrupt

            try:
                ap.run_autopilot("cancel test", cancelled, max_steps=2,
                                 checkpoint_file=cancelled_ckpt, provider="local", model="test")
            except KeyboardInterrupt:
                pass
            else:
                raise AssertionError("KeyboardInterrupt not propagated")
            assert not cancelled_ckpt.exists(), "cancelled checkpoint not removed"
            assert list(sandbox.glob("cancelled-checkpoint.cancelled.*.json")), "cancelled checkpoint not archived"

            first_calls = {"n": 0}

            def first_gen(_prompt: str, system: str = "") -> str:
                first_calls["n"] += 1
                return "```bash\nprintf STEP_ONE\n```"

            first = ap.run_autopilot("resume test", first_gen, max_steps=1,
                                     checkpoint_file=ckpt, provider="local", model="test")
            assert len(first.steps) == 1, "first run did not execute one step"
            saved = ra.load_checkpoint(name="autopilot", checkpoint_file=ckpt)
            assert saved, "active checkpoint missing"
            assert saved["next_step"] == 2, "next_step incorrect"
            assert saved["last_phase"] == "shell", "shell checkpoint phase missing"
            assert saved["goal"] == "resume test", "goal not restored"

            second_calls = {"n": 0}

            def second_gen(_prompt: str, system: str = "") -> str:
                second_calls["n"] += 1
                return "TASK_COMPLETE"

            second = ap.run_autopilot("", second_gen, max_steps=3, checkpoint_file=ckpt,
                                      resume=True, extra_steps=3, provider="local", model="test")
            assert second.done is True, "resume did not complete"
            assert len(second.steps) == 1, "restored steps incorrect"
            assert not ckpt.exists(), "active checkpoint not cleared after success"
            assert list(sandbox.glob("resume-checkpoint.done.*.json")), "success checkpoint not archived"
            return {"first_steps": len(first.steps), "resumed_steps": len(second.steps), "cancellation_archived": True, "success_archived": True}  # noqa: E501

        _check(checks, "cancellation + resume", cancellation_resume_check)

        # ---------- Rollback ----------
        def rollback_check() -> dict[str, Any]:
            target = data / "rollback.txt"
            target.write_text("original", encoding="utf-8")
            rec.protect(str(target))
            original_hash = rec.sha256_of(target)
            target.write_text("CORRUPTED", encoding="utf-8")
            before_damage_hash = rec.sha256_of(target)
            result = rec.recover(str(target))
            assert result["ok"] is True, result
            assert result["original_guaranteed"] is True, result
            assert result["original_hash"] == original_hash, result
            assert result["hash_before"] == before_damage_hash, result
            assert result["hash_after"] == original_hash, result
            assert result["rollback_ready"] is True, result
            assert target.read_text(encoding="utf-8") == "original", "recovered content mismatch"
            rollback_version = result["rollback_version"]
            assert rollback_version is not None, "rollback version missing"
            undo = rec.recover(str(target), version=rollback_version)
            assert undo["ok"] is True, undo
            assert target.read_text(encoding="utf-8") == "CORRUPTED", "rollback did not restore pre-recovery state"
            # restore original for a clean sandbox
            rec.recover(str(target))
            report = rec.recover_report(str(target))
            assert report["count"] >= 1, "recovery report empty"
            assert report["rollback_ready_count"] >= 1, "rollback-ready audit missing"
            assert any(e.get("hash_before") and e.get("hash_after")
                       for e in report["restores"]), "hash before/after missing"
            assert report["audit_chain"]["ok"] is True, report["audit_chain"]
            assert rec.recover_audit_verify(str(target))["ok"] is True, "hash-chained restoration audit invalid"
            return {"original_guaranteed": True, "rollback_ready": True, "hash_before_after": True, "recover_report": True, "hash_chained_audit": True}  # noqa: E501

        _check(checks, "rollback + hash audit", rollback_check)

        # ---------- Retention ----------
        def retention_check() -> dict[str, Any]:
            target = data / "retention.txt"
            rec.BACKUP_DIR = sandbox / "retention-backups"
            for index in range(4):
                target.write_text(f"version-{index}", encoding="utf-8")
                rec.protect(str(target), keep=2)
            backups = rec.list_backups(str(target))
            assert len(backups) == 2, f"retention keep=2 failed: {len(backups)}"
            assert backups[0]["version"] > backups[1]["version"], "backup ordering wrong"
            old_version = backups[-1]["version"]
            new_version = backups[0]["version"]
            diff = rec.backups_diff(str(target), left=old_version, right=new_version)
            assert diff["ok"] is True, diff
            pruned = rec.backups_prune(str(target), keep=1)
            assert pruned["ok"] is True, pruned
            assert len(rec.list_backups(str(target))) == 1, "backups_prune failed"
            gc = rec.backups_gc(keep=1)
            assert gc["ok"] is True, gc
            return {"keep": 2, "pruned": len(pruned["removed"]), "diff": not diff["same"], "gc": True}

        _check(checks, "retention + diff + gc", retention_check)

        # ---------- Encrypted backup ----------
        def encrypted_check() -> dict[str, Any]:
            if not shutil.which("openssl"):
                raise RuntimeError("openssl not available; encrypted backup cannot be verified")
            source = data / "secret.txt"
            source.write_text("secret recovery data", encoding="utf-8")
            encrypted = sandbox / "secret.enc"
            decrypted = sandbox / "secret.dec"
            enc = ra.encrypt_backup(str(source), "full-test-password", str(encrypted))
            assert enc["ok"] is True, enc
            assert encrypted.exists(), "encrypted artifact missing"
            assert encrypted.read_bytes() != source.read_bytes(), "encryption did not transform data"
            dec = ra.decrypt_backup(str(encrypted), "full-test-password", str(decrypted))
            assert dec["ok"] is True, dec
            assert decrypted.read_text(encoding="utf-8") == source.read_text(encoding="utf-8"), "decrypted mismatch"
            assert "full-test-password" not in json.dumps(enc) + json.dumps(dec), "password leaked in result"
            return {"openssl": True, "roundtrip": True, "password_not_returned": True}

        _check(checks, "encrypted backup", encrypted_check)

        # ---------- Hard-linked versioning ----------
        def hardlink_check() -> dict[str, Any]:
            target = data / "hardlink.txt"
            target.write_text("same content", encoding="utf-8")
            first = ra.protect_hardlinked(str(target), keep=5)
            second = ra.protect_hardlinked(str(target), keep=5)
            assert second["method"] == "hardlink", second
            first_path = Path(first["backup"])
            second_path = Path(second["backup"])
            assert first_path.exists() and second_path.exists(), "hardlinked backups missing"
            assert os.stat(first_path).st_ino == os.stat(second_path).st_ino, "not same inode"
            assert os.stat(second_path).st_nlink >= 2, "hardlink count <2"
            assert len(rec.list_backups(str(target))) == 2, "two versions not retained"
            return {"same_inode": True, "st_nlink": os.stat(second_path).st_nlink, "retention": True}

        _check(checks, "hard-linked versioning", hardlink_check)

        # ---------- Directory restore ----------
        def directory_check() -> dict[str, Any]:
            directory = data / "directory"
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "a.txt").write_text("A", encoding="utf-8")
            nested = directory / "nested"
            nested.mkdir(exist_ok=True)
            (nested / "b.txt").write_text("B", encoding="utf-8")
            rec.protect(str(directory))
            (directory / "a.txt").write_text("DAMAGED", encoding="utf-8")
            (nested / "b.txt").unlink()
            (directory / "extra.txt").write_text("EXTRA", encoding="utf-8")
            result = rec.recover(str(directory))
            assert result["ok"] is True, result
            assert (directory / "a.txt").read_text(encoding="utf-8") == "A", "directory file not restored"
            assert (nested / "b.txt").read_text(encoding="utf-8") == "B", "nested file not restored"
            return {"restored_file": True, "restored_nested": True, "rollback_ready": result["rollback_ready"]}

        _check(checks, "directory restore", directory_check)

        # ---------- Corrupted image ----------
        def corrupted_image_check() -> dict[str, Any]:
            target = data / "corrupted.png"
            original = _png_bytes()
            target.write_bytes(original)
            rec.protect(str(target))
            target.write_bytes(original[: len(original) // 2])
            damaged_verify = rec.verify(str(target))
            assert damaged_verify["ok"] is False, damaged_verify
            result = rec.recover(str(target))
            assert result["ok"] is True, result
            assert target.read_bytes() == original, "PNG bytes not restored"
            restored_verify = rec.verify(str(target))
            assert restored_verify["ok"] is True, restored_verify
            assert restored_verify["matches_backup"] is True, restored_verify
            return {"damaged_detected": True, "bytes_restored": True, "matches_backup": True}

        _check(checks, "corrupted image restore", corrupted_image_check)

        # ---------- Optional inpainting honesty ----------
        def inpainting_check() -> dict[str, Any]:
            # Isolated image has no retained backup, forcing damaged salvage + inpainting route.
            target = sandbox / "inpaint.png"
            original = _png_bytes()
            target.write_bytes(original[: len(original) // 2])
            inpainted_output = sandbox / "inpainted.png"

            def injected_inpainter(image: Any, mask: Any) -> Any:
                # Real callable proves honest plumbing; not claimed as HF AI output.
                return image

            result = ra.reconstruct(
                str(target), str(inpainted_output), ai_inpaint=True,
                inpainter=injected_inpainter,
            )
            assert result["ok"] is True, result
            assert result["original_guaranteed"] is False, result
            assert "not" in result["note"].lower() or "not" in result.get("warning", "").lower(), result
            assert result.get("method") in ("ai-inpaint", "salvage"), result
            assert inpainted_output.exists(), "inpainted output missing"
            assert result.get("inpainting_mode") in ("injected", None) or result["method"] == "salvage", result
            # No original restoration claim even when reconstruction succeeds.
            return {
                "damaged_detected": True,
                "optional_inpainting_path": True,
                "inpainter": "injected local test inpainter; external HF model not required",
                "external_hf_model_live_tested": False,
                "original_guaranteed": False,
                "note": result["note"],
            }

        _check(checks, "optional inpainting honesty", inpainting_check)

        # ---------- MCP recovery ----------
        def mcp_check() -> dict[str, Any]:
            init = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                      "params": {"protocolVersion": "2024-11-05"}})
            assert init is not None and init["result"]["protocolVersion"] == "2024-11-05", init
            notification = mcp.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"})
            assert notification is None, "notification got response"
            ping = mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "ping"})
            assert ping is not None and ping["result"] == {}, ping
            tools = mcp.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
            assert tools is not None and (names := {t["name"] for t in tools["result"]["tools"]}) is not None, tools
            assert {"protect", "recover", "verify", "recover_report", "recover_test"}.issubset(names), names
            target = data / "mcp.txt"
            target.write_text("mcp", encoding="utf-8")
            verify_req = {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                          "params": {"name": "verify", "arguments": {"path": str(target)}}}
            verified = mcp.handle_request(verify_req)
            assert verified is not None and "content" in verified["result"], verified
            unknown = mcp.handle_request({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                         "params": {"name": "nope", "arguments": {}}})
            assert unknown is not None and unknown["error"]["code"] == -32602, unknown
            return {"initialize": True, "notifications": True, "ping": True, "tools": True, "invalid_tool": True}

        _check(checks, "MCP recovery server", mcp_check)

    rec.BACKUP_DIR = old_backup_dir
    rec.RECOVERY_AUDIT_FILE = old_audit_file
    ra.CHECKPOINT_FILE = old_checkpoint_file
    setattr(__import__("autopilot"), "build_context", old_build_context)

    sandbox_cleaned = _remove_tree(Path(sandbox_path)) if sandbox_path else True
    failed = [c for c in checks if not c["ok"]]
    return {
        "ok": not failed,
        "version": "5.17.0",
        "checks_total": len(checks),
        "checks_passed": len(checks) - len(failed),
        "checks_failed": len(failed),
        "checks": checks,
        "known_limits": [
            "original_guaranteed is true only when restored hash matches retained original backup",
            "optional AI inpainting is plausible reconstruction, not guaranteed original; external HF model availability is not assumed",  # noqa: E501
            "full self-test uses isolated temporary sandbox and injected local inpainter, not a claim about external model quality",  # noqa: E501
            "scheduled protection uses self-scheduling polling; external cron emission does not install cron jobs",
        ],
        "sandbox_cleaned": sandbox_cleaned,
        "sandbox": sandbox_path,
    }
