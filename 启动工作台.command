#!/bin/zsh
set -eu
cd -- "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
for runtime in .venv/bin/python python3.11 python3; do
    if "$runtime" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        exec "$runtime" workbench.py --open
    fi
done
echo '工作台需要 Python 3.11 或更新版本。请安装 Python 后再双击此文件。' >&2
exit 1
