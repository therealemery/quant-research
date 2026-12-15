"""Optional parity check against the pinned Qlib environment. Synthetic snapshot only."""
from datetime import date, timedelta
import json
from pathlib import Path
import random
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quantlab.external import call
from quantlab.smart_money import compare, evaluate, fixture
from quantlab.snapshots import Partition, canonical, digest

PYTHON = ROOT / ".local/upstreams/qlib/bin/python"
ADAPTER = Path(__file__).with_name("qlib_smart_money.py")
PARAMS = dict(beta=0.1, cutoff_pct=20, window=2)


def qlib(rows: list[dict]) -> dict:
    return call(PYTHON, ADAPTER, {"rows": rows, **PARAMS}, schema="qlib-smart-money-v1")


def seeded_errors(rows: list[dict]) -> dict:
    """Inputs an unsafe pipeline would hand to Qlib. Each one must break parity."""
    bars = [r for r in rows if "minute" in r]
    final = sorted({r["code"] for r in rows if r.get("member")} - {r["code"] for r in rows if r.get("member") is False})
    return {
        "future_constituents": bars + [{"day": bars[0]["day"], "code": c, "member": True} for c in final],
        "unadjusted_split": [dict(r, factor=1.0) if "factor" in r else r for r in rows],
        "filled_suspension": [dict(r, volume=100, amount=100 * r["close"]) if r.get("volume") == 0 else r
                              for r in rows],
    }


def random_rows(seed: int, codes: int = 6, days: int = 40, minutes: int = 40) -> list[dict]:
    """Seeded bars with uneven splits, idle minutes, suspensions and membership changes."""
    rng = random.Random(seed)
    calendar = [d.isoformat() for d in (date(2020, 1, 1) + timedelta(n) for n in range(2 * days))
                if d.weekday() < 5][:days]
    rows = []
    for c in range(codes):
        code, price, factor, last = f"S{c}", rng.uniform(5, 80), 1.0, None
        for day in calendar:
            if last and rng.random() < 0.08:
                ratio = rng.choice((1.05, 1.3, 2.0))
                factor, price, last = factor * ratio, price / ratio, last / ratio
            reference, suspended = round(last or price, 2), rng.random() < 0.02
            for m in range(minutes):
                open_ = close = round(price, 2)
                volume = 0 if suspended or rng.random() < 0.03 else rng.randrange(1, 500) * 100
                if volume:
                    price = max(1.0, price * (1 + rng.gauss(0, 0.002)))
                    close = round(price, 2)
                rows.append(dict(day=day, code=code, minute=(571 + m) // 60 * 100 + (571 + m) % 60, open=open_,
                                 close=close, volume=volume, amount=round(volume * (open_ + close) / 2, 2),
                                 factor=factor, pre_close=reference))
            last = price = close
    events = [(0, f"S{c}", True) for c in range(codes - 2)] + [
        (8, f"S{codes - 2}", True), (3, f"S{codes - 1}", True), (15, f"S{codes - 1}", False)]
    return rows + [dict(day=calendar[i], code=code, member=flag) for i, code, flag in events]


def check() -> dict:
    with TemporaryDirectory() as folder:
        source = Path(folder) / "smart.json"
        source.write_bytes(canonical(fixture()))
        sha = digest(source.read_bytes())
        rows = Partition(Path(folder), date(2020, 1, 1), date(2020, 12, 31)).read("smart", sha)
    local = evaluate(rows, **PARAMS)["values"]
    remote = qlib(rows)
    report = compare(local, remote["values"])
    exposed = {}
    for name, broken in seeded_errors(rows).items():
        try:
            compare(local, qlib(broken)["values"])
        except ValueError as exc:
            exposed[name] = str(exc).split(":")[0]
        else:
            raise AssertionError(f"{name} went unnoticed")
    paper = dict(beta=0.1, cutoff_pct=20, window=10)  # The report's own settings.
    stress = random_rows(seed=20201209)
    seeded = compare(evaluate(stress, **paper)["values"],
                     call(PYTHON, ADAPTER, {"rows": stress, **paper}, schema="qlib-smart-money-v1")["values"])
    return {"synthetic": True, "snapshot_sha256": sha, **report, "tolerance": 1e-8,
            "versions": remote["versions"], "exposed": exposed, "seeded_10_day": seeded}


if __name__ == "__main__":
    print(json.dumps(check(), allow_nan=False))
