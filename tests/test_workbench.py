import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, patch

import workbench


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.db = root / "ledger.sqlite3"
        self.web = root / "web"
        self.web.mkdir()
        for name in ("index.html", "app.js", "chart.js", "style.css"):
            (self.web / name).write_text("fixture " + name, encoding="utf-8")
        self.desk = Mock()
        self.desk.state.return_value = {"state": "就绪"}
        self.desk.action.return_value = {"result": "完成"}
        self.server = workbench.Server(0, self.db, self.desk, self.web)
        worker = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        worker.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(worker.join, 3)
        self.addCleanup(self.server.shutdown)
        self.origin = self.server.url
        self.write = {"Content-Type": "application/json", "Origin": self.origin}

    def request(self, path, body=None, **headers):
        client = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            client.request("GET" if body is None else "POST", path, body=body, headers=headers)
            result = client.getresponse()
            self.assertEqual(result.getheader("Cache-Control"), "no-store")
            self.assertIsNone(result.getheader("Access-Control-Allow-Origin"))
            return result.status, result.getheader("Content-Type"), result.read().decode()
        finally:
            client.close()

    def test_private_configuration_and_factor(self):
        def post(kind, **payload):
            code, _, body = self.request("/api/" + kind, json.dumps(payload), **self.write)
            self.assertEqual(code, 200)
            self.assertNotIn("private-key", body)
            return json.loads(body)

        self.assertFalse(post("settings")["configured"])
        config = post("configure", base="https://example.org/v1", model="test", key="private-key")
        with patch("quantlab.assistant.chat", return_value="OK"):
            self.assertTrue(post("ping", revision=config["revision"])["ok"])
        self.assertFalse(post("forget")["configured"])
        with patch("quantlab.factor_view.overview", return_value={"available": False}):
            self.assertFalse(post("factor")["available"])
        self.desk.action.assert_not_called()

    def test_only_four_assets_and_state(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        for path, kind in [("/", "text/html"), ("/style.css", "text/css"), ("/chart.js", "javascript"), ("/app.js", "javascript")]:
            status, content_type, text = self.request(path)
            self.assertEqual(status, 200)
            self.assertIn(kind, content_type)
            self.assertTrue(text.startswith("fixture "))
        status, _, text = self.request("/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(text), {"state": "就绪"})
        self.desk.state.assert_called_once_with(self.db)
        self.assertTrue(workbench.already_running(self.server.server_port, self.db))
        self.assertFalse(workbench.already_running(self.server.server_port, self.db.with_name("other")))

    def test_shipped_web_assets_are_complete(self):
        web = workbench.ROOT / "web"
        for route, (name, _) in workbench.ASSETS.items():
            with self.subTest(route=route):
                path = web / name
                self.assertTrue(path.is_file(), f"missing shipped asset: {name}")
                self.assertGreater(path.stat().st_size, 0)
        index = (web / "index.html").read_text(encoding="utf-8")
        for asset in ("/chart.js", "/app.js", "/style.css"):
            self.assertIn(asset, index)
        self.assertNotIn("<script>", index)
        script = (web / "app.js").read_text(encoding="utf-8")
        self.assertNotIn("new Function", script)
        self.assertNotIn("eval(", script)

    def test_static_allowlist_and_symlink_guard(self):
        self.db.write_text("DO NOT SERVE", encoding="utf-8")
        (self.web / "app.js").unlink()
        (self.web / "app.js").symlink_to(self.db)
        for path in ("/index.html", "/../ledger.sqlite3", "/app.js", "/%2e%2e/ledger.sqlite3",
                     "/.local/workbench/ledger.sqlite3", "/api/run", "//app.js"):
            with self.subTest(path=path):
                status, _, text = self.request(path)
                self.assertEqual(status, 404)
                self.assertNotIn("DO NOT SERVE", text)

    def test_same_origin_json_only(self):
        body = b'{"count": 2}'
        for changes in ({"Origin": ""}, {"Origin": "null"}, {"Origin": "https://example.org"},
                        {"Host": "example.org"}, {"Content-Type": "text/plain"},
                        {"Sec-Fetch-Site": "cross-site"}):
            with self.subTest(changes=changes):
                status, _, text = self.request("/api/run", body, **(self.write | changes))
                self.assertIn(status, (403, 415))
                self.assertIn("error", json.loads(text))
        self.assertEqual(self.request("/api/state", Host="example.org")[0], 403)
        self.assertEqual(self.request("/api/run", body, **{"Content-Type": "application/json"})[0], 403)
        self.desk.action.assert_not_called()
        status, _, text = self.request("/api/run", body, **self.write)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(text), {"result": "完成"})
        self.desk.action.assert_called_once_with(self.db, "run", {"count": 2})

    def test_reject_ambiguous_bad_or_oversized_payloads(self):
        for raw in [b"", b"[]", b"null", b'{"a":1,"a":2}', b'{"x":NaN}', b'{"x":1e999}',
                    b'{"bad":"\xff"}', b"[" * 2000, b'{"x":"\\udfff"}']:
            with self.subTest(payload=raw[:30]):
                self.assertEqual(self.request("/api/run", raw, **self.write)[0], 400)
        oversized = self.write | {"Content-Length": str(workbench.MAX_BYTES + 1)}
        self.assertEqual(self.request("/api/run", b"", **oversized)[0], 413)
        self.assertEqual(self.request("/api/../run", b"{}", **self.write)[0], 404)
        self.desk.action.assert_not_called()

    def test_user_errors_visible_unexpected_errors_private(self):
        self.desk.action.side_effect = ValueError("参数不正确")
        status, _, text = self.request("/api/run", b"{}", **self.write)
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(text), {"error": "参数不正确"})
        self.desk.action.side_effect = ValueError("Unknown or frozen family")
        _, _, text = self.request("/api/run", b"{}", **self.write)
        self.assertIn("冻结", json.loads(text)["error"])
        self.desk.state.side_effect = RuntimeError("private credential or path")
        status, _, text = self.request("/api/state")
        self.assertEqual(status, 500)
        self.assertNotIn("private", text)
        self.assertIn("error", json.loads(text))

    def test_duplicate_start_opens_existing_workspace(self):
        args = ["workbench.py", "--demo-root", str(self.db.parent), "--port",
                str(self.server.server_port), "--open"]
        with patch("sys.argv", args), patch.dict("sys.modules", {"quantlab": Mock()}), \
                patch("workbench.webbrowser.open") as browser, patch("builtins.print"):
            workbench.main()
            browser.assert_called_once_with(self.origin + "/")

    def test_reject_duplicate_header_and_cross_site_state_read(self):
        client = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            client.putrequest("POST", "/api/run")
            for header, value in self.write.items():
                client.putheader(header, value)
            client.putheader("Content-Length", "2")
            client.putheader("Content-Length", "2")
            client.endheaders(b"{}")
            self.assertEqual(client.getresponse().status, 400)
        finally:
            client.close()
        self.assertEqual(self.request("/api/state", **{"Sec-Fetch-Site": "cross-site"})[0], 403)
        self.desk.state.assert_not_called()
        self.desk.action.assert_not_called()

    def test_api_serialized_while_assets_remain_available(self):
        active, release = threading.Event(), threading.Event()

        def action(*_):
            active.set()
            release.wait(3)
            return {"ok": True}

        self.desk.action.side_effect = action
        with ThreadPoolExecutor(2) as pool:
            post = pool.submit(self.request, "/api/run", b"{}", **self.write)
            self.assertTrue(active.wait(2))
            state = pool.submit(self.request, "/api/state")
            try:
                self.assertEqual(self.request("/app.js")[0], 200)
                self.desk.state.assert_not_called()
            finally:
                release.set()
            self.assertEqual(post.result()[0], 200)
            self.assertEqual(state.result()[0], 200)
