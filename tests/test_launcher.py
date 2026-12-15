from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch
import json

from server.cli import desktop_port
from server.main import VERSION, workspace_id


class LauncherTests(TestCase):
    def connection(self, root, version=VERSION):
        client = Mock()
        response = client.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(dict(workspace=workspace_id(root), version=version))
        return client

    @patch("server.cli.HTTPConnection")
    def test_reuse_matching_workspace_only(self, connection):
        root = Path("one")
        connection.side_effect = [self.connection(root, "old"), self.connection(Path("two")),
                                  self.connection(root)]
        self.assertEqual(desktop_port(root), (8767, True))

    @patch("server.cli.HTTPConnection")
    def test_select_free_port_when_old_service_still_running(self, connection):
        root = Path("one")
        free = Mock()
        free.request.side_effect = ConnectionRefusedError()
        connection.side_effect = [self.connection(root, "old"), free, free, free]
        self.assertEqual(desktop_port(root), (8766, False))
