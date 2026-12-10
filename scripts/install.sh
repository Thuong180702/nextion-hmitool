#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
NO_PLUGIN=0
TARGETS="auto"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-plugin) NO_PLUGIN=1; shift ;;
        --targets) TARGETS="${2:-auto}"; shift 2 ;;
        --targets=*) TARGETS="${1#*=}"; shift ;;
        *) echo "Unknown option: $1" >&2; exit 1 ;;
    esac
done

PY_BIN="$(command -v python3 || command -v python || true)"
if [[ -z "$PY_BIN" ]]; then
    echo "ERROR: Python 3.9+ not found." >&2
    exit 1
fi

echo "=== Installing hmitool from: ${REPO_ROOT} ==="
VENV_DIR="${REPO_ROOT}/.venv"
if [[ ! -x "${VENV_DIR}/bin/python" ]]; then
    "$PY_BIN" -m venv "$VENV_DIR"
fi

"${VENV_DIR}/bin/python" -m pip install --upgrade pip
"${VENV_DIR}/bin/python" -m pip install -e "$REPO_ROOT"

install_skill_file() {
    local dest_dir="$1"
    local label="$2"
    mkdir -p "$dest_dir"
    sed "s|<plugin_root>|${REPO_ROOT}|g" "${REPO_ROOT}/skills/nextion-hmitool/SKILL.md" > "${dest_dir}/SKILL.md"
    echo "Installed skill for ${label}: ${dest_dir}/SKILL.md"
}

if [[ "$NO_PLUGIN" -eq 0 ]]; then
    RESOLVED=""
    if [[ "$TARGETS" == "all" ]]; then
        RESOLVED="antigravity claude codex"
    elif [[ "$TARGETS" == "auto" ]]; then
        [[ -d "${HOME}/.gemini" ]] && RESOLVED="${RESOLVED} antigravity"
        [[ -d "${HOME}/.claude" ]] && RESOLVED="${RESOLVED} claude"
        [[ -d "${HOME}/.codex" ]]  && RESOLVED="${RESOLVED} codex"
        [[ -z "${RESOLVED// /}" ]] && RESOLVED="antigravity"
    else
        RESOLVED="${TARGETS//,/ }"
    fi

    echo "Installing AI plugin/skills for:${RESOLVED}"
    for target in $RESOLVED; do
        case "$target" in
            antigravity)
                PLUGINS_ROOT="${HOME}/.gemini/config/plugins"
                PLUGIN_TARGET="${PLUGINS_ROOT}/hmitool"
                mkdir -p "$PLUGINS_ROOT"
                if [[ "$REPO_ROOT" != "$PLUGIN_TARGET" ]]; then
                    rm -rf "$PLUGIN_TARGET"
                    mkdir -p "$PLUGIN_TARGET"
                    for rel in plugin.json .claude-plugin skills rules hmitool scripts hmitool.bat hmitool.sh pyproject.toml README.md; do
                        if [[ -e "${REPO_ROOT}/${rel}" ]]; then
                            cp -R "${REPO_ROOT}/${rel}" "${PLUGIN_TARGET}/${rel}"
                        fi
                    done
                    find "$PLUGIN_TARGET" -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
                    echo "Installed Antigravity plugin: ${PLUGIN_TARGET}"
                fi
                ;;
            claude)
                install_skill_file "${HOME}/.claude/skills/nextion-hmitool" "Claude Code"
                ;;
            codex)
                install_skill_file "${HOME}/.codex/skills/nextion-hmitool" "Codex"
                ;;
            *)
                echo "ERROR: Invalid target '${target}'. Use: auto, all, antigravity, claude, codex." >&2
                exit 1
                ;;
        esac
    done
fi

echo ""
echo "=== Running hmitool doctor ==="
(cd "$REPO_ROOT" && "${VENV_DIR}/bin/python" -m hmitool doctor)
echo ""
echo "Tip: add '${VENV_DIR}/bin' to your PATH to run 'hmitool' anywhere."
