"""Model settings and the LLM planner used by the research pipeline."""
from __future__ import annotations

import json
from threading import Lock

from quantlab import assistant as model_client
from .engine import validate_strategy


def extract_json(text: str) -> dict:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("模型没有返回内容")
    value = text.strip()
    if value.startswith("```"):
        value = value.split("\n", 1)[1] if "\n" in value else ""
        if value.rstrip().endswith("```"):
            value = value.rstrip()[:-3]
    start, end = value.find("{"), value.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("模型没有返回 JSON 对象")
    try:
        parsed = json.loads(value[start:end + 1])
    except ValueError as error:
        raise ValueError("模型返回的 JSON 无法解析") from error
    if not isinstance(parsed, dict):
        raise ValueError("模型返回值必须是 JSON 对象")
    return parsed


class ModelSettings:
    """In-memory model configuration; secrets never reach SQLite or responses."""

    def __init__(self):
        self._lock = Lock()
        self._config = None

    def view(self) -> dict:
        with self._lock:
            config = self._config
        return {
            "configured": bool(config),
            "base": config.base if config else "https://api.openai.com/v1",
            "model": config.model if config else "",
            "revision": config.revision if config else "",
        }

    def configure(self, base: str, model: str, key: str) -> dict:
        with self._lock:
            current = self._config
        if not key and current is not None and base.rstrip("/") == current.base.rstrip("/"):
            key = current.key
        config = model_client.configure(base, model, key)
        with self._lock:
            self._config = config
        return self.view()

    def clear(self) -> dict:
        with self._lock:
            self._config = None
        return self.view()

    def config(self):
        with self._lock:
            return self._config

    def test(self) -> dict:
        config = self.config()
        if config is None:
            raise ValueError("请先配置模型接口")
        model_client.chat(config, [{"role": "user", "content": "Reply OK"}])
        return {"ok": True}


class LLMPlanner:
    """Structured stages over a Chat Completions compatible endpoint."""

    name = "llm"

    def __init__(self, config):
        self.config = config

    def _json(self, system: str, user: str, validate, attempts: int = 2) -> dict:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last = None
        for _ in range(attempts):
            raw = model_client.chat(self.config, messages)
            try:
                return validate(extract_json(raw))
            except ValueError as error:
                last = error
                messages.append({"role": "assistant", "content": raw})
                messages.append({
                    "role": "user",
                    "content": f"上一次输出不符合要求：{error}。请只返回符合约定的 JSON 对象，不要解释。",
                })
        raise ValueError(f"模型输出不符合约定：{last}")

    def understand(self, prompt: str) -> dict:
        system = (
            "你是量化研究流水线的任务理解阶段。用户会用自然语言描述想研究的 A 股因子或策略回测。"
            "只返回 JSON 对象，字段：objective（一句话中文研究目标）、horizon（1 至 20 的整数交易日，"
            "表示因子预测或持有期）、rationale（为什么这样设定）。"
            "不要编造实时行情、历史收益或收益承诺；只在合成/开发数据上工作。"
        )

        def validate(value: dict) -> dict:
            objective = value.get("objective")
            horizon = value.get("horizon")
            rationale = value.get("rationale")
            if not isinstance(objective, str) or not objective.strip() or len(objective) > 500:
                raise ValueError("objective 必须是不超过 500 字的非空字符串")
            if type(horizon) is not int or not 1 <= horizon <= 20:
                raise ValueError("horizon 必须是 1 至 20 的整数")
            if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 500:
                raise ValueError("rationale 必须是不超过 500 字的非空字符串")
            return {"objective": objective.strip(), "horizon": horizon, "rationale": rationale.strip()}

        return self._json(system, prompt, validate)

    def choose_strategy(self, prompt: str, understanding: dict, factors: list[dict],
                        symbol_count: int) -> dict:
        system = (
            "你是量化研究流水线的策略设计阶段。根据用户目标和因子评估结果，从可用因子中选择一个因子，"
            "使用固定的多因子排序组合模板：调仓日按因子值排序，做多 top_n 只标的，等权持有，"
            "rebalance_days 个交易日后在下一交易日开盘调仓。"
            "只返回 JSON 对象，字段：factor（必须是评估列表中的因子名）、"
            "direction（high 表示因子值高的优先做多，low 表示因子值低的优先做多）、"
            "top_n（1 至标的数量的整数）、rebalance_days（1 至 60 的整数）、"
            "cost_bps（0 至 200 的数值，单边成本基点）、initial_cash（可选，默认 1000000）、"
            "rationale（中文说明选择理由和主要风险）。"
            "不要生成或执行代码，不要修改数据，不要保证收益。"
        )
        available = [item["name"] for item in factors]
        payload = {
            "user_prompt": prompt,
            "understanding": understanding,
            "factor_evaluations": [
                {key: item.get(key) for key in
                 ("name", "label", "category", "description", "horizon", "mean_ic", "icir",
                  "positive_ratio", "days", "observations")}
                for item in factors
            ],
            "symbol_count": symbol_count,
        }

        def validate(value: dict) -> dict:
            rationale = value.get("rationale")
            if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 1000:
                raise ValueError("rationale 必须是不超过 1000 字的非空字符串")
            candidate = {key: value[key] for key in
                         ("factor", "direction", "top_n", "rebalance_days", "cost_bps", "initial_cash")
                         if key in value}
            normalized = validate_strategy(candidate, available, symbol_count)
            normalized["rationale"] = rationale.strip()
            return normalized

        return self._json(system, json.dumps(payload, ensure_ascii=False), validate)

    def report(self, prompt: str, understanding: dict, factors: list[dict], strategy: dict,
               metrics: dict) -> str:
        system = (
            "你是量化研究流水线的报告阶段。根据因子评估与回测结果，用 2 至 4 句中文客观总结："
            "所选因子、策略规则、回测表现（收益、最大回撤、夏普）、主要数据限制与风险。"
            "只返回纯文本，不要返回 JSON，不要承诺收益，不要建议实盘下单。"
        )
        payload = {
            "user_prompt": prompt,
            "understanding": understanding,
            "factor_evaluations": factors,
            "strategy": strategy,
            "metrics": metrics,
        }
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        text = model_client.chat(self.config, messages).strip()
        if not text:
            raise ValueError("模型没有返回结论")
        return text[:4000]


class HeuristicPlanner:
    """Offline fallback so the panel stays usable without a model configuration."""

    name = "heuristic"

    def understand(self, prompt: str) -> dict:
        return {
            "objective": prompt.strip()[:500],
            "horizon": 5,
            "rationale": "未配置模型，使用内置默认预测期 5 个交易日。",
        }

    def choose_strategy(self, prompt: str, understanding: dict, factors: list[dict],
                        symbol_count: int) -> dict:
        usable = [item for item in factors if item.get("mean_ic") is not None and item.get("days", 0) > 0]
        if not usable:
            raise ValueError("当前没有可用于回测的因子评估结果")
        picked = max(usable, key=lambda item: abs(item["mean_ic"]))
        direction = "high" if picked["mean_ic"] >= 0 else "low"
        rationale = (
            f"未配置模型，使用内置规则：选择平均 IC 绝对值为 {abs(picked['mean_ic']):.4f} 的"
            f"「{picked['label']}」，按因子值{'高' if direction == 'high' else '低'}者优先做多。"
            f"该结果来自开发期历史样本，存在过拟合和单纯依赖历史排序的风险。"
        )
        return {
            "factor": picked["name"],
            "direction": direction,
            "top_n": max(1, min(3, symbol_count)),
            "rebalance_days": 5,
            "cost_bps": 10.0,
            "initial_cash": 1_000_000.0,
            "rationale": rationale,
        }

    def report(self, prompt: str, understanding: dict, factors: list[dict], strategy: dict,
               metrics: dict) -> str:
        factor = next((item for item in factors if item["name"] == strategy["factor"]), None)
        label = factor["label"] if factor else strategy["factor"]
        ic = factor.get("mean_ic") if factor else None
        direction = "高值优先" if strategy["direction"] == "high" else "低值优先"
        return (
            f"本次流水线选择「{label}」因子（平均 IC {ic:.4f}，开发期 {factor.get('days', 0)} 个有效交易日），"
            f"按{direction}等权持有前 {strategy['top_n']} 只标的，每 {strategy['rebalance_days']} 个交易日调仓，"
            f"单边成本 {strategy['cost_bps']:g} 基点。"
            f"回测区间 {metrics['start']} 至 {metrics['end']}，总收益 {metrics['total_return']:.2%}，"
            f"基准收益 {metrics['benchmark_return']:.2%}，最大回撤 {metrics['max_drawdown']:.2%}，"
            f"夏普 {metrics['sharpe'] if metrics['sharpe'] is None else round(metrics['sharpe'], 3)}。"
            "结果只来自当前本地数据与简化模板，未考虑涨跌停、停牌、流动性和样本外衰减，不构成实盘建议。"
        )
