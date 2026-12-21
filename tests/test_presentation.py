import json
import socket
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from apps.desk.presentation import Presentation


class PresentationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "board"
        self.out.mkdir()
        with patch("socket.gethostbyname_ex", side_effect=OSError):
            self.service = Presentation(self.out, self.root)
        self.handle = self.service.handle
        self.service.start()
        self.addCleanup(self.service.close)
        state = self.handle("rooms", {})
        self.url = state["url"]
        self.tokens = [urlsplit(r["link"]).fragment for r in state["rooms"]]

    def request(self, path, token="", data=None, status=200, **headers):
        if token:
            headers["X-Room"] = token
        if data is not None:
            headers["Content-Type"] = "application/json"
        conn = HTTPConnection(urlsplit(self.url).netloc, timeout=3)
        try:
            conn.request("POST" if data is not None else "GET", path,
                         None if data is None else json.dumps(data), headers)
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.status, status, path)
            for secret in self.tokens:
                self.assertNotIn(secret.encode(), raw)
            return raw
        finally:
            conn.close()

    def test_only_screen_and_public_data_follow_live_switch(self):
        for path in ("/screen.html?room=room1", "/screen.js", "/screen.css", "/", "/board.js", "/assets/acm.webp"):
            self.assertTrue(self.request(path))
        for path in ("/config.example.json", "/tools/config.html", "/config.json", "/data/screens.json",
                     "/data/contests/", "/data/../config.json", "/api/status", "/control.html", "/room"):
            self.request(path, status=404)
        self.request("/api/command", self.tokens[0], {}, 404)
        for folder in (self.out, self.root / "live"):
            (folder / "contests").mkdir(parents=True)
            for name in ("index", "contests/reg"):
                (folder / (name + ".json")).write_text(json.dumps(folder.name), encoding="utf-8")
            self.service.out = folder
            for name in ("index", "contests/reg"):
                self.assertEqual(json.loads(self.request("/data/" + name + ".json")), folder.name)

    @patch("apps.desk.presentation.time.time", return_value=100)
    def test_room_auth_ack_offline_refresh_and_revoke(self, clock):
        self.assertEqual(len(set(self.tokens)), 3)
        key = self.tokens[0]
        body = dict(id="room1", width=1920, height=1080, ack=1, error="显示失败")
        for token in ("", self.tokens[1]):
            self.request("/room", token, body, 403)
        self.request("/room", key, body, 403, Origin="https://other.invalid")
        self.request("/room", key, body, 403, Host="other.invalid")
        self.request("/room", key, dict(body, width="large"), 400)
        self.assertFalse(self.handle("rooms", {})["rooms"][0]["online"])
        self.handle("command", dict(ids=["room1", "room1"], op="refresh"))
        state = json.loads(self.request("/room", key, body))
        self.assertEqual(state["refresh"], 1)
        self.assertEqual(state["current"]["mode"], "combo")
        room = self.handle("rooms", {})["rooms"][0]
        self.assertTrue(room["online"])
        self.assertEqual({k: room[k] for k in body}, body)
        clock.return_value += 9
        self.assertFalse(self.handle("rooms", {})["rooms"][0]["online"])
        room = self.handle("revoke", dict(ids=["room1"]))["rooms"][0]
        self.assertEqual(room["last"], 0)
        self.request("/room", key, body, 403)
        self.request("/room", urlsplit(room["link"]).fragment, body)
        self.request("/room", self.tokens[1], dict(id="room2"))

    @patch("apps.desk.presentation.time.time", return_value=100)
    def test_rotation_interruption_and_timed_switch(self, clock):
        ids = ["room1", "room2"]
        entries = [dict(mode="queue", seconds=2), dict(mode="clock", seconds=4)]
        first = self.handle("cast", dict(ids=ids, items=entries))["rooms"]
        self.assertEqual([r["current"]["mode"] for r in first], ["queue", "queue", "combo"])
        clock.return_value = 103
        room = self.handle("command", dict(ids=["room1"], op="pause"))["rooms"][0]
        self.assertTrue(room["paused"])
        self.assertGreater(room["rev"], first[0]["rev"])
        self.assertEqual(room["current"]["mode"], "clock")
        clock.return_value = 112
        for mode in ("blank", "notice"):
            rooms = self.handle("command", dict(ids=["room1"], op=mode, text="暂停比赛"))["rooms"]
            self.assertEqual(rooms[0]["current"]["mode"], mode)
            self.assertEqual(rooms[1]["current"]["mode"], "queue")
        room = self.handle("command", dict(ids=["room1"], op="resume"))["rooms"][0]
        self.assertFalse(room["paused"])
        self.assertEqual(room["current"]["mode"], "clock")
        self.handle("cast", dict(ids=ids, items=[dict(mode="stats")], at=116000))
        self.handle("command", dict(ids=["room2"], op="cancel"))
        clock.return_value = 115
        self.assertEqual(self.handle("rooms", {})["rooms"][0]["current"]["mode"], "queue")
        clock.return_value = 117
        state = json.loads(self.request("/room", self.tokens[0], dict(id="room1")))
        self.assertEqual(state["current"]["mode"], "stats")
        self.assertGreater(state["rev"], room["rev"])
        self.assertEqual(self.handle("rooms", {})["rooms"][1]["current"]["mode"], "clock")

    def test_media_lifetime_and_authorization(self):
        raw = b"GIF89a1234"
        key = self.handle("upload", raw)["media"][0]["id"]
        self.assertEqual(self.service.preview(key), (raw, "image/gif"))
        path = "/media/" + key
        ids = ["room1"]
        self.request(path, self.tokens[0], status=403)
        self.handle("command", dict(ids=ids, op="preload", media=key))
        self.assertEqual(json.loads(self.request("/room", self.tokens[0], dict(id="room1")))["preload"], key)
        self.assertEqual(self.request(path, self.tokens[0]), raw)
        self.request("/room", self.tokens[0], dict(id="room1", ready=key))
        self.assertEqual(self.handle("rooms", {})["rooms"][0]["ready"], key)
        self.request(path, self.tokens[1], status=403)
        self.request(path + "?token=" + self.tokens[0], status=403)
        with self.assertRaises(ValueError):
            self.handle("discard", dict(media=key))
        self.handle("command", dict(ids=ids, op="preload", media=""))
        poster = dict(ids=ids, items=[dict(mode="poster", media=key)])
        self.handle("cast", dict(poster, at=4102444800000))
        with self.assertRaises(ValueError):
            self.handle("discard", dict(media=key))
        room = self.handle("cast", poster)["rooms"][0]
        self.assertEqual(room["at"], 0)
        self.assertEqual(self.request(path, self.tokens[0]), raw)
        with self.assertRaises(ValueError):
            self.handle("discard", dict(media=key))
        self.handle("cast", dict(ids=ids, items=[{}]))
        self.assertEqual(self.handle("discard", dict(media=key))["media"], [])
        self.request(path, self.tokens[0], status=403)
        self.assertFalse(list(self.out.rglob("*")))

    def test_invalid_input_never_changes_part_of_a_group(self):
        rooms = self.handle("enroll", dict(name="多媒体教室"))["rooms"]
        self.assertEqual(rooms[-1]["id"], "room4")
        for bad in (dict(mode="shell"), dict(seconds=True), dict(theme="blue"), dict(text="x"*301),
                    dict(split=81), dict(speed=-1), dict(mode="poster", media="../config")):
            with self.assertRaises(ValueError):
                self.handle("cast", dict(ids=["room1", "room4"], items=[dict(mode="clock"), bad]))
        with self.assertRaises(ValueError):
            self.handle("command", dict(ids=["room1", "missing"], op="blank"))
        with self.assertRaises(ValueError):
            self.handle("upload", b"<svg></svg>")
        self.assertEqual(self.handle("rooms", {})["rooms"], rooms)

    def test_failed_rebind_keeps_receiver_running(self):
        with self.assertRaises(ValueError):
            self.handle("listen", dict(host="0.0.0.0", port=0))
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            with self.assertRaises(ValueError):
                self.handle("listen", dict(host="127.0.0.1", port=busy.getsockname()[1]))
        self.assertEqual(self.handle("rooms", {})["url"], self.url)
        self.request("/screen.html")
        self.url = self.handle("listen", dict(host="127.0.0.1", port=0))["url"]
        self.request("/room", self.tokens[0], dict(id="room1"))
