"""One fixed, synthetic base-position replay. No quote store or model access."""
import re
import unicodedata

from quantlab import t0_rule
from quantlab.account import Account
from quantlab.snapshots import canonical, digest
from quantlab.t0 import replay


_EXAMPLE = "例如「回测合成底仓 T+0，阈值 100 bp」。"
_RULE = re.compile(r"t\+?0|做t")
_THRESHOLD = re.compile(r"(?<![0-9.])([0-9]{1,4})(?:bps?|个?基点)")
# Consume the entire request so a second rule or security cannot silently disappear.
_WORD = re.compile(
    r"请|帮我|给我|我想|我要|用|使用|按|以|开始|运行|执行|测试|回测|研究|跑一下|跑一遍|跑个|"
    r"内置|模拟|合成数据|合成|样例|示例|底仓|日内|早盘|偏离|回归|阈值|设为|设置为|为|"
    r"策略|规则|实验|演练|的|[,。.、:;!=]"
)


def _threshold(prompt: str) -> int:
    if not isinstance(prompt, str) or not 1 <= len(prompt) <= 2000:
        raise ValueError("请提供底仓 T+0 合成实验指令。" + _EXAMPLE)
    normalized = unicodedata.normalize("NFKC", prompt).lower()
    marked = re.sub(r"t\s*\+?\s*0", "T", normalized)
    if re.search(r"[0-9]\s+[0-9]", marked):
        raise ValueError("请提供一个整数基点阈值。" + _EXAMPLE)
    text = re.sub(r"\s+", "", normalized)
    text, count = _RULE.subn("", text)
    matches = list(_THRESHOLD.finditer(text))
    if not count or len(matches) != 1:
        raise ValueError("本实验只支持合成底仓 T+0，请指定一个偏离阈值。" + _EXAMPLE)
    match = matches[0]
    value = int(match[1])
    if not 1 <= value <= 2000:
        raise ValueError("阈值必须是 1 至 2000 之间的整数基点。" + _EXAMPLE)
    for part in (text[:match.start()], text[match.end():]):
        if _WORD.sub("", part):
            raise ValueError("仅支持合成早盘偏离回归，无法指定真实标的、行情或其他规则。" + _EXAMPLE)
    return value


def study(prompt: str) -> dict:
    """Replay the same 60 synthetic sessions as the development desk, in fen."""
    threshold = _threshold(prompt)
    rows = t0_rule.development()
    days, _ = t0_rule.sessions(rows, threshold)
    start = Account.open(days[0].day, t0_rule.SHARES, t0_rule.SHARES, t0_rule.CASH)
    report = replay(start, days)
    t0_rule.reconcile(start, report, days[-1].close)
    result = t0_rule.evaluate(rows, threshold_bps=threshold, min_periods=40, min_t=2.0,
                              lags=1, hypotheses=1, min_dsr=0.95)
    # Interactive repetitions are not a preregistered trial family. Do not report a verdict.
    metrics = {k: result[k] for k in ("days", "fills", "net_fen", "stressed_net_fen",
                                      "sides", "restoration_rate", "overnight_days", "drawdown_fen")}
    answer = (
        f"底仓 T+0 合成演练（非真实行情、非实盘）。共 {len(days)} 个模拟交易日。\n"
        f"10:00 相对前收盘偏离达到 {threshold} bp 时，跌则先买、涨则先卖，尾盘尝试还原。\n"
        f"成交 {metrics['fills']} 笔，隔夜未还原 {metrics['overnight_days']} 天。"
        f"相对持有底仓的净增量 {metrics['net_fen'] / 100:,.2f} 元，"
        f"双倍成本下为 {metrics['stressed_net_fen'] / 100:,.2f} 元。\n"
        "合成样本预设了回归特征，仅用于验证流程，不能证明策略有效。"
    )
    return dict(answer=answer, threshold_bps=threshold, synthetic=True,
                dataset="synthetic-t0-sessions-v1", schema=result["schema"], money_unit="分",
                opening=dict(cash=start.cash, shares=start.shares), metrics=metrics,
                curve=report["days"], fills=report["fills"], audit=result["audit"],
                data_sha256=digest(canonical(rows)), evaluator_sha256=t0_rule.evaluator_digest())
