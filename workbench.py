"""Local, same-origin research desk. No LAN binding or general file serving."""
import argparse
import errno
import hashlib
import json
import re
import threading
import webbrowser
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from quantlab import assistant, factor_view

ROOT = Path(__file__).resolve().parent
DEFAULT_ROOT = ROOT / ".local" / "workbench"
HOST = "127.0.0.1"
MAX_BYTES = 128 * 1024

ASSETS = {
    "/chart.js": ("chart.js", "text/javascript"),
    "/": ("index.html", "text/html"),
    "/app.js": ("app.js", "text/javascript"),
    "/style.css": ("style.css", "text/css"),
}
POLICY = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
          "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def _message(error: ValueError) -> str:
    text = str(error)
    if re.fullmatch(r"[一-龥].{0,200}", text):
        return text
    return {
        "Unknown or frozen family": "课题不存在或已经冻结。请刷新列表。",
        "Expected a verified development candidate": "仅能冻结已通过开发验证的候选。",
        "No running trial to recover": "暂无可恢复的中断试验。",
        "Invalid budget or statistical criteria": "请检查试验预算和统计门槛。",
        "Use 1–20 distinct integer thresholds in 1–2000 bp":
            "请提供 1 至 20 个不同的整数阈值，每个阈值应在 1 至 2000 bp 之间。",
        "Plan checksum mismatch": "计划校验失败，请核对本地账本。",
    }.get(text, "操作无法完成，请检查输入和当前实验状态。")


def identity(db: Path) -> str:
    """Distinguish the requested workbench from another listener or a demo instance."""
    return hashlib.sha256(str(db.resolve()).encode()).hexdigest()[:24]


def already_running(port: int, db: Path) -> bool:
    client = HTTPConnection(HOST, port, timeout=2)
    try:
        client.request("GET", "/")
        response = client.getresponse()
        return response.status == 200 and response.getheader("X-Quant-Desk") == identity(db)
    except (OSError, HTTPException):
        return False
    finally:
        client.close()


def _unique(pairs: list) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return obj


def _json(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, allow_nan=False).encode("utf-8")


class Server(ThreadingHTTPServer):
    def __init__(self, port: int, db: Path, desk, web: Path = ROOT / "web"):
        self.db = db
        self.web = web
        self.desk = desk
        self.assistant = assistant.Assistant()
        self.marker = identity(db)
        self.lock = threading.Lock()
        super().__init__((HOST, port), Handler)
        self.authority = f"{HOST}:{self.server_port}"
        self.url = f"http://{self.authority}"


class Handler(BaseHTTPRequestHandler):
    server: Server
    timeout = 10

    def log_message(self, *_):
        # URLs and request bodies can contain private research context.
        pass

    def _reply(self, status: int, data: bytes, content_type: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", POLICY)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("X-Quant-Desk", self.server.marker)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def _error(self, status: int, message: str):
        self._reply(status, _json({"error": message}))

    def send_error(self, code, message=None, explain=None):
        self._error(code, "请求格式或操作方式不受支持。")

    def _allowed(self, write: bool) -> bool:
        host = self.headers.get_all("Host", [])
        origin = self.headers.get_all("Origin", [])
        site = self.headers.get_all("Sec-Fetch-Site", [])
        if (host != [self.server.authority]
                or ((write or origin) and origin != [self.server.url])
                or (write and site and site != ["same-origin"])
                or (self.path == "/api/state" and site not in ([], ["none"], ["same-origin"]))):
            self._error(403, "仅允许从本机工作台访问。请重新打开工作台。")
            return False
        # BaseHTTPRequestHandler collapses leading double slashes before dispatch.
        if self.requestline.split()[1] != self.path:
            self._error(404, "地址不存在。")
            return False
        return True

    def _api(self, kind: str | None, payload: dict | None = None):
        try:
            if kind in {"configure", "settings", "forget", "ping", "draft"}:
                result = self.server.assistant.action(kind, payload)
            elif kind == "factor" and not payload:
                result = factor_view.overview()
            else:
                with self.server.lock:
                    if kind is None:
                        result = self.server.desk.state(self.server.db)
                    else:
                        result = self.server.desk.action(self.server.db, kind, payload)
        except ValueError as exc:
            self._error(400, _message(exc))
            return
        except Exception:
            self._error(500, "操作未完成，请检查本地工作台和账本状态。")
            return
        try:
            data = _json(result)
        except (ValueError, TypeError, RecursionError):
            self._error(500, "结果格式有误，暂时无法显示。")
            return
        self._reply(200, data)

    def do_GET(self):
        if not self._allowed(False):
            return
        if self.path == "/api/state":
            self._api(None)
            return
        if self.path not in ASSETS:
            self._error(404, "地址不存在。")
            return
        filename, mime = ASSETS[self.path]
        path = self.server.web / filename
        if self.server.web.is_symlink() or path.is_symlink() or not path.is_file():
            self._error(404, "页面资源缺失，请检查安装。")
            return
        try:
            data = path.read_bytes()
        except OSError:
            self._error(500, "无法读取页面资源。")
            return
        self._reply(200, data, mime)

    def do_POST(self):
        if not self._allowed(True):
            return
        match = re.fullmatch(r"/api/([a-z][a-z0-9_-]{0,63})", self.path)
        if not match:
            self._error(404, "操作不存在。")
            return
        types = self.headers.get_all("Content-Type", [])
        if len(types) != 1 or not re.fullmatch(
            r'application/json(?:\s*;\s*charset=(?:utf-8|"utf-8"))?', types[0], re.IGNORECASE
        ):
            self._error(415, "需要 UTF-8 JSON 请求。")
            return
        lengths = self.headers.get_all("Content-Length", [])
        if ("Transfer-Encoding" in self.headers or len(lengths) != 1
                or not re.fullmatch(r"[0-9]{1,10}", lengths[0])):
            self._error(400, "请求长度无效。")
            return
        length = int(lengths[0])
        if length > MAX_BYTES:
            self._error(413, "输入过长，请缩短后重试。")
            return
        try:
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
            if len(raw) != length or not isinstance(payload, dict):
                raise ValueError
            _json(payload)  # Reject nonfinite numbers and unpaired Unicode surrogates.
        except (ValueError, RecursionError, TimeoutError):
            self._error(400, "请输入有效的 JSON 对象。")
            return
        self._api(match[1], payload)


def main():
    parser = argparse.ArgumentParser(description="启动本地量化研究工作台")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="自动打开默认浏览器")
    parser.add_argument("--demo-root", type=Path, help="使用独立演示目录")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口必须在 0 至 65535 之间。")
    from quantlab import desk

    root = args.demo_root or DEFAULT_ROOT
    db = root / "ledger.sqlite3"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if db.is_symlink():
        parser.error("账本路径不能是符号链接。")
    try:
        server = Server(args.port, db, desk)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        if not already_running(args.port, db):
            parser.error("端口已被其他服务占用，请关闭冲突服务或更换端口。")
        url = f"http://{HOST}:{args.port}/"
        print("工作台已启动", url)
        if args.open:
            webbrowser.open(url)
        return
    with server:
        print(f"工作台已启动 {server.url}/  按 Ctrl+C 关闭。", flush=True)
        if args.open:
            webbrowser.open(server.url + "/")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("工作台已关闭。")


if __name__ == "__main__":
    main()
