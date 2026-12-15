"""Smart money factor Q from minute bars. Prices in yuan, volume in shares, amount in yuan."""
from collections.abc import Callable
from datetime import date
from math import fsum, isfinite

BAR = {"day", "code", "minute", "open", "close", "volume", "amount", "factor", "pre_close"}
EVENT = {"day", "code", "member"}
HALF_FEN = 0.0051  # The exchange reference price is rounded to the fen.


def _real(value: object) -> bool:
    return type(value) in (int, float) and isfinite(value)


def _load(rows: list[dict], beta: float):
    """Validate rows. Return ranked inputs per code and day, sessions, events, idle minutes."""
    if not isinstance(rows, list):
        raise ValueError("Expected a list of rows")
    days, events = {}, {}
    for row in rows:
        if not isinstance(row, dict) or set(row) not in (BAR, EVENT):
            raise ValueError("Unknown row fields")
        day, code = row["day"], row["code"]
        if not isinstance(day, str) or not isinstance(code, str) or not code:
            raise ValueError("Invalid day or code")
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError("Expected an ISO date")
        if "member" in row:
            if type(row["member"]) is not bool or (code, day) in events:
                raise ValueError("Invalid or duplicate membership event")
            events[code, day] = row["member"]
            continue
        minute, volume, amount = row["minute"], row["volume"], row["amount"]
        if (type(minute) is not int or minute % 100 > 59
                or not (931 <= minute <= 1130 or 1301 <= minute <= 1500)):
            raise ValueError("Invalid trading minute")
        prices = (row["open"], row["close"], row["factor"], row["pre_close"])
        if (not all(_real(v) and v > 0 for v in prices) or not _real(amount) or amount < 0
                or type(volume) is not int or volume < 0):
            raise ValueError("Invalid price, factor, volume or amount")
        if (volume > 0) != (amount > 0):
            raise ValueError("Zero volume with turnover, or a traded minute without amount")
        session = days.setdefault((code, day), (row["factor"], row["pre_close"], {}))
        if session[:2] != (row["factor"], row["pre_close"]) or minute in session[2]:
            raise ValueError("Duplicate minute, or factor and reference price change within a day")
        session[2][minute] = (row["open"], row["close"], volume, amount)
    if not days:
        raise ValueError("No minute bars")
    traded, idle, previous = {}, 0, {}
    for (code, day), (factor, reference, bars) in sorted(days.items()):
        if code in previous:
            close, old = previous[code]
            if abs(close * old / factor - reference) > HALF_FEN:
                raise ValueError(f"Adjustment mismatch: {code} {day}")
        previous[code] = bars[max(bars)][1], factor
        ranked = []
        for _, (open_, close, volume, amount) in sorted(bars.items()):
            if volume:
                shares = volume / factor  # Restated so splits do not change the ranking.
                ranked.append((abs(close / open_ - 1) / shares ** beta, shares, amount))
        idle += len(bars) - len(ranked)
        traded[code, day] = ranked
    return traded, sorted({day for _, day in days}), sorted((d, c, m) for (c, d), m in events.items()), idle


def _q(minutes: list[tuple], cutoff_pct: int) -> float | None:
    order = sorted(minutes, key=lambda m: -m[0])  # Stable: equal S keeps time order.
    total = 0.0
    for m in order:
        total += m[1]
    limit, running, smart = total * cutoff_pct / 100, 0.0, []
    for m in order:
        running += m[1]
        if running > limit:
            break
        smart.append(m)
    if not smart:
        return None
    return (fsum(m[2] for m in smart) / fsum(m[1] for m in smart)) / (fsum(m[2] for m in order) / total)


def evaluate(rows: list[dict], *, beta: float = 0.1, cutoff_pct: int = 20, window: int = 10) -> dict:
    """Q = VWAP of the top-S minutes over VWAP of all minutes, known at the close of each day."""
    if (not _real(beta) or type(cutoff_pct) is not int or not 1 <= cutoff_pct <= 100
            or type(window) is not int or window < 1):
        raise ValueError("Invalid beta, cutoff or window")
    traded, calendar, events, idle = _load(rows, beta)
    members, values = set(), []
    for i, day in enumerate(calendar):
        while events and events[0][0] <= day:
            _, code, joined = events.pop(0)
            (members.add if joined else members.discard)(code)
        span = calendar[max(0, i - window + 1):i + 1]
        for code in sorted(members):
            chunks = [traded.get((code, d)) for d in span]
            q, reason = None, "insufficient_days"
            if len(span) == window and all(chunks):
                q = _q([m for chunk in chunks for m in chunk], cutoff_pct)
                reason = None if q is not None else "empty_smart_set"
            values.append({"day": day, "code": code, "q": q, "reason": reason})
    return {"schema": "smart-money-v1", "beta": beta, "cutoff_pct": cutoff_pct, "window": window,
            "zero_volume_minutes": idle, "values": values}


def compare(expected: list[dict], actual: list[dict], *, tolerance: float = 1e-8) -> dict:
    """Keys, missing mask and values of an independent implementation against the local one."""
    def index(values):
        table = {}
        for value in values:
            if not isinstance(value, dict) or set(value) - {"reason"} != {"day", "code", "q"}:
                raise ValueError("Expected day, code and q")
            q = value["q"]
            if q is not None and (type(q) is not float or not isfinite(q)):
                raise ValueError("Expected a finite q or null")
            if (value["day"], value["code"]) in table:
                raise ValueError("Duplicate key")
            table[value["day"], value["code"]] = q
        return table

    ours, theirs = index(expected), index(actual)
    if ours.keys() != theirs.keys():
        raise ValueError(f"Key mismatch against the point-in-time universe: unexpected "
                         f"{sorted(theirs.keys() - ours.keys())}, absent {sorted(ours.keys() - theirs.keys())}")
    mask = sorted(k for k in ours if (ours[k] is None) != (theirs[k] is None))
    if mask:
        raise ValueError(f"Missing mask mismatch: {mask}")
    errors = {k: abs(ours[k] - theirs[k]) for k in ours if ours[k] is not None}
    wrong = sorted(k for k, e in errors.items() if e > tolerance)
    if wrong:
        raise ValueError(f"Value mismatch above {tolerance}: {wrong}")
    return {"keys": len(ours), "missing": len(ours) - len(errors),
            "max_abs_error": max(errors.values(), default=0.0)}


def audit_truncation(rows: list[dict], compute: Callable[[list[dict]], list[dict]]) -> None:
    """Dropping every later row must leave earlier output unchanged."""
    full = compute(rows)
    for day in sorted({row["day"] for row in rows}):
        if compute([r for r in rows if r["day"] <= day]) != [v for v in full if v["day"] <= day]:
            raise ValueError(f"Output on or before {day} depends on later rows")


def fixture() -> list[dict]:
    """Five sessions: a 2:1 split, an idle minute, a suspension, a late entry and a removal."""
    days = ("2020-01-02", "2020-01-03", "2020-01-06", "2020-01-07", "2020-01-08")
    # Per code and day: factor, reference price, then (open, close, volume, amount) from 09:31.
    book = {
        "A": ((1.0, 10.0, (10.0, 10.0, 4000, 40000.0), (10.0, 10.2, 1000, 10100.0), (10.2, 10.1, 5000, 50750.0)),
              (1.0, 10.1, (10.1, 10.1, 6000, 60600.0), (10.1, 10.4, 2000, 20500.0), (10.4, 10.3, 2000, 20700.0)),
              (1.0, 10.3, (10.3, 10.3, 5000, 51500.0), (10.3, 10.0, 1000, 10150.0), (10.0, 10.0, 4000, 40000.0)),
              (2.0, 5.0, (5.0, 5.0, 8000, 40000.0), (5.0, 5.1, 4000, 20200.0), (5.1, 5.1, 8000, 40800.0)),
              (2.0, 5.1, (5.1, 5.1, 8000, 40800.0), (5.1, 5.2, 2000, 10300.0), (5.2, 5.15, 10000, 51800.0))),
        "B": ((1.0, 20.0, (20.0, 20.1, 3000, 60150.0), (20.1, 20.1, 9000, 180900.0), (20.1, 20.0, 3000, 60150.0)),
              (1.0, 20.0, (20.0, 20.0, 0, 0.0), (20.0, 20.4, 2000, 40400.0), (20.4, 20.4, 8000, 163200.0)),
              (1.0, 20.4, (20.4, 20.4, 0, 0.0)),
              (1.0, 20.4, (20.4, 20.0, 1000, 20200.0), (20.0, 20.0, 9000, 180000.0)),
              (1.0, 20.0, (20.0, 20.0, 5000, 100000.0))),
        "C": ((1.0, 5.0, (5.0, 5.05, 10000, 50250.0), (5.05, 5.05, 40000, 202000.0)),
              (1.0, 5.05, (5.05, 5.0, 30000, 150750.0), (5.0, 5.0, 20000, 100000.0)),
              (1.0, 5.0, (5.0, 5.1, 60000, 303000.0), (5.1, 5.1, 40000, 204000.0)),
              (1.0, 5.1, (5.1, 5.1, 50000, 255000.0), (5.1, 5.0, 10000, 50500.0)),
              (1.0, 5.0, (5.0, 5.02, 20000, 100200.0), (5.02, 5.02, 30000, 150600.0))),
    }
    rows = [dict(day=day, code=code, minute=931 + i, open=o, close=c, volume=v, amount=a,
                 factor=factor, pre_close=reference)
            for code, sessions in book.items()
            for day, (factor, reference, *bars) in zip(days, sessions)
            for i, (o, c, v, a) in enumerate(bars)]
    return rows + [dict(day=days[0], code="A", member=True), dict(day=days[0], code="B", member=True),
                   dict(day=days[2], code="C", member=True), dict(day=days[4], code="B", member=False)]


def demo() -> dict:
    return {"synthetic": True, **evaluate(fixture(), window=2)}
