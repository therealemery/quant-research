from pathlib import Path
import tempfile
import unittest

import duckdb

from server.quant_source import QuantSource


def fixture(root):
    clean = root / 'clean'
    clean.mkdir()
    with duckdb.connect() as db:
        db.execute("""
            COPY (SELECT code ts_code, strftime(DATE '2024-01-01'+i::INT,'%Y%m%d') trade_date,
                10 AS open, 11 AS high, 9 AS low, IF(i < 15,20,10) AS close, 12.5 AS vol,
                10 AS amount, IF(i < 15,1,2) AS adj_factor
                FROM (VALUES ('600000.SH'),('000001.SZ')) c(code), range(30) t(i))
            TO ? (FORMAT PARQUET)
        """, [str(clean / 'stock_daily.parquet')])
    return clean


class SourceTests(unittest.TestCase):
    def test_scope_warmup_and_split(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clean = fixture(root)
            selected = dict(start='2024-01-16', end='2024-01-29', codes=['600000'])
            data = QuantSource(root, clean, selected)
            self.assertEqual(data.scope['codes'], ['600000.SH'])
            self.assertEqual(data.daily_rows()[0]['volume'], 1250)
            self.assertEqual(data.overview()['days'], 14)
            self.assertEqual(data.overview()['catalog']['days'], 30)
            self.assertEqual(data.factor_values('momentum_10')['2024-01-16', '600000.SH'], 0)
            self.assertEqual(data.evaluate_factors()[0]['mean_ic'], None)
            data.persist()
            self.assertEqual(QuantSource(root, clean).scope, data.scope)
            for code in ['600001.SH', 'unknown', '600000.SH;']:
                with self.assertRaises(ValueError):
                    QuantSource(root, clean, dict(selected, codes=[code]))
