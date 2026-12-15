"""Optional parity check with the adjacent strategy checkout. No data loaders or CLI."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
old = root.parent / "策略"
sys.path[:0] = [str(root), str(old), str(old / "research")]

import pandas as pd
from backtest import engine
from ideal_amplitude.basket import build_buffered_weights

from quantlab.basket import demo, fixture


def check() -> dict:
    sessions, report = fixture(), demo()
    capital = 1_200_000
    dates = [d.day for d in sessions]

    def frame(get):
        return pd.DataFrame([{c: get(d, c) for c in d.bars} for d in sessions], index=dates)

    opens = frame(lambda d, c: d.bars[c].open_fen)
    closes = frame(lambda d, c: d.bars[c].close_fen)
    cap = frame(lambda d, c: d.bars[c].max_shares) * opens / capital
    eligible = frame(lambda d, c: c in (d.pool or {}))
    for key in ("combined", "reversal", "benchmark"):
        if key == "benchmark":
            target = eligible.div(eligible.sum(axis=1).clip(lower=1), axis=0)
        else:
            scores = frame(lambda d, c: getattr((d.pool or {}).get(c), key, None))
            target = build_buffered_weights(scores, eligible, top_n=1, sell_rank=2)
        target.iloc[-2:] = float("nan")
        result = engine.run(opens, closes, target, cost=0.00165, max_trade=cap)
        cash = capital
        holdings_prev = pd.Series(0.0, index=opens.columns)
        for i, row in enumerate(report[key]):
            equity = result.nav.iloc[i] * capital
            holdings = result.weights.iloc[i] * equity / closes.iloc[i]
            opening = cash + (holdings_prev * opens.iloc[i]).sum()
            fees = result.cost.iloc[i] * opening
            cash = equity - (holdings * closes.iloc[i]).sum()
            holdings_prev = holdings
            if (abs(equity - row["equity_fen"]) > 1e-6 or abs(cash - row["cash_fen"]) > 1e-6
                    or abs(fees - sum(o["fee_fen"] for o in row["orders"])) > 1e-6
                    or any(abs(holdings[c] - row["shares"].get(c, 0)) > 1e-6 for c in opens)):
                raise ValueError(f"Legacy parity mismatch at {key} {dates[i]}")
    return {"synthetic": True, "curves": 3, "days_compared": len(dates), "matched": True}


if __name__ == "__main__":
    print(json.dumps(check()))
