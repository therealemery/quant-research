"""macOS integration. Synthetic files only. Requires permission to create a child sandbox."""
from datetime import date
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from quantlab.snapshots import Partition, digest
from quantlab.worker import isolated


def check() -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        dev = root / "dev"
        dev.mkdir()
        hidden = root / "sealed"
        hidden.write_text("synthetic only")
        alias = dev / "link"
        alias.symlink_to(hidden)
        source = dev / "fixture.json"
        source.write_text('[{"day":"2020-01-02","value":9}]')
        part = Partition(dev, date(2020, 1, 1), date(2020, 12, 31))
        rows = part.read("fixture", digest(source.read_bytes()))
        response = isolated("probe", {
            "rows": rows, "write": str(source),
            "read": [str(hidden), str(dev / ".." / "sealed"), str(alias), str(source)]
        })
        if response != {"value": 9, "read_denied": 4, "write_denied": True}:
            raise AssertionError(response)
        return response


if __name__ == "__main__":
    print(json.dumps(check()))
