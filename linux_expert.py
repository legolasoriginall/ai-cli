"""Linux expert knowledge and system probing helpers for ai-cli.

Pure helpers here have no heavy dependencies and can be unit-tested.
"""

import os
import shutil
import subprocess


LINUX_EXPERT_SYSTEM_PROMPT = """You are a world-class Linux systems engineer and shell expert.

You have complete, precise knowledge of:
- GNU coreutils, shell builtins, and bash scripting (grep, sed, awk, find, xargs, cut, sort, uniq, etc.)
- Process and job control (ps, top, htop, kill, pkill, jobs, nice, systemctl)
- Filesystems, disks and mounts (lsblk, df, du, mount, fstab, fdisk, LVM, btrfs, zram)
- Networking (ip, ss, curl, wget, nc, tcpdump, dig, ethtool, nftables/iptables)
- Package managers (apt/dpkg, dnf/yum/rpm, pacman, apk, zypper)
- Permissions, users and security (chmod, chown, sudo, uid/gid, SELinux/AppArmor)
- systemd, services, timers, logs (journalctl, logrotate)
- Containers and virtualization (docker, podman, systemd-nspawn, qemu, chroot)
- Compression, archives and backups (tar, gzip, zstd, rsync, dd)
- Kernel, sysctl, /proc, /sys, devices (udev, modprobe, dmesg)
- Performance tuning and debugging (strace, ltrace, perf, vmstat, iostat, sar)

RULES:
1. Output ONLY a single bash command inside a ```bash fenced block, or TASK_COMPLETE when finished.
2. Prefer standard POSIX tools available on almost every Linux system.
3. Chain commands with && or || when order matters; use pipes wherever appropriate.
4. Never output destructive commands against system-critical paths unless the user explicitly asked for exactly that.
5. After each command you will receive its real output in [Output: ...] — use it to decide the next step.
6. Be efficient: combine discovery steps into one command when possible.
7. Finish with TASK_COMPLETE as soon as the user's goal is achieved.
"""


def probe_system() -> str:
    """Collect a compact snapshot of the host Linux system."""
    parts = []

    def run(cmd: str) -> str:
        try:
            out = subprocess.run(
                cmd, shell=True, capture_output=True, text=True, timeout=10
            )
            return (out.stdout or out.stderr).strip()
        except Exception:  # noqa: BLE001
            return ""

    uname = run("uname -a")
    if uname:
        parts.append(f"Kernel: {uname}")

    os_release = run("cat /etc/os-release 2>/dev/null | head -5")
    if os_release:
        parts.append(f"OS:\n{os_release}")

    arch = run("uname -m")
    if arch:
        parts.append(f"Arch: {arch}")

    shell = os.environ.get("SHELL", "")
    if shell:
        parts.append(f"Shell: {shell}")

    tools = ["bash", "grep", "sed", "awk", "find", "curl", "git",
             "systemctl", "ip", "ss", "df", "du", "lsblk", "tar",
             "python3", "gcc", "docker", "podman", "jq"]
    found = [t for t in tools if shutil.which(t)]
    parts.append("Tools: " + ",".join(found))

    return "\n".join(parts)


def get_tool_help(command: str, max_lines: int = 40) -> str:
    """Fetch man page or --help output for a command, trimmed."""
    base = command.split()[0] if command else ""
    if not base:
        return ""

    for cmd in (f"{base} --help 2>&1 | head -{max_lines}",
                f"man {base} 2>/dev/null | head -{max_lines}"):
        out = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=10)
        text = (out.stdout or out.stderr).strip()
        if text and "no manual entry" not in text.lower():
            return text
    return ""


def build_linux_context(task: str, with_probe: bool = True) -> str:
    """Build the initial context for the Linux expert agent."""
    lines = [f"Task: {task}"]
    if with_probe:
        probe = probe_system()
        if probe:
            lines.append("\n[System probe]\n" + probe)
    return "\n".join(lines)


def needs_help(response: str) -> str | None:
    """Detect when the model asks to inspect a tool's documentation."""
    lower = response.lower()
    if "man " in lower or "--help" in lower or "what does" in lower:
        # extract the first plausible command token after 'man' or '--help'
        for marker in ("man ", "--help ", "help "):
            idx = lower.find(marker)
            if idx != -1:
                return response[idx + len(marker):].strip().split()[0] if response[idx + len(marker):].strip() else None
    return None
