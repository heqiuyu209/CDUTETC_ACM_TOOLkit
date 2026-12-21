import csv
import io
import json
import tempfile
import unittest
from pathlib import Path

from apps.desk.plans import Plans
from apps.desk.server import Desk
from apps.resolver.sample import sample
from apps.scoreboard import sync


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.desk = Desk(root, root / "public", sync.read(sync.EXAMPLE), root, True, "http://localhost/")
        self.desk.plans = Plans(root / ".staff" / "plans")
        self.tool = self.desk.ceremony
        self.report = self.desk.handle("load", sample())
        self.request = dict(revision=self.report["revision"], format="csv", edition="final",
                            reviewed=True, confirm="practice")

    def call(self, action, **options):
        return self.desk.handle(action, json.dumps(options).encode())

    def rows(self, **changes):
        raw, fmt = self.call("results", **{**self.request, **changes})
        self.assertEqual(fmt, "csv")
        return list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))

    def test_export_without_rehearsal_and_reject_old_batch(self):
        with self.assertRaises(ValueError):
            self.rows()
        self.tool.engine = dict(differences=[])
        for invalid in [dict(reviewed=False), dict(confirm=""), dict(edition=""), dict(revision="")]:
            with self.assertRaises(ValueError):
                self.rows(**invalid)
        self.assertIn("最终版", self.rows()[0][0])
        self.assertEqual(len(self.rows()), 10)
        self.assertEqual([r[:2] for r in self.rows(table="stars")[2:]], [["*", "9"]])
        self.assertNotIn("9", [r[2] for r in self.rows(table="awards")[2:]])
        self.call("prepare", revision=self.report["revision"], rank_count=2)
        self.tool.engine = dict(differences=[])
        with self.assertRaises(ValueError):
            self.rows()
        self.assertFalse(self.desk.out.exists())

    def test_disagreements_block_final_and_label_draft(self):
        self.tool.engine = dict(differences=[dict(id="1", rank="2")])
        with self.assertRaises(ValueError):
            self.rows()
        self.assertIn("名次不一致", self.rows(edition="review")[0][0])
        for options in [dict(reference="1 1 0 0 -"), dict(scope="all")]:
            r = self.call("prepare", revision=self.tool.revision, **options)
            self.tool.engine = dict(differences=[])
            with self.assertRaises(ValueError):
                self.rows(revision=r["revision"])
            self.assertIn("禁止公开", self.rows(revision=r["revision"], edition="review")[0][0])

    def test_contest_aliases_apply_before_export(self):
        first, rest = sample().split(b"\n", 1)
        event = json.loads(first)
        event["data"].update(shortname="test", cid=42)

        def load():
            return self.desk.handle("load", json.dumps(event).encode() + b"\n" + rest)

        self.assertIn("测试赛不能颁奖", load()["blocking"])
        self.tool.cfg["contest_overrides"]["42"] = self.tool.cfg["contest_overrides"]["pro"]
        event["data"]["shortname"] = "final"
        report = load()
        self.assertEqual(report["medals"]["mode"], "count")
        exported = json.loads(self.tool.show.read_bytes().splitlines()[0])["data"]
        self.assertNotIn("shortname", exported)
        self.assertNotIn("cid", exported)

    def test_modified_input_and_show_rejected(self):
        self.tool.engine = dict(differences=[])
        for file in (self.tool.source, self.tool.show):
            old = file.read_bytes()
            file.write_bytes(old + b"\n")
            with self.assertRaises(ValueError):
                self.rows()
            file.write_bytes(old)

    def test_restore_reuses_rules_without_winners_or_credentials(self):
        self.call("prepare", revision=self.tool.revision, scope="A1", rank_count=2, fts=False,
                  custom=[dict(id="extra", citation="特别奖", team_ids=["2"])], reference="2 2 0 0 -")
        meta = self.call("save-plan", name="决赛", contest="practice", board_url="http://localhost:8101")
        opts = self.desk.plans.options(meta["id"])
        self.assertEqual(set(opts["awards"]["practice"]), {"scope", "rank_count", "fts", "medals"})
        self.call("restore-plan", id=meta["id"])
        self.assertIsNone(self.desk.ceremony.revision)
        report = self.desk.handle("load", sample())
        self.assertEqual((report["scope"], report["rank_count"], report["fts"]), ("A1", 2, False))
        self.assertIsNone(report["mismatch"])
        self.assertNotIn("extra", {a["id"] for a in report["awards"]})
        self.assertEqual(self.desk.status()["selected"], "practice")
        self.desk.ceremony.cfg["brand"]["token"] = "private"
        with self.assertRaises(ValueError):
            self.call("save-plan", name="bad")
        with self.assertRaises(ValueError):
            self.call("restore-plan", id=meta["id"])
        self.assertEqual(self.desk.ceremony.revision, report["revision"])

    def test_pending_star_only_blocks_tables_including_stars(self):
        raw = sample().splitlines()
        del raw[-2]
        r = self.desk.handle("load", b"\n".join(raw))
        self.assertFalse(r["blocking"])
        self.tool.engine = dict(differences=[])
        self.assertEqual(len(self.rows(revision=r["revision"])), 10)
        for opts in (dict(format="xlsx"), dict(table="stars")):
            with self.assertRaisesRegex(ValueError, "打星"):
                self.rows(revision=r["revision"], **opts)

    def test_blocked_source_has_no_download(self):
        raw = [line for line in sample().splitlines() if not (
            json.loads(line)["type"] == "judgements" and json.loads(line)["data"]["id"] == "10")]
        r = self.desk.handle("load", b"\n".join(raw))
        self.assertTrue(r["blocking"])
        for edition in ["review", "final"]:
            with self.assertRaises(ValueError):
                self.rows(revision=r["revision"], edition=edition)
