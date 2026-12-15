"""Tests for rank aggregation, validation and signal/execution separation."""
import unittest

from server.engine import _blend_scores, run_backtest, validate_strategy

COMPONENTS = [{"factor": "x", "direction": "high"}, {"factor": "y", "direction": "low"}]
BLEND = {"type": "factor_blend", "components": COMPONENTS, "top_n": 1, "rebalance_days": 1}


class Prices:
    def __init__(self):
        self.rows = [dict(day=day, code=code, open=10, close=10)
                     for day in ("01", "02", "03") for code in "ABC"]
        self.values = {
            "x": {("01", "A"): 1_000_000, ("01", "B"): 2, ("01", "C"): 1,
                  ("02", "A"): 1, ("02", "B"): 2, ("02", "C"): 3},
            "y": {("01", "A"): 3, ("01", "B"): 1, ("01", "C"): 2,
                  ("02", "A"): 3, ("02", "B"): 2, ("02", "C"): 1},
        }

    def factor_names(self):
        return list(self.values)

    def symbol_count(self):
        return 3

    def daily_rows(self):
        return self.rows

    def factor_values(self, name):
        return self.values[name]


class BlendTests(unittest.TestCase):
    def test_component_validation(self):
        for bad in (None, [], COMPONENTS[:1], COMPONENTS * 3, [*COMPONENTS, COMPONENTS[0]],
                    [*COMPONENTS, {}], [*COMPONENTS, "x"], [*COMPONENTS, {"factor": "z", "direction": []}],
                    [*COMPONENTS, {"factor": "z", "direction": "high", "weight": 0.5}],
                    [*COMPONENTS, {"factor": "unknown", "direction": "low"}]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_strategy(dict(BLEND, components=bad), list("xyz"), 3)
        with self.assertRaises(ValueError):
            validate_strategy(dict(BLEND, top_n=4), ["x", "y"], 3)
        four = COMPONENTS + [{"factor": name, "direction": "high"} for name in "zw"]
        strategy = validate_strategy(dict(BLEND, components=four), list("xyzw"), 3)
        self.assertEqual(strategy["components"], four)
        self.assertNotIn("factor", strategy)

    def test_rank_not_magnitude_and_next_open(self):
        data = Prices()
        trades = run_backtest(data, BLEND)["trades"]
        self.assertEqual([(t["date"], t["side"], t["code"]) for t in trades],
                         [("02", "buy", "B"), ("03", "sell", "B"), ("03", "buy", "C")])
        data.values["x"]["02", "B"] = 1000
        data.values["y"]["02", "B"] = 0
        self.assertEqual(run_backtest(data, BLEND)["trades"][0], trades[0])

    def test_midrank_and_missing_values(self):
        x = {("01", "A"): 5, ("01", "B"): 5, ("01", "C"): 20}
        y = {("01", "A"): 1, ("01", "B"): 2}
        for missing in (None, float("nan"), float("inf")):
            y["01", "C"] = missing
            scores = _blend_scores("01", "ABC", [(x, 1), (y, -1)])
            self.assertEqual(dict((code, score) for score, code in scores), {"A": .875, "B": .625})
        data = Prices()
        data.values["y"] = {}
        with self.assertRaisesRegex(ValueError, "所有指定因子"):
            run_backtest(data, BLEND)

    def test_missing_next_open_does_not_rerank(self):
        data = Prices()
        data.rows.remove(dict(day="02", code="B", open=10, close=10))
        trades = run_backtest(data, BLEND)["trades"]
        self.assertEqual([(t["date"], t["code"]) for t in trades], [("03", "C")])
