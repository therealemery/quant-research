from datetime import date
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pilot
import research
from quantlab.final import final_review
from quantlab.snapshots import Partition


class FinalReviewTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.candidate = pilot.develop(self.folder)["candidate"]
        self.vault, self.holdout, self.sha = pilot.seal_holdout(self.folder)
        self.key = self.candidate["candidate_sha256"]
        self.binding = dict(candidate=self.key, snapshot=self.sha, scope=pilot.SCOPE)

    def review(self, token, **changes):
        options = dict(candidate=self.candidate, holdout=self.holdout, snapshot=pilot.SNAPSHOT,
                       snapshot_sha256=self.sha, scope=pilot.SCOPE)
        return final_review(self.vault, token, **(options | changes))

    def test_authorized_review_runs_once_and_stays_in_the_vault(self):
        token = self.vault.authorize(**self.binding, reviewer="audit")
        verdict = self.review(token)
        self.assertEqual((verdict["schema"], verdict["verdict"]), ("final-review-v1", "PASS"))
        self.assertEqual((verdict["candidate_sha256"], verdict["snapshot_sha256"]), (self.key, self.sha))
        self.assertEqual((verdict["result"]["days"], verdict["result"]["threshold_bps"]), (60, 100))
        self.assertEqual(self.vault.verdict(self.key), "PASS")
        self.assertEqual([e["event"] for e in self.vault.events()], ["AUTHORIZED", "CONSUMED", "PASS"])
        with self.assertRaises(PermissionError):
            self.review(token)
        with self.assertRaises(PermissionError):
            self.vault.authorize(**self.binding, reviewer="audit")
        ledger = (self.folder / "research" / "ledger.sqlite3").read_bytes()
        self.assertNotIn(b"final-review", ledger)
        self.assertNotIn(self.sha.encode(), ledger)
        json.dumps(verdict, allow_nan=False)

    def test_unauthorized_review_never_reads_the_holdout(self):
        token = self.vault.authorize(**self.binding, reviewer="audit")
        with patch.object(Partition, "read", side_effect=AssertionError("holdout was read")):
            for attempt in ({"token": "guess"}, {"token": ""}, {"token": None}, {"scope": "other-scope"},
                            {"snapshot_sha256": "f" * 64}):
                with self.subTest(attempt=attempt), self.assertRaises(PermissionError):
                    self.review(attempt.pop("token", token), **attempt)
        self.assertIsNone(self.vault.verdict(self.key))
        self.assertEqual(self.review(token)["verdict"], "PASS")

    def test_tampered_candidate_or_changed_evaluator_keeps_the_permit(self):
        token = self.vault.authorize(**self.binding, reviewer="audit")
        looser = dict(self.candidate, spec=dict(self.candidate["spec"], threshold_bps=25))
        swapped = dict(self.candidate, evidence=dict(self.candidate["evidence"], data_sha256="0" * 64))
        for bad in (looser, swapped, dict(self.candidate, schema="other"), {}, None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.review(token, candidate=bad)
        with patch("quantlab.final.evaluator_digest", return_value="0" * 64):
            with self.assertRaisesRegex(ValueError, "Evaluator"):
                self.review(token)
        self.assertEqual([e["event"] for e in self.vault.events()], ["AUTHORIZED"])
        self.assertEqual(self.review(token)["verdict"], "PASS")

    def test_candidate_that_fails_on_the_holdout_is_recorded_as_fail(self):
        folder = self.folder / "second"
        plan = dict(pilot.plan(), family="demo-t0-gap-tight",
                    variants=[{"id": "demo-t0-gap-025", "threshold_bps": 25}])
        candidate = pilot.develop(folder, plan)["candidate"]
        vault, holdout, sha = pilot.seal_holdout(folder)
        key = candidate["candidate_sha256"]
        token = vault.authorize(candidate=key, snapshot=sha, scope=pilot.SCOPE, reviewer="audit")
        verdict = final_review(vault, token, candidate=candidate, holdout=holdout, snapshot=pilot.SNAPSHOT,
                               snapshot_sha256=sha, scope=pilot.SCOPE)
        self.assertEqual(verdict["verdict"], "FAIL")
        self.assertIn("stress_nonpositive", verdict["result"]["decision"]["reasons"])
        self.assertEqual(vault.verdict(key), "FAIL")

    def test_verdict_needs_a_consumed_permit_and_is_written_once(self):
        token = self.vault.authorize(**self.binding, reviewer="audit")
        with self.assertRaises(PermissionError):
            self.vault.record(**self.binding, verdict="PASS", body="{}")
        self.review(token)
        for verdict in ("FAIL", "PASS"):
            with self.assertRaises(PermissionError):
                self.vault.record(**self.binding, verdict=verdict, body="{}")
        self.assertEqual(self.vault.verdict(self.key), "PASS")
        self.assertIsNone(self.vault.verdict("e" * 64))

    def test_reviewer_command_line_keeps_the_token_off_the_command_line(self):
        frozen = self.folder / "candidate.json"
        frozen.write_text(json.dumps(self.candidate, ensure_ascii=False), encoding="utf-8")

        def reviewer(*args, token=""):
            return subprocess.run([sys.executable, "-m", "quantlab.final", "--vault", str(self.vault.path), *args],
                                  input=token, capture_output=True, text=True, cwd=research.ROOT)

        bound = ["--sha", self.sha, "--scope", pilot.SCOPE]
        issued = reviewer("authorize", str(frozen), *bound, "--reviewer", "audit")
        self.assertEqual(issued.returncode, 0, issued.stderr)
        token = issued.stdout.strip()
        look = ["review", str(frozen), *bound, "--holdout", str(self.folder / "reviewer" / "holdout"),
                "--snapshot", pilot.SNAPSHOT, "--from", "2022-01-01", "--to", "2022-12-31"]
        denied = reviewer(*look, token="guess")
        self.assertNotEqual(denied.returncode, 0)
        self.assertIn("permit", denied.stderr)
        done = reviewer(*look, token=token)
        self.assertEqual(done.returncode, 0, done.stderr)
        verdict = json.loads(done.stdout)
        self.assertEqual((verdict["verdict"], verdict["candidate_sha256"]), ("PASS", self.key))
        self.assertNotEqual(reviewer(*look, token=token).returncode, 0)
        log = [json.loads(line)["event"] for line in reviewer("log").stdout.splitlines()]
        self.assertEqual(log, ["AUTHORIZED", "DENIED", "CONSUMED", "PASS", "DENIED"])
        tampered = self.folder / "tampered.json"
        tampered.write_text(json.dumps(dict(self.candidate, trial=99)), encoding="utf-8")
        for args in (["authorize", str(tampered), *bound, "--reviewer", "audit"], ["authorize", str(self.folder / "none")]):
            self.assertNotEqual(reviewer(*args).returncode, 0)
