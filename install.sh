#!/usr/bin/env bash
# One-command installer for ai-cli
set -euo pipefail

SOURCE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="${PREFIX:-/usr/local}"

if [[ "$(id -u)" -ne 0 && "$PREFIX" == "/usr/local" ]]; then
    PREFIX="$HOME/.local"
fi

echo "Installing ai-cli to '$PREFIX' ..."

python3 -m pip install --break-system-packages -r "$SOURCE_DIR/requirements.txt"

mkdir -p "$PREFIX/bin" "$PREFIX/lib/ai"
install -m 0755 "$SOURCE_DIR/ai" "$PREFIX/bin/ai"
install -m 0644 "$SOURCE_DIR/ai_engine.py" "$PREFIX/lib/ai/ai_engine.py"
install -m 0644 "$SOURCE_DIR/ai_utils.py" "$PREFIX/lib/ai/ai_utils.py"

echo "Installed: $PREFIX/bin/ai"
echo "Try: ai --help"
