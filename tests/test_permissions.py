
import permissions as perms


def test_grant_and_revoke(tmp_path, monkeypatch):
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant("/etc", "read")
    assert perms.is_granted("/etc/hostname", "read") is True
    perms.revoke("/etc")
    assert perms.is_granted("/etc/hostname", "read") is False


def test_grant_write(tmp_path, monkeypatch):
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant("/root", "write")
    assert perms.is_granted("/root/x", "write") is True
    assert perms.is_granted("/root/x", "read") is False


def test_grant_all(tmp_path, monkeypatch):
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant("/data", "all")
    assert perms.is_granted("/data", "read") is True
    assert perms.is_granted("/data", "write") is True


def test_grant_system(tmp_path, monkeypatch):
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant_system()
    assert perms.list_permissions()["system"] is True
    assert perms.is_granted("/etc/shadow", "read") is True


def test_descendant_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(perms, "PERMS_FILE", tmp_path / "perms.json")
    perms.grant("/var/log", "read")
    assert perms.is_granted("/var/log/syslog", "read") is True
    assert perms.is_granted("/var", "read") is False


def test_os_access():
    assert perms.os_access("/etc/hostname") is True
