"""Optional parity check with sibling research engine, no market file access."""
import sys
from datetime import date
from pathlib import Path

import pandas as pd

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root), str(root.parent / "策略")]

from quantlab.account import Account
from quantlab.t0 import Bar, Session, replay
from strategies.active.t_strategy.evaluate import orders, pnl, restrict_orders


def check() -> None:
    day = date(2020, 1, 2)
    for side in (1, -1):
        for restored in (True, False):
            panel = pd.DataFrame([dict(ts_code="000001.SZ", signal_px=10 - side * 0.2,
                                       vwap=10, n=30, shares=1000, sellable=1000,
                                       cash=3000, down_limit=9, up_limit=11)])
            f = restrict_orders(orders(panel), False).assign(
                px=10, exit_px=10.5 if restored else float("nan"), close=10.4)
            session = Session(day, 900, 1100, 1040, side, Bar(1002, 1000, 4000),
                              (Bar(1441, 1050, 4000),) if restored else ())
            out = replay(Account.open(day, 1000, 1000, 300000), [session])
            qty = int((f.qty * f.side).iloc[0])
            expected = [qty, -qty] if restored else [qty]
            if [x["quantity"] for x in out["fills"]] != expected:
                raise AssertionError("quantity mismatch")
            if round(pnl(f).iloc[0] * 100) != out["net_fen"]:
                raise AssertionError("net increment mismatch")
    print("T+0 parity OK: both sides, restored and residual cases")


if __name__ == "__main__":
    check()
