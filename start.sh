#!/bin/sh
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
supported() {
    command -v "$1" >/dev/null 2>&1 &&
        "$1" -I -c 'import sys;raise SystemExit(not (sys.implementation.name=="cpython" and sys.version_info[:2]>=(3,11) and sys.platform=="linux"))' >/dev/null 2>&1
}
if [ -n "${SEB_PYTHON:-}" ]; then
    if supported "$SEB_PYTHON"; then
        exec "$SEB_PYTHON" "$root/init_env.py" --launch "$@"
    fi
    echo "SEB_PYTHON is not supported; choose CPython 3.11 or newer." >&2
    exit 1
fi
for candidate in python3 python python3.15 python3.14 python3.13 python3.12 python3.11; do
    if supported "$candidate"; then
        exec "$candidate" "$root/init_env.py" --launch "$@"
    fi
done
echo "Install CPython 3.11 or newer (including venv) first." >&2
exit 1
