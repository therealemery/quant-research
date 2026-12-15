"""Local research ledger. Only built-in synthetic fixtures are enabled."""
import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / ".local" / "research.sqlite3"


TRADES = ((100, 1000, 1010), (-100, 1000, 995))
BASE = {"id", "hypothesis", "dataset", "benchmark", "fee_bps_per_leg"}
BUDGET = {"family", "max_trials", "source"}


def migrate(db: sqlite3.Connection) -> None:
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 1:
            raise ValueError("Unsupported ledger version")
        if version == 0:
            db.execute("""CREATE TABLE families(
                name TEXT PRIMARY KEY, max_trials INTEGER NOT NULL CHECK(max_trials > 0))""")
            db.execute("ALTER TABLE specs ADD COLUMN family TEXT REFERENCES families(name)")
            db.execute("ALTER TABLE trials ADD COLUMN spec_sha256 TEXT")
            db.execute("ALTER TABLE trials ADD COLUMN data_sha256 TEXT")
            db.execute("CREATE INDEX trials_by_spec ON trials(spec_id)")
            db.execute("PRAGMA user_version=1")


def connect(path: Path = DB) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS specs(
        id TEXT PRIMARY KEY, body TEXT NOT NULL, sha256 TEXT NOT NULL,
        registered_at TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS trials(
        number INTEGER PRIMARY KEY, spec_id TEXT NOT NULL REFERENCES specs(id),
        code_sha256 TEXT NOT NULL, status TEXT NOT NULL, details TEXT,
        started_at TEXT DEFAULT CURRENT_TIMESTAMP, finished_at TEXT);
    """)
    db.execute("PRAGMA foreign_keys=ON")
    migrate(db)
    return db


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[a-z0-9_-]{1,64}", value)


def validate(spec):
    if not isinstance(spec, dict) or set(spec) not in (BASE, BASE | BUDGET):
        raise ValueError("Invalid spec fields")
    if not valid_id(spec["id"]):
        raise ValueError("Invalid ID")
    if "family" in spec:
        if not valid_id(spec["family"]) or type(spec["max_trials"]) is not int or not (
            1 <= spec["max_trials"] <= 2**63 - 1
        ):
            raise ValueError("Invalid family or budget")
        if not isinstance(spec["source"], str) or not spec["source"].strip():
            raise ValueError("Missing source")
    if not isinstance(spec["hypothesis"], str) or not spec["hypothesis"].strip():
        raise ValueError("Missing hypothesis")
    if spec["dataset"] != "synthetic-t0-v1" or spec["benchmark"] != "hold":
        raise ValueError("Only the synthetic demo against hold is enabled")
    fee = spec["fee_bps_per_leg"]
    if type(fee) is not int or not 0 < fee <= 10000:
        raise ValueError("Expected positive integer basis points up to 10000")


def register(db: sqlite3.Connection, spec: dict) -> str:
    validate(spec)
    body = json.dumps(spec, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(body.encode()).hexdigest()
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT body FROM specs WHERE id=?", (spec["id"],)).fetchone()
        if existing:
            if existing["body"] != body:
                raise ValueError("Spec locked. Register a new ID for any change.")
            return digest
        family = spec.get("family")
        if family:
            db.execute("INSERT OR IGNORE INTO families VALUES(?,?)", (family, spec["max_trials"]))
            if budget(db, family) != spec["max_trials"]:
                raise ValueError("Family budget locked")
        elif spec["id"] != "demo-t0-001":
            raise ValueError("New experiments require a family, source and budget")
        db.execute("INSERT INTO specs(id,body,sha256,family) VALUES(?,?,?,?)",
                   (spec["id"], body, digest, family))
    return digest


def evaluate(spec):
    # Two synthetic round trips. Signed buy quantity, prices in fen.
    trades = TRADES
    gross = sum(q * (exit_px - entry) for q, entry, exit_px in trades)
    turnover = sum(abs(q) * (entry + exit_px) for q, entry, exit_px in trades)
    cost = turnover * spec["fee_bps_per_leg"] / 10000
    return {"synthetic": True, "trades": len(trades), "gross_yuan": gross / 100,
            "net_yuan": round((gross - cost) / 100, 4),
            "double_cost_net_yuan": round((gross - 2 * cost) / 100, 4),
            "demo_only": "POSITIVE" if gross > 2 * cost else "NONPOSITIVE"}


def budget(db, family):
    row = db.execute("SELECT max_trials FROM families WHERE name=?", (family,)).fetchone()
    if not row:
        raise ValueError("Unknown family")
    return row[0]


FAMILY_TRIALS = " FROM trials t JOIN specs s ON s.id=t.spec_id WHERE s.family=?"


def summary(db: sqlite3.Connection, family: str) -> dict:
    limit = budget(db, family)
    trials = [dict(r) for r in db.execute("SELECT t.*" + FAMILY_TRIALS + " ORDER BY t.number",
                                         (family,))]
    return {"family": family, "max_trials": limit, "remaining": limit - len(trials),
            "trials": trials}


def run(db: sqlite3.Connection, name: str) -> dict:
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    data = hashlib.sha256(json.dumps(TRADES).encode()).hexdigest()
    # Serialize the count and reservation, then release the lock before evaluation.
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM specs WHERE id=?", (name,)).fetchone()
        if row is None:
            raise ValueError("Register the experiment first")
        if hashlib.sha256(row["body"].encode()).hexdigest() != row["sha256"]:
            raise ValueError("Spec checksum mismatch")
        spec = json.loads(row["body"])
        validate(spec)
        family = row["family"]
        if spec.get("family") != family or spec["id"] != name:
            raise ValueError("Spec identity mismatch")
        if family:
            limit = budget(db, family)
            if limit != spec["max_trials"]:
                raise ValueError("Budget mismatch")
            if db.execute("SELECT count(*)" + FAMILY_TRIALS, (family,)).fetchone()[0] >= limit:
                raise ValueError("Family budget exhausted")
        number = db.execute("""INSERT INTO trials(
            spec_id,code_sha256,status,spec_sha256,data_sha256) VALUES(?,?,'RUNNING',?,?)""",
            (name, code, row["sha256"], data)).lastrowid
    try:
        result = evaluate(spec)
        details = json.dumps(result, allow_nan=False)
    except Exception as exc:
        finish(db, number, "ERROR", repr(exc))
        raise
    finish(db, number, "COMPLETED", details)
    return {"trial": number, **result}


def finish(db, number, status, details):
    with db:
        cursor = db.execute("""UPDATE trials SET status=?, details=?, finished_at=CURRENT_TIMESTAMP
                              WHERE number=? AND status='RUNNING'""",
                   (status, details, number))
        if cursor.rowcount != 1:
            raise ValueError("Trial is missing or already closed")


def interrupt(db: sqlite3.Connection, number: int, reason: str) -> None:
    if not reason.strip():
        raise ValueError("A reason is required")
    finish(db, number, "INTERRUPTED", reason)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DB)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("register").add_argument("spec", type=Path)
    commands.add_parser("run").add_argument("id")
    commands.add_parser("history")
    commands.add_parser("adapters", help="Replay fixed synthetic adapter fixtures")
    commands.add_parser("summary").add_argument("family")
    stop = commands.add_parser("interrupt")
    stop.add_argument("trial", type=int)
    stop.add_argument("--reason", required=True)
    args = parser.parse_args()
    if args.command == "adapters":
        from quantlab import basket, risk, t0
        print(json.dumps({"synthetic": True, "t0": t0.demo(), "basket": basket.demo(),
                          "risk": risk.demo()}, allow_nan=False, sort_keys=True))
        return
    db = connect(args.db)
    try:
        if args.command == "register":
            print(register(db, json.loads(args.spec.read_text(encoding="utf-8"))))
        elif args.command == "run":
            print(json.dumps(run(db, args.id)))
        elif args.command == "summary":
            print(json.dumps(summary(db, args.family), ensure_ascii=False))
        elif args.command == "interrupt":
            interrupt(db, args.trial, args.reason)
        else:
            for row in db.execute("SELECT * FROM trials ORDER BY number"):
                print(json.dumps(dict(row), ensure_ascii=False))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    finally:
        db.close()


if __name__ == "__main__":
    main()
