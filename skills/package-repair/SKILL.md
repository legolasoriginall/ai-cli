---
name: package-repair
description: Fix a broken package manager — held/broken deps, interrupted upgrades, dpkg lock, GPG key errors, unsatisfiable installs — on apt, dnf and pacman.
when_to_use: dpkg interrupted; unmet dependencies; apt-get -f install; package manager lock; NO_PUBKEY; could not configure; dnf transaction error
metadata:
  requires:
    bins: [sh]
    os: [linux]
---

# Package manager repair

Rule zero: **identify the manager first** — the commands are not
interchangeable. `cat /etc/os-release` and `command -v apt-get dnf pacman`.

Also: an interrupted upgrade is the usual root cause. Repair the database
before installing anything new.

## Debian / Ubuntu (apt, dpkg)

```bash
sudo dpkg --audit                      # half-configured / unpacked-but-not-configured
sudo dpkg --configure -a               # finish interrupted configuration
sudo apt-get install -f                # repair unsatisfied dependencies
sudo apt-get update && sudo apt-get --fix-broken install
```

**Lock errors** (`Could not get lock /var/lib/dpkg/lock-frontend`):

```bash
ps aux | grep -E '[a]pt|[d]pkg'        # a real upgrade running? wait for it
sudo fuser -v /var/lib/dpkg/lock-frontend
```
Only if no apt/dpkg process exists: `sudo rm /var/lib/apt/lists/lock` et al.,
then `sudo dpkg --configure -a`. Never delete locks while an upgrade is live.

**GPG / NO_PUBKEY**:

```bash
sudo apt-key list 2>/dev/null           # legacy
ls /etc/apt/sources.list.d/
sudo apt-get update 2>&1 | grep -i 'NO_PUBKEY\|not signed'
```
Fetch the key from the vendor's documented URL and place it in
`/usr/share/keyrings/`, then reference it with `signed-by=` in the source
line. Do **not** pipe arbitrary keys from a search result into `apt-key add`.

## Fedora / RHEL (dnf)

```bash
sudo dnf check
sudo dnf distro-sync                   # align installed versions with repos
sudo dnf clean all && sudo dnf makecache
sudo dnf repoquery --unsatisfied       # what cannot be resolved
```

**Interrupted transaction**: `sudo dnf history` → `sudo dnf history undo <id>`
is safer than deleting the rpmdb. If the rpmdb itself is corrupt:
`sudo rpm --rebuilddb`.

**Lock**: `sudo fuser -v /var/cache/dnf/*.lock`, or wait — dnf takes a lock for
the whole transaction.

## Arch (pacman)

```bash
sudo pacman -Sy --needed archlinux-keyring   # fix keyring FIRST
sudo pacman -Syu                             # partial upgrades are unsupported
sudo pacman -Dk                              # check local database consistency
sudo pacman -Qkk                             # verify installed files
```

`error: failed to commit transaction (conflicting files)` → `sudo pacman -Qo
<file>` tells you which package owns it; never `--overwrite` before knowing.

## Universal safety rules

1. Read the error text: `E:` / `error:` lines name the package and the reason.
2. Never `--force`/`--nodeps` to "make it install" — that leaves a system that
   cannot be upgraded later.
3. Before removing a package tree, check reverse dependencies:
   `apt-cache rdepends <pkg>` / `dnf repoquery --whatrequires <pkg>` /
   `pacman -Qi <pkg>` (`Required By`).
4. Take a snapshot first when available: `timeshift --create` (btrfs/LVM),
   `sudo snapper create`, or at minimum `dpkg --get-selections > /root/pkglist`.

## Report

Say which manager, which database state was wrong, the repair command that
fixed it, and whether anything still needs `--fix-broken` / `distro-sync`.
If the repair needs a reboot or a reinstall, say so explicitly.
