import contextlib
import gzip
import io
import json
import tempfile
import threading
import unittest
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.request import ProxyHandler, build_opener
from urllib.error import HTTPError

from apps import rules
from apps.scoreboard import sync
from apps.scoreboard.preview import Preview


class BoardTests(unittest.TestCase):
    def setUp(self):
        self.cfg = sync.read(sync.EXAMPLE)
        self.c, self.src = sync.mock_data(1700000000)["reg"]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)

    def build(self):
        return sync.build(self.c, self.src, self.cfg, 1700000000)

    def test_star_priority_and_test(self):
        for name, ids, labels in [
            ("x", ["A3"], []), ("x", [], ["校内打星"]), ("x", [], ["STAR"]),
            ("★x", [], []), ("x☆", [], []), ("*x", [], []),
            ("x（打星）", [], []), ("x[star]", [], [])
        ]:
            self.assertTrue(rules.is_star(name, ids, labels, self.cfg, "reg"))
            self.assertFalse(rules.is_star(name, ids, labels, self.cfg, "test"))
        self.assertFalse(rules.is_star("a*b", [], [], self.cfg, "reg"))
        self.cfg["star"]["team_regex"] = "["
        self.assertTrue(rules.is_star("x", ["A3"], [], self.cfg, "custom"))

    def test_map_and_group_ranks(self):
        t = self.src["teams"][4]
        t["group_ids"] = [7]
        self.src["groups"].append(dict(id=7, name="Professional"))
        b = self.build()
        by_id = {r["id"]: r for r in b["teams"]}
        self.assertEqual(["A2"], by_id[t["id"]]["groups"])
        self.assertEqual(1, by_id[t["id"]]["ranks"]["A2"]["rank"])
        self.assertEqual(4, by_id[t["id"]]["ranks"]["all"]["rank"])
        self.assertEqual("gold", by_id[t["id"]]["ranks"]["A2"]["medal"])
        self.assertNotIn("A1", by_id[t["id"]]["ranks"])

    def test_medals(self):
        teams = [dict(star=False, solved=int(i < 2)) for i in range(5)]
        teams.append(dict(star=True, solved=1))
        m = dict(mode="ratio", gold=.5, silver=.2, bronze=.3)
        self.assertEqual(rules.medal_lines(teams, m), dict(gold=1,silver=2,bronze=3))
        m["base"] = "all"
        self.assertEqual(rules.medal_lines(teams, m), dict(gold=3,silver=4,bronze=6))
        self.assertEqual(rules.medal_lines([], dict(mode="count",gold=1,silver=3,bronze=5)),
                         dict(gold=1,silver=4,bronze=9))

    def test_tie_star_boundary(self):
        teams = self.build()["teams"]
        ranks = [t["ranks"]["all"] for t in teams]
        self.assertEqual([1,None,2,2,4], [r["rank"] for r in ranks[:5]])
        self.assertEqual(["gold",None,"gold","gold","silver"],[r["medal"] for r in ranks[:5]])
        self.assertEqual([6,7,12,13],[ranks[i]["rank"] for i in (6,7,13,14)])
        self.assertEqual(["silver","bronze","bronze",None],[ranks[i]["medal"] for i in (6,7,13,14)])

    def test_before_start_and_hidden(self):
        self.src["teams"][0]["hidden"] = True
        self.src["teams"][1]["name"] = "exteam"
        self.src["problems"] = []
        self.src["scoreboard"]["rows"] = []
        b = self.build()
        self.assertEqual(22,b["count"])
        self.assertTrue(all(not t["solved"] and not t["penalty"] for t in b["teams"]))

    def test_thaw(self):
        self.assertTrue(self.build()["frozen"])
        self.src["state"] = {"thawed":"2025-01-01T00:00:00Z"}
        self.assertFalse(self.build()["frozen"])

    def test_cross_group(self):
        groups = [dict(id="A3",name="Star",sortorder=0)]
        warnings = sync.warnings_for([dict(groups=["A2"]), dict(groups=[])], groups,
                                     rules.contest_rule(self.c,self.cfg),self.cfg)
        for word in ("sortorder", "Open to all teams", "未分组"):
            self.assertIn(word, str(warnings))
        self.assertFalse(sync.warnings_for([dict(groups=["A1"])], [], {}, self.cfg))

    def test_discovery(self):
        c = dict(id="12",shortname="reg",cid=8)
        self.assertEqual("reg",rules.contest_rule(c,self.cfg)["kind"])
        self.cfg["contest"] = 8
        self.assertEqual([c], sync.discover([c,dict(id="demo",cid=8)],self.cfg))
        self.assertRegex(sync.slug_for("../test"), r"^[a-z0-9-]+$")

    def test_test_contest(self):
        self.c["id"] = "test"
        b = self.build()
        self.assertEqual(["all"], [tab["key"] for tab in b["tabs"]])
        self.assertFalse(any(t["star"] or t["ranks"]["all"]["medal"] for t in b["teams"]))

    def test_timeout_leaves_other_contest_fresh(self):
        samples = sync.mock_data(1700000000)
        def get(path):
            if not path:
                return [c for c, src in samples.values()]
            _, cid, key = path.split("/")
            if cid == "pro" and key == "scoreboard":
                raise TimeoutError()
            if key == "state":
                return samples[cid][1]["scoreboard"]["state"]
            return samples[cid][1][key]
        with patch("apps.scoreboard.sync.api_reader", return_value=get), self.assertLogs(level="ERROR"):
            self.assertFalse(sync.run(self.cfg, self.out))
        self.assertEqual(["test", "reg"], [c["id"] for c in sync.read(self.out/"index.json")["contests"]])

    def test_temporary_windows_file_lock(self):
        locked = PermissionError()
        locked.winerror = 5
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "index.json"
            sync.atomic_write(path, ["old"])
            replace = sync.os.replace
            errors = [locked, locked]

            def retry(src, dest):
                if errors:
                    raise errors.pop()
                self.assertEqual(sync.read(dest), ["old"])
                replace(src, dest)
            with patch.object(sync.os, "replace", side_effect=retry), patch.object(sync.time, "sleep"):
                sync.atomic_write(path, ["new"])
                self.assertEqual(sync.read(path), ["new"])
            with patch.object(sync.os, "replace", side_effect=locked), patch.object(sync.time, "sleep"), self.assertRaises(PermissionError):
                sync.atomic_write(path, ["unavailable"])
            self.assertEqual(sync.read(path), ["new"])
            self.assertEqual(list(path.parent.iterdir()), [path])

    def test_atomic(self):
        p = self.out / "sub" / "x.json"
        sync.atomic_write(p, ["first"])
        with patch("apps.scoreboard.sync.os.replace", side_effect=OSError), self.assertRaises(OSError):
            sync.atomic_write(p, ["second"])
        with self.assertRaises(TypeError):
            sync.atomic_write(p, [object()])
        self.assertEqual(["first"],sync.read(p))
        self.assertEqual([p],list(p.parent.iterdir()))

    def test_reject_credentials(self):
        for url in ("https://a:b@example.org", "https://example.org?token=x", "file:///a"):
            with self.assertRaises(ValueError):
                sync.api_reader({"base_url":url},False)

    def serve(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1",0),handler)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        return "http://127.0.0.1:" + str(server.server_port)

    def test_http_sync(self):
        seen = []
        payload = {"/api/v4/contests":[self.c]}
        for key,value in self.src.items():
            payload["/api/v4/contests/reg/"+key] = value

        class PublicAPI(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass

            def do_GET(self):
                seen.append((self.path,self.headers))
                data = payload.get(self.path)
                if data is None:
                    self.send_error(404)
                elif data == 502:
                    self.send_error(502)
                else:
                    self.send_response(200)
                    self.send_header("Content-Encoding","gzip")
                    self.end_headers()
                    self.wfile.write(gzip.compress(json.dumps(data).encode()))

        self.cfg["base_url"] = self.serve(PublicAPI)
        buf = io.StringIO()
        with self.assertLogs(level="WARNING"),contextlib.redirect_stdout(buf):
            self.assertTrue(sync.run(self.cfg,self.out,check=True))
        self.assertEqual(7,len(seen))
        self.assertEqual(7,buf.getvalue().count("HTTP "))
        self.assertFalse(list(self.out.iterdir()))
        for _,headers in seen:
            self.assertEqual("gzip",headers["Accept-Encoding"])
            self.assertIsNone(headers.get("Cookie"))
            self.assertIsNone(headers.get("Authorization"))
        with self.assertLogs(level="WARNING"):
            self.assertTrue(sync.run(self.cfg,self.out))
        path = self.out / "contests" / "reg.json"
        old = path.read_bytes()
        self.assertTrue(sync.read(path)["frozen"])
        self.assertNotIn(self.cfg["base_url"],(self.out/"index.json").read_text(encoding="utf8"))
        payload["/api/v4/contests/reg/teams"] = 502
        with self.assertLogs(level="ERROR"):
            self.assertFalse(sync.run(self.cfg,self.out))
        self.assertEqual(old,path.read_bytes())
        self.assertTrue(sync.read(self.out/"index.json")["contests"][0]["stale"])

    def test_preview_allowlist(self):
        url = self.serve(partial(Preview, directory=str(self.out)))
        (self.out/"apps/scoreboard/web").mkdir(parents=True)
        (self.out/"apps/scoreboard/web/index.html").write_text("ok")
        (self.out/"apps/display").mkdir()
        (self.out/"apps/display/screen.html").write_text("display")
        (self.out/"apps/desk/web").mkdir(parents=True)
        (self.out/"apps/desk/web/index.html").write_text("private")
        (self.out/"config.json").write_text("private")
        opener = build_opener(ProxyHandler({}))
        with contextlib.redirect_stderr(io.StringIO()):
            with opener.open(url+"/",timeout=3) as r:
                self.assertEqual(b"ok",r.read())
            with opener.open(url+"/screen.html?mode=clock", timeout=3) as r:
                self.assertEqual(b"display", r.read())
            for path in ("/config.json", "/raw/", "/data/../config.json", "/sync.py",
                         "/apps/desk/web/index.html", "/apps/resolver/events.py",
                         "/apps/scoreboard/web/index.html", "/apps/rules.py"):
                with self.assertRaises(HTTPError) as err:
                    opener.open(url+path,timeout=3)
                self.assertEqual(404,err.exception.code)
                err.exception.close()


if __name__ == "__main__":
    unittest.main()
