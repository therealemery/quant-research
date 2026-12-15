"""Qlib-side smart money Q. Runs only in the pinned Qlib environment, job on stdin.

Shares no code with quantlab. Bars reach Qlib's expression engine from memory as float64,
because Qlib's bin storage is float32 and cannot hold a 1e-8 tolerance.
"""
import contextlib
import json
import sys


def offline(event, _):
    if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
        raise PermissionError("Adapters run offline")


def replicate(job: dict) -> dict:
    from importlib.metadata import version

    import numpy as np
    import pandas as pd
    from qlib.data.base import Feature
    from qlib.data.ops import Abs, Power

    class Minute(Feature):
        frames = {}

        def _load_internal(self, instrument, start_index, end_index, freq):
            return Minute.frames[instrument].loc[start_index:end_index, self._name].copy()

    beta, cutoff, window = job["beta"], job["cutoff_pct"], job["window"]
    bars = pd.DataFrame([r for r in job["rows"] if "minute" in r])
    events = sorted((r["day"], r["code"], r["member"]) for r in job["rows"] if "member" in r)
    calendar = sorted(bars.day.unique())
    live = bars[bars.volume > 0].sort_values(["code", "day", "minute"])
    score = Abs(Minute("close") / Minute("open") - 1) / Power(Minute("volume"), beta)
    sessions = {}
    for code, frame in live.groupby("code"):
        frame = frame.reset_index(drop=True)
        # Qlib convention: adjusted price is raw * factor, adjusted volume is raw / factor.
        Minute.frames[code] = pd.DataFrame({"open": frame.open * frame.factor,
                                            "close": frame.close * frame.factor,
                                            "volume": frame.volume / frame.factor})
        frame["s"] = score.load(code, 0, len(frame) - 1, "1min").to_numpy()
        frame["shares"] = Minute.frames[code]["volume"]
        sessions.update({(code, day): part for day, part in frame.groupby("day")})
    members, values = set(), []
    for i, day in enumerate(calendar):
        while events and events[0][0] <= day:
            _, code, joined = events.pop(0)
            (members.add if joined else members.discard)(code)
        span = calendar[max(0, i - window + 1):i + 1]
        for code in sorted(members):
            q = None
            if len(span) == window and all((code, d) in sessions for d in span):
                rows = pd.concat([sessions[code, d] for d in span])
                rows = rows.iloc[np.argsort(-rows.s.to_numpy(), kind="stable")]
                held = rows.shares.cumsum()
                smart = rows[held <= held.iloc[-1] * cutoff / 100]
                if len(smart):
                    q = float(smart.amount.sum() / smart.shares.sum()
                              / (rows.amount.sum() / held.iloc[-1]))
            values.append({"day": day, "code": code, "q": q})
    return {"schema": "qlib-smart-money-v1", "values": values,
            "versions": {name: version(name) for name in ("pyqlib", "numpy", "pandas")}}


if __name__ == "__main__":
    sys.addaudithook(offline)
    with contextlib.redirect_stdout(sys.stderr):
        result = replicate(json.load(sys.stdin))
    print(json.dumps(result, allow_nan=False))
