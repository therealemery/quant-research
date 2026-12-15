from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from functools import partial

from quantlab import external

# The sandbox needs macOS and is exercised by integrations/check_isolation.py.
call = partial(external.call, sandbox=False)

ECHO = """
import json, os, sys
job = json.load(sys.stdin)
print(json.dumps({"schema": "echo-v1", "rows": len(job["rows"]), "env": sorted(os.environ),
                  "cwd": os.getcwd(), "isolated": sys.flags.isolated}))
"""


class ExternalTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def script(self, body):
        path = self.folder / "adapter.py"
        path.write_text(body)
        return path

    def test_job_on_stdin_with_scrubbed_environment(self):
        result = call(sys.executable, self.script(ECHO), {"rows": [1, 2]}, schema="echo-v1")
        self.assertEqual((result["rows"], result["isolated"]), (2, 1))
        self.assertEqual(set(result["env"]) - {"__CF_USER_TEXT_ENCODING"}, {"HOME", "LANG", "TMPDIR"})
        self.assertNotEqual(Path(result["cwd"]).resolve(), Path.cwd().resolve())
        self.assertFalse(Path(result["cwd"]).exists())

    def test_missing_dependency_timeout_and_crash_fail_explicitly(self):
        with self.assertRaisesRegex(RuntimeError, "missing"):
            call(self.folder / "no-such-python", self.script(ECHO), {}, schema="echo-v1")
        with self.assertRaisesRegex(RuntimeError, "missing"):
            call(sys.executable, self.folder / "no-such-adapter.py", {}, schema="echo-v1")
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            call(sys.executable, self.script("import time\ntime.sleep(30)"), {}, schema="echo-v1",
                 timeout=0.5)
        with self.assertRaisesRegex(RuntimeError, r"failed \(3\).*no module"):
            call(sys.executable, self.script("import sys\nsys.stderr.write('no module qlib')\nsys.exit(3)"),
                 {}, schema="echo-v1")

    def test_malformed_response_is_rejected(self):
        for raw in ("not json", "[1]", '{"schema": "other-v1"}', '{"schema": "echo-v1", "q": NaN}',
                    '{"schema": "echo-v1", "schema": "echo-v1"}', ""):
            with self.subTest(raw=raw), self.assertRaisesRegex(ValueError, "Malformed"):
                call(sys.executable, self.script(f"print({raw!r})"), {}, schema="echo-v1")
        with self.assertRaises(ValueError):
            call(sys.executable, self.script(ECHO), {"rows": [float("nan")]}, schema="echo-v1")
