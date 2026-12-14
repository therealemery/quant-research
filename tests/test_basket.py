import json
import unittest
from dataclasses import replace

from quantlab.basket import Bar, Score, Session, demo, evaluate, fixture


def run(sessions, **options):
    opts = dict(capital_fen=1_200_000, top_n=1, sell_rank=1, fee_ppm=0)
    return evaluate(sessions, **(opts | options))


class BasketTests(unittest.TestCase):
    def test_two_controls_next_open_and_last_mark(self):
        report = json.loads(json.dumps(demo(), allow_nan=False))
        a, b, c, d = report["combined"]
        self.assertEqual(a["orders"], [])
        self.assertEqual(b["shares"], {"A": 300})
        self.assertEqual(report["reversal"][1]["shares"], {"B": 300})
        self.assertEqual(report["benchmark"][1]["shares"], {"A": 300, "B": 300})
        self.assertEqual(b["cash_fen"], 899_505)
        self.assertEqual(b["equity_fen"], 1_229_505)
        self.assertEqual(b["orders"][0]["signal_day"], a["day"])
        self.assertEqual(c["shares"], {"B": 300})
        self.assertEqual(c["cash_fen"], 958_416)
        self.assertEqual(d["orders"], [])
        self.assertEqual(d["shares"], c["shares"])

    def test_same_day_and_future_information_do_not_change_open_fills(self):
        a, b, c, d = fixture()
        revised = replace(b, bars=b.bars | {"A": Bar(1000, 700, 300)}, pool={})
        later = replace(c, bars=c.bars | {"A": Bar(700, 800, 0)})
        left, right = run([a, b, c, d]), run([a, revised, later, d])
        for name in ("combined", "benchmark", "reversal"):
            self.assertEqual(left[name][1]["orders"], right[name][1]["orders"])

    def test_blocked_sell_frozen_capital_and_buy_limit(self):
        a, b, c, d = fixture()
        b = replace(b, bars={"A": Bar(1000, 1000, 2000), "B": Bar(1000, 1000, 300, no_buy=True)})
        c = replace(c, bars=c.bars | {"A": Bar(1000, 1000, 2000, no_sell=True)})
        report = run([a, b, c, d])
        self.assertEqual(report["reversal"][1]["orders"][0]["reason"], "no_buy")
        blocked = report["combined"][2]
        self.assertEqual(blocked["shares"], {"A": 1200})
        self.assertEqual(blocked["cash_fen"], 0)
        self.assertEqual([o["reason"] for o in blocked["orders"]], ["no_sell", "cash"])

    def test_quantity_lot_fee_rounding_and_budget(self):
        a, b, c, d = fixture()
        b = replace(b, bars=b.bars | {"A": Bar(1001, 1001, 299)})
        row = run([a, b, c, d], capital_fen=200_200, fee_ppm=5)["combined"][1]
        self.assertEqual(row["shares"], {"A": 100})
        self.assertEqual(row["orders"][0]["fee_fen"], 1)
        self.assertEqual(row["cash_fen"], 100_099)
        row = run([a, b, c, d])["combined"][1]
        self.assertEqual(row["shares"], {"A": 200})
        self.assertEqual(row["orders"][0]["reason"], "capacity")

    def test_buffer_applies_only_within_signal_day_pool(self):
        a, b, c, d = fixture()
        changed = replace(b, pool={"A": Score(0, 0), "B": Score(1, 1)})
        self.assertEqual(run([a, changed, c, d], sell_rank=2)["combined"][2]["target"], ["A"])
        self.assertEqual(run(fixture(), sell_rank=2)["combined"][2]["target"], ["B"])

    def test_no_signal_differs_from_empty_eligible_pool(self):
        a, b, c, d = fixture()
        hold = run([a, replace(b, pool=None), c, d])["combined"][2]
        flat = run([a, replace(b, pool={}), c, d])["combined"][2]
        self.assertEqual(hold["shares"], {"A": 300})
        self.assertEqual(flat["shares"], {})
        self.assertEqual(flat["cash_fen"], 1_260_000)

    def test_missing_price_bad_score_or_unsorted_dates_rejected(self):
        a, b, c, d = fixture()
        for invalid in ([a, a], [b, a], [a, replace(b, bars={"B": b.bars["B"]})],
                        [a, replace(b, pool={"B": Score(float("nan"), 1)})],
                        [a, b, replace(c, bars={"B": c.bars["B"]}), d],
                        [a, Session("2020-01-09", {"A": Bar(1000, 500, -5)}, None)]):
            with self.assertRaises(ValueError):
                run(invalid)
