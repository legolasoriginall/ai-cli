#!/usr/bin/env bash
# Print the largest filesystems that are over a threshold, with big directories.
# Usage: disk-report.sh [mount] [min_percent]
set -euo pipefail

mount="${1:-/}"
min="${2:-80}"

echo "== filesystems (mount=$mount, warn at ${min}%)"
df -hT -x tmpfs -x devtmpfs -x squashfs | awk -v m="$min" '
    NR == 1 { print; next }
    { u = $6 + 0; if (u >= m) print "  !! " $0; else print "     " $0 }'

if ! df -h "$mount" >/dev/null 2>&1; then
    echo "error: $mount is not a filesystem" >&2
    exit 1
fi

echo
echo "== biggest directories under $mount (one filesystem)"
du -xhd1 "$mount" 2>/dev/null | sort -h | tail -15

echo
echo "== deleted-but-open files larger than 100 MB (they still hold space)"
if command -v lsof >/dev/null 2>&1; then
    lsof +L1 2>/dev/null | awk 'NR == 1 || $7 > 104857600' | head -15
else
    echo "  (lsof not installed)"
fi

echo
echo "== inode usage (100% here means many small files, not a big file)"
df -i "$mount"
