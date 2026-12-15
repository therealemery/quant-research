import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pilot


class PilotTests(unittest.TestCase):
    def test_chain_from_candidate_to_paper_is_reproducible(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            report = pilot.run(Path(one))
            self.assertEqual(pilot.run(Path(two)), report)
            self.assertTrue((Path(one) / "board.html").read_text(encoding="utf-8").startswith("<!doctype html>"))
            self.assertNotIn("final-review", (Path(one) / "board.html").read_text(encoding="utf-8"))
        self.assertTrue(report["synthetic"])
        self.assertEqual((report["cycle"]["stopped"], report["candidate"]["spec_id"]),
                         ("candidate", "demo-t0-gap-100"))
        review = report["final_review"]
        self.assertEqual((review["verdict"], review["second_attempt"]), ("PASS", "denied"))
        self.assertEqual(review["vault_events"], ["AUTHORIZED", "CONSUMED", "PASS", "DENIED"])
        paper = report["paper"]
        self.assertEqual((paper["events"], paper["settled"], paper["pending"]), (pilot.FEED_DAYS,) * 2 + (0,))
        self.assertEqual((paper["duplicates_ignored"], paper["replayed_days"]), (1, pilot.FEED_DAYS))
        self.assertEqual(paper["live_venue"], "denied")
        self.assertFalse(paper["paused"])
        self.assertGreater(paper["fills"], 0)

    def test_command_prints_the_same_report(self):
        raw = subprocess.check_output([sys.executable, str(Path(pilot.__file__))])
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(json.loads(raw), json.loads(json.dumps(pilot.run(Path(folder)))))
