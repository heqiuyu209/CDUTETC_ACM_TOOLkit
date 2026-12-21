import contextlib
from io import StringIO
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from apps.scoreboard import sync
from tools.pages import build


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "live"
        self.cfg = sync.read(sync.EXAMPLE)
        self.samples = sync.mock_data(int(time.time()))
        self.selected = list(self.samples)
        reader = patch("apps.scoreboard.sync.api_reader", return_value=self.get)
        reader.start()
        self.addCleanup(reader.stop)

    def get(self, path):
        if not path:
            return [self.samples[key][0] for key in self.selected]
        _, cid, name = path.split("/")
        source = self.samples[cid][1]
        return source["scoreboard"]["state"] if name == "state" else source[name]

    def publish(self):
        self.assertTrue(sync.run(self.cfg, self.out))

    def test_health_age(self):
        self.publish()
        self.assertTrue(sync.healthy(self.out))
        with patch("apps.scoreboard.sync.time.time", return_value=time.time()+90):
            self.assertFalse(sync.healthy(self.out))

    def test_retired_direct_link(self):
        self.publish()
        path = self.out / "contests/reg.json"
        before = path.read_bytes()
        self.cfg["contest"] = "pro"
        self.publish()
        self.assertFalse(path.exists())
        self.assertEqual(before, next((self.out / ".retired").glob("*-reg.json")).read_bytes())
        self.assertTrue(sync.healthy(self.out))

    def test_unlisted_files_after_interruption(self):
        self.publish()
        extra = self.out / "contests/unused.json"
        extra.write_text("{}")
        other = self.out / "contests/other.txt"
        other.write_text("unrelated")
        self.publish()
        self.assertFalse(extra.exists())
        self.assertTrue(other.exists())

    def test_empty_public_list(self):
        self.publish()
        self.selected.clear()
        with self.assertLogs(level="WARNING"):
            self.assertFalse(sync.run(self.cfg, self.out))
        self.assertEqual([],sync.read(self.out/"index.json")["contests"])
        self.assertFalse(list((self.out/"contests").glob("*.json")))
        self.assertFalse(sync.healthy(self.out))

    def test_failed_discovery_preserves(self):
        self.publish()
        old = (self.out / "index.json").read_bytes()
        with patch("apps.scoreboard.sync.api_reader", return_value=lambda path:{}), self.assertRaises(ValueError):
            sync.run(self.cfg,self.out)
        self.assertEqual(old,(self.out / "index.json").read_bytes())
        self.assertTrue(sync.healthy(self.out))

    def test_offline(self):
        self.publish()
        with patch.object(sys,"argv",["sync.py","--offline","--out",str(self.out)]):
            self.assertEqual(sync.main(),0)
            self.assertEqual(sync.main(),0)
        self.assertFalse(sync.healthy(self.out))
        self.assertEqual(3,len(list((self.out/".retired").glob("*.json"))))

    def test_keep_mock_separate(self):
        self.publish()
        with self.assertRaises(ValueError):
            sync.run(self.cfg,self.out,mock=True)
        other=self.root/"demo"
        with contextlib.redirect_stdout(StringIO()):
            sync.run(self.cfg,other,mock=True)
        self.assertFalse(sync.healthy(other))
        with self.assertRaises(ValueError):
            sync.run(self.cfg,other)

    def test_disable_activity(self):
        self.cfg["activity"]=False
        self.publish()
        self.assertIs(sync.read(self.out/"index.json")["activity"],False)

    def test_pages_artifact(self):
        dest=self.root/"site"
        build(dest)
        with self.assertRaises(FileExistsError):
            build(dest)
        self.assertTrue(json.loads((dest/"data/index.json").read_bytes())["mock"])
        root = Path(sync.EXAMPLE).parent
        for directory, names in (("apps/scoreboard/web", ("index.html", "board.js", "style.css")),
                                 ("apps/display", ("screen.html", "screen.js", "screen.css"))):
            for name in names:
                self.assertEqual((root / directory / name).read_bytes(), (dest / "web" / name).read_bytes())
        self.assertFalse((dest/"apps").exists())
        self.assertEqual(14,len([p for p in dest.rglob("*") if p.is_file()]))
        self.assertFalse((dest/"config.json").exists())
        self.assertFalse((dest/"tools").exists())
