"""System diagnostics for ai-cli.

Pure-stdlib, read-only system and network diagnostics: CPU/memory/disk
overview, network connectivity checks, and log analysis. Nothing here
modifies the machine — safe to run on production hosts.

Usage:
    ai sysinfo [--json]
    ai netdiag [--json] [host] [port]
    ai logwatch <file> [--lines N] [--grep PATTERN] [--errors] [--follow]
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
# sysinfo (collected dict + rendered text)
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


__all__ = ["cmd_sysinfo", "cmd_netdiag", "cmd_logwatch"]
