"""Long-only equal-weight factor ranking backtest over daily bars."""
from __future__ import annotations

import math
import statistics
from bisect import bisect_left, bisect_right


STRATEGY_TYPES = ("factor_rank", "factor_threshold", "trend_following", "factor_blend")


def _component(item: dict, available: list[str]) -> dict:
    factor = item.get("factor")
    if not isinstance(factor, str) or factor not in available:
        raise ValueError("策略选择的因子不在当前可用因子中")
    direction = item.get("direction")
    if direction not in ("high", "low"):
        raise ValueError("策略方向必须为 high 或 low")
    return {"factor": factor, "direction": direction}


def validate_strategy(config: dict, available_factors: list[str], symbol_count: int) -> dict:
    if not isinstance(config, dict):
        raise ValueError("策略配置必须是一个 JSON 对象")
    kind = config.get("type", "factor_rank")
    if kind not in STRATEGY_TYPES:
        raise ValueError("不支持的策略模板")
    rebalance = config.get("rebalance_days", 5)
    if type(rebalance) is not int or not 1 <= rebalance <= 60:
        raise ValueError("调仓周期需为 1 至 60 的整数")
    cost = config.get("cost_bps", 10)
    if isinstance(cost, bool) or not isinstance(cost, (int, float)) or not math.isfinite(cost) \
            or not 0 <= cost <= 200:
        raise ValueError("单边交易成本需为 0 至 200 基点")
    initial_cash = config.get("initial_cash", 1_000_000)
    if isinstance(initial_cash, bool) or not isinstance(initial_cash, (int, float)) \
            or not math.isfinite(initial_cash) or not 100_000 <= initial_cash <= 1_000_000_000:
        raise ValueError("初始资金需在 100000 至 1000000000 之间")
    common = {
        "type": kind,
        "rebalance_days": rebalance,
        "cost_bps": float(cost),
        "initial_cash": float(initial_cash),
    }
    if kind == "factor_threshold":
        percentile = config.get("percentile", 20)
        if type(percentile) is not int or not 1 <= percentile <= 100:
            raise ValueError("因子分位数阈值 percentile 需为 1 至 100 的整数")
        return {**common, **_component(config, available_factors), "percentile": percentile}
    top_n = config.get("top_n", 3)
    if type(top_n) is not int or not 1 <= top_n <= max(1, symbol_count):
        raise ValueError(f"持仓数量 top_n 需为 1 至 {max(1, symbol_count)} 的整数")
    common["top_n"] = top_n
    if kind == "factor_rank":
        return {**common, **_component(config, available_factors)}
    if kind == "factor_blend":
        components = config.get("components")
        if not isinstance(components, list) or not 2 <= len(components) <= 4:
            raise ValueError("多因子等权组合需要 2 至 4 个因子")
        if any(not isinstance(c, dict) or set(c) != {"factor", "direction"} for c in components):
            raise ValueError("每个等权组合成分只能指定 factor 和 direction")
        normalized = [_component(c, available_factors) for c in components]
        if len({c["factor"] for c in normalized}) != len(normalized):
            raise ValueError("多因子组合不能重复使用同一个因子")
        return {**common, "components": normalized}
    short_window = config.get("short_window", 5)
    long_window = config.get("long_window", 20)
    if type(short_window) is not int or not 2 <= short_window <= 60:
        raise ValueError("短期均线窗口 short_window 需为 2 至 60 的整数")
    if type(long_window) is not int or not 3 <= long_window <= 120 or long_window <= short_window:
        raise ValueError("长期均线窗口 long_window 需为 3 至 120 且大于 short_window")
    return {**common, "short_window": short_window, "long_window": long_window}


def _blend_scores(day, codes, sources) -> list[tuple[float, str]]:
    """Mean percentile on the common signal-day universe. Ties receive midranks."""
    scores = {code: 0 for code in codes
              if all((v := values.get((day, code))) is not None and math.isfinite(v)
                     for values, _ in sources)}
    if not scores:
        return []
    for values, sign in sources:
        column = {code: sign * values[day, code] for code in scores}
        ordered = sorted(column.values())
        for code, value in column.items():
            # Twice the one-based midrank, so ties survive summation exactly.
            scores[code] += bisect_left(ordered, value) + bisect_right(ordered, value) + 1
    scale = 2 * len(scores) * len(sources)
    return [(score / scale, code) for code, score in scores.items()]


def _round(value, digits: int = 6):
    return None if value is None else round(float(value), digits)


def run_backtest(data, strategy: dict) -> dict:
    """Execute factor ranking at close t and rebalance at open t+1."""
    available = data.factor_names()
    config = validate_strategy(strategy, available, data.symbol_count())
    strategy_type = config["type"]
    factor = data.factor_values(config["factor"]) if strategy_type in {"factor_rank", "factor_threshold"} else {}
    sources = [(data.factor_values(c["factor"]), 1 if c["direction"] == "high" else -1)
               for c in config.get("components", [])]
    blend_has_signal = False
    rows = data.daily_rows()
    if not rows:
        raise ValueError("当前没有可用日线数据")
    dates = sorted({row["day"] for row in rows})
    codes = sorted({row["code"] for row in rows})
    bars = {(row["day"], row["code"]): row for row in rows}
    cost_bps = config["cost_bps"]
    initial_cash = config["initial_cash"]
    cash = initial_cash
    positions: dict[str, int] = {}
    trades: list[dict] = []
    equity: list[dict] = []
    close_history: dict[str, list[float]] = {code: [] for code in codes}
    first_close: dict[str, float] = {}
    for code in codes:
        for day in dates:
            bar = bars.get((day, code))
            if bar and bar["close"] > 0:
                first_close[code] = bar["close"]
                break

    def last_close(code: str, index: int) -> float | None:
        for cursor in range(index, -1, -1):
            bar = bars.get((dates[cursor], code))
            if bar and bar["close"] > 0:
                return bar["close"]
        return None

    def charge(notional: float) -> float:
        return notional * cost_bps / 10_000.0

    for index, day in enumerate(dates):
        if index > 0 and (index - 1) % config["rebalance_days"] == 0:
            signal_day = dates[index - 1]
            open_prices: dict[str, float] = {}
            candidates: list[tuple[float, str]] = []
            if strategy_type == "factor_blend":
                # Fix the target at the signal close. Missing next opens cannot promote
                # lower-ranked symbols. The execution loop skips unavailable targets.
                candidates = _blend_scores(signal_day, (c for c in codes if (signal_day, c) in bars), sources)
                blend_has_signal |= bool(candidates)
                open_prices = {code: bars[day, code]["open"] for _, code in candidates
                               if (day, code) in bars and bars[day, code]["open"] > 0}
            elif strategy_type == "trend_following":
                for code in codes:
                    bar = bars.get((day, code))
                    if not bar or bar["open"] <= 0:
                        continue
                    history = close_history[code]
                    if len(history) < config["long_window"]:
                        continue
                    short_ma = statistics.fmean(history[-config["short_window"]:])
                    long_ma = statistics.fmean(history[-config["long_window"]:])
                    if long_ma > 0 and short_ma > long_ma:
                        open_prices[code] = bar["open"]
                        candidates.append((short_ma / long_ma - 1, code))
            else:
                for code in codes:
                    bar = bars.get((day, code))
                    if not bar or bar["open"] <= 0:
                        continue
                    value = factor.get((signal_day, code))
                    if value is None:
                        continue
                    open_prices[code] = bar["open"]
                    candidates.append((value, code))
            if candidates:
                reverse = config.get("direction", "high") == "high"
                candidates.sort(key=lambda item: (item[0], item[1]),
                                reverse=reverse)
                if strategy_type == "factor_threshold":
                    count = max(1, math.ceil(len(candidates) * config["percentile"] / 100))
                    target = [code for _, code in candidates[:count]]
                else:
                    target = [code for _, code in candidates[:config["top_n"]]]
                # Close positions that are no longer selected.
                for code in list(positions):
                    if code in target:
                        continue
                    bar = bars.get((day, code))
                    if not bar or bar["open"] <= 0:
                        continue
                    quantity = positions.pop(code)
                    price = bar["open"]
                    notional = quantity * price
                    fee = charge(notional)
                    cash += notional - fee
                    trades.append({
                        "date": day, "code": code, "side": "sell", "price": round(price, 4),
                        "quantity": quantity, "value": round(notional, 2), "fee": round(fee, 2),
                    })
                if target:
                    total = cash
                    for code, quantity in positions.items():
                        price = open_prices.get(code) or last_close(code, index - 1)
                        if price:
                            total += quantity * price
                    target_value = total / len(target)
                    for code in target:
                        bar = bars.get((day, code))
                        if not bar or bar["open"] <= 0:
                            continue
                        price = bar["open"]
                        desired = int(math.floor(target_value / price / 100.0)) * 100
                        current = positions.get(code, 0)
                        delta = desired - current
                        if delta > 0:
                            while delta > 0 and delta * price + charge(delta * price) > cash + 1e-9:
                                delta -= 100
                            if delta <= 0:
                                continue
                            notional = delta * price
                            fee = charge(notional)
                            cash -= notional + fee
                            positions[code] = current + delta
                            trades.append({
                                "date": day, "code": code, "side": "buy", "price": round(price, 4),
                                "quantity": delta, "value": round(notional, 2), "fee": round(fee, 2),
                            })
                        elif delta < 0:
                            quantity = -delta
                            price = bar["open"]
                            notional = quantity * price
                            fee = charge(notional)
                            cash += notional - fee
                            remaining = current - quantity
                            if remaining > 0:
                                positions[code] = remaining
                            else:
                                positions.pop(code, None)
                            trades.append({
                                "date": day, "code": code, "side": "sell", "price": round(price, 4),
                                "quantity": quantity, "value": round(notional, 2), "fee": round(fee, 2),
                            })
        equity_value = cash
        for code, quantity in positions.items():
            price = bars.get((day, code), {}).get("close") or last_close(code, index) or 0.0
            equity_value += quantity * price
        ratios = []
        for code in codes:
            base = first_close.get(code)
            bar = bars.get((day, code))
            if base and bar and bar["close"] > 0:
                ratios.append(bar["close"] / base)
        benchmark = statistics.fmean(ratios) if ratios else 1.0
        equity.append({
            "date": day,
            "equity": round(equity_value, 2),
            "benchmark": round(benchmark, 4),
        })
        for code in codes:
            bar = bars.get((day, code))
            if bar and bar["close"] > 0:
                close_history[code].append(bar["close"])

    if sources and not blend_has_signal:
        raise ValueError("调仓信号日没有同时具备所有指定因子值的标的")
    values = [row["equity"] for row in equity]
    returns = [values[i] / values[i - 1] - 1 for i in range(1, len(values)) if values[i - 1] > 0]
    total_return = values[-1] / initial_cash - 1
    annualized = None
    if values[-1] > 0 and len(dates) > 0:
        annualized = (values[-1] / initial_cash) ** (252.0 / len(dates)) - 1
    volatility = statistics.stdev(returns) * math.sqrt(252) if len(returns) > 1 else 0.0
    sharpe = None
    if len(returns) > 1:
        std = statistics.stdev(returns)
        if std > 0:
            sharpe = statistics.fmean(returns) / std * math.sqrt(252)
    peak = 0.0
    max_drawdown = 0.0
    for value in values:
        peak = max(peak, value)
        if peak > 0:
            max_drawdown = min(max_drawdown, value / peak - 1)
    benchmark_return = equity[-1]["benchmark"] - 1 if equity else 0.0
    metrics = {
        "total_return": _round(total_return),
        "annualized_return": _round(annualized),
        "volatility": _round(volatility),
        "sharpe": _round(sharpe),
        "max_drawdown": _round(max_drawdown),
        "trade_count": len(trades),
        "buy_count": sum(trade["side"] == "buy" for trade in trades),
        "sell_count": sum(trade["side"] == "sell" for trade in trades),
        "benchmark_return": _round(benchmark_return),
        "excess_return": _round(total_return - benchmark_return),
        "initial_cash": initial_cash,
        "final_equity": round(values[-1], 2),
        "start": dates[0],
        "end": dates[-1],
        "days": len(dates),
    }
    return {"strategy": config, "metrics": metrics, "equity": equity, "trades": trades}
