#!/bin/zsh
set -eu
cd -- "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! .venv/bin/python -c 'import sys; assert sys.version_info >= (3, 11); import fastapi, uvicorn, duckdb' 2>/dev/null; then
    echo '首次启动将按 requirements-workbench.txt 安装项目依赖。'
    if command -v uv >/dev/null; then
        if [[ ! -x .venv/bin/python ]]; then
            uv venv --python 3.11 .venv
        fi
        uv pip install --python .venv/bin/python -r requirements-workbench.txt
    else
        if [[ ! -x .venv/bin/python ]]; then
            runtime=$(command -v python3.11 || command -v python3)
            "$runtime" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "需要 Python 3.11 或更新版本")'
            "$runtime" -m venv .venv
        fi
        .venv/bin/python -m ensurepip --upgrade
        .venv/bin/python -m pip install -r requirements-workbench.txt
    fi
fi
exec .venv/bin/python -m server.cli --open
