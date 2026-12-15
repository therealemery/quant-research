import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


class AdapterAcceptance(unittest.TestCase):
    def test_command_runs_offline_without_touching_ledger(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "must-not-exist.db"
            cmd = [sys.executable, "research.py", "--db", str(path), "adapters"]
            raw = subprocess.check_output(cmd)
            self.assertEqual(raw, subprocess.check_output(cmd))
            self.assertFalse(path.exists())
            report = json.loads(raw)
        self.assertTrue(report["synthetic"])
        self.assertEqual(report["t0"]["days"][0]["residual"], -100)
        self.assertEqual(report["t0"]["days"][1]["residual"], 0)
        self.assertEqual(report["t0"]["net_fen"], -13000 - 904 - 606 - 611)
        self.assertEqual(len(report["basket"]["benchmark"]), 4)
        self.assertEqual(report["risk"]["daily"][-1]["position"], 0.5)
