import copy
import json
import unittest

from quantlab.proposal import review, screen_code

SHA = "a" * 64
PAGES = [
    "合成研报 1 / 2\n步骤 1 回溯取过去 10 个交易日的分钟数据；\n步骤 2 构造指标 S = |R| / V^0.5 ；",
    "合成研报 2 / 2\n样本空间为全体 A 股。每月月初调仓，交易费率千分之三。\n回测时段为 2013 年至 2019 年。",
]


def draft(**changes):
    base = {
        "id": "toy-smart-money",
        "source": {"title": "合成研报", "sha256": SHA, "pages": 2},
        "hypothesis": "高 S 分钟的成交均价相对全部分钟的均价含有信息。",
        "variables": {"R": "分钟涨跌幅", "V": "分钟成交量"},
        "claims": [
            {"field": "formula", "value": "S = |R| / V^0.5", "page": 1, "quote": "构造指标 S = |R| / V^0.5"},
            {"field": "window", "value": 10, "page": 1, "quote": "回溯取过去 10 个交易日的分钟数据"},
            {"field": "universe", "value": "全体 A 股", "page": 2, "quote": "样本空间为全体 A 股"},
            {"field": "rebalance", "value": "每月月初调仓", "page": 2, "quote": "每月月初调仓"},
            {"field": "sample_period", "value": "2013 年至 2019 年", "page": 2,
             "quote": "回测时段为 2013 年至 2019 年"},
        ],
        "deviations": [],
        "undetermined": [{"field": "cost", "question": "千分之三是单边还是双边"}],
        "challenges": [{"text": "参数与结论出自同一段回测", "page": 2, "quote": "回测时段为 2013 年至 2019 年"},
                       {"text": "容量未讨论", "page": None, "quote": None}],
        "code": None,
    }
    return copy.deepcopy(base) | changes


def claim(name, **changes):
    document = draft()
    next(c for c in document["claims"] if c["field"] == name).update(changes)
    return document


class ProposalTests(unittest.TestCase):
    def blocked(self, document, reason):
        result = review(document, PAGES, SHA)
        self.assertEqual(result["status"], "BLOCKED")
        self.assertIn(reason, result["reasons"])
        return result

    def test_reviewable_draft_locates_every_claim(self):
        document = draft()
        result = review(document, PAGES, SHA)
        self.assertEqual((result["status"], result["kind"], result["reasons"]), ("REVIEWABLE", "replication", []))
        located = {c["field"]: (c["page"], c["line"]) for c in result["claims"]}
        self.assertEqual(located, {"formula": (1, 3), "window": (1, 2), "universe": (2, 2),
                                   "rebalance": (2, 2), "sample_period": (2, 3)})
        self.assertEqual(result["undetermined"], document["undetermined"])
        self.assertEqual([c["text"] for c in result["challenges"]], ["参数与结论出自同一段回测", "容量未讨论"])
        self.assertEqual(len(result["draft_sha256"]), 64)
        text = json.dumps(result, ensure_ascii=False, allow_nan=False)
        self.assertNotIn("PASS", text)
        self.assertNotIn("APPROVED", text)

    def test_extraction_whitespace_does_not_matter(self):
        result = review(claim("window", quote="回溯取过去10个交易日\n的分钟数据"), PAGES, SHA)
        self.assertEqual(result["status"], "REVIEWABLE")

    def test_missing_citation_blocks(self):
        self.blocked(claim("window", quote="回溯取过去 20 个交易日的分钟数据", value=20), "missing_citation:window")
        self.blocked(claim("window", page=2), "missing_citation:window")
        self.blocked(claim("window", quote="10 个"), "missing_citation:window")
        document = draft()
        document["claims"] = [c for c in document["claims"] if c["field"] != "universe"]
        self.blocked(document, "missing_field:universe")
        document = draft()
        document["challenges"][0]["quote"] = "原文没有这句话的内容"
        self.blocked(document, "missing_citation:challenge-1")
        self.blocked(draft(challenges=[]), "no_challenge")

    def test_altered_window_blocks_unless_declared_as_variant(self):
        self.blocked(claim("window", value=5), "unsupported_value:window")
        self.blocked(claim("formula", value="S = |R| / V^0.1"), "unsupported_value:formula")
        change = {"field": "window", "value": 5, "reason": "检验短窗口"}
        result = review(draft(deviations=[change]), PAGES, SHA)
        self.assertEqual((result["status"], result["kind"]), ("REVIEWABLE", "variant"))
        self.assertEqual(result["deviations"], [change])
        for bad in (dict(change, value=10), dict(change, field="beta"), dict(change, reason=" ")):
            with self.subTest(bad=bad):
                self.blocked(draft(deviations=[bad]), "invalid_deviation:" + bad["field"])

    def test_code_that_reads_market_data_blocks(self):
        for code, reason in (
            ("import pandas as pd\ndf = pd.read_hdf('daily_pv.h5')", "code:import:pandas"),
            ("rows = open('/Users/x/quant-data/clean/stock_daily.parquet').read()", "code:name:open"),
            ("from pathlib import Path", "code:import:pathlib"),
            ("from . import loader", "code:import:."),
            ("x = ().__class__.__bases__", "code:attribute:__class__"),
            ("import math\nf = getattr(math, 'sqrt')", "code:name:getattr"),
            ("__builtins__['open']", "code:name:__builtins__"),
            ("def factor(:", "code:syntax"),
        ):
            with self.subTest(code=code):
                self.blocked(draft(code=code), reason)
        safe = ("from math import sqrt\n\ndef factor(rows):\n"
                "    return [abs(r['close'] / r['open'] - 1) / sqrt(r['volume']) for r in rows]\n")
        self.assertEqual(screen_code(safe), [])
        self.assertEqual(review(draft(code=safe), PAGES, SHA)["status"], "REVIEWABLE")

    def test_source_fingerprint_and_structure(self):
        self.assertIn("source_mismatch", review(draft(), PAGES, "b" * 64)["reasons"])
        self.assertIn("source_mismatch", review(draft(), PAGES[:1], SHA)["reasons"])
        both = draft()
        both["undetermined"].append({"field": "window", "question": "是否含当日"})
        self.blocked(both, "conflict:window")
        for bad in (draft(path="/data"), draft(id="../x"), draft(hypothesis=" "), draft(claims={}),
                    draft(variables={"R": 1}), draft(code=1), claim("window", page=True),
                    claim("window", value=float("nan")), claim("window", field="formula"),
                    draft(undetermined=[{"field": "cost"}]), draft(challenges=[{"text": ""}]), None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                review(bad, PAGES, SHA)
        with self.assertRaises(ValueError):
            review(draft(), [1, 2], SHA)
