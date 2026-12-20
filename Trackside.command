#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PYGAME_HIDE_SUPPORT_PROMPT=1
if [ ! -x .venv/bin/python ]; then
    python_path="$(command -v python3.11 || true)"
    if [ -z "$python_path" ]; then
        python_path="/Library/Frameworks/Python.framework/Versions/3.11/bin/python3.11"
    fi
    if [ ! -x "$python_path" ]; then
        echo "Install Python 3.11 using the macOS 64-bit universal2 installer, then reopen Trackside."
        echo "https://www.python.org/downloads/release/python-3119/"
        exit 1
    fi
    "$python_path" -m venv .venv
fi
if ! cmp -s requirements.txt .venv/trackside-installed; then
    echo "Preparing Trackside in this folder. First launch needs internet access."
    .venv/bin/python -m pip install --disable-pip-version-check --only-binary=:all: -r requirements.txt
    .venv/bin/python -m pip check
    cp requirements.txt .venv/trackside-installed
fi
exec .venv/bin/python -m overdrive "$@"
