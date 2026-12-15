"""Development screening. Only the separate final review may promote a candidate."""
from collections.abc import Sequence
from math import isfinite
from statistics import mean

from .validation import _numbers, audit_causality, deflated_sharpe, expanding_splits, newey_west


def evaluate(
    net_returns: Sequence[float],
    *,
    stressed_returns: Sequence[float],
    causal: bool,
    min_periods: int,
    min_t: float,
    lags: int,
    hypotheses: int = 1,
    min_dsr: float | None = None,
) -> dict:
    """Evaluate aligned per-period excess returns from development validation windows."""
    if type(causal) is not bool:
        raise ValueError("Expected a boolean causality result from the audit")
    if type(min_periods) is not int or min_periods < 2:
        raise ValueError("At least two periods required")
    if type(lags) is not int or not 0 <= lags < min_periods:
        raise ValueError("Expected 0 <= lags < min_periods")
    if type(min_t) not in (int, float) or not isfinite(min_t) or min_t <= 0:
        raise ValueError("Expected a finite, positive t threshold")
    if type(hypotheses) is not int or hypotheses < 1:
        raise ValueError("Expected a positive count of independent hypotheses")
    if min_dsr is not None and (type(min_dsr) is not float or not 0 < min_dsr < 1):
        raise ValueError("Expected a deflated Sharpe threshold inside (0, 1)")
    net, stressed = _numbers(net_returns), _numbers(stressed_returns)
    if not net or len(net) != len(stressed):
        raise ValueError("Expected matching nonempty net and stress series")

    if len(net) >= max(2, lags + 1):
        stats = newey_west(net, lags=lags)
    else:
        # Never shorten a frozen bandwidth to fit an incomplete experiment.
        stats = dict(n=len(net), lags=lags, mean=mean(net), standard_error=None, t_stat=None)
    stats["stress_mean"] = mean(stressed)
    # Retries of one spec are not new hypotheses. Count distinct frozen variants only.
    deflated = deflated_sharpe(net, hypotheses=hypotheses) if len(net) >= 2 else {}
    stats |= {k: deflated.get(k) for k in ("sharpe", "expected_max_sharpe", "dsr")}

    reject, demote = [], []
    if not causal:
        reject.append("causality_failed")
    if stats["mean"] <= 0:
        reject.append("net_nonpositive")
    if stats["stress_mean"] <= 0:
        reject.append("stress_nonpositive")
    if len(net) < min_periods:
        demote.append("insufficient_periods")
    if stats["t_stat"] is None or stats["t_stat"] < min_t:
        demote.append("weak_evidence")
    if min_dsr is not None and (stats["dsr"] is None or stats["dsr"] < min_dsr):
        demote.append("deflated_sharpe_low")
    return {
        "schema": "development-decision-v1",
        "decision": "REJECT" if reject else "DEMOTE" if demote else "CANDIDATE",
        "reasons": reject + demote,
        "causal": causal,
        "criteria": {"min_periods": min_periods, "min_t": min_t, "lags": lags,
                     "hypotheses": hypotheses, "min_dsr": min_dsr},
        "statistics": stats,
    }


def demo() -> dict:
    """Fixed signal on synthetic prices. Buy at t+1, sell at t+2, compare with cash."""
    prices = (100, 102, 104, 103, 105, 106, 104, 103, 105, 106, 104, 106, 109, 108, 110, 111)

    def signal(x: tuple[float, ...]) -> list[int]:
        return [0] + [int(b > a) for a, b in zip(x, x[1:])]

    audit = audit_causality(signal, prices)
    folds = expanding_splits(len(prices) - 2, train_size=4, test_size=3, label_horizon=2)
    positions = signal(prices)
    net, stressed = [], []
    for fold in folds:
        for i in range(*fold["test"]):
            gross = prices[i + 2] / prices[i + 1] - 1
            net.append(positions[i] * (gross - 0.001))
            stressed.append(positions[i] * (gross - 0.002))
    result = evaluate(net, stressed_returns=stressed, causal=audit["causal"],
                      min_periods=8, min_t=2.0, lags=1)
    return {"synthetic": True, "folds": folds, "audit": audit, **result}
