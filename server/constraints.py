"""Preserve explicit daily study constraints across model and offline planning."""
import re

from .routing import mentioned


def parameters(prompt: str) -> dict:
    text = re.sub(r"\s+", "", prompt.lower())
    fields = {
        "top_n": r"(?:前|持有|持仓|选取|选出)(\d+)只",
        "rebalance_days": r"(\d+)(?:个交易日|交易日|天|日)调仓",
        "cost_bps": r"(?:单边|成本|手续费|费率)(?:为|按|设为|改为|改成)?(\d+(?:\.\d+)?)(?:bps?|基点)",
        "percentile": r"前(\d+)[%％]",
    }
    values = {}
    for field, pattern in fields.items():
        found = set(re.findall(pattern, text))
        if len(found) > 1:
            raise ValueError("一次只运行一组参数，请指定一个值。")
        if found:
            values[field] = (float if field == "cost_bps" else int)(found.pop())
    if "均线" in text:
        pair = re.search(r"(\d+)日?(?:和|/|、|与)(\d+)日?(?:双)?均线", text)
        if pair:
            values.update(short_window=int(pair[1]), long_window=int(pair[2]))
    return values


def constrain(prompt: str, plan: dict, history: list[dict]) -> dict:
    """Fail closed on a substituted template or missing factor. Never substitute a winner."""
    wanted = set(mentioned(prompt))
    explicit = parameters(prompt)
    trend = any(w in prompt.lower() for w in ("双均线", "均线交叉", "trend_following"))
    if not wanted and not trend and explicit:
        previous = next((turn["strategy"] for turn in reversed(history) if turn.get("strategy")), None)
        if previous:
            plan = dict(previous)
    actual = {c["factor"] for c in plan.get("components", [])}
    if plan.get("factor"):
        actual.add(plan["factor"])
    if wanted and wanted != actual:
        raise ValueError("策略中的因子与输入不一致，请保留全部指定因子。")
    if trend and plan["type"] != "trend_following":
        raise ValueError("请使用指定的双均线模板。")
    if ("percentile" in explicit or "分位" in prompt) and plan["type"] != "factor_threshold":
        raise ValueError("分位要求需要使用因子分位模板。")
    if "top_n" in explicit and plan["type"] == "factor_threshold":
        raise ValueError("请指定持仓只数或分位比例中的一种。")
    return {**plan, **explicit}
