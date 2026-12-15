"""One-use final review tickets. This database belongs only to the trusted reviewer."""
from contextlib import closing
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
from urllib.parse import quote

from .snapshots import digest


def _binding(candidate: str, snapshot: str, scope: str) -> None:
    if any(not isinstance(v, str) or not re.fullmatch("[a-f0-9]{64}", v)
           for v in (candidate, snapshot)):
        raise ValueError("expected frozen candidate and snapshot fingerprints")
    if not isinstance(scope, str) or not re.fullmatch("[a-z0-9_-]{1,64}", scope):
        raise ValueError("invalid review scope")


class ReviewVault:
    """Never place this vault under a research mount or accept its location from a spec."""
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        if path.parent.is_symlink() or path.parent.stat().st_mode & 0o077:
            raise ValueError("private reviewer directory required")
        fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_nlink != 1:
                raise ValueError("expected private file")
        finally:
            os.close(fd)
        self.path = path
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS permits(
                scope TEXT PRIMARY KEY, candidate TEXT UNIQUE NOT NULL,
                snapshot TEXT UNIQUE NOT NULL, token_hash TEXT UNIQUE NOT NULL,
                reviewer TEXT NOT NULL, used INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS review_events(
                seq INTEGER PRIMARY KEY, scope TEXT NOT NULL, candidate TEXT NOT NULL,
                snapshot TEXT NOT NULL, event TEXT NOT NULL, actor TEXT NOT NULL,
                recorded_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE IF NOT EXISTS verdicts(
                candidate TEXT PRIMARY KEY REFERENCES permits(candidate),
                verdict TEXT NOT NULL CHECK(verdict IN ('PASS','FAIL')), body TEXT NOT NULL,
                recorded_at TEXT DEFAULT CURRENT_TIMESTAMP);
            """)

    @classmethod
    def reader(cls, path: Path) -> "ReviewVault":
        """Look-up handle for an identity that may read the vault and must never write it."""
        vault = cls.__new__(cls)
        vault.path = Path(path)
        return vault

    def authorize(self, *, candidate: str, snapshot: str, scope: str, reviewer: str) -> str:
        _binding(candidate, snapshot, scope)
        if not isinstance(reviewer, str) or not reviewer.strip():
            raise ValueError("reviewer required")
        token = secrets.token_urlsafe(32)
        with closing(sqlite3.connect(self.path)) as db, db:
            accepted = db.execute("""INSERT OR IGNORE INTO permits
                (scope,candidate,snapshot,token_hash,reviewer) VALUES(?,?,?,?,?)""",
                (scope, candidate, snapshot, digest(token.encode()), reviewer)).rowcount
            db.execute("""INSERT INTO review_events(scope,candidate,snapshot,event,actor)
                          VALUES(?,?,?,?,?)""",
                       (scope, candidate, snapshot, "AUTHORIZED" if accepted else "DENIED", reviewer))
        if not accepted:
            raise PermissionError("candidate, scope or snapshot already reserved")
        return token

    def consume(self, token: str, *, candidate: str, snapshot: str, scope: str) -> None:
        """Commit consumption before any read. A failing evaluation still burns the ticket."""
        _binding(candidate, snapshot, scope)
        key = digest(token.encode()) if isinstance(token, str) else ""
        with closing(sqlite3.connect(self.path)) as db, db:
            received = db.execute("""UPDATE permits SET used=1
                WHERE scope=? AND candidate=? AND snapshot=? AND token_hash=? AND used=0
                RETURNING reviewer""", (scope, candidate, snapshot, key)).fetchone()
            db.execute("""INSERT INTO review_events(scope,candidate,snapshot,event,actor)
                          VALUES(?,?,?,?,?)""",
                       (scope, candidate, snapshot, "CONSUMED" if received else "DENIED",
                        received[0] if received else "unverified"))
        if received is None:
            raise PermissionError("invalid or consumed permit")

    def record(self, *, candidate: str, snapshot: str, scope: str, verdict: str, body: str) -> None:
        """File the outcome of a consumed permit. One verdict per candidate, never rewritten."""
        _binding(candidate, snapshot, scope)
        if verdict not in ("PASS", "FAIL") or not isinstance(body, str):
            raise ValueError("expected PASS or FAIL with its evidence")
        with closing(sqlite3.connect(self.path)) as db, db:
            spent = db.execute("""SELECT 1 FROM permits WHERE scope=? AND candidate=? AND snapshot=?
                                  AND used=1""", (scope, candidate, snapshot)).fetchone()
            if not spent or db.execute("SELECT 1 FROM verdicts WHERE candidate=?", (candidate,)).fetchone():
                raise PermissionError("no consumed permit, or verdict already recorded")
            db.execute("INSERT INTO verdicts(candidate,verdict,body) VALUES(?,?,?)", (candidate, verdict, body))
            db.execute("""INSERT INTO review_events(scope,candidate,snapshot,event,actor)
                          VALUES(?,?,?,?,'final-review')""", (scope, candidate, snapshot, verdict))

    def verdict(self, candidate: str) -> str | None:
        with closing(sqlite3.connect(f"file:{quote(str(self.path))}?mode=ro", uri=True)) as db:
            row = db.execute("SELECT verdict FROM verdicts WHERE candidate=?", (candidate,)).fetchone()
        return row and row[0]

    def events(self) -> list[dict]:
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute("SELECT * FROM review_events ORDER BY seq")]
