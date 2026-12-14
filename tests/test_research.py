import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import research


class ResearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = research.connect(Path(temp.name) / "ledger.sqlite3")
        self.addCleanup(self.db.close)
        self.spec = json.loads((research.ROOT / "examples/t0.json").read_text())
        self.name = self.spec["id"]

    def test_frozen_spec(self):
        key = research.register(self.db, self.spec)
        self.assertEqual(research.register(self.db, self.spec), key)
        with self.assertRaisesRegex(ValueError, "locked"):
            research.register(self.db, dict(self.spec, fee_bps_per_leg=30))
        self.assertEqual(research.run(self.db, self.name)["net_yuan"], 10.995)

    def test_no_external_data(self):
        for changes in ({"dataset": "holdout"}, {"path": "external"}, {"fee_bps_per_leg": -1}):
            with self.assertRaises(ValueError):
                research.register(self.db, dict(self.spec, **changes))

    def test_unregistered(self):
        with self.assertRaises(ValueError):
            research.run(self.db, self.name)

    def test_error_and_retry(self):
        research.register(self.db, self.spec)
        with patch.object(research, "evaluate", side_effect=RuntimeError("test")):
            with self.assertRaises(RuntimeError):
                research.run(self.db, self.name)
        result = research.run(self.db, self.name)
        self.assertEqual(result["double_cost_net_yuan"], 6.99)
        self.assertEqual([r[0] for r in self.db.execute("SELECT status FROM trials ORDER BY number")],
                         ["ERROR", "COMPLETED"])

    def test_cost_can_reverse_result(self):
        result = research.evaluate(dict(self.spec, fee_bps_per_leg=20))
        self.assertGreater(result["net_yuan"], 0)
        self.assertEqual(result["demo_only"], "NONPOSITIVE")
