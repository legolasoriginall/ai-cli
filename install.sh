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
TEMP_BOOTSTRAP=""
cleanup_source() {
    if [[ -n "$TEMP_SOURCE" && -d "$TEMP_SOURCE" ]]; then
        rm -rf "$TEMP_SOURCE"
    fi
    if [[ -n "$TEMP_BOOTSTRAP" && -f "$TEMP_BOOTSTRAP" ]]; then
        rm -f "$TEMP_BOOTSTRAP"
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
    if ! "$PYTHON_BIN" -m venv "$VENV_DIR" 2>/dev/null; then
        # A freshly created venv can be broken: Debian strips ensurepip and
        # pyenv builds without _ssl fail to bootstrap pip.
        retry_py=""
        for candidate in /usr/bin/python3 /usr/bin/python3.13 /usr/bin/python3.12 /usr/bin/python3.11; do
            if [[ -x "$candidate" ]] && "$candidate" -m venv --help >/dev/null 2>&1; then
                retry_py="$candidate"
                break
            fi
        done
        if [[ -z "$retry_py" ]]; then
            echo "Error: $PYTHON_BIN -m venv failed and no working interpreter was found." >&2
            echo "Install python3-venv: apt install python3 python3-venv" >&2
            exit 1
        fi
        echo "Warning: '$PYTHON_BIN' cannot create a working venv; retrying with $retry_py" >&2
        rm -rf "$VENV_DIR"
        "$retry_py" -m venv "$VENV_DIR"
    fi
fi

VENV_PY="$VENV_DIR/bin/python"

# A venv can be created with exit 0 and still have no pip: Debian/Ubuntu ship
# ensurepip in a separate package, and an earlier half-finished install leaves
# a reusable venv whose interpreter works but whose pip does not. Retrying the
# dependency commands in that state only prints "No module named pip" over and
# over, so check once here and restore pip before doing any real work.
venv_has_pip() {
    "$VENV_PY" -m pip --version >/dev/null 2>&1
}

bootstrap_venv_pip() {
    venv_has_pip && return 0
    echo "Virtualenv has no pip; restoring it ..." >&2

    # 1) ensurepip is part of CPython on most builds.
    if "$VENV_PY" -m ensurepip --upgrade --default-pip >/dev/null 2>&1 && venv_has_pip; then
        echo "  pip restored with ensurepip" >&2
        return 0
    fi

    # 2) PyPA's get-pip.py — network is already required for the dependencies.
    if command -v curl >/dev/null 2>&1; then
        TEMP_BOOTSTRAP="$(mktemp "${TMPDIR:-/tmp}/ai-cli-get-pip.XXXXXX.py")"
        if curl -fsSL --retry 3 --retry-delay 2 https://bootstrap.pypa.io/get-pip.py \
                -o "$TEMP_BOOTSTRAP" >/dev/null 2>&1 && \
           "$VENV_PY" "$TEMP_BOOTSTRAP" >/dev/null 2>&1 && venv_has_pip; then
            echo "  pip restored with get-pip.py" >&2
            rm -f "$TEMP_BOOTSTRAP"
            TEMP_BOOTSTRAP=""
            return 0
        fi
        rm -f "$TEMP_BOOTSTRAP"
        TEMP_BOOTSTRAP=""
    fi

    # 3) A host pip can target another interpreter (pip >= 22.3).
    if "$PYTHON_BIN" -m pip --version >/dev/null 2>&1 && \
       "$PYTHON_BIN" -m pip --python "$VENV_PY" install --quiet pip >/dev/null 2>&1 && \
       venv_has_pip; then
        echo "  pip restored with the host pip" >&2
        return 0
    fi

    return 1
}

if ! bootstrap_venv_pip; then
    echo "Error: pip is missing from the virtualenv and could not be restored." >&2
    echo "  Install the venv support first: apt install python3-venv python3-pip" >&2
    echo "  Then remove the broken venv and re-run: rm -rf \"$VENV_DIR\"" >&2
    echo "  Or set AI_CLI_PYTHON to a Python 3.11+ whose ensurepip works." >&2
    exit 1
fi

# Install all dependencies inside the venv (isolated from system).
# NOTE: do NOT run `pip install --upgrade pip setuptools wheel` here — on Debian
# those packages are often apt-managed without a RECORD file and pip would
# fail with "uninstall-no-record-file". Bootstrapping above uses ensurepip into
# the venv, which is the supported way to get its own pip.
# A dead mirror turns the retry loop below into four long timeouts. Probe both
# indexes once before spending that time. A single failed URL is only a warning
# because pip may reach it through a proxy or a custom index configuration;
# fail early only when neither is reachable at all.
preflight_indexes() {
    if [[ "${AI_CLI_SKIP_PREFLIGHT:-0}" == "1" ]]; then
        echo "  dependency index preflight skipped (AI_CLI_SKIP_PREFLIGHT=1)" >&2
        return 0
    fi
    command -v curl >/dev/null 2>&1 || return 0
    local cpu_ok=0 pypi_ok=0
    if curl -fsS --max-time 8 -o /dev/null https://download.pytorch.org/whl/cpu; then cpu_ok=1; fi
    if curl -fsS --max-time 8 -o /dev/null https://pypi.org/simple/; then pypi_ok=1; fi
    if [[ "$cpu_ok" -eq 0 && "$pypi_ok" -eq 0 ]]; then
        echo "Error: neither https://download.pytorch.org/whl/cpu nor https://pypi.org/simple/ is reachable." >&2
        echo "  Check the network/proxy, or set AI_CLI_SKIP_PREFLIGHT=1 to let pip try anyway." >&2
        return 1
    fi
    [[ "$cpu_ok" -eq 1 ]] || echo "Warning: CPU-only torch index unreachable; pip may use a proxy." >&2
    [[ "$pypi_ok" -eq 1 ]] || echo "Warning: PyPI unreachable; pip may use a proxy." >&2
    return 0
}

preflight_indexes || exit 1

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

pip_install() {
    "$VENV_PY" -m pip install --quiet --no-cache-dir --retries 10 --timeout 120 "$@"
}

# 1) torch from the CPU-only wheel index (~180 MB instead of ~3.3 GB of CUDA).
# 2) the rest from PyPI. requirements.txt pins `torch==...+cpu`, which PyPI does
#    not host, so it is only used as documentation — never installed directly.
attempt=1
while [[ "$attempt" -le 4 ]]; do
    deps_ok && break
    if ! venv_has_pip; then
        echo "Error: pip disappeared from the virtualenv during installation." >&2
        echo "  Remove $VENV_DIR and re-run install.sh." >&2
        exit 1
    fi
    echo "  installing dependencies (attempt $attempt/4) ..." >&2
    pip_install --index-url https://download.pytorch.org/whl/cpu torch || true
    pip_install "transformers>=4.40.0" "huggingface-hub>=0.20.0" \
        "numpy" "regex" "tokenizers" "safetensors" || true
    attempt=$((attempt + 1))
    sleep 3
done

if ! deps_ok; then
    echo "Error: dependencies failed to install after 4 attempts" >&2
    echo "Check your connection to https://download.pytorch.org/whl/cpu and PyPI, then retry:" >&2
    echo "  $VENV_PY -m pip install --index-url https://download.pytorch.org/whl/cpu torch" >&2
    echo "  $VENV_PY -m pip install transformers huggingface-hub numpy regex tokenizers safetensors" >&2
    echo "If pip itself is missing, install python3-venv and remove $VENV_DIR first." >&2
    exit 1
fi

# torch declares sympy/networkx as required dependencies (torch >=2.5 needs
# sympy>=1.13.3 and networkx>=2.5.1), so they must stay installed. Older
# installers removed them in a "slim" mode, which made `transformers` fail with
# "ModuleNotFoundError: No module named 'sympy'"; repair such venvs instead of
# aborting on the first `pip check`.
if ! "$VENV_PY" -m pip check; then
    echo "Dependency check failed; reinstalling requirements to repair ..." >&2
    pip_install -r "$SOURCE_DIR/requirements.txt" || true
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
# Bundled skills (skills/<name>/SKILL.md + scripts). Without these the model
# has no skill catalogue and `ai skills list` prints nothing.
SKILL_COUNT=0
if [[ -d "$SOURCE_DIR/skills" ]]; then
    rm -rf "$LIB_DIR/skills"
    if ! cp -R "$SOURCE_DIR/skills" "$LIB_DIR/skills"; then
        echo "Error: could not copy bundled skills to $LIB_DIR/skills" >&2
        exit 1
    fi
    find "$LIB_DIR/skills" -type f -name '*.sh' -exec chmod 0755 {} + 2>/dev/null || true
    SKILL_COUNT=$(find "$LIB_DIR/skills" -mindepth 2 -maxdepth 2 -name SKILL.md 2>/dev/null | wc -l | tr -d ' ')
    if [[ "$SKILL_COUNT" -eq 0 ]]; then
        echo "Warning: no SKILL.md found after copying skills" >&2
    fi
fi
install -m 0755 "$SOURCE_DIR/ai" "$PREFIX/bin/ai"

# Build the offline help index once, here, so `ai kb show` is populated on the
# first run instead of demanding a manual `ai kb build`. It only runs the local
# `--help` of catalogued commands — never the network. A failure is not fatal:
# the CLI can rebuild it later.
KB_PATH="$LIB_DIR/help_index.json"
KB_COUNT=0
if [[ -x "$VENV_PY" ]]; then
    KB_COUNT=$("$VENV_PY" - "$LIB_DIR" "$KB_PATH" <<'PY' 2>/dev/null | tail -1
import sys

sys.path.insert(0, sys.argv[1])
from linux_kb import build_help_index, load_help_index

build_help_index(sys.argv[2])
print(len(load_help_index(sys.argv[2])))
PY
    ) || KB_COUNT=0
fi
[[ "$KB_COUNT" =~ ^[0-9]+$ ]] || KB_COUNT=0

# Point the CLI at the venv interpreter so `python3` in the script resolves
# to the environment that actually has torch/transformers installed.
printf -v VENV_PY_Q '%q' "$VENV_PY"
printf -v AI_ENGINE_Q '%q' "$LIB_DIR/ai_engine.py"
printf -v AI_KB_Q '%q' "$KB_PATH"
cat > "$LIB_DIR/env.sh" <<EOF
# Generated by install.sh — sourced by the ai launcher.
export AI_PYTHON=$VENV_PY_Q
export AI_ENGINE=$AI_ENGINE_Q
export AI_KB_PATH=$AI_KB_Q
EOF

# Final sanity check: the launcher must see the bundled skills.
if [[ "$SKILL_COUNT" -gt 0 && -x "$VENV_PY" ]]; then
    FOUND=$("$VENV_PY" "$LIB_DIR/ai_helper.py" skills list 2>/dev/null | awk 'NF' | wc -l | tr -d ' ' || true)
    if [[ "${FOUND:-0}" -lt "$SKILL_COUNT" ]]; then
        echo "Warning: only ${FOUND:-0} of $SKILL_COUNT bundled skills are visible." >&2
        echo "         Run: ai skills dir" >&2
    fi
fi

echo "Installed: $PREFIX/bin/ai"
echo "Skills: $SKILL_COUNT bundled (add your own with: ai skills install <dir>)"
if [[ "$KB_COUNT" -gt 0 ]]; then
    echo "Help index: $KB_COUNT commands (inspect with: ai kb show)"
else
    echo "Help index: not built (run: ai kb build)"
fi
echo "Virtualenv: $VENV_DIR"
echo "Try: $PREFIX/bin/ai --help"
case ":${PATH:-}:" in
    *":$PREFIX/bin:"*) ;;
    *) echo "Note: $PREFIX/bin is not on PATH; invoke $PREFIX/bin/ai directly or add it." ;;
esac
