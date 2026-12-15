"""Parquet + DuckDB data layer for market bars and factor values."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import json
import random
import statistics

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_ROOT = ROOT / ".local" / "workbench"
SNAPSHOT_JSON = ROOT / ".local" / "snapshots" / "dev" / "smart-money-csi300-2020q2.json"

FACTOR_CATALOG = {
    "smart_money_q": {
        "label": "聪明钱 Q",
        "category": "资金行为",
        "description": "按 20% 成交阈值和 10 日窗口计算的聪明钱比值，越高表示资金关注度越高。",
    },
    "momentum_10": {
        "label": "10 日动量",
        "category": "价格趋势",
        "description": "收盘价相对 10 个交易日前的变化率。",
    },
    "reversal_5": {
        "label": "5 日反转",
        "category": "价格反转",
        "description": "过去 5 个交易日收益的相反数，越高表示短期越超跌。",
    },
    "volatility_10": {
        "label": "10 日波动率",
        "category": "风险",
        "description": "过去 10 个交易日日收益率的标准差。",
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parquet_literal(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


def _derived_factor_sql(daily_literal: str) -> str:
    return factor_sql(f"SELECT code, day, close FROM read_parquet({daily_literal})")


def factor_sql(daily_query: str) -> str:
    return f"""
        WITH daily AS (
            {daily_query}
        ),
        calc AS (
            SELECT code, day, close,
                   LAG(close, 10) OVER (PARTITION BY code ORDER BY day) AS close_10,
                   LAG(close, 5) OVER (PARTITION BY code ORDER BY day) AS close_5,
                   close / NULLIF(LAG(close, 1) OVER (PARTITION BY code ORDER BY day), 0) - 1 AS ret
            FROM daily
        ),
        vol AS (
            SELECT code, day,
                   STDDEV_SAMP(ret) OVER (
                       PARTITION BY code ORDER BY day ROWS BETWEEN 9 PRECEDING AND CURRENT ROW
                   ) AS volatility
            FROM calc
        )
        SELECT 'momentum_10' AS factor_name, code, day,
               CASE WHEN close_10 > 0 THEN close / close_10 - 1 ELSE NULL END AS value
        FROM calc
        UNION ALL
        SELECT 'reversal_5', code, day,
               CASE WHEN close_5 > 0 THEN -(close / close_5 - 1) ELSE NULL END
        FROM calc
        UNION ALL
        SELECT 'volatility_10', code, day, volatility FROM vol
    """


class DataStore:
    """One local data root: parquet files plus a DuckDB catalog."""

    def __init__(self, root: Path | str = DEFAULT_DATA_ROOT):
        self.root = Path(root)
        self.parquet = self.root / "parquet"
        self.duckdb_path = self.root / "quant.duckdb"
        self.manifest_path = self.root / "manifest.json"

    # ---------- seeding ----------

    def manifest(self) -> dict:
        try:
            value = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def _files_ready(self) -> bool:
        names = ("minute_bars.parquet", "daily_bars.parquet", "factors.parquet")
        return (self.duckdb_path.is_file()
                and all((self.parquet / name).is_file() for name in names)
                and bool(self.manifest()))

    def ensure_seeded(self, source: str = "auto", force: bool = False) -> dict:
        if source not in {"auto", "snapshot", "synthetic"}:
            raise ValueError("未知的数据种子来源")
        current = self.manifest()
        if not force and self._files_ready() and (source == "auto" or current.get("source") == source):
            return current
        if source == "snapshot" and not SNAPSHOT_JSON.is_file():
            raise ValueError("本机缺少已登记的开发快照")
        chosen = ("snapshot" if SNAPSHOT_JSON.is_file() else "synthetic") if source == "auto" else source
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.parquet.mkdir(mode=0o700, parents=True, exist_ok=True)
        if chosen == "snapshot":
            try:
                manifest = self._seed_snapshot()
            except Exception:
                if source == "snapshot":
                    raise
                manifest = self._seed_synthetic()
        else:
            manifest = self._seed_synthetic()
        self.manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        return manifest

    def _new_seed_connection(self) -> duckdb.DuckDBPyConnection:
        if self.duckdb_path.exists():
            self.duckdb_path.unlink()
        return duckdb.connect(str(self.duckdb_path))

    def _seed_snapshot(self) -> dict:
        from quantlab import factor_view

        minute = self.parquet / "minute_bars.parquet"
        daily = self.parquet / "daily_bars.parquet"
        factors = self.parquet / "factors.parquet"
        con = self._new_seed_connection()
        try:
            con.execute(
                "COPY (SELECT code, CAST(day AS DATE) AS day, CAST(minute AS INTEGER) AS minute, "
                "open, GREATEST(open, close) AS high, LEAST(open, close) AS low, close, volume, "
                "amount, pre_close FROM read_json_auto(?) "
                "WHERE open IS NOT NULL AND close IS NOT NULL ORDER BY code, day, minute) "
                "TO ? (FORMAT PARQUET)",
                [str(SNAPSHOT_JSON), str(minute)],
            )
            con.execute(
                "COPY (SELECT code, day, arg_min(open, minute) AS open, max(high) AS high, "
                "min(low) AS low, arg_max(close, minute) AS close, sum(volume) AS volume, "
                "sum(amount) AS amount FROM read_parquet(?) GROUP BY code, day ORDER BY code, day) "
                "TO ? (FORMAT PARQUET)",
                [str(minute), str(daily)],
            )
            q_rows = []
            try:
                view = factor_view.overview()
                if view.get("available"):
                    q_rows = [(row["code"], date.fromisoformat(row["day"]), row["q"]) for row in view["rows"]]
            except Exception:
                q_rows = []
            q_union = ""
            if q_rows:
                con.execute("CREATE OR REPLACE TEMP TABLE smart_money (code VARCHAR, day DATE, value DOUBLE)")
                con.executemany("INSERT INTO smart_money VALUES (?, ?, ?)", q_rows)
                q_union = "UNION ALL SELECT 'smart_money_q', code, day, value FROM smart_money"
            derived = _derived_factor_sql(_parquet_literal(daily))
            con.execute(
                f"COPY (SELECT * FROM ({derived} {q_union}) ORDER BY factor_name, code, day) "
                f"TO {_parquet_literal(factors)} (FORMAT PARQUET)"
            )
            return self._finish_seed(con, "snapshot", "已登记开发快照", [
                ("minute_bars", minute), ("daily_bars", daily), ("factors", factors),
            ])
        finally:
            con.close()

    def _seed_synthetic(self) -> dict:
        codes = ["600001.SH", "600002.SH", "000001.SZ", "000002.SZ", "300001.SZ", "688001.SH"]
        days: list[date] = []
        cursor = date(2024, 1, 2)
        while len(days) < 120:
            if cursor.weekday() < 5:
                days.append(cursor)
            cursor += timedelta(days=1)
        rng = random.Random(20240102)
        daily_rows: list[tuple] = []
        minute_rows: list[tuple] = []
        for index, code in enumerate(codes):
            price = round(rng.uniform(8, 60), 2)
            drift = 0.0001 + index * 0.00003
            vol = 0.012 + (index % 3) * 0.004
            for day in days:
                previous = price
                opened = max(0.5, round(previous * (1 + rng.gauss(0, 0.008)), 2))
                closed = max(0.5, round(opened * (1 + rng.gauss(drift, vol)), 2))
                high = round(max(opened, closed) * (1 + abs(rng.gauss(0, 0.004))), 2)
                low = round(min(opened, closed) * (1 - abs(rng.gauss(0, 0.004))), 2)
                low = min(low, opened, closed)
                high = max(high, opened, closed)
                volume = int(rng.randint(800_000, 8_000_000))
                amount = round(volume * closed, 2)
                daily_rows.append((code, day, opened, high, low, closed, volume, amount))
                points = [opened, round(opened + (closed - opened) * 0.35, 2),
                          round(opened + (closed - opened) * 0.7, 2), closed]
                for minute, point in zip((931, 1000, 1300, 1500), points):
                    minute_rows.append((
                        code, day, minute, point,
                        round(max(point, opened) * 1.001, 2),
                        round(min(point, closed) * 0.999, 2),
                        point, max(1, volume // 4), round(amount / 4, 2), previous,
                    ))
                price = closed
        minute = self.parquet / "minute_bars.parquet"
        daily = self.parquet / "daily_bars.parquet"
        factors = self.parquet / "factors.parquet"
        con = self._new_seed_connection()
        try:
            con.execute("CREATE OR REPLACE TEMP TABLE daily_tmp (code VARCHAR, day DATE, open DOUBLE, high DOUBLE, "
                        "low DOUBLE, close DOUBLE, volume BIGINT, amount DOUBLE)")
            con.executemany("INSERT INTO daily_tmp VALUES (?, ?, ?, ?, ?, ?, ?, ?)", daily_rows)
            con.execute(f"COPY daily_tmp TO {_parquet_literal(daily)} (FORMAT PARQUET)")
            con.execute("CREATE OR REPLACE TEMP TABLE minute_tmp (code VARCHAR, day DATE, minute INTEGER, open DOUBLE, "
                        "high DOUBLE, low DOUBLE, close DOUBLE, volume BIGINT, amount DOUBLE, pre_close DOUBLE)")
            con.executemany("INSERT INTO minute_tmp VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", minute_rows)
            con.execute(f"COPY minute_tmp TO {_parquet_literal(minute)} (FORMAT PARQUET)")
            derived = _derived_factor_sql(_parquet_literal(daily))
            con.execute(
                f"COPY (SELECT * FROM ({derived}) ORDER BY factor_name, code, day) "
                f"TO {_parquet_literal(factors)} (FORMAT PARQUET)"
            )
            return self._finish_seed(con, "synthetic", "内置合成演示数据", [
                ("minute_bars", minute), ("daily_bars", daily), ("factors", factors),
            ])
        finally:
            con.close()

    def _finish_seed(self, con, source: str, source_label: str, files: list[tuple[str, Path]]) -> dict:
        for name, path in files:
            con.execute(f"CREATE OR REPLACE VIEW {name} AS SELECT * FROM read_parquet({_parquet_literal(path)})")
        counts = con.execute(
            "SELECT count(*), count(DISTINCT code), count(DISTINCT day), min(day), max(day) FROM daily_bars"
        ).fetchone()
        minute_count = con.execute("SELECT count(*) FROM minute_bars").fetchone()[0]
        factor_names = [row[0] for row in con.execute(
            "SELECT DISTINCT factor_name FROM factors ORDER BY factor_name").fetchall()]
        return {
            "source": source,
            "source_label": source_label,
            "seeded_at": _now(),
            "symbols": counts[1],
            "days": counts[2],
            "first_day": counts[3].isoformat(),
            "last_day": counts[4].isoformat(),
            "daily_bars": counts[0],
            "minute_bars": minute_count,
            "factors": factor_names,
        }

    # ---------- queries ----------

    def _query(self, sql: str, params: list | None = None) -> list[dict]:
        if not self._files_ready():
            raise ValueError("研究数据尚未初始化")
        con = duckdb.connect(str(self.duckdb_path), read_only=True)
        try:
            cursor = con.execute(sql, params or [])
            columns = [item[0] for item in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]
        finally:
            con.close()

    def overview(self) -> dict:
        manifest = self.manifest()
        rows = self._query(
            "SELECT count(*) AS daily_bars, count(DISTINCT code) AS symbols, count(DISTINCT day) AS days, "
            "min(strftime(day, '%Y-%m-%d')) AS first_day, max(strftime(day, '%Y-%m-%d')) AS last_day "
            "FROM daily_bars"
        )
        row = rows[0]
        minute_rows = self._query("SELECT count(*) AS n FROM minute_bars")[0]["n"]
        factor_rows = self._query("SELECT count(*) AS n FROM factors")[0]["n"]
        names = self.factor_names()
        return {
            "source": manifest.get("source", ""),
            "source_label": manifest.get("source_label", ""),
            "seeded_at": manifest.get("seeded_at", ""),
            "symbols": row["symbols"],
            "days": row["days"],
            "first_day": row["first_day"],
            "last_day": row["last_day"],
            "daily_bars": row["daily_bars"],
            "minute_bars": minute_rows,
            "factor_names": names,
            "factor_rows": factor_rows,
            "codes": self.codes(),
        }

    def factor_names(self) -> list[str]:
        present = {row["factor_name"] for row in self._query("SELECT DISTINCT factor_name FROM factors")}
        ordered = [name for name in FACTOR_CATALOG if name in present]
        ordered.extend(sorted(present - set(ordered)))
        return ordered

    def codes(self) -> list[str]:
        return [row["code"] for row in self._query("SELECT DISTINCT code FROM daily_bars ORDER BY code")]

    def symbol_count(self) -> int:
        return int(self._query("SELECT count(DISTINCT code) AS n FROM daily_bars")[0]["n"])

    factor_prices = "daily_bars"

    def evaluate_factors(self, horizon: int = 5) -> list[dict]:
        if type(horizon) is not int or not 1 <= horizon <= 20:
            raise ValueError("预测期需为 1 至 20 个交易日")
        results = []
        for name in self.factor_names():
            rows = self._query(
                f"""
                WITH f AS (
                    SELECT code, day, value FROM factors
                    WHERE factor_name = ? AND value IS NOT NULL
                ),
                b AS (
                    SELECT code, day, close,
                           LEAD(close, ?) OVER (PARTITION BY code ORDER BY day) AS future_close
                    FROM {self.factor_prices}
                ),
                joined AS (
                    SELECT f.day, f.value, b.future_close / b.close - 1 AS forward_return
                    FROM f JOIN b USING (code, day)
                    WHERE b.close > 0 AND b.future_close IS NOT NULL
                ),
                daily_ic AS (
                    SELECT day, corr(value, forward_return) AS ic, count(*) AS n
                    FROM joined GROUP BY day
                )
                SELECT strftime(day, '%Y-%m-%d') AS day, ic, n
                FROM daily_ic WHERE isfinite(ic) ORDER BY day
                """,
                [name, horizon],
            )
            ics = [float(row["ic"]) for row in rows]
            observations = sum(int(row["n"]) for row in rows)
            mean_ic = statistics.fmean(ics) if ics else None
            std_ic = statistics.stdev(ics) if len(ics) > 1 else (0.0 if ics else None)
            info = FACTOR_CATALOG.get(name, {"label": name, "category": "自定义", "description": ""})
            results.append({
                "name": name,
                "label": info["label"],
                "category": info["category"],
                "description": info["description"],
                "horizon": horizon,
                "mean_ic": mean_ic,
                "std_ic": std_ic,
                "icir": (mean_ic / std_ic) if mean_ic is not None and std_ic else None,
                "positive_ratio": (sum(value > 0 for value in ics) / len(ics)) if ics else None,
                "days": len(ics),
                "observations": observations,
            })
        results.sort(key=lambda item: abs(item["mean_ic"]) if item["mean_ic"] is not None else -1, reverse=True)
        return results

    def daily_rows(self) -> list[dict]:
        rows = self._query(
            "SELECT strftime(day, '%Y-%m-%d') AS day, code, open, high, low, close, volume "
            "FROM daily_bars WHERE open IS NOT NULL AND high IS NOT NULL AND low IS NOT NULL AND close IS NOT NULL "
            "ORDER BY day, code"
        )
        for row in rows:
            row["open"] = float(row["open"])
            row["high"] = float(row["high"])
            row["low"] = float(row["low"])
            row["close"] = float(row["close"])
            row["volume"] = int(row["volume"])
        return rows

    def factor_values(self, name: str) -> dict[tuple[str, str], float]:
        rows = self._query(
            "SELECT strftime(day, '%Y-%m-%d') AS day, code, value FROM factors "
            "WHERE factor_name = ? AND value IS NOT NULL",
            [name],
        )
        return {(row["day"], row["code"]): float(row["value"]) for row in rows}

    def bars_for_code(self, code: str, start: str, end: str) -> list[dict]:
        rows = self._query(
            "SELECT strftime(day, '%Y-%m-%d') AS day, open, high, low, close, volume FROM daily_bars "
            "WHERE code = ? AND day >= CAST(? AS DATE) AND day <= CAST(? AS DATE) "
            "AND open IS NOT NULL AND close IS NOT NULL ORDER BY day",
            [code, start, end],
        )
        for row in rows:
            row["open"] = float(row["open"])
            row["high"] = float(row["high"])
            row["low"] = float(row["low"])
            row["close"] = float(row["close"])
            row["volume"] = int(row["volume"])
        return rows
