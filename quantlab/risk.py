"""Two-session risk overlay. Labels are fractions booked on the decision date."""
from collections.abc import Callable, Sequence
from datetime import datetime
from math import isfinite
from statistics import fmean
from typing import NamedTuple


class Pick(NamedTuple):
    ts_code: str
    name: str


class Today(NamedTuple):
    trade_date: str
    picks: tuple[Pick, ...]


class Day(NamedTuple):
    trade_date: str
    picks: tuple[Pick, ...]
    returns: tuple[float, ...]  # T open to T+1 close, in the order of picks


Policy = Callable[[tuple[Day, ...], Today], float]


def _validate(day: Day, previous: str) -> None:
    if type(day) is not Day or type(day.trade_date) is not str or len(day.trade_date) != 8:
        raise ValueError("Expected a Day with a YYYYMMDD trading date")
    datetime.strptime(day.trade_date, "%Y%m%d")
    if day.trade_date <= previous:
        raise ValueError("Sessions must be unique and strictly increasing")
    if type(day.picks) is not tuple or type(day.returns) is not tuple or not day.picks:
        raise ValueError("Expected immutable, nonempty picks and labels")
    for pick in day.picks:
        if type(pick) is not Pick or any(type(x) is not str or not x.strip() for x in pick):
            raise ValueError("Expected a premarket code and name")
    if len(set(p.ts_code for p in day.picks)) != len(day.picks):
        raise ValueError("Duplicate security in basket")
    if len(day.returns) != len(day.picks) or any(
        type(r) not in (float, int) or not isfinite(r) or r < -1 for r in day.returns
    ):
        raise ValueError("Expected one valid fractional return per security")


class _Tranches:
    def __init__(self):
        self.capital = [0.5, 0.5]
        self.peak = 1.0
        self.drawdown = 0.0

    def book(self, index: int, net: float) -> tuple[float, float]:
        before = sum(self.capital)
        self.capital[index % 2] *= 1 + net
        nav = sum(self.capital)
        if before <= 0 or net < -1 or not isfinite(nav):
            raise ValueError("Invalid tranche equity")
        self.peak = max(self.peak, nav)
        self.drawdown = max(self.drawdown, 1 - nav / self.peak)
        return nav, nav / before - 1


def evaluate(days: Sequence[Day], policy: Policy, *, round_trip_bps: int = 0) -> dict:
    """Pass only T−2 history and today's premarket selections to a trusted policy."""
    if type(round_trip_bps) is not int or not 0 <= round_trip_bps <= 10_000:
        raise ValueError("Expected integer round-trip basis points in [0, 10000]")
    sessions = tuple(days)
    if not sessions:
        raise ValueError("At least one basket is required")
    strategy, benchmark = _Tranches(), _Tranches()
    daily = []
    for i, day in enumerate(sessions):
        _validate(day, sessions[i - 1].trade_date if i else "")
        history = sessions[:max(0, i - 1)]
        p = policy(history, Today(day.trade_date, day.picks))
        if type(p) not in (float, int) or not isfinite(p):
            raise ValueError("Expected a finite position")
        p = min(1.0, max(0.0, p))
        net = fmean(day.returns) - round_trip_bps / 10_000
        nav, ret = strategy.book(i, p * net)
        base_nav, base_ret = benchmark.book(i, net)
        daily.append({
            "trade_date": day.trade_date, "position": p,
            "strategy_nav": nav, "strategy_return": ret,
            "benchmark_nav": base_nav, "benchmark_return": base_ret,
        })
    return {
        "schema": "risk-v1", "booking": "decision_date",
        "round_trip_bps": round_trip_bps, "daily": daily,
        "strategy_max_drawdown": strategy.drawdown,
        "benchmark_max_drawdown": benchmark.drawdown,
    }


def demo() -> dict:
    """Synthetic premarket overlay for wiring and audit checks only."""
    picks = (Pick("A", "甲"), Pick("B", "乙"))
    days = (
        Day("20200102", picks, (0.12, 0.10)),
        Day("20200103", picks, (-0.19, -0.19)),
        Day("20200106", picks, (0.06, 0.16)),
        Day("20200107", picks, (-0.08, -0.10)),
    )

    def policy(history: tuple[Day, ...], today: Today) -> float:
        return 0.5 if history and fmean(history[-1].returns) < 0 else 1.0

    return {"synthetic": True, **evaluate(days, policy, round_trip_bps=100)}
