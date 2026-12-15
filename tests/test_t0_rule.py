from datetime import date
import json
import unittest

from quantlab.account import Account, Costs
from quantlab.t0 import Bar, Session, replay
from quantlab.t0_rule import CASH, SHARES, development, evaluate, reconcile, side, synthetic

CRITERIA = dict(min_periods=2, min_t=2.0, lags=0, hypotheses=1, min_dsr=0.5)


def row(day, prev_close, morning, exit_price, close):
    return dict(day=day, prev_close=prev_close, lower=900, upper=1100, morning=morning, close=close,
                entry=[1002, morning, 200000], exits=[[1441, exit_price, 60000]])


class T0RuleTests(unittest.TestCase):
    def test_direction_uses_only_the_morning_gap(self):
        self.assertEqual([side(d, 100) for d in (-250.0, -100.0, -99.9, 0.0, 99.9, 100.0, 250.0)],
                         [1, 1, 0, 0, 0, -1, -1])

    def test_matches_a_direct_replay_of_the_same_sessions(self):
        rows = [row("2020-01-02", 1000, 980, 995, 996), row("2020-01-03", 996, 1000, 1000, 1001),
                row("2020-01-06", 1001, 1021, 1006, 1005)]
        result = evaluate(rows, threshold_bps=100, **CRITERIA)
        days = [Session(date(2020, 1, 2), 900, 1100, 996, 1, Bar(1002, 980, 200000), (Bar(1441, 995, 60000),)),
                Session(date(2020, 1, 3), 900, 1100, 1001, 0, Bar(1002, 1000, 200000), (Bar(1441, 1000, 60000),)),
                Session(date(2020, 1, 6), 900, 1100, 1005, -1, Bar(1002, 1021, 200000), (Bar(1441, 1006, 60000),))]
        start = Account.open(date(2020, 1, 2), SHARES, SHARES, CASH)
        direct = replay(start, days)
        doubled = replay(start, days, costs=Costs(multiplier=2))
        # 2000 shares each way: 15 fen then 15 fen of spread, before costs.
        self.assertEqual(direct["net_fen"] + sum(f["fee"] for f in direct["fills"]), 2000 * 15 * 2)
        self.assertEqual((result["net_fen"], result["stressed_net_fen"]),
                         (direct["net_fen"], doubled["net_fen"]))
        self.assertEqual((result["fills"], result["days"], result["restoration_rate"]), (4, 3, 1.0))
        self.assertEqual(result["sides"], direct["sides"])
        stats = result["decision"]["statistics"]
        hold = [d["hold"] for d in direct["days"]]
        gains = [d["increment"] for d in direct["days"]]
        expected = [gains[0] / hold[0], 0.0, (gains[2] - gains[1]) / hold[2]]
        self.assertAlmostEqual(stats["mean"], sum(expected) / 3, places=15)
        self.assertEqual(stats["n"], 3)
        self.assertTrue(result["audit"]["causal"])
        json.dumps(result, allow_nan=False)

    def test_doubled_costs_can_reject_a_thin_edge(self):
        rows = [row("2020-01-02", 1000, 990, 995, 995), row("2020-01-03", 995, 985, 990, 990)]
        result = evaluate(rows, threshold_bps=100, **CRITERIA)
        self.assertGreater(result["net_fen"], 0)
        self.assertLess(result["stressed_net_fen"], 0)
        self.assertEqual(result["decision"]["decision"], "REJECT")
        self.assertIn("stress_nonpositive", result["decision"]["reasons"])

    def test_replay_must_reconcile_with_its_fills(self):
        start = Account.open(date(2020, 1, 2), SHARES, SHARES, CASH)
        day = Session(date(2020, 1, 2), 900, 1100, 996, 1, Bar(1002, 980, 200000), (Bar(1441, 995, 60000),))
        out = replay(start, [day])
        reconcile(start, out, 996)
        for tamper in (lambda o: o["fills"].pop(), lambda o: o["days"][-1].update(cash=o["days"][-1]["cash"] + 1),
                       lambda o: o["fills"][0].update(fee=0)):
            broken = json.loads(json.dumps(out))
            tamper(broken)
            with self.assertRaisesRegex(ValueError, "reconcile"):
                reconcile(start, broken, 996)

    def test_synthetic_sessions_are_seeded_and_replayable(self):
        rows = synthetic(7, date(2020, 1, 2), 30)
        self.assertEqual(rows, synthetic(7, date(2020, 1, 2), 30))
        self.assertNotEqual(rows, synthetic(8, date(2020, 1, 2), 30))
        self.assertEqual(len(rows), 30)
        self.assertTrue(all(date.fromisoformat(r["day"]).weekday() < 5 for r in rows))
        self.assertTrue(all(a["close"] == b["prev_close"] for a, b in zip(rows, rows[1:])))
        self.assertEqual(development(), development())
        result = evaluate(development(), threshold_bps=100, min_periods=40, min_t=2.0, lags=1,
                          hypotheses=2, min_dsr=0.95)
        self.assertEqual(result["decision"]["criteria"]["hypotheses"], 2)
        self.assertGreaterEqual(result["decision"]["statistics"]["dsr"], 0.95)
        self.assertEqual(result["days"], 60)
        self.assertLess(result["stressed_net_fen"], result["net_fen"])
        self.assertGreater(result["overnight_days"], 0)  # Thin afternoons leave a residual.

    def test_rejects_invalid_rows_and_thresholds(self):
        good = row("2020-01-02", 1000, 980, 995, 996)
        for bad in (dict(good, path="x"), dict(good, morning=0), dict(good, prev_close=1000.0),
                    dict(good, entry=[1002, 980]), dict(good, exits=[[1441, 995]]), dict(good, day="x"),
                    dict(good, close=2000), None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                evaluate([bad], threshold_bps=100, **CRITERIA)
        for threshold in (0, 2001, 100.0, True):
            with self.subTest(threshold=threshold), self.assertRaises(ValueError):
                evaluate([good, row("2020-01-03", 996, 1000, 1000, 1001)], threshold_bps=threshold, **CRITERIA)
        with self.assertRaises(ValueError):
            evaluate([], threshold_bps=100, **CRITERIA)
