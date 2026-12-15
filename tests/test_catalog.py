from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

import duckdb

from server.catalog import _minute_bounds, inventory


class CatalogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.clean = Path(tmp.name) / "user's clean"
        self.clean.mkdir()
        with duckdb.connect(":memory:") as con:
            con.execute("""
                COPY (SELECT * FROM (VALUES ('A', '20240403'), ('A', '20240401'),
                                            ('B', '20240401')) t(ts_code, trade_date))
                TO ? (FORMAT PARQUET)
            """, [str(self.clean / "stock_daily.parquet")])

    def test_daily_coverage_is_separate_from_minute_coverage(self):
        monthly = self.clean / "stock_1m" / "2024"
        monthly.mkdir(parents=True)
        with duckdb.connect(":memory:") as con:
            for month in ("01", "02"):
                con.execute("""
                    COPY (SELECT 'A' AS ts_code, ? AS trade_date, i AS vol
                          FROM range(5000) t(i)) TO ? (FORMAT PARQUET, ROW_GROUP_SIZE 2048)
                """, [f"2024{month}05", str(monthly / f"2024-{month}.parquet")])
        (self.clean / "config.toml").write_text("ignore")
        result = inventory(self.clean)
        self.assertEqual((result["symbols"], result["days"], result["daily_bars"]), (2, 2, 3))
        self.assertEqual((result["first_day"], result["last_day"]), ("2024-04-01", "2024-04-03"))
        self.assertEqual((result["minute_first_day"], result["minute_last_day"]),
                         ("2024-01-05", "2024-02-05"))
        self.assertEqual((result["minute_bars"], result["partitions"]), (10000, 2))
        self.assertEqual([row["name"] for row in result["files"]], ["stock_1m", "stock_daily.parquet"])
        self.assertEqual(result["files"][0]["bytes"], sum(p.stat().st_size for p in monthly.iterdir()))

    def test_missing_minutes_do_not_substitute_daily_coverage(self):
        result = inventory(self.clean)
        self.assertEqual(result["minute_bars"], 0)
        self.assertEqual(result["minute_first_day"], "")
        self.assertEqual(result["minute_last_day"], "")
        with self.assertRaises(ValueError):
            inventory(self.clean / "missing")

    def test_missing_footer_dates_only_read_boundary_partition(self):
        con = Mock()
        con.execute.return_value.fetchall.return_value = [
            ("first", 10, None, None, False), ("middle", 12, None, None, False),
            ("last", 20, "20240301", "20240330", True),
        ]
        con.execute.return_value.fetchone.return_value = ("20240102", "20240131")
        self.assertEqual(_minute_bounds(con, [Path("first"), Path("middle"), Path("last")]),
                         (42, "2024-01-02", "2024-03-30"))
        self.assertEqual(con.execute.call_count, 2)
        self.assertEqual(con.execute.call_args.args[1], ["first"])
