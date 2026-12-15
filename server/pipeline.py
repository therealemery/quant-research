"""Research pipeline: converse or run understand -> factor -> strategy -> backtest -> report."""
from __future__ import annotations

from datetime import datetime, timezone
import re
from threading import Thread

from .engine import run_backtest, validate_strategy
from .llm import HeuristicPlanner, LLMPlanner
from .routing import dialogue, route
from .t0_study import study

STAGE_TITLES = {
    "understand": "理解任务",
    "answer": "直接回答",
    "clarify": "请求补充",
    "factor": "因子评估",
    "t0": "合成底仓 T+0",
    "strategy": "策略设计",
    "backtest": "回测执行",
    "report": "结论报告",
}
RESEARCH_STAGES = ("factor", "strategy", "backtest", "report")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_stage(key: str) -> dict:
    return {
        "key": key,
        "title": STAGE_TITLES[key],
        "status": "pending",
        "summary": "",
        "details": None,
        "error": None,
        "started_at": None,
        "finished_at": None,
    }


def initial_stages() -> list[dict]:
    return [make_stage("understand")]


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
        history = self.store.recent_context(8)
        run = self.store.create_run(text, mode, model, initial_stages())
        self.store.update_run(run["id"], status="running")
        Thread(
            target=self._execute, args=(run["id"], text, config, history),
            daemon=True, name=f"research-{run['id']}",
        ).start()
        return self.store.get_run(run["id"])

    def _execute(self, run_id: str, prompt: str, config, history: list[dict]) -> None:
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

        def append_pending(keys) -> None:
            for key in keys:
                stages.append(make_stage(key))
            save()

        def finish_dialogue(key: str, text: str, kind: str) -> None:
            append_pending([key])
            begin(key)
            finish(key, text, {"text": text, "intent": kind})
            active["key"] = None
            self.store.update_run(
                run_id,
                status="succeeded",
                stages=stages,
                finished_at=_now(),
                error=None,
                result={"kind": kind, "answer": text},
            )

        try:
            begin("understand")
            source = self.data.overview()
            if ("catalog" in source and re.search(
                    r"数据源|行情覆盖|数据覆盖|研究范围|数据范围|数据截止|有哪些数据|多少(?:只股票|个标的|条日线|条分钟线)"
                    r"|(?:数据|日线|分钟线).{0,8}(?:哪天|哪里|时间范围|起止日期|到哪|多少条)", prompt)
                    and not re.search(r"回测|评估|运行|计算", prompt)):
                catalog = source["catalog"]
                answer = (
                    f"数据来自 quant-data/clean。股票日线覆盖 {catalog['symbols']:,} 只，"
                    f"{catalog['first_day']} 至 {catalog['last_day']}，共 {catalog['daily_bars']:,} 条。\n"
                    f"一分钟线 {catalog['minute_bars']:,} 条，{catalog['minute_first_day']} 至 "
                    f"{catalog['minute_last_day']}。\n当前研究范围为 {source['first_day']} 至 "
                    f"{source['last_day']}，{source['symbols']:,} 只、{source['days']} 个交易日。"
                    "可在设置中调整区间和股票池。"
                )
                finish("understand", "查询本地行情覆盖", {"source": source["source"]})
                finish_dialogue("answer", answer, "chat")
                return
            names = self.data.factor_names()
            previous = any(turn.get("strategy") for turn in history)
            understanding = route(prompt, names, followup=previous)
            # A model may decline execution, but may never escalate a question into a trade study.
            if understanding["intent"] == "t0":
                try:
                    replay = study(prompt)
                except ValueError as error:
                    understanding = dialogue("clarify", str(error))
                else:
                    finish("understand", "仅使用合成底仓数据", {"threshold_bps": replay["threshold_bps"]})
                    append_pending(["t0"])
                    begin("t0")
                    finish("t0", replay["answer"], replay["metrics"])
                    self.store.update_run(run_id, status="succeeded", stages=stages, finished_at=_now(),
                                          result={"kind": "t0", "answer": replay["answer"], "study": replay})
                    return
            elif config and understanding["intent"] != "factor":
                proposal = planner.understand(prompt, history, names)
                if proposal["intent"] != "research" or understanding["intent"] == "research":
                    understanding = proposal
            intent = understanding["intent"]
            if intent in {"chat", "clarify"}:
                finish(
                    "understand",
                    "识别为普通对话，未启动回测" if intent == "chat" else "识别为需要补充信息，未启动回测",
                    understanding,
                )
                finish_dialogue(
                    "answer" if intent == "chat" else "clarify",
                    understanding["reply"], intent,
                )
                return

            finish(
                "understand",
                understanding["objective"],
                {"objective": understanding["objective"], "horizon": understanding["horizon"],
                 "rationale": understanding["rationale"], "reply": understanding.get("reply", "")},
            )
            append_pending(["factor"] if intent == "factor" else RESEARCH_STAGES)

            begin("factor")
            factors = self.data.evaluate_factors(understanding["horizon"])
            if intent == "factor":
                requested = understanding["requested"]
                rows = [item for item in factors if not requested or item["name"] in requested]
                lines = [f"预测期 {understanding['horizon']} 个交易日，仅评估因子，未启动回测。"]
                if "catalog" in source:
                    lines.append(f"quant-data · {source['first_day']} 至 {source['last_day']} · {source['symbols']} 只")
                for row in rows:
                    ic = row.get("mean_ic")
                    value = "暂无有效数据" if ic is None else f"{ic:.4f}"
                    lines.append(f"{row['label']} · 平均 IC {value} · 有效天数 {row['days']}")
                answer = "\n".join(lines)
                finish("factor", answer, {"horizon": understanding["horizon"], "factors": rows})
                self.store.update_run(run_id, status="succeeded", stages=stages, finished_at=_now(),
                                      result={"kind": "factor", "answer": answer}, error=None)
                return
            usable = [item for item in factors if item.get("mean_ic") is not None]
            if not usable:
                raise ValueError("当前没有有效横截面 IC。请至少选择两只股票，并延长研究区间。")
            strongest = max(usable, key=lambda item: abs(item["mean_ic"]))
            finish(
                "factor",
                f"评估 {len(factors)} 个因子；平均 IC 绝对值最大的是「{strongest['label']}」"
                f"（{strongest['mean_ic']:.4f}）",
                {"horizon": understanding["horizon"], "factors": factors},
            )

            begin("strategy")
            chosen = planner.choose_strategy(
                prompt, history, understanding, factors, self.data.symbol_count())
            rationale = str(chosen.pop("rationale", "")).strip()
            strategy = validate_strategy(chosen, self.data.factor_names(), self.data.symbol_count())
            kind = strategy["type"]
            if kind == "factor_blend":
                labels = "、".join(c["factor"] for c in strategy["components"])
                summary = (f"{labels} 等权排名，持有前 {strategy['top_n']} 只，"
                           f"每 {strategy['rebalance_days']} 日调仓，成本 {strategy['cost_bps']:g} bp")
            elif kind == "trend_following":
                summary = (
                    f"双均线趋势 {strategy['short_window']}/{strategy['long_window']} 日，"
                    f"持有前 {strategy['top_n']} 只，每 {strategy['rebalance_days']} 个交易日调仓，"
                    f"成本 {strategy['cost_bps']:g} bp"
                )
            elif kind == "factor_threshold":
                summary = (
                    f"因子 {strategy['factor']}，{'高值优先' if strategy['direction'] == 'high' else '低值优先'}，"
                    f"持有前 {strategy['percentile']}%，每 {strategy['rebalance_days']} 个交易日调仓，"
                    f"成本 {strategy['cost_bps']:g} bp"
                )
            else:
                summary = (
                    f"因子 {strategy['factor']}，{'高值优先' if strategy['direction'] == 'high' else '低值优先'}，"
                    f"持有前 {strategy['top_n']} 只，每 {strategy['rebalance_days']} 个交易日调仓，"
                    f"成本 {strategy['cost_bps']:g} bp"
                )
            finish("strategy", summary, {"config": strategy, "rationale": rationale})

            begin("backtest")
            result = run_backtest(self.data, strategy)
            metrics = result["metrics"]
            metrics.update(source=source["source"], source_label=source["source_label"])
            if "scope" in source:
                metrics["scope"] = source["scope"]
            backtest_id = self.store.save_backtest(run_id, strategy, result)
            finish(
                "backtest",
                f"总收益 {metrics['total_return']:.2%}，最大回撤 {metrics['max_drawdown']:.2%}，"
                f"交易 {metrics['trade_count']} 笔",
                {"backtest_id": backtest_id, "metrics": metrics, "start": metrics["start"],
                 "end": metrics["end"], "trade_count": metrics["trade_count"]},
            )

            begin("report")
            try:
                answer = planner.report(prompt, understanding, factors, strategy,
                                        {k: v for k, v in metrics.items() if k != "scope"})
            except ValueError:
                # A report outage must not hide a completed backtest or require rerunning it.
                answer = "模型报告暂不可用。以下为本地汇总。\n" + HeuristicPlanner().report(
                    prompt, understanding, factors, strategy, metrics)
            finish("report", answer[:500], {"text": answer})

            active["key"] = None
            self.store.update_run(
                run_id,
                status="succeeded",
                stages=stages,
                finished_at=_now(),
                error=None,
                result={
                    "kind": "research",
                    "answer": answer,
                    "backtest_id": backtest_id,
                    "factor": strategy.get("factor"),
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
