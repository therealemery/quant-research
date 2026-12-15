import json
import re
import tempfile
import time
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from quantlab import assistant
from server.llm import HeuristicPlanner, LLMPlanner, ModelSettings
from server.main import create_app


class ApiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = create_app(self.root, "synthetic")
        self.client = TestClient(self.app)

    def wait_run(self, run_id: str, timeout: float = 10.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            response = self.client.get(f"/api/runs/{run_id}")
            self.assertEqual(response.status_code, 200)
            run = response.json()["run"]
            if run["status"] in ("succeeded", "failed"):
                return run
            time.sleep(0.05)
        self.fail("pipeline did not finish in time")

    def start_prompt(self, prompt: str = "研究动量因子，每 5 个交易日调仓") -> dict:
        response = self.client.post("/api/runs", json={"prompt": prompt})
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["run"]

    def test_health_overview_static_and_spa(self):
        self.assertEqual(self.client.get("/api/health").json(), {"status": "ok", "version": "1.2.0"})
        overview = self.client.get("/api/overview").json()
        self.assertEqual(overview["data"]["source"], "synthetic")
        self.assertEqual(overview["data"]["symbols"], 6)
        self.assertIn("momentum_10", overview["data"]["factor_names"])
        self.assertEqual(len(overview["data"]["codes"]), 6)
        self.assertFalse(overview["model"]["configured"])

        index = self.client.get("/")
        self.assertEqual(index.status_code, 200)
        self.assertIn("text/html", index.headers["content-type"])
        self.assertIn("connect-src 'self'", index.headers["content-security-policy"])
        self.assertEqual(self.client.get("/backtests/some-id").status_code, 200)
        self.assertEqual(self.client.get("/api/not-a-route").status_code, 404)

        assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', index.text)
        self.assertTrue(assets, "built frontend must reference assets")
        for asset in assets:
            response = self.client.get(asset)
            self.assertEqual(response.status_code, 200, asset)

    def test_heuristic_pipeline_persists_run_and_backtest(self):
        started = self.start_prompt()
        self.assertTrue(started["id"].startswith("run-"))
        run = self.wait_run(started["id"])
        self.assertEqual(run["status"], "succeeded", run["error"])
        self.assertEqual(run["mode"], "heuristic")
        self.assertEqual([stage["key"] for stage in run["stages"]],
                         ["understand", "factor", "strategy", "backtest", "report"])
        self.assertTrue(all(stage["status"] == "succeeded" for stage in run["stages"]))
        result = run["result"]
        self.assertTrue(result["answer"])
        self.assertIn(result["strategy"]["factor"], run["stages"][2]["details"]["config"].values())
        self.assertGreater(result["metrics"]["days"], 0)

        backtest_id = result["backtest_id"]
        listed = self.client.get("/api/backtests").json()["backtests"]
        self.assertEqual([item["id"] for item in listed], [backtest_id])
        detail = self.client.get(f"/api/backtests/{backtest_id}").json()["backtest"]
        self.assertEqual(detail["metrics"], result["metrics"])
        self.assertEqual(len(detail["equity"]), result["metrics"]["days"])
        self.assertEqual(len(detail["trades"]), result["metrics"]["trade_count"])
        self.assertGreater(len(detail["trades"]), 0)

        code = detail["trades"][0]["code"]
        review = self.client.get(f"/api/backtests/{backtest_id}/review", params={"code": code})
        self.assertEqual(review.status_code, 200)
        payload = review.json()
        self.assertEqual(payload["code"], code)
        self.assertGreater(len(payload["bars"]), 0)
        self.assertTrue(payload["trades"])
        self.assertEqual(payload["trades"][0]["code"], code)
        self.assertEqual(self.client.get(
            f"/api/backtests/{backtest_id}/review", params={"code": "nope"}).status_code, 400)
        self.assertEqual(self.client.get("/api/backtests/missing").status_code, 404)
        self.assertEqual(self.client.get("/api/runs/missing").status_code, 404)
        self.assertEqual(self.client.post("/api/runs", json={"prompt": "   "}).status_code, 400)
        self.assertEqual(self.client.post("/api/runs", json={"prompt": ""}).status_code, 422)

    def test_factor_evaluation_endpoint(self):
        response = self.client.get("/api/factors", params={"horizon": 5})
        self.assertEqual(response.status_code, 200)
        factors = response.json()["factors"]
        self.assertEqual({item["name"] for item in factors},
                         {"momentum_10", "reversal_5", "volatility_10"})
        strongest = factors[0]
        self.assertIsNotNone(strongest["mean_ic"])
        self.assertGreater(strongest["days"], 0)
        self.assertGreater(strongest["observations"], 0)
        self.assertEqual(strongest["horizon"], 5)
        self.assertEqual(self.client.get("/api/factors", params={"horizon": 0}).status_code, 422)
        self.assertEqual(self.client.get("/api/factors", params={"horizon": 21}).status_code, 422)

    def test_model_configuration_keeps_key_in_memory_only(self):
        payload = {"base": "https://example.org/v1", "model": "first", "key": "private-key"}
        configured = self.client.post("/api/model", json=payload)
        self.assertEqual(configured.status_code, 200)
        self.assertEqual(configured.json()["model"]["model"], "first")
        self.assertNotIn("private-key", configured.text)
        self.assertNotIn("private-key", self.client.get("/api/model").text)
        self.assertTrue(configured.json()["model"]["revision"])

        same_base = self.client.post("/api/model", json={
            "base": "https://example.org/v1", "model": "second", "key": "",
        })
        self.assertEqual(same_base.status_code, 200)
        self.assertEqual(same_base.json()["model"]["model"], "second")
        self.assertEqual(self.app.state.model_settings.config().key, "private-key")

        with patch("quantlab.assistant.chat", return_value="OK"):
            tested = self.client.post("/api/model/test")
        self.assertEqual(tested.status_code, 200)
        self.assertEqual(tested.json(), {"ok": True})

        cleared = self.client.delete("/api/model")
        self.assertFalse(cleared.json()["model"]["configured"])
        self.assertEqual(self.client.post("/api/model/test").status_code, 400)
        local = self.client.post("/api/model", json={
            "base": "http://127.0.0.1:9/v1", "model": "local", "key": "",
        })
        self.assertEqual(local.status_code, 200)
        self.assertTrue(local.json()["model"]["configured"])
        invalid = self.client.post("/api/model", json={
            "base": "http://example.org/v1", "model": "x", "key": "",
        })
        self.assertEqual(invalid.status_code, 400)

    def test_llm_pipeline_uses_three_structured_calls(self):
        response = self.client.post("/api/model", json={
            "base": "http://127.0.0.1:9/v1", "model": "fake-model", "key": "",
        })
        self.assertEqual(response.status_code, 200)
        understand = json.dumps({
            "objective": "研究动量因子", "horizon": 5, "rationale": "与调仓周期一致",
        }, ensure_ascii=False)
        strategy = json.dumps({
            "factor": "momentum_10", "direction": "high", "top_n": 2,
            "rebalance_days": 5, "cost_bps": 10, "initial_cash": 1000000,
            "rationale": "使用评估中表现较好的动量因子。",
        }, ensure_ascii=False)
        report = "测试结论：只基于本地合成数据。"
        with patch("server.llm.model_client.chat", side_effect=[understand, strategy, report]) as chat:
            started = self.start_prompt()
            run = self.wait_run(started["id"])
        self.assertEqual(run["status"], "succeeded", run["error"])
        self.assertEqual(run["mode"], "llm")
        self.assertEqual(run["model"], "fake-model")
        self.assertEqual(run["result"]["answer"], report)
        self.assertEqual(run["result"]["strategy"]["factor"], "momentum_10")
        self.assertEqual(run["result"]["strategy"]["top_n"], 2)
        self.assertEqual(chat.call_count, 3)
        self.assertNotIn("private", json.dumps(run, ensure_ascii=False))

    def test_llm_planner_retries_invalid_json(self):
        config = assistant.configure("http://127.0.0.1:9/v1", "fake", "")
        planner = LLMPlanner(config)
        valid = json.dumps({"objective": "目标", "horizon": 3, "rationale": "理由"}, ensure_ascii=False)
        with patch("server.llm.model_client.chat", side_effect=["不是 JSON", valid]) as chat:
            result = planner.understand("研究反转因子")
        self.assertEqual(result, {"objective": "目标", "horizon": 3, "rationale": "理由"})
        self.assertEqual(chat.call_count, 2)

    def test_heuristic_planner_is_offline_and_deterministic(self):
        data = self.app.state.data
        factors = data.evaluate_factors(5)
        planner = HeuristicPlanner()
        understanding = planner.understand("研究动量")
        self.assertEqual(understanding["horizon"], 5)
        strategy = planner.choose_strategy("研究动量", understanding, factors, data.symbol_count())
        self.assertIn(strategy["factor"], data.factor_names())
        self.assertIn(strategy["direction"], ("high", "low"))
        self.assertGreaterEqual(strategy["top_n"], 1)
        report = planner.report("研究动量", understanding, factors, strategy, {
            "start": "2024-01-02", "end": "2024-06-17", "total_return": 0.0,
            "benchmark_return": 0.0, "max_drawdown": 0.0, "sharpe": None,
        })
        self.assertIn("不构成实盘建议", report)

    def test_seed_is_reused_and_stored_in_parquet_and_duckdb(self):
        manifest_path = self.root / "manifest.json"
        before = manifest_path.read_text(encoding="utf-8")
        self.assertTrue((self.root / "quant.duckdb").is_file())
        self.assertTrue((self.root / "backtests.sqlite3").is_file())
        for name in ("minute_bars.parquet", "daily_bars.parquet", "factors.parquet"):
            self.assertGreater((self.root / "parquet" / name).stat().st_size, 0)
        self.app.state.data.ensure_seeded("synthetic")
        self.assertEqual(manifest_path.read_text(encoding="utf-8"), before)

    def test_model_settings_view_never_contains_key(self):
        settings = ModelSettings()
        view = settings.configure("https://example.org/v1", "m", "secret")
        self.assertNotIn("secret", json.dumps(view))
        self.assertNotIn("secret", json.dumps(settings.view()))
        self.assertEqual(settings.config().key, "secret")


if __name__ == "__main__":
    unittest.main()
