#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! python3 -c 'import sys,sqlite3;sys.exit(sys.version_info < (3,10))' 2>/dev/null; then
    echo "需要 Python 3.10 或更新版和标准库 sqlite3，请安装后重试。" >&2
    exit 1
fi
exec python3 -B app/launch.py "$@"
