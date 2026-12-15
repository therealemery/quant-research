"""Bound what a single message may execute, independently of model output."""
import re

ALIASES = {
    "momentum_10": ("动量", "momentum"),
    "reversal_5": ("反转", "reversal"),
    "volatility_10": ("波动率", "volatility"),
    "smart_money_q": ("聪明钱", "smart_money"),
}


def mentioned(text: str) -> list[str]:
    return [name for name, words in ALIASES.items() if any(word in text.lower() for word in words)]


def dialogue(intent: str, reply: str) -> dict:
    return dict(intent=intent, reply=reply, objective="", rationale="", horizon=5)


def route(prompt: str, names: list[str], *, followup=False) -> dict:
    """Offline response or the maximum action allowed for this turn."""
    text = re.sub(r"\s+", "", prompt.lower())
    factors = mentioned(text)
    howto = ("可以先问概念，也可以发送「只评估 10 日动量的 IC」查看因子，"
             "或「回测 5 日反转策略」查看净值和成交。")
    clarify = "想测试哪种策略？可以指定因子排序、分位阈值或双均线，例如「回测 5 日反转因子，持有前 3 只」。"
    if re.search(r"如何开始|怎么开始|怎么用|如何使用|你能做什么|使用帮助|^你好[！!。？?]*$", text):
        return dialogue("chat", howto)
    if re.search(r"其他的?策略|别的策略|换个策略|其他的?因子", text) and not factors:
        return dialogue("clarify", clarify)
    question = re.search(
        r"[？?]|[吗呢][。！!]*$|什么|怎么|怎样|如何|为什么|能否|是否|能不能|可不可以|"
        r"教我|含义|定义|方法|有何|请问|哪些|建议|推荐|上次的|上次回测|刚才的|刚才回测|"
        r"说说|解释|介绍|讲讲|区别|原理|教程|举例|说明一下|what|howto|explain", text)
    stop = re.search(r"不要|不用|别跑|不做|不跑|不执行|不回测|无需|暂不|只问|只聊|只讨论|"
                     r"先不|别回测|不需要|禁止|暂缓|还不|不想|不打算", text)
    if question or stop:
        if "动量" in text:
            return dialogue("chat", "动量衡量过去一段时间的涨跌幅。工作台的 10 日动量按过去 10 个交易日的表现排序。")
        if "ic" in text:
            return dialogue("chat", "IC 衡量因子值与未来收益的相关性。正值表示因子值较高的标的往往有较高的后续收益。")
        return dialogue("chat", howto)
    factor_request = (re.search(r"评估|计算|查看|查一下|看一下|只看|分析|比较|对比|测一下", text)
                      and re.search(r"因子|ic|预测能力|相关性|动量|反转|波动率|聪明钱", text)
                      and not re.search(r"回测|调仓|持有|策略|组合|选股", text))
    # Require an action, not just a topic such as “我在读动量研究”.
    action = re.search(
        r"^(?:请|帮我|请帮我|给我|我想|我要|麻烦|现在|再|直接|开始|执行|尝试)*"
        r"(?:回测|测试|研究|运行|跑一下|跑一遍|跑个|换成|改成|改为|调成|backtest)|"
        r"(?:用|按|对|把|将|基于|帮我|请).*(?:回测|调仓|做多|改成|改为)|"
        r"(?:策略|因子|动量|反转|双均线)回测[。！!]*$", text)
    if factor_request or action:
        if re.search(r"t[+＋]?0|做t", text):
            if "合成" in text:
                return {"intent": "t0"}
            return dialogue("clarify", "当前底仓 T+0 仅支持合成演练。可以发送「运行合成底仓 T+0，阈值 100 bp」。")
        if re.search(r"日内|分钟", text):
            return dialogue("clarify", "日线工作台不支持分钟策略。是否需要了解合成底仓 T+0 演练？")
        if re.search(r"macd|rsi|网格|期货|配对交易|实时行情|布林带", text):
            return dialogue("clarify", "当前不支持该策略或数据。" + clarify)
        if any(name not in names for name in factors):
            return dialogue("clarify", "当前数据缺少指定因子，请在因子库选择可用因子。")
        if factor_request:
            if not factors and not re.search(r"全部|所有|各个|各因子", text):
                return dialogue("clarify", "想评估哪个因子？可指定 10 日动量、5 日反转或全部因子。")
            match = re.search(r"(?:未来|预测期|预测窗口)(?:为)?(\d+)日", text)
            horizon = int(match[1]) if match else 5
            if not 1 <= horizon <= 20:
                return dialogue("clarify", "预测期支持 1 至 20 日，请指定范围内的预测期。")
            return dict(intent="factor", objective=prompt[:500], horizon=horizon,
                        rationale="仅评估因子", reply="", requested=factors)
        adjustment = followup and re.search(r"改成|改为|调成|上次|上一轮", text) and re.search(
            r"调仓|持有|成本|窗口|前\d+只", text)
        if not (factors or re.search(r"双均线|均线交叉|trend_following", text) or adjustment):
            return dialogue("clarify", clarify)
        if len(factors) > 1 and ("等权" not in text or re.search(r"加权|比较|对比|分别|分位|均线", text)):
            return dialogue("clarify", "可用等权排名组合回测多个因子，或单独比较 IC。请明确选择一种。")
        if factors and re.search(r"双均线|均线交叉", text):
            return dialogue("clarify", "暂不支持均线与因子联合筛选，请选择一种模板。")
        return dict(intent="research", reply="", objective=prompt[:500], horizon=5,
                    rationale="按明确的研究指令执行，默认预测期为 5 个交易日。")
    if re.search(r"策略|因子|帮我测|换一个", text):
        return dialogue("clarify", clarify)
    return dialogue("chat", "未识别到需要执行的操作。" + howto)
