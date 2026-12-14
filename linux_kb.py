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

# Extended catalogue merged in (formerly linux_kb_extra.EXTRA_COMMANDS).
# Duplicate names are dropped rather than overriding the original curated entry.
_seen = {entry[0] for entry in COMMANDS}
COMMANDS += [entry for entry in [
    ("rsync", "files", "copy/sync files efficiently, locally or over ssh", "-a, -v, --delete, -e, --partial",
     "rsync -av --delete src/ host:/srv/", "sync mirror backup remote copy"),
    ("install", "files", "copy a file and set mode/owner in one step", "-m, -o, -g, -d",
     "install -m 600 app.env /etc/app/env", "copy permissions mode owner"),
    ("mktemp", "files", "create a unique temporary file or directory",
     "-d, -t", "tmp=$(mktemp -d)", "temporary safe scratch"),
    ("realpath", "files", "resolve a path to its canonical absolute form",
     "-e, -m", "realpath /etc/../etc/passwd", "resolve symlink absolute path"),
    ("basename", "files", "strip directory and suffix from a path",
     "-s", "basename /var/log/syslog .1", "filename path suffix"),
    ("dirname", "files", "print the directory part of a path", "",
     "dirname /etc/nginx/nginx.conf", "parent path directory"),
    ("shred", "files", "overwrite a file before deleting it", "-u, -n, -v", "shred -u secret.key", "secure erase wipe file"),  # noqa: E501
    ("sync", "files", "flush filesystem buffers to disk", "-f", "sync", "flush write cache fsync"),
    ("truncate", "files", "shrink or extend a file to a given size", "-s", "truncate -s 1G disk.img", "resize file sparse"),  # noqa: E501
    ("findmnt", "files", "list mounted filesystems from /proc/self/mountinfo",
     "-t, -o, -R", "findmnt -t ext4", "mounted filesystem mount table"),
    ("ncdu", "files", "interactive disk usage browser", "-x", "ncdu -x /var", "disk usage interactive largest folders"),

    ("rg", "text", "fast recursive regex search, respects .gitignore",
     "-i, -n, -l, -C", "rg -n 'TODO|FIXME' src/", "search ripgrep fast code"),
    ("xargs", "text", "build and run commands from standard input", "-n, -P, -0, -I",
     "find . -name '*.log' -print0 | xargs -0 -P4 gzip", "parallel batch arguments stdin"),
    ("tee", "text", "write to a file and standard output at once",
     "-a", "make 2>&1 | tee build.log", "log output both stdout file"),
    ("comm", "text", "compare two sorted files line by line", "-12, -3",
     "comm -23 a.sorted b.sorted", "set difference sorted lines"),
    ("join", "text", "join lines from two sorted files on a key", "-t, -1, -2",
     "join -t, users.csv orders.csv", "merge relational sorted key"),
    ("seq", "text", "generate a sequence of numbers", "-s, -w", "seq -w 1 100", "numbers range loop"),
    ("nl", "text", "number lines of a file", "-b, -w", "nl -ba script.sh", "line numbers listing"),
    ("rev", "text", "reverse characters on each line", "", "echo abc | rev", "reverse string line"),
    ("column", "text", "format output into aligned columns", "-t, -s", "mount | column -t", "align table pretty print"),
    ("iconv", "text", "convert text between character encodings", "-f, -t",
     "iconv -f latin1 -t utf-8 old.txt > new.txt", "encoding charset convert utf8"),
    ("strings", "text", "print printable strings from a binary", "-n, -a",
     "strings -n 8 core.dump | head", "binary forensics dump text"),
    ("hexdump", "text", "display a file in hexadecimal and ASCII",
     "-C, -n", "hexdump -C -n 64 file.bin", "hex bytes inspect binary"),
    ("od", "text", "dump a file in octal/hex/decimal", "-A, -t, -c", "od -An -tx1 file.bin", "octal hex bytes inspect"),
    ("base64", "text", "encode/decode base64", "-d, -w", "base64 -w0 cert.pem", "encode decode binary text"),
    ("sha256sum", "security", "compute and verify SHA-256 checksums",
     "-c, -b", "sha256sum -c SUMS", "hash integrity verify download"),
    ("patch", "text", "apply a unified diff to files", "-p, -R, --dry-run", "patch -p1 < fix.diff", "apply diff reverse patch"),  # noqa: E501
    ("yq", "text", "query and edit YAML/JSON from the shell", "-r, eval",
     "yq '.spec.replicas' deploy.yaml", "yaml json parse query"),
    ("sponge", "text", "absorb all input before writing, for in-place pipelines",
     "", "grep -v old f | sponge f", "soak stdin in-place pipeline"),

    ("pstree", "process", "show processes as a tree", "-p, -a", "pstree -pa 1", "process hierarchy parent child"),
    ("pidstat", "debug", "per-process CPU, memory and I/O statistics",
     "-u, -r, -d, -p", "pidstat -u -p 1234 1", "process cpu io sampling"),
    ("nohup", "process", "run a command immune to hangup", "",
     "nohup longjob.sh >/tmp/job.log 2>&1 &", "background detach persist"),
    ("disown", "process", "remove a job from the shell's job table",
     "-h, -a", "disown -h %1", "background detach shell job"),
    ("ulimit", "process", "control shell resource limits", "-n, -u, -v, -c", "ulimit -n 65535", "open files limit resources"),  # noqa: E501
    ("taskset", "process", "pin a process to specific CPUs", "-c, -p", "taskset -c 0,1 ./worker", "cpu affinity pin core"),  # noqa: E501
    ("btop", "process", "modern interactive resource monitor", "", "btop", "monitor cpu memory network"),
    ("glances", "process", "cross-platform system monitor", "-t, -s", "glances -t 2", "monitor overview resources"),
    ("time", "process", "measure wall, user and system time of a command",
     "-p", "/usr/bin/time -p sleep 1", "benchmark timing wall clock"),

    ("blkid", "disk", "show block device attributes and UUIDs",
     "-o, -s", "blkid /dev/sdb1", "uuid filesystem label device"),
    ("parted", "disk", "manipulate GPT and MSDOS partition tables", "-l, -s", "parted -l", "partition gpt table resize"),  # noqa: E501
    ("mkfs", "disk", "create a filesystem on a device", "-t, -F", "mkfs -t ext4 /dev/sdb1", "format filesystem create"),
    ("fsck", "disk", "check and repair a filesystem", "-y, -f, -t",
     "fsck -fy /dev/sdb1", "repair filesystem check consistency"),
    ("tune2fs", "disk", "adjust ext2/3/4 filesystem parameters", "-L, -m, -i",
     "tune2fs -L data /dev/sdb1", "ext filesystem label reserved"),
    ("btrfs", "disk", "manage Btrfs filesystems and subvolumes", "subvolume, filesystem",
     "btrfs subvolume list /mnt", "snapshot subvolume raid filesystem"),
    ("zpool", "disk", "manage ZFS storage pools", "status, list, scrub", "zpool status", "zfs pool health raid"),
    ("lvs", "disk", "report logical volumes", "-o, -a", "lvs -o +devices", "lvm logical volume list"),
    ("vgs", "disk", "report volume groups", "-o", "vgs", "lvm volume group list"),
    ("pvs", "disk", "report physical volumes", "-o", "pvs", "lvm physical volume list"),
    ("lvcreate", "disk", "create a logical volume", "-L, -n, -s",
     "lvcreate -L 10G -n data vg0", "lvm create snapshot volume"),
    ("umount", "disk", "unmount a filesystem", "-l, -f", "umount /mnt/usb", "unmount detach filesystem"),
    ("swapon", "disk", "enable swap devices or files", "-s, -a", "swapon --show", "swap memory enable"),
    ("cryptsetup", "disk", "manage LUKS encrypted block devices", "luksFormat, open, close, status",
     "cryptsetup status cryptdata", "luks encryption disk decrypt"),
    ("losetup", "disk", "attach and inspect loop devices", "-f, -a, -P", "losetup -fP image.img", "loop device image file"),  # noqa: E501
    ("smartctl", "disk", "query SMART disk health", "-a, -H, -t", "smartctl -H /dev/sda", "disk health failure predict"),  # noqa: E501
    ("hdparm", "disk", "get/set SATA device parameters", "-t, -I", "hdparm -t /dev/sda", "disk benchmark cache geometry"),  # noqa: E501
    ("resize2fs", "disk", "grow or shrink an ext filesystem", "-f, -p", "resize2fs /dev/sdb1", "grow ext filesystem online"),  # noqa: E501
    ("xfs_growfs", "disk", "grow an XFS filesystem", "-d", "xfs_growfs /mnt/data", "grow xfs filesystem online"),
    ("dd", "disk", "copy bytes with precise control", "if=, of=, bs=, status=",
     "dd if=disk.img of=/dev/sdb bs=4M status=progress", "raw copy image clone erase"),

    ("ip", "network", "show and configure addresses, routes, links",
     "addr, route, link, neigh", "ip -br addr", "interface address routing modern"),
    ("ss", "network", "inspect sockets and listening ports",
     "-l, -t, -u, -p, -n", "ss -ltnp", "listening ports sockets connections"),
    ("ping", "network", "test reachability with ICMP echo", "-c, -W, -I", "ping -c 4 1.1.1.1", "reachability latency icmp"),  # noqa: E501
    ("traceroute", "network", "trace the route packets take",
     "-n, -m", "traceroute -n example.com", "route hops path network"),
    ("mtr", "network", "continuous traceroute with loss statistics",
     "-r, -c, -n", "mtr -rwzc 10 example.com", "packet loss route diagnose"),
    ("curl", "network", "transfer data with a URL, the HTTP swiss army knife",
     "-I, -sS, -L, -o, -H", "curl -fsSL https://example.com", "http request download api debug"),
    ("wget", "network", "download files and mirror sites", "-O, -r, -c, --mirror",
     "wget -c https://example.com/file.iso", "download resume mirror"),
    ("nc", "network", "read and write across network connections",
     "-l, -v, -z, -w", "nc -vz host 443", "netcat port check tunnel raw socket"),
    ("socat", "network", "relay bidirectional data between endpoints", "TCP-LISTEN, UDP, OPEN, EXEC",
     "socat TCP-LISTEN:8080,fork TCP:127.0.0.1:80", "relay proxy tunnel redirect"),
    ("dig", "network", "query DNS with full control", "+short, @server, A, MX, TXT",
     "dig +short example.com A", "dns lookup resolve record"),
    ("host", "network", "simple DNS lookup utility", "-t", "host -t MX example.com", "dns lookup record"),
    ("whois", "network", "query domain and IP registration data", "", "whois example.com", "domain registration owner"),
    ("tcpdump", "network", "capture and filter network packets", "-i, -n, -w, host, port",
     "tcpdump -ni eth0 port 53", "packet capture sniff traffic analyze"),
    ("tshark", "network", "command-line Wireshark dissector", "-i, -f, -Y, -r",
     "tshark -i eth0 -f 'tcp port 443'", "packet decode protocol analyze"),
    ("ethtool", "network", "query and control NIC settings", "-i, -s, -k", "ethtool eth0", "nic link speed duplex offload"),  # noqa: E501
    ("iw", "wifi", "configure and inspect wireless devices", "dev, list, station, survey",
     "iw dev wlan0 scan", "wifi scan interface station wireless"),
    ("iwconfig", "wifi", "legacy wireless configuration tool", "", "iwconfig wlan0", "wifi legacy wireless interface"),
    ("iwlist", "wifi", "legacy wireless scanning tool", "scanning, channel",
     "iwlist wlan0 scanning", "wifi legacy scan networks"),
    ("nmcli", "network", "control NetworkManager from the CLI", "dev, con, -f, up, down",
     "nmcli -f SSID,SIGNAL dev wifi list", "network manager wifi connection"),
    ("resolvectl", "network", "resolve names and show DNS configuration",
     "status, query", "resolvectl status", "systemd resolved dns resolver"),
    ("nft", "network", "manage nftables firewall rules", "list, add, delete",
     "nft list ruleset", "firewall rules nftables filter"),
    ("iptables", "network", "manage legacy IPv4 firewall rules",
     "-L, -A, -I, -t", "iptables -L -n -v", "firewall nat rules legacy"),
    ("conntrack", "network", "inspect and manage connection tracking",
     "-L, -D, -j", "conntrack -L", "nat connection table state"),
    ("ssh", "network", "encrypted remote shell and command execution", "-i, -p, -N, -L, -J",
     "ssh -i ~/.ssh/id_ed25519 user@host", "remote login tunnel secure shell"),
    ("scp", "network", "copy files over SSH", "-P, -r, -i", "scp -r dir user@host:/srv/", "remote copy secure transfer"),  # noqa: E501
    ("ssh-keygen", "security", "generate and manage SSH keys", "-t, -f, -C, -y",
     "ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519", "ssh key generate fingerprint"),
    ("iperf3", "network", "measure network throughput", "-s, -c, -t, -P",
     "iperf3 -c server -P 4", "bandwidth throughput benchmark"),
    ("fuser", "network", "find processes using a file or socket",
     "-v, -n tcp, -k", "fuser -v -n tcp 8080", "port owner process socket"),
    ("lsof", "debug", "list open files and the processes holding them",
     "-i, -p, -n, -P", "lsof -i :443", "open file socket process fd"),

    ("getfacl", "perm", "display POSIX ACLs", "-p, -R", "getfacl -p /srv/shared", "acl permissions extended"),
    ("setfacl", "perm", "modify POSIX ACLs", "-m, -x, -R, -b",
     "setfacl -m u:alice:rwx /srv/shared", "acl permissions grant user"),
    ("umask", "perm", "set default permission mask for new files",
     "-S, -p", "umask 027", "default permissions mask new file"),
    ("getenforce", "perm", "report SELinux enforcement mode", "", "getenforce", "selinux mode enforcing"),
    ("setenforce", "perm", "toggle SELinux between enforcing and permissive",
     "0, 1", "setenforce 0", "selinux permissive troubleshoot"),
    ("semanage", "perm", "manage SELinux policy configuration", "fcontext, port, boolean",
     "semanage fcontext -l | head", "selinux policy context port"),
    ("restorecon", "perm", "restore default SELinux file contexts",
     "-R, -v, -n", "restorecon -Rv /srv/www", "selinux relabel context fix"),
    ("useradd", "perm", "create a new user account", "-m, -s, -G, -u",
     "useradd -m -s /bin/bash alice", "account create user home"),
    ("usermod", "perm", "modify an existing user account", "-aG, -s, -L, -U",
     "usermod -aG wheel alice", "account group lock modify"),
    ("passwd", "perm", "set or change a user password", "-l, -u, -S", "passwd -S alice", "password account lock status"),  # noqa: E501
    ("id", "perm", "show user and group identities", "-u, -g, -G", "id alice", "uid gid groups identity"),
    ("getent", "perm", "look up entries in system databases",
     "passwd, group, hosts", "getent passwd alice", "nss lookup user group host"),
    ("visudo", "perm", "edit sudoers safely with syntax checking", "-c, -f", "visudo -c", "sudoers syntax safe edit"),
    ("sudo", "perm", "run a command as another user, usually root",
     "-u, -n, -l, -S", "sudo -l", "privilege escalation elevated command"),

    ("systemctl", "systemd", "control systemd services and units", "status, restart, enable, --now, list-units",
     "systemctl status nginx --no-pager", "service daemon start stop enable unit"),
    ("journalctl", "systemd", "query the systemd journal", "-u, -f, -b, --since, -o",
     "journalctl -u nginx --since '1 hour ago'", "logs journal service boot"),
    ("systemd-analyze", "systemd", "inspect boot and unit performance",
     "blame, critical-chain, time", "systemd-analyze blame | head", "boot time slow startup"),
    ("timedatectl", "systemd", "query and set system time and timezone",
     "status, set-timezone", "timedatectl status", "time timezone ntp clock"),
    ("coredumpctl", "systemd", "list and inspect captured core dumps",
     "list, info, debug", "coredumpctl list", "crash dump debug core"),
    ("logrotate", "systemd", "rotate, compress and expire log files", "-d, -f, -s",
     "logrotate -d /etc/logrotate.conf", "log rotation cleanup size"),

    ("apt", "package", "Debian/Ubuntu package manager", "update, install, remove, search, show",
     "apt update && apt install -y nginx", "debian ubuntu install package"),
    ("dpkg", "package", "install and inspect .deb packages",
     "-i, -l, -s, -L, -S", "dpkg -l | grep nginx", "deb package query install"),
    ("dnf", "package", "RHEL/Fedora package manager", "install, update, remove, repoquery",
     "dnf install -y nginx", "fedora rhel rpm package"),
    ("rpm", "package", "query and install RPM packages directly",
     "-qa, -qi, -ql, -V", "rpm -qa | wc -l", "rpm package query verify"),
    ("pacman", "package", "Arch Linux package manager", "-S, -Syu, -Q, -R", "pacman -Syu", "arch package update install"),  # noqa: E501
    ("apk", "package", "Alpine package manager", "add, update, info, search",
     "apk add --no-cache curl", "alpine package install"),
    ("flatpak", "package", "install sandboxed desktop applications",
     "install, list, update, remote", "flatpak list", "sandbox desktop app package"),
    ("pip", "package", "install Python packages", "install, list, freeze, show",
     "pip install --user requests", "python package install pip"),

    ("bzip2", "archive", "compress with the BWT algorithm", "-d, -k, -9", "bzip2 -k big.log", "compress bzip archive"),
    ("xz", "archive", "high-ratio compression", "-d, -k, -T, -9", "xz -T0 big.tar", "compress xz ratio parallel"),
    ("zstd", "archive", "fast compression with tunable ratio",
     "-d, -k, -T, -19", "zstd -T0 dump.sql", "compress zstd fast ratio"),
    ("zip", "archive", "create and extract ZIP archives", "-r, -q, -e",
     "zip -r site.zip site/", "archive zip compress windows"),
    ("unzip", "archive", "extract ZIP archives", "-l, -d, -o", "unzip -l site.zip", "extract zip archive list"),
    ("7z", "archive", "create and extract high-ratio 7z archives", "a, x, l", "7z l backup.7z", "archive 7z extract list"),  # noqa: E501
    ("pigz", "archive", "parallel gzip implementation", "-d, -p, -9",
     "pigz -p 8 big.tar", "gzip parallel compress multi-core"),
    ("cpio", "archive", "copy files into and out of an archive",
     "-i, -o, -t", "cpio -it < archive.cpio", "archive initramfs copy"),

    ("strace", "debug", "trace system calls and signals", "-f, -e, -p, -o",
     "strace -f -e trace=file cmd", "syscall trace debug hung process"),
    ("ltrace", "debug", "trace library calls", "-f, -e, -p", "ltrace -e malloc cmd", "library call trace debug"),
    ("perf", "debug", "CPU profiling and performance counters",
     "top, record, report, stat", "perf top", "profile cpu hot path sampling"),
    ("gdb", "debug", "debug a program's execution and crashes", "-p, -batch, -ex",
     "gdb -p 1234 -batch -ex bt", "debugger backtrace crash core"),
    ("vmstat", "debug", "report virtual memory, processes and I/O", "", "vmstat 1 5", "memory swap io cpu overview"),
    ("iostat", "debug", "CPU and device I/O statistics", "-x, -d, -m", "iostat -xmd 1", "disk io latency utilization await"),  # noqa: E501
    ("mpstat", "debug", "per-CPU statistics", "-P, -u", "mpstat -P ALL 1", "cpu per core idle steal"),
    ("sar", "debug", "historical system activity report", "-u, -r, -n, -q", "sar -u 1 3", "historical metrics cpu network"),  # noqa: E501
    ("free", "debug", "show memory and swap usage", "-h, -m, -w", "free -h", "ram memory swap available"),
    ("pmap", "debug", "show a process memory map", "-x, -p", "pmap -x 1234 | tail", "process memory map rss leak"),
    ("dmesg", "system", "read kernel ring buffer messages", "-T, -w, --level",
     "dmesg -T | tail -50", "kernel messages hardware errors boot"),
    ("sysctl", "system", "read and tune kernel parameters", "-a, -w, -p",
     "sysctl -a | grep somaxconn", "kernel tuning networking parameter"),

    ("lscpu", "system", "show CPU architecture and topology", "-e, -J", "lscpu", "cpu cores architecture hyperthread"),
    ("lspci", "system", "list PCI devices", "-nn, -v, -k", "lspci -nnk", "pci hardware driver device"),
    ("lsusb", "system", "list USB devices", "-t, -v", "lsusb", "usb hardware device"),
    ("dmidecode", "system", "read SMBIOS/DMI hardware information", "-t, -s",
     "dmidecode -s system-product-name", "hardware bios serial memory"),
    ("modprobe", "system", "add or remove a kernel module", "-a, -r, -l",
     "modprobe -a nf_conntrack", "kernel module load unload"),
    ("lsmod", "system", "list loaded kernel modules", "", "lsmod | head", "kernel modules loaded"),
    ("udevadm", "system", "inspect and control udev device events",
     "info, monitor, trigger", "udevadm info -a -n /dev/sdb", "device udev rule hotplug"),
    ("hostnamectl", "system", "query and set system hostname and metadata",
     "status, set-hostname", "hostnamectl status", "hostname machine-id os"),
    ("locale", "system", "show or set locale environment", "-a", "locale -a", "language locale charset"),
    ("shutdown", "system", "halt, power off or reboot the system", "-h, -r, +N, now",
     "shutdown -r +10 'maintenance'", "reboot poweroff stop system"),

    ("docker", "container", "build and run OCI containers", "ps, run, logs, exec, compose",
     "docker ps --format 'table {{.Names}}\\t{{.Status}}'", "container image run logs"),
    ("podman", "container", "rootless container engine", "ps, run, logs, pod", "podman ps -a", "rootless container podman"),  # noqa: E501
    ("buildah", "container", "build OCI images without a daemon",
     "from, copy, commit", "buildah images", "image build container"),
    ("skopeo", "container", "inspect and copy images between registries",
     "inspect, copy, list-tags", "skopeo inspect docker://alpine", "registry image inspect copy"),
    ("kubectl", "container", "control Kubernetes clusters", "get, describe, logs, apply",
     "kubectl get pods -A", "kubernetes cluster pod deploy"),
    ("helm", "container", "package and deploy Kubernetes charts",
     "list, upgrade, template", "helm list -A", "kubernetes chart package release"),
    ("systemd-nspawn", "container", "run a lightweight systemd container", "-D, -b, --machine",
     "systemd-nspawn -D /var/lib/container", "container systemd lightweight"),
    ("virsh", "container", "manage libvirt virtual machines",
     "list, start, shutdown, dominfo", "virsh list --all", "kvm qemu virtual machine"),

    ("bash", "shell", "the Bourne Again shell and scripting language",
     "-n, -x, -e, -u", "bash -n script.sh", "shell syntax check debug script"),
    ("trap", "shell", "run a command on signals or shell exit",
     "EXIT, ERR, INT", "trap 'cleanup' EXIT", "cleanup signal error handler"),
    ("shopt", "shell", "toggle bash shell options", "-s, -u, -p", "shopt -s nullglob", "bash option glob behavior"),
    ("getopts", "shell", "parse positional parameters in a script", "OPTIND, OPTARG",
     "while getopts 'v:f:' o; do ...; done", "script flags argument parsing"),
    ("script", "shell", "record a terminal session to a file", "-q, -a, -c",
     "script -q session.log", "typescript record session session log"),
    ("tmux", "shell", "persistent multiplexed terminal sessions",
     "new, attach, ls, kill-server", "tmux ls", "terminal session detach multiplexer"),
    ("screen", "shell", "persistent terminal sessions (classic)",
     "-S, -r, -ls", "screen -S work", "terminal session detach multiplexer"),
    ("expect", "shell", "automate interactive programs", "spawn, expect, send",
     "expect -f login.exp", "interactive automation prompt script"),

    ("openssl", "security", "TLS certificates, keys and crypto operations", "req, x509, s_client, dgst",
     "openssl s_client -connect host:443 -brief", "certificate tls verify crypto inspect"),
    ("gpg", "security", "encrypt, decrypt and sign data", "--encrypt, --decrypt, --verify",
     "gpg --verify file.sig", "pgp signature encrypt decrypt"),
    ("fail2ban-client", "security", "inspect and control fail2ban jails",
     "status, banned, unban", "fail2ban-client status sshd", "brute force ban jail ip"),
    ("auditctl", "security", "configure Linux audit rules", "-l, -a, -w", "auditctl -l", "audit rule syscall watch security"),  # noqa: E501
    ("ausearch", "security", "query the audit log", "-k, -u, -ts, -x", "ausearch -k ssh-login", "audit log search forensics"),  # noqa: E501
    ("setcap", "security", "set file capabilities", "-p, -r, -q",
     "setcap cap_net_raw+ep /usr/bin/ping", "linux capability privilege binary"),
    ("rfkill", "wifi", "list and toggle wireless radio soft/hard blocks",
     "list, block, unblock", "rfkill list", "wifi radio airplane mode block"),
    ("wpa_supplicant", "wifi", "authenticate to WPA/WPA2 wireless networks",
     "-i, -c, -D", "wpa_supplicant -i wlan0 -c wpa.conf", "wpa wifi client authenticate"),
    ("hostapd", "wifi", "turn a wireless card into an access point",
     "-d, -B", "hostapd /etc/hostapd.conf", "access point hotspot wifi ap"),
    ("airmon-ng", "wifi", "manage monitor mode for wireless adapters (authorized testing only)",
     "start, stop, check", "airmon-ng check", "monitor mode wifi adapter authorized pentest"),
    ("airodump-ng", "wifi", "capture and display wireless frames (authorized testing only)", "--bssid, -c, -w",
     "airodump-ng --bssid AA:BB:CC:DD:EE:FF -c 6 wlan0mon", "wifi capture frames authorized pentest"),
    ("aircrack-ng", "wifi", "recover WEP/WPA keys from captured handshakes (authorized testing only)",
     "-a, -w, -b", "aircrack-ng -w wordlist.txt capture.cap", "wifi key recovery authorized pentest only"),
] if entry[0] not in _seen]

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
