"""Tests for sysdiag (system diagnostics). Pure-stdlib, no network required."""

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
