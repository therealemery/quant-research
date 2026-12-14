"""Trusted controller reads a bounded JSON partition by frozen identity."""
import hashlib
import json
import math
import os
import re
import stat
from dataclasses import dataclass
from datetime import date
from pathlib import Path

MAX_BYTES = 64 * 1024 * 1024


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(",", ":")).encode("utf-8")


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("nonfinite JSON value")
    return value


def decode(raw: bytes) -> object:
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_object,
                      parse_constant=_number, parse_float=_number)


@dataclass(frozen=True)
class Partition:
    """Root parent and dates come from trusted deployment, never the proposal."""
    root: Path
    start: date
    end: date

    def read(self, name: str, expected: str) -> list[dict]:
        if not isinstance(name, str) or not re.fullmatch("[a-z0-9_-]{1,64}", name):
            raise ValueError("invalid snapshot ID")
        if not isinstance(expected, str) or not re.fullmatch("[a-f0-9]{64}", expected):
            raise ValueError("invalid fingerprint")
        try:
            directory = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                fd = os.open(name + ".json", flags, dir_fd=directory)
            finally:
                os.close(directory)
            with os.fdopen(fd, "rb") as source:
                info = os.fstat(fd)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > MAX_BYTES:
                    raise ValueError("expected bounded single-link regular file")
                raw = source.read(MAX_BYTES + 1)
        except OSError as exc:
            raise ValueError("snapshot unavailable") from exc
        if len(raw) > MAX_BYTES or digest(raw) != expected:
            raise ValueError("snapshot fingerprint mismatch")
        rows = decode(raw)
        if not isinstance(rows, list) or not rows:
            raise ValueError("expected nonempty list")
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("day"), str):
                raise ValueError("missing day")
            current = date.fromisoformat(row["day"])
            if current.isoformat() != row["day"] or not self.start <= current <= self.end:
                raise ValueError("outside approved partition")
        return rows
