"""Command-line entry point for the FastAPI workbench."""
from __future__ import annotations

import argparse
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import threading
import webbrowser

import uvicorn

from .main import VERSION, create_app, workspace_id
from .data import DEFAULT_DATA_ROOT


def desktop_port(root: Path) -> tuple[int, bool]:
    """Prefer a running compatible instance even when an earlier port is now free."""
    free = []
    for port in range(8765, 8769):
        client = HTTPConnection("127.0.0.1", port, timeout=0.5)
        try:
            client.request("GET", "/api/instance")
            response = client.getresponse()
            if response.status == 200 and json.loads(response.read(1024)) == {
                "workspace": workspace_id(root), "version": VERSION
            }:
                return port, True
        except ConnectionRefusedError:
            free.append(port)
        except (OSError, ValueError, HTTPException):
            continue
        finally:
            client.close()
    if not free:
        raise RuntimeError("工作台端口 8765 至 8768 已占用，请关闭不再使用的旧工作台。")
    return free[0], False


def main() -> None:
    parser = argparse.ArgumentParser(description="启动本地量化研究工作台")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="自动打开默认浏览器")
    parser.add_argument("--data-root", type=Path, help="数据目录（默认 .local/workbench）")
    parser.add_argument("--source", choices=("auto", "quant-data", "snapshot", "synthetic"), default="auto",
                        help="首次建库使用的数据来源")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("端口必须在 1 至 65535 之间")
    if args.open and args.host == "127.0.0.1" and args.port == 8765 and args.source == "auto":
        root = args.data_root or Path(os.environ.get("QUANT_WORKBENCH_DATA_ROOT", str(DEFAULT_DATA_ROOT)))
        args.port, running = desktop_port(root)
        if running:
            webbrowser.open(f"http://127.0.0.1:{args.port}/")
            return
    app = create_app(args.data_root, args.source)
    url = f"http://{args.host}:{args.port}/"
    print(f"研究工作台已启动 {url}  按 Ctrl+C 关闭。", flush=True)
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
