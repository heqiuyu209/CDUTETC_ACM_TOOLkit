import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from apps.desk import preflight
from apps.desk.server import Desk
from apps.scoreboard import sync


class PreflightTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.out = root / "demo"
        cfg = sync.read(sync.EXAMPLE)
        with redirect_stdout(io.StringIO()):
            sync.run(cfg, self.out, mock=True)
        self.desk = Desk(root, self.out, cfg, root, False, "http://localhost/")
        self.index = self.out / "index.json"
        self.desk.ceremony.java = None

    def check(self, url=""):
        return {r["title"]: r for r in preflight.run(self.desk, url)}

    def test_demo_never_claims_live_or_projector(self):
        result = self.check()
        for name in ("匿名接口", "外榜公开索引", "封榜与解封", "现场投影"):
            self.assertEqual(result[name]["level"], "manual")
        self.assertEqual(result["场次 reg"]["level"], "ok")
        self.assertIn("已封榜", result["场次 reg"]["detail"])
        self.assertEqual(result["教师机回执"]["level"], "warn")
        self.assertEqual(result["Resolver"]["level"], "error")

    def test_corruption_and_missing_media(self):
        key = self.desk.rooms.handle("upload", b"GIF87atest")["media"][0]["id"]
        (self.desk.rooms.folder / key).unlink()
        self.index.write_bytes(b"{")
        self.assertFalse(self.desk.status()["healthy"])
        result = self.check()
        for name in ["本机公开索引", "投屏素材"]:
            self.assertEqual(result[name]["level"], "error")
        self.assertIn("JDK", result)

    def test_local_snapshot_freeze_must_match_index(self):
        data = sync.read(self.index)
        meta = next(m for m in data["contests"] if m["id"] == "reg")
        meta["frozen"] = not meta["frozen"]
        sync.atomic_write(self.index, data)
        self.assertEqual(self.check()["场次 reg"]["level"], "error")

    @patch("apps.desk.preflight.build_opener")
    def test_remote_freeze_mismatch_is_an_error(self, opener):
        data = sync.read(self.index)
        data["contests"].reverse()
        meta = next(m for m in data["contests"] if m["id"] == "reg")
        meta["frozen"] = not meta["frozen"]
        stream = io.BytesIO(json.dumps(data).encode())
        stream.status = 200
        opener.return_value.open.return_value = stream
        row = self.check("https://example.org/")["外榜公开索引"]
        self.assertEqual(row["level"], "error")
        self.assertIn("封榜", row["detail"])

    def test_stale_live_and_broken_anonymous_access(self):
        idx = sync.read(self.index)
        idx.update(mock=False, updated=1)
        idx["contests"][1]["stale"] = True
        sync.atomic_write(self.index, idx)
        self.desk.live = True
        with patch.object(self.desk, "handle", side_effect=TimeoutError):
            result = self.check()
        for name in ("匿名接口", "场次 reg", "本机公开索引"):
            self.assertEqual(result[name]["level"], "error")

    @patch("apps.desk.preflight.build_opener")
    def test_remote_must_match_and_never_accept_credentials(self, opener):
        def remote(data):
            stream = io.BytesIO(json.dumps(data).encode())
            stream.status = 200
            opener.return_value.open.return_value = stream
            return self.check("https://example.org/")["外榜公开索引"]["level"]
        self.assertEqual(self.check("https://user:pass@example.org")["外榜公开索引"]["level"], "error")
        opener.assert_not_called()
        data = sync.read(self.index)
        self.assertEqual(remote(data), "ok")
        self.assertEqual(remote(dict(data, updated=1)), "error")
        self.assertEqual(remote(dict(data, contests=data["contests"][:1])), "error")
