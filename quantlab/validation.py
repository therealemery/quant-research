"""Development-only checks on realized labels, single-column signals and excess returns."""
from collections.abc import Callable, Sequence
from math import e, fsum, isfinite, sqrt
from statistics import NormalDist, mean

Signal = Callable[[tuple[float, ...]], Sequence[float]]


def expanding_splits(n: int, *, train_size: int, test_size: int, label_horizon: int) -> list[dict]:
    """Half-open folds on n fully labelled rows. A label at i ends at i + horizon."""
    if any(type(v) is not int for v in (n, train_size, test_size, label_horizon)):
        raise ValueError("Split sizes must be integers")
    first = train_size + label_horizon
    if min(train_size, test_size) < 1 or label_horizon < 0 or first >= n:
        raise ValueError("Need positive windows, nonnegative horizon and a test observation")
    return [
        {"train": [0, start - label_horizon], "test": [start, min(start + test_size, n)]}
        for start in range(first, n, test_size)
    ]


def _numbers(values: Sequence[float]) -> tuple[float, ...]:
    result = tuple(values)
    if any(type(v) not in (int, float) or not isfinite(v) for v in result):
        raise ValueError("Expected a finite numeric sequence")
    return tuple(map(float, result))


def audit_causality(signal: Signal, observations: Sequence[float]) -> dict:
    """Replay every prefix and shock both the next point and the full future suffix."""
    data = _numbers(observations)
    if len(data) < 2:
        raise ValueError("At least two observations required for replay")

    def replay(x: tuple[float, ...]) -> tuple[float, ...]:
        positions = _numbers(signal(x))
        if len(positions) != len(x):
            raise ValueError("Signal must return one finite position per observation")
        return positions

    original = replay(data)
    if replay(data) != original:
        return {"causal": False, "reason": "non_deterministic", "cuts_checked": 0}
    for cut in range(1, len(data)):
        past = original[:cut]
        if replay(data[:cut]) != past:
            return {"causal": False, "reason": "prefix_change", "cuts_checked": cut}
        # Even if a future-dependent condition was always false, force a rise and a fall.
        pivot = data[cut - 1]
        shock = abs(pivot) / 2 or 1.0
        for changed in (pivot + shock, pivot - shock):
            if not isfinite(changed):
                raise ValueError("Non-finite counterfactual input")
            future = ((changed,) + data[cut + 1:], (changed,) * (len(data) - cut))
            for suffix in future:
                if replay(data[:cut] + suffix)[:cut] != past:
                    return {"causal": False, "reason": "future_change", "cuts_checked": cut}
    return {"causal": True, "reason": None, "cuts_checked": len(data) - 1}


def newey_west(returns: Sequence[float], *, lags: int) -> dict:
    """HAC standard error of the arithmetic mean, Bartlett weights, no df correction."""
    values = _numbers(returns)
    n = len(values)
    if n < 2 or type(lags) is not int or not 0 <= lags < n:
        raise ValueError("Require n >= 2 and 0 <= lags < n")
    avg = mean(values)
    residuals = [x - avg for x in values]

    def gamma(k: int) -> float:
        return fsum(residuals[i] * residuals[i-k] for i in range(k, n)) / n

    variance = gamma(0) + 2 * fsum(
        (1 - k / (lags + 1)) * gamma(k) for k in range(1, lags + 1)
    )
    if variance < 0 or not isfinite(variance):
        raise ValueError("Invalid long-run variance")
    se = sqrt(variance / n)
    t = avg / se if se > 0 else None
    if t is not None and not isfinite(t):
        raise ValueError("Invalid t statistic")
    return {"n": n, "lags": lags, "mean": avg, "standard_error": se, "t_stat": t}


def deflated_sharpe(returns: Sequence[float], *, hypotheses: int) -> dict:
    """Chance that a per-period Sharpe beats the best of `hypotheses` skill-less tries.

    Bailey and Lopez de Prado (2014). Each try gets the null variance 1/(n-1) rather than the
    spread of the tries actually run, so the answer cannot depend on their order.
    """
    values = _numbers(returns)
    n = len(values)
    if n < 2 or type(hypotheses) is not int or hypotheses < 1:
        raise ValueError("Require n >= 2 and a positive hypothesis count")
    avg, normal = mean(values), NormalDist()
    m2, m3, m4 = (fsum((x - avg) ** k for x in values) / n for k in (2, 3, 4))
    euler = 0.5772156649015329
    best = 0.0 if hypotheses == 1 else ((1 - euler) * normal.inv_cdf(1 - 1 / hypotheses)
                                        + euler * normal.inv_cdf(1 - 1 / (hypotheses * e))) / sqrt(n - 1)
    out = {"n": n, "hypotheses": hypotheses, "sharpe": None, "skew": None, "kurtosis": None,
           "expected_max_sharpe": best, "dsr": None}
    if m2 <= 0:
        return out
    sharpe, skew, kurtosis = avg / sqrt(m2), m3 / m2 ** 1.5, m4 / m2 ** 2
    spread = 1 - skew * sharpe + (kurtosis - 1) / 4 * sharpe ** 2
    dsr = normal.cdf((sharpe - best) * sqrt(n - 1) / sqrt(spread)) if spread > 0 else None
    return out | {"sharpe": sharpe, "skew": skew, "kurtosis": kurtosis, "dsr": dsr}
