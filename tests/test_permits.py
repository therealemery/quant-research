import sqlite3
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest

from quantlab.permits import ReviewVault


class PermitTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "private" / "review.db"
        self.vault = ReviewVault(self.path)
        self.binding = dict(candidate="a" * 64, snapshot="b" * 64, scope="toy-final")

    def test_bind_and_consume_before_read(self):
        token = self.vault.authorize(**self.binding, reviewer="human")
        for bad in (dict(candidate="c"*64), dict(snapshot="d"*64), dict(scope="other")):
            with self.assertRaises(PermissionError):
                self.vault.consume(token, **(self.binding | bad))
        with self.assertRaises(PermissionError):
            self.vault.consume("wrong", **self.binding)
        self.vault.consume(token, **self.binding)
        with self.assertRaises(PermissionError):
            self.vault.consume(token, **self.binding)
        self.assertEqual([r["event"] for r in self.vault.events()],
                         ["AUTHORIZED", "DENIED", "DENIED", "DENIED", "DENIED", "CONSUMED", "DENIED"])
        self.assertNotIn(token.encode(), self.path.read_bytes())
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_no_renaming_or_candidate_swaps(self):
        self.vault.authorize(**self.binding, reviewer="audit")
        for bad in (dict(scope="renamed"), dict(snapshot="c"*64), dict(candidate="d"*64)):
            with self.assertRaises(PermissionError):
                self.vault.authorize(**(self.binding | bad), reviewer="audit")
        self.assertEqual([row["event"] for row in self.vault.events()].count("DENIED"), 3)

    def test_competing_consumers(self):
        token = self.vault.authorize(**self.binding, reviewer="audit")

        def worker(_):
            try:
                ReviewVault(self.path).consume(token, **self.binding)
                return True
            except PermissionError:
                return False

        with ThreadPoolExecutor(2) as pool:
            self.assertCountEqual(pool.map(worker, range(2)), [True, False])

    def test_refuse_invalid_fields(self):
        with self.assertRaises(ValueError):
            self.vault.authorize(**self.binding, reviewer="")
        with self.assertRaises(ValueError):
            self.vault.authorize(**(self.binding | {"candidate": "../x"}), reviewer="audit")
        with self.assertRaises(PermissionError):
            self.vault.consume("x", **self.binding)
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM permits").fetchone()[0], 0)
