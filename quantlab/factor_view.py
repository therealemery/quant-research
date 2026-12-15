"""Read-only projection of the registered development partition. No raw bars or returns."""
from datetime import date
from functools import lru_cache
import os
from pathlib import Path
import stat
from threading import Lock

from . import smart_money
from .snapshots import Partition, decode

STORE = Path(__file__).resolve().parents[1] / ".local" / "snapshots" / "dev"
NAME = "smart-money-csi300-2020q2"
SHA256 = "dcc4ef12fb4ddfc7cd54fe8b39bf6a98c4dee655400ae5b0ae3484cb02cb7dca"
START, END = date(2020, 5, 18), date(2020, 7, 10)
_LOCK = Lock()


def _manifest() -> dict:
    # The manifest describes the frozen input but never chooses a digest or path.
    path = STORE / f"{NAME}.manifest.json"
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > 16384:
            raise ValueError("Invalid manifest")
        raw = stream.read(16385)
    if len(raw) > 16384:
        raise ValueError("Manifest too large")
    meta = decode(raw)
    access = meta["access"]
    if (meta["name"] != NAME or meta["sha256"] != SHA256 or access["name"] != NAME
            or access["start"] != START.isoformat() or access["end"] != END.isoformat()):
        raise ValueError("Unregistered snapshot")
    return meta


@lru_cache(maxsize=1)
def _project(store: Path, sha: str, identity: tuple) -> tuple:
    # Cache only the small immutable projection. Partition rechecks the SHA and each date.
    data = Partition(store, START, END).read(NAME, sha)
    values = smart_money.evaluate(data, beta=0.1, cutoff_pct=20, window=10)["values"]
    bars = sum("minute" in row for row in data)
    days = len({row["day"] for row in data if "minute" in row})
    codes = tuple(sorted({row["code"] for row in data}))
    return bars, days, codes, tuple((v["code"], v["day"], v["q"]) for v in values)


def _verified() -> dict:
    if any(p.is_symlink() for p in (STORE, STORE.parent, STORE.parent.parent)):
        raise ValueError("Invalid development directory")
    meta = _manifest()
    info = (STORE / f"{NAME}.json").lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != meta["bytes"]:
        raise ValueError("Unexpected snapshot file")
    identity = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    bars, days, codes, values = _project(STORE, SHA256, identity)
    stats = meta["stats"]
    if stats["bars"] != bars or stats["days"] != days or stats["codes"] != list(codes):
        raise ValueError("Manifest counts differ")
    rows = [dict(code=code, day=day, q=q) for code, day, q in values]
    valid = sum(r["q"] is not None for r in rows)
    return dict(available=True, reason="", sha256=SHA256, rows=rows,
                stats=dict(symbols=len(codes), days=days, bars=bars, valid=valid, missing=len(rows) - valid))


def overview() -> dict:
    """Return a JSON-ready panel. Serialize cold requests to avoid duplicate large decodes."""
    try:
        with _LOCK:
            return _verified()
    except FileNotFoundError:
        reason = "本机缺少已登记的开发快照或清单。"
    except (ValueError, OSError, TypeError, KeyError, RecursionError):
        reason = "开发快照或清单校验失败，已停止展示。"
    return dict(available=False, reason=reason, sha256="", rows=[],
                stats=dict(symbols=0, days=0, bars=0, valid=0, missing=0))
