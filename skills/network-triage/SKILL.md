---
name: network-triage
description: Diagnose connectivity failures layer by layer — link, IP, DNS, route, port, then TLS/HTTP. Localises the fault instead of guessing.
when_to_use: cannot connect; connection refused; timeout; host unreachable; DNS not resolving; port closed; curl fails but ping works; network slow; packet loss; high latency; intermittent connection; interface down; no IP address
metadata:
  requires:
    bins: [ip, ss]
    os: [linux]
---

# Network triage

Always go **bottom-up** and stop at the first layer that works. Each layer has
exactly one cheap command; do not skip.

## 1. Link and interface

```bash
ip -br addr
ip -br link
```

`DOWN`/`NO-CARRIER` → the fault is local (cable, WiFi, VM NIC, `netplan`).
A missing IP (`169.254.x.x` self-assigned) → DHCP failed: `journalctl -u NetworkManager -n 50`.

## 2. Gateway and route

```bash
ip route get 1.1.1.1     # which iface/source IP would be used
ip route show default
```

No default route → nothing leaves the host. Wrong source IP → return traffic
goes elsewhere (classic on multi-homed hosts and VPNs).

## 3. Neighbours and raw reachability

```bash
ping -c 3 -W 2 <gateway>
ping -c 3 -W 2 1.1.1.1     # IP, not a name: tests internet without DNS
```

- Gateway fails → L2 problem (`ip neigh show`, ARP/ND, VLAN, WiFi auth).
- Gateway works, `1.1.1.1` fails → upstream routing/NAT/firewall.

## 4. DNS

```bash
getent hosts example.com
dig +short example.com A
dig +short example.com @1.1.1.1     # bypass local resolver
resolvectl status 2>/dev/null | head -20
```

- `getent` fails but `dig @1.1.1.1` works → broken local resolver config
  (`/etc/resolv.conf`, `systemd-resolved`, VPN pushing bad DNS).
- `getent` works but the app fails → the app caches DNS or uses a different
  resolver (containers, JVM, Go static builds).

## 5. Port reachability

```bash
ss -ltnp | grep ':443'
nc -vz -w 3 example.com 443
```

Three distinct outcomes, three distinct causes:

| Result | Meaning |
|---|---|
| `Connection refused` | something is listening-rejecting: wrong port, or a firewall with `REJECT` |
| `timed out` | packets dropped: firewall `DROP`, routing, or the host is down |
| `succeeded` | TCP is fine; the problem is above it (TLS/HTTP/app) |

Do **not** use `telnet` (often not installed); `nc -vz` or
`bash -c 'exec 3<>/dev/tcp/host/port'` work everywhere.

## 6. TLS and HTTP

```bash
curl -v --max-time 10 https://example.com/ 2>&1 | tail -30
openssl s_client -connect example.com:443 -servername example.com </dev/null 2>/dev/null | openssl x509 -noout -dates -subject
```

- Certificate expired/name mismatch → `curl` continues only with `-k`; read
  the dates from `openssl` output before suggesting that.
- `curl` fine, app fails → proxy variables (`env | grep -i proxy`), SNI, or
  client certs.

## 7. Firewall (only if a specific port is blocked)

```bash
sudo nft list ruleset 2>/dev/null | head -40     # nftables
sudo iptables -S 2>/dev/null | head -40          # legacy
sudo ufw status verbose 2>/dev/null              # Ubuntu
```

## Report

State the **last layer that succeeded**, the first that failed, and the single
command that proves it. "DNS is broken: `getent hosts example.com` returns
nothing while `dig @1.1.1.1` resolves" beats a list of ten diagnostics.
