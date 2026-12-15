"""Run one reviewed adapter script in its own pinned interpreter. Job in on stdin, JSON out."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .snapshots import canonical, decode

# Third-party code gets its own interpreter tree, the script, a scratch directory and nothing else.
# No network, no home directory, no market data, no ledger. It may stat other paths, which symlinked
# interpreters need, but can neither read nor list them.
PROFILE = """
(version 1)
(deny default)
(import "dyld-support.sb")
(allow process-exec (literal (param "PY")))
(allow sysctl-read)
(allow file-read-metadata)
(allow file-read* file-map-executable
    (subpath (param "ENV"))
    (subpath (param "BASE"))
    (literal (param "SCRIPT"))
    (subpath "/System/Library")
    (subpath "/usr/lib")
    (literal "/private/etc/apache2/mime.types")
    (literal "/dev/urandom")
    (literal "/dev/null"))
(allow file-read* file-write* (subpath (param "SCRATCH")))
(allow file-write-data (literal "/dev/null"))
"""


def confine(python: Path, script: Path, scratch: Path, read: tuple[Path, ...]) -> list[str]:
    """sandbox-exec prefix. A failed sandbox must never trigger a plain retry."""
    if sys.platform != "darwin":
        raise RuntimeError("confined adapters require macOS")
    real = python.resolve()
    params = {"PY": real, "ENV": python.parent.parent.resolve(), "BASE": real.parent.parent,
              "SCRIPT": script, "SCRATCH": scratch}
    profile = PROFILE
    for number, path in enumerate(read):
        params[f"READ{number}"] = Path(path).resolve()
        profile += f'(allow file-read* (literal (param "READ{number}")))\n'
    command = ["/usr/bin/sandbox-exec"]
    for name, value in params.items():
        command += ["-D", f"{name}={value}"]
    return command + ["-p", profile]


def call(python: Path, script: Path, job: dict, *, schema: str, timeout: float = 120,
         read: tuple[Path, ...] = (), sandbox: bool = True) -> dict:
    """The trusted caller fixes every path. Never take them from a spec or a proposal."""
    python, script = Path(python), Path(script)
    if not python.is_file() or not script.is_file():
        raise RuntimeError(f"Adapter environment or script missing: {python} {script}")
    payload, script = canonical(job), script.resolve()
    with TemporaryDirectory() as scratch:
        scratch = str(Path(scratch).resolve())
        prefix = confine(python, script, Path(scratch), read) if sandbox else []
        try:
            # Symlinked venv interpreters must not be resolved, or site-packages is lost.
            result = subprocess.run(
                prefix + [str(python), "-IB", str(script)], input=payload, capture_output=True,
                timeout=timeout, cwd=scratch, close_fds=True,
                env={"HOME": scratch, "TMPDIR": scratch, "LANG": "en_US.UTF-8"})
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError(f"Adapter timed out after {timeout}s") from exc
    if result.returncode:
        raise RuntimeError(f"Adapter failed ({result.returncode}): "
                           + result.stderr.decode(errors="replace")[-800:])
    try:
        output = decode(result.stdout)
    except ValueError as exc:
        raise ValueError("Malformed adapter response") from exc
    if not isinstance(output, dict) or output.get("schema") != schema:
        raise ValueError("Malformed adapter response")
    return output
