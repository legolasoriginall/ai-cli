---
name: log-dig
description: Search a large log file for the real error behind a symptom — time correlation, error clustering, request ids, and stack-trace assembly.
when_to_use: find the error in a log; why did it fail at 3am; grep logs; application error; trace a request id; too many log lines
metadata:
  requires:
    bins: [grep, awk]
    os: [linux]
---

# Log digging

The job is to turn a symptom into **one line** that explains it. Never dump a
whole log into the answer.

## 1. Establish the time window

Ask (or infer) the timestamp of the failure. Then narrow first, grep second:

```bash
journalctl -u <unit> --since "2026-01-15 03:00" --until "2026-01-15 03:10" --no-pager
awk '$0 >= "2026-01-15 03:00" && $0 <= "2026-01-15 03:10"' app.log
```

This is the highest-value step: 90% of "the log is too big" is really "no time
filter was applied".

## 2. Cluster the errors instead of reading them

```bash
grep -iE 'error|exception|fatal|panic' app.log \
  | sed -E 's/[0-9]{2,}/N/g; s/0x[0-9a-f]+/0xX/g' \
  | sort | uniq -c | sort -rn | head -20
```

Normalising numbers collapses "id 123 failed" and "id 456 failed" into one
counted line — that is the actual error signature. For JSON logs use `jq`:

```bash
jq -r 'select(.level=="error") | .msg' app.log | sort | uniq -c | sort -rn | head
```

## 3. Follow one occurrence

Take the timestamp (or request id) of one occurrence and pull its context:

```bash
grep -n -B 5 -A 20 'the exact error text' app.log | head -60
```

Stack traces on multi-line output need the **start of the trace**, not the
`Caused by:` tail — walk upwards until the first `Traceback` / `Exception in
thread` line.

## 4. Correlate with the system

An application error often has a system cause:

```bash
journalctl -k --since "10 min ago" | grep -iE 'oom|kill|segfault|i/o error'
dmesg -T | grep -iE 'oom|nvme|ata[0-9].*(error|reset)'
ss -s            # socket exhaustion?
uptime           # load spike?
```

## 5. Log rotation / gaps

If the window has no data at all:

- `logrotate` may have rotated the file: check `app.log.1`, `app.log.2.gz`
  (`zgrep` them).
- The service may restart on rotation without reopening the fd — check
  `journalctl -u <unit> | grep -i reopen`.
- Timezone mismatch: `date`, `timedatectl`, then whether the app logs in UTC.

## Report

Quote the **first** error line of the dominant cluster, the timestamp, the
matching system-level evidence (if any), and a one-line hypothesis. If several
clusters exist, say which one starts first — that is usually the cause.
