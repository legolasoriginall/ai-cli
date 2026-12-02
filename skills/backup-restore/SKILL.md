---
name: backup-restore
description: Make a verified snapshot before a risky change and restore it afterwards — tar/rsync snapshots, checksum verification, and a rollback that actually works.
when_to_use: before editing config; backup a directory; rollback; restore from backup; safe change; snapshot before upgrade
metadata:
  requires:
    bins: [tar]
    os: [linux]
---

# Backup & restore

A backup you have not restored from is a guess. This skill enforces the
**snapshot → verify → change → verify-restore** loop.

## 1. Snapshot (cheap and local)

```bash
STAMP=$(date +%Y%m%d-%H%M%S)
DEST=/var/backups/ai-cli
sudo mkdir -p "$DEST"
sudo tar -C / -cpzf "$DEST/etc-$STAMP.tar.gz" etc
```

- `-p` preserves permissions/ownership — mandatory for `/etc` and anything
  systemd reads.
- `-C /` with a relative path keeps the archive restorable to the same path.
- For databases, stop or quiesce the service first, or dump logically:
  `pg_dump -Fc` / `mysqldump --single-transaction`.

For a directory tree where dedupe matters:

```bash
sudo rsync -aHAX --numeric-ids /srv/app/ "$DEST/app-$STAMP/"
```

## 2. Verify (never skip)

```bash
gzip -t "$DEST/etc-$STAMP.tar.gz" && echo "gzip OK"
tar -tzf "$DEST/etc-$STAMP.tar.gz" | wc -l          # entry count, not 0
tar -tzf "$DEST/etc-$STAMP.tar.gz" | grep -c '^etc/ssh/sshd_config$'
```

A snapshot with zero entries, or a truncated gzip, is worse than none because
it creates false confidence. Also record the checksum:

```bash
sha256sum "$DEST/etc-$STAMP.tar.gz" | tee -a "$DEST/SHA256SUMS"
```

## 3. Change, then test

Apply the change, restate what you changed, and run the *functional* check
(`nginx -t`, `sshd -t`, `systemctl status`, one request through the app), not
just "the file looks right".

## 4. Restore

Single file:

```bash
sudo tar -xzpf "$DEST/etc-$STAMP.tar.gz" -C / etc/ssh/sshd_config
```

Whole tree — restore into a staging dir first, compare, then swap:

```bash
sudo mkdir -p /tmp/restore && sudo tar -xzpf archive.tar.gz -C /tmp/restore
sudo diff -r /tmp/restore/etc /etc | head
```

Always restore **before** restarting the service, and re-run the functional
check afterwards.

## 5. Naming and retention

`<what>-<hostname>-<YYYYmmdd-HHMMSS>.tar.gz`. Keep the last N (usually 5) and
delete the rest by name pattern, never by `mtime` alone. Store the manifest
(`tar -tzf archive > archive.list`) next to the archive.

`ai protect <path>` does a snapshot of one path; `ai recover <path>` restores
the latest one — use them for single-file edits, this skill for trees and
services.

## Report

State: what was captured, where, its size and entry count, the verification
command that passed, and the exact restore command — so the user can roll back
without you.
