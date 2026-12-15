from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import duckdb

from quantlab.smart_money import evaluate
from server.quant_q import compute


class QuantQTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.clean = Path(temp.name)
        self.days = [(date(2024, 1, 27) + timedelta(days=i)).isoformat() for i in range(11)]
        self.daily = [dict(day=day, code="A", adj_factor=1 if i < 5 else 2)
                      for i, day in enumerate(self.days)]
        root = self.clean / "stock_1m" / "2024"
        root.mkdir(parents=True)
        self.source = [dict(day=self.days[0], code="A", member=True)]
        with duckdb.connect() as db:
            for month in ("2024-01", "2024-02"):
                # Auction rows, a bad minute for B, and a duplicate for C must not affect A.
                path = root / f"{month}.parquet"
                db.execute("""
                    COPY (
                        SELECT ts_code, strftime(d, '%Y%m%d') AS trade_date,
                            d + (i + IF(i <= 120, 570, 660)) * INTERVAL 1 MINUTE AS dt,
                            IF(month(d)=1, 10, 5) AS open,
                            IF(month(d)=1, 10, 5) + IF(i=1, 1, 0) AS close,
                            IF(i=0, 999999, IF(i=2, 0, 1)) AS vol,
                            vol * close * 100.0::DOUBLE AS amount
                        FROM generate_series(DATE '2024-01-27', DATE '2024-02-06', INTERVAL 1 DAY) t(d),
                            range(241) AS minutes(i), (VALUES ('A'), ('B'), ('C'), ('C')) AS codes(ts_code)
                        WHERE strftime(d,'%Y-%m') = ?
                          AND NOT (ts_code='B' AND d=DATE '2024-02-01' AND i=1)
                    ) TO ? (FORMAT PARQUET)
                """, [month, str(path)])
        for row in self.daily:
            price = 10 / row["adj_factor"]
            for i in range(1, 241):
                hh, mm = divmod(i + (570 if i <= 120 else 660), 60)
                close = price + (i == 1)
                self.source.append(dict(code="A", day=row["day"], minute=hh * 100 + mm,
                                        factor=row["adj_factor"], pre_close=price,
                                        volume=0 if i == 2 else 100, open=price, close=close,
                                        amount=0 if i == 2 else 100 * close))

    def test_matches_reference_across_month_and_split(self):
        actual = compute(self.clean, self.days, [], self.daily)
        expected = [(v["code"], v["day"], v["q"]) for v in evaluate(self.source)["values"]
                    if v["q"] is not None]
        self.assertEqual(len(actual), 2)
        self.assertEqual(actual, expected)

    def test_gaps_and_duplicates_are_not_filled(self):
        daily = [dict(row, code=code) for row in self.daily for code in ("A", "B", "C")]
        self.assertEqual(compute(self.clean, self.days, ["B", "C"], daily), [])
        self.assertEqual(compute(self.clean, self.days, ["A"], self.daily[:5]+self.daily[6:]), [])
        self.assertEqual(compute(self.clean, self.days[:9], ["A"], daily), [])

    def test_bounds_before_read(self):
        with self.assertRaisesRegex(ValueError, "20 只"):
            compute(self.clean, self.days, [str(i) for i in range(21)], self.daily)
        with self.assertRaisesRegex(ValueError, "升序"):
            compute(self.clean, self.days[::-1], [], self.daily)
