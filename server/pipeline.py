"""Research pipeline: understand -> evaluate factors -> design strategy -> backtest -> report."""
from __future__ import annotations

from datetime import datetime, timezone
from threading import Thread

from .engine import run_backtest, validate_strategy
from .llm import HeuristicPlanner, LLMPlanner

STAGES = [
    ("understand", "理解任务"),
    ("factor", "因子评估"),
    ("strategy", "策略设计"),
    ("backtest", "回测执行"),
    ("report", "结论报告"),
]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def initial_stages() -> list[dict]:
    return [
        {
            "key": key,
            "title": title,
            "status": "pending",
            "summary": "",
            "details": None,
            "error": None,
            "started_at": None,
            "finished_at": None,
        }
        for key, title in STAGES
    ]


class Pipeline:
    def __init__(self, data, store, model_settings):
        self.data = data
        self.store = store
        self.model_settings = model_settings

    def start(self, prompt: str) -> dict:
        text = prompt.strip()
        if not text or len(text) > 2000:
            raise ValueError("请输入 1 至 2000 字的研究需求")
        config = self.model_settings.config()
        mode = "llm" if config else "heuristic"
        model = config.model if config else ""
        run = self.store.create_run(text, mode, model, initial_stages())
        self.store.update_run(run["id"], status="running")
        Thread(
            target=self._execute, args=(run["id"], text, config),
            daemon=True, name=f"research-{run['id']}",
        ).start()
        return self.store.get_run(run["id"])

    def _execute(self, run_id: str, prompt: str, config) -> None:
        stages = initial_stages()
        active = {"key": None}
        planner = LLMPlanner(config) if config else HeuristicPlanner()

        def save() -> None:
            self.store.update_run(run_id, stages=stages)

        def begin(key: str) -> None:
            active["key"] = key
            for stage in stages:
                if stage["key"] == key:
                    stage.update(status="running", started_at=_now())
                    break
            save()

        def finish(key: str, summary: str, details) -> None:
            for stage in stages:
                if stage["key"] == key:
                    stage.update(status="succeeded", summary=summary[:500], details=details,
                                 finished_at=_now())
                    break
            save()

        try:
            begin("understand")
            understanding = planner.understand(prompt)
            finish(
                "understand",
                understanding["objective"],
                {"objective": understanding["objective"], "horizon": understanding["horizon"],
                 "rationale": understanding["rationale"]},
            )

            begin("factor")
            factors = self.data.evaluate_factors(understanding["horizon"])
            usable = [item for item in factors if item.get("mean_ic") is not None]
            if not usable:
                raise ValueError("当前数据没有可用于评估的因子")
            strongest = max(usable, key=lambda item: abs(item["mean_ic"]))
            finish(
                "factor",
                f"评估 {len(factors)} 个因子；平均 IC 绝对值最大的是「{strongest['label']}」"
                f"（{strongest['mean_ic']:.4f}）",
                {"horizon": understanding["horizon"], "factors": factors},
            )

            begin("strategy")
            chosen = planner.choose_strategy(prompt, understanding, factors, self.data.symbol_count())
            rationale = str(chosen.pop("rationale", "")).strip()
            strategy = validate_strategy(chosen, self.data.factor_names(), self.data.symbol_count())
            finish(
                "strategy",
                f"因子 {strategy['factor']}，{'高值优先' if strategy['direction'] == 'high' else '低值优先'}，"
                f"持有前 {strategy['top_n']} 只，每 {strategy['rebalance_days']} 个交易日调仓，"
                f"成本 {strategy['cost_bps']:g} bp",
                {"config": strategy, "rationale": rationale},
            )

            begin("backtest")
            result = run_backtest(self.data, strategy)
            metrics = result["metrics"]
            backtest_id = self.store.save_backtest(run_id, strategy, result)
            finish(
                "backtest",
                f"总收益 {metrics['total_return']:.2%}，最大回撤 {metrics['max_drawdown']:.2%}，"
                f"交易 {metrics['trade_count']} 笔",
                {"backtest_id": backtest_id, "metrics": metrics, "start": metrics["start"],
                 "end": metrics["end"], "trade_count": metrics["trade_count"]},
            )

            begin("report")
            answer = planner.report(prompt, understanding, factors, strategy, metrics)
            finish("report", answer[:500], {"text": answer})

            self.store.update_run(
                run_id,
                status="succeeded",
                stages=stages,
                finished_at=_now(),
                error=None,
                result={
                    "answer": answer,
                    "backtest_id": backtest_id,
                    "factor": strategy["factor"],
                    "strategy": strategy,
                    "metrics": metrics,
                    "understanding": understanding,
                    "rationale": rationale,
                },
            )
        except Exception as error:  # noqa: BLE001 - errors are persisted for the panel
            message = str(error) or "流水线执行失败"
            if active["key"]:
                for stage in stages:
                    if stage["key"] == active["key"] and stage["status"] == "running":
                        stage.update(status="failed", error=message[:1000], finished_at=_now())
                        break
            self.store.update_run(
                run_id,
                status="failed",
                stages=stages,
                error=message[:2000],
                finished_at=_now(),
            )
