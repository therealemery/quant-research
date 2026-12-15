import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pilot
from quantlab.account import Account
from quantlab.paper import PaperBook
from quantlab.permits import ReviewVault
from quantlab.t0 import replay
from quantlab.t0_rule import CASH, SHARES, sessions


class PaperTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.candidate = pilot.develop(self.folder)["candidate"]
        self.vault = pilot.review(self.folder, self.candidate)["vault"]
        self.feed = pilot.feed()
        self.count = 0

    def book(self):
        self.count += 1
        return PaperBook.start(self.folder / f"book-{self.count}.sqlite3", candidate=self.candidate,
                               vault=self.vault)

    def test_start_needs_a_pass_and_only_simulates(self):
        with self.assertRaisesRegex(PermissionError, "simulated"):
            PaperBook.start(self.folder / "live.sqlite3", candidate=self.candidate, vault=self.vault,
                            venue="live")
        self.assertFalse((self.folder / "live.sqlite3").exists())
        with self.assertRaises(ValueError):
            PaperBook.start(self.folder / "x.sqlite3", vault=self.vault,
                            candidate=dict(self.candidate, spec=dict(self.candidate["spec"], threshold_bps=25)))
        other = self.folder / "unreviewed"
        candidate = pilot.develop(other)["candidate"]
        vault, _, _ = pilot.seal_holdout(other)
        with self.assertRaisesRegex(PermissionError, "PASS"):
            PaperBook.start(other / "book.sqlite3", candidate=candidate, vault=vault)
        failed = self.folder / "failed"
        plan = dict(pilot.plan(), family="demo-t0-gap-tight",
                    variants=[{"id": "demo-t0-gap-025", "threshold_bps": 25}])
        loser = pilot.develop(failed, plan)["candidate"]
        outcome = pilot.review(failed, loser)
        self.assertEqual(outcome["verdict"]["verdict"], "FAIL")
        with self.assertRaisesRegex(PermissionError, "PASS"):
            PaperBook.start(failed / "book.sqlite3", candidate=loser, vault=outcome["vault"])

    def test_day_end_settlement_reconciles_with_a_direct_replay(self):
        book = self.book()
        settled = []
        for number, row in enumerate(self.feed):
            self.assertTrue(book.submit(f"feed-{number}", row))
            settled += book.settle()
        days, _ = sessions(self.feed, 100)
        start = Account.open(days[0].day, SHARES, SHARES, CASH)
        direct = replay(start, days)
        self.assertEqual([s["day"] for s in settled], [r["day"] for r in self.feed])
        for record, expected in zip(settled, direct["days"]):
            self.assertEqual({k: record[k] for k in expected}, expected)
            self.assertEqual(record["venue"], "paper")
        fills = [f for s in settled for f in s["fills"]]
        self.assertEqual(fills, direct["fills"])
        self.assertTrue(fills)
        status = book.status()
        self.assertEqual(status["cash"], CASH - sum(f["quantity"] * f["price"] + f["fee"] for f in fills))
        self.assertEqual(status["shares"], SHARES + sum(f["quantity"] for f in fills))
        self.assertEqual((status["events"], status["settled"], status["pending"], status["fills"]),
                         (len(self.feed), len(self.feed), 0, len(fills)))
        self.assertEqual(status["increment"], direct["net_fen"])
        self.assertTrue(any(s["residual"] for s in settled))  # An overnight residual is carried.

    def test_duplicate_events_never_fill_twice(self):
        book = self.book()
        self.assertTrue(book.submit("feed-0", self.feed[0]))
        first = book.settle()
        for _ in range(2):
            self.assertFalse(book.submit("feed-0", self.feed[0]))
            self.assertEqual(book.settle(), [])
        self.assertEqual(book.status()["fills"], len(first[0]["fills"]))
        for event_id, row in (("feed-0", self.feed[1]), ("other-id", self.feed[0]),
                              ("feed-0", dict(self.feed[0], close=self.feed[0]["close"] - 1))):
            with self.subTest(event_id=event_id), self.assertRaises(ValueError):
                book.submit(event_id, row)
        self.assertTrue(book.submit("feed-2", self.feed[2]))
        with self.assertRaisesRegex(ValueError, "order"):
            book.submit("feed-1", self.feed[1])
        for bad in (dict(self.feed[3], path="x"), dict(self.feed[3], close=10 ** 6), None):
            with self.assertRaises(ValueError):
                book.submit("feed-3", bad)
        self.assertEqual(book.status()["events"], 2)

    def test_pause_and_resume_match_an_uninterrupted_run(self):
        straight, paused = self.book(), self.book()
        for number, row in enumerate(self.feed):
            straight.submit(f"feed-{number}", row)
        expected = straight.settle()
        records = []
        for number, row in enumerate(self.feed):
            if number == 3:
                paused.pause("operator review")
            if number == 6:
                self.assertEqual(paused.status()["pending"], 3)
                paused = PaperBook(paused.path)  # A restart keeps the pause and the backlog.
                self.assertTrue(paused.status()["paused"])
                paused.resume("review done")
            paused.submit(f"feed-{number}", row)
            records += paused.settle()
        self.assertEqual(records, expected)
        self.assertEqual(paused.status()["controls"], [["PAUSE", "operator review"], ["RESUME", "review done"]])
        for action in (paused.resume, straight.resume):
            with self.assertRaises(ValueError):
                action("not paused")
        with self.assertRaises(ValueError):
            straight.pause(" ")

    def test_replay_is_consistent_and_exposes_tampering(self):
        book = self.book()
        for number, row in enumerate(self.feed):
            book.submit(f"feed-{number}", row)
        book.settle()
        self.assertEqual(book.verify(), len(self.feed))
        self.assertEqual(PaperBook(book.path).verify(), len(self.feed))
        day = self.feed[4]["day"]
        with sqlite3.connect(book.path) as db:
            body = json.loads(db.execute("SELECT body FROM settlements WHERE day=?", (day,)).fetchone()[0])
            body["cash"] += 100
            db.execute("UPDATE settlements SET body=? WHERE day=?", (json.dumps(body, sort_keys=True), day))
        with self.assertRaisesRegex(ValueError, "Replay differs.*" + day):
            book.verify()
        other = self.book()
        other.submit("feed-0", self.feed[0])
        other.settle()
        with sqlite3.connect(other.path) as db:
            db.execute("UPDATE events SET body=replace(body, '\"morning\"', '\"morning\" ')")
        with self.assertRaisesRegex(ValueError, "Event log"):
            other.verify()

    def test_book_refuses_code_other_than_the_reviewed_evaluator(self):
        book = self.book()
        book.submit("feed-0", self.feed[0])
        with mock.patch("quantlab.paper.evaluator_digest", return_value="0" * 64):
            with self.assertRaisesRegex(ValueError, "Evaluator"):
                self.book()
            for action in (book.settle, book.verify, lambda: PaperBook(book.path).settle()):
                with self.assertRaisesRegex(ValueError, "Evaluator"):
                    action()
        self.assertEqual(len(book.settle()), 1)

    def drop(self, inbox, rows):
        inbox.mkdir(exist_ok=True)
        for row in rows:
            (inbox / f"{row['day']}.json").write_text(json.dumps(row), encoding="utf-8")

    def test_scheduled_tick_takes_new_files_settles_and_raises_alerts(self):
        straight, book, inbox = self.book(), self.book(), self.folder / "inbox"
        for number, row in enumerate(self.feed):
            straight.submit(f"feed-{number}", row)
        straight.settle()
        alerts = []
        for number, row in enumerate(self.feed[:10]):
            self.drop(inbox, [row])
            report = book.tick(inbox)
            self.assertEqual((report["accepted"], report["settled_now"], report["verified_days"]),
                             (1, [row["day"]], number + 1))
            self.assertEqual(report["alerts"], ["overnight_residual"] if report["residual"] else [])
            alerts += report["alerts"]
        self.assertIn("overnight_residual", alerts)
        again = book.tick(inbox)  # A rerun of the schedule changes nothing.
        self.assertEqual((again["accepted"], again["settled_now"], again["settled"]), (0, [], 10))
        book.pause("feed check")
        self.drop(inbox, self.feed[10:12])
        held = book.tick(inbox)
        self.assertEqual((held["accepted"], held["settled_now"], held["pending"]), (2, [], 2))
        self.assertIn("paused", held["alerts"])
        book.resume("feed ok")
        self.drop(inbox, self.feed[12:])
        final = book.tick(inbox)
        self.assertEqual(len(final["settled_now"]), 5)
        expected = straight.status() | {"controls": [["PAUSE", "feed check"], ["RESUME", "feed ok"]]}
        self.assertEqual({k: final[k] for k in expected}, expected)
        (inbox / "2099-01-01.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(ValueError):
            book.tick(inbox)

    def test_operator_command_line_and_read_only_vault(self):
        frozen, inbox, path = self.folder / "candidate.json", self.folder / "inbox", self.folder / "cli.sqlite3"
        frozen.write_text(json.dumps(self.candidate, ensure_ascii=False), encoding="utf-8")
        vault = self.vault.path
        before = vault.read_bytes()
        vault.chmod(0o400)  # The paper operator may look up the verdict and nothing more.
        self.addCleanup(vault.chmod, 0o600)
        self.assertEqual(ReviewVault.reader(vault).verdict(self.candidate["candidate_sha256"]), "PASS")

        def operator(*args):
            return subprocess.run([sys.executable, "-m", "quantlab.paper", "--book", str(path), *args],
                                  capture_output=True, text=True, cwd=pilot.research.ROOT)

        self.assertNotEqual(operator("tick", str(inbox)).returncode, 0)  # No book yet.
        started = operator("start", str(frozen), "--vault", str(vault))
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertEqual(vault.read_bytes(), before)
        self.drop(inbox, self.feed[:2])
        first = operator("tick", str(inbox))
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(json.loads(first.stdout)["settled"], 2)
        self.assertEqual(operator("pause", "operator review").returncode, 0)
        self.drop(inbox, self.feed[2:3])
        held = operator("tick", str(inbox))
        self.assertEqual(held.returncode, 3)  # Alerts use their own exit code.
        self.assertEqual(json.loads(held.stdout)["alerts"], ["paused"])
        self.assertNotEqual(operator("pause", "again").returncode, 0)
        self.assertEqual(operator("resume", "review done").returncode, 0)
        status = json.loads(operator("status").stdout)
        self.assertEqual((status["events"], status["settled"], status["pending"]), (3, 2, 1))
        other = self.folder / "unreviewed"
        candidate = pilot.develop(other, dict(pilot.plan(), family="demo-t0-gap-unreviewed"))["candidate"]
        (other / "c.json").write_text(json.dumps(candidate, ensure_ascii=False), encoding="utf-8")
        refused = subprocess.run([sys.executable, "-m", "quantlab.paper", "--book", str(other / "b.sqlite3"),
                                  "start", str(other / "c.json"), "--vault", str(vault)],
                                 capture_output=True, text=True, cwd=pilot.research.ROOT)
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("PASS", refused.stderr)
        self.assertFalse((other / "b.sqlite3").exists())
