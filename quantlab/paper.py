"""Paper trading book. An append-only log of daily sessions, settled by replaying all of it."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import sqlite3
import sys

from . import t0_rule
from .account import Account
from .final import check_candidate
from .permits import ReviewVault
from .snapshots import canonical, decode, digest
from .t0 import replay
from .t0_rule import evaluator_digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS book(
    id INTEGER PRIMARY KEY CHECK(id=1), candidate TEXT NOT NULL, spec TEXT NOT NULL,
    evaluator TEXT NOT NULL, shares INTEGER NOT NULL, cash INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS events(
    event_id TEXT PRIMARY KEY, day TEXT UNIQUE NOT NULL, body TEXT NOT NULL, sha256 TEXT NOT NULL,
    received_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS settlements(
    day TEXT PRIMARY KEY REFERENCES events(day), body TEXT NOT NULL,
    settled_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS controls(
    seq INTEGER PRIMARY KEY, action TEXT NOT NULL CHECK(action IN ('PAUSE','RESUME')),
    reason TEXT NOT NULL, at TEXT DEFAULT CURRENT_TIMESTAMP);
"""


class PaperBook:
    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.is_file():
            raise ValueError("Start the book first")
        with closing(sqlite3.connect(self.path)) as db:
            spec, self.evaluator, self.shares, self.cash = db.execute(
                "SELECT spec, evaluator, shares, cash FROM book").fetchone()
        self.spec = json.loads(spec)

    @classmethod
    def start(cls, path: Path, *, candidate: dict, vault: ReviewVault, venue: str = "paper") -> "PaperBook":
        """Only a candidate with a recorded final PASS may trade, and only on paper."""
        if venue != "paper":
            raise PermissionError("Only the simulated venue exists. Live orders are never routed.")
        key = check_candidate(candidate)
        if vault.verdict(key) != "PASS":
            raise PermissionError("Final review PASS required")
        pin = candidate["evidence"].get("evaluator_sha256")
        if pin != evaluator_digest():
            raise ValueError("Evaluator differs from the one the candidate was reviewed with")
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript(SCHEMA)
            db.execute("INSERT OR IGNORE INTO book VALUES(1,?,?,?,?,?)",
                       (key, canonical(candidate["spec"]).decode(), pin, t0_rule.SHARES, t0_rule.CASH))
            if db.execute("SELECT candidate FROM book").fetchone()[0] != key:
                raise ValueError("Book belongs to another candidate")
        return cls(path)

    def submit(self, event_id: str, session: dict) -> bool:
        """Append one day. An exact repeat is ignored, anything conflicting is refused."""
        if not isinstance(event_id, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", event_id):
            raise ValueError("Invalid event ID")
        t0_rule.sessions([session], self.spec["threshold_bps"])[0][0].check()
        body = canonical(session).decode()
        sha = digest(body.encode())
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            known = db.execute("SELECT sha256 FROM events WHERE event_id=?", (event_id,)).fetchone()
            if known:
                if known[0] != sha:
                    raise ValueError("Event ID already used for different content")
                return False
            last = db.execute("SELECT max(day) FROM events").fetchone()[0]
            if last is not None and session["day"] <= last:
                raise ValueError("Events must arrive in day order, one per day")
            db.execute("INSERT INTO events(event_id,day,body,sha256) VALUES(?,?,?,?)",
                       (event_id, session["day"], body, sha))
        return True

    def _replay(self, db: sqlite3.Connection) -> dict[str, str]:
        """Day-end records for the whole log, recomputed from the opening account."""
        # ponytail: replays the full log on every settlement. Checkpoint the account if it outgrows minutes.
        if self.evaluator != evaluator_digest():
            raise ValueError("Evaluator differs from the one the candidate was reviewed with")
        rows = []
        for body, sha in db.execute("SELECT body, sha256 FROM events ORDER BY day"):
            if digest(body.encode()) != sha:
                raise ValueError("Event log does not match its fingerprints")
            rows.append(json.loads(body))
        if not rows:
            return {}
        days, _ = t0_rule.sessions(rows, self.spec["threshold_bps"])
        start = Account.open(days[0].day, self.shares, self.shares, self.cash)
        out = replay(start, days)
        t0_rule.reconcile(start, out, days[-1].close)
        return {record["day"]: json.dumps(
            record | {"direction": day.direction, "venue": "paper",
                      "fills": [f for f in out["fills"] if f["day"] == record["day"]]}, sort_keys=True)
            for record, day in zip(out["days"], days)}

    def _audited(self, db: sqlite3.Connection) -> tuple[dict[str, str], dict[str, str]]:
        fresh, stored = self._replay(db), dict(db.execute("SELECT day, body FROM settlements"))
        for day in sorted(stored):
            if fresh.get(day) != stored[day]:
                raise ValueError(f"Replay differs from the settlement stored for {day}")
        return fresh, stored

    def settle(self) -> list[dict]:
        """Settle every pending day in order unless paused. Earlier days must replay unchanged."""
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self._paused(db):
                return []
            fresh, stored = self._audited(db)
            pending = [day for day in fresh if day not in stored]
            db.executemany("INSERT INTO settlements(day,body) VALUES(?,?)", [(d, fresh[d]) for d in pending])
            return [json.loads(fresh[day]) for day in pending]

    def verify(self) -> int:
        """Replay the full log against every stored settlement. Returns the days checked."""
        with closing(sqlite3.connect(self.path)) as db:
            return len(self._audited(db)[1])

    @staticmethod
    def _paused(db: sqlite3.Connection) -> bool:
        last = db.execute("SELECT action FROM controls ORDER BY seq DESC LIMIT 1").fetchone()
        return bool(last) and last[0] == "PAUSE"

    def _control(self, action: str, reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("A reason is required")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self._paused(db) == (action == "PAUSE"):
                raise ValueError("Already paused" if action == "PAUSE" else "Not paused")
            db.execute("INSERT INTO controls(action,reason) VALUES(?,?)", (action, reason))

    def pause(self, reason: str) -> None:
        """Events still queue while paused. Nothing settles until resume."""
        self._control("PAUSE", reason)

    def resume(self, reason: str) -> None:
        self._control("RESUME", reason)

    def tick(self, inbox: Path) -> dict:
        """One scheduled run: take in new event files, settle, re-verify, and say what needs a person."""
        # ponytail: rereads every file each run, known ones are ignored. Archive old files if it gets slow.
        accepted = sum(self.submit(path.stem, decode(path.read_bytes())) for path in sorted(Path(inbox).glob("*.json")))
        settled = [record["day"] for record in self.settle()]
        status = self.status()
        alerts = [name for name in ("paused", "residual") if status[name]]
        return status | {"accepted": accepted, "settled_now": settled, "verified_days": self.verify(),
                         "alerts": ["overnight_residual" if a == "residual" else a for a in alerts]}

    def status(self) -> dict:
        with closing(sqlite3.connect(self.path)) as db:
            events = db.execute("SELECT count(*) FROM events").fetchone()[0]
            settled = [json.loads(body) for (body,) in db.execute("SELECT body FROM settlements ORDER BY day")]
            controls = [list(row) for row in db.execute("SELECT action, reason FROM controls ORDER BY seq")]
            paused = self._paused(db)
        last = settled[-1] if settled else {"cash": self.cash, "shares": self.shares, "residual": 0, "increment": 0}
        return {"paused": paused, "events": events, "settled": len(settled), "pending": events - len(settled),
                "fills": sum(len(s["fills"]) for s in settled), "controls": controls,
                **{k: last[k] for k in ("cash", "shares", "residual", "increment")}}


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper book commands. There is no live venue.")
    parser.add_argument("--book", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="Open a book for a candidate whose final review passed")
    start.add_argument("candidate", type=Path)
    start.add_argument("--vault", type=Path, required=True)
    tick = commands.add_parser("tick", help="For a scheduler. Exits 3 when something needs a person")
    tick.add_argument("inbox", type=Path, help="Directory of one JSON session per day, named by day")
    for name in ("pause", "resume"):
        commands.add_parser(name).add_argument("reason")
    commands.add_parser("status")
    args = parser.parse_args()
    try:
        if args.command == "start":
            book = PaperBook.start(args.book, vault=ReviewVault.reader(args.vault),
                                   candidate=json.loads(args.candidate.read_text(encoding="utf-8")))
        else:
            book = PaperBook(args.book)
        if args.command in ("pause", "resume"):
            getattr(book, args.command)(args.reason)
        report = book.tick(args.inbox) if args.command == "tick" else book.status()
    except (ValueError, OSError, sqlite3.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(report, ensure_ascii=False))
    sys.exit(3 if report.get("alerts") else 0)


if __name__ == "__main__":
    main()
