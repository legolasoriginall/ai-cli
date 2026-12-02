---
name: service-triage
description: Diagnose a systemd service that fails to start, restarts in a loop, or is slow — unit status, journal, cgroup limits, and dependency ordering.
when_to_use: systemctl failed; service won't start; unit failed; restart loop; start request repeated too quickly; 203/EXEC; exit code 1; nginx/apache/redis/postgres returns 502 or 503; site is down; application crashed; port already in use; address already in use; bind failed; port 80 is taken
metadata:
  requires:
    bins: [systemctl, journalctl]
    os: [linux]
---

# systemd service triage

Work from the outside in: **unit state → journal → configuration → limits**.
Do not restart blindly; a restart loop destroys the evidence you need.

## 1. State of the unit

```bash
systemctl status <unit> --no-pager -l
systemctl show <unit> -p ActiveState,SubState,Result,ExecMainStatus,ExecMainCode,NRestarts,BusName
systemctl list-units --state=failed --no-pager
```

Read `Result=` and `ExecMainStatus=`. These tell you *how* it died:

| Result | Meaning | Next step |
|---|---|---|
| `exit-code` | process exited non-zero | journal for the app's own error |
| `signal` | killed (OOM, segfault) | check `dmesg -T \| grep -i -E 'oom\|segfault'` |
| `timeout` | did not finish `TimeoutStartSec` | is it waiting on a socket/port/db? |
| `resources` | cgroup limit (memory/CPU) | `systemctl show <unit> -p MemoryMax,CPUQuotaPerSecUSec` |
| `start-limit-hit` | crashed too often (`StartLimitBurst`) | fix the real bug, then `systemctl reset-failed <unit>` |

`203/EXEC` in the status line means the `ExecStart=` binary does not exist or
is not executable: verify the path, the shebang, and `mount` options (`noexec`).

## 2. The journal

```bash
journalctl -u <unit> -n 100 --no-pager
journalctl -u <unit> --since "10 min ago" -o short-precise --no-pager
```

If the unit has no log lines at all, the daemon may have been killed before
stdout flushed, or it logs to a file/syslog instead. Check `StandardOutput=`
and `ExecStart=` for redirects.

## 3. Configuration and environment

```bash
systemctl cat <unit>            # all drop-ins, in order
systemd-analyze verify <unit>   # syntax and dependency errors
systemctl show <unit> -p Environment,EnvironmentFiles,WorkingDirectory,User,Group
```

Common causes, in order of frequency:

1. **Wrong `User=`/permissions** — run the `ExecStart=` line manually as that
   user: `sudo -u <user> env -i <ExecStart>`. Same error → not systemd's fault.
2. **`WorkingDirectory=` missing** — relative paths in the app break.
3. **Environment not loaded** — `EnvironmentFile=` pointing at a missing file
   fails the unit; verify with `ls -l` on that path.
4. **Port already in use** — `ss -ltnp | grep <port>` before blaming the unit.
5. **`After=` without `Requires=`** — ordering only. If the dependency must
   exist, it needs `Requires=`/`BindsTo=` too.

## 4. Restart hygiene

Only after the cause is understood:

```bash
systemctl reset-failed <unit>
systemctl restart <unit>
systemctl is-active <unit> && journalctl -u <unit> -n 20 --no-pager
```

To stop a loop long enough to inspect it: `systemctl stop <unit>`. To make the
start rate limit visible rather than silent: `systemctl show <unit> -p StartLimitBurst,StartLimitIntervalUSec`.

## Report

Give: current state, the exact failing line from the journal, the root cause,
the fix command, and how to verify it (`systemctl status` + one log line).
