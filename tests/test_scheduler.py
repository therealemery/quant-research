import hashlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import research

WIDE, TIGHT = "demo-t0-gap-300", "demo-t0-gap-100"


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "ledger.sqlite3"
        self.db = research.connect(self.path)
        self.addCleanup(self.db.close)
        self.plan = json.loads((research.ROOT / "examples/t0-plan.json").read_text(encoding="utf-8"))
        self.family = self.plan["family"]

    def trials(self):
        return research.summary(self.db, self.family)["trials"]

    def test_cycle_registers_evaluates_audits_and_archives_within_budget(self):
        report = research.cycle(self.db, self.plan)
        self.assertEqual([(s["id"], s["trial"], s["status"], s["decision"]) for s in report["steps"]],
                         [(WIDE, 1, "COMPLETED", "DEMOTE"), (TIGHT, 2, "COMPLETED", "CANDIDATE")])
        self.assertEqual(report["steps"][0]["reasons"], ["weak_evidence", "deflated_sharpe_low"])
        self.assertEqual((report["stopped"], report["remaining"]), ("candidate", 1))
        for row in self.db.execute("SELECT * FROM decisions ORDER BY trial"):
            self.assertEqual(hashlib.sha256(row["body"].encode()).hexdigest(), row["sha256"])
            body = json.loads(row["body"])
            self.assertEqual(sorted(body["evidence"]),
                             ["code_sha256", "data_sha256", "evaluator_sha256", "spec_sha256"])
            self.assertTrue(all(len(v) == 64 for v in body["evidence"].values()))
            self.assertEqual(body["decision"]["schema"], "development-decision-v1")
            self.assertTrue(body["decision"]["causal"])
        self.assertEqual(research.cycle(self.db, self.plan), report)
        self.assertEqual([(t["status"], t["decision"]) for t in self.trials()],
                         [("COMPLETED", "DEMOTE"), ("COMPLETED", "CANDIDATE")])

    def test_interrupted_cycle_resumes_keeps_failures_and_stops_at_the_budget(self):
        with patch.object(research, "evaluate", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                research.cycle(self.db, self.plan)
        with self.assertRaisesRegex(ValueError, "RUNNING"):
            research.cycle(self.db, self.plan)
        with patch.object(research, "evaluate", side_effect=RuntimeError("worker lost")):
            with self.assertRaises(RuntimeError):
                research.cycle(self.db, self.plan, recover="worker exited")
        report = research.cycle(self.db, self.plan)
        self.assertEqual([(t["status"], t["decision"]) for t in self.trials()],
                         [("INTERRUPTED", None), ("ERROR", None), ("COMPLETED", "DEMOTE")])
        self.assertEqual(self.trials()[0]["details"], "worker exited")
        self.assertIn("worker lost", self.trials()[1]["details"])
        self.assertEqual((report["stopped"], report["remaining"]), ("budget_exhausted", 0))
        self.assertEqual([s["id"] for s in report["steps"]], [WIDE])
        with self.assertRaisesRegex(ValueError, "exhausted"):
            research.run(self.db, TIGHT)
        self.assertEqual(len(self.trials()), 3)

    def test_completed_trial_without_a_decision_is_archived_on_resume(self):
        first = research.propose(self.db, self.plan)[0]
        research.register(self.db, first)
        research.run(self.db, first["id"])
        report = research.cycle(self.db, self.plan)
        self.assertEqual([s["trial"] for s in report["steps"]], [1, 2])
        with self.assertRaisesRegex(ValueError, "already"):
            research.archive(self.db, 1)

    def test_plan_is_locked_and_must_fit_the_budget(self):
        with self.assertRaisesRegex(ValueError, "budget"):
            research.cycle(self.db, dict(self.plan, max_trials=1))
        research.cycle(self.db, self.plan)
        for change in ({"min_t": 1.0}, {"hypothesis": "事后改写"}, {"variants": self.plan["variants"][::-1]}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "locked"):
                research.cycle(self.db, dict(self.plan, **change))
        variant = self.plan["variants"][0]
        for change in ({"path": "/data"}, {"variants": []}, {"variants": [variant, variant]},
                       {"variants": [dict(variant, threshold_bps=0)]}, {"variants": [dict(variant, extra=1)]},
                       {"dataset": "holdout"}, {"task": "shell"}, {"lags": 40}, {"min_t": float("nan")},
                       {"min_dsr": 1.0}, {"hypotheses": 1}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                research.propose(self.db, dict(self.plan, family="other", **change))
        self.assertEqual(len(self.trials()), 2)

    def test_family_cannot_test_more_hypotheses_than_it_declared(self):
        specs = research.propose(self.db, self.plan)
        self.assertEqual([s["hypotheses"] for s in specs], [2, 2])  # One per planned variant.
        report = research.cycle(self.db, self.plan)
        extra = dict(specs[0], id="demo-t0-gap-050", threshold_bps=50)
        for change, message in (({}, "hypotheses"), ({"hypotheses": 3}, "hypotheses"), ({"hypotheses": 0}, "Invalid")):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                research.register(self.db, extra | change)
        output = json.loads(self.db.execute("SELECT details FROM trials WHERE number=?",
                                            (report["steps"][-1]["trial"],)).fetchone()[0])
        self.assertEqual(output["decision"]["criteria"]["hypotheses"], 2)
        self.assertGreaterEqual(output["decision"]["statistics"]["dsr"], self.plan["min_dsr"])

    def test_changed_evaluator_is_blocked_before_any_trial(self):
        first = research.propose(self.db, self.plan)[0]
        research.register(self.db, first)
        with patch.object(research, "evaluator_digest", return_value="0" * 64):
            for attempt in (lambda: research.run(self.db, first["id"]), lambda: research.cycle(self.db, self.plan)):
                with self.assertRaisesRegex(ValueError, "Evaluator changed"):
                    attempt()
        self.assertEqual(self.trials(), [])
        with tempfile.TemporaryDirectory() as folder:
            copy = Path(shutil.copytree(research.ROOT / "quantlab", Path(folder) / "quantlab"))
            self.assertEqual(research.evaluator_digest(copy), research.evaluator_digest())
            with open(copy / "decision.py", "a") as scoring:
                scoring.write("\n# a looser threshold\n")
            self.assertNotEqual(research.evaluator_digest(copy), research.evaluator_digest())

    def test_final_review_outcomes_cannot_enter_the_ledger(self):
        research.cycle(self.db, self.plan)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE decisions SET decision='PASS' WHERE trial=2")
        self.db.rollback()
        verdict = {"decision": {"schema": "final-review-v1", "decision": "PASS"}}
        with self.db:
            self.db.execute("DELETE FROM decisions WHERE trial=2")
            self.db.execute("UPDATE trials SET details=? WHERE number=2", (json.dumps(verdict),))
        with self.assertRaises(PermissionError):
            research.archive(self.db, 2)
        self.assertEqual(self.trials()[1]["decision"], None)

    def test_freezing_a_candidate_closes_the_family(self):
        research.cycle(self.db, self.plan)
        with self.assertRaisesRegex(ValueError, "CANDIDATE"):
            research.freeze(self.db, WIDE)
        frozen = research.freeze(self.db, TIGHT)
        self.assertEqual(research.freeze(self.db, TIGHT), frozen)
        self.assertRegex(frozen["candidate_sha256"], "^[0-9a-f]{64}$")
        self.assertEqual((frozen["spec"]["threshold_bps"], frozen["trial"]), (100, 2))
        self.assertEqual(research.summary(self.db, self.family)["frozen"], TIGHT)
        extra = dict(frozen["spec"], id="demo-t0-gap-050", threshold_bps=50)
        for attempt in (lambda: research.run(self.db, WIDE), lambda: research.run(self.db, TIGHT),
                        lambda: research.register(self.db, extra)):
            with self.assertRaisesRegex(ValueError, "frozen"):
                attempt()
        self.assertEqual(len(self.trials()), 2)

    def test_version_one_ledger_upgrades_in_place(self):
        self.db.close()
        self.path.unlink()
        old = sqlite3.connect(self.path)
        old.executescript("""
        CREATE TABLE families(name TEXT PRIMARY KEY, max_trials INTEGER NOT NULL CHECK(max_trials > 0));
        CREATE TABLE specs(id TEXT PRIMARY KEY, body TEXT NOT NULL, sha256 TEXT NOT NULL,
          registered_at TEXT DEFAULT CURRENT_TIMESTAMP, family TEXT REFERENCES families(name));
        CREATE TABLE trials(number INTEGER PRIMARY KEY, spec_id TEXT NOT NULL REFERENCES specs(id),
          code_sha256 TEXT NOT NULL, status TEXT NOT NULL, details TEXT,
          started_at TEXT DEFAULT CURRENT_TIMESTAMP, finished_at TEXT, spec_sha256 TEXT, data_sha256 TEXT);
        CREATE INDEX trials_by_spec ON trials(spec_id);
        INSERT INTO families VALUES('kept', 2);
        INSERT INTO specs VALUES('old', '{}', 'original', 't', 'kept');
        INSERT INTO trials VALUES(7, 'old', 'code', 'ERROR', 'boom', 't', 't', 'spec', 'data');
        PRAGMA user_version=1;
        """)
        old.close()
        for _ in range(2):
            db = research.connect(self.path)
            self.addCleanup(db.close)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
        kept = research.summary(db, "kept")
        self.assertEqual((kept["remaining"], kept["frozen"]), (1, None))
        self.assertEqual([(t["number"], t["status"], t["details"], t["decision"]) for t in kept["trials"]],
                         [(7, "ERROR", "boom", None)])
        self.assertEqual(research.cycle(db, self.plan)["steps"][0]["trial"], 8)

    def test_cli(self):
        def cli(*args):
            return json.loads(subprocess.check_output(
                [sys.executable, str(research.ROOT / "research.py"), "--db", str(self.path), *args]))
        report = cli("cycle", str(research.ROOT / "examples/t0-plan.json"))
        self.assertEqual((report["stopped"], report["remaining"]), ("candidate", 1))
        self.assertEqual(cli("freeze", TIGHT)["spec_id"], TIGHT)
        self.assertEqual(cli("summary", self.family)["frozen"], TIGHT)
