"""SQLite persistence for research runs and backtest records."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import json
import sqlite3
from uuid import uuid4


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:12]}"


def _dump(value) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _load(value, fallback=None):
    if value is None:
        return fallback
    try:
        return json.loads(value)
    except ValueError:
        return fallback


class BacktestStore:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self._connect() as con:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY,
                    prompt TEXT NOT NULL,
                    status TEXT NOT NULL,
                    mode TEXT,
                    model TEXT,
                    created_at TEXT NOT NULL,
                    finished_at TEXT,
                    stages TEXT NOT NULL,
                    result TEXT,
                    error TEXT
                );
                CREATE TABLE IF NOT EXISTS backtests (
                    id TEXT PRIMARY KEY,
                    run_id TEXT,
                    created_at TEXT NOT NULL,
                    strategy TEXT NOT NULL,
                    metrics TEXT NOT NULL,
                    equity TEXT NOT NULL,
                    trades TEXT NOT NULL
                );
                """
            )

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.path, timeout=20)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("PRAGMA busy_timeout=5000")
        return con

    # ---------- runs ----------

    def create_run(self, prompt: str, mode: str, model: str, stages: list[dict]) -> dict:
        run_id = _new_id("run")
        with self._connect() as con:
            con.execute(
                "INSERT INTO runs (id, prompt, status, mode, model, created_at, stages) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, prompt, "queued", mode, model, _now(), _dump(stages)),
            )
        return self.get_run(run_id)

    def update_run(self, run_id: str, **fields) -> dict:
        allowed = {"status", "mode", "model", "finished_at", "stages", "result", "error"}
        if set(fields) - allowed:
            raise ValueError("未知的运行字段")
        values = []
        columns = []
        for key, value in fields.items():
            columns.append(f"{key} = ?")
            if key in {"stages", "result"} and value is not None:
                values.append(_dump(value))
            else:
                values.append(value)
        if not columns:
            return self.get_run(run_id)
        values.append(run_id)
        with self._connect() as con:
            con.execute(f"UPDATE runs SET {', '.join(columns)} WHERE id = ?", values)
        return self.get_run(run_id)

    def _row_to_run(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "prompt": row["prompt"],
            "status": row["status"],
            "mode": row["mode"],
            "model": row["model"],
            "created_at": row["created_at"],
            "finished_at": row["finished_at"],
            "stages": _load(row["stages"], []),
            "result": _load(row["result"], None),
            "error": row["error"],
        }

    def get_run(self, run_id: str) -> dict:
        with self._connect() as con:
            row = con.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return self._row_to_run(row)

    def list_runs(self, limit: int = 50) -> list[dict]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT * FROM runs ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
        return [self._row_to_run(row) for row in rows]

    def count_runs(self) -> int:
        with self._connect() as con:
            return int(con.execute("SELECT count(*) FROM runs").fetchone()[0])

    def recent_context(self, limit: int = 8) -> list[dict]:
        """Last finished turns, oldest first, for the conversational planner."""
        with self._connect() as con:
            rows = con.execute(
                "SELECT prompt, status, result, error FROM runs "
                "WHERE status IN ('succeeded', 'failed') "
                "ORDER BY created_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()
        items = []
        for row in reversed(rows):
            result = _load(row["result"], None) or {}
            kind = result.get("kind") or ("research" if result.get("backtest_id") else "chat")
            items.append({
                "prompt": row["prompt"],
                "status": row["status"],
                "kind": kind,
                "answer": str(result.get("answer") or row["error"] or "")[:800],
                "strategy": result.get("strategy"),
            })
        return items

    # ---------- backtests ----------

    def save_backtest(self, run_id: str, strategy: dict, result: dict) -> str:
        backtest_id = _new_id("bt")
        with self._connect() as con:
            con.execute(
                "INSERT INTO backtests (id, run_id, created_at, strategy, metrics, equity, trades) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (backtest_id, run_id, _now(), _dump(strategy), _dump(result["metrics"]),
                 _dump(result["equity"]), _dump(result["trades"])),
            )
        return backtest_id

    def _row_to_backtest(self, row: sqlite3.Row, full: bool = True) -> dict:
        value = {
            "id": row["id"],
            "run_id": row["run_id"],
            "created_at": row["created_at"],
            "strategy": _load(row["strategy"], {}),
            "metrics": _load(row["metrics"], {}),
        }
        if full:
            value["equity"] = _load(row["equity"], [])
            value["trades"] = _load(row["trades"], [])
        return value

    def get_backtest(self, backtest_id: str) -> dict:
        with self._connect() as con:
            row = con.execute("SELECT * FROM backtests WHERE id = ?", (backtest_id,)).fetchone()
        if row is None:
            raise KeyError(backtest_id)
        return self._row_to_backtest(row, full=True)

    def list_backtests(self, limit: int = 50) -> list[dict]:
        with self._connect() as con:
            rows = con.execute(
                "SELECT * FROM backtests ORDER BY created_at DESC, rowid DESC LIMIT ?", (limit,)).fetchall()
        return [self._row_to_backtest(row, full=False) for row in rows]

    def count_backtests(self) -> int:
        with self._connect() as con:
            return int(con.execute("SELECT count(*) FROM backtests").fetchone()[0])
