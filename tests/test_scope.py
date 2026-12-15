from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.main import create_app
from test_quant_source import fixture


class ScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        self.workspace = self.path / 'desk'
        env = patch.dict("os.environ", QUANT_DATA_ROOT=str(self.path))
        env.start()
        self.addCleanup(env.stop)

    def test_existing_seed_never_overrides_library(self):
        old = create_app(self.workspace, 'synthetic')
        manifest = old.state.data.manifest()
        fixture(self.path)
        app = create_app(self.workspace)
        client = TestClient(app)
        view = client.get('/api/overview').json()['data']
        self.assertEqual(view['source'], 'quant-data')
        self.assertEqual(view['catalog']['symbols'], 2)
        self.assertEqual(old.state.data.manifest(), manifest)
        previous = app.state.pipeline
        scope = dict(start="2024-01-03", end="2024-01-28", codes=["600000"])
        self.assertEqual(client.post('/api/scope', json=scope).status_code, 200)
        self.assertEqual(previous.data.symbol_count(), 2)
        self.assertEqual(app.state.pipeline.data.symbol_count(), 1)
        invalid = client.post('/api/scope', json=dict(scope, codes=['999999']))
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(create_app(self.workspace).state.data.codes(), ['600000.SH'])
        run = client.post('/api/runs', json={'prompt': '本地数据源是什么？'}).json()['run']
        for _ in range(100):
            if run['result']:
                break
            time.sleep(.01)
            run = app.state.store.get_run(run['id'])
        self.assertIn("quant-data/clean", run['result']['answer'])
        self.assertEqual(app.state.store.count_backtests(), 0)

    def test_missing_explicit_source_stops_instead_of_using_demo(self):
        create_app(self.workspace, 'synthetic')
        with self.assertRaises(ValueError):
            create_app(self.workspace)
