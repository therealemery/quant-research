"""macOS integration. The synthetic chain again, as three confined processes instead of one.

Each role runs its own command line under a sandbox that takes away the other roles' files and the
network. Synthetic files only. Requires permission to create a child sandbox.
"""
import json
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pilot

PROBE = """
import json, socket, sys
job = json.load(sys.stdin)

def denied(action):
    try:
        action()
    except PermissionError:
        return True
    return False

print(json.dumps({
    "read_denied": [denied(lambda p=p: open(p, "rb").close()) for p in job["read"]],
    "write_denied": [denied(lambda p=p: open(p, "ab").close()) for p in job["write"]],
    "network_denied": denied(lambda: socket.create_connection(("127.0.0.1", job["port"]), timeout=2).close())}))
"""


def role(no_read: list[Path], no_write: list[Path]):
    """A command runner for one identity. Other roles' paths are denied by the kernel, not by convention."""
    profile, params = "(version 1)(allow default)(deny network*)", []
    for number, (rule, path) in enumerate([("file-read* file-write*", p) for p in no_read]
                                          + [("file-write*", p) for p in no_write]):
        profile += f'(deny {rule} (subpath (param "P{number}")))'
        params += ["-D", f"P{number}={path}"]

    def run(*args: str, stdin: str = "", ok: tuple[int, ...] = (0,)) -> str:
        done = subprocess.run(["/usr/bin/sandbox-exec", *params, "-p", profile, sys.executable, "-B", *args],
                              input=stdin, capture_output=True, text=True, cwd=ROOT)
        if done.returncode not in ok:
            raise AssertionError((args, done.returncode, done.stderr[-800:]))
        return done.stdout
    return run


def check() -> dict:
    with tempfile.TemporaryDirectory() as tmp, socket.create_server(("127.0.0.1", 0)) as server:
        folder = Path(tmp).resolve()
        research, reviewer, paper, inbox = (folder / name for name in ("research", "reviewer", "paper", "inbox"))
        for path in (research, paper, inbox):
            path.mkdir()
        _, _, sha = pilot.seal_holdout(folder)  # The reviewer seals the holdout before research starts.
        vault, sealed = reviewer / "vault.sqlite3", reviewer / "holdout" / f"{pilot.SNAPSHOT}.json"
        ledger, book, frozen = research / "ledger.sqlite3", paper / "book.sqlite3", folder / "candidate.json"
        as_research = role([reviewer, paper], [])
        as_reviewer = role([], [research, paper])
        as_paper = role([reviewer / "holdout"], [reviewer, research])

        def probe(run, read, write) -> dict:
            job = {"read": [str(p) for p in read], "write": [str(p) for p in write], "port": server.getsockname()[1]}
            return json.loads(run("-c", PROBE, stdin=json.dumps(job)))

        as_research("research.py", "--db", str(ledger), "cycle", "examples/t0-plan.json")
        frozen.write_text(as_research("research.py", "--db", str(ledger), "freeze", "demo-t0-gap-100"), encoding="utf-8")
        roles = {"research": probe(as_research, [vault, sealed], [reviewer / "x", paper / "x"])}

        bound = [str(frozen), "--sha", sha, "--scope", pilot.SCOPE]
        token = as_reviewer("-m", "quantlab.final", "--vault", str(vault), "authorize", *bound, "--reviewer", "check-roles")
        verdict = json.loads(as_reviewer(
            "-m", "quantlab.final", "--vault", str(vault), "review", *bound, "--holdout", str(sealed.parent),
            "--snapshot", pilot.SNAPSHOT, "--from", "2022-01-01", "--to", "2022-12-31", stdin=token))
        roles["reviewer"] = probe(as_reviewer, [], [ledger, paper / "x"])

        def operator(*args: str) -> dict:
            return json.loads(as_paper("-m", "quantlab.paper", "--book", str(book), *args, ok=(0, 3)))

        operator("start", str(frozen), "--vault", str(vault))
        feed, ticks = pilot.feed(), []
        for first, last, before in ((0, 5, None), (5, 8, "pause"), (8, len(feed), "resume")):
            if before:
                operator(before, f"check-roles {before}")
            for row in feed[first:last]:  # The feed drops one file per day.
                (inbox / f"{row['day']}.json").write_text(json.dumps(row), encoding="utf-8")
            ticks.append(operator("tick", str(inbox)))
        roles["paper"] = probe(as_paper, [sealed], [vault, ledger])

        expected = {"research": ([True, True], [True, True]), "reviewer": ([], [True, True]), "paper": ([True], [True, True])}
        for name, (read, write) in expected.items():
            if roles[name] != {"read_denied": read, "write_denied": write, "network_denied": True}:
                raise AssertionError((name, roles[name]))
        with tempfile.TemporaryDirectory() as single:
            together = pilot.run(Path(single))
        final = ticks[-1]
        same = ("events", "settled", "pending", "fills", "cash", "shares", "residual", "increment", "paused")
        if (verdict["verdict"], verdict["candidate_sha256"]) != ("PASS", together["candidate"]["candidate_sha256"]) \
                or any(final[k] != together["paper"][k] for k in same) or "paused" not in ticks[1]["alerts"]:
            raise AssertionError((verdict["verdict"], ticks))
        return {"synthetic": True, "roles": roles, "verdict": verdict["verdict"],
                "ticks": [{k: t[k] for k in ("accepted", "settled", "pending", "alerts")} for t in ticks],
                "paper": {k: final[k] for k in same}, "matches_single_process": True}


if __name__ == "__main__":
    print(json.dumps(check()))
