"""Curated Linux command knowledge base with lightweight retrieval.

Instead of relying only on model memory, relevant command entries are
injected into the agent context based on the task keywords. This keeps the
prompt small (important on CPU) while giving the model precise, verified
knowledge of Linux tools.
"""

from collections import OrderedDict
from typing import cast

# name, category, purpose, common flags, example, tags
CommandEntry = tuple[str, str, str, str, str, str]

COMMANDS: list[CommandEntry] = [
    # --- files & directories ---
    ("ls", "files", "list directory contents", "-la, -lh, -R, -t", "ls -lah /var/log", "list dir folder files"),
    ("cd", "files", "change working directory", "- , ~", "cd /etc", "navigate folder directory"),
    ("pwd", "files", "print working directory", "-P", "pwd", "current path location"),
    ("find", "files", "search files by name/type/time/size", "-name, -type, -mtime, -size, -exec",
     "find /var -name '*.log' -mtime -7", "search locate files"),
    ("locate", "files", "find files via prebuilt index", "-i", "locate nginx.conf", "search file index"),
    ("cp", "files", "copy files/directories", "-r, -p, -a, -v", "cp -a src/ dst/", "copy files"),
    ("mv", "files", "move or rename", "-v, -n", "mv old.txt new.txt", "rename move files"),
    ("rm", "files", "remove files/directories", "-r, -f, -i", "rm -rf /tmp/build", "delete remove files"),
    ("mkdir", "files", "create directories", "-p, -v", "mkdir -p /srv/app/logs", "create folder dir"),
    ("touch", "files", "create empty file or update timestamp", "-a, -m", "touch app.log", "create file timestamp"),
    ("ln", "files", "create hard/symbolic links", "-s, -f", "ln -s /opt/app /usr/local/app", "symlink link"),
    ("tree", "files", "show directory tree", "-L, -a", "tree -L 2 /etc", "directory structure tree"),
    ("stat", "files", "show file metadata", "-c, -f", "stat -c '%n %s %y' file", "file info metadata inode"),

    # --- text processing ---
    ("grep", "text", "search text with regex", "-i, -r, -v, -E, -n, -c",
     "grep -rni 'error' /var/log", "search find pattern text regex"),
    ("sed", "text", "stream text editor", "-i, -n, -e", "sed -i 's/foo/bar/g' file", "replace substitute edit text"),
    ("awk", "text", "pattern scanning and reporting", "-F, -v",
     "awk -F: '{print $1}' /etc/passwd", "parse columns field text csv"),
    ("cut", "text", "cut fields from lines", "-d, -f", "cut -d: -f1 /etc/passwd", "columns fields delimit"),
    ("sort", "text", "sort lines", "-n, -r, -u, -k", "sort -nr numbers.txt", "order sort lines"),
    ("uniq", "text", "report/filter duplicate lines", "-c, -d, -u", "sort f | uniq -c", "duplicates count"),
    ("head", "text", "first lines of file", "-n", "head -n 20 app.log", "first lines top"),
    ("tail", "text", "last lines, follow log", "-n, -f", "tail -f /var/log/syslog", "last lines follow log"),
    ("wc", "text", "count lines/words/bytes", "-l, -w, -c", "wc -l access.log", "count lines words"),
    ("tr", "text", "translate/delete characters", "-d, -s", "tr '[:upper:]' '[:lower:]'", "translate chars case"),
    ("paste", "text", "merge lines side by side", "-d", "paste a.txt b.txt", "merge join columns"),
    ("diff", "text", "compare files line by line", "-u, -r", "diff -u old new", "compare difference patch"),
    ("jq", "text", "query JSON from shell", "-r, '.field'", "jq -r '.name' data.json", "json parse query"),

    # --- processes & jobs ---
    ("ps", "process", "list running processes", "aux, -ef, -o", "ps aux --sort=-%cpu | head", "processes list running"),
    ("top", "process", "interactive process monitor", "-b, -n", "top -bn1 | head", "cpu monitor processes"),
    ("htop", "process", "enhanced interactive monitor", "-p", "htop", "cpu monitor processes"),
    ("kill", "process", "send signal to process", "-9, -15, -l", "kill -9 1234", "terminate stop process signal"),
    ("pkill", "process", "kill by name", "-f, -9", "pkill -f nginx", "kill process name"),
    ("killall", "process", "kill all by name", "-9", "killall nginx", "kill processes name"),
    ("jobs", "process", "list shell jobs", "-l", "jobs -l", "background jobs"),
    ("nice", "process", "set process priority", "-n", "nice -n 10 cmd", "priority cpu nice"),
    ("timeout", "process", "run with time limit", "-s, -k", "timeout 30 curl url", "time limit command"),
    ("watch", "process", "run command repeatedly", "-n", "watch -n 2 df -h", "repeat monitor"),

    # --- disk & filesystem ---
    ("df", "disk", "filesystem disk usage", "-h, -T, -i", "df -hT", "disk space free usage"),
    ("du", "disk", "directory space usage", "-h, -s, -a, -d", "du -sh /var/* | sort -rh", "folder size usage"),
    ("lsblk", "disk", "list block devices", "-f, -o", "lsblk -f", "disks partitions devices"),
    ("fdisk", "disk", "partition table editor", "-l", "fdisk -l /dev/sda", "partition disk table"),
    ("mount", "disk", "mount filesystems", "-t, -o", "mount -t ext4 /dev/sdb1 /mnt", "mount disk filesystem"),
    ("umount", "disk", "unmount filesystem", "-f, -l", "umount /mnt", "unmount disk"),
    ("findmnt", "disk", "list mounted filesystems", "-t, -o", "findmnt -t ext4", "mounted mounts list"),
    ("blkid", "disk", "show block device attributes", "-o", "blkid /dev/sda1", "uuid filesystem label"),
    ("dd", "disk", "copy/convert raw data", "if=, of=, bs=",
     "dd if=/dev/zero of=file bs=1M count=100", "raw copy image disk"),

    # --- network ---
    ("ip", "network", "show/manage interfaces, routes", "addr, route, link", "ip addr show", "ip address interface route"),  # noqa: E501
    ("ss", "network", "list sockets/connections", "-tulpn", "ss -tulpn", "ports listening connections sockets"),
    ("curl", "network", "transfer data over HTTP", "-I, -L, -o, -X",
     "curl -I https://example.com", "http request download api"),
    ("wget", "network", "download files", "-O, -c, -q", "wget -O out.zip url", "download file http"),
    ("ping", "network", "test connectivity", "-c", "ping -c 4 8.8.8.8", "network test reachability"),
    ("dig", "network", "query DNS", "+short, @server", "dig +short google.com", "dns lookup domain"),
    ("nslookup", "network", "query DNS interactive", "-type", "nslookup google.com", "dns resolve domain"),
    ("traceroute", "network", "trace network path", "-n", "traceroute google.com", "network path route hops"),
    ("tcpdump", "network", "capture network packets", "-i, -nn, -c", "tcpdump -i eth0 -c 100", "packet capture sniff"),
    ("ethtool", "network", "query NIC settings", "-s", "ethtool eth0", "nic interface speed duplex"),
    ("nc", "network", "read/write over network", "-l, -z", "nc -zv host 80", "netcat port test"),

    # --- permissions & users ---
    ("chmod", "perm", "change file permissions", "-R, 755, 644", "chmod 755 script.sh", "permissions mode rwx"),
    ("chown", "perm", "change file owner/group", "-R", "chown -R user:group /srv/app", "owner group permissions"),
    ("umask", "perm", "set default file mode mask", "-S", "umask 022", "default permissions mask"),
    ("sudo", "perm", "run as another user (root)", "-u, -i", "sudo systemctl restart nginx", "root privilege admin"),
    ("su", "perm", "switch user", "- , -c", "su - postgres -c 'psql'", "switch user login"),
    ("id", "perm", "show user/group identities", "-u, -G", "id appuser", "uid gid groups user"),
    ("passwd", "perm", "change user password", "-l, -u", "passwd appuser", "password user"),
    ("useradd", "perm", "create user account", "-m, -s, -G", "useradd -m -s /bin/bash app", "add create user account"),
    ("usermod", "perm", "modify user account", "-aG, -s", "usermod -aG docker app", "modify user group"),

    # --- systemd & logs ---
    ("systemctl", "systemd", "control systemd services", "status, start, stop, restart, enable, --now",
     "systemctl restart nginx", "service daemon start stop enable"),
    ("journalctl", "systemd", "query systemd journal", "-u, -f, --since, -n", "journalctl -u nginx -f", "logs service journal"),  # noqa: E501
    ("service", "systemd", "legacy service control", "start, status", "service nginx status", "service init legacy"),
    ("logrotate", "systemd", "rotate and compress logs", "-d, -f",
     "logrotate -f /etc/logrotate.d/app", "logs rotate compress"),
    ("timedatectl", "systemd", "query system time", "status, set-timezone", "timedatectl status", "time timezone date"),

    # --- packages ---
    ("apt", "package", "Debian/Ubuntu package manager", "install, update, upgrade, remove, search",
     "apt install -y curl", "install package deb ubuntu"),
    ("dpkg", "package", "install/query .deb packages", "-i, -l, -L, -s", "dpkg -l | grep nginx", "deb package query"),
    ("dnf", "package", "Fedora/RHEL package manager", "install, update, remove",
     "dnf install -y vim", "install package rpm fedora"),
    ("yum", "package", "legacy RHEL package manager", "install, update", "yum install vim", "install package rpm"),
    ("pacman", "package", "Arch package manager", "-S, -Q, -R", "pacman -S vim", "install package arch"),
    ("apk", "package", "Alpine package manager", "add, update, del", "apk add curl", "install package alpine"),

    # --- compression & backup ---
    ("tar", "archive", "create/extract tarballs", "-czf, -xzf, -tf",
     "tar czf backup.tgz /srv/app", "archive compress backup tgz"),
    ("gzip", "archive", "compress files", "-d, -k", "gzip -k file.log", "compress gzip"),
    ("zstd", "archive", "fast compression", "-d, -k", "zstd file", "compress zstd fast"),
    ("zip", "archive", "create/extract zip", "-r, -q", "zip -r out.zip dir/", "archive zip compress"),
    ("rsync", "archive", "sync files locally/remotely", "-a, -v, -z, --delete",
     "rsync -avz src/ host:/dst/", "sync backup copy remote"),
    ("scp", "archive", "copy over SSH", "-r, -P", "scp file host:/tmp/", "copy remote ssh"),

    # --- debugging & performance ---
    ("strace", "debug", "trace syscalls/signals", "-f, -p, -e", "strace -f -p 1234", "syscall trace debug"),
    ("ltrace", "debug", "trace library calls", "-p", "ltrace -p 1234", "library calls trace debug"),
    ("perf", "debug", "performance analysis", "top, record, report", "perf top", "performance cpu profile"),
    ("vmstat", "debug", "virtual memory statistics", "1", "vmstat 1 5", "memory swap cpu stats"),
    ("iostat", "debug", "CPU/device I/O statistics", "-x, 1", "iostat -x 1", "disk io stats performance"),
    ("sar", "debug", "system activity reporter", "-u, -r, 1", "sar -u 1 3", "historical stats performance"),
    ("free", "debug", "memory usage", "-h, -m", "free -h", "ram memory usage"),
    ("dmesg", "debug", "kernel ring buffer messages", "-T, -w", "dmesg -T | tail -50", "kernel messages boot errors"),

    # --- kernel & system ---
    ("uname", "system", "show kernel/system info", "-a, -r, -m", "uname -a", "kernel version arch system"),
    ("sysctl", "system", "read/write kernel parameters", "-a, -w", "sysctl -a | grep vm", "kernel tunables parameters"),
    ("lsmod", "system", "list loaded kernel modules", "", "lsmod", "kernel modules loaded"),
    ("modprobe", "system", "load/unload kernel modules", "-r", "modprobe zram", "load kernel module"),
    ("udevadm", "system", "query udev device events", "info, monitor", "udevadm info /dev/sda", "devices udev hardware"),  # noqa: E501
    ("hostnamectl", "system", "query system hostname", "status, set-hostname", "hostnamectl status", "hostname system info"),  # noqa: E501

    # --- containers & virtualization ---
    ("docker", "container", "manage Docker containers", "ps, run, exec, logs", "docker ps -a", "container docker images"),  # noqa: E501
    ("podman", "container", "manage OCI containers rootless", "ps, run, exec", "podman ps -a", "container podman rootless"),  # noqa: E501
    ("chroot", "container", "change root directory", "", "chroot /mnt/sysroot /bin/bash", "jail isolate root fs"),
    ("qemu-system", "container", "run virtual machines", "-m, -hda",
     "qemu-system-x86_64 -m 2G img.qcow2", "vm virtualization qemu"),

    # --- shell utilities ---
    ("bash", "shell", "GNU Bourne shell", "-c, -x", "bash -c 'echo hi'", "shell script execute"),
    ("xargs", "shell", "build command lines from stdin", "-n, -P, -I",
     "find . -name '*.log' | xargs rm", "batch arguments pipeline"),
    ("tee", "shell", "write to file and stdout", "-a", "cmd | tee out.log", "output both log file"),
    ("env", "shell", "run with modified environment", "-i", "env VAR=1 cmd", "environment variables"),
    ("which", "shell", "locate command binary", "-a", "which python3", "find executable path"),
    ("type", "shell", "describe command type", "-a", "type ls", "builtin alias function"),
    ("history", "shell", "show shell command history", "-c", "history | tail -20", "commands history"),
    ("alias", "shell", "define shell aliases", "-p", "alias ll='ls -la'", "shortcut alias"),
    ("date", "shell", "show/set date and time", "+FORMAT, -u", "date +%F_%T", "time date timestamp"),
    ("uptime", "shell", "show system uptime/load", "-p", "uptime", "uptime load average"),
]

# The extended catalogue is merged here so callers keep one API. Duplicate
# names are dropped rather than overriding the original curated entry.
try:
    from linux_kb_extra import EXTRA_COMMANDS as _EXTRA_COMMANDS
except ImportError:  # pragma: no cover - the extra file ships with the package
    _EXTRA_COMMANDS = []
_seen = {entry[0] for entry in COMMANDS}
COMMANDS += [entry for entry in _EXTRA_COMMANDS if entry[0] not in _seen]

CATEGORY_LABELS = {
    "files": "Files & directories",
    "text": "Text processing",
    "process": "Processes & jobs",
    "disk": "Disks & filesystems",
    "network": "Networking",
    "perm": "Permissions & users",
    "systemd": "Services & logs",
    "package": "Package managers",
    "archive": "Archives & backup",
    "debug": "Debugging & performance",
    "system": "Kernel & system",
    "container": "Containers & VMs",
    "shell": "Shell utilities",
    "wifi": "Wireless & RF",
    "security": "Security & crypto",
}


def _score(entry: CommandEntry, tokens: list[str]) -> int:
    name, category, purpose, _flags, _example, tags = entry
    haystack = f"{name} {category} {purpose} {tags}".lower()
    score = 0
    for token in tokens:
        if len(token) < 2:
            continue
        if token == name.lower():
            score += 12
        elif token in haystack:
            score += 3
        elif token in name.lower():
            score += 6
    return score


def retrieve_relevant(task: str, top_n: int = 10) -> list[CommandEntry]:
    """Return the most relevant command entries for a task."""
    import re
    tokens = re.findall(r"[a-z0-9_.-]+", task.lower())
    scored = [(_score(e, tokens), i, e) for i, e in enumerate(COMMANDS)]
    scored = [item for item in scored if item[0] > 0]
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [entry for _score_, _idx, entry in scored[:top_n]]


def format_kb_context(task: str, top_n: int = 10) -> str:
    """Format retrieved entries as a compact context block."""
    entries = retrieve_relevant(task, top_n)
    if not entries:
        return ""
    groups: OrderedDict[str, list[str]] = OrderedDict()
    for name, category, purpose, flags, example, _tags in entries:
        groups.setdefault(category, []).append(
            f"- {name}: {purpose}; flags: {flags}; e.g. {example}"
        )
    lines = ["[Linux command reference relevant to this task]"]
    for category, items in groups.items():
        lines.append(f"{CATEGORY_LABELS.get(category, category)}:")
        lines.extend(items)
    return "\n".join(lines)


def all_categories() -> str:
    return ", ".join(CATEGORY_LABELS.values())


def command_count() -> int:
    return len(COMMANDS)


def _fetch_help(name: str) -> tuple[str, bool]:
    """Return (first lines of `name --help`, is-it-installed-here).

    Split out from build_help_index so the same call can run in a thread.
    Checking the PATH first is what keeps a build on a minimal container from
    spending five seconds per missing binary waiting for a shell to fail.
    """
    import shutil
    import subprocess

    if shutil.which(name) is None:
        return "", False
    try:
        out = subprocess.run(
            f"{name} --help 2>&1 | head -25",
            shell=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
        return (out.stdout or out.stderr).strip(), True
    except Exception:  # noqa: BLE001
        return "", True


def build_help_index(path: str, workers: int = 8) -> str:
    """Fetch `--help` for every catalogued command and cache it locally.

    This makes tool documentation available offline and avoids repeated
    `man` invocations during agent runs.

    The fetches run in a small thread pool: each one is a subprocess that
    mostly waits on the kernel, so 230 of them sequentially took long enough
    to make an install-time build feel hung. Results are written in catalogue
    order so the file stays stable across runs.
    """
    import json
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path

    names = [entry[0] for entry in COMMANDS]
    # One slow command must not stall the rest, but keep the pool small enough
    # that a laptop is not swamped by 230 concurrent processes.
    with ThreadPoolExecutor(max_workers=max(1, min(workers, 16))) as pool:
        fetched = list(pool.map(_fetch_help, names))

    index = {}
    for (name, category, purpose, flags, example, _tags), (text, installed) in zip(COMMANDS, fetched):
        if not installed:
            help_text = f"(not installed on this machine; `man {name}` covers it once it is)"
        else:
            help_text = text or f"(no --help available; use `man {name}`)"
        index[name] = {
            "category": category,
            "purpose": purpose,
            "flags": flags,
            "example": example,
            "installed": installed,
            "help": help_text,
        }
    target = Path(path).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    return str(target)


def index_counts(index: dict[str, dict[str, object]]) -> tuple[int, int]:
    """(installed here, catalogued) for a built index.

    The index lists every catalogued command, but only the ones present in PATH
    can carry real `--help` text. Saying how many are actually installed keeps
    "why is this help empty?" from looking like a bug.
    """
    installed = sum(1 for entry in index.values() if entry.get("installed"))
    return installed, len(index)


def load_help_index(path: str) -> dict[str, dict[str, object]]:
    import json
    from pathlib import Path
    target = Path(path).expanduser()
    if not target.exists():
        return {}
    try:
        return cast("dict[str, dict[str, object]]", json.loads(target.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}
