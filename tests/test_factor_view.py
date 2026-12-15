import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from quantlab import factor_view, smart_money
from quantlab.snapshots import canonical, digest


class FactorViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        store = Path(self.tmp.name) / "snapshots" / "dev"
        store.mkdir(parents=True)
        self.snapshot = store / f"{factor_view.NAME}.json"
        self.manifest = store / f"{factor_view.NAME}.manifest.json"
        self.rows = [{"day": "2020-05-18", "code": "A", "member": True}]
        for day in (18, 19, 20, 21, 22, 25, 26, 27, 28, 29):
            self.rows.append(dict(code="A", day=f"2020-05-{day}", minute=931,
                                  open=1, close=1, volume=100, amount=100, factor=1, pre_close=1))
        self.data = canonical(self.rows)
        self.sha = digest(self.data)
        self.snapshot.write_bytes(self.data)
        self.meta = dict(name=factor_view.NAME, sha256=self.sha, bytes=len(self.data),
                         access=dict(name=factor_view.NAME, start="2020-05-18", end="2020-07-10"),
                         stats=dict(bars=10, days=10, codes=["A"]))
        self.manifest.write_bytes(canonical(self.meta))
        self.enterContext(patch.object(factor_view, "STORE", store))
        self.enterContext(patch.object(factor_view, "SHA256", self.sha))

    def test_cached_values_are_projected_and_isolated(self):
        with patch.object(smart_money, "evaluate", wraps=smart_money.evaluate) as evaluate:
            view = factor_view.overview()
            self.assertTrue(view["available"])
            self.assertEqual(view["sha256"], self.sha)
            self.assertEqual(view["stats"], dict(symbols=1, days=10, bars=10, valid=1, missing=9))
            self.assertEqual(view["rows"][0], dict(code="A", day="2020-05-18", q=None))
            self.assertEqual(view["rows"][-1], dict(code="A", day="2020-05-29", q=1.0))
            view["rows"].clear()
            self.assertEqual(len(factor_view.overview()["rows"]), 10)
            evaluate.assert_called_once_with(self.rows, beta=0.1, cutoff_pct=20, window=10)
        self.assertEqual(set(self.snapshot.parent.iterdir()), {self.manifest, self.snapshot})

    def assert_unavailable(self):
        result = factor_view.overview()
        self.assertFalse(result["available"])
        self.assertTrue(result["reason"])
        self.assertEqual(result["rows"], [])
        self.assertFalse(any(result["stats"].values()))
        self.assertNotIn(self.tmp.name, json.dumps(result))

    def test_missing_files_and_changed_manifest(self):
        self.assertTrue(factor_view.overview()["available"])
        for change in ({"sha256": "0" * 64}, {"access": {"start": "2024-01-01"}},
                       {"name": "other"}, {"stats": {"days": 20}}):
            self.manifest.write_bytes(canonical(self.meta | change))
            self.assert_unavailable()
        self.manifest.write_bytes(b"{")
        self.assert_unavailable()
        self.manifest.unlink()
        self.assert_unavailable()
        self.manifest.write_bytes(canonical(self.meta))
        self.snapshot.unlink()
        self.assert_unavailable()

    def test_changed_snapshot_and_rewritten_manifest_are_not_trust_anchors(self):
        self.assertTrue(factor_view.overview()["available"])
        changed = self.data.replace(b'"amount":100', b'"amount":101')
        self.snapshot.write_bytes(changed)
        self.assert_unavailable()
        self.manifest.write_bytes(canonical(self.meta | {"sha256": digest(changed)}))
        self.assert_unavailable()

    def test_partition_rejects_unapproved_dates(self):
        raw = self.data.replace(b"2020-05-18", b"2020-05-15")
        self.snapshot.write_bytes(raw)
        self.manifest.write_bytes(canonical(self.meta | {"sha256": digest(raw)}))
        with patch.object(factor_view, "SHA256", digest(raw)):
            self.assert_unavailable()

    def test_files_cannot_be_links(self):
        for path in (self.snapshot, self.manifest):
            other = path.with_suffix(".other")
            path.rename(other)
            path.symlink_to(other)
            self.assert_unavailable()
            path.unlink()
            path.hardlink_to(other)
            self.assert_unavailable()
            path.unlink()
            other.rename(path)
