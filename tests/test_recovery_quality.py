from typing import Any, cast
from pathlib import Path
import recover as rec
import recover_advanced as ra


def _setup(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(rec, "BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(rec, "RECOVERY_AUDIT_FILE", tmp_path / "audit.jsonl")


def test_protect_keep_retention(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "a.txt"
    f.write_text("v1")
    rec.protect(str(f), keep=2)
    f.write_text("v2")
    rec.protect(str(f), keep=2)
    f.write_text("v3")
    meta = rec.protect(str(f), keep=2)
    backups = rec.list_backups(str(f))
    assert len(backups) == 2
    assert backups[0]["version"] == meta["version"]
    assert f.read_text() == "v3"


def test_backups_prune_and_gc(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "a.txt"
    f.write_text("x")
    rec.protect(str(f))
    f.write_text("y")
    rec.protect(str(f))
    f.write_text("z")
    rec.protect(str(f))
    pruned = rec.backups_prune(str(f), keep=1)
    assert pruned["ok"] is True
    assert len(rec.list_backups(str(f))) == 1
    gc = rec.backups_gc(keep=1)
    assert gc["ok"] is True
    assert len(rec.list_backups(str(f))) == 1


def test_backups_diff_versions(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "a.txt"
    f.write_text("hello\nworld\n")
    old = rec.protect(str(f))
    f.write_text("hello\nai-cli\n")
    new = rec.protect(str(f))
    diff = rec.backups_diff(str(f), left=old["version"], right=new["version"])
    assert diff["ok"] is True
    assert diff["same"] is False
    assert diff["binary"] is False
    assert any("ai-cli" in line for line in diff["diff"])
    assert any("world" in line for line in diff["diff"])


def test_recover_rollback_ready_and_hashes(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "a.txt"
    f.write_text("original")
    rec.protect(str(f))
    original_hash = rec.sha256_of(f)
    f.write_text("CORRUPTED")
    before_corrupt_hash = rec.sha256_of(f)

    result = rec.recover(str(f))
    assert result["ok"] is True
    assert result["hash_before"] == before_corrupt_hash
    assert result["hash_after"] == original_hash
    assert result["original_hash"] == original_hash
    assert result["original_guaranteed"] is True
    assert result["rollback_ready"] is True
    assert result["rollback_version"] is not None
    assert result["rollback_command"].startswith("ai recover ")
    assert f.read_text() == "original"

    report = rec.recover_report(str(f))
    assert report["count"] >= 1
    event = report["restores"][-1]
    assert event["hash_before"] == before_corrupt_hash
    assert event["hash_after"] == original_hash
    assert event["rollback_ready"] is True


def test_rollback_restores_pre_recovery_snapshot(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "a.txt"
    f.write_text("original")
    rec.protect(str(f))
    f.write_text("damaged")
    result = rec.recover(str(f))
    assert f.read_text() == "original"
    undo = rec.recover(str(f), version=result["rollback_version"])
    assert undo["ok"] is True
    assert f.read_text() == "damaged"


def test_recover_all_restores_once(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "a.txt"
    f.write_text("original")
    rec.protect(str(f))
    f.write_text("damaged")
    result = rec.recover_all(str(f))
    assert result["ok"] is True
    assert f.read_text() == "original"
    assert result["restored_count"] == 1


def test_verify_matches_any_retained_backup(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "a.txt"
    f.write_text("original")
    rec.protect(str(f))
    f.write_text("damaged")
    rec.protect(str(f))
    f.write_text("original")
    assert rec.verify(str(f))["matches_backup"] is True


def test_protect_hardlinked_retention(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "a.txt"
    f.write_text("same")
    first = ra.protect_hardlinked(str(f), keep=5)
    second = ra.protect_hardlinked(str(f), keep=5)
    assert second["method"] == "hardlink"
    assert first["version"] != second["version"]
    assert len(rec.list_backups(str(f))) == 2


def test_honest_reconstruction_without_backup(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "damaged.bin"
    f.write_bytes(b"\x89PNG\r\n\x1a\npartial")
    result = ra.reconstruct(str(f), ai_inpaint=False)
    assert result["ok"] is True
    assert result["method"] == "salvage"
    assert result["original_guaranteed"] is False
    assert "not" in result["note"].lower()


def test_watch_scheduled_hardlink_retention_and_encryption(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    root = tmp_path / "watch"
    root.mkdir()
    target = root / "file.txt"
    target.write_text("before")
    encrypted_dir = tmp_path / "encrypted"

    def fake_sleep(_seconds: Any) -> None:
        target.write_text("after")

    monkeypatch.setattr(cast(Any, ra).time, "sleep", fake_sleep)
    ra.watch(
        str(root),
        interval=0.01,
        once=False,
        callback=lambda changed: True if changed else False,
        keep=1,
        encrypt_password="secret",
        encrypted_dir=str(encrypted_dir),
    )
    assert len(rec.list_backups(str(target))) == 1
    assert len(list(encrypted_dir.glob("*.enc"))) == 1


def test_encrypted_backup_roundtrip(tmp_path: Path) -> None:
    source = tmp_path / "secret.txt"
    source.write_text("secret data")
    encrypted = tmp_path / "secret.enc"
    decrypted = tmp_path / "secret.out"
    result = ra.encrypt_backup(str(source), "pw", str(encrypted))
    assert result["ok"] is True
    assert encrypted.exists()
    result2 = ra.decrypt_backup(str(encrypted), "pw", str(decrypted))
    assert result2["ok"] is True
    assert decrypted.read_text() == "secret data"


def test_openssl_password_is_not_in_argv(tmp_path: Path, monkeypatch: Any) -> None:
    """The passphrase must travel over an fd, never via -pass pass:..."""
    source = tmp_path / "secret.txt"
    source.write_text("data")
    captured = {}

    class FakeResult:
        returncode = 0
        stdout = b""
        stderr = b""

    def fake_run(args: Any, **kwargs: Any) -> Any:
        captured["args"] = list(args)
        captured["pass_fds"] = kwargs.get("pass_fds", ())
        return FakeResult()

    monkeypatch.setattr(cast(Any, ra).subprocess, "run", fake_run)
    result = ra.encrypt_backup(str(source), "super-secret-pw", str(tmp_path / "out.enc"))

    assert result["ok"] is True
    joined = " ".join(captured["args"])
    assert "super-secret-pw" not in joined
    assert "pass:super-secret-pw" not in joined
    assert any(arg.startswith("fd:") for arg in captured["args"])
    assert captured["pass_fds"], "openssl must inherit the passphrase fd"


def test_hash_chained_recovery_audit_detects_tampering(tmp_path: Path, monkeypatch: Any) -> None:
    _setup(tmp_path, monkeypatch)
    f = tmp_path / "audit.txt"
    f.write_text("original", encoding="utf-8")
    rec.protect(str(f))
    f.write_text("damaged", encoding="utf-8")
    rec.recover(str(f))
    assert rec.recover_audit_verify(str(f))["ok"] is True
    assert rec.recover_report(str(f))["audit_chain"]["ok"] is True
    audit_file = rec.RECOVERY_AUDIT_FILE
    lines = audit_file.read_text(encoding="utf-8").splitlines()
    first = __import__("json").loads(lines[0])
    first["hash_after"] = "0" * 64
    lines[0] = __import__("json").dumps(first)
    audit_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    verification = rec.recover_audit_verify(str(f))
    assert verification["ok"] is False
    assert any(e["error"] == "event_hash mismatch" for e in verification["invalid_entries"])
