import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from apps.scoreboard import sync


class QueueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)
        self.cfg = sync.read(sync.EXAMPLE)
        self.cfg.update(queue={"enabled": True}, announcement="测试公告")
        self.now = 1700000000
        self.contest, self.src = sync.mock_data(self.now)["reg"]
        self.state = self.src["scoreboard"]["state"]
        self.state.update(frozen=None)
        self.src["state"] = self.state.copy()
        self.pid = next(p["problem_id"] for p in self.src["scoreboard"]["rows"][0]["problems"] if p["solved"])
        self.sub = dict(id="s1", team_id="101", problem_id=self.pid, contest_time="2:29:59.900",
                        files=[{"href": "private-source"}])
        self.judgement = dict(id="j1", submission_id="s1", judgement_type_id="AC", run_time="private-time")
        self.src.update(submissions=[self.sub], judgements=[self.judgement])
        self.paths = []

    def get(self, path):
        self.paths.append(path)
        if not path:
            return [self.contest]
        data = self.src[path.split("/")[-1]]
        if isinstance(data, Exception):
            raise data
        return data

    def snapshot(self, check=False):
        with patch("apps.scoreboard.sync.api_reader", return_value=self.get), patch("apps.scoreboard.sync.time.time", return_value=self.now):
            self.assertTrue(sync.run(self.cfg, self.out, check=check))
        if not check:
            return sync.read(self.out / "contests" / "reg.json")["queue"]

    def test_projection_and_delayed_freeze(self):
        self.src["submissions"].append(dict(self.sub, id="s2", contest_time="2:30:00"))
        self.src["judgements"].append(dict(self.judgement, id="j2", submission_id="s2"))
        self.assertEqual({"mode": "live", "items": [
            dict(id="s2", team_id="101", problem_id=self.pid, seconds=9000, status="FROZEN"),
            dict(id="s1", team_id="101", problem_id=self.pid, seconds=8999, status="AC")
        ]}, self.snapshot())
        index = sync.read(self.out / "index.json")
        self.assertEqual("测试公告", index["announcement"])
        self.assertNotIn("queue", index["contests"][0])
        for path in self.out.rglob("*.json"):
            self.assertNotIn("private-", path.read_text(encoding="utf8"))

    def test_thaw_requires_agreement_and_valid_time(self):
        self.sub["contest_time"] = "2:30:01"
        for state in (self.state, self.src["state"]):
            state.update(frozen=sync.iso(self.now - 300), ended=sync.iso(self.now - 30))
        self.assertEqual("FROZEN", self.snapshot()["items"][0]["status"])
        self.state["thawed"] = sync.iso(self.now - 10)
        self.assertEqual("FROZEN", self.snapshot()["items"][0]["status"])
        for value in (True, "no", sync.iso(self.now + 15), sync.iso(self.now - 500)):
            self.state["thawed"] = self.src["state"]["thawed"] = value
            self.assertEqual("FROZEN", self.snapshot()["items"][0]["status"])
        self.state["thawed"] = self.src["state"]["thawed"] = sync.iso(self.now - 10)
        self.assertEqual("AC", self.snapshot()["items"][0]["status"])

    def test_late_judgement_at_freeze(self):
        self.judgement["end_contest_time"] = "2:30:00"
        self.assertEqual("PENDING", self.snapshot()["items"][0]["status"])
        self.judgement["end_contest_time"] = "2:29:59.999"
        self.assertEqual("AC", self.snapshot()["items"][0]["status"])

    def test_ambiguous_result(self):
        for judgements in ([], [self.judgement, dict(self.judgement, judgement_type_id="WA")],
                           [self.judgement, dict(self.judgement, id="j2", judgement_type_id="WA")],
                           [self.judgement, dict(self.judgement, submission_id="s2")],
                           [dict(self.judgement, end_time=None)], [dict(self.judgement, rejudging=True)],
                           [dict(self.judgement, valid=False)], [dict(self.judgement, judgement_type_id="private-id")]):
            self.src["judgements"] = judgements
            self.assertEqual("PENDING", self.snapshot()["items"][0]["status"])
        self.src["judgements"] = [self.judgement]
        self.src["state"] = {}
        self.assertEqual("FROZEN", self.snapshot()["items"][0]["status"])

    def test_exclusions_and_invalid_submissions(self):
        self.cfg["exclude_teams"].append("102")
        self.src["teams"][2]["hidden"] = True
        self.src["submissions"].extend([
            dict(self.sub), dict(self.sub, id="s2", team_id="102"), dict(self.sub, id="s3", team_id="103"),
            dict(self.sub, id="s4", contest_time="2:90:00"), dict(self.sub, id="s5", contest_time="3:00:00"),
            dict(self.sub, id="s6", hidden=True), dict(self.sub, id="s7", problem_id="unknown"),
            dict(self.sub, id="https://private-id")])
        self.assertEqual([], self.snapshot()["items"])

    def test_fallback_and_check(self):
        self.src["submissions"] = TimeoutError("private-detail")
        self.src["judgements"] = {"error": "private-error"}
        output = io.StringIO()
        with self.assertLogs(level="WARNING") as logs, contextlib.redirect_stdout(output):
            self.snapshot(check=True)
            self.assertIn("/reg/submissions", self.paths)
            self.assertIn("/reg/judgements", self.paths)
            self.assertEqual([], list(self.out.iterdir()))
            self.assertIn("fallback", output.getvalue())
            self.assertEqual(dict(mode="fallback", items=[]), self.snapshot())
        self.assertNotIn("private-", str(logs.output) + output.getvalue())

    def test_opt_in_and_limit(self):
        self.cfg.pop("queue")
        self.assertEqual(dict(mode="disabled", items=[]), self.snapshot())
        self.assertNotIn("/reg/submissions", self.paths)
        self.assertNotIn("/reg/judgements", self.paths)
        for options in ({"enabled": "true"}, {"limit": 19}, {"limit": 201}, {"limit": 24.5}):
            self.cfg["queue"] = options
            with self.assertRaises(ValueError):
                self.snapshot()
        self.cfg["queue"] = dict(enabled=True, limit=20)
        self.src["submissions"] = [dict(self.sub, id=str(n), contest_time=f"0:00:{n:02d}") for n in range(30)]
        self.assertEqual(list(range(29, 9, -1)), [i["seconds"] for i in self.snapshot()["items"]])

    def test_mock(self):
        self.cfg.pop("queue")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(sync.run(self.cfg, self.out, mock=True))
        queues = {p.stem: json.loads(p.read_text(encoding="utf8"))["queue"]
                  for p in (self.out / "contests").glob("*.json")}
        self.assertEqual({"mock"}, {q["mode"] for q in queues.values()})
        self.assertEqual({"AC", "WA"}, {i["status"] for i in queues["test"]["items"]})
        self.assertEqual([], queues["pro"]["items"])
        self.assertIn("FROZEN", {i["status"] for i in queues["reg"]["items"]})
