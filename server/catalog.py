"""Read-only coverage of the clean quant-data library, independent of study scope."""
from datetime import date
from pathlib import Path

import duckdb


def _iso(value) -> str:
    return date.fromisoformat(str(value)).isoformat() if value is not None else ""


def _minute_bounds(con, paths: list[Path]) -> tuple[int, str, str]:
    if not paths:
        return 0, "", ""
    # Parquet has one metadata row per column per row group. Count only one
    # column and take bounds from trade_date, not from the directory names.
    rows = con.execute("""
        SELECT file_name, sum(row_group_num_rows) FILTER (WHERE column_id = 0),
               min(stats_min_value) FILTER (WHERE path_in_schema = 'trade_date'),
               max(stats_max_value) FILTER (WHERE path_in_schema = 'trade_date'),
               bool_and(stats_min_value IS NOT NULL AND stats_max_value IS NOT NULL
                        AND min_is_exact IS NOT FALSE AND max_is_exact IS NOT FALSE)
                   FILTER (WHERE path_in_schema = 'trade_date')
        FROM parquet_metadata(?) GROUP BY file_name ORDER BY file_name
    """, [[str(path) for path in paths]]).fetchall()
    rows = [row for row in rows if row[1]]
    if not rows:
        return 0, "", ""

    def bounds(row):
        path, _, start, end, exact = row
        if not exact:
            # Project a single column from the boundary month only. No scan of
            # the rest of the multi-billion-row minute series is necessary.
            start, end = con.execute(
                "SELECT min(trade_date), max(trade_date) FROM read_parquet(?)", [path]
            ).fetchone()
        if start is None or end is None:
            raise ValueError("分钟行情边界分区缺少有效交易日")
        return _iso(start), _iso(end)

    first = bounds(rows[0])
    last = first if len(rows) == 1 else bounds(rows[-1])
    return sum(row[1] for row in rows), first[0], last[1]


def inventory(clean: Path) -> dict:
    """Count daily observations and monthly minute partitions, without seeding any database."""
    clean = Path(clean)
    daily = clean / "stock_daily.parquet"
    if not daily.is_file():
        raise ValueError("quant-data/clean 缺少 stock_daily.parquet")
    files = []
    minutes = []
    for path in sorted(clean.iterdir()):
        if path.is_file() and path.suffix == ".parquet":
            parts = [path]
        elif path.is_dir():
            parts = sorted(path.glob("[0-9][0-9][0-9][0-9]/[0-9][0-9][0-9][0-9]-[0-9][0-9].parquet"))
            if path.name == "stock_1m":
                minutes = parts
        else:
            continue
        if parts:
            files.append({"name": path.name, "bytes": sum(p.stat().st_size for p in parts),
                          "files": len(parts)})

    with duckdb.connect(":memory:") as con:
        count, symbols, days, start, end = con.execute("""
            SELECT count(*), count(DISTINCT ts_code), count(DISTINCT trade_date),
                   min(trade_date), max(trade_date)
            FROM read_parquet(?)
        """, [str(daily)]).fetchone()
        if not symbols or not days:
            raise ValueError("quant-data 日线缺少有效标的或交易日")
        minute_count, minute_start, minute_end = _minute_bounds(con, minutes)
    return {
        "symbols": symbols, "days": days, "daily_bars": count,
        "first_day": _iso(start), "last_day": _iso(end),
        "minute_bars": minute_count, "minute_first_day": minute_start,
        "minute_last_day": minute_end, "partitions": len(minutes), "files": files,
    }
