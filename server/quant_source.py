"""A bounded research view over the read-only quant-data master files."""
from datetime import date
import json
import os
from pathlib import Path
import re
from threading import RLock

import duckdb

from .catalog import inventory
from .data import DataStore, ROOT, _now, factor_sql
from .quant_q import compute


def source_path() -> Path:
    return Path(os.environ.get("QUANT_DATA_ROOT", ROOT.parent / "quant-data")).expanduser() / "clean"


def normalize(code: str) -> str:
    value = code.strip().upper()
    if re.fullmatch(r"\d{6}", value):
        value += ".SH" if value.startswith("6") else ".SZ"
    if not re.fullmatch(r"\d{6}\.(SH|SZ)", value):
        raise ValueError("请输入沪深股票代码，例如 600000.SH。")
    return value


def calendar(db, path: Path) -> list[str]:
    return [r[0] for r in db.execute("""
        SELECT DISTINCT strftime(strptime(trade_date, '%Y%m%d'), '%Y-%m-%d') AS d
        FROM read_parquet(?) ORDER BY d
    """, [str(path)]).fetchall()]


def default_scope(days):
    development = [d for d in days if d <= "2024-12-31"]
    selected = (development or days)[-60:]
    if not selected:
        raise ValueError("主库没有日线数据。")
    return dict(start=selected[0], end=selected[-1], codes=[])


class QuantSource(DataStore):
    factor_prices = "adjusted"

    def __init__(self, root: Path, clean: Path, scope=None):
        super().__init__(root)
        self.clean = clean
        self.path = clean / "stock_daily.parquet"
        self.catalog = inventory(clean)
        self._lock = RLock()
        self.db = duckdb.connect(":memory:", config={"threads": 4})
        self.selection = self.root / "quant-scope.json"
        days = calendar(self.db, self.path)
        if scope is None and self.selection.is_file():
            scope = json.loads(self.selection.read_text(encoding="utf8"))
        self._load(days, **(scope or default_scope(days)))

    def persist(self):
        temp = self.selection.with_suffix(".tmp")
        temp.write_text(json.dumps(self.scope), encoding="utf8")
        temp.replace(self.selection)

    def _load(self, days, start: str, end: str, codes: list[str]):
        try:
            first, last = date.fromisoformat(start), date.fromisoformat(end)
        except ValueError:
            raise ValueError("请输入 YYYY-MM-DD 格式的日期。") from None
        start, end = first.isoformat(), last.isoformat()
        if first > last or start < days[0] or end > days[-1]:
            raise ValueError(f"日线可选范围为 {days[0]} 至 {days[-1]}，请核对起止日期。")
        selected = [d for d in days if start <= d <= end]
        if len(selected) < 2:
            raise ValueError("至少需要两个交易日。")
        codes = sorted({normalize(c) for c in codes})
        self.scope = dict(start=start, end=end, codes=codes)
        pos = days.index(selected[0])
        warm = days[max(0, pos-10):pos]
        params = [str(self.path), first.strftime("%Y%m%d"), last.strftime("%Y%m%d")]
        where = "FROM read_parquet(?) WHERE trade_date BETWEEN ? AND ?"
        if codes:
            where += " AND ts_code IN (SELECT unnest(?))"
            params.append(codes)
        size = self.db.execute("SELECT count(*) " + where, params).fetchone()[0]
        if size > 400_000:
            raise ValueError(f"本次选择 {size:,} 条日线，单次上限为 400,000 条。请缩短区间或选择股票。")
        if not size:
            raise ValueError("所选区间和标的没有日线，请核对代码和上市日期。")
        params[1] = (warm or selected)[0].replace("-", "")
        self.db.execute("""
            CREATE TABLE inputs AS SELECT ts_code AS code, strptime(trade_date, '%Y%m%d')::DATE AS day,
                open, high, low, close, round(vol * 100)::BIGINT AS volume,
                amount * 1000 AS amount, adj_factor
        """ + where, params)
        self.db.execute("CREATE TABLE daily_bars AS SELECT * FROM inputs WHERE day >= ?", [first])
        counts = self._query("""
            SELECT count(*) daily_bars, count(DISTINCT code) symbols, count(DISTINCT day) AS days,
                   min(day)::VARCHAR first_day, max(day)::VARCHAR last_day FROM daily_bars
        """)[0]
        self._codes = super().codes()
        if set(codes) - set(self._codes):
            raise ValueError("部分标的在区间内没有日线，请检查代码和上市日期。")
        if counts["days"] < 2:
            raise ValueError("所选标的有效交易日不足两天。")
        if self.db.execute("""
            SELECT 1 FROM inputs GROUP BY code, day HAVING count(*) > 1 LIMIT 1
        """).fetchone():
            raise ValueError("主库存在重复日线，请检查数据。")
        self.db.execute("CREATE VIEW adjusted AS SELECT code, day, close * adj_factor AS close FROM daily_bars")
        sql = factor_sql("SELECT code, day, close * adj_factor AS close FROM inputs")
        self.db.execute(f"CREATE TABLE factors AS SELECT * FROM ({sql}) WHERE day >= ?", [first])
        qdays = warm[-9:] + selected
        if 2 <= len(codes) <= 20 and len(codes)*len(qdays) <= 25000 and self.catalog["partitions"]:
            daily = self._query("SELECT code, day::VARCHAR AS day, adj_factor FROM inputs")
            values = compute(self.clean, qdays, codes, daily)
            if values:
                self.db.executemany("INSERT INTO factors VALUES ('smart_money_q', ?, ?, ?)", values)
        self.db.execute("DROP TABLE inputs")
        self._overview = dict(**counts, source="quant-data", source_label="quant-data · 股票日线",
                              seeded_at=_now(), scope=self.scope, catalog=self.catalog, codes=self._codes,
                              minute_bars=self.catalog["minute_bars"], factor_names=self.factor_names(),
                              factor_rows=self.db.execute("SELECT count(value) FROM factors").fetchone()[0])

    def _query(self, sql, params=None):
        with self._lock:
            cursor = self.db.execute(sql, params or [])
            columns = [item[0] for item in cursor.description]
            return [dict(zip(columns, row)) for row in cursor.fetchall()]

    def overview(self):
        return self._overview

    def codes(self):
        return self._codes

    def symbol_count(self):
        return len(self._codes)

    def review(self, code, metrics):
        """Historical review uses its saved selection, independent of current scope."""
        start, end = metrics["start"], metrics["end"]
        params = [str(self.path), start.replace("-", ""), end.replace("-", "")]
        source = " FROM read_parquet(?) WHERE trade_date BETWEEN ? AND ?"
        known = metrics["scope"]["codes"] or [r["code"] for r in self._query(
            "SELECT DISTINCT ts_code AS code" + source + " ORDER BY code", params)]
        if code not in known:
            raise ValueError("标的不在原研究范围内")
        bars = self._query("""
            SELECT strptime(trade_date, '%Y%m%d')::DATE::VARCHAR AS day, open, high, low, close,
                   round(vol * 100)::BIGINT AS volume
        """ + source + " AND ts_code = ? ORDER BY trade_date", [*params, code])
        return known, bars
