"""On-demand, read-only smart-money Q over selected quant-data minute partitions."""
from collections import deque
from datetime import date
from itertools import groupby
from math import isfinite
from pathlib import Path

import duckdb

from quantlab.smart_money import _q


def _rank_inputs(rows, factor: float | None) -> list[tuple]:
    """A valid day has all 240 regular minutes once. Do not fill missing prices."""
    if factor is None or not isfinite(factor) or factor <= 0:
        return []
    values = []
    count = 0
    for count, (_, minute_of_day, open_, close, lots, amount) in enumerate(rows, 1):
        if (minute_of_day != count + (570 if count <= 120 else 660)
                or not all(v is not None and isfinite(v) and v > 0 for v in (open_, close))
                or type(lots) is not int or lots < 0
                or amount is None or not isfinite(amount) or amount < 0 or bool(lots) != bool(amount)):
            return []
        if lots:
            shares = lots * 100 / factor
            values.append((abs(close / open_ - 1) / shares ** 0.1, shares, amount))
    return values if count == 240 else []


def compute(clean: Path, days: list[str], codes: list[str],
            daily: list[dict]) -> list[tuple[str, str, float]]:
    """Compute the trailing ten-session Q. Include nine warm-up dates in days."""
    if days != sorted(set(days)) or any(date.fromisoformat(d).isoformat() != d for d in days):
        raise ValueError("聪明钱 Q 需要按升序排列且不重复的交易日。")
    universe = sorted(set(codes) or {row["code"] for row in daily})
    if len(universe) > 20 or len(universe) * len(days) > 25_000:
        raise ValueError("聪明钱 Q 请限定最多 20 只股票，含预热期最多 25,000 个标的交易日。")
    if len(days) < 10 or not universe:
        return []
    factors = {(row["code"], row["day"]): row["adj_factor"] for row in daily}
    monthly = [(month, list(group)) for month, group in groupby(days, key=lambda day: day[:7])]
    result = []
    with duckdb.connect(":memory:", config={"threads": 2}) as db:
        for code in universe:
            # One code and month per scan keeps reads prunable and Python memory bounded.
            window = deque(maxlen=10)
            for month, sessions in monthly:
                path = clean / "stock_1m" / month[:4] / f"{month}.parquet"
                if not path.is_file():
                    window.clear()
                    continue
                rows = db.execute("""
                    SELECT trade_date, hour(dt) * 60 + minute(dt), open, close, vol, amount
                    FROM read_parquet(?)
                    WHERE ts_code = ? AND trade_date BETWEEN ? AND ?
                      AND strftime(dt, '%Y%m%d') = trade_date
                      AND dt = date_trunc('minute', dt)
                      AND (CAST(dt AS TIME) BETWEEN TIME '09:31' AND TIME '11:30'
                        OR CAST(dt AS TIME) BETWEEN TIME '13:01' AND TIME '15:00')
                    ORDER BY trade_date, dt
                """, [str(path), code, sessions[0].replace("-", ""), sessions[-1].replace("-", "")]).fetchall()
                by_date = {day: list(group) for day, group in groupby(rows, key=lambda r: r[0])}
                for day in sessions:
                    ranked = _rank_inputs(by_date.get(day.replace("-", ""), []), factors.get((code, day)))
                    if not ranked:
                        window.clear()
                        continue
                    window.append(ranked)
                    if len(window) == 10:
                        value = _q([m for session in window for m in session], cutoff_pct=20)
                        if value is not None and isfinite(value):
                            result.append((code, day, value))
    return result
