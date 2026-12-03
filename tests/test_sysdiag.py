"""Tests for sysdiag system diagnostics. Pure-stdlib, no network required."""

import json
import sysdiag


def test_sysinfo_returns_host_and_cpu(capsys):
    sysdiag.cmd_sysinfo([])
    out = capsys.readouterr().out
    assert "Host:" in out
    assert "CPU:" in out
    assert "Load:" in out


def test_sysinfo_json(capsys):
    sysdiag.cmd_sysinfo(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "hostname" in data
    assert "cpu" in data and "cores" in data["cpu"]
    assert "memory_kb" in data


def test_netdiag_dns_localhost(capsys):
    sysdiag.cmd_netdiag(["localhost", "22"])
    out = capsys.readouterr().out
    assert "DNS localhost" in out


def test_netdiag_json(capsys):
    sysdiag.cmd_netdiag(["--json", "localhost", "22"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert data["dns"]["host"] == "localhost"
    assert "port" in data


def test_logwatch_errors_filter(tmp_path, capsys):
    log = tmp_path / "app.log"
    log.write_text("INFO: started\nERROR: crash\nWARN: retry\nERROR: traceback\n")
    sysdiag.cmd_logwatch([str(log), "--errors"])
    out = capsys.readouterr().out
    assert "ERROR: crash" in out
    assert "ERROR: traceback" in out
    assert "INFO" not in out


def test_logwatch_grep(tmp_path, capsys):
    log = tmp_path / "app.log"
    log.write_text("alpha beta\ngamma delta\nalpha gamma\n")
    sysdiag.cmd_logwatch([str(log), "--grep", "alpha"])
    out = capsys.readouterr().out
    assert "alpha beta" in out
    assert "alpha gamma" in out
    assert "gamma delta" not in out


def test_logwatch_lines(tmp_path, capsys):
    log = tmp_path / "app.log"
    log.write_text("\n".join(f"line {i}" for i in range(1, 11)))
    sysdiag.cmd_logwatch([str(log), "--lines", "3"])
    out = capsys.readouterr().out
    shown_lines = out.strip().splitlines()
    assert shown_lines == ["line 8", "line 9", "line 10"]


def test_logwatch_missing_file(capsys):
    code = sysdiag.cmd_logwatch(["/nonexistent/file.log"])
    assert code == 1


def test_logwatch_no_args(capsys):
    code = sysdiag.cmd_logwatch([])
    assert code == 2


def test_pkgdiag_returns_dict(capsys):
    sysdiag.cmd_pkgdiag([])
    out = capsys.readouterr().out
    assert "dpkg packages:" in out


def test_pkgdiag_json(capsys):
    sysdiag.cmd_pkgdiag(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "dpkg_packages" in data
    assert "pip_packages" in data
    assert "apt_upgrades_pending" in data


def test_gitdiag_not_a_repo(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    sysdiag.cmd_gitdiag([])
    out = capsys.readouterr().out
    assert "not a git repository" in out.lower()


def test_gitdiag_json(capsys):
    sysdiag.cmd_gitdiag(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "is_git_repo" in data


def test_servicediag_returns_list(capsys):
    sysdiag.cmd_servicediag([])
    out = capsys.readouterr().out
    assert "systemd services:" in out.lower()


def test_servicediag_json(capsys):
    sysdiag.cmd_servicediag(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "services" in data
    assert "failed_units" in data


def test_perfdiag_returns_output(capsys):
    sysdiag.cmd_perfdiag([])
    out = capsys.readouterr().out
    assert "Uptime:" in out
    assert "Memory:" in out


def test_perfdiag_json(capsys):
    sysdiag.cmd_perfdiag(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "uptime" in data
    assert "top_processes" in data


def test_userdiag_returns_user(capsys):
    sysdiag.cmd_userdiag([])
    out = capsys.readouterr().out
    assert "Current user:" in out


def test_userdiag_json(capsys):
    sysdiag.cmd_userdiag(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "current_user" in data
    assert "users" in data


def test_crontabdiag_returns_output(capsys):
    sysdiag.cmd_crontabdiag([])
    out = capsys.readouterr().out
    assert "Root crontab jobs:" in out


def test_crontabdiag_json(capsys):
    sysdiag.cmd_crontabdiag(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "root_crontab" in data


def test_sysdiag_full(capsys):
    sysdiag.cmd_sysdiag([])
    out = capsys.readouterr().out
    assert "ai sysdiag — full system diagnostic" in out


def test_sysdiag_json(capsys):
    sysdiag.cmd_sysdiag(["--json"])
    out = capsys.readouterr().out
    data = json.loads(out)
    assert "sysinfo" in data
    assert "netdiag" in data
    assert "pkgdiag" in data
