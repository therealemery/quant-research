import json
import unittest

from quantlab.decision import demo, evaluate


class DecisionTests(unittest.TestCase):
    def check(self, net=(0.01, 0.02, 0.03, 0.04), **overrides):
        opts = dict(stressed_returns=[r - 0.005 for r in net],
                    causal=True, min_periods=4, min_t=2.0, lags=1)
        return evaluate(net, **(opts | overrides))

    def test_reject_cost_failure_and_leakage_before_weak_evidence(self):
        for result, reason in (
            (self.check([-0.01, 0.0]), "net_nonpositive"),
            (self.check(stressed_returns=[0.0] * 4), "stress_nonpositive"),
            (self.check(causal=False, min_periods=100), "causality_failed"),
        ):
            self.assertEqual(result["decision"], "REJECT")
            self.assertIn(reason, result["reasons"])

    def test_demote_when_evidence_weak_or_missing(self):
        for result in (self.check([0.01]), self.check([0.01] * 4), self.check(min_t=4.5)):
            self.assertEqual(result["decision"], "DEMOTE")
            self.assertTrue(result["reasons"])
            json.dumps(result, allow_nan=False)

    def test_candidate_cannot_promote(self):
        result = self.check()
        self.assertEqual(result["decision"], "CANDIDATE")
        self.assertEqual(result["reasons"], [])
        self.assertAlmostEqual(result["statistics"]["t_stat"], 4.0)
        self.assertAlmostEqual(result["statistics"]["stress_mean"], 0.02)
        self.assertTrue(result["causal"])

    def test_invalid_preregistration_and_unpaired_data(self):
        for kwargs in ({"causal": "yes"}, {"min_t": 0}, {"min_periods": 1},
                       {"lags": 4}, {"lags": False}, {"stressed_returns": [0.01]},
                       {"stressed_returns": [float("nan")] * 4}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.check(**kwargs)
        with self.assertRaises(ValueError):
            self.check([])

    def test_demo_uses_only_validation_returns(self):
        result = json.loads(json.dumps(demo(), allow_nan=False))
        self.assertTrue(result["synthetic"])
        rows = sum(f["test"][1] - f["test"][0] for f in result["folds"])
        self.assertEqual(result["statistics"]["n"], rows)
        self.assertTrue(result["audit"]["causal"])
        self.assertIn(result["decision"], ("CANDIDATE", "DEMOTE", "REJECT"))

    def test_trial_count_deflates_the_evidence(self):
        # Sharpe .5 over 20 periods: t = 2.24 passes alone, but not as the best of 20 hypotheses.
        net = [0.03, -0.01] * 10
        opts = dict(stressed_returns=[r - 0.001 for r in net], min_periods=20, lags=0, min_dsr=0.95)
        alone = self.check(net, hypotheses=1, **opts)
        self.assertEqual((alone["decision"], alone["reasons"]), ("CANDIDATE", []))
        self.assertAlmostEqual(alone["statistics"]["dsr"], 0.9853, places=3)
        crowded = self.check(net, hypotheses=20, **opts)
        self.assertEqual((crowded["decision"], crowded["reasons"]), ("DEMOTE", ["deflated_sharpe_low"]))
        self.assertGreaterEqual(crowded["statistics"]["t_stat"], 2.0)
        self.assertLess(crowded["statistics"]["dsr"], 0.95)
        self.assertEqual(crowded["criteria"], {"min_periods": 20, "min_t": 2.0, "lags": 0,
                                               "hypotheses": 20, "min_dsr": 0.95})
        self.assertEqual(self.check([0.01] * 4, min_dsr=0.95)["reasons"], ["weak_evidence", "deflated_sharpe_low"])
        for bad in (dict(min_dsr=0), dict(min_dsr=1), dict(min_dsr=True), dict(min_dsr=float("nan")),
                    dict(hypotheses=0), dict(hypotheses=2.0)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.check(**bad)
