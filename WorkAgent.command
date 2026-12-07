#!/bin/bash
set -e

cd -- "$(dirname -- "$0")"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:/Library/Frameworks/Python.framework/Versions/3.12/bin"

if [[ -x .venv/bin/python ]] && .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 12))'; then
    exec .venv/bin/python __main__.py "$@"
fi

if command -v python3.12 >/dev/null 2>&1; then
    exec python3.12 __main__.py "$@"
fi

printf '%s\n' '找不到 Python 3.12，请安装 Python 3.12 后重新打开 WorkAgent。' >&2
exit 1
