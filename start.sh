#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if command -v python3 >/dev/null 2>&1; then
    exec python3 "$root/init_env.py" --launch "$@"
fi
if command -v python >/dev/null 2>&1; then
    exec python "$root/init_env.py" --launch "$@"
fi
echo "Install CPython 3.11–3.14 (including venv) first." >&2
exit 1
