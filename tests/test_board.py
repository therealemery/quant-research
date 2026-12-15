import hashlib
import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import research
from quantlab.board import collect, render
from quantlab.permits import ReviewVault


class BoardTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.path = self.folder / "ledger.sqlite3"
        db = research.connect(self.path)
        plan = json.loads((research.ROOT / "examples/t0-plan.json").read_text(encoding="utf-8"))
        self.plan = dict(plan, max_trials=5, hypothesis="<script>alert(1)</script> 偏离回归")
        self.family = plan["family"]
        with patch.object(research, "evaluate", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                research.cycle(db, self.plan)
        with patch.object(research, "evaluate", side_effect=RuntimeError("worker lost")):
            with self.assertRaises(RuntimeError):
                research.cycle(db, self.plan, recover="worker exited")
        research.cycle(db, self.plan)
        legacy = json.loads((research.ROOT / "examples/t0-budget.json").read_text(encoding="utf-8"))
        research.register(db, legacy)
        research.run(db, legacy["id"])
        self.summaries = {name: research.summary(db, name) for name in (self.family, legacy["family"])}
        self.decisions = [dict(r) for r in db.execute("SELECT * FROM decisions ORDER BY trial")]
        db.close()
        self.html = render(self.path)

    def test_every_trial_and_failure_reason_is_shown(self):
        model = collect(self.path)
        self.assertEqual([(t["number"], t["status"], t["decision"]) for t in model["trials"]],
                         [(1, "INTERRUPTED", None), (2, "ERROR", None), (3, "COMPLETED", "DEMOTE"),
                          (4, "COMPLETED", "CANDIDATE"), (5, "COMPLETED", None)])
        for number in range(1, 6):
            self.assertEqual(self.html.count(f'id="trial-{number}"'), 1)
        for text in ("worker exited", "worker lost", "weak_evidence", "INTERRUPTED", "ERROR", "DEMOTE",
                     "CANDIDATE"):
            self.assertIn(text, self.html)

    def test_totals_match_the_ledger(self):
        model = collect(self.path)
        self.assertEqual(len(model["families"]), 2)
        for family in model["families"]:
            ledger = self.summaries[family["name"]]
            self.assertEqual((family["max_trials"], family["remaining"], family["frozen"]),
                             (ledger["max_trials"], ledger["remaining"], ledger["frozen"]))
            self.assertEqual(sum(family["statuses"].values()), len(ledger["trials"]))
            self.assertEqual(family["decisions"].get("CANDIDATE", 0),
                             sum(t["decision"] == "CANDIDATE" for t in ledger["trials"]))
            self.assertIn(f'<td>{family["remaining"]} / {family["max_trials"]}</td>', self.html)
        self.assertEqual(model["families"][0]["statuses"], {"COMPLETED": 2, "ERROR": 1, "INTERRUPTED": 1})

    def test_each_trial_traces_to_evidence_and_versions(self):
        for trial in self.summaries[self.family]["trials"]:
            for key in ("spec_sha256", "code_sha256", "data_sha256"):
                self.assertIn(trial[key], self.html)
        for decision in self.decisions:
            self.assertIn(decision["sha256"], self.html)
            self.assertIn(json.loads(decision["body"])["evidence"]["evaluator_sha256"], self.html)
        self.assertIn('href="#spec-demo-t0-gap-100"', self.html)
        self.assertIn('id="spec-demo-t0-gap-100"', self.html)
        self.assertIn("threshold_bps", self.html)
        self.assertNotIn("<script>", self.html)
        self.assertIn("&lt;script&gt;", self.html)

    def test_read_only_without_filters(self):
        before = hashlib.sha256(self.path.read_bytes()).hexdigest()
        os.chmod(self.path, 0o444)
        self.assertEqual(render(self.path), self.html)
        self.assertEqual(hashlib.sha256(self.path.read_bytes()).hexdigest(), before)
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), ["ledger.sqlite3"])
        for function in (collect, render):
            self.assertEqual(list(inspect.signature(function).parameters), ["path"])
        cli = [sys.executable, str(research.ROOT / "research.py"), "--db", str(self.path), "board"]
        self.assertTrue(subprocess.check_output(cli, text=True).startswith("<!doctype html>"))
        for extra in ("--best", "--top=1", "4"):
            self.assertNotEqual(subprocess.run(cli + [extra], capture_output=True).returncode, 0)

    def test_no_final_review_material(self):
        vault = ReviewVault(self.folder / "private" / "review.sqlite3")
        token = vault.authorize(candidate="c" * 64, snapshot="d" * 64, scope="board-final", reviewer="audit")
        html = render(self.path)
        for secret in (token, hashlib.sha256(token.encode()).hexdigest(), "d" * 64, "board-final", "PASS"):
            self.assertNotIn(secret, html)
        self.assertEqual(html, self.html)

    def test_missing_or_old_ledger_is_refused(self):
        with self.assertRaises(ValueError):
            render(self.folder / "absent.sqlite3")
        self.assertFalse((self.folder / "absent.sqlite3").exists())
        old = self.folder / "old.sqlite3"
        import sqlite3
        db = sqlite3.connect(old)
        db.execute("CREATE TABLE trials(number INTEGER PRIMARY KEY)")
        db.close()
        with self.assertRaisesRegex(ValueError, "upgrade"):
            render(old)
