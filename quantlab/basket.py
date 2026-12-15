"""Daily basket replay from point-in-time scores. All prices and balances in fen."""
from dataclasses import dataclass
from datetime import date
from math import isfinite


@dataclass(frozen=True)
class Bar:
    open_fen: int
    close_fen: int
    max_shares: int  # Exogenous cap available by the open, not realized full-day volume.
    no_buy: bool = False
    no_sell: bool = False


@dataclass(frozen=True)
class Score:
    reversal: float
    combined: float


@dataclass(frozen=True)
class Session:
    day: str
    bars: dict[str, Bar]
    pool: dict[str, Score] | None  # Close-time eligible scores. None skips next rebalance.


def _validate(days: list[Session]) -> None:
    if len(days) < 2:
        raise ValueError("Need at least two trading sessions")
    previous = ""
    for day in days:
        if date.fromisoformat(day.day).isoformat() != day.day or day.day <= previous:
            raise ValueError("Expected increasing ISO dates")
        previous = day.day
        for code, bar in day.bars.items():
            if (not isinstance(code, str) or not code
                    or any(type(x) is not int or x <= 0 for x in (bar.open_fen, bar.close_fen))
                    or type(bar.max_shares) is not int or bar.max_shares < 0
                    or type(bar.no_buy) is not bool or type(bar.no_sell) is not bool):
                raise ValueError("Invalid bar")
        for code, score in (day.pool or {}).items():
            if code not in day.bars or not all(
                type(v) in (int, float) and isfinite(v) for v in (score.reversal, score.combined)
            ):
                raise ValueError("Missing signal price or invalid score")


def _select(pool, method, previous, top_n, sell_rank):
    if method == "benchmark":
        return set(pool)
    rank = sorted(pool, key=lambda code: (-getattr(pool[code], method), code))
    keep = previous.intersection(rank[:sell_rank])
    adds = [c for c in rank if c not in keep][:top_n - len(keep)]
    return keep.union(adds)


def _replay(days, method, capital_fen, top_n, sell_rank, lot, fee_ppm):
    rows, shares, cash = [], {}, capital_fen
    previous = set()
    for i, day in enumerate(days):
        signal = days[i - 1] if i else None
        target = None
        orders = []
        if signal and signal.pool is not None:
            target = _select(signal.pool, method, previous, top_n, sell_rank)
            previous = target  # Buffer uses previous targets, not fills.
        if not set(shares).union(target or ()) <= day.bars.keys():
            raise ValueError(f"Missing execution price or holding mark on {day.day}")
        opening = cash + sum(q * day.bars[c].open_fen for c, q in shares.items())
        if target is not None:
            deltas = {}
            for c in set(shares).union(target):
                size = opening // len(target) // day.bars[c].open_fen // lot * lot if c in target else 0
                deltas[c] = size - shares.get(c, 0)
            # Sell first. A blocked sale never contributes to the buy budget.
            for code, delta in sorted(deltas.items(), key=lambda item: (item[1] > 0, item[0])):
                if delta == 0:
                    continue
                bar = day.bars[code]
                price = bar.open_fen
                cap = bar.max_shares // lot * lot
                qty = min(abs(delta), cap)
                reason = "capacity" if qty < abs(delta) else None
                if (delta > 0 and bar.no_buy) or (delta < 0 and bar.no_sell):
                    qty, reason = 0, "no_buy" if delta > 0 else "no_sell"
                elif delta > 0:
                    # Largest whole lot whose notional plus rounded fee fits cash.
                    affordable = (cash * 1_000_000 + 499_999) // (price * (1_000_000 + fee_ppm))
                    if qty > affordable:
                        qty, reason = affordable // lot * lot, "cash"
                fill = qty if delta > 0 else -qty
                fee = (qty * price * fee_ppm + 500_000) // 1_000_000
                cash -= fill * price + fee
                shares[code] = shares.get(code, 0) + fill
                if not shares[code]:
                    del shares[code]
                orders.append(dict(signal_day=signal.day, code=code, requested=delta, filled=fill,
                                   price_fen=price, fee_fen=fee, reason=reason))
        equity = cash + sum(q * day.bars[c].close_fen for c, q in shares.items())
        rows.append(dict(day=day.day, target=sorted(target) if target is not None else None,
                         orders=orders, shares=shares.copy(), cash_fen=cash, equity_fen=equity))
    return rows


def evaluate(days: list[Session], *, capital_fen: int, top_n: int, sell_rank: int,
             lot: int = 100, fee_ppm: int = 1650) -> dict:
    """Equal-weight execution with two controls, based on supplied consecutive sessions."""
    if (any(type(v) is not int or v <= 0 for v in (capital_fen, top_n, sell_rank, lot))
            or sell_rank < top_n or type(fee_ppm) is not int or not 0 <= fee_ppm <= 1_000_000):
        raise ValueError("Invalid account, selection or fee settings")
    _validate(days)
    curves = {key: _replay(days, key, capital_fen, top_n, sell_rank, lot, fee_ppm)
              for key in ("combined", "reversal", "benchmark")}
    excess = curves["combined"][-1]["equity_fen"] - curves["benchmark"][-1]["equity_fen"]
    return {"version": "basket-v1", **curves, "net_excess_fen": excess}


def fixture() -> list[Session]:
    return [
        Session("2020-01-02", {"A": Bar(1000, 1000, 300), "B": Bar(1000, 1000, 300)},
                {"A": Score(0, 1), "B": Score(1, 0)}),
        Session("2020-01-03", {"A": Bar(1000, 1100, 300), "B": Bar(1000, 900, 300)},
                {"B": Score(1, 1)}),
        Session("2020-01-06", {"A": Bar(1200, 1100, 300), "B": Bar(1000, 1050, 300)}, None),
        Session("2020-01-07", {"A": Bar(1100, 1100, 300), "B": Bar(1050, 1020, 300)}, None),
    ]


def demo() -> dict:
    return {"synthetic": True, **evaluate(fixture(), capital_fen=1_200_000, top_n=1, sell_rank=2)}
