"""Local workbench service. Paths are chosen by the host, never by a request."""
from contextlib import closing
import json
from pathlib import Path
from sys import float_info
import sqlite3
from tempfile import TemporaryDirectory
from threading import RLock
from uuid import uuid4

import pilot
import research
from . import board, t0_rule
from .account import Account
from .snapshots import canonical, digest
from .t0 import replay

_LOCK = RLock()  # Serialize multi-transaction cycles and reads in this server.
_FIELDS = {
    "create": {"title", "hypothesis", "thresholds", "max_trials", "min_t", "min_periods", "min_dsr"},
    "run": {"family"}, "recover": {"family", "reason"}, "freeze": {"id"}, "pilot": set(),
}


def _text(value: str, limit: int) -> str:
    if (not isinstance(value, str) or not 1 <= len(value.strip()) <= limit
            or any(not c.isprintable() and c not in "\r\n\t" for c in value)):
        raise ValueError(f"Expected nonempty text up to {limit} characters")
    return value.strip()


def _create(db: sqlite3.Connection, payload: dict) -> dict:
    thresholds = payload["thresholds"]
    limit, periods = payload["max_trials"], payload["min_periods"]
    t_min, dsr = payload["min_t"], payload["min_dsr"]
    if (type(thresholds) is not list or not 1 <= len(thresholds) <= 20
            or any(type(x) is not int or not 1 <= x <= 2000 for x in thresholds)
            or len(set(thresholds)) != len(thresholds)):
        raise ValueError("Use 1–20 distinct integer thresholds in 1–2000 bp")
    if (type(limit) is not int or not len(thresholds) <= limit <= 100
            or type(periods) is not int or not 2 <= periods <= 60
            or type(t_min) not in (int, float) or not 0 < t_min <= float_info.max
            or type(dsr) is not float or not 0 < dsr < 1):
        raise ValueError("Invalid budget or statistical criteria")
    family = "desk-" + uuid4().hex
    if db.execute("SELECT 1 FROM families WHERE name=?", (family,)).fetchone() or db.execute(
            "SELECT 1 FROM specs WHERE id GLOB ?", (family + "-*",)).fetchone():
        raise ValueError("Generated ID already in use")
    plan = dict(family=family, max_trials=limit, source=_text(payload["title"], 120),
                hypothesis=_text(payload["hypothesis"], 2000), dataset="synthetic-t0-sessions-v1",
                benchmark="hold", task="t0-rule-v1", lags=1, min_t=t_min, min_periods=periods,
                min_dsr=dsr, variants=[dict(id=f"{family}-{x}", threshold_bps=x) for x in thresholds])
    for spec in research.propose(db, plan):
        research.register(db, spec)
    return {"family": family, "plan": plan}


def _plans(db: sqlite3.Connection) -> dict:
    plans = {}
    for row in db.execute("SELECT * FROM plans ORDER BY rowid"):
        body = json.loads(row["body"])
        if digest(row["body"].encode()) != row["sha256"] or body["family"] != row["family"]:
            raise ValueError("Plan checksum mismatch")
        plans[row["family"]] = body
    return plans


def _expand(trial: dict, spec: dict, rows: list, scoring: str, data: str,
            filed: str | None) -> None:
    raw = trial["details"]
    trial.update(curve=[], fills=[], details=None, error=None)
    if trial["status"] != "COMPLETED":
        trial["error"] = raw
        return
    try:
        details = json.loads(raw)
        if not isinstance(details, dict):
            raise ValueError
        trial["details"] = details
        rule = json.loads(spec["body"])
        if "task" not in rule:  # Old two-trade smoke test has no daily history.
            return
        research.validate(rule)
        if (trial["spec_sha256"] != spec["sha256"] or spec["sha256"] != digest(spec["body"].encode())
                or rule["id"] != trial["spec_id"] or rule["family"] != trial["family"]
                or trial["evaluator_sha256"] != scoring or trial["data_sha256"] != data):
            raise ValueError
        result = t0_rule.evaluate(rows, **{key: rule[key] for key in t0_rule.CRITERIA})
        if canonical(details) != canonical(result) or trial["decision"] not in (
                None, result["decision"]["decision"]):
            raise ValueError
        if filed is not None:
            evidence = {k: trial[k] for k in ("spec_sha256", "code_sha256", "data_sha256", "evaluator_sha256")}
            if (digest(filed.encode()) != trial["decision_sha256"]
                    or json.loads(filed) != {"decision": result["decision"], "evidence": evidence}):
                raise ValueError
        days, _ = t0_rule.sessions(rows, rule["threshold_bps"])
        start = Account.open(days[0].day, t0_rule.SHARES, t0_rule.SHARES, t0_rule.CASH)
        report = replay(start, days)
        t0_rule.reconcile(start, report, days[-1].close)
        trial["curve"] = [{k: day[k] for k in ("day", "increment", "hold", "equity", "residual")}
                          for day in report["days"]]
        trial["fills"] = report["fills"]
    except (KeyError, TypeError, ValueError):
        trial["error"] = "Stored evidence does not match this development replay"


def state(db: Path) -> dict:
    """Return the board, plans and verified synthetic replay evidence, in fen and shares."""
    with _LOCK, closing(research.connect(db)) as conn:
        if not conn.execute("SELECT 1 FROM families UNION ALL SELECT 1 FROM specs LIMIT 1").fetchone():
            research.cycle(conn, pilot.plan())
        view = board.collect(db)
        view.update(synthetic=True, plans=list(_plans(conn).values()))
        archived = dict(conn.execute("SELECT trial, body FROM decisions"))
    specs = {spec["id"]: spec for spec in view["specs"]}
    rows, scoring = t0_rule.development(), t0_rule.evaluator_digest()
    data = digest(canonical(rows))
    for trial in view["trials"]:
        _expand(trial, specs[trial["spec_id"]], rows, scoring, data, archived.get(trial["number"]))
    return view


def _pilot() -> dict:
    with TemporaryDirectory() as folder:
        result = pilot.run(Path(folder))
    fields = ("events", "settled", "pending", "fills", "increment", "duplicates_ignored",
              "replayed_days", "live_venue", "paused", "residual")
    return {"synthetic": True,
            "final_review": {k: result["final_review"][k] for k in ("verdict", "second_attempt")},
            "paper": {k: result["paper"][k] for k in fields}}


def action(db: Path, kind: str, payload: dict) -> dict:
    """Accept only locked synthetic research actions. A pilot uses a disposable separate book."""
    if (not isinstance(kind, str) or kind not in _FIELDS or type(payload) is not dict
            or set(payload) != _FIELDS[kind]):
        raise ValueError("Unsupported action or fields")
    if kind == "pilot":
        return _pilot()
    with _LOCK, closing(research.connect(db)) as conn:
        if kind == "create":
            return _create(conn, payload)
        name = payload.get("family", payload.get("id"))
        if not research.valid_id(name):
            raise ValueError("Invalid identifier")
        if kind == "freeze":
            if not conn.execute("SELECT 1 FROM specs WHERE id=?", (name,)).fetchone():
                raise ValueError("Unknown experiment")
            last = next((t for t in reversed(state(db)["trials"]) if t["spec_id"] == name), None)
            if not last or last["error"] or last["decision"] != "CANDIDATE":
                raise ValueError("Expected a verified development candidate")
            return research.freeze(conn, name)
        plan = _plans(conn).get(name)
        if not plan or research.family_state(conn, name)["frozen"]:
            raise ValueError("Unknown or frozen family")
        reason = None
        if kind == "recover":
            reason = _text(payload["reason"], 500)
            if not any(t["status"] == "RUNNING" for t in research.summary(conn, name)["trials"]):
                raise ValueError("No running trial to recover")
        return research.cycle(conn, plan, recover=reason)
