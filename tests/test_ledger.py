import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import research


class LedgerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "tmp.db"
        self.spec = json.loads((research.ROOT / "examples/t0-budget.json").read_text())
        self.name = self.spec["id"]
        self.family = self.spec["family"]

    def open(self):
        db = research.connect(self.path)
        self.addCleanup(db.close)
        return db

    def test_migration(self):
        old = sqlite3.connect(self.path)
        old.executescript("""
        CREATE TABLE specs(id TEXT PRIMARY KEY, body TEXT, sha256 TEXT, registered_at TEXT);
        CREATE TABLE trials(number INTEGER PRIMARY KEY, spec_id TEXT, code_sha256 TEXT,
          status TEXT, details TEXT, started_at TEXT, finished_at TEXT);
        INSERT INTO specs VALUES('old','{}','original','t');
        INSERT INTO trials VALUES(7,'old','code','COMPLETED','{}','t','t');
        """)
        old.close()
        db = self.open()
        research.register(db, self.spec)
        self.assertEqual(research.run(db, self.name)["trial"], 8)
        self.assertEqual(self.open().execute("SELECT code_sha256 FROM trials WHERE number=7").fetchone()[0], "code")

    def test_shared_budget_and_trace(self):
        db = self.open()
        digest = research.register(db, self.spec)
        research.register(db, dict(self.spec, id="variant", fee_bps_per_leg=20))
        with self.assertRaises(ValueError):
            research.register(db, dict(self.spec, id="another", max_trials=4))
        with patch.object(research, "evaluate", side_effect=RuntimeError("test")):
            with self.assertRaises(RuntimeError):
                research.run(db, self.name)
        research.run(db, self.name)
        research.run(db, "variant")
        with self.assertRaisesRegex(ValueError, "exhausted"):
            research.run(db, self.name)
        report = research.summary(db, self.family)
        self.assertEqual(report["remaining"], 0)
        self.assertEqual([r["status"] for r in report["trials"]], ["ERROR", "COMPLETED", "COMPLETED"])
        first = report["trials"][0]
        self.assertEqual(first["spec_sha256"], digest)
        for key in ("code_sha256", "data_sha256"):
            self.assertEqual(len(first[key]), 64)

    def test_validation_and_checksum(self):
        db = self.open()
        for change in ({"family": ""}, {"max_trials": True}, {"max_trials": 0}, {"source": " "}):
            with self.assertRaises(ValueError):
                research.register(db, dict(self.spec, **change))
        research.register(db, self.spec)
        with db:
            db.execute("UPDATE specs SET body='{}'")
        with self.assertRaisesRegex(ValueError, "checksum"):
            research.run(db, self.name)

    def test_interrupted(self):
        db = self.open()
        research.register(db, self.spec)
        with patch.object(research, "evaluate", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                research.run(db, self.name)
        research.interrupt(db, 1, "worker exited")
        with self.assertRaises(ValueError):
            research.interrupt(db, 1, "duplicate")
        self.assertEqual(research.summary(db, self.family)["trials"][0]["status"], "INTERRUPTED")

    def test_last_slot(self):
        research.register(self.open(), dict(self.spec, max_trials=1))
        barrier = Barrier(2)

        def worker(_):
            db = research.connect(self.path)
            try:
                barrier.wait(timeout=5)
                research.run(db, self.name)
                return "started"
            except ValueError as exc:
                self.assertIn("exhausted", str(exc))
                return "blocked"
            finally:
                db.close()

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(worker, range(2)), ["started", "blocked"])

    def test_cli(self):
        def cli(*args):
            return subprocess.check_output([sys.executable, str(research.ROOT / "research.py"),
                                            "--db", str(self.path), *args], text=True)
        cli("register", str(research.ROOT / "examples/t0-budget.json"))
        self.assertEqual(json.loads(cli("run", self.name))["gross_yuan"], 15)
        self.assertEqual(json.loads(cli("summary", self.family))["remaining"], 2)
