import csv
from io import BytesIO, StringIO
import re
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile


MEDALS = {"gold": "金牌", "silver": "银牌", "bronze": "铜牌", None: ""}
INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
DANGEROUS = re.compile(r"^[\s\ufeff\u200b-\u200f]*[=+\-@＝＋－＠\t\r\n]")


def _tables(report, stars):
    groups = {g["id"]: g["name"] for g in report["groups"]}
    teams = {t["id"]: t for t in report["teams"] if not t["star"]}
    info = ("队伍 ID", "队名", "所属组别", "解题数", "罚时（分钟）")

    def details(t):
        labels = "、".join(dict.fromkeys(groups[g] for g in t["groups"]))
        return t["id"], t["name"], labels, t["solved"], t["penalty"]

    official = [("名次", *info, "奖牌")]
    medals = [("奖牌", "名次", *info)]
    for t in teams.values():
        medal = MEDALS[t["medal"]]
        official.append((t["rank"], *details(t), medal))
        if medal:
            medals.append((medal, t["rank"], *details(t)))

    by_group = [("组别 ID", "组别", "组内名次", *info)]
    for gid, label in groups.items():
        previous = None
        members = (t for t in teams.values() if gid in t["groups"])
        for position, t in enumerate(members, 1):
            score = t["solved"], t["penalty"]
            if score != previous:
                rank = position
                previous = score
            by_group.append((gid, label, rank, *details(t)))

    starred = [("标记", *info)]
    starred.extend(("*", *details(t)) for t in stars)
    first = [("题目 ID", "题号", *info)]
    awards = [("奖项 ID", "奖项名称", *info)]
    for a in report["awards"]:
        key, title = a["id"], a["citation"]
        for tid in a["team_ids"]:
            team = details(teams[tid])
            awards.append((key, title, *team))
            if key.startswith("first-to-solve-"):
                first.append((key.removeprefix("first-to-solve-"),
                              title.removeprefix("First to solve problem "), *team))
    return {
        "official": ("正式队排名", official),
        "groups": ("分组排名", by_group),
        "stars": ("打星队", starred),
        "medals": ("奖牌名单", medals),
        "first": ("一血名单", first),
        "awards": ("全部奖项", awards),
    }


def _csv_cell(value):
    text = INVALID.sub("", str(value))
    return "'" + text if DANGEROUS.match(text) else text


def render(report, stars, reasons, fmt, table="official"):
    tables = _tables(report, stars)
    if fmt not in ("csv", "xlsx") or table not in tables:
        raise ValueError("未知导出格式或表格")
    scope = report["scope"]
    label = {"official": "正式队", "all": "全部队伍"}.get(scope, f"组别 {scope}")
    status = "内部复核草稿（禁止公开）" if reasons else "最终版"
    summary = f'{status}  |  赛事 {report["contest_id"]}  |  范围 {label}  |  批次 {report["revision"][:8]}'
    if reasons:
        summary += "  |  " + "、".join(reasons)
    if fmt == "xlsx":
        return _workbook(tables.values(), summary, bool(reasons))
    name, rows = tables[table]
    output = StringIO(newline="")
    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
    writer.writerow([_csv_cell(f"{name}  |  {summary}")] + [""] * (len(rows[0]) - 1))
    writer.writerows(map(_csv_cell, row) for row in rows)
    return output.getvalue().encode("utf-8-sig")


MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE = "http://schemas.openxmlformats.org/package/2006"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml"
WIDTHS = {"队名": 34, "奖项名称": 38, "所属组别": 26, "组别": 22, "奖项 ID": 28,
          "队伍 ID": 18, "组别 ID": 18, "题目 ID": 18}


def _styles():
    colors = ("163655", "A13726", "117469", "EDF5F6")
    fills = "".join(f'<fill><patternFill patternType="solid"><fgColor rgb="FF{c}"/></patternFill></fill>'
                    for c in colors)
    formats = "".join(
        f'<xf numFmtId="0" fontId="{font}" fillId="{fill}" borderId="0" xfId="0" '
        'applyFont="1" applyFill="1" applyAlignment="1">'
        '<alignment vertical="center" wrapText="1"/></xf>'
        for font, fill in [(0, 0), (1, 2), (1, 3), (1, 4), (0, 5)])
    return f'''<styleSheet xmlns="{MAIN}">
      <fonts count="2">
        <font><sz val="11"/><color rgb="FF163655"/><name val="Microsoft YaHei"/></font>
        <font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Microsoft YaHei"/></font>
      </fonts>
      <fills count="6"><fill><patternFill patternType="none"/></fill>
        <fill><patternFill patternType="gray125"/></fill>{fills}</fills>
      <borders count="1"><border/></borders>
      <cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
      <cellXfs count="5">{formats}</cellXfs>
      <cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
    </styleSheet>'''


def _cell(ref, value, style):
    start = f'<c r="{ref}" s="{style}"'
    if isinstance(value, int):
        return f'{start}><v>{value}</v></c>'
    text = INVALID.sub("", str(value))
    if len(text.encode("utf-16-le")) > 65534:
        raise ValueError("单元格文本超出 Excel 长度限制")
    text = re.sub(r"_(?=[xX][0-9a-fA-F]{4}_)", "_x005F_", text)
    return f'{start} t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def _sheet(rows, title, draft):
    headers = rows[0]
    last = chr(64 + len(headers))
    cols = "".join(f'<col min="{i}" max="{i}" width="{WIDTHS.get(h, 14)}" customWidth="1"/>'
                   for i, h in enumerate(headers, 1))
    data = [f'<row r="1" ht="{66 if draft else 38}" customHeight="1">'
            f'{_cell("A1", title, 2 if draft else 1)}</row>']
    for number, row in enumerate(rows, 2):
        style = 3 if number == 2 else (4 if number % 2 == 0 else 0)
        cells = "".join(_cell(f"{chr(65+i)}{number}", value, style) for i, value in enumerate(row))
        data.append(f'<row r="{number}">{cells}</row>')
    return f'''<worksheet xmlns="{MAIN}">
      <sheetViews><sheetView workbookViewId="0" showGridLines="0">
        <pane ySplit="2" topLeftCell="A3" activePane="bottomLeft" state="frozen"/>
      </sheetView></sheetViews>
      <sheetFormatPr defaultRowHeight="22"/>
      <cols>{cols}</cols><sheetData>{"".join(data)}</sheetData>
      <autoFilter ref="A2:{last}{len(data)}"/>
      <mergeCells count="1"><mergeCell ref="A1:{last}1"/></mergeCells>
    </worksheet>'''


def _relationships(entries):
    refs = "".join(f'<Relationship Id="rId{i}" Type="{REL}/{kind}" Target="{target}"/>'
                   for i, (kind, target) in enumerate(entries, 1))
    return f'<Relationships xmlns="{PACKAGE}/relationships">{refs}</Relationships>'


def _workbook(tables, summary, draft):
    output = BytesIO()
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        archive.writestr("_rels/.rels", _relationships([("officeDocument", "xl/workbook.xml")]))
        archive.writestr("xl/styles.xml", _styles())
        parts = {"workbook.xml": "sheet.main", "styles.xml": "styles"}
        refs, sheets = [], []
        for i, (name, rows) in enumerate(tables, 1):
            path = f"worksheets/sheet{i}.xml"
            parts[path] = "worksheet"
            refs.append(("worksheet", path))
            sheets.append(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>')
            archive.writestr("xl/" + path, _sheet(rows, f"{name}  |  {summary}", draft))
        refs.append(("styles", "styles.xml"))
        archive.writestr("xl/_rels/workbook.xml.rels", _relationships(refs))
        archive.writestr("xl/workbook.xml", f'<workbook xmlns="{MAIN}" xmlns:r="{REL}">'
                         f'<bookViews><workbookView/></bookViews><sheets>{"".join(sheets)}</sheets></workbook>')
        overrides = "".join(f'<Override PartName="/xl/{path}" ContentType="{MIME}.{kind}+xml"/>'
                            for path, kind in parts.items())
        archive.writestr("[Content_Types].xml", f'''<Types xmlns="{PACKAGE}/content-types">
          <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
          <Default Extension="xml" ContentType="application/xml"/>{overrides}</Types>''')
    return output.getvalue()
