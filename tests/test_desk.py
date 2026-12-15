import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from quantlab import desk

DRAFT = dict(title="合成偏离", hypothesis="双倍成本后增厚", thresholds=[300, 100],
             max_trials=3, min_t=2, min_periods=40, min_dsr=0.95)


class DeskTests(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / "desk.sqlite"

    def act(self, kind, **payload):
        return desk.action(self.path, kind, payload)

    def test_initial_seed_once_and_reconciled_evidence(self):
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(desk.state, [self.path] * 2)
        self.assertEqual(a, b)
        self.assertEqual(len(a["plans"]), 1)
        self.assertEqual(len(a["trials"]), 2)
        for trial in a["trials"]:
            details = trial["details"]
            self.assertIsNone(trial["error"])
            self.assertEqual(len(trial["curve"]), details["days"])
            self.assertEqual(len(trial["fills"]), details["fills"])
            self.assertEqual(trial["curve"][-1]["increment"], details["net_fen"])
            for day in trial["curve"]:
                self.assertEqual(day["equity"] - day["hold"], day["increment"])
        json.dumps(a, allow_nan=False)

    def test_register_run_freeze(self):
        first = self.act("create", **DRAFT)
        family = first["family"]
        self.assertNotEqual(self.act("create", **DRAFT)["family"], family)
        model = desk.state(self.path)
        self.assertEqual(model["plans"][0]["source"], DRAFT["title"])
        self.assertFalse(model["trials"])
        self.assertEqual(len(model["specs"]), 4)
        report = self.act("run", family=family)
        self.assertEqual(report["stopped"], "candidate")
        self.assertEqual(self.act("run", family=family), report)
        with self.assertRaises(ValueError):
            self.act("freeze", id=report["steps"][0]["id"])
        frozen = self.act("freeze", id=report["steps"][1]["id"])
        self.assertEqual(frozen["family"], family)
        with self.assertRaises(ValueError):
            self.act("run", family=family)

    def test_interrupt_error_and_recover(self):
        family = self.act("create", **(DRAFT | {"max_trials": 4}))["family"]
        with self.assertRaises(ValueError):
            self.act("recover", family=family, reason="not running")
        with patch("research.evaluate", side_effect=RuntimeError("failure")):
            with self.assertRaises(RuntimeError):
                self.act("run", family=family)
        with patch("research.evaluate", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.act("run", family=family)
        self.act("recover", family=family, reason="worker stopped")
        error, interrupted, *others = desk.state(self.path)["trials"]
        self.assertIn("failure", error["error"])
        self.assertIsNone(error["details"])
        self.assertEqual(interrupted["error"], "worker stopped")
        self.assertEqual(len(others), 2)

    def test_stale_history_has_no_fabricated_fills(self):
        candidate = desk.state(self.path)["trials"][-1]["spec_id"]
        db = sqlite3.connect(self.path)
        with db:
            db.execute("UPDATE trials SET data_sha256='wrong'")
        db.close()
        for row in desk.state(self.path)["trials"]:
            self.assertEqual((row["curve"], row["fills"]), ([], []))
            self.assertTrue(row["error"])
        with self.assertRaises(ValueError):
            self.act("freeze", id=candidate)

    def test_tampered_archive_cannot_freeze(self):
        candidate = desk.state(self.path)["trials"][-1]["spec_id"]
        db = sqlite3.connect(self.path)
        with db:
            db.execute("UPDATE decisions SET body = body || ' '")
        db.close()
        with self.assertRaises(ValueError):
            self.act("freeze", id=candidate)
        self.assertIsNone(desk.state(self.path)["families"][0]["frozen"])

    def test_invalid_payloads(self):
        for change in (dict(dataset="custom"), dict(max_trials=1), dict(min_periods=True),
                       dict(thresholds=[1, 1]), dict(thresholds=[]), dict(thresholds=[False]),
                       dict(thresholds=[2001]), dict(min_dsr=1), dict(min_t=float("nan")),
                       dict(title="  "), dict(hypothesis="bad\x00text")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.act("create", **(DRAFT | change))
        for kind, body in [("run", {"family": "../outside"}), ("pilot", {"path": "/tmp"}),
                           ("freeze", {}), ("history", {}), ("recover", {"family": "x", "reason": ""})]:
            with self.assertRaises(ValueError):
                self.act(kind, **body)

    def test_pilot_isolated_and_filtered(self):
        before = desk.state(self.path)
        report = self.act("pilot")
        self.assertTrue(report["synthetic"])
        self.assertEqual(report["paper"]["replayed_days"], 15)
        self.assertEqual(report["paper"]["live_venue"], "denied")
        self.assertEqual(report["final_review"], {"verdict": "PASS", "second_attempt": "denied"})
        self.assertNotIn("holdout", json.dumps(report))
        self.assertEqual(before, desk.state(self.path))
