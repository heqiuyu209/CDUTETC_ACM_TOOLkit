import contextlib
import io
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import patch

from apps.scoreboard import sync
from apps.resolver.launcher import compare_engine, compare_reference
from apps.desk.server import Desk, Local
from apps.resolver.sample import sample


class DeskTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.out = self.root / "public"
        cfg = sync.read(sync.EXAMPLE)
        with contextlib.redirect_stdout(io.StringIO()):
            sync.run(cfg, self.out, mock=True)
        self.desk = Desk(self.root, self.out, cfg, self.root, False, "http://127.0.0.1/")
        self.tool = self.desk.ceremony

    def test_loopback_fence(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Local)
        server.desk = self.desk
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        local = f"127.0.0.1:{server.server_port}"

        def request(path, method="POST", **extra):
            headers = {"Host": local, "Origin": "http://" + local, "X-Desk": self.desk.token,
                       "Content-Type": "application/json", **extra}
            conn = HTTPConnection(local, timeout=3)
            try:
                conn.request(method, path, body=b"{}", headers=headers)
                response = conn.getresponse()
                self.assertNotIn(self.desk.token.encode(), response.read())
                return response.status
            finally:
                conn.close()

        self.assertEqual(200, request("/api/status"))
        self.assertEqual(403, request("/api/status", Origin="https://example.org"))
        self.assertEqual(403, request("/api/status", Host="example.org"))
        self.assertEqual(403, request("/api/status", **{"X-Desk": "wrong"}))
        self.assertEqual(400, request("/api/load"))
        self.assertEqual(200, request("/", "GET"))
        for path in ("/original.ndjson", "/api/status", "/.staff/balloons.json", "/config.json", "/../sync.py"):
            self.assertEqual(404, request(path, "GET"))

    def test_multi_screen_update_and_retire(self):
        item = dict(key="main", mode="rotate", rotation=["clock", "queue"], seconds=10, contest="reg",
                    announcement="Ready", password="never", teams=["secret"])
        self.desk.screen(item)
        self.desk.screen(dict(item, key="second", contest="pro"))
        self.assertEqual(2, len(self.desk.read_screens()))
        value = self.desk.control.read_text(encoding="utf8")
        self.assertNotIn("never", value)
        self.assertNotIn("secret", value)
        for invalid in [dict(announcement="x"*301), dict(mode="resolver"), dict(key="../test"),
                        dict(rotation=["private"]), dict(contest="missing"), dict(seconds=-1)]:
            with self.assertRaises(ValueError):
                self.desk.screen({**item, **invalid})
        self.assertEqual(["second"], list(self.desk.screen(dict(key="main", remove=True))))

    def test_delivery_only_for_public_solved_cells(self):
        data = dict(contest="reg")
        rows = self.desk.balloons(data)
        board = sync.read(self.out / "contests/reg.json")
        self.assertEqual(len(rows), sum(c["solved"] for t in board["teams"] for c in t["cells"].values()))
        self.assertTrue(any(r["star"] for r in rows))
        data.update(key=rows[0]["key"], done=True)
        for _ in range(2):
            self.assertEqual(1, sum(t["done"] for t in self.desk.balloons(data)))
        self.assertFalse(any(t["done"] for t in self.desk.balloons(dict(data, done=False))))
        with self.assertRaises(ValueError):
            self.desk.balloons(dict(data, contest="pro"))
        self.assertNotIn(self.out, self.desk.ledger.parents)

    def test_private_revision_and_reference(self):
        before = {p: p.read_bytes() for p in self.out.rglob("*.json")}
        r = self.tool.prepare({}, sample())
        self.assertEqual((8, 1, 18, 3), (len(r["teams"]), r["excluded"], r["submissions"], r["frozen"]))
        self.assertFalse(r["formal"])
        reference = "\n".join(f'{t["id"]}\t{t["rank"]}\t{t["solved"]}\t{t["penalty"]}\t{t["medal"] or "-"}'
                              for t in r["teams"])
        self.assertEqual([], compare_reference(r["teams"], reference))
        with self.assertRaises(ValueError):
            compare_reference(r["teams"], reference + "\n" + reference)
        self.tool.live = True
        r2 = self.tool.prepare(dict(revision=r["revision"], reference=reference + "\n99 1 1 1 -"))
        self.assertEqual(["99"], r2["mismatch"])
        self.assertFalse(r2["formal"])
        with self.assertRaises(ValueError):
            self.tool.action("verify", r)
        self.tool.show.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "副本"):
            self.tool.action("awards", r2)
        self.assertEqual(before, {p: p.read_bytes() for p in self.out.rglob("*.json")})

    def test_engine_audits_awards_and_scores(self):
        r = self.tool.prepare({}, sample())
        folder = self.tool.folder
        awards = "".join(a["id"] + "\t" + ",".join(a["team_ids"]) + "\n" for a in r["awards"])
        scores = "".join(f'{t["id"]}\t{t["solved"]}\t{60000*t["penalty"]}\t{t["rank"]}\n' for t in r["teams"])
        (folder / "awards.tsv").write_text(awards)
        (folder / "engine.tsv").write_text(f'42\t{len(r["awards"])}\n' + scores)
        self.assertEqual([], compare_engine(folder, r)["differences"])
        r["teams"][0]["rank"] = 99
        self.assertEqual(1, len(compare_engine(folder, r)["differences"]))
        r["teams"][0]["solved"] += 1
        with self.assertRaisesRegex(ValueError, "计分"):
            compare_engine(folder, r)
        (folder / "awards.tsv").write_text("")
        with self.assertRaisesRegex(ValueError, "获奖"):
            compare_engine(folder, r)

    @patch("apps.resolver.launcher.subprocess.Popen")
    def test_presentation_gate_and_fixed_command(self, launch):
        launch.return_value.wait.side_effect = TimeoutExpired("java", 1)
        launch.return_value.poll.return_value = None
        self.tool.live = True
        self.tool.java = "java"
        with patch.object(self.tool, "ready", return_value=True):
            rep = self.tool.prepare({}, sample())
            body = dict(revision=rep["revision"], display=2, reviewed=True, confirm="practice", executable="ignored")
            with self.assertRaises(ValueError):
                self.tool.action("present", body)
            self.tool.engine = dict(differences=[{"id": "a"}])
            with self.assertRaises(ValueError):
                self.tool.action("present", body)
            self.tool.engine["differences"] = []
            for invalid in (dict(reviewed=False), dict(confirm="other"), dict(display=0), dict(display="2 && ignored")):
                with self.assertRaises(ValueError):
                    self.tool.action("present", {**body, **invalid})
            launch.assert_not_called()
            self.tool.action("present", body)
            command = launch.call_args.args[0]
            self.assertEqual(["--display", "2"], command[-2:])
            self.assertNotIn("--test", command)
            self.assertNotIn("ignored", command)
            with self.assertRaises(ValueError):
                self.tool.action("present", body)

    @patch("apps.resolver.launcher.subprocess.Popen")
    def test_incomplete_final_or_stars_only_rehearsal(self, launch):
        launch.return_value.wait.side_effect = TimeoutExpired("java", 1)
        launch.return_value.poll.return_value = 0
        self.tool.live = True
        events = [json.loads(x) for x in sample().splitlines()]
        del events[-1]["data"]["finalized"]
        incomplete = "\n".join(map(json.dumps, events)).encode()
        with patch.object(self.tool, "ready", return_value=True):
            for opts, raw in [({}, incomplete), ({"scope": "all"}, sample())]:
                rep = self.tool.prepare(opts, raw)
                self.assertFalse(rep["formal"])
                self.tool.engine = dict(differences=[])
                with self.assertRaises(ValueError):
                    self.tool.action("present", dict(rep, reviewed=True, confirm="practice"))
                self.tool.action("rehearse", rep)
                self.assertIn("--test", launch.call_args.args[0])

    def test_invalid_judgement_blocks(self):
        events = [json.loads(x) for x in sample().splitlines()]
        next(x for x in events if x["type"] == "judgements")["data"]["valid"] = False
        rep = self.tool.prepare({}, "\n".join(map(json.dumps, events)).encode())
        self.assertTrue(rep["blocking"])
        self.assertFalse(self.tool.show.exists())
