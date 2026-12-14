import json
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from quantlab.snapshots import Partition, digest


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        dev = self.root / "dev"
        dev.mkdir()
        self.file = dev / "fixture.json"
        self.records = [{"day": "2020-03-02", "price": 1000}]
        self.file.write_text(json.dumps(self.records))
        self.sha = digest(self.file.read_bytes())
        self.source = Partition(dev, date(2019, 1, 1), date(2021, 12, 31))

    def test_exact_snapshot(self):
        self.assertEqual(self.source.read("fixture", self.sha), self.records)
        self.file.write_text("[]")
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.source.read("fixture", self.sha)

    def test_path_or_link_never_resolves(self):
        other = self.root / "secret.json"
        other.write_bytes(self.file.read_bytes())
        (self.file.parent / "alias.json").symlink_to(other)
        (self.file.parent / "hard.json").hardlink_to(other)
        for name in ("../secret", str(other.with_suffix("")), "alias", "hard", "a/b", "a.json"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.source.read(name, self.sha)
        link = self.root / "link"
        link.symlink_to(self.file.parent)
        with self.assertRaises(ValueError):
            Partition(link, self.source.start, self.source.end).read("fixture", self.sha)

    def test_date_guard_and_strict_json(self):
        for raw in ('[{"day":"2022-01-01"}]', '[{"day":"2020-03-02","day":"2019-01-02"}]',
                    '[{"day":"2020-03-02","price":NaN}]', '[]', '[{}]', '{}', '[null]'):
            self.file.write_text(raw)
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                self.source.read("fixture", digest(raw.encode()))
