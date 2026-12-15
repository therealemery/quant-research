"""Morning gap rule for base-position T+0, judged against holding the same account."""
from datetime import date, timedelta
import hashlib
from pathlib import Path
import random

from .account import Account, Costs
from .decision import evaluate as decide
from .snapshots import digest
from .t0 import Bar, Session, replay
from .validation import audit_causality

ROW = {"day", "prev_close", "lower", "upper", "morning", "close", "entry", "exits"}
SHARES, CASH = 10_000, 3_000_000  # Base position, and 30000 yuan of separate cash in fen.
# Scoring and audit modules a registered experiment, its final review and its paper book share.
EVALUATOR = ("account", "t0", "validation", "decision", "t0_rule")
# Frozen spec fields the evaluation takes. Development and final review pass the same ones.
CRITERIA = ("threshold_bps", "min_periods", "min_t", "lags", "hypotheses", "min_dsr")


def evaluator_digest(root: Path = Path(__file__).resolve().parent) -> str:
    return digest(b"".join(hashlib.sha256((root / f"{name}.py").read_bytes()).digest()
                           for name in EVALUATOR))


def side(gap_bps: float, threshold_bps: int) -> int:
    """Known at 10:00. Buy first below the previous close, sell first above it."""
    return (gap_bps <= -threshold_bps) - (gap_bps >= threshold_bps)


def sessions(rows: list[dict], threshold_bps: int) -> tuple[list[Session], list[float]]:
    if type(threshold_bps) is not int or not 1 <= threshold_bps <= 2000:
        raise ValueError("Expected a threshold of 1 to 2000 basis points")
    days, gaps = [], []
    for row in rows:
        bars = [] if not isinstance(row, dict) or set(row) != ROW else [row["entry"], *row["exits"]]
        if (not bars or not isinstance(row["day"], str)
                or any(type(row[k]) is not int or row[k] <= 0 for k in ("prev_close", "morning"))
                or any(b is not None and (type(b) is not list or len(b) != 3) for b in bars)
                or any(b is None for b in bars[1:])):
            raise ValueError("Invalid session row")
        gap = (row["morning"] / row["prev_close"] - 1) * 10_000
        entry, *exits = (b and Bar(*b) for b in bars)
        days.append(Session(date.fromisoformat(row["day"]), row["lower"], row["upper"], row["close"],
                            side(gap, threshold_bps), entry, tuple(exits)))
        gaps.append(gap)
    return days, gaps


def reconcile(start: Account, out: dict, close: int) -> None:
    """Final cash, shares and equity must follow from the opening account and the fills."""
    cash = start.cash - sum(f["quantity"] * f["price"] + f["fee"] for f in out["fills"])
    shares = start.shares + sum(f["quantity"] for f in out["fills"])
    last = out["days"][-1]
    if (cash, shares, cash + shares * close) != (last["cash"], last["shares"], last["equity"]):
        raise ValueError("Replay does not reconcile with its fills")


def evaluate(rows: list[dict], *, threshold_bps: int, min_periods: int, min_t: float, lags: int,
             hypotheses: int, min_dsr: float, shares: int = SHARES, cash: int = CASH) -> dict:
    """Development screening. Costs are replayed once as registered and once doubled."""
    days, gaps = sessions(rows, threshold_bps)
    if not days:
        raise ValueError("No sessions")
    audit = audit_causality(lambda seen: [side(g, threshold_bps) for g in seen], gaps) if len(gaps) > 1 \
        else {"causal": True, "reason": None, "cuts_checked": 0}
    start = Account.open(days[0].day, shares, shares, cash)
    runs, excess = {}, {}
    for name, multiplier in (("net", 1), ("stressed", 2)):
        out = replay(start, days, costs=Costs(multiplier=multiplier))
        reconcile(start, out, days[-1].close)
        gains = [d["increment"] for d in out["days"]]
        # Daily gain over holding, relative to that day's untouched account.
        excess[name] = [(now - before) / d["hold"] for now, before, d in zip(gains, [0] + gains, out["days"])]
        runs[name] = out
    net = runs["net"]
    return {"schema": "t0-rule-v1", "threshold_bps": threshold_bps, "days": len(days), "fills": len(net["fills"]),
            "net_fen": net["net_fen"], "stressed_net_fen": runs["stressed"]["net_fen"],
            "sides": net["sides"], "restoration_rate": net["restoration_rate"],
            "overnight_days": net["overnight_days"], "drawdown_fen": net["drawdown_fen"], "audit": audit,
            "decision": decide(excess["net"], stressed_returns=excess["stressed"], causal=audit["causal"],
                               min_periods=min_periods, min_t=min_t, lags=lags,
                               hypotheses=hypotheses, min_dsr=min_dsr)}


def synthetic(seed: int, start: date, days: int) -> list[dict]:
    """Seeded sessions whose 10:00 gap mostly reverts by the afternoon. Not market data."""
    rng = random.Random(seed)
    rows, close, day = [], 1000, start
    while len(rows) < days:
        if day.weekday() < 5:
            lower, upper = close * 9 // 10, close * 11 // 10

            def price(value: float) -> int:
                return min(upper - 1, max(lower + 1, round(value)))

            gap = rng.gauss(0, 0.012)
            morning = price(close * (1 + gap))
            late = price(close * (1 + 0.3 * gap + rng.gauss(0, 0.003)))
            volume = 6000 if rng.random() < 0.1 else 60000  # A thin afternoon cannot restore in full.
            rows.append(dict(day=day.isoformat(), prev_close=close, lower=lower, upper=upper, morning=morning,
                             close=late, entry=[1002, morning, 200000],
                             exits=[[1441 + i, price(late + rng.choice((-1, 0, 1))), volume] for i in range(3)]))
            close = late
        day += timedelta(1)
    return rows


def development() -> list[dict]:
    return synthetic(20191231, date(2020, 1, 2), 60)
