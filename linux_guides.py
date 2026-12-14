"""Expert guidance for Linux tools: what they are for and what bites people.

``linux_kb`` answers "which command exists". This module answers "how does an
engineer actually use it, and what will go wrong". Entries are deliberately
short enough to inject into a model context, and detailed enough to be useful
to a human running `ai tool <name>`.
"""

from __future__ import annotations

import re

# tool -> guidance. Keys match linux_kb names where possible.
GUIDES: dict[str, dict[str, str | list[str]]] = {
    "find": {
        "when": "Locate files by name, type, time, size or permissions; also run an action on each match.",
        "gotchas": [
            "Quote the pattern ('*.log') or the shell expands it before find sees it.",
            "-mtime -7 means 'modified less than 7 days ago'; +7 means 'more than'.",
            "-exec ... + batches arguments; -exec ... \\; runs once per file.",
            "GNU find is not BSD find: -printf and -delete are not portable.",
        ],
        "safety": "Test with -print before adding -delete or -exec rm.",
        "related": ["xargs", "locate", "stat"],
        "recipe": "find /var/log -name '*.log' -mtime -7 -type f -print",
    },
    "rm": {
        "when": "Remove files and directories. There is no recycle bin and no confirmation by default.",
        "gotchas": [
            "-r removes recursively; -rf ignores missing paths and never asks, so a typo is unrecoverable.",
            "The shell expands globs before rm runs: `rm *.log` in the wrong directory is the classic accident.",
            "Use `--` before filenames that start with a dash, or they are parsed as options.",
            "You need write permission on the parent directory, not on the file itself, to unlink it.",
        ],
        "safety": "Preview the exact expansion first (ls -- ...) and prefer `rm -i` on interactive hosts. Never build rm targets from unvalidated variables or command output.",  # noqa: E501
        "related": ["find", "rsync", "shred"],
        "recipe": "rm -i -- ./old-report.txt",
    },
    "grep": {
        "when": "Search text with a regular expression; the first tool to reach for when reading logs or code.",
        "gotchas": [
            "Use grep -r on directories; a plain grep on a directory says 'is a directory'.",
            "-E enables extended regex; basic regex needs \\+ and \\| escaped.",
            "Binary files are skipped unless -a; use -I to force skipping.",
            "Exit status 1 means no match, which breaks scripts under set -e.",
        ],
        "safety": "A huge recursive grep can thrash a disk; narrow the path first.",
        "related": ["rg", "sed", "awk", "xargs"],
        "recipe": "grep -rniE 'error|failed' /var/log --include='*.log' | head -50",
    },
    "rg": {
        "when": "Fast code and text search that respects .gitignore by default.",
        "gotchas": [
            "Hidden files are ignored unless --hidden; ignored files need --no-ignore.",
            "Patterns are regex; use -F for literal strings.",
            "-g '*.py' filters files by glob.",
        ],
        "safety": "Searching a repo root with --no-ignore can include vendored secrets.",
        "related": ["grep", "find"],
        "recipe": "rg -n --hidden -g '!vendor/**' 'TODO|FIXME' src/",
    },
    "sed": {
        "when": "Stream-edit lines: substitute, delete, insert, or print a range.",
        "gotchas": [
            "-i edits in place; on BSD/macOS it needs a backup suffix (-i '').",
            "The default address is every line; use a range like '/start/,/end/'.",
            "& in the replacement means the whole match; \\1 is a capture group.",
            "GNU sed -i replaces the inode, so hard links and watches may not follow.",
        ],
        "safety": "Always preview a substitution without -i before writing it.",
        "related": ["awk", "patch", "grep"],
        "recipe": "sed -n 's/^[[:space:]]*Port \\([0-9]*\\).*/port=\\1/p' sshd_config",
    },
    "awk": {
        "when": "Field-oriented text processing and small reports; excel at columnar data.",
        "gotchas": [
            "Fields are 1-based; $0 is the whole line.",
            "-F: sets the field separator (a regex, not just one character).",
            "BEGIN/END blocks run once before/after the records.",
            "Printf gives control; print adds OFS and a newline.",
        ],
        "safety": "Awk will happily process a huge file; pipe through head while developing.",
        "related": ["cut", "sort", "sed"],
        "recipe": "awk -F: '$3 >= 1000 {print $1, $3}' /etc/passwd | sort",
    },
    "xargs": {
        "when": "Turn a stream of items into arguments for another command, often in parallel.",
        "gotchas": [
            "Always use -0 with find -print0; spaces and newlines in names otherwise break it.",
            "-P N runs up to N jobs in parallel; too high a value hurts disks.",
            "Without -r, GNU xargs runs the command once even on empty input.",
            "Use -I {} for placeholder substitution when the item belongs mid-command.",
        ],
        "safety": "Never feed untrusted filenames into a command that interprets arguments as options.",
        "related": ["find", "parallel", "tee"],
        "recipe": "find . -name '*.log' -print0 | xargs -0 -r -n1 -P4 gzip",
    },
    "df": {
        "when": "Report filesystem capacity and inode usage; first check for 'disk full'.",
        "gotchas": [
            "df reports filesystem totals, not a single directory's footprint — use du for that.",
            "A filesystem can be 100% full with free blocks reserved for root (-m in tune2fs).",
            "Check df -i too: running out of inodes looks identical to running out of space.",
            "Tmpfs and overlay filesystems appear here and can be misleading in containers.",
        ],
        "safety": "Read-only; safe to run anywhere.",
        "related": ["du", "findmnt", "ncdu", "lsof"],
        "recipe": "df -hT && df -i | tail -n +2",
    },
    "du": {
        "when": "Find which directory or file is consuming space.",
        "gotchas": [
            "du walks the tree and can be slow; scope it to a likely subdirectory.",
            "-x stays on one filesystem, which avoids crossing into mounted disks.",
            "Apparent size differs from allocated size for sparse files (du --apparent-size).",
            "Deleted-but-open files do not show up; check lsof +L1.",
        ],
        "safety": "Read-only.",
        "related": ["df", "ncdu", "lsof"],
        "recipe": "du -xh --max-depth=2 /var | sort -rh | head -20",
    },
    "lsof": {
        "when": "Find which process holds a file, directory or socket — essential before unmounting or rotating logs.",
        "gotchas": [
            "lsof -i :443 matches both TCP and UDP; add -nP to skip DNS and port-name lookups.",
            "+L1 lists deleted files still held open, a common cause of full disks.",
            "Permissions limit visibility; run as root when auditing the whole system.",
        ],
        "safety": "Read-only unless you add -k/-K to kill processes.",
        "related": ["fuser", "ss", "df"],
        "recipe": "lsof +L1 | head -20",
    },
    "ss": {
        "when": "Inspect listening ports and established connections, the modern netstat replacement.",
        "gotchas": [
            "-l shows listening sockets only; combine with -t/-u for TCP/UDP.",
            "-p needs privileges to see other users' processes.",
            "Without -n, ports are resolved to service names via /etc/services.",
            "state established filters by TCP state.",
        ],
        "safety": "Read-only.",
        "related": ["lsof", "fuser", "ip", "tcpdump"],
        "recipe": "ss -ltnp '( sport = :443 or sport = :80 )'",
    },
    "ip": {
        "when": "Inspect and configure interfaces, addresses, routes and neighbors.",
        "gotchas": [
            "ip -br addr gives the compact view; ip addr is verbose.",
            "Changes made with ip are not persistent across reboot — edit netplan/NetworkManager/ifcfg.",
            "Deleting the route you are connected through can cut off SSH; use a console or screen session.",
        ],
        "safety": "Read commands are safe; write commands can sever remote access.",
        "related": ["ss", "nmcli", "resolvectl", "ethtool"],
        "recipe": "ip -br addr && ip route && ip neigh show",
    },
    "nft": {
        "when": "Manage nftables rules across the inet, ip, ip6 and arp families: list, add and delete.",
        "gotchas": [
            "Tables and chains must exist before rules are added; `nft add table inet filter` is a separate step.",
            "Rules are ephemeral unless saved to nftables.conf and restored by the service; a reload drops them.",
            "A wrong input rule can lock out SSH — accept your source address before changing the input policy.",
            "`nft flush ruleset` removes every table on the host, including rules owned by other services.",
        ],
        "safety": "Validate with `nft -c -f ruleset.nft` and keep an out-of-band session before applying firewall changes.",  # noqa: E501
        "related": ["iptables", "ss", "ip"],
        "recipe": "nft -c -f /etc/nftables.conf && nft list ruleset | head -40",
    },
    "curl": {
        "when": "Make HTTP requests, inspect headers, download files, or debug an API.",
        "gotchas": [
            "-f turns HTTP 4xx/5xx into a non-zero exit; -sS hides the progress bar but keeps errors.",
            "-L follows redirects; without it a 301 looks like an empty answer.",
            "-I sends HEAD, which some endpoints handle differently from GET.",
            "By default curl does not fail on connection errors inside scripts unless you use -f.",
        ],
        "safety": "Credentials on the command line are visible in ps and shell history; prefer a config file or env.",
        "related": ["wget", "nc", "dig"],
        "recipe": "curl -fsSL -o /dev/null -w '%{http_code} %{time_total}s\\n' https://example.com",
    },
    "tcpdump": {
        "when": "Capture packets to prove what is (or is not) on the wire.",
        "gotchas": [
            "-n skips DNS resolution, which otherwise generates its own traffic.",
            "Capture filters use host/port/net syntax; display filters belong to Wireshark/tshark.",
            "Promiscuous mode needs privileges; switch ports only see their own traffic.",
            "-w writes a pcap that can contain secrets — handle it like a credential.",
        ],
        "safety": "Only capture on networks you own or are authorised to test.",
        "related": ["tshark", "ss", "ip"],
        "recipe": "tcpdump -ni any -c 100 'port 53 or port 443'",
    },
    "systemctl": {
        "when": "Start, stop, enable, disable and inspect systemd services and units.",
        "gotchas": [
            "start affects this boot; enable affects the next one. Use --now for both.",
            "A failed 'restart' may leave the unit in a failed state; check 'systemctl reset-failed'.",
            "--no-pager prevents status from hanging in a non-interactive shell.",
            "A unit can be Active: active (exited) while the actual daemon is dead — check the process too.",
        ],
        "safety": "Restarting services can interrupt users; do it in a maintenance window.",
        "related": ["journalctl", "systemd-analyze", "ps"],
        "recipe": "systemctl status nginx --no-pager -l && systemctl is-enabled nginx",
    },
    "journalctl": {
        "when": "Read structured systemd logs, scoped by unit, boot or time.",
        "gotchas": [
            "-f follows; combine with -u <unit> to avoid a firehose.",
            "Logs are rate-limited and may be lost on a busy host.",
            "Without persistent storage (journald Storage=persistent), logs vanish on reboot.",
            "--since accepts human dates like '1 hour ago' or '2026-01-01 10:00:00'.",
        ],
        "safety": "Read-only; --vacuum-size deletes older logs.",
        "related": ["systemctl", "logrotate", "grep"],
        "recipe": "journalctl -u nginx --since '1 hour ago' -o short-iso | tail -100",
    },
    "mount": {
        "when": "Attach a filesystem at a directory, or list what is mounted.",
        "gotchas": [
            "Mounting over a non-empty directory hides its contents until unmounted.",
            "Options like noexec/nosuid are security controls, not performance tweaks.",
            "An fstab error can prevent boot; test with 'mount -a' before rebooting.",
            "Use the UUID in fstab, not /dev/sdX, which can change order.",
        ],
        "safety": "A wrong device with mkfs or mount options can destroy data.",
        "related": ["findmnt", "umount", "blkid", "fstab"],
        "recipe": "findmnt -o TARGET,SOURCE,FSTYPE,OPTIONS -t ext4,xfs",
    },
    "fsck": {
        "when": "Check and repair a filesystem after an unclean shutdown or I/O error.",
        "gotchas": [
            "Never run fsck on a mounted filesystem (except a read-only root in rescue).",
            "-y assumes yes to every repair and can delete files; back up first.",
            "A clean fsck does not prove the disk is healthy — check smartctl.",
        ],
        "safety": "Destructive potential; require explicit user approval and a backup.",
        "related": ["smartctl", "mount", "dumpe2fs"],
        "recipe": "umount /dev/sdb1 && fsck -fy /dev/sdb1",
    },
    "mkfs": {
        "when": "Create a filesystem on a block device; destructive by design — existing data and metadata are overwritten.",  # noqa: E501
        "gotchas": [
            "Target the partition (/dev/sdb1), not the whole disk, unless you also intend to wipe the partition table.",
            "-F forces creation over an existing or mounted filesystem and skips checks; it is the usual way to erase the wrong disk.",  # noqa: E501
            "Device names are not stable across reboots; confirm with lsblk -f and the UUID before formatting.",
            "mkfs does not partition a disk — use parted/fdisk first; a filesystem on a raw disk has no partition table.",  # noqa: E501
        ],
        "safety": "Verify the device twice with lsblk and require explicit confirmation. Never format a device that is currently mounted.",  # noqa: E501
        "related": ["lsblk", "parted", "fsck", "mount"],
        "recipe": "lsblk -f /dev/sdb1  # inspect first: mkfs.ext4 -L data /dev/sdb1",
    },
    "dd": {
        "when": "Byte-exact copy, image creation and benchmark reads/writes.",
        "gotchas": [
            "if= and of= are easy to swap; a typo here destroys a disk.",
            "No progress output by default; add status=progress.",
            "A block size that is too small is slow; 4M is a reasonable starting point for disks.",
            "conv=notrunc matters when writing into an existing file.",
        ],
        "safety": "Treat as a weapon: confirm the device twice before pressing enter.",
        "related": ["rsync", "smartctl", "mkfs"],
        "recipe": "dd if=/dev/zero of=/tmp/testfile bs=1M count=256 oflag=direct status=progress",
    },
    "rsync": {
        "when": "Copy or synchronise trees locally or over SSH, transferring only differences.",
        "gotchas": [
            "A trailing slash on the source copies the directory's contents; without it copies the directory itself.",
            "--delete removes files at the destination that no longer exist at the source.",
            "-a does not preserve hard links or extended attributes unless you add -H/-X.",
            "Use --dry-run first when --delete is involved.",
        ],
        "safety": "--delete against the wrong directory is a common irreversible mistake.",
        "related": ["cp", "tar", "ssh"],
        "recipe": "rsync -av --dry-run --delete src/ dest/",
    },
    "chmod": {
        "when": "Change file and directory permission bits.",
        "gotchas": [
            "Directories need the execute bit to be traversable; 644 on a directory is unusable.",
            "Symbolic mode (u+x, g-w) is safer than overwriting all bits with a numeric mode.",
            "setuid/setgid bits (4000/2000) on executables are a security risk.",
            "ACLs can grant access that the mode bits do not show — check getfacl.",
        ],
        "safety": "chmod -R on / or /etc is catastrophic; scope it tightly.",
        "related": ["chown", "umask", "getfacl"],
        "recipe": "chmod -R u=rwX,go=rX /srv/app && chmod 600 /srv/app/.env",
    },
    "ssh": {
        "when": "Log in to a remote machine or run a single command there.",
        "gotchas": [
            "First connection prompts for host-key verification; check the fingerprint out of band.",
            "-N with -L creates a tunnel without a shell.",
            "Agent forwarding (-A) lets a compromised remote use your local keys.",
            "In a stuck session, type ~? to list ssh escape sequences and ~. to disconnect.",
        ],
        "safety": "Prefer keys with a passphrase; never copy private keys to a remote host.",
        "related": ["ssh-keygen", "scp", "nc"],
        "recipe": "ssh -o ConnectTimeout=5 -i ~/.ssh/id_ed25519 user@host 'uptime'",
    },
    "useradd": {
        "when": "Create a local account with the right home, shell and groups.",
        "gotchas": [
            "Without -m the home directory is not created.",
            "Without -s the account may get a non-login shell from /etc/default/useradd.",
            "Adding to a group needs -aG; -G alone replaces the supplementary group list.",
            "Locking an account with passwd -l and expiry with chage are different controls.",
        ],
        "safety": "Account changes are persistent and auditable; confirm the username and groups.",
        "related": ["usermod", "passwd", "id", "visudo"],
        "recipe": "useradd -m -s /bin/bash -G deploy alice && passwd alice",
    },
    "sudo": {
        "when": "Run one command with elevated privileges under an audit trail.",
        "gotchas": [
            "sudo -l lists what you may run; check before assuming you are fully root.",
            "Environment variables are sanitised by default; use sudo -E deliberately.",
            "Shell redirection happens in your shell, before sudo: 'sudo echo x > /file' still fails.",
            "Use 'sudo -u user' to drop privileges rather than escalating.",
        ],
        "safety": "Only grant the narrowest command needed; prefer a sudoers file over blanket root.",
        "related": ["visudo", "setcap", "id"],
        "recipe": "sudo -n -l | head -20",
    },
    "apt": {
        "when": "Install, remove and query packages on Debian/Ubuntu.",
        "gotchas": [
            "apt update refreshes the index; install uses the cached index and can be stale.",
            " aptitude and apt-get behave slightly differently; scripts should prefer apt-get.",
            "Held packages block upgrades; check 'apt-mark showhold'.",
            "Unattended upgrades can hold a dpkg lock; check /var/lib/dpkg/lock before retrying.",
        ],
        "safety": "Upgrades on production need a maintenance window and a rollback plan.",
        "related": ["dpkg", "dnf", "rpm"],
        "recipe": "apt update && apt install -y --no-install-recommends nginx",
    },
    "tar": {
        "when": "Create and extract archives, preserving permissions and links.",
        "gotchas": [
            "-f takes the archive name and must come last among the mode flags.",
            "A leading '/' in an archive path is stripped by GNU tar with a warning.",
            "Inspect an archive with -tf before extracting it into a live directory.",
            "Compression flag depends on the format: -z gzip, -j bzip2, -J xz, --zstd zstd.",
        ],
        "safety": "Extracting an untrusted archive can overwrite files; use a scratch directory.",
        "related": ["gzip", "xz", "rsync", "zip"],
        "recipe": "tar -tzf backup.tgz | head -20 && tar -xzf backup.tgz -C /tmp/restore",
    },
    "strace": {
        "when": "See which system calls a process makes — the answer to 'why is it hanging' or 'why permission denied'.",  # noqa: E501
        "gotchas": [
            "-f follows forks and threads; without it you miss child processes.",
            "Attaching to another user's process needs ptrace privileges.",
            "Tracing is slow; avoid it on a busy production process for long.",
            "Look at the last EACCES/ENOENT before the failure, not the whole log.",
        ],
        "safety": "Read-only observation, but it can perturb timing and leak arguments containing secrets.",
        "related": ["ltrace", "perf", "gdb", "lsof"],
        "recipe": "strace -f -e trace=file,network -o /tmp/trace.log -p 1234",
    },
    "ps": {
        "when": "Snapshot running processes, usually to find a PID, owner or CPU hog.",
        "gotchas": [
            "ps aux is BSD syntax; ps -ef is System V; both work on GNU/Linux.",
            "A process shown as <defunct> is a zombie; the parent must reap it.",
            "%CPU is an average over the process lifetime, not an instantaneous rate.",
            "Threads appear separately with -L or in /proc/<pid>/task.",
        ],
        "safety": "Read-only.",
        "related": ["top", "pstree", "kill", "pidstat"],
        "recipe": "ps -eo pid,ppid,user,%cpu,%mem,stat,comm --sort=-%cpu | head -15",
    },
    "kill": {
        "when": "Send a signal to a process; SIGTERM first, SIGKILL only as a last resort.",
        "gotchas": [
            "SIGTERM (15) lets the process clean up; SIGKILL (9) cannot be caught.",
            "A negative PID targets a whole process group.",
            "A process in uninterruptible sleep (D state) cannot be killed until the I/O returns.",
            "kill -l lists signal names.",
        ],
        "safety": "Killing PID 1 or a service under load can take down the machine.",
        "related": ["pkill", "ps", "systemctl", "fuser"],
        "recipe": "kill -TERM 1234 && sleep 2 && kill -0 1234 2>/dev/null || echo stopped",
    },
    "iw": {
        "when": "Inspect and configure wireless interfaces: scan networks, see stations and signal levels.",
        "gotchas": [
            "- scan requires the interface to be up and may need root.",
            "- results show capabilities (WPA2/3, PMF, WPS) that a plain GUI scan hides.",
            "- 'iw dev' gives the interface name; it is not always wlan0.",
            "- a passive scan does not associate with or join any network.",
        ],
        "safety": "Only analyse networks you own or are authorised to assess; scanning is passive but still observable.",  # noqa: E501
        "related": ["iwlist", "nmcli", "rfkill", "ai wifi"],
        "recipe": "iw dev && iw dev wlan0 scan | grep -E '^BSS|SSID|signal|RSN|WPA'",
    },
    "dig": {
        "when": "Query DNS directly and see the full answer, authority and additional sections.",
        "gotchas": [
            "+short prints only the answer, useful in scripts.",
            "Query a specific resolver with @8.8.8.8 to compare with the local one.",
            "A cached answer can hide propagation problems; use +trace or a fresh resolver.",
            "DNSSEC validation status appears with +dnssec and the ad flag.",
        ],
        "safety": "Read-only, but queries may be logged by the resolver.",
        "related": ["host", "nslookup", "resolvectl", "curl"],
        "recipe": "dig +short example.com A && dig +short MX example.com",
    },
    "jq": {
        "when": "Slice, filter and transform JSON from the shell.",
        "gotchas": [
            "-r removes JSON string quoting; essential for shell variables.",
            "Keys with dashes need bracket syntax: .['object-id'].",
            "jq -c produces compact single-line output for logs.",
            "Errors on malformed input can be suppressed with -e semantics via exit status.",
        ],
        "safety": "Read-only unless you write back to a file yourself.",
        "related": ["yq", "curl", "grep"],
        "recipe": "curl -s https://api.example.com/v1/items | jq -r '.items[] | [.id,.name] | @tsv'",
    },
    "lvm": {
        "when": "Manage flexible storage with physical volumes, volume groups and logical volumes.",
        "gotchas": [
            "Growing a logical volume does not grow the filesystem — follow with resize2fs or xfs_growfs.",
            "Shrinking usually requires unmounting and has to shrink the filesystem first.",
            "Snapshots are not backups; they share the same volume group and die with it.",
        ],
        "safety": "Reduction operations can destroy data; require explicit approval and a backup.",
        "related": ["pvs", "vgs", "lvs", "lvcreate"],
        "recipe": "lvextend -L +10G /dev/vg0/data && resize2fs /dev/vg0/data",
    },
    "cryptsetup": {
        "when": "Create and open LUKS encrypted volumes: luksFormat, open, close and status.",
        "gotchas": [
            "luksFormat destroys all data on the device; there is no undo without a header backup.",
            "A forgotten passphrase means the data is gone — no recovery tool can replace it.",
            "Back up the LUKS header separately: a damaged header makes the volume unreadable even with the right passphrase.",  # noqa: E501
            "An open mapping is a /dev/mapper device; formatting the mapping instead of the filesystem layer destroys the data.",  # noqa: E501
        ],
        "safety": "Confirm the device and key slot before luksFormat or luksAddKey; store the recovery key offline and test unlock before use.",  # noqa: E501
        "related": ["lvm", "lsblk", "mkfs", "mount"],
        "recipe": "cryptsetup status data && cryptsetup luksDump /dev/sdb1 | head -20",
    },
}

# Task-level playbooks: the order an engineer actually works in.
PLAYBOOKS: dict[str, list[str]] = {
    "disk full": [
        "df -hT and df -i to distinguish capacity from inode exhaustion.",
        "du -xh --max-depth=2 /var | sort -rh | head to locate the largest directory.",
        "lsof +L1 for deleted files still held open by a process.",
        "journalctl --disk-usage and logrotate as the usual causes.",
        "Only then delete or rotate — confirm what will be removed.",
    ],
    "service down": [
        "systemctl status <unit> --no-pager -l to read the failure.",
        "journalctl -u <unit> --since '1 hour ago' for the timeline.",
        "ss -ltnp to confirm the port is really not listening.",
        "systemctl restart <unit>, then verify with a real request, not just 'active'.",
    ],
    "port in use": [
        "ss -ltnp '( sport = :PORT )' to find the listener.",
        "lsof -i :PORT or fuser -n tcp PORT as a cross-check.",
        "Identify the owning unit with systemctl status or /proc/<pid>/cgroup.",
        "Change the configuration or stop the service deliberately — do not kill blindly.",
    ],
    "permission denied": [
        "id to see your uid and groups.",
        "ls -ld on each path component; a missing execute bit on any parent blocks access.",
        "getfacl for ACLs that mode bits do not show.",
        "getenforce / ausearch on SELinux systems for denials.",
    ],
    "slow host": [
        "uptime and vmstat 1 5 for load and swap.",
        "ps --sort=-%cpu and pidstat -u/-d to identify the offender.",
        "iostat -xmd 1 to see if storage is saturated (high await).",
        "perf top only if CPU, not I/O, is the bottleneck.",
    ],
    "network unreachable": [
        "ip -br addr and ip route for local configuration.",
        "ping -c 4 the gateway, then a public address, then a hostname.",
        "dig +short to separate DNS from routing.",
        "traceroute or mtr to find where packets stop.",
        "resolvectl status and ethtool for resolver and link details.",
    ],
    "no sound / wifi": [
        "rfkill list for a soft or hard block.",
        "iw dev to confirm the interface exists.",
        "nmcli -f SSID,SIGNAL,SECURITY dev wifi list for visible networks.",
        "Only assess networks you are authorised to test — see `ai wifi`.",
    ],
}


def guide(name: str) -> dict[str, str | list[str]] | None:
    key = name.strip().lower().split()[0]
    return GUIDES.get(key)


def format_guide(name: str) -> str:
    """Render one tool's guidance as text."""
    data = guide(name)
    if not data:
        return f"No expert guide for '{name}'. Try `ai tools {name}` to search the catalogue."
    lines = [f"# {name}", "", f"Use when: {data['when']}", "", "Gotchas:"]
    lines.extend(f"  - {item}" for item in data["gotchas"])
    lines.append("")
    lines.append(f"Safety: {data['safety']}")
    lines.append(f"Example: {data['recipe']}")
    if data["related"]:
        lines.append("Related: " + ", ".join(data["related"]))
    return "\n".join(lines)


def search(query: str) -> list[str]:
    """Rank guides by how many query tokens appear in their guidance."""
    tokens = [t for t in re.findall(r"[a-z0-9_.-]+", query.lower()) if len(t) >= 2]
    if not tokens:
        return sorted(GUIDES)
    scored = []
    for name, data in GUIDES.items():
        haystack = f"{name} {data['when']} {' '.join(data['gotchas'])}".lower()
        score = sum(3 if token == name else 1 for token in tokens if token in haystack)
        if score:
            scored.append((score, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [name for _score, name in scored]


def format_search(query: str) -> str:
    names = search(query)
    if not names:
        return f"No guides match '{query}'."
    return "\n".join(f"  {name}" for name in names)


def playbook(task: str) -> tuple[str, list[str]] | None:
    text = task.lower()
    for key, steps in PLAYBOOKS.items():
        words = re.findall(r"[a-z0-9]+", key)
        if key in text or (words and all(word in text for word in words)):
            return key, steps
    return None


def format_playbook(task: str) -> str:
    found = playbook(task)
    if not found:
        return ""
    key, steps = found
    lines = [f"[Expert playbook: {key}]"]
    lines.extend(f"  {i}. {step}" for i, step in enumerate(steps, 1))
    return "\n".join(lines)


def guides_for_task(task: str, top_n: int = 2) -> str:
    """Small context block with the most relevant guidance for an agent."""
    names = search(task)
    if not names:
        return format_playbook(task)
    picked = names[:top_n]
    play = format_playbook(task)
    lines = [f"[Expert tool guidance for: {task}]"]
    for name in picked:
        data = GUIDES[name]
        lines.append(
            f"- {name}: {data['when']} Gotchas: {'; '.join(data['gotchas'][:2])}. "
            f"Safety: {data['safety']}"
        )
    if play:
        lines.append(play)
    return "\n".join(lines)


__all__ = [
    "GUIDES", "PLAYBOOKS", "guide", "format_guide", "search",
    "format_search", "playbook", "format_playbook", "guides_for_task",
]
