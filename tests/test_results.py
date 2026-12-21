import csv
from io import BytesIO, StringIO
import unittest
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from apps.resolver.results import render


class ResultFiles(unittest.TestCase):
    def setUp(self):
        teams = [dict(id=tid, name="队 " + tid, solved=2, penalty=penalty, groups=groups,
                      rank=rank, medal=medal, star=False)
                 for tid, rank, penalty, medal, groups in [
                     ("001", 1, 10, "gold", ["x"]),
                     ("002", 2, 20, "silver", ["x", "y"]),
                     ("003", 2, 20, "silver", ["y"]),
                     ("004", 4, 30, None, ["y"])]]
        self.stars = [dict(id="s", name="打星", solved=4, penalty=0, groups=[], star=True)]
        self.report = dict(contest_id="Cup", revision="12345678abcdef", scope="all",
                           teams=[dict(self.stars[0], name="旧名称")] + teams,
                           groups=[dict(id="x", name="甲"), dict(id="y", name="乙")],
                           awards=[
                               dict(id="gold-medal", citation="Gold Medal", team_ids=["001"]),
                               dict(id="silver-medal", citation="Silver Medal", team_ids=["002", "003"]),
                               dict(id="first-to-solve-p1", citation="First to solve problem A", team_ids=["003"]),
                               dict(id="custom", citation="特别奖", team_ids=["002", "004"])])

    def read_csv(self, table, reasons=()):
        data = render(self.report, self.stars, reasons, "csv", table)
        self.assertTrue(data.startswith(b"\xef\xbb\xbf"))
        return list(csv.reader(StringIO(data.decode("utf-8-sig"), newline="")))

    def test_scope_ties_and_recipients(self):
        official = self.read_csv("official")
        self.assertIn("最终版", official[0][0])
        self.assertEqual([r[1] for r in official[2:]], ["001", "002", "003", "004"])
        groups = self.read_csv("groups")
        self.assertEqual([r[2:4] for r in groups[2:] if r[0] == "y"],
                         [["1", "002"], ["1", "003"], ["3", "004"]])
        self.assertNotIn("奖牌", groups[1])
        self.assertEqual([r[:3] for r in self.read_csv("stars")[2:]], [["*", "s", "打星"]])
        self.assertEqual([r[:3] for r in self.read_csv("medals")[2:]],
                         [["金牌", "1", "001"], ["银牌", "2", "002"], ["银牌", "2", "003"]])
        self.assertEqual([r[:3] for r in self.read_csv("first")[2:]], [["p1", "A", "003"]])
        awards = self.read_csv("awards")[2:]
        self.assertEqual(len(awards), 6)
        self.assertEqual([r[2] for r in awards if r[1] == "特别奖"], ["002", "004"])

    def test_each_draft_sheet_matches_csv(self):
        reasons = ["尚未确认", "核验未通过"]
        codes = ["official", "groups", "stars", "medals", "first", "awards"]
        with ZipFile(BytesIO(render(self.report, self.stars, reasons, "xlsx"))) as book:
            docs = {path: ET.fromstring(book.read(path)) for path in book.namelist()}
        links = {r.get("Id"): r.get("Target") for r in docs["xl/_rels/workbook.xml.rels"]}
        sheets = docs["xl/workbook.xml"].findall(".//{*}sheet")
        self.assertEqual(len(sheets), len(codes))
        for code, sheet in zip(codes, sheets):
            rel = sheet.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
            xml = docs["xl/" + links[rel]]
            rows = [["".join(c.itertext()) for c in row] for row in xml.findall(".//{*}row")]
            data = self.read_csv(code, reasons)
            for marker in [sheet.get("name"), "内部复核草稿", "12345678", *reasons]:
                self.assertIn(marker, rows[0][0])
            self.assertEqual(rows[0][0], data[0][0])
            self.assertEqual(rows[1:], data[1:])

    def test_untrusted_cells(self):
        self.report["teams"][1]["name"] = ' \ufeff\x01=1+"a",\n@B<&>'
        self.report["groups"][0]["name"] = "\t+3"
        self.report["awards"][-1].update(id="-1", citation="@x")
        row = self.read_csv("official")[2]
        self.assertEqual(row[2:4], ["' \ufeff=1+\"a\",\n@B<&>", "'\t+3"])
        self.assertEqual(self.read_csv("awards")[-1][:2], ["'-1", "'@x"])
        with ZipFile(BytesIO(render(self.report, self.stars, [], "xlsx"))) as book:
            for path in book.namelist():
                doc = ET.fromstring(book.read(path))
                self.assertIsNone(doc.find(".//{*}f"))
            sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
            self.assertIn(row[2][1:], list(sheet.itertext()))

    def test_unknown_request(self):
        with self.assertRaises(ValueError):
            render(self.report, [], [], "csv", "unknown")
        with self.assertRaises(ValueError):
            render(self.report, [], [], "xls")
