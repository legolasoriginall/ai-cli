#!/usr/bin/env bash
# One-command installer for ai-cli
# Uses an isolated virtualenv to avoid PEP 668 and system package conflicts.
set -euo pipefail

# Support local `bash install.sh`, `./install.sh`, and `curl ... | bash`.
# When stdin is the script, BASH_SOURCE may be unset/empty; never expand it unsafely.
SCRIPT_PATH="${BASH_SOURCE[0]:-}"
SCRIPT_DIR=""
if [[ -n "$SCRIPT_PATH" && -f "$SCRIPT_PATH" ]]; then
    SCRIPT_DIR="$(cd "$(dirname "$SCRIPT_PATH")" && pwd)"
fi

TEMP_SOURCE=""
cleanup_source() {
    if [[ -n "$TEMP_SOURCE" && -d "$TEMP_SOURCE" ]]; then
        rm -rf "$TEMP_SOURCE"
    fi
}
trap cleanup_source EXIT

if [[ -n "$SCRIPT_DIR" && -f "$SCRIPT_DIR/ai" && -f "$SCRIPT_DIR/ai_engine.py" && -f "$SCRIPT_DIR/install.sh" ]]; then
    SOURCE_DIR="$SCRIPT_DIR"
else
    # `curl -fsSL .../install.sh | bash` has no local source tree.
    # Download the real repository archive; never pretend CWD contains ai-cli.
    command -v curl >/dev/null 2>&1 || { echo "Error: curl is required for piped installation." >&2; exit 1; }
    command -v tar >/dev/null 2>&1 || { echo "Error: tar is required for piped installation." >&2; exit 1; }
    REPO_URL="${AI_CLI_REPO_URL:-https://github.com/legolasoriginall/ai-cli}"
    REPO_REF="${AI_CLI_REPO_REF:-main}"
    REPO_URL="${REPO_URL%/}"
    ARCHIVE_URL="${AI_CLI_REPO_ARCHIVE_URL:-$REPO_URL/archive/refs/heads/$REPO_REF.tar.gz}"
    TEMP_SOURCE="$(mktemp -d "${TMPDIR:-/tmp}/ai-cli-install.XXXXXX")"
    SOURCE_DIR="$TEMP_SOURCE/src"
    mkdir -p "$SOURCE_DIR"
    echo "Downloading ai-cli source: $ARCHIVE_URL"
    curl -fsSL --retry 4 --retry-delay 2 "$ARCHIVE_URL" -o "$TEMP_SOURCE/archive.tar.gz"
    tar -xzf "$TEMP_SOURCE/archive.tar.gz" -C "$SOURCE_DIR" --strip-components=1
fi

PREFIX="${PREFIX:-/usr/local}"

if [[ "$(id -u)" -ne 0 && "$PREFIX" == "/usr/local" ]]; then
    HOME_DIR="${HOME:-}"
    if [[ -z "$HOME_DIR" ]]; then
        echo "Error: HOME is unset; set PREFIX explicitly." >&2
        exit 1
    fi
    PREFIX="$HOME_DIR/.local"
fi

VENV_DIR="${AI_CLI_VENV:-$PREFIX/lib/ai-cli/venv}"
LIB_DIR="$PREFIX/lib/ai"
# Allow distros whose default python3 is 3.10 to point at an installed 3.11+.
PYTHON_BIN="${AI_CLI_PYTHON:-python3}"

echo "Installing ai-cli to '$PREFIX' ..."

# Confirm venv support is available.
if ! "$PYTHON_BIN" -m venv --help >/dev/null 2>&1; then
    echo "Error: $PYTHON_BIN is missing or python3-venv is not installed." >&2
    echo "Install it with: apt install python3-venv" >&2
    exit 1
fi

# torch 2.15.0+cpu publishes no wheels for Python 3.10 or older, so fail
# early with a clear message instead of letting pip resolution fail later.
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    echo "Error: Python 3.11+ is required (found: $("$PYTHON_BIN" -V 2>&1))." >&2
    echo "torch 2.15.0 does not publish wheels for Python 3.10 or older." >&2
    echo "Install python3.11+ and re-run, or set AI_CLI_PYTHON to a 3.11+ interpreter." >&2
    exit 1
fi

# A reused venv may have been created with an older interpreter; refuse it
# instead of failing later during the torch install.
if [[ -x "$VENV_DIR/bin/python" ]] && \
   ! "$VENV_DIR/bin/python" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    echo "Error: existing virtualenv at $VENV_DIR uses $("$VENV_DIR/bin/python" -V 2>&1)." >&2
    echo "Python 3.11+ is required; remove it (rm -rf \"$VENV_DIR\") and re-run." >&2
    exit 1
fi

# Create or reuse the virtual environment.
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    echo "Creating virtual environment at $VENV_DIR ..."
    "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

VENV_PY="$VENV_DIR/bin/python"

# Install all dependencies inside the venv (isolated from system).
# NOTE: do NOT run `pip install --upgrade pip setuptools wheel` here — on Debian
# those packages are often apt-managed without a RECORD file and pip would
# fail with "uninstall-no-record-file". The venv pip from ensurepip is enough.
echo "Installing dependencies in venv (CPU-only build) ..."
# IMPORTANT: install torch from the official CPU-only index first. The default
# PyPI torch wheel bundles ~3.3 GB of NVIDIA CUDA libraries, which are useless
# on phones/CPU-only machines and waste mobile data. The CPU wheel is ~180 MB.
#
# Mobile networks often drop connections mid-download, which pip reports as a
# hash mismatch. Retry the whole dependency set until every import works.
# NOTE: do NOT use --ignore-installed here — it would force pip to reinstall
# torch from the default PyPI index (the huge CUDA build) a second time.
DEPS="torch, transformers, huggingface_hub, regex, numpy, tokenizers, safetensors"
deps_ok() {
    "$VENV_PY" -c "import $DEPS" >/dev/null 2>&1
}

attempt=1
while [[ "$attempt" -le 4 ]]; do
    if deps_ok; then
        break
    fi
    echo "  installing dependencies (attempt $attempt/4) ..." >&2
    "$VENV_PY" -m pip install --quiet --no-cache-dir --retries 10 --timeout 120 \
        --index-url https://download.pytorch.org/whl/cpu torch || true
    "$VENV_PY" -m pip install --quiet --no-cache-dir --retries 10 --timeout 120 \
        -r "$SOURCE_DIR/requirements.txt" || true
    attempt=$((attempt + 1))
    sleep 3
done

if ! deps_ok; then
    echo "Error: dependencies failed to install after 4 attempts" >&2
    exit 1
fi
# torch declares sympy/networkx as required dependencies (torch 2.15 needs
# sympy>=1.13.3 and networkx>=2.5.1), so they must stay installed. Older
# installers removed them in a "slim" mode, leaving reused venvs broken:
# repair those instead of aborting on the first `pip check`.
if ! "$VENV_PY" -m pip check; then
    echo "Dependency check failed; reinstalling requirements to repair ..." >&2
    "$VENV_PY" -m pip install --quiet --no-cache-dir --retries 10 --timeout 120 \
        -r "$SOURCE_DIR/requirements.txt" || true
    if ! "$VENV_PY" -m pip check; then
        echo "Error: installed dependencies are inconsistent (see pip check above)." >&2
        echo "Remove $VENV_DIR and re-run install.sh." >&2
        exit 1
    fi
fi

# Install the CLI scripts.
mkdir -p "$PREFIX/bin" "$LIB_DIR"
# Install every Python module; current ai-helper/recovery/provider modules are required.
for py in "$SOURCE_DIR"/*.py; do
    [[ -f "$py" ]] || continue
    install -m 0644 "$py" "$LIB_DIR/$(basename "$py")"
done
install -m 0755 "$SOURCE_DIR/ai" "$PREFIX/bin/ai"

# Point the CLI at the venv interpreter so `python3` in the script resolves
# to the environment that actually has torch/transformers installed.
printf -v VENV_PY_Q '%q' "$VENV_PY"
printf -v AI_ENGINE_Q '%q' "$LIB_DIR/ai_engine.py"
cat > "$LIB_DIR/env.sh" <<EOF
# Generated by install.sh — sourced by the ai launcher.
export AI_PYTHON=$VENV_PY_Q
export AI_ENGINE=$AI_ENGINE_Q
EOF

echo "Installed: $PREFIX/bin/ai"
echo "Virtualenv: $VENV_DIR"
echo "Try: $PREFIX/bin/ai --help"
case ":${PATH:-}:" in
    *":$PREFIX/bin:"*) ;;
    *) echo "Note: $PREFIX/bin is not on PATH; invoke $PREFIX/bin/ai directly or add it." ;;
esac
