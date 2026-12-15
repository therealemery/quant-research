#!/usr/bin/env python3
"""Check a locked local source build and exercise only its offline interfaces."""
import argparse
import contextlib
import hashlib
import importlib.metadata as metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# Directory, distribution name and version for the pinned shallow checkout.
TOOLS = {"qlib": ("qlib", "pyqlib", "0.1.dev1"), "rdagent": ("RD-Agent", "rdagent", "1.0.0")}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def git(source, *args):
    return subprocess.check_output(["git", "--no-optional-locks", "-C", str(source), *args])


def read_pins(tool):
    url = f"https://github.com/microsoft/{TOOLS[tool][0]}.git"
    entries = [line.split() for line in (ROOT / "upstream.lock").read_text().splitlines()]
    revisions = [rev for rev, origin in entries if origin == url]
    require(len(revisions) == 1 and re.fullmatch(r"[0-9a-f]{40}", revisions[0]), "Bad upstream.lock")
    checkout = ROOT / ".upstream" / TOOLS[tool][0]
    require(git(checkout, "rev-parse", "HEAD").decode().strip() == revisions[0], "Unpinned checkout")
    pins = {}
    for line in (HERE / f"{tool}-requirements.txt").read_text().splitlines():
        require(re.fullmatch(r"[a-z0-9][a-z0-9-]*==[0-9][a-zA-Z0-9.+-]*", line), "Expected name==version")
        name, version = line.split("==")
        require(name not in pins and name != TOOLS[tool][1], "Duplicate or conflicting dependency")
        pins[name] = version
    require(pins, "Empty dependency file")
    return revisions[0], pins


def check_distribution(tool, revision, pins):
    require(sys.prefix != sys.base_prefix, "Use the dedicated virtual environment")
    _, name, version = TOOLS[tool]
    dist = metadata.distribution(name)
    require(dist.version == version, f"Unexpected {name} wheel version")
    origin = json.loads(dist.read_text("direct_url.json") or "{}")
    uri = urlsplit(origin.get("url", ""))
    require(uri.scheme == "file" and not uri.netloc and origin.get("dir_info") == {}, "Need local wheel build")
    source = Path(unquote(uri.path)).resolve()
    prefix = Path(sys.prefix).resolve()
    require(source in (prefix / "source", prefix.with_name(prefix.name + "-src")), "Unexpected source path")
    require(git(source, "rev-parse", "HEAD").decode().strip() == revision, "Build checkout mismatch")
    expected = {**pins, name: version}
    installed = {re.sub(r"[-_.]+", "-", d.name.lower()): d.version for d in metadata.distributions()}
    missing = sorted(k for k, v in expected.items() if installed.get(k) != v)
    require(installed == expected, f"Dependency drift: {missing}; extras: {sorted(installed.keys() - expected.keys())}")
    # Validate installed framework Python modules against committed blobs, not just local version metadata.
    files = git(source, "ls-tree", "-rz", revision, "--", tool).split(b"\0")
    hashes = {}
    for line in filter(None, files):
        info, path = line.split(b"\t", 1)
        hashes[path.decode()] = info.split()[2].decode()
    checked = 0
    for path in dist.files or ():
        if tool != path.parts[0] or path.suffix != ".py" or str(path) == "qlib/_version.py":
            continue
        content = path.locate().read_bytes()
        sha = hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
        require(hashes.get(str(path)) == sha, f"Module differs from locked commit: {path}")
        checked += 1
    require(checked > 0, "No framework modules verified")
    return checked


def smoke(tool):
    if tool == "qlib":
        import pandas as pd
        from qlib.data.dataset.loader import StaticDataLoader
        from qlib.data.ops import Abs, Power  # noqa: F401 — also imports compiled extensions

        frame = pd.DataFrame({"price": [10.0]}, index=pd.to_datetime(["2020-01-02 09:31"]))
        require(StaticDataLoader(frame).load().equals(frame), "Qlib loader mismatch")
    else:
        from rdagent.components.document_reader.document_reader import load_documents_by_langchain
        from rdagent.scenarios.qlib.factor_experiment_loader.json_loader import FactorExperimentLoaderFromDict

        draft = {"example": {"description": "offline", "formulation": "x", "variables": {"x": "value"}}}
        exp = FactorExperimentLoaderFromDict().load(draft)
        require(callable(load_documents_by_langchain) and exp.sub_tasks[0].factor_name == "example", "RD-Agent draft failed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("tool", choices=TOOLS)
    parser.add_argument("--preflight", action="store_true", help="Only read the lock and local checkout")
    args = parser.parse_args()
    require(sys.version_info[:2] == (3, 11), "Need Python 3.11")
    require((sys.platform, platform.machine()) == ("darwin", "arm64"), "Only macOS arm64 has been validated")
    os.environ.clear()
    with tempfile.TemporaryDirectory() as temp, contextlib.chdir(temp):
        os.environ.update(HOME=temp, TMPDIR=temp, PATH=os.defpath, LANG="en_US.UTF-8",
                          LITELLM_LOCAL_MODEL_COST_MAP="True", LITELLM_TELEMETRY="False", GIT_NO_REPLACE_OBJECTS="1")
        revision, pins = read_pins(args.tool)
        if args.preflight:
            print(revision)
            return
        count = check_distribution(args.tool, revision, pins)

        def no_network(event, _):
            if event in ("socket.connect", "socket.sendto", "socket.getaddrinfo"):
                raise PermissionError("Offline verification only")

        sys.addaudithook(no_network)
        with contextlib.redirect_stdout(sys.stderr):
            smoke(args.tool)
        print(json.dumps({"tool": args.tool, "revision": revision, "version": TOOLS[args.tool][2],
                          "runtime_pins": len(pins), "verified_modules": count, "offline_import": True}))


if __name__ == "__main__":
    main()
