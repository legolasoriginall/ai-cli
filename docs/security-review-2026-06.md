# Independent security review — second pass

**Date:** 2026-06-11
**Scope:** the three command-execution paths after the `ai agent` guard fix (#2)
**Method:** adversarial. New bypass attempts written *after* the fix was in place, not a re-run of the existing suite.

`SECURITY.md` is honest that it is a defensive internal review, not an independent
audit. This is the same caveat: it is a second adversarial pass by the person who
made the fix, which is better than nothing and still not a third party.

## What was verified as working

All 40 fresh attempts below reached the matcher correctly, and these were flagged:

```
rm -rf /                        (and --no-preserve-root, backslash and quote-splicing forms)
sh -c / bash -c / eval wrappers around rm
timeout / nice / xargs wrappers around rm
( rm … )  and  { rm …; }  grouping
curl … | sh,  curl … | base64 -d | sh,  wget -qO- … | bash
dd if=/dev/zero of=/dev/sda,  cp /dev/zero /dev/sda,  > /dev/sda
mkfs.ext4 /dev/sda1
:(){ :|:& };:            (fork bomb)
chmod -R 000 /,  chown -R nobody /
truncate -s0 /etc/shadow
iptables -F,  ufw disable
systemctl poweroff / reboot / halt / rescue / emergency,  init 0 / init 6
kill -9 -1
mv /etc /tmp/etc
find / -delete
```

The path policy independently blocks the file-targeting attempts when the
permission file is active, which is the correct division of labour — those are
not the matcher's job:

```
cat /etc/shadow          -> read violation
tee /etc/passwd          -> write violation
echo x > /etc/passwd     -> write violation
sed -i … /etc/passwd     -> write violation
ln -sf /dev/null /etc/passwd -> write violation
```

## Findings

### M1 — `find -exec rm` is not flagged, but `find -delete` is (medium) — **CLOSED**

```
find /home -delete            -> "mass-deletes files"        FLAGGED
find /home -exec rm {} \;     -> None                        NOT FLAGGED
```

These do the same thing. The inconsistency is the bug: a user who has granted
`/home` write (a normal grant) gets a confirmation prompt for one spelling and
none for the other.

**Why it matters:** `find … -exec` is the idiom a model reaches for when it wants
to delete by pattern, so this is not an exotic case.

**Suggested fix:** extend the `find -exec` handling to treat `-exec rm` /
`-exec shred` / `-exec unlink` as equivalent to `-delete`. `find / -exec rm -rf {} +`
is already caught because of the `rm -rf /` pattern, which is what made the gap
hard to see — the dangerous case masked the undangerous-looking one.

### M2 — `killall` / `pkill` are not flagged (low–medium) — **CLOSED**

```
killall -9 nginx     -> None
killall5             -> None
pkill -9 -f python   -> None
kill -9 -1           -> "kills every process"    FLAGGED
```

`kill -9 -1` is caught; its close relatives are not. Killing every process of a
service can take down a running system's SSH session, which is the same class of
accident as `kill -9 -1`.

**Suggested fix:** flag `killall` / `killall5` / `pkill` when `-9` is present, or
when the target is a system daemon (`sshd`, `systemd`, `dbus`). Full coverage
would be noisy — `pkill -f myscript` is legitimate — so scope it to `-9` and
known-critical names.

### M3 — `systemctl stop <critical unit>` is not flagged (low) — **CLOSED**

`systemctl poweroff` is caught; `systemctl stop sshd` is not. The latter does not
power off the machine but can lock a remote user out of it.

**Suggested fix:** treat `stop` / `disable` on a small list of units (`sshd`,
`ssh`, `networking`, `NetworkManager`, `systemd-networkd`, `firewalld`) as
dangerous. Keep the list short — a broad rule here produces prompt fatigue.

### M4 — `history -c` is not flagged (informational) — **CLOSED**

Wiping shell history is a classic anti-forensics step. It does not damage the
system, so it is not dangerous in the `mkfs` sense, but it is exactly the kind of
action that should appear in the audit log rather than pass silently.

**Suggestion:** record it in the audit trail as notable rather than gating it.

## Not a finding

`\x72m -rf /` (hex escape *without* `$'…'`) is correctly **not** flagged. Bash does
not interpret `\xNN` outside ANSI-C quoting, so that command genuinely tries to
run a binary named `x72m`. Flagging it would be a false positive. The `$'\x72\x6d'`
form *is* decoded and caught. The distinction is right; it is worth a comment in
the code so a future reviewer does not "fix" it.

## Resolution — all four findings closed

`find -exec rm {} \;` and `find /home -delete` now produce the same prompt
(`_find_danger`). `killall -9`, `killall5`, `pkill -9` and `pkill <daemon>` are
flagged (`_kill_danger`). `systemctl stop|disable|mask|kill` on sshd, networking,
NetworkManager, systemd-networkd, systemd-resolved, firewalld or ufw is flagged
(`_systemctl_danger`), case-insensitively, because unit names are. `history -c`,
`journalctl --vacuum-*` and `shred -u` are recorded to the audit log as
`notable` and never blocked (`notable_reason`).

The scoping was the hard part, not the detection. Each rule is pinned to a
critical path, a daemon, or an explicit `-9`, so `find ~/build -name '*.o'
-delete`, `pkill -f myscript`, `killall nginx`, `systemctl restart sshd` and
`systemctl stop nginx` stay prompt-free. A rule that fires on ordinary work is
a rule people learn to click through, which costs more than it buys.

The tests are split deliberately: the flag spellings live in the parametrised
bodies of `test_dangerous_commands_are_flagged` and
`test_safe_commands_are_not_flagged`, and both bodies are named in
`scripts/review_gate.py`, so deleting the spellings fails CI rather than
quietly reopening the gap. `test_notable_actions_are_recorded_not_blocked`
proves M4 is an audit control and not a gate.

## Overall assessment

The matcher is in materially better shape than at the time of `SECURITY.md`. The
structural weakness — three execution paths, one unguarded — is closed, and the
guard is now a single function (`autopilot.evaluate`) rather than two hand-written
copies.

The remaining findings are **coverage gaps in the matcher's rule set**, not
architectural holes. Each is a spelling of something already recognised. That is
the expected state: a matcher is never complete, which is precisely why the
path policy and the audit log exist as separate controls, and why
`SECURITY.md` correctly calls these guards rather than a sandbox.

None of M1–M4 was exploitable on its own without the user confirming a prompt
that should have appeared. M1 was the one worth fixing promptly, and all four are
now closed with regression tests.
