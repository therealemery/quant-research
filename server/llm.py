"""Model settings and the conversational planner used by the research pipeline."""
from __future__ import annotations

import json
from threading import Lock

from quantlab import assistant as model_client
from .engine import validate_strategy
from .constraints import constrain, parameters
from .routing import mentioned, route

STRATEGY_HELP = (
    "可用策略模板（JSON 的 type 字段）：\n"
    "1. factor_rank：因子排序组合。调仓日按因子值排序，做多前 top_n 只并等权持有到下次调仓。"
    "必需：type=\"factor_rank\"、factor、direction（high 或 low）、top_n；"
    "可选 rebalance_days、cost_bps、initial_cash。\n"
    "2. factor_threshold：因子分位阈值组合。调仓日做多因子排名前 percentile% 的标的并等权持有。"
    "必需：type=\"factor_threshold\"、factor、direction、percentile（1 至 100 的整数）；"
    "可选 rebalance_days、cost_bps、initial_cash。\n"
    "3. trend_following：双均线趋势组合。仅持有短期均线高于长期均线的标的，"
    "并按短/长均线比值排序取前 top_n。"
    "必需：type=\"trend_following\"、short_window（2 至 60）、long_window（3 至 120 且大于 short_window）、top_n；"
    "可选 rebalance_days、cost_bps、initial_cash。\n"
    "4. factor_blend：2 至 4 个因子的等权排名组合，components 是包含 factor 和 direction 的对象数组，"
    "每个指定因子一次，另需 top_n。反转值已取负，默认动量和反转 high，波动率 low。"
    "合成底仓 T+0 由本地独立处理，示例「运行合成底仓 T+0，阈值 100 bp」。"
    "所有模板默认 rebalance_days=5、cost_bps=10、initial_cash=1000000；"
    "共同约束：rebalance_days 1 至 60，cost_bps 0 至 200，initial_cash 100000 至 1000000000；"
    "factor 必须是当前可用因子名。"
)

CAPABILITIES = (
    "工作台在本地日线数据上计算因子并用固定模板回测，不能联网、不能自动执行任意代码、不能连接券商。"
    "只有后端真正运行回测后才会产生结果；你不能编造已经回测或收益。"
)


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
        self._verified = False

    def view(self) -> dict:
        with self._lock:
            config = self._config
            verified = self._verified
        return {
            "configured": bool(config),
            "verified": verified,
            "base": config.base if config else "https://api.openai.com/v1",
            "model": config.model if config else "",
            "revision": config.revision if config else "",
        }

    def configure(self, base: str, model: str, key: str, *, verify: bool = False) -> dict:
        with self._lock:
            current = self._config
        if not key and current is not None and base.rstrip("/") == current.base.rstrip("/"):
            key = current.key
        config = model_client.configure(base, model, key)
        if verify:
            # Exercise the same structured response as a real turn, without sending history or data.
            probe = LLMPlanner(config).understand("如何开始？请简短回答。", [], ["momentum_10"])
            if probe["intent"] != "chat":
                raise ValueError("模型未正确识别普通问答，请更换模型后重试。")
        with self._lock:
            if self._config is not current:
                raise ValueError("配置在验证期间已变化，请刷新后再试。")
            self._verified = verify
            self._config = config
        return self.view()

    def clear(self) -> dict:
        with self._lock:
            self._config = None
            self._verified = False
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
    """Structured dialogue + strategy planner over a Chat Completions endpoint."""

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

    def understand(self, prompt: str, history: list[dict], factor_names: list[str]) -> dict:
        system = (
            "你是量化研究工作台的对话与任务理解阶段。你可以回答使用问题、在信息不足时追问，"
            "或者把足够明确的研究需求交给后端回测流水线。\n"
            f"{CAPABILITIES}\n"
            f"当前可用因子：{', '.join(factor_names)}。\n"
            f"{STRATEGY_HELP}\n"
            "意图判断规则：\n"
            "- chat：用户在问候、问如何使用、问某个概念或结果的含义、或闲聊。直接回答，不启动回测。\n"
            "- clarify：用户表达了研究意愿，但缺少必要信息，例如只说“测试其他策略/换个策略/帮我研究一下”，"
            "没有说明策略模板、因子或参数，且无法从历史上下文确定。此时礼貌追问并给出可选项，"
            "不要擅自假设策略并执行回测。\n"
            "- research：用户给出了足够具体的研究需求，或能从历史上下文明确理解为对上一次回测的修改"
            "（例如“把调仓周期改成 10 天”“换成双均线策略”）。\n"
            "如果用户要求的策略、因子、数据或操作不在上述可用策略模板、可用因子和本地日线范围内"
            "（例如 MACD、RSI、网格、配对交易、期货、分钟级或实时行情、任意代码策略），"
            "或者关键参数和上下文不足以确定唯一方案，intent 必须是 clarify："
            "说明当前限制并询问用户是否接受某个可用替代方案；不要擅自套用某个模板并启动回测。\n"
            "对 research：objective 用一句话写清研究目标；horizon 是 1 至 20 的整数预测期；"
            "rationale 说明理解依据。对 chat/clarify：objective、rationale 可留空，horizon 填 5，reply 必须给出完整中文回答或追问。\n"
            "只返回 JSON 对象，字段：intent（chat/clarify/research）、reply（字符串，research 时可为空）、"
            "objective（字符串）、horizon（整数）、rationale（字符串）。不要输出其他字段或解释。"
        )
        payload = {
            "user_message": prompt,
            "history": history,
            "available_factors": factor_names,
            "available_strategy_templates": ["factor_rank", "factor_threshold", "trend_following", "factor_blend"],
        }

        def validate(value: dict) -> dict:
            intent = value.get("intent")
            if intent not in {"chat", "clarify", "research"}:
                raise ValueError("intent 必须是 chat、clarify 或 research")
            reply = value.get("reply", "")
            if not isinstance(reply, str) or len(reply) > 2000:
                raise ValueError("reply 必须是不超过 2000 字的字符串")
            if intent in {"chat", "clarify"}:
                if not reply.strip():
                    raise ValueError("chat/clarify 必须给出 reply")
                return {
                    "intent": intent, "reply": reply.strip(), "objective": "",
                    "horizon": 5, "rationale": "",
                }
            objective = value.get("objective")
            horizon = value.get("horizon")
            rationale = value.get("rationale")
            if not isinstance(objective, str) or not objective.strip() or len(objective) > 500:
                raise ValueError("research 的 objective 必须是不超过 500 字的非空字符串")
            if type(horizon) is not int or not 1 <= horizon <= 20:
                raise ValueError("research 的 horizon 必须是 1 至 20 的整数")
            if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 500:
                raise ValueError("research 的 rationale 必须是不超过 500 字的非空字符串")
            return {
                "intent": "research", "reply": reply.strip(),
                "objective": objective.strip(), "horizon": horizon, "rationale": rationale.strip(),
            }

        return self._json(system, json.dumps(payload, ensure_ascii=False), validate)

    def choose_strategy(self, prompt: str, history: list[dict], understanding: dict,
                        factors: list[dict], symbol_count: int) -> dict:
        system = (
            "你是量化研究工作台的策略设计阶段。根据用户需求、对话历史、任务理解和因子评估结果，"
            "选择最符合用户要求的一个策略模板并给出参数。不要固定使用同一种模板；"
            "用户明确提到的策略类型必须优先；如果历史上下文中有上一轮回测，用户说“换成/改成”时基于该上下文修改。\n"
            f"{CAPABILITIES}\n"
            f"{STRATEGY_HELP}\n"
            "只返回 JSON 对象：包含所选模板的必需字段（type、factor/direction 或窗口等）、可选的 "
            "rebalance_days/cost_bps/initial_cash，以及 rationale（不超过 1000 字，说明选择理由和主要风险）。"
            "不要生成或执行代码，不要修改数据，不要保证收益。"
        )
        available = [item["name"] for item in factors]
        payload = {
            "user_prompt": prompt,
            "prior_strategies": [turn["strategy"] for turn in history if turn.get("strategy")],
            "understanding": understanding,
            "factor_evaluations": [
                {key: item.get(key) for key in
                 ("name", "label", "category", "description")}
                for item in factors
            ],
            "symbol_count": symbol_count,
        }

        def validate(value: dict) -> dict:
            rationale = value.get("rationale")
            if not isinstance(rationale, str) or not rationale.strip() or len(rationale) > 1000:
                raise ValueError("rationale 必须是不超过 1000 字的非空字符串")
            candidate = {key: value[key] for key in
                         ("type", "factor", "direction", "top_n", "rebalance_days", "cost_bps",
                          "initial_cash", "percentile", "short_window", "long_window", "components")
                         if key in value}
            normalized = validate_strategy(candidate, available, symbol_count)
            normalized = validate_strategy(constrain(prompt, normalized, history), available, symbol_count)
            normalized["rationale"] = rationale.strip()
            return normalized

        return self._json(system, json.dumps(payload, ensure_ascii=False), validate)

    def report(self, prompt: str, understanding: dict, factors: list[dict], strategy: dict,
               metrics: dict) -> str:
        system = (
            "你是量化研究工作台的报告阶段。根据因子评估与回测结果，用 2 至 4 句中文客观总结："
            "所用策略模板与规则、回测表现（收益、最大回撤、夏普）、主要数据限制与风险。"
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

    def understand(self, prompt: str, history: list[dict], factor_names: list[str]) -> dict:
        return route(prompt, factor_names)

    def choose_strategy(self, prompt: str, history: list[dict], understanding: dict,
                        factors: list[dict], symbol_count: int) -> dict:
        text = prompt.lower()
        usable = [item for item in factors if item.get("mean_ic") is not None and item.get("days", 0) > 0]
        if not usable:
            raise ValueError("当前没有可用于回测的因子评估结果")
        by_name = {item["name"]: item for item in usable}
        requested = mentioned(text)
        if any(name not in by_name for name in requested):
            raise ValueError("指定因子没有有效数据，未改用其他因子")
        # Fix directions independently of full-sample IC, including in offline mode.
        parts = [dict(factor=name, direction="low" if name == "volatility_10" else "high")
                 for name in requested]
        plan = dict(top_n=min(3, symbol_count), rebalance_days=5, cost_bps=10.0,
                    initial_cash=1_000_000.0)
        if any(word in text for word in ("双均线", "均线交叉", "trend_following")):
            plan.update(type="trend_following", short_window=5, long_window=20)
        elif len(parts) > 1:
            plan.update(type="factor_blend", components=parts)
        elif not parts:
            plan = dict(next(turn["strategy"] for turn in reversed(history) if turn.get("strategy")))
        elif "分位" in text or "阈值" in text or "percentile" in parameters(text):
            plan.pop("top_n")
            plan.update(type="factor_threshold", percentile=20, **parts[0])
        else:
            plan.update(type="factor_rank", **parts[0])
        plan = constrain(prompt, plan, history)
        plan["rationale"] = "采用内置模板和指定参数，方向不依据本期 IC 选择。"
        return plan

    def report(self, prompt: str, understanding: dict, factors: list[dict], strategy: dict,
               metrics: dict) -> str:
        kind = strategy.get("type", "factor_rank")
        if kind in {"factor_rank", "factor_threshold"}:
            factor = next((item for item in factors if item["name"] == strategy.get("factor")), None)
            label = factor["label"] if factor else strategy.get("factor")
            ic = factor.get("mean_ic") if factor else None
            direction = "高值优先" if strategy.get("direction") == "high" else "低值优先"
            if kind == "factor_rank":
                rule = (f"按「{label}」因子（平均 IC {ic:.4f}）的{direction}排序，"
                        f"等权持有前 {strategy['top_n']} 只标的，每 {strategy['rebalance_days']} 个交易日调仓")
            else:
                rule = (f"按「{label}」因子（平均 IC {ic:.4f}）的{direction}排序，"
                        f"等权持有前 {strategy.get('percentile')}% 的标的，每 {strategy['rebalance_days']} 个交易日调仓")
        elif kind == "factor_blend":
            names = "、".join(c["factor"] for c in strategy["components"])
            rule = (f"使用 {names} 等权排名，持有前 {strategy['top_n']} 只标的，"
                    f"每 {strategy['rebalance_days']} 个交易日调仓")
        else:
            rule = (f"采用 {strategy.get('short_window')}/{strategy.get('long_window')} 日双均线趋势模板，"
                    f"仅持有短期均线高于长期均线的标的，按均线比值取前 {strategy.get('top_n')} 只，"
                    f"每 {strategy['rebalance_days']} 个交易日调仓")
        return (
            f"本次流水线{rule}，单边成本 {strategy['cost_bps']:g} 基点。"
            f"回测区间 {metrics['start']} 至 {metrics['end']}，总收益 {metrics['total_return']:.2%}，"
            f"基准收益 {metrics['benchmark_return']:.2%}，最大回撤 {metrics['max_drawdown']:.2%}，"
            f"夏普 {metrics['sharpe'] if metrics['sharpe'] is None else round(metrics['sharpe'], 3)}。"
            "结果只来自当前本地数据与简化模板，未考虑涨跌停、停牌、流动性和样本外衰减，不构成实盘建议。"
        )
