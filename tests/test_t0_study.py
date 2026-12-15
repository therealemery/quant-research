import json
import unittest
from unittest.mock import patch

from server.t0_study import study


class T0StudyTests(unittest.TestCase):
    def test_reconciles_against_development_fixture(self):
        result = study("回测合成底仓 T+0，阈值 100 bp")
        self.assertEqual(result, study("回测底仓做 T，偏离阈值 100 基点"))
        self.assertEqual(result, study("回测 T+0 100bp"))
        self.assertTrue(result["synthetic"])
        self.assertIn("非实盘", result["answer"])
        self.assertEqual(result["threshold_bps"], 100)
        self.assertEqual(len(result["curve"]), 60)
        self.assertEqual(len(result["fills"]), 55)
        self.assertEqual(result["metrics"]["net_fen"], 524325)
        self.assertEqual(result["metrics"]["stressed_net_fen"], 337352)
        last = result["curve"][-1]
        self.assertEqual(last["increment"], last["equity"] - last["hold"])
        self.assertEqual(last["increment"], result["metrics"]["net_fen"])
        self.assertEqual(last["cash"], result["opening"]["cash"] - sum(
            f["quantity"] * f["price"] + f["fee"] for f in result["fills"]))
        self.assertTrue(result["audit"]["causal"])
        json.dumps(result, allow_nan=False)

    def test_no_signal_no_trades(self):
        result = study("模拟底仓 T＋0 阈值 2000 BPS")
        self.assertEqual(result["threshold_bps"], 2000)
        self.assertEqual(result["fills"], [])
        self.assertEqual(result["metrics"]["net_fen"], 0)
        self.assertIsNone(result["metrics"]["restoration_rate"])
        json.dumps(result, allow_nan=False)

    def test_never_substitutes_a_different_request(self):
        with patch("server.t0_study.t0_rule.development") as data:
            for prompt in ("回测底仓T+0", "回测 100 bp", "如何回测T+0 100bp？", "不要回测T+0 100bp",
                           "T+0 100/300bp", "T+0 100bp 300bp", "T+0 100 300bp", "T+0 100bp 100bp",
                           "T+0 .5bp", "T+0 10 20bp",
                           "T+0 -100bp", "T+0 0bp", "T+0 2001bp", "T+0 100.5bp", "T+0 1%",
                           "实盘 T+0 100bp", "用真实行情回测T+0 100bp", "T+0 100bp 688668.SH",
                           "回测 301123 T+0 100bp", "T+0 100bp 鼎通科技", "T+0 100bp 止损",
                           "T+0 100bp MACD", "T+0 100bp 自定义交易时间"):
                with self.subTest(prompt=prompt), self.assertRaisesRegex(ValueError, "合成"):
                    study(prompt)
            data.assert_not_called()
