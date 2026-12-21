import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

from apps.desk.server import Desk
from apps.desk.source import settings
from apps.scoreboard import sync


class SetupTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.cfg = sync.read(sync.EXAMPLE)
        self.desk = Desk(self.root, self.root / "demo", self.cfg, self.root, False, "http://localhost/")
        self.desk.preview = SimpleNamespace(data=self.desk.out)
        self.addCleanup(self.desk.source.close)
        self.data = dict(address="192.0.2.1:8080/judge/api/v4/", exclude_contests=["test"], star_ids=["A3"], queue=False)
        self.samples = sync.mock_data(int(time.time()))

    def get(self, path):
        if not path:
            return [v[0] for v in self.samples.values()]
        _, cid, endpoint = path.split("/")
        data = self.samples[cid][1]
        return data["scoreboard"]["state"] if endpoint == "state" else data[endpoint]

    def test_address_and_anonymous_access(self):
        for address in ("", "file:///tmp", "https://user:secret@x", "http://x?token", "x#secret",
                        "http://x:0", "x:99999", "https://judge.example.org"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                settings(self.cfg, dict(self.data, address=address))
        cfg = settings(self.cfg, self.data)
        self.assertEqual(cfg["base_url"], "http://192.0.2.1:8080/judge")
        self.assertEqual(self.cfg["exclude_contests"], ["demo"])
        self.assertFalse(cfg["queue"]["enabled"])

    def test_discovery_and_export_do_not_start_polling(self):
        with patch.object(sync, "api_reader", return_value=self.get):
            result = self.desk.setup("probe", self.data)
        self.assertEqual(result["total"], 3)
        self.assertEqual([c["id"] for c in result["contests"]], ["reg", "pro"])
        self.assertIn("打星组 (A3)", result["contests"][0]["groups"])
        self.assertEqual(self.desk.setup("export", self.data)["brand"], self.cfg["brand"])
        self.assertFalse(self.desk.live)
        self.assertFalse(self.desk.source.path.exists())

    def test_live_switch_revokes_demo_and_rejects_second_writer(self):
        keys = [urlsplit(r["link"]).fragment for r in self.desk.rooms.handle("rooms", {})["rooms"]]
        with patch.object(sync, "api_reader", return_value=self.get):
            status = self.desk.setup("connect", self.data)
        self.assertTrue(status["local_sync"] and status["healthy"])
        self.assertTrue(self.desk.ceremony.live)
        self.assertEqual(self.desk.out, self.desk.preview.data)
        self.assertEqual(self.desk.out, self.desk.rooms.out)
        self.assertNotIn(self.desk.out, self.desk.source.path.parents)
        self.assertEqual([c["id"] for c in status["contests"]], ["reg", "pro"])
        for i, key in enumerate(keys):
            with self.assertRaises(PermissionError):
                self.desk.rooms.poll(key.encode(), dict(id=f"room{i+1}"))
        with self.assertRaises(ValueError):
            self.desk.setup("connect", self.data)

    def test_failed_first_sync_never_publishes_partial_data(self):
        def partial(cfg, out):
            sync.atomic_write(out / "index.json", {"mock": False, "contests": []})
            return False
        before = self.desk.preview.data
        with patch.object(sync, "run", side_effect=partial), self.assertRaises(ValueError):
            self.desk.handle("connect", json.dumps(self.data).encode())
        self.assertFalse(self.desk.live)
        self.assertEqual(before, self.desk.rooms.out)
        self.assertEqual(before, self.desk.preview.data)
        self.assertIsNone(self.desk.source.thread)
