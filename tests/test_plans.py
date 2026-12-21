import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.desk.plans import Plans
from apps.desk.presentation import Presentation


class PlanTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / ".staff" / "plans"
        self.plans = Plans(self.path)
        self.live = self.session("first")
        self.options = dict(contest="demo", awards={"gold": 2})
        self.image = b"GIF89a123"
        self.key = self.live.handle("upload", self.image)["media"][0]["id"]

    def session(self, name):
        folder = self.root / name
        folder.mkdir()
        with patch("socket.gethostbyname_ex", side_effect=OSError):
            return Presentation(self.root / "public", folder)

    def test_restart_and_resume(self):
        h = self.live.handle
        h("enroll", dict(name="报告厅"))
        h("upload", b"GIF87a456")
        ids = ["room4"]
        video = dict(mode="poster", media=self.key, x=10, color="#abcdff", text="欢迎", seconds=2)
        original = h("cast", dict(ids=ids, items=[video, dict(mode="queue")]))["rooms"][-1]
        h("cast", dict(ids=ids, at=4102444800000, items=[dict(text="pending-secret")]))
        h("command", dict(ids=ids, op="notice", text="notice-secret"))
        token = self.live.rooms["room4"].token
        self.live.poll(token.encode(), dict(id="room4", error="heartbeat-secret"))
        first = self.plans.save("决赛", self.live, self.options)
        second = self.plans.save("决赛", self.live, {})
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual((first["count"], first["media"]), (4, 2))
        for file in self.path.rglob("*"):
            if file.is_file():
                for private in (token.encode(), b"-secret", b"4102444800000"):
                    self.assertNotIn(private, file.read_bytes())
        plans = Plans(self.path)
        self.assertEqual(plans.list(), [second, first])
        self.assertEqual(plans.options(first["id"]), self.options)
        fresh = self.session("second")
        prior = fresh.rooms["room1"].token
        for _ in range(5):
            fresh.handle("cast", dict(ids=["room1"], items=[{}]))
        rev = fresh.rooms["room1"].rev
        self.assertEqual(plans.load(first["id"], fresh), self.options)
        state = fresh.handle("rooms", {})
        self.assertGreater(state["rooms"][0]["rev"], rev)
        self.assertEqual(len(state["media"]), 2)
        self.assertTrue(all(r["paused"] and r["current"]["mode"] == "blank"
                            and not r["online"] and not r["at"] for r in state["rooms"]))
        self.assertEqual(state["rooms"][-1]["name"], "报告厅")
        self.assertEqual(state["rooms"][-1]["items"], original["items"])
        for key, room in ((token, "room4"), (prior, "room1")):
            with self.assertRaises(PermissionError):
                fresh.poll(key.encode(), dict(id=room))
        resumed = fresh.handle("command", dict(ids=ids, op="resume"))["rooms"][-1]
        self.assertEqual(resumed["current"], original["items"][0])
        self.assertEqual(fresh.download(fresh.rooms["room4"].token.encode(), self.key),
                         (self.image, "image/gif"))
        fresh.handle("cast", dict(ids=ids, items=[{}]))
        fresh.handle("discard", dict(media=self.key))
        plans.load(first["id"], fresh)
        self.assertEqual(fresh.preview(self.key)[0], self.image)

    def test_rejected_restore_keeps_active_session(self):
        saved = self.plans.save("场次", self.live, self.options)["id"]
        path = self.path / saved
        self.live.handle("enroll", dict(name="备用"))
        before = self.live.handle("rooms", {})

        def rejected(key, **kwargs):
            with self.assertRaises(ValueError):
                self.plans.load(key, self.live, **kwargs)
            self.assertEqual(self.live.handle("rooms", {}), before)
            self.assertEqual(self.live.preview(self.key)[0], self.image)

        rejected(saved, expected_options={})
        rejected(saved, expected_options=dict(self.options, awards={"gold": 2.0}))
        rejected("../" + saved)
        manifest = path / "plan.json"
        original = json.loads(manifest.read_bytes())
        for bad in (None, dict(original, version=2), dict(original, media={"../foo": "0"*64}),
                    dict(original, rooms=original["rooms"] * 2),
                    dict(original, rooms=[dict(id="room1", name="x", items=[{"mode": "other"}])])):
            manifest.write_text(json.dumps(bad), encoding="utf-8")
            rejected(saved)
            self.assertEqual(self.plans.list(), [])
        manifest.write_text(json.dumps(original), encoding="utf-8")
        (path / self.key).write_bytes(b"GIF89a000")
        rejected(saved)
        (path / self.key).unlink()
        rejected(saved)

    def test_failed_save_does_not_replace_a_plan(self):
        saved = self.plans.save("复赛", self.live, self.options)
        (self.live.folder / self.key).unlink()
        with self.assertRaises(ValueError):
            self.plans.save("复赛", self.live, self.options)
        self.assertEqual(self.plans.list(), [saved])
        unrelated = self.live.folder / "unrelated"
        unrelated.write_bytes(b"keep")
        self.plans.load(saved["id"], self.live)
        self.assertEqual(self.live.preview(self.key)[0], self.image)
        self.assertEqual(unrelated.read_bytes(), b"keep")
