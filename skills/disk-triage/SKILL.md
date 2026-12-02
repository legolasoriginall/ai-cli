---
name: disk-triage
description: Find what is filling the disk, safely reclaim space, and confirm the fix. Covers df/du, deleted-but-open files, journald, apt/pip/npm caches, docker layers.
when_to_use: no space left on device; disk full; / is 100%; large directory; reclaim space; du vs df mismatch
metadata:
  requires:
    bins: [df, du]
    os: [linux]
---

# Disk triage

Goal: explain **why** the disk is full before deleting anything, then reclaim
space with the least destructive step that works.

## Order of operations

1. **Measure the filesystem**, not the directory:
   ```bash
   df -hT -x tmpfs -x devtmpfs -x squashfs
   ```
   Note which mount is full (`Use%` near 100). Everything below targets *that*
   mount only. On a full root, even the shell tools may fail — run
   `df` first and prefer `du` with `-x` to stay on one filesystem.

2. **Watch for the df/du mismatch.** If `du -sh /` reports far less than `df`,
   deleted files are still held open by a process:
   ```bash
   lsof +L1 2>/dev/null | awk 'NR==1 || $7 > 104857600'
   ```
   (or `lsof +L1 | sort -k7 -n | tail`). The fix is restarting that process,
   **not** deleting anything. Journald and a restarted service are the usual
   suspects.

3. **Find the biggest directories**, one filesystem at a time:
   ```bash
   du -xhd1 / 2>/dev/null | sort -h | tail -20
   ```
   Then descend into the winner:
   ```bash
   du -xhd1 /var 2>/dev/null | sort -h | tail -20
   ```
   `-x` prevents walking into other mounts (which would give wrong answers and
   be slow). `--apparent-size` is rarely what you want.

4. **Find big files** when directories are spread out:
   ```bash
   find /var -xdev -type f -size +200M -printf '%s\t%p\n' 2>/dev/null | sort -n | tail -20
   ```
   Convert bytes with `numfmt --to=iec` if the numbers are unreadable.

## Safe reclaim, cheapest first

Only run these after you have identified the owner of the space.

| Target | Command | Risk |
|---|---|---|
| **journald logs** | `journalctl --disk-usage`, then `journalctl --vacuum-size=200M` | none (logs are history) |
| **package lists/cache** | `apt-get clean` (Debian/Ubuntu), `dnf clean all` (Fedora), `pacman -Sc` (Arch) | none |
| **old kernels** | `apt-get autoremove --purge` (Debian), `dnf remove --oldinstallonly` | reboot needed if you drop the running kernel |
| **pip / npm / go caches** | `pip cache purge`, `npm cache clean --force`, `go clean -modcache` | none; rebuilds are slower |
| **docker** | `docker system df`, then `docker image prune -a`, `docker builder prune` | removes unused images — check `docker ps -a` first |
| **core dumps** | `find /var/lib/systemd/coredump -type f -mtime +7 -delete` | none |
| **truncated live log** | `: > /var/log/bigfile.log` | keeps the inode, the writing process keeps working |
| **old /tmp** | `find /tmp -xdev -type f -atime +14 -delete` | small; never touch `/tmp` sockets of running services |

Never do these:
- `rm -rf` on a path you have not listed first (`ls -la` / `du -sh` on it).
- Deleting files under `/var/lib/dpkg` or `/var/lib/rpm` — that corrupts the
  package database, not the disk.
- Emptying `/var/log/lastlog` with `rm` (sparse file; use `: >`).

## Verify and report

Re-run the exact `df -hT <mount>` from step 1 and show the before/after `Use%`.
Then state what was removed, how much it freed, and whether anything needs a
restart (deleted-open files, docker daemons, journald).

## Signals that need a different skill

- Disk is full on a **read-only** filesystem, or `dmesg` shows I/O errors →
  hardware/filesystem corruption, not space. Check `dmesg -l err`.
- Inodes exhausted (`df -i` shows 100%) → many tiny files: `du --inodes` and
  the same purge list (pip/npm caches, mail spools, session files).

## Ready-made report

A script ships with this skill; `{SKILL_DIR}` is replaced with the skill's real
path on load, so this always works:

```bash
bash {SKILL_DIR}/scripts/disk-report.sh / 80
```

It prints every filesystem over 80%, the biggest directories under the mount
(one filesystem only, `-x`), deleted-but-open files above 100 MB, and inode
usage — the four things you need before deleting anything.
