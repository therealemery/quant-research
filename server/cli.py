"""Command-line entry point for the FastAPI workbench."""
from __future__ import annotations

import argparse
from pathlib import Path
import threading
import webbrowser

import uvicorn

from .main import create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="启动本地量化研究工作台")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="自动打开默认浏览器")
    parser.add_argument("--data-root", type=Path, help="数据目录（默认 .local/workbench）")
    parser.add_argument("--source", choices=("auto", "snapshot", "synthetic"), default="auto",
                        help="首次建库使用的数据来源")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 至 65535 之间")
    app = create_app(args.data_root, args.source)
    url = f"http://{args.host}:{args.port}/"
    print(f"研究工作台已启动 {url}  按 Ctrl+C 关闭。", flush=True)
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
