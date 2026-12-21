import json
from pathlib import Path
import tempfile
import unittest

from apps.scoreboard import sync
from apps.resolver.events import prepare


class TestEventKit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "original.ndjson"
        self.output = self.root / "show.ndjson"
        self.cfg = sync.read(sync.EXAMPLE)
        self.events = []
        self.add("contest", id="cup", name="Cup", duration="2:00:00", scoreboard_freeze_duration="1:00:00")
        self.add("state", started="2024-02-01T00:00:00Z", ended="2024-02-01T02:00:00Z")
        self.add("groups", id="g", name="Regular")
        self.add("groups", id="h", name="Staff", hidden=True)
        self.add("problems", id="1", label="A", statement=[{"href": "private"}])
        self.add("judgement-types", id="WA", solved=False, penalty=True)
        self.add("judgement-types", id="AC", solved=True, penalty=False)
        self.add("judgement-types", id="CE", solved=False, penalty=False)
        self.add("teams", id="a", name="Alpha", group_ids=["g"])
        self.add("teams", id="b", name="Beta")
        self.add("teams", id="s", name="★Star")
        self.add("teams", id="t", name="exteam")
        self.add("teams", id="x", name="private", group_ids=["h"])
        self.add("awards", id="gold-medal", team_ids=["s"])
        self.add("persons", id="private")
        self.submit("1", "s", "0:01:00", "AC")
        self.submit("2", "a", "0:10:59", "WA")
        self.submit("3", "a", "0:11:00", "CE")
        self.submit("4", "a", "1:00:00", "AC")
        self.submit("5", "b", "1:20:59.999", "AC")
        self.submit("6", "b", "2:00:00", "AC")

    def add(self, kind, **data):
        self.events.append(dict(type=kind, data=data))

    def submit(self, sid, tid, when, verdict):
        self.add("submissions", id=sid, team_id=tid, problem_id="1", contest_time=when,
                 files=[{"href": "private"}])
        self.add("judgements", id=sid, submission_id=sid, judgement_type_id=verdict)

    def run_feed(self, **options):
        raw = "".join(json.dumps(e) + "\n" for e in self.events)
        self.source.write_text(raw, "utf-8")
        result = prepare(self.source, self.cfg, options, self.root)
        self.assertEqual(raw, self.source.read_text("utf-8"))
        return result

    def test_scoring_ties_freeze_and_sanitized_replay(self):
        options = dict(rank_count=1, medals={"gold": 1, "silver": 0, "bronze": 0})
        result = self.run_feed(**options)
        self.assertEqual(result["blocking"], [])
        self.assertEqual((result["submissions"], result["frozen"]), (4, 2))
        self.assertEqual([(t["id"], t["solved"], t["penalty"], t["rank"], t["medal"])
                          for t in result["teams"]], [("a", 1, 80, 1, "gold"), ("b", 1, 80, 1, "gold")])
        self.assertEqual({a["id"]: a["team_ids"] for a in result["awards"]},
                         {"gold-medal": ["a", "b"], "rank-1": ["a", "b"], "first-to-solve-1": ["a"]})
        self.assertTrue(any("打星" in w for w in result["warnings"]))
        raw = self.output.read_text("utf-8")
        for forbidden in ["private", "files", "persons", "finalized", "★Star"]:
            self.assertNotIn(forbidden, raw)
        second = prepare(self.output, self.cfg, options, self.root / "again")
        self.assertEqual(result["teams"], second["teams"])
        self.assertEqual(result["awards"], second["awards"])

    def test_scope_and_manual_awards(self):
        custom = [dict(id="special", citation="优胜奖", team_ids=["a"])]
        for scope in ("A1", "g"):
            result = self.run_feed(scope=scope, fts=False, custom=custom)
            self.assertEqual([t["id"] for t in result["teams"]], ["a"])
            self.assertIn(custom[0], result["awards"])
            self.assertFalse(any("first-to-solve" in a["id"] for a in result["awards"]))
        result = self.run_feed(scope="all", rank_count=3)
        self.assertEqual(result["teams"][0]["id"], "s")
        self.assertIsNone(result["teams"][0]["rank"])
        self.assertFalse(any("s" in a["team_ids"] for a in result["awards"]))
        custom[0]["team_ids"] = ["s"]
        with self.assertRaises(ValueError):
            self.run_feed(scope="all", custom=custom)

    def test_rejudge_and_deletion(self):
        self.add("judgements", id="2", submission_id="2", judgement_type_id="AC")
        self.events.append(dict(type="judgements", id="5", data=None))
        result = self.run_feed()
        self.assertEqual(result["teams"][0]["penalty"], 10)
        self.assertTrue(result["blocking"])
        self.assertFalse(self.output.exists())

    def test_finalized_requires_real_timestamp(self):
        self.add("state", ended="2024-02-01T02:00:00Z", finalized=True)
        with self.assertRaises(ValueError):
            self.run_feed()
        self.assertFalse(self.output.exists())
        self.events[-1]["data"]["finalized"] = "2024-02-01T02:15:00Z"
        self.assertTrue(self.run_feed()["finalized"])
        self.assertIn("2024-02-01T02:15:00Z", self.output.read_text("utf-8"))

    def test_test_contest_blocks_export(self):
        self.events[0]["data"]["id"] = "test"
        self.assertTrue(self.run_feed()["blocking"])
        self.assertFalse(self.output.exists())

    def test_reject_invalid_feed_without_echoing_contents(self):
        self.submit("9", "private", "0:20:00", "AC")
        with self.assertRaises(ValueError) as exc:
            self.run_feed()
        self.assertNotIn("private", str(exc.exception))
        self.assertFalse(self.output.exists())

    def test_source_cannot_be_output(self):
        self.output.write_text("private", "utf-8")
        with self.assertRaises(ValueError):
            prepare(self.output, self.cfg, {}, self.root)
        self.assertEqual(self.output.read_text("utf-8"), "private")
