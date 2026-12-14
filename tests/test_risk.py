import json
import unittest
from datetime import date, timedelta
from math import prod
from random import Random

from quantlab.risk import Day, Pick, demo, evaluate


PICKS = (Pick("A", "甲"), Pick("B", "乙"))
DAYS = (
    Day("20200102", PICKS, (0.12, 0.10)),
    Day("20200103", PICKS, (-0.19, -0.19)),
    Day("20200106", PICKS, (0.06, 0.16)),
    Day("20200107", PICKS, (-0.08, -0.10)),
)


class RiskAdapterTests(unittest.TestCase):
    def test_legacy_tranche_reconciliation(self):
        # Legacy run + tranche_daily: independent even/odd cumulative products.
        weights = iter((0.25, -1, 2, 0.5))
        result = evaluate(DAYS, lambda *_: next(weights), round_trip_bps=100)
        self.assertEqual([d["position"] for d in result["daily"]], [0.25, 0, 1, 0.5])
        for field, expected in (
            ("strategy", [1.0125, 1.0125, 1.06375, 1.03875]),
            ("benchmark", [1.05, 0.95, 1.005, 0.965]),
        ):
            prior = 1
            for row, nav in zip(result["daily"], expected, strict=True):
                self.assertAlmostEqual(row[field + "_nav"], nav)
                self.assertAlmostEqual(row[field + "_return"], nav / prior - 1)
                prior = nav
        self.assertAlmostEqual(result["benchmark_max_drawdown"], 1 - 0.95 / 1.05)
        self.assertAlmostEqual(result["strategy_max_drawdown"], 1 - 1.03875 / 1.06375)

    def test_synthetic_year_matches_independent_tranche_products(self):
        rng = Random(713)
        picks = tuple(Pick(str(k), f"股票{k}") for k in range(15))
        days = []
        current = date(2000, 1, 3)
        while len(days) < 242:
            if current.weekday() < 5:
                labels = tuple(rng.uniform(-0.1, 0.1) for _ in picks)
                days.append(Day(current.strftime("%Y%m%d"), picks, labels))
            current += timedelta(days=1)
        weights = [rng.random() for _ in days]
        policy = iter(weights)
        result = evaluate(days, lambda *_: next(policy), round_trip_bps=15)
        baskets = [sum(day.returns) / 15 - 0.0015 for day in days]
        for field, exposure in (("strategy", weights), ("benchmark", [1.0] * len(days))):
            growth = [1 + r * p for r, p in zip(baskets, exposure, strict=True)]
            for i, row in enumerate(result["daily"], start=1):
                legacy_nav = (prod(growth[:i:2]) + prod(growth[1:i:2])) / 2
                self.assertAlmostEqual(row[field + "_nav"], legacy_nav, places=12)

    def test_first_loss_drawdown_counts_starting_capital(self):
        day = Day("20200103", PICKS, (-0.10, -0.10))
        result = evaluate([day], lambda *_: 0)
        self.assertAlmostEqual(result["benchmark_max_drawdown"], 0.05)
        self.assertEqual(result["strategy_max_drawdown"], 0)

    def test_hist_lag_two_sessions_and_today_whitelist(self):
        observed = []

        def policy(history, today):
            self.assertEqual(today._fields, ("trade_date", "picks"))
            self.assertEqual(today.picks[0]._fields, ("ts_code", "name"))
            observed.append(history)
            return 1

        result = evaluate(DAYS, policy)
        self.assertEqual(observed, [(), (), DAYS[:1], DAYS[:2]])
        for row in result["daily"]:
            self.assertEqual(row["strategy_return"], row["benchmark_return"])

    def test_future_label_perturbation(self):
        def policy(history, today):
            return int(bool(history) and history[-1].returns[0] > 0)

        altered = (DAYS[0]._replace(returns=(-0.5, -0.5)), *DAYS[1:])
        def positions(days):
            return [d["position"] for d in evaluate(days, policy)["daily"]]

        self.assertEqual(positions(DAYS), [0, 0, 1, 0])
        self.assertEqual(positions(altered), [0, 0, 0, 0])

    def test_reject_bad_inputs(self):
        for sample in (
            (), DAYS[::-1], DAYS[:1] * 2,
            (Day("20200102", PICKS, (0.1,)),),
            (Day("20200102", PICKS, (float("nan"), 0)),),
            (Day("20200102", PICKS[:1] * 2, (0, 0)),),
            (Day("20200102", (), ()),),
        ):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                evaluate(sample, lambda *_: 1)
        for fee in (-1, True, 10001):
            with self.assertRaises(ValueError):
                evaluate(DAYS, lambda *_: 1, round_trip_bps=fee)
        with self.assertRaises(ValueError):
            evaluate(DAYS, lambda *_: float("inf"))

    def test_demo_is_json_and_synthetic(self):
        result = json.loads(json.dumps(demo(), allow_nan=False))
        self.assertTrue(result["synthetic"])
        self.assertEqual(result["booking"], "decision_date")


if __name__ == "__main__":
    unittest.main()
