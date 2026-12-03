"""System diagnostics for ai-cli.

Pure-stdlib, read-only system and network diagnostics: CPU/memory/disk
overview, network connectivity checks, log analysis, package management,
git status, systemd services, performance monitoring, users/permissions
and cron jobs. Nothing here modifies the machine — safe to run on production
hosts.

Usage:
    ai sysinfo [--json]
    ai netdiag [--json] [host] [port]
    ai logwatch <file> [--lines N] [--grep PATTERN] [--errors] [--follow]
    ai pkgdiag [--json]
    ai gitdiag [--json] [path]
    ai servicediag [--json]
    ai perfdiag [--json]
    ai userdiag [--json]
    ai crontabdiag [--json]
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _run(cmd: list, timeout: int = 10) -> tuple[str, int, str]:
    """Run a command; return (stdout, returncode, stderr). Never raises."""
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.stdout, proc.returncode, proc.stderr
    except FileNotFoundError:
        return "", 127, f"command not found: {cmd[0]}"
    except subprocess.TimeoutExpired:
        return "", 124, f"timeout after {timeout}s"
    except OSError as exc:  # noqa: BLE001
        return "", 1, str(exc)


def _first(lines: list, default: str = "") -> str:
    return lines[0].strip() if lines else default


def _read_proc(name: str) -> str:
    """Read /proc/<name> or return '' if unavailable."""
    try:
        return Path(f"/proc/{name}").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


# ---------------------------------------------------------------------------
# sysinfo
# ---------------------------------------------------------------------------

def _sysinfo_cpu_mem() -> dict:
    info: dict = {}
    cpuinfo = _read_proc("cpuinfo")
    cores = cpuinfo.count("processor\t:")
    model = ""
    for line in cpuinfo.splitlines():
        if line.startswith("model name"):
            model = line.split(":", 1)[1].strip()
            break
    info["cpu"] = {"cores": cores, "model": model or "unknown"}

    meminfo = _read_proc("meminfo")
    mem = {}
    for key in ("MemTotal", "MemAvailable", "MemFree", "SwapTotal", "SwapFree"):
        for line in meminfo.splitlines():
            if line.startswith(key + ":"):
                mem[key.lower()] = int(line.split()[1])
                break
    info["memory_kb"] = mem
    if mem.get("MemTotal"):
        used = mem["MemTotal"] - mem.get("MemAvailable", 0)
        info["memory_percent"] = round(used / mem["MemTotal"] * 100, 1)
    return info


def _sysinfo_disk_procs() -> dict:
    info: dict = {}
    df_out, _, _ = _run(["df", "-h", "/"])
    lines = [l for l in df_out.splitlines() if l.strip()]
    disk = {}
    if len(lines) >= 2:
        parts = lines[1].split()
        if len(parts) >= 6:
            disk = {
                "filesystem": parts[0], "size": parts[1], "used": parts[2],
                "available": parts[3], "use_percent": parts[4], "mounted": parts[5],
            }
    info["disk"] = disk

    ps_out, _, _ = _run(["ps", "-eo", "pid,comm,%cpu,%mem", "--sort=-%cpu"], timeout=5)
    procs = []
    for line in ps_out.splitlines()[1:6]:
        parts = line.split(None, 3)
        if len(parts) == 4:
            procs.append({"pid": parts[0], "comm": parts[1], "cpu": parts[2], "mem": parts[3]})
    info["top_processes"] = procs
    return info


def _sysinfo_collect() -> dict:
    info: dict = {}
    info["hostname"] = socket.gethostname()
    info["kernel"] = _first(_run(["uname", "-r"])[0].splitlines())
    uptime_out, _, _ = _run(["uptime", "-p"])
    info["uptime"] = uptime_out.strip() or "unknown"
    try:
        load1, load5, load15 = os.getloadavg()
    except OSError:
        load1, load5, load15 = "?", "?", "?"
    info["load"] = {"1m": load1, "5m": load5, "15m": load15}
    info.update(_sysinfo_cpu_mem())
    info.update(_sysinfo_disk_procs())
    return info


def _sysinfo_render(info: dict) -> str:
    out = []
    out.append(f"Host:      {info['hostname']}")
    out.append(f"Kernel:    {info['kernel']}")
    out.append(f"Uptime:    {info['uptime']}")
    out.append(f"Load:      {info['load']['1m']} / {info['load']['5m']} / {info['load']['15m']}")
    out.append(f"CPU:       {info['cpu']['cores']} core(s) — {info['cpu']['model']}")
    mem = info["memory_kb"]
    if mem.get("MemTotal"):
        total_mb = mem["MemTotal"] // 1024
        used_mb = (mem["MemTotal"] - mem.get("MemAvailable", 0)) // 1024
        out.append(f"Memory:    {used_mb} MB / {total_mb} MB ({info.get('memory_percent', 0)}%)")
    else:
        out.append("Memory:    unknown")
    if info["disk"]:
        d = info["disk"]
        out.append(f"Disk (/):  {d.get('used')} / {d.get('size')} ({d.get('use_percent')}) on {d.get('mounted')}")
    else:
        out.append("Disk (/):  unknown")
    if info["top_processes"]:
        out.append("Top processes (by CPU):")
        for p in info["top_processes"]:
            out.append(f"  pid={p['pid']:<6} cpu={p['cpu']:>6}% mem={p['mem']:>6}%  {p['comm']}")
    return "\n".join(out)


def cmd_sysinfo(argv: list) -> int:
    """ai sysinfo [--json] — system overview: host, kernel, uptime, load, CPU,
    memory, disk, and top processes. Read-only."""
    json_out = "--json" in argv
    info = _sysinfo_collect()
    if json_out:
        print(json.dumps(info, indent=2, ensure_ascii=False))
    else:
        print(_sysinfo_render(info))
    return 0


# ---------------------------------------------------------------------------
# netdiag
# ---------------------------------------------------------------------------

def _netdiag_collect(host: str, port: int) -> dict:
    report: dict = {}

    try:
        addrs = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        ips = sorted({a[4][0] for a in addrs})
        report["dns"] = {"host": host, "ips": ips, "ok": bool(ips)}
    except socket.gaierror as exc:
        report["dns"] = {"host": host, "ips": [], "ok": False, "error": str(exc)}
        ips = []

    port_ok = False
    port_err = ""
    if ips:
        try:
            with socket.create_connection((ips[0], port), timeout=5):
                port_ok = True
        except OSError as exc:  # noqa: BLE001
            port_err = str(exc)
    report["port"] = {"host": ips[0] if ips else host, "port": port, "ok": port_ok, "error": port_err}

    ping_out, ping_rc, _ = _run(["ping", "-c", "2", "-W", "2", host])
    report["ping"] = {"ok": ping_rc == 0, "rc": ping_rc, "summary": _first(ping_out.splitlines())}

    ext_out, ext_rc, _ = _run(["curl", "-s", "-m", "5", "https://ifconfig.me"], timeout=8)
    report["external_ip"] = {"ok": ext_rc == 0, "ip": ext_out.strip() if ext_rc == 0 else None}

    ip_out, _, _ = _run(["ip", "-brief", "addr"])
    interfaces = []
    for line in ip_out.splitlines():
        parts = line.split()
        if len(parts) >= 3:
            interfaces.append({"iface": parts[0], "state": parts[1], "addrs": parts[2:]})
    report["interfaces"] = interfaces
    return report


def _netdiag_render(report: dict, host: str, port: int) -> str:
    out = []
    out.append(f"DNS {host}: {'ok' if report['dns']['ok'] else 'failed'}  "
               f"ips={', '.join(report['dns']['ips']) or '-'}")
    out.append(f"Port {report['port']['host']}:{port}: "
               f"{'open' if report['port']['ok'] else 'closed'} {report['port'].get('error','')}")
    out.append(f"Ping: {'ok' if report['ping']['ok'] else 'failed'}  {report['ping']['summary']}")
    out.append(f"External IP: {report['external_ip']['ip'] or 'unknown'}")
    if report["interfaces"]:
        out.append("Interfaces:")
        for iface in report["interfaces"]:
            out.append(f"  {iface['iface']:<10} {iface['state']:<8} {', '.join(iface['addrs'])}")
    return "\n".join(out)


def cmd_netdiag(argv: list) -> int:
    """ai netdiag [--json] [host] [port] — DNS resolution, ping, port check,
    external IP, and interface summary. Read-only."""
    json_out = "--json" in argv
    args = [a for a in argv if not a.startswith("--")]
    host = args[0] if args else "example.com"
    port = int(args[1]) if len(args) > 1 and args[1].isdigit() else 443
    report = _netdiag_collect(host, port)
    if json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(_netdiag_render(report, host, port))
    return 0


# ---------------------------------------------------------------------------
# logwatch
# ---------------------------------------------------------------------------

def _logwatch_filter(lines: list, grep_pat: str, errors_only: bool) -> list:
    result = lines
    if errors_only:
        result = [l for l in result if any(k in l.lower() for k in (
            "error", "fail", "fatal", "critical", "exception", "traceback"))]
    if grep_pat:
        result = [l for l in result if grep_pat.lower() in l.lower()]
    return result


def _logwatch_parse_args(argv: list) -> dict:
    lines_arg = 50
    grep_pat = ""
    errors_only = False
    follow = False
    i = 1
    while i < len(argv):
        a = argv[i]
        if a == "--lines" and i + 1 < len(argv):
            try:
                lines_arg = int(argv[i + 1])
            except ValueError:
                pass
            i += 2
        elif a == "--grep" and i + 1 < len(argv):
            grep_pat = argv[i + 1]
            i += 2
        elif a == "--errors":
            errors_only = True
            i += 1
        elif a == "--follow":
            follow = True
            i += 1
        else:
            i += 1
    return {"lines": lines_arg, "grep": grep_pat, "errors": errors_only, "follow": follow}


def cmd_logwatch(argv: list) -> int:
    """ai logwatch <file> [--lines N] [--grep PATTERN] [--errors] [--follow]

    Read-only log inspection. --follow is capped at 10 lines then stops so it
    never blocks a terminal forever."""
    if not argv:
        print("usage: ai logwatch <file> [--lines N] [--grep PATTERN] [--errors] [--follow]",
              file=sys.stderr)
        return 2
    path = Path(argv[0])
    if not path.is_file():
        print(f"not a file: {path}", file=sys.stderr)
        return 1

    cfg = _logwatch_parse_args(argv)

    try:
        all_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        print(f"cannot read {path}: {exc}", file=sys.stderr)
        return 1

    all_lines = _logwatch_filter(all_lines, cfg["grep"], cfg["errors"])
    shown = all_lines[-cfg["lines"]:] if cfg["lines"] > 0 else all_lines

    if cfg["follow"]:
        print(f"--follow: showing last {len(shown)} line(s) of matching output (capped):")
    for line in shown:
        print(line)
    if cfg["follow"]:
        print(f"(end of {path.name} — {len(all_lines)} total matching lines)")

    print(f"[logwatch] {path}: {len(all_lines)} matching line(s), showing {len(shown)}",
          file=sys.stderr)
    return 0


# ---------------------------------------------------------------------------
# pkgdiag
# ---------------------------------------------------------------------------

def _pkgdiag_collect() -> dict:
    report: dict = {}

    # apt / dpkg
    dpkg_out, dpkg_rc, _ = _run(["dpkg-query", "-W", "-f=${Package} ${Version}\n"], timeout=15)
    packages = []
    if dpkg_rc == 0:
        for line in dpkg_out.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2:
                packages.append({"name": parts[0], "version": parts[1]})
    report["dpkg_packages"] = {"count": len(packages), "packages": packages[:20]}

    # pip
    pip_out, pip_rc, _ = _run(["pip3", "list", "--format=columns"], timeout=15)
    pip_packages = []
    if pip_rc == 0:
        for line in pip_out.splitlines()[2:]:  # skip header
            parts = line.split()
            if len(parts) >= 2:
                pip_packages.append({"name": parts[0], "version": parts[1]})
    report["pip_packages"] = {"count": len(pip_packages), "packages": pip_packages[:20]}

    # apt updates (best-effort)
    apt_out, apt_rc, _ = _run(["apt-get", "-s", "upgrade"], timeout=20)
    upgrades = []
    if apt_rc == 0:
        for line in apt_out.splitlines():
            if line.startswith("Inst "):
                parts = line.split(None, 2)
                if len(parts) >= 3:
                    upgrades.append(parts[1])
    report["apt_upgrades_pending"] = {"count": len(upgrades), "packages": upgrades[:20]}

    return report


def _pkgdiag_render(report: dict) -> str:
    out = []
    out.append(f"dpkg packages: {report['dpkg_packages']['count']} installed")
    for p in report["dpkg_packages"]["packages"]:
        out.append(f"  {p['name']} {p['version']}")
    out.append(f"pip packages: {report['pip_packages']['count']} installed")
    for p in report["pip_packages"]["packages"]:
        out.append(f"  {p['name']} {p['version']}")
    out.append(f"apt upgrades pending: {report['apt_upgrades_pending']['count']}")
    for p in report["apt_upgrades_pending"]["packages"]:
        out.append(f"  {p}")
    return "\n".join(out)


def cmd_pkgdiag(argv: list) -> int:
    """ai pkgdiag [--json] — package management diagnostics: dpkg, pip, apt
    upgrades pending. Read-only."""
    json_out = "--json" in argv
    report = _pkgdiag_collect()
    if json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(_pkgdiag_render(report))
    return 0


# ---------------------------------------------------------------------------
# gitdiag
# ---------------------------------------------------------------------------

def _gitdiag_collect(path_str: str = ".") -> dict:
    report: dict = {}
    p = Path(path_str)

    git_dir = p / ".git"
    report["is_git_repo"] = git_dir.is_dir()

    if not git_dir.is_dir():
        report["error"] = "not a git repository"
        return report

    # current branch
    branch_out, branch_rc, _ = _run(["git", "-C", str(p), "branch", "--show-current"])
    report["branch"] = branch_out.strip() if branch_rc == 0 else "unknown"

    # status
    status_out, status_rc, _ = _run(["git", "-C", str(p), "status", "--porcelain"])
    changed = [l for l in status_out.splitlines() if l.strip()]
    report["status"] = {"clean": len(changed) == 0, "changed_count": len(changed),
                        "changed": changed[:20]}

    # remotes
    remote_out, remote_rc, _ = _run(["git", "-C", str(p), "remote", "-v"])
    remotes = []
    if remote_rc == 0:
        for line in remote_out.splitlines():
            parts = line.split()
            if len(parts) >= 2:
                remotes.append({"name": parts[0], "url": parts[1]})
    report["remotes"] = remotes

    # last commit
    log_out, log_rc, _ = _run(["git", "-C", str(p), "log", "-1", "--format=%H %s (%an, %ar)"])
    report["last_commit"] = log_out.strip() if log_rc == 0 else "unknown"

    return report


def _gitdiag_render(report: dict) -> str:
    out = []
    out.append(f"Git repo: {report['is_git_repo']}")
    if not report["is_git_repo"]:
        out.append(report.get("error", ""))
        return "\n".join(out)
    out.append(f"Branch: {report['branch']}")
    out.append(f"Status: {'clean' if report['status']['clean'] else str(report['status']['changed_count']) + ' changed files'}")
    for c in report["status"]["changed"]:
        out.append(f"  {c}")
    out.append(f"Remotes: {len(report['remotes'])}")
    for r in report["remotes"]:
        out.append(f"  {r['name']} -> {r['url']}")
    out.append(f"Last commit: {report['last_commit']}")
    return "\n".join(out)


def cmd_gitdiag(argv: list) -> int:
    """ai gitdiag [--json] [path] — git repository diagnostics. Read-only."""
    json_out = "--json" in argv
    args = [a for a in argv if not a.startswith("--")]
    path = args[0] if args else "."
    report = _gitdiag_collect(path)
    if json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(_gitdiag_render(report))
    return 0


# ---------------------------------------------------------------------------
# servicediag
# ---------------------------------------------------------------------------

def _servicediag_collect() -> dict:
    report: dict = {}

    # systemctl is-active for common services
    common_services = ["ssh", "nginx", "docker", "postgresql", "mysql",
                       "redis", "cron", "systemd-resolved", "ufw", "fail2ban"]
    services = []
    for svc in common_services:
        out, rc, _ = _run(["systemctl", "is-active", svc], timeout=5)
        services.append({"name": svc, "active": rc == 0, "state": out.strip() if rc == 0 else "unknown"})
    report["services"] = services

    # failed units
    failed_out, failed_rc, _ = _run(["systemctl", "list-units", "--state=failed", "--no-pager"], timeout=10)
    failed = []
    if failed_rc == 0:
        for line in failed_out.splitlines()[1:]:  # skip header
            parts = line.split()
            if len(parts) >= 2:
                failed.append({"unit": parts[0], "load": parts[1]})
    report["failed_units"] = failed

    return report


def _servicediag_render(report: dict) -> str:
    out = []
    out.append("Systemd services:")
    for s in report["services"]:
        mark = "●" if s["active"] else "○"
        out.append(f"  {mark} {s['name']:<20} {s['state']}")
    out.append(f"Failed units: {len(report['failed_units'])}")
    for f in report["failed_units"]:
        out.append(f"  {f['unit']} ({f['load']})")
    return "\n".join(out)


def cmd_servicediag(argv: list) -> int:
    """ai servicediag [--json] — systemd service status. Read-only."""
    json_out = "--json" in argv
    report = _servicediag_collect()
    if json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(_servicediag_render(report))
    return 0


# ---------------------------------------------------------------------------
# perfdiag
# ---------------------------------------------------------------------------

def _perfdiag_collect() -> dict:
    report: dict = {}

    # uptime / load
    uptime_out, _, _ = _run(["uptime"])
    report["uptime"] = uptime_out.strip()

    # vmstat
    vm_out, _, _ = _run(["vmstat", "1", "2"], timeout=10)
    report["vmstat"] = vm_out.strip() if vm_out else "unavailable"

    # iostat (best-effort)
    io_out, io_rc, _ = _run(["iostat"], timeout=5)
    report["iostat"] = io_out.strip() if io_rc == 0 else "unavailable"

    # free memory
    free_out, _, _ = _run(["free", "-h"])
    report["memory"] = free_out.strip() if free_out else "unavailable"

    # top processes
    ps_out, _, _ = _run(["ps", "-eo", "pid,comm,%cpu,%mem", "--sort=-%cpu"], timeout=5)
    procs = []
    for line in ps_out.splitlines()[1:11]:
        parts = line.split(None, 3)
        if len(parts) == 4:
            procs.append({"pid": parts[0], "comm": parts[1], "cpu": parts[2], "mem": parts[3]})
    report["top_processes"] = procs

    return report


def _perfdiag_render(report: dict) -> str:
    out = []
    out.append(f"Uptime: {report['uptime']}")
    out.append(f"\nMemory:\n{report['memory']}")
    out.append("\nTop processes (by CPU):")
    for p in report["top_processes"]:
        out.append(f"  pid={p['pid']:<6} cpu={p['cpu']:>6}% mem={p['mem']:>6}%  {p['comm']}")
    if report["vmstat"] != "unavailable":
        out.append(f"\nVMSTAT:\n{report['vmstat']}")
    if report["iostat"] != "unavailable":
        out.append(f"\nIOSTAT:\n{report['iostat']}")
    return "\n".join(out)


def cmd_perfdiag(argv: list) -> int:
    """ai perfdiag [--json] — performance monitoring: load, memory, top
    processes, vmstat, iostat. Read-only."""
    json_out = "--json" in argv
    report = _perfdiag_collect()
    if json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(_perfdiag_render(report))
    return 0


# ---------------------------------------------------------------------------
# userdiag
# ---------------------------------------------------------------------------

def _userdiag_collect() -> dict:
    report: dict = {}

    # current user
    whoami_out, _, _ = _run(["whoami"])
    report["current_user"] = whoami_out.strip()

    # users
    passwd_out, _, _ = _run(["getent", "passwd"])
    users = []
    for line in passwd_out.splitlines():
        parts = line.split(":")
        if len(parts) >= 7:
            users.append({"name": parts[0], "uid": parts[2], "shell": parts[6]})
    report["users"] = users[:30]

    # sudoers
    sudo_out, _, _ = _run(["sudo", "-l", "-U", whoami_out.strip()], timeout=5)
    report["sudo_access"] = sudo_out.strip() if sudo_out else "unavailable"

    return report


def _userdiag_render(report: dict) -> str:
    out = []
    out.append(f"Current user: {report['current_user']}")
    out.append(f"\nUsers ({len(report['users'])}):")
    for u in report["users"]:
        out.append(f"  {u['name']:<20} uid={u['uid']:<6} shell={u['shell']}")
    out.append(f"\nSudo access:\n{report['sudo_access']}")
    return "\n".join(out)


def cmd_userdiag(argv: list) -> int:
    """ai userdiag [--json] — users and permissions diagnostics. Read-only."""
    json_out = "--json" in argv
    report = _userdiag_collect()
    if json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(_userdiag_render(report))
    return 0


# ---------------------------------------------------------------------------
# crontabdiag
# ---------------------------------------------------------------------------

def _crontabdiag_collect() -> dict:
    report: dict = {}

    # root crontab
    root_cron_out, root_rc, _ = _run(["crontab", "-l"], timeout=5)
    root_jobs = []
    if root_rc == 0:
        for line in root_cron_out.splitlines():
            if line.strip() and not line.strip().startswith("#"):
                root_jobs.append(line)
    report["root_crontab"] = root_jobs[:20]

    # /etc/cron.d
    cron_d_out, _, _ = _run(["ls", "-1", "/etc/cron.d"], timeout=5)
    report["cron_d_files"] = cron_d_out.splitlines() if cron_d_out else []

    return report


def _crontabdiag_render(report: dict) -> str:
    out = []
    out.append(f"Root crontab jobs: {len(report['root_crontab'])}")
    for j in report["root_crontab"]:
        out.append(f"  {j}")
    out.append(f"\n/etc/cron.d files: {len(report['cron_d_files'])}")
    for f in report["cron_d_files"]:
        out.append(f"  {f}")
    return "\n".join(out)


def cmd_crontabdiag(argv: list) -> int:
    """ai crontabdiag [--json] — cron job diagnostics. Read-only."""
    json_out = "--json" in argv
    report = _crontabdiag_collect()
    if json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(_crontabdiag_render(report))
    return 0


__all__ = [
    "cmd_sysinfo", "cmd_netdiag", "cmd_logwatch",
    "cmd_pkgdiag", "cmd_gitdiag", "cmd_servicediag",
    "cmd_perfdiag", "cmd_userdiag", "cmd_crontabdiag", "cmd_sysdiag",
]


def cmd_sysdiag(argv: list) -> int:
    """ai sysdiag [--json] — run every diagnostic and print a combined report."""
    json_out = "--json" in argv
    report = {
        "sysinfo": _sysinfo_collect(),
        "netdiag": _netdiag_collect("example.com", 443),
        "pkgdiag": _pkgdiag_collect(),
        "gitdiag": _gitdiag_collect("."),
        "servicediag": _servicediag_collect(),
        "perfdiag": _perfdiag_collect(),
        "userdiag": _userdiag_collect(),
        "crontabdiag": _crontabdiag_collect(),
    }
    if json_out:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print("===== ai sysdiag — full system diagnostic =====")
        print(_sysinfo_render(report["sysinfo"]))
        print()
        print(_netdiag_render(report["netdiag"], "example.com", 443))
        print()
        print(_pkgdiag_render(report["pkgdiag"]))
        print()
        print(_gitdiag_render(report["gitdiag"]))
        print()
        print(_servicediag_render(report["servicediag"]))
        print()
        print(_perfdiag_render(report["perfdiag"]))
        print()
        print(_userdiag_render(report["userdiag"]))
        print()
        print(_crontabdiag_render(report["crontabdiag"]))
    return 0
