#!/bin/zsh
set -eu
cd -- "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
for runtime in .venv/bin/python python3.11 python3; do
    if "$runtime" -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
        if ! "$runtime" -c 'import fastapi, uvicorn, duckdb' 2>/dev/null; then
            echo '工作台依赖尚未安装。请在仓库根目录执行：'
            echo '  .venv/bin/python -m ensurepip --upgrade'
            echo '  .venv/bin/python -m pip install -r requirements-workbench.txt'
            echo '或使用 uv：uv pip install --python .venv/bin/python -r requirements-workbench.txt'
            read -r "?按回车关闭..."
            exit 1
        fi
        exec "$runtime" -m server.cli --open
    fi
done
echo '工作台需要 Python 3.11 或更新版本。请安装 Python 后再双击此文件。' >&2
exit 1
