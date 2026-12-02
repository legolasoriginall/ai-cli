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

echo "Installing ai-cli to '$PREFIX' ..."

# Confirm venv support is available.
if ! python3 -m venv --help >/dev/null 2>&1; then
    echo "Error: python3-venv is not installed." >&2
    echo "Install it with: apt install python3-venv" >&2
    exit 1
fi

# Create or reuse the virtual environment.
if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    echo "Creating virtual environment at $VENV_DIR ..."
    if ! python3 -m venv "$VENV_DIR" 2>/dev/null; then
        # A freshly created venv can be broken: Debian strips ensurepip and
        # pyenv builds without _ssl fail to bootstrap pip.
        retry_py=""
        for candidate in /usr/bin/python3 /usr/bin/python3.12 /usr/bin/python3.11 /usr/bin/python3.10; do
            if [[ -x "$candidate" ]] && "$candidate" -m venv --help >/dev/null 2>&1; then
                retry_py="$candidate"
                break
            fi
        done
        if [[ -z "$retry_py" ]]; then
            echo "Error: python3 -m venv failed and no working interpreter was found." >&2
            echo "Install python3-venv: apt install python3 python3-venv" >&2
            exit 1
        fi
        echo "Warning: '$(command -v python3)' cannot create a working venv; retrying with $retry_py" >&2
        rm -rf "$VENV_DIR"
        "$retry_py" -m venv "$VENV_DIR"
    fi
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

pip_install() {
    "$VENV_PY" -m pip install --quiet --no-cache-dir --retries 10 --timeout 120 "$@"
}

# 1) torch from the CPU-only wheel index (~180 MB instead of ~3.3 GB of CUDA).
# 2) the rest from PyPI. requirements.txt pins `torch==...+cpu`, which PyPI does
#    not host, so it is only used as documentation — never installed directly.
attempt=1
while [[ "$attempt" -le 4 ]]; do
    deps_ok && break
    echo "  installing dependencies (attempt $attempt/4) ..." >&2
    pip_install --index-url https://download.pytorch.org/whl/cpu torch || true
    pip_install "transformers>=4.40.0" "huggingface-hub>=0.20.0" \
        "numpy" "regex" "tokenizers" "safetensors" || true
    attempt=$((attempt + 1))
    sleep 3
done

if ! deps_ok; then
    echo "Error: dependencies failed to install after 4 attempts" >&2
    echo "Retry manually with:" >&2
    echo "  $VENV_PY -m pip install --index-url https://download.pytorch.org/whl/cpu torch" >&2
    echo "  $VENV_PY -m pip install transformers huggingface-hub numpy regex tokenizers safetensors" >&2
    exit 1
fi

# Optional slimming: sympy/networkx are only needed by torch's symbolic-shape
# helpers. Older torch+transformers combinations never import them during plain
# inference, so removing them saves ~60 MB. Newer transformers (>=5) import
# torch.fx -> torch.distributed.tensor -> symbolic_shapes, which DOES import
# sympy. Removing blindly therefore breaks `ai serve` with
# "ModuleNotFoundError: No module named 'sympy'".
# Strategy: try the slim, then verify the real import path and revert if broken.
SLIM_NOTE=""
# Verify the EXACT import path the engine uses. `from transformers import
# AutoModelForCausalLM` can succeed while `pipeline(...)` still needs sympy,
# so the check must touch transformers.pipeline too.
model_import_ok() {
    "$VENV_PY" - <<'PY' >/dev/null 2>&1
from transformers import AutoTokenizer, AutoModelForCausalLM, pipeline
from transformers import TextIteratorStreamer
PY
}
if [[ "${AI_CLI_SLIM:-1}" == "1" ]] && model_import_ok; then
    "$VENV_PY" -m pip uninstall -y -q sympy networkx >/dev/null 2>&1 || true
    if model_import_ok; then
        SLIM_NOTE=" (sympy/networkx removed: not needed by this torch build)"
    else
        # Roll back: this torch/transformers pair needs them.
        pip_install sympy networkx >/dev/null 2>&1 || true
        if model_import_ok; then
            SLIM_NOTE=" (slimming skipped: this transformers version imports sympy)"
        else
            SLIM_NOTE=" (warning: model imports failed after slimming; run 'ai doctor')"
        fi
    fi
fi
if ! "$VENV_PY" -m pip check; then
    echo "Warning: pip reports dependency issues; the CLI may still work." >&2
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

# Point the CLI at the venv interpreter so `python3` in the script resolves
# to the environment that actually has torch/transformers installed.
printf -v VENV_PY_Q '%q' "$VENV_PY"
printf -v AI_ENGINE_Q '%q' "$LIB_DIR/ai_engine.py"
cat > "$LIB_DIR/env.sh" <<EOF
# Generated by install.sh — sourced by the ai launcher.
export AI_PYTHON=$VENV_PY_Q
export AI_ENGINE=$AI_ENGINE_Q
EOF

# Final sanity check: the launcher must see the bundled skills.
if [[ "$SKILL_COUNT" -gt 0 && -x "$VENV_PY" ]]; then
    FOUND=$("$VENV_PY" "$LIB_DIR/ai_helper.py" skills list 2>/dev/null | awk 'NF' | wc -l | tr -d ' ' || true)
    if [[ "${FOUND:-0}" -lt "$SKILL_COUNT" ]]; then
        echo "Warning: only ${FOUND:-0} of $SKILL_COUNT bundled skills are visible." >&2
        echo "         Run: ai skills dir" >&2
    fi
fi

echo "Installed: $PREFIX/bin/ai${SLIM_NOTE}"
echo "Skills: $SKILL_COUNT bundled (add your own with: ai skills install <dir>)"
echo "Virtualenv: $VENV_DIR"
echo "Try: $PREFIX/bin/ai --help"
case ":${PATH:-}:" in
    *":$PREFIX/bin:"*) ;;
    *) echo "Note: $PREFIX/bin is not on PATH; invoke $PREFIX/bin/ai directly or add it." ;;
esac
