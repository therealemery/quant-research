"""Local research ledger and scheduler. Only built-in synthetic fixtures are enabled."""
import argparse
import hashlib
import json
import re
import sqlite3
from math import isfinite
from pathlib import Path

from quantlab import t0_rule
from quantlab.snapshots import canonical, digest
from quantlab.t0_rule import evaluator_digest

ROOT = Path(__file__).resolve().parent
DB = ROOT / ".local" / "research.sqlite3"


TRADES = ((100, 1000, 1010), (-100, 1000, 995))
BASE = {"id", "hypothesis", "dataset", "benchmark", "fee_bps_per_leg"}
BUDGET = {"family", "max_trials", "source"}
RULE = (BASE - {"fee_bps_per_leg"}) | BUDGET | {"task", *t0_rule.CRITERIA}
# A plan lists every variant, so its count of independent hypotheses is derived, never declared.
PLAN = (RULE - {"id", "threshold_bps", "hypotheses"}) | {"variants"}
DECISIONS = ("REJECT", "DEMOTE", "CANDIDATE")


def migrate(db: sqlite3.Connection) -> None:
    with db:
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > 2:
            raise ValueError("Unsupported ledger version")
        if version < 1:
            db.execute("""CREATE TABLE families(
                name TEXT PRIMARY KEY, max_trials INTEGER NOT NULL CHECK(max_trials > 0))""")
            db.execute("ALTER TABLE specs ADD COLUMN family TEXT REFERENCES families(name)")
            db.execute("ALTER TABLE trials ADD COLUMN spec_sha256 TEXT")
            db.execute("ALTER TABLE trials ADD COLUMN data_sha256 TEXT")
            db.execute("CREATE INDEX trials_by_spec ON trials(spec_id)")
        if version < 2:
            db.execute("ALTER TABLE specs ADD COLUMN evaluator_sha256 TEXT")
            db.execute("ALTER TABLE families ADD COLUMN frozen TEXT REFERENCES specs(id)")
            db.execute("""CREATE TABLE plans(
                family TEXT PRIMARY KEY REFERENCES families(name), body TEXT NOT NULL,
                sha256 TEXT NOT NULL, registered_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            # Final review outcomes have no legal value here.
            db.execute("""CREATE TABLE decisions(
                trial INTEGER PRIMARY KEY REFERENCES trials(number),
                decision TEXT NOT NULL CHECK(decision IN ('REJECT','DEMOTE','CANDIDATE')),
                body TEXT NOT NULL, sha256 TEXT NOT NULL, recorded_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
            db.execute("PRAGMA user_version=2")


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
    if not isinstance(spec, dict) or set(spec) not in (BASE, BASE | BUDGET, RULE):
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
    if "task" in spec:
        if (spec["dataset"], spec["benchmark"], spec["task"]) != ("synthetic-t0-sessions-v1", "hold", "t0-rule-v1"):
            raise ValueError("Only the synthetic T+0 gap rule against hold is enabled")
        periods, lags, min_t, threshold = (spec[k] for k in ("min_periods", "lags", "min_t", "threshold_bps"))
        tries, min_dsr = spec["hypotheses"], spec["min_dsr"]
        if (type(periods) is not int or periods < 2 or type(lags) is not int or not 0 <= lags < periods
                or type(min_t) not in (int, float) or not isfinite(min_t) or min_t <= 0
                or type(tries) is not int or tries < 1 or type(min_dsr) is not float or not 0 < min_dsr < 1
                or type(threshold) is not int or not 1 <= threshold <= 2000):
            raise ValueError("Invalid criteria or threshold")
        return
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
            db.execute("INSERT OR IGNORE INTO families(name,max_trials) VALUES(?,?)",
                       (family, spec["max_trials"]))
            state = family_state(db, family)
            if state["max_trials"] != spec["max_trials"]:
                raise ValueError("Family budget locked")
            if state["frozen"]:
                raise ValueError("Family frozen for final review")
        elif spec["id"] != "demo-t0-001":
            raise ValueError("New experiments require a family, source and budget")
        if "task" in spec:
            declared = [json.loads(row["body"]).get("hypotheses")
                        for row in db.execute("SELECT body FROM specs WHERE family=?", (family,))]
            if len(declared) >= spec["hypotheses"] or any(n != spec["hypotheses"] for n in declared):
                raise ValueError("Family hypotheses are declared once and cannot be exceeded")
        db.execute("INSERT INTO specs(id,body,sha256,family,evaluator_sha256) VALUES(?,?,?,?,?)",
                   (spec["id"], body, digest, family, evaluator_digest() if "task" in spec else None))
    return digest


def data_digest(spec) -> str:
    if "task" in spec:
        return digest(canonical(t0_rule.development()))
    return hashlib.sha256(json.dumps(TRADES).encode()).hexdigest()


def evaluate(spec):
    if "task" in spec:
        return t0_rule.evaluate(t0_rule.development(), **{k: spec[k] for k in t0_rule.CRITERIA})
    # Two synthetic round trips. Signed buy quantity, prices in fen.
    trades = TRADES
    gross = sum(q * (exit_px - entry) for q, entry, exit_px in trades)
    turnover = sum(abs(q) * (entry + exit_px) for q, entry, exit_px in trades)
    cost = turnover * spec["fee_bps_per_leg"] / 10000
    return {"synthetic": True, "trades": len(trades), "gross_yuan": gross / 100,
            "net_yuan": round((gross - cost) / 100, 4),
            "double_cost_net_yuan": round((gross - 2 * cost) / 100, 4),
            "demo_only": "POSITIVE" if gross > 2 * cost else "NONPOSITIVE"}


def family_state(db, family):
    row = db.execute("SELECT max_trials, frozen FROM families WHERE name=?", (family,)).fetchone()
    if not row:
        raise ValueError("Unknown family")
    return row


FAMILY_TRIALS = """ FROM trials t JOIN specs s ON s.id=t.spec_id
    LEFT JOIN decisions d ON d.trial=t.number WHERE s.family=?"""


def summary(db: sqlite3.Connection, family: str) -> dict:
    """Every trial of the family with its development decision. The only feedback to research."""
    state = family_state(db, family)
    trials = [dict(r) for r in db.execute("SELECT t.*, d.decision" + FAMILY_TRIALS + " ORDER BY t.number",
                                         (family,))]
    return {"family": family, "max_trials": state["max_trials"],
            "remaining": state["max_trials"] - len(trials), "frozen": state["frozen"], "trials": trials}


def run(db: sqlite3.Connection, name: str) -> dict:
    code = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    scoring = evaluator_digest()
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
        if row["evaluator_sha256"] not in (None, scoring):
            raise ValueError("Evaluator changed since registration. "
                             "Register the reviewed change as a new experiment.")
        if family:
            state = family_state(db, family)
            limit = state["max_trials"]
            if limit != spec["max_trials"]:
                raise ValueError("Budget mismatch")
            if state["frozen"]:
                raise ValueError("Family frozen for final review")
            if db.execute("SELECT count(*)" + FAMILY_TRIALS, (family,)).fetchone()[0] >= limit:
                raise ValueError("Family budget exhausted")
        number = db.execute("""INSERT INTO trials(
            spec_id,code_sha256,status,spec_sha256,data_sha256) VALUES(?,?,'RUNNING',?,?)""",
            (name, code, row["sha256"], data_digest(spec))).lastrowid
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


def archive(db: sqlite3.Connection, number: int) -> dict:
    """File the development decision a completed trial produced. Nothing else can be filed."""
    row = db.execute("""SELECT t.*, s.evaluator_sha256 FROM trials t JOIN specs s ON s.id=t.spec_id
                        WHERE t.number=?""", (number,)).fetchone()
    if row is None or row["status"] != "COMPLETED":
        raise ValueError("Only a completed trial can be archived")
    details = json.loads(row["details"])
    verdict = details.get("decision") if isinstance(details, dict) else None
    if (not isinstance(verdict, dict) or verdict.get("schema") != "development-decision-v1"
            or verdict.get("decision") not in DECISIONS):
        raise PermissionError("Only development decisions can be archived")
    evidence = {k: row[k] for k in ("spec_sha256", "code_sha256", "data_sha256", "evaluator_sha256")}
    body = json.dumps({"decision": verdict, "evidence": evidence}, ensure_ascii=False, sort_keys=True,
                      allow_nan=False)
    try:
        with db:
            db.execute("INSERT INTO decisions(trial,decision,body,sha256) VALUES(?,?,?,?)",
                       (number, verdict["decision"], body, digest(body.encode())))
    except sqlite3.IntegrityError as exc:
        raise ValueError("Decision already archived") from exc
    return verdict


def propose(db: sqlite3.Connection, plan: dict) -> list[dict]:
    """Lock a family plan before any run: hypothesis, criteria, budget and every variant."""
    if (not isinstance(plan, dict) or set(plan) != PLAN or not isinstance(plan["variants"], list)
            or not plan["variants"]):
        raise ValueError("Invalid plan fields")
    specs = []
    for variant in plan["variants"]:
        if not isinstance(variant, dict) or set(variant) != {"id", "threshold_bps"}:
            raise ValueError("Invalid variant fields")
        specs.append({k: v for k, v in plan.items() if k != "variants"} | variant
                     | {"hypotheses": len(plan["variants"])})
        validate(specs[-1])
    if len({s["id"] for s in specs}) != len(specs):
        raise ValueError("Duplicate variant")
    if len(specs) > plan["max_trials"]:
        raise ValueError("Plan exceeds its trial budget")
    body = json.dumps(plan, ensure_ascii=False, sort_keys=True, allow_nan=False)
    with db:
        db.execute("BEGIN IMMEDIATE")
        family = plan["family"]
        existing = db.execute("SELECT body FROM plans WHERE family=?", (family,)).fetchone()
        if existing and existing["body"] != body:
            raise ValueError("Plan locked. Open a new family for any change.")
        if not existing:
            db.execute("INSERT OR IGNORE INTO families(name,max_trials) VALUES(?,?)",
                       (family, plan["max_trials"]))
            if family_state(db, family)["max_trials"] != plan["max_trials"]:
                raise ValueError("Family budget locked")
            db.execute("INSERT INTO plans(family,body,sha256) VALUES(?,?,?)",
                       (family, body, digest(body.encode())))
    return specs


def cycle(db: sqlite3.Connection, plan: dict, *, recover: str | None = None) -> dict:
    """Run the locked plan in order until a candidate, the end of the plan or the budget."""
    steps, stopped = [], "variants_done"
    for spec in propose(db, plan):
        name = spec["id"]
        register(db, spec)
        last = db.execute("SELECT number, status FROM trials WHERE spec_id=? ORDER BY number DESC LIMIT 1",
                          (name,)).fetchone()
        if last and last["status"] == "RUNNING":
            if recover is None:
                raise ValueError(f"Trial {last['number']} is still RUNNING. Confirm the worker exited, "
                                 "then pass a recovery reason.")
            interrupt(db, last["number"], recover)
        if last and last["status"] == "COMPLETED":
            number = last["number"]
        elif summary(db, plan["family"])["remaining"] <= 0:
            stopped = "budget_exhausted"
            break
        else:
            number = run(db, name)["trial"]
        filed = db.execute("SELECT body FROM decisions WHERE trial=?", (number,)).fetchone()
        verdict = json.loads(filed["body"])["decision"] if filed else archive(db, number)
        steps.append({"id": name, "trial": number, "status": "COMPLETED",
                      "decision": verdict["decision"], "reasons": verdict["reasons"]})
        if verdict["decision"] == "CANDIDATE":
            stopped = "candidate"
            break
    return {"family": plan["family"], "steps": steps, "stopped": stopped,
            "remaining": summary(db, plan["family"])["remaining"]}


def freeze(db: sqlite3.Connection, name: str) -> dict:
    """Close the family and fingerprint its candidate for the independent reviewer."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT t.number, s.family, s.body, d.decision, d.body AS filed, d.sha256
            FROM trials t JOIN specs s ON s.id=t.spec_id LEFT JOIN decisions d ON d.trial=t.number
            WHERE t.spec_id=? ORDER BY t.number DESC LIMIT 1""", (name,)).fetchone()
        if row is None or row["decision"] != "CANDIDATE":
            raise ValueError("Only an archived CANDIDATE can be frozen")
        frozen = family_state(db, row["family"])["frozen"]
        if frozen not in (None, name):
            raise ValueError("Family already frozen for " + frozen)
        db.execute("UPDATE families SET frozen=? WHERE name=?", (name, row["family"]))
    evidence = json.loads(row["filed"])["evidence"] | {"decision_sha256": row["sha256"]}
    return {"schema": "frozen-candidate-v1", "spec_id": name, "family": row["family"],
            "trial": row["number"], "spec": json.loads(row["body"]), "evidence": evidence,
            "candidate_sha256": digest(canonical(evidence))}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=DB)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("register").add_argument("spec", type=Path)
    commands.add_parser("run").add_argument("id")
    commands.add_parser("history")
    commands.add_parser("adapters", help="Replay fixed synthetic adapter fixtures")
    commands.add_parser("board", help="Print the read-only HTML board of the whole ledger")
    commands.add_parser("summary").add_argument("family")
    plan = commands.add_parser("cycle", help="Run a locked family plan within its budget")
    plan.add_argument("plan", type=Path)
    plan.add_argument("--recover", help="Reason for closing a RUNNING trial whose worker has exited")
    commands.add_parser("freeze", help="Close a family on its archived candidate").add_argument("id")
    stop = commands.add_parser("interrupt")
    stop.add_argument("trial", type=int)
    stop.add_argument("--reason", required=True)
    args = parser.parse_args()
    if args.command == "adapters":
        from quantlab import basket, risk, t0
        print(json.dumps({"synthetic": True, "t0": t0.demo(), "basket": basket.demo(),
                          "risk": risk.demo()}, allow_nan=False, sort_keys=True))
        return
    if args.command == "board":
        from quantlab import board
        try:
            print(board.render(args.db), end="")
        except ValueError as exc:
            parser.error(str(exc))
        return
    db = connect(args.db)
    try:
        if args.command == "register":
            print(register(db, json.loads(args.spec.read_text(encoding="utf-8"))))
        elif args.command == "run":
            print(json.dumps(run(db, args.id)))
        elif args.command == "summary":
            print(json.dumps(summary(db, args.family), ensure_ascii=False))
        elif args.command == "cycle":
            print(json.dumps(cycle(db, json.loads(args.plan.read_text(encoding="utf-8")),
                                   recover=args.recover), ensure_ascii=False))
        elif args.command == "freeze":
            print(json.dumps(freeze(db, args.id), ensure_ascii=False))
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
