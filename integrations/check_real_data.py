"""Real development snapshot: cut, register, and replay the smart money comparison on it.

Reads ~/quant-data/clean through a confined adapter and never calls a data vendor. Prints
fingerprints, counts and the largest disagreement only. No price or factor value is printed.
"""
from collections import Counter
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quantlab.external import call
from quantlab.smart_money import audit_truncation, compare, evaluate
from quantlab.snapshots import Partition, canonical, digest

PYTHON = ROOT / ".local/upstreams/qlib/bin/python"
BARS, QLIB = Path(__file__).with_name("quant_data_bars.py"), Path(__file__).with_name("qlib_smart_money.py")
CLEAN = Path.home() / "quant-data" / "clean"
STORE = ROOT / ".local" / "snapshots" / "dev"  # Ignored by git. Raw bars never enter the repository.
# docs/architecture.md: 2019-2021 is the range development has already used. Later years stay sealed.
DEVELOPMENT = (date(2019, 1, 1), date(2021, 12, 31))
ACCESS = {"name": "smart-money-csi300-2020q2", "index": "000300.SH", "start": "2020-05-18", "end": "2020-07-10",
          "step": 25, "movers": 3, "purpose": "numeric comparison of smart money Q, no returns examined"}
PAPER = dict(beta=0.1, cutoff_pct=20, window=10)
EXPECTED = (
    [dict(day=d, code=c, minute=m, open=o, close=k, volume=v, amount=a, factor=f, pre_close=p)
     for c, d, m, o, k, v, a, f, p in (
        ("A", "2020-05-28", 931, 10.0, 10.1, 1000, 10050.0, 2.0, 10.0),
        ("A", "2020-05-28", 932, 10.1, 10.2, 0, 0.0, 2.0, 10.0),
        ("A", "2020-05-29", 931, 10.2, 10.3, 2000, 20500.0, 2.0, 10.2),
        ("A", "2020-05-29", 932, 10.3, 10.3, 3000, 30900.0, 2.0, 10.2),
        ("B", "2020-05-28", 931, 5.0, 5.05, 400, 2010.0, 1.5, 5.0),
        ("D", "2020-05-28", 931, 16.7, 16.8, 200, 3350.0, 1.0, 16.7),
        ("D", "2020-05-29", 931, 8.4, 8.41, 600, 5043.0, 2.0, 8.4))]
    + [dict(day=d, code=c, member=m) for d, c, m in (
        ("2020-05-28", "A", True), ("2020-05-28", "B", True), ("2020-05-29", "B", False), ("2020-05-29", "D", True))],
    {"codes": ["A", "B", "D"], "days": 2, "bars": 7, "events": 4, "auction_bars_dropped": 2,
     "zero_volume_minutes": 1, "bars_without_daily_row": 0, "factor_changes": 1})


def selftest() -> None:
    """Fixed input against hand-written output: lots to shares, auction bar, rounding, joins, membership."""
    made = call(PYTHON, BARS, {"selftest": True}, schema="quant-data-bars-v1")
    if (made["rows"], made["stats"]) != EXPECTED:
        raise AssertionError(made)
    evaluate(made["rows"], beta=0.1, cutoff_pct=20, window=1)


def snapshot() -> tuple[str, dict]:
    """Cut the registered window. A snapshot is written once and must reproduce byte for byte."""
    first, last = (date.fromisoformat(ACCESS[k]) for k in ("start", "end"))
    if not DEVELOPMENT[0] <= first <= last <= DEVELOPMENT[1]:
        raise PermissionError("Window leaves the approved development range")
    months = [f"{y}/{y}-{m:02d}.parquet" for y in range(first.year, last.year + 1) for m in range(1, 13)
              if (first.year, first.month) <= (y, m) <= (last.year, last.month)]
    files = {"weights": CLEAN / "index_weight.parquet", "daily": CLEAN / "stock_daily.parquet",
             "minutes": [CLEAN / "stock_1m" / month for month in months]}
    granted = (files["weights"], files["daily"], *files["minutes"])
    made = call(PYTHON, BARS, {k: ACCESS[k] for k in ("index", "start", "end", "step", "movers")}
                | {"weights": str(files["weights"]), "daily": str(files["daily"]),
                   "minutes": [str(p) for p in files["minutes"]]},
                schema="quant-data-bars-v1", read=granted, timeout=900)
    raw = canonical(made["rows"])
    sha, target, record = digest(raw), STORE / f"{ACCESS['name']}.json", STORE / f"{ACCESS['name']}.manifest.json"
    STORE.mkdir(parents=True, exist_ok=True)
    if record.exists():
        if json.loads(record.read_text(encoding="utf-8"))["sha256"] != sha:
            raise ValueError("Source data no longer reproduces the registered snapshot. Register a new name.")
    else:
        target.write_bytes(raw)
        record.write_text(json.dumps({
            "name": ACCESS["name"], "sha256": sha, "bytes": len(raw), "access": ACCESS, "stats": made["stats"],
            "sources": [{"file": str(p.relative_to(CLEAN)), "bytes": p.stat().st_size} for p in granted],
            "conventions": ["09:30 auction bar dropped", "volume in shares, 100 per lot", "prices rounded to the fen",
                            "back-adjustment factor and exchange reference price from the daily table",
                            "membership from month-end index lists, effective on the list date"],
            "registered_at": datetime.now(timezone.utc).isoformat(timespec="seconds")},
            ensure_ascii=False, indent=1), encoding="utf-8")
    with open(STORE / "access.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "name": ACCESS["name"],
                              "sha256": sha, "reader": Path(__file__).name, "purpose": ACCESS["purpose"]}) + "\n")
    return sha, made["stats"] | {"bytes": len(raw)}


def check() -> dict:
    selftest()
    sha, stats = snapshot()
    rows = Partition(STORE, *DEVELOPMENT).read(ACCESS["name"], sha)
    local = evaluate(rows, **PAPER)
    remote = call(PYTHON, QLIB, {"rows": rows, **PAPER}, schema="qlib-smart-money-v1", timeout=900)
    report = compare(local["values"], remote["values"])
    # Control: with the real ex-dividend days left unadjusted on one side, the comparison must object.
    flat = [r | {"factor": 1.0} if "factor" in r else r for r in rows]
    try:
        compare(local["values"], call(PYTHON, QLIB, {"rows": flat, **PAPER}, schema="qlib-smart-money-v1",
                                      timeout=900)["values"])
    except ValueError as exc:
        exposed = str(exc).split(":")[0]
    else:
        raise AssertionError("Unadjusted factors went unnoticed")
    few = set(stats["codes"][:3])  # ponytail: the audit recomputes once per day, so it takes three codes.
    audit_truncation([r for r in rows if r["code"] in few], lambda part: evaluate(part, **PAPER)["values"])
    codes = stats.pop("codes")
    return {"synthetic": False, "snapshot": ACCESS["name"], "snapshot_sha256": sha,
            "window": [ACCESS["start"], ACCESS["end"]], "codes": len(codes), **stats, **report, "tolerance": 1e-8,
            "missing_by_reason": dict(Counter(v["reason"] for v in local["values"] if v["q"] is None)),
            "unadjusted_control": exposed, "truncation_audit_codes": len(few), "adapter_selftest": "ok",
            "versions": remote["versions"]}


if __name__ == "__main__":
    print(json.dumps(check(), allow_nan=False))
