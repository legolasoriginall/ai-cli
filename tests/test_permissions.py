import json
import os
from pathlib import Path
from typing import Any

import permissions as perms


def test_grant_and_revoke(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant("/etc", "read")
    assert perms.is_granted("/etc/hostname", "read") is True
    perms.revoke("/etc")
    assert perms.is_granted("/etc/hostname", "read") is False


def test_grant_write(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant("/root", "write")
    assert perms.is_granted("/root/x", "write") is True
    assert perms.is_granted("/root/x", "read") is False


def test_grant_all(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant("/data", "all")
    assert perms.is_granted("/data", "read") is True
    assert perms.is_granted("/data", "write") is True


def test_grant_system(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant_system()
    assert perms.list_permissions()["system"] is True
    assert perms.is_granted("/etc/shadow", "read") is True


def test_grant_system_keeps_home_read_only(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant_system()
    assert perms.is_granted("/home/alice/file", "read") is True
    assert perms.is_granted("/home/alice/file", "write") is False


def test_descendant_paths(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant("/var/log", "read")
    assert perms.is_granted("/var/log/syslog", "read") is True
    assert perms.is_granted("/var", "read") is False


def test_os_access() -> None:
    # /etc/hostname exists on Linux; macOS ships /etc/hosts instead.
    target = "/etc/hostname" if os.path.exists("/etc/hostname") else "/etc/hosts"
    assert perms.os_access(target) is True


def _set_perms(tmp_path: Path, monkeypatch: Any, data: dict[str, Any]) -> None:
    path = tmp_path / "perms.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(perms, "PERMS_FILE", path)


def test_check_command_is_opt_in(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "missing.json")
    result = perms.check_command("rm -rf /etc/foo")
    assert result["enforced"] is False
    assert result["ok"] is True


def test_relative_redirect_requires_write(tmp_path: Path, monkeypatch: Any) -> None:
    _set_perms(tmp_path, monkeypatch, {"read": [], "write": [], "system": False})
    monkeypatch.chdir(tmp_path)
    result = perms.check_command("echo hi > out.txt")
    assert result["violations"] == [{"path": str(tmp_path / "out.txt"), "kind": "write"}]


def test_home_redirect_requires_write(tmp_path: Path, monkeypatch: Any) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    _set_perms(tmp_path, monkeypatch, {"read": [], "write": [], "system": False})
    result = perms.check_command("echo hi >> ~/log")
    assert result["violations"] == [{"path": str(home / "log"), "kind": "write"}]


def test_dd_maps_if_to_read_and_of_to_write(tmp_path: Path, monkeypatch: Any) -> None:
    src, dst = tmp_path / "in", tmp_path / "out"
    _set_perms(
        tmp_path, monkeypatch,
        {"read": [str(src)], "write": [str(dst)], "system": False},
    )
    assert perms.check_command(f"dd if={src} of={dst}")["ok"] is True

    _set_perms(tmp_path, monkeypatch, {"read": [str(src)], "write": [], "system": False})
    result = perms.check_command(f"dd if={src} of={dst}")
    assert result["violations"] == [{"path": str(dst), "kind": "write"}]


def test_copy_source_is_read_destination_is_write(tmp_path: Path, monkeypatch: Any) -> None:
    src, dst = tmp_path / "src", tmp_path / "dst"
    _set_perms(tmp_path, monkeypatch, {"read": [str(src)], "write": [], "system": False})
    result = perms.check_command(f"cp --preserve=mode {src} {dst}")
    assert result["violations"] == [{"path": str(dst), "kind": "write"}]


def test_sed_in_place_equals_requires_write(tmp_path: Path, monkeypatch: Any) -> None:
    target = tmp_path / "file"
    _set_perms(tmp_path, monkeypatch, {"read": [str(target)], "write": [], "system": False})
    result = perms.check_command(f"sed --in-place=.bak -e 's:x:y:' {target}")
    assert result["violations"] == [{"path": str(target), "kind": "write"}]


def test_curl_output_requires_write(tmp_path: Path, monkeypatch: Any) -> None:
    _set_perms(tmp_path, monkeypatch, {"read": [str(tmp_path)], "write": [], "system": False})
    result = perms.check_command(f"curl -o {tmp_path}/payload https://example.com")
    assert result["violations"] == [{"path": str(tmp_path / "payload"), "kind": "write"}]


def test_system_flag_does_not_grant_unlisted_paths(tmp_path: Path, monkeypatch: Any) -> None:
    _set_perms(tmp_path, monkeypatch, {"read": [], "write": [], "system": True})
    assert perms.is_granted("/mnt/private", "read") is False


def test_unresolved_variable_is_not_a_path(tmp_path: Path, monkeypatch: Any) -> None:
    _set_perms(tmp_path, monkeypatch, {"read": [], "write": [], "system": False})
    monkeypatch.delenv("AI_TEST_UNSET", raising=False)
    assert perms.check_command("echo $AI_TEST_UNSET")["ok"] is True


def test_newline_separated_commands_are_checked(tmp_path: Path, monkeypatch: Any) -> None:
    target = tmp_path / "x"
    _set_perms(tmp_path, monkeypatch, {"read": [], "write": [], "system": False})
    result = perms.check_command(f"echo ok\nrm -rf {target}")
    assert result["violations"] == [{"path": str(target), "kind": "write"}]
