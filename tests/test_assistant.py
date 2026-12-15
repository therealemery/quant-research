from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from threading import Thread
import unittest
from unittest.mock import patch

from quantlab.assistant import Assistant


class AssistantTests(unittest.TestCase):
    def setUp(self):
        self.bot = Assistant()
        self.calls = []
        calls = self.calls

        class Stub(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                calls.append((self.path, self.headers.get("Authorization"), req))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices":[{"message":{"content": "OK"}}]}).encode())

        self.server = HTTPServer(("127.0.0.1", 0), Stub)
        self.addCleanup(self.server.server_close)
        Thread(target=self.server.serve_forever, kwargs={"poll_interval":.01}, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        self.options = dict(base=f"http://127.0.0.1:{self.server.server_port}/v1", model="demo", key="local-test")

    def test_local_provider(self):
        public = self.bot.action("configure", self.options)
        self.assertNotIn("local-test", str(public))
        self.assertFalse(self.calls)
        self.bot.action("ping", {"revision":public["revision"]})
        self.assertEqual(self.calls[0][:2], ("/v1/chat/completions","Bearer local-test"))
        self.assertEqual(set(self.calls[0][2]), {"messages","model"})
        self.bot.action("forget", {})
        with self.assertRaises(ValueError):
            self.bot.action("ping", {"revision":public["revision"]})

    def test_bad_config(self):
        for url in ("http://example.org", "https://a:b@x", "https://example.com?token=x", "file:///tmp/x"):
            with self.assertRaises(ValueError):
                self.bot.action("configure", self.options | {"base":url})

    def test_draft_needs_confirmation_and_valid_structure(self):
        rev = self.bot.action("configure", self.options)["revision"]
        payload = dict(revision=rev, idea="研究早盘偏离")
        with self.assertRaises(ValueError):
            self.bot.action("draft", payload | {"file":"x"})
        with self.assertRaises(ValueError):
            self.bot.action("draft", payload | {"revision":"stale"})
        self.assertFalse(self.calls)
        with self.assertRaises(ValueError):
            self.bot.action("draft", payload)
        proposal = {"title":"t", "hypothesis":"test", "thresholds":[100], "critique":"risk"}
        with patch("quantlab.assistant.chat", return_value=json.dumps(proposal)):
            self.assertEqual(self.bot.action("draft", payload), proposal)
        for change in ({"thresholds":[False]}, {"code":"print()"}, {"thresholds":[1,1]}):
            with patch("quantlab.assistant.chat", return_value=json.dumps(proposal | change)):
                with self.assertRaises(ValueError):
                    self.bot.action("draft", payload)
