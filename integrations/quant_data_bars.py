"""Cuts smart money input rows out of the local quant-data store. Job on stdin.

Runs only in the pinned Qlib environment, which carries pandas and pyarrow, and shares no code
with quantlab. The caller grants the exact parquet files. Nothing is fetched from any vendor.
"""
import contextlib
import json
import sys


def iso(day: str) -> str:
    return f"{day[:4]}-{day[4:6]}-{day[6:]}"


def cut(job: dict) -> dict:
    import pandas as pd
    import pyarrow.parquet as pq

    low, high = job["start"].replace("-", ""), job["end"].replace("-", "")
    weights = pq.read_table(job["weights"], filters=[("index_code", "=", job["index"]),
                                                     ("trade_date", "<=", high)]).to_pandas()
    known = sorted(weights.trade_date.unique())
    first = max(day for day in known if day <= low)  # Membership as published before the window opens.
    order = [day for day in known if day >= first]
    members = {day: set(weights.con_code[weights.trade_date == day]) for day in order}
    joined, left = [], []
    for before, after in zip(order, order[1:]):
        joined += sorted(members[after] - members[before])
        left += sorted(members[before] - members[after])
    # A fixed rule picks the codes: every step-th member by code, plus the first few that move.
    codes = sorted(set(sorted(members[first])[::job["step"]] + joined[:job["movers"]] + left[:job["movers"]]))
    events = [{"day": job["start"], "code": code, "member": True} for code in codes if code in members[first]]
    for before, after in zip(order, order[1:]):
        # A change counts from the first month-end list that shows it. Late, never early.
        events += [{"day": iso(after), "code": code, "member": code in members[after]}
                   for code in codes if (code in members[before]) != (code in members[after])]

    window = [("ts_code", "in", codes), ("trade_date", ">=", low), ("trade_date", "<=", high)]
    daily = pq.read_table(job["daily"], filters=window,
                          columns=["ts_code", "trade_date", "pre_close", "adj_factor"]).to_pandas()
    minute = pd.concat(pq.read_table(path, filters=window).to_pandas() for path in job["minutes"])
    minute["minute"] = minute.dt.dt.hour * 100 + minute.dt.dt.minute
    auction = minute.minute == 930
    bars = minute[~auction].merge(daily, on=["ts_code", "trade_date"], how="left", validate="many_to_one")
    orphan = bars.adj_factor.isna() | bars.pre_close.isna()
    bars = bars[~orphan].sort_values(["ts_code", "trade_date", "minute"])
    rows = [{"day": iso(day), "code": code, "minute": int(at), "open": round(float(open_), 2),
             "close": round(float(close), 2), "volume": int(lots) * 100, "amount": round(float(amount), 2),
             "factor": float(factor), "pre_close": round(float(reference), 2)}
            for code, day, at, open_, close, lots, amount, factor, reference in zip(
                bars.ts_code, bars.trade_date, bars.minute, bars.open, bars.close, bars.vol, bars.amount,
                bars.adj_factor, bars.pre_close)]
    factors = daily.sort_values(["ts_code", "trade_date"]).groupby("ts_code").adj_factor
    return {"schema": "quant-data-bars-v1", "rows": rows + events, "stats": {
        "codes": codes, "days": int(bars.trade_date.nunique()), "bars": len(rows), "events": len(events),
        "auction_bars_dropped": int(auction.sum()), "zero_volume_minutes": int((bars.vol == 0).sum()),
        "bars_without_daily_row": int(orphan.sum()), "factor_changes": int((factors.diff().abs() > 0).sum())}}


def selftest() -> dict:
    """A tiny store written here in the scratch directory, then cut like the real one."""
    import numpy as np
    import pandas as pd

    def minutes(code, day, bars):
        return [(code, day, pd.Timestamp(f"{iso(day)} {at}"), *values) for at, *values in bars]

    pd.DataFrame([("X", code, day, 1.0) for day, listed in (("20200430", "ABC"), ("20200529", "ACD"))
                  for code in listed], columns=["index_code", "con_code", "trade_date", "weight"]
                 ).to_parquet("weights.parquet")
    pd.DataFrame([("A", "20200528", 10.0, 2.0), ("A", "20200529", 10.2, 2.0), ("B", "20200528", 5.0, 1.5),
                  ("B", "20200529", 5.05, 1.5), ("D", "20200528", 16.7, 1.0), ("D", "20200529", 8.4, 2.0),
                  ("C", "20200528", 3.0, 1.0)], columns=["ts_code", "trade_date", "pre_close", "adj_factor"]
                 ).to_parquet("daily.parquet")
    frame = pd.DataFrame(
        minutes("A", "20200528", [("09:30", 10.0, 10.0, 5, 5000.0), ("09:31", 10.0, 10.1, 10, 10050.0),
                                  ("09:32", 10.1, 10.2, 0, 0.0)])
        + minutes("A", "20200529", [("09:31", 10.2, 10.3, 20, 20500.0), ("09:32", 10.3, 10.3, 30, 30900.0)])
        + minutes("B", "20200528", [("09:30", 5.0, 5.0, 1, 500.0), ("09:31", 5.0, 5.05, 4, 2010.0)])
        + minutes("C", "20200528", [("09:31", 3.0, 3.0, 1, 300.0)])
        + minutes("D", "20200528", [("09:31", 16.7, 16.8, 2, 3350.0)])
        + minutes("D", "20200529", [("09:31", 8.4, 8.41, 6, 5043.0)])
        + minutes("D", "20200601", [("09:31", 8.4, 8.4, 1, 840.0)]),
        columns=["ts_code", "trade_date", "dt", "open", "close", "vol", "amount"])
    frame[["open", "close"]] = frame[["open", "close"]].astype(np.float32)  # As stored: 16.7 reads 16.700001.
    frame.to_parquet("minute.parquet")
    return cut({"weights": "weights.parquet", "daily": "daily.parquet", "minutes": ["minute.parquet"], "index": "X",
                "start": "2020-05-28", "end": "2020-05-29", "step": 3, "movers": 1})


def offline(event, _):
    if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
        raise PermissionError("Adapters run offline")


if __name__ == "__main__":
    sys.addaudithook(offline)
    with contextlib.redirect_stdout(sys.stderr):
        job = json.load(sys.stdin)
        result = selftest() if job.get("selftest") else cut(job)
    print(json.dumps(result, allow_nan=False))
