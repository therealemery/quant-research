"""Exercise settings through HTTP on both sides without using a real key."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest

from fastapi.testclient import TestClient

from server.main import create_app


class ModelSetupTests(unittest.TestCase):
    def test_verify_then_activate(self):
        requests = []

        class Provider(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, self.headers.get("Authorization"), payload))
                content = json.dumps(dict(intent="chat", reply="欢迎使用"))
                if payload["model"] == "bad":
                    content = "OK"
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

        provider = HTTPServer(("127.0.0.1", 0), Provider)
        self.addCleanup(provider.server_close)
        Thread(target=provider.serve_forever, args=(.01,), daemon=True).start()
        self.addCleanup(provider.shutdown)
        with tempfile.TemporaryDirectory() as root:
            client = TestClient(create_app(Path(root), "synthetic"))
            self.assertFalse(client.get("/api/overview").json()["model"]["verified"])
            payload = dict(base=f"http://127.0.0.1:{provider.server_port}/v1", key="fake-secret",
                           model="structured", verify=True)
            response = client.post("/api/model", json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertNotIn("fake-secret", response.text)
            active = response.json()["model"]
            self.assertTrue(active["verified"])
            path, auth, body = requests[0]
            self.assertEqual((path, auth), ("/v1/chat/completions", "Bearer fake-secret"))
            self.assertEqual(json.loads(body["messages"][1]["content"])["history"], [])
            rejected = client.post("/api/model", json=dict(payload, model="bad", key=""))
            self.assertEqual(rejected.status_code, 400)
            self.assertEqual(client.get("/api/model").json()["model"], active)
            self.assertEqual(client.get("/api/overview").json()["runs"], 0)
            self.assertFalse(client.delete("/api/model").json()["model"]["verified"])
