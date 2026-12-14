"""Local research ledger. The only executable dataset is a built-in smoke test."""
import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / ".local" / "research.sqlite3"


def connect(path=DB):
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
    return db


def register(db, spec):
    if not isinstance(spec, dict) or set(spec) != {
        "id", "hypothesis", "dataset", "benchmark", "fee_bps_per_leg"
    }:
        raise ValueError("Invalid spec fields")
    if not isinstance(spec["id"], str) or not re.fullmatch(r"[a-z0-9_-]{1,64}", spec["id"]):
        raise ValueError("Invalid ID")
    if not isinstance(spec["hypothesis"], str) or not spec["hypothesis"].strip():
        raise ValueError("Missing hypothesis")
    if spec["dataset"] != "synthetic-t0-v1" or spec["benchmark"] != "hold":
        raise ValueError("Only the synthetic demo against hold is enabled")
    fee = spec["fee_bps_per_leg"]
    if type(fee) is not int or not 0 < fee <= 10000:
        raise ValueError("Expected positive integer basis points up to 10000")
    body = json.dumps(spec, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(body.encode()).hexdigest()
    with db:
        db.execute("INSERT OR IGNORE INTO specs(id,body,sha256) VALUES(?,?,?)",
                   (spec["id"], body, digest))
        if db.execute("SELECT body FROM specs WHERE id=?", (spec["id"],)).fetchone()[0] != body:
            raise ValueError("Spec locked. Register a new ID for any change.")
    return digest


def evaluate(spec):
    # Two synthetic round trips. Signed buy quantity, prices in fen.
    trades = [(100, 1000, 1010), (-100, 1000, 995)]
    gross = sum(q * (exit_px - entry) for q, entry, exit_px in trades)
    turnover = sum(abs(q) * (entry + exit_px) for q, entry, exit_px in trades)
    cost = turnover * spec["fee_bps_per_leg"] / 10000
    return {"synthetic": True, "trades": len(trades), "gross_yuan": gross / 100,
            "net_yuan": round((gross - cost) / 100, 4),
            "double_cost_net_yuan": round((gross - 2 * cost) / 100, 4),
            "demo_only": "POSITIVE" if gross > 2 * cost else "NONPOSITIVE"}


def run(db, name):
    row = db.execute("SELECT * FROM specs WHERE id=?", (name,)).fetchone()
    if row is None:
        raise ValueError("Register the experiment first")
    if hashlib.sha256(row["body"].encode()).hexdigest() != row["sha256"]:
        raise ValueError("Spec checksum mismatch")
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    with db:
        number = db.execute("INSERT INTO trials(spec_id,code_sha256,status) VALUES(?,?,'RUNNING')",
                            (name, code)).lastrowid
    try:
        result = evaluate(json.loads(row["body"]))
        details = json.dumps(result, allow_nan=False)
    except Exception as exc:
        finish(db, number, "ERROR", repr(exc))
        raise
    finish(db, number, "COMPLETED", details)
    return {"trial": number, **result}


def finish(db, number, status, details):
    with db:
        db.execute("UPDATE trials SET status=?, details=?, finished_at=CURRENT_TIMESTAMP WHERE number=?",
                   (status, details, number))


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("register").add_argument("spec", type=Path)
    commands.add_parser("run").add_argument("id")
    commands.add_parser("history")
    db = connect()
    try:
        args = parser.parse_args()
        if args.command == "register":
            print(register(db, json.loads(args.spec.read_text(encoding="utf-8"))))
        elif args.command == "run":
            print(json.dumps(run(db, args.id)))
        else:
            for row in db.execute("SELECT * FROM trials ORDER BY number"):
                print(json.dumps(dict(row), ensure_ascii=False))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    finally:
        db.close()


if __name__ == "__main__":
    main()
