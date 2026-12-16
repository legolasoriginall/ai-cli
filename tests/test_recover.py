import struct
import zlib
import binascii
from pathlib import Path
from typing import Any

import recover as rec


def make_png(path: str, w: int = 4, h: int = 4) -> int:
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(t: bytes, d: bytes) -> bytes:
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", binascii.crc32(t + d) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))
    data = sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    with open(path, "wb") as fh:
        fh.write(data)
    return len(data)


def test_detect_type() -> None:
    assert rec.detect_type(b"\x89PNG\r\n\x1a\n" + b"x") == "png"
    assert rec.detect_type(b"\xff\xd8\xff" + b"x") == "jpeg"
    assert rec.detect_type(b"%PDF-1.7") == "pdf"
    assert rec.detect_type(b"PK\x03\x04") == "zip"
    assert rec.detect_type(b"random stuff here") == "unknown"


def test_protect_verify_recover_roundtrip(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(rec, "BACKUP_DIR", tmp_path / "backups")
    img = tmp_path / "img.png"
    make_png(str(img))
    original = img.read_bytes()

    meta = rec.protect(str(img))
    assert meta["type"] == "png"
    assert meta["sha256"] == rec.sha256_of(img)

    # corrupt: truncate half
    img.write_bytes(original[: len(original) // 2])
    v = rec.verify(str(img))
    assert v["ok"] is False
    assert v.get("matches_backup") is False

    # recover from backup
    r = rec.recover(str(img))
    assert r["ok"] is True
    assert img.read_bytes() == original

    v2 = rec.verify(str(img))
    assert v2["ok"] is True
    assert v2.get("matches_backup") is True


def test_recover_without_backup_is_honest(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(rec, "BACKUP_DIR", tmp_path / "backups")
    target = tmp_path / "nobackup.png"
    target.write_bytes(b"\x89PNG\r\n\x1a\npartial")
    result = rec.recover(str(target))
    assert result["ok"] is False
    assert "no backup" in result["error"]


def test_salvage_copies_readable_bytes(tmp_path: Path) -> None:
    src = tmp_path / "broken.bin"
    dst = tmp_path / "salvaged.bin"
    src.write_bytes(b"\x89PNG\r\n\x1a\nHELLO" + b"junk" * 4)
    result = rec.salvage(str(src), str(dst))
    assert result["ok"] is True
    assert dst.read_bytes() == src.read_bytes()
    assert result["type"] == "png"
    assert "missing data cannot be recreated" in result["note"]


def test_list_backups(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(rec, "BACKUP_DIR", tmp_path / "backups")
    f = tmp_path / "f.txt"
    f.write_text("hello")
    rec.protect(str(f))
    backups = rec.list_backups(str(f))
    assert len(backups) >= 1
