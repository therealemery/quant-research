"""Run reviewed tasks with input on stdin and no dataset or credential directories."""
from pathlib import Path
import subprocess
import sys

from .snapshots import canonical, decode

TASKS = {"probe": """
def perform(job):
    from quantlab.account import Costs
    assert Costs().fee(100, 1000) == 602
    denied = 0
    for path in job['read']:
        try:
            with open(path, 'rb'):
                pass
        except PermissionError:
            denied += 1
    blocked = False
    try:
        with open(job['write'], 'r+b'):
            pass
    except PermissionError:
        blocked = True
    return dict(value=job['rows'][0]['value'], read_denied=denied, write_denied=blocked)
"""}

# Only the interpreter, standard library, system runtime and reviewed modules.
PROFILE = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-exec (literal (param "PY")))
(allow sysctl-read)
(allow file-read* (literal (param "ROOT")))
(allow file-read* file-map-executable
    (literal (param "PY"))
    (subpath (param "LIB"))
    (subpath (param "MODULES"))
    (subpath "/System/Library")
    (subpath "/usr/lib")
    (literal "/dev/urandom")
    (literal "/dev/null"))
"""


def isolated(task: str, job: dict, *, timeout: int = 30) -> dict:
    """No shell or user-supplied code. A failed sandbox must never trigger a plain retry."""
    if task not in TASKS:
        raise ValueError("unknown isolated task")
    if sys.platform != "darwin":
        raise RuntimeError("isolated runner requires macOS")
    python = Path(sys.executable).resolve()
    package = Path(__file__).resolve().parent
    script = ("import sys, json\nsys.path.insert(0, sys.argv[1])\n" + TASKS[task]
              + "\nprint(json.dumps(perform(json.load(sys.stdin)), allow_nan=False))")
    command = ["/usr/bin/sandbox-exec", "-D", f"PY={python}",
               "-D", f"LIB={Path(sys.base_prefix).resolve() / 'lib'}",
               "-D", f"MODULES={package}", "-D", f"ROOT={package.parent}", "-p", PROFILE,
               str(python), "-IBS", "-c", script, str(package.parent)]
    result = subprocess.run(command, input=canonical(job), capture_output=True, timeout=timeout,
                            cwd="/", env={"LANG": "en_US.UTF-8"}, close_fds=True)
    if result.returncode:
        raise RuntimeError(f"isolated task failed ({result.returncode}): " + result.stderr.decode(errors="replace")[-800:])
    output = decode(result.stdout)
    if not isinstance(output, dict):
        raise ValueError("invalid task response")
    return output
