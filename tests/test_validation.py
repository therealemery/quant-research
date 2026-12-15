import json
import math
import unittest

from quantlab.validation import audit_causality, deflated_sharpe, expanding_splits, newey_west


class SplitTests(unittest.TestCase):
    def test_training_labels_clear_every_test_boundary(self):
        folds = expanding_splits(16, train_size=4, test_size=3, label_horizon=2)
        self.assertEqual(folds[0], {"train": [0, 4], "test": [6, 9]})
        self.assertEqual(folds[-1], {"train": [0, 13], "test": [15, 16]})
        tested = []
        for fold in folds:
            start, stop = fold["test"]
            self.assertLess(fold["train"][1] - 1 + 2, start)
            tested.extend(range(start, stop))
        self.assertEqual(tested, list(range(6, 16)))

    def test_no_validation_or_invalid_split(self):
        for config in [(6, 4, 3, 2), (12, True, 3, 2), (12, 3, 0, 2), (12, 3, 2, -1)]:
            n, train, test, span = config
            with self.subTest(config=config), self.assertRaises(ValueError):
                expanding_splits(n, train_size=train, test_size=test, label_horizon=span)


class ReplayTests(unittest.TestCase):
    def test_causal_signal_replays_every_cut(self):
        obs = (5, 3, 4, 1, 4, 8, 9, 1)
        result = audit_causality(lambda x: [int(v >= x[0]) for v in x], obs)
        self.assertTrue(result["causal"])
        self.assertEqual(result["cuts_checked"], len(obs) - 1)
        json.dumps(result, allow_nan=False)

    def test_shift_minus_one_missed_by_three_cut_points(self):
        obs = (10, 9, 8, 7, 6, 7, 6, 5)

        def lookahead(x):
            return [int(b > a) for a, b in zip(x, x[1:])] + [0]

        for k in (2, 4, 6):
            self.assertEqual(lookahead(obs[:k]), lookahead(obs)[:k])
        self.assertFalse(audit_causality(lookahead, obs)["causal"])

    def test_future_perturbation_even_when_all_prefixes_match(self):
        def lookahead(x):
            return [int(b > a) for a, b in zip(x, x[1:])] + [0]

        result = audit_causality(lookahead, (9, 8, 7, 6, 5))
        self.assertFalse(result["causal"])
        self.assertEqual(result["reason"], "future_change")

    def test_distant_future_dependency_and_nondeterminism(self):
        def tail(x):
            return [int(x[-1] > 10) if i == 0 and len(x) > 3 else 0 for i in range(len(x))]

        self.assertFalse(audit_causality(tail, [9, 8, 5, 4])["causal"])
        sequence = iter([0, 1])
        self.assertEqual(audit_causality(lambda x: [next(sequence)] * len(x), [1, 2])["reason"],
                         "non_deterministic")

    def test_prefix_and_malformed_outputs(self):
        result = audit_causality(lambda x: [v / len(x) for v in x], [1, 2, 3])
        self.assertEqual(result["reason"], "prefix_change")
        for signal in (lambda x: x[:-1], lambda x: [math.nan] * len(x)):
            with self.assertRaises(ValueError):
                audit_causality(signal, [1, 2, 3])


class NeweyWestTests(unittest.TestCase):
    def test_hand_calculation_bartlett_one_lag(self):
        result = newey_west([0.01, 0.02, 0.03, 0.04], lags=1)
        # gamma0=1.25e-4, gamma1=0.3125e-4. SE = sqrt((gamma0+gamma1)/4).
        self.assertAlmostEqual(result["mean"], 0.025)
        self.assertAlmostEqual(result["standard_error"], 0.00625)
        self.assertAlmostEqual(result["t_stat"], 4.0)

    def test_zero_variance_and_bad_data(self):
        for value in (0.1, 0.0, -0.025):
            result = newey_west([value] * 3, lags=0)
            self.assertIsNone(result["t_stat"])
            json.dumps(result, allow_nan=False)
        for values, lags in (([1, 2], 2), ([1], 0), ([1, 2], True), ([1, math.inf], 1)):
            with self.assertRaises(ValueError):
                newey_west(values, lags=lags)


class DeflatedSharpeTests(unittest.TestCase):
    SAMPLE = [0.01, 0.02, 0.03, 0.04]

    def test_single_hypothesis_matches_hand_calculation(self):
        # Mean .025, population sd sqrt(.000125): Sharpe sqrt(5). Symmetric, fourth moment ratio 1.64.
        # z = sqrt(5) * sqrt(3) / sqrt(1 + .64 / 4 * 5) = 5 / sqrt(3).
        result = deflated_sharpe(self.SAMPLE, hypotheses=1)
        self.assertEqual((result["n"], result["hypotheses"], result["expected_max_sharpe"]), (4, 1, 0.0))
        self.assertAlmostEqual(result["sharpe"], 5 ** 0.5)
        self.assertAlmostEqual(result["skew"], 0.0)
        self.assertAlmostEqual(result["kurtosis"], 1.64)
        self.assertAlmostEqual(result["dsr"], 0.99805, places=4)

    def test_more_hypotheses_raise_the_bar(self):
        # Two trials: Euler gamma * inv_cdf(1 - 1/(2e)) / sqrt(3) = .5772 * .9005 / 1.7321.
        two = deflated_sharpe(self.SAMPLE, hypotheses=2)
        self.assertAlmostEqual(two["expected_max_sharpe"], 0.3001, places=3)
        self.assertAlmostEqual(two["dsr"], 0.9938, places=3)
        values = [deflated_sharpe(self.SAMPLE, hypotheses=n)["dsr"] for n in (1, 2, 10, 100)]
        self.assertEqual(values, sorted(values, reverse=True))
        self.assertAlmostEqual(values[-1], 0.8415, places=3)

    def test_degenerate_and_invalid_input(self):
        flat = deflated_sharpe([0.01] * 4, hypotheses=3)
        self.assertEqual((flat["sharpe"], flat["dsr"]), (None, None))
        json.dumps(flat, allow_nan=False)
        for returns, hypotheses in (([0.01], 1), (self.SAMPLE, 0), (self.SAMPLE, True), (self.SAMPLE, 1.5),
                                    ([0.01, math.nan], 1)):
            with self.subTest(returns=returns, hypotheses=hypotheses), self.assertRaises(ValueError):
                deflated_sharpe(returns, hypotheses=hypotheses)
