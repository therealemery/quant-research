import unittest
from unittest.mock import patch

from quantlab.worker import isolated


class WorkerTests(unittest.TestCase):
    def test_no_fallback(self):
        with patch("quantlab.worker.sys.platform", "linux"):
            with self.assertRaisesRegex(RuntimeError, "macOS"):
                isolated("probe", {})
        with self.assertRaises(ValueError):
            isolated("arbitrary.py", {})

    def test_worker_rejects_failed_or_invalid_response(self):
        with patch("quantlab.worker.sys.platform", "darwin"), patch("subprocess.run") as run:
            run.return_value.returncode = 1
            run.return_value.stderr = b"denied"
            with self.assertRaises(RuntimeError):
                isolated("probe", {})
            run.return_value.returncode = 0
            run.return_value.stdout = b'{"score":NaN}'
            with self.assertRaises(ValueError):
                isolated("probe", {})
            self.assertNotIn("HOME", run.call_args.kwargs["env"])
            self.assertNotIn("PATH", run.call_args.kwargs["env"])
