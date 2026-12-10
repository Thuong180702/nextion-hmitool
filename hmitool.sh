#!/usr/bin/env bash
set -euo pipefail

HMITOOL_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="${HMITOOL_ROOT}${PYTHONPATH:+:${PYTHONPATH}}"
export PYTHONIOENCODING=utf-8
export PYTHONUNBUFFERED=1

if [[ -n "${HMITOOL_PYTHON:-}" && -x "${HMITOOL_PYTHON}" ]]; then
    exec "${HMITOOL_PYTHON}" -m hmitool "$@"
elif [[ -x "${HMITOOL_ROOT}/.venv/bin/python" ]]; then
    exec "${HMITOOL_ROOT}/.venv/bin/python" -m hmitool "$@"
elif command -v python3 >/dev/null 2>&1; then
    exec python3 -m hmitool "$@"
elif command -v python >/dev/null 2>&1; then
    exec python -m hmitool "$@"
else
    echo "ERROR: Python 3.9+ not found. Install Python and run: bash scripts/install.sh" >&2
    exit 1
fi
