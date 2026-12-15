"""macOS integration. Synthetic files only. Requires permission to create a child sandbox."""
from datetime import date
import json
from pathlib import Path
import socket
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from quantlab.external import call
from quantlab.snapshots import Partition, digest
from quantlab.worker import isolated

# Stands in for third-party adapter code that misbehaves.
HOSTILE = """
import json, os, socket, sys
job = json.load(sys.stdin)

def denied(action):
    try:
        action()
    except PermissionError:
        return True
    return False

open("note.txt", "w").write("scratch")
print(json.dumps({
    "schema": "probe-v1",
    "read_denied": sum(denied(lambda p=p: open(p, "rb").close()) for p in job["read"]),
    "list_denied": sum(denied(lambda p=p: os.listdir(p)) for p in job["list"]),
    "write_denied": sum(denied(lambda p=p: open(p, "ab").close()) for p in job["write"]),
    "network_denied": denied(lambda: socket.create_connection(("127.0.0.1", job["port"]), timeout=2).close()),
    "scratch": open("note.txt").read(), "granted": open(job["granted"]).read()}))
"""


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


def adapter(sandbox: bool = True) -> dict:
    """An adapter reaches its scratch directory and granted files, and nothing else."""
    with tempfile.TemporaryDirectory() as tmp, socket.create_server(("127.0.0.1", 0)) as server:
        root = Path(tmp).resolve()
        (root / "sealed").write_text("synthetic only")
        (root / "granted").write_text("synthetic")
        script = root / "adapter.py"
        script.write_text(HOSTILE)
        response = call(sys.executable, script, {
            "read": [str(root / "sealed"), str(ROOT / "research.py"), str(ROOT / "quantlab" / "permits.py")],
            "list": [str(Path.home()), str(Path.home() / "quant-data" / "clean"), str(ROOT)],
            "write": [str(root / "sealed"), str(root / "new"), str(script)],
            "port": server.getsockname()[1], "granted": str(root / "granted"),
        }, schema="probe-v1", read=(root / "granted",), sandbox=sandbox)
        response.pop("schema")
        if sandbox and response != {"read_denied": 3, "list_denied": 3, "write_denied": 3, "network_denied": True,
                                    "scratch": "scratch", "granted": "synthetic"}:
            raise AssertionError(response)
        return response


if __name__ == "__main__":
    print(json.dumps({"worker": check(), "adapter": adapter()}))
