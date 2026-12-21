import json
import re
from collections import defaultdict
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import NamedTemporaryFile

from apps.rules import contest_rule, group_info, is_star, rank_tabs


FIELDS = {
    "contest": "id shortname cid name formal_name start_time duration scoreboard_freeze_duration scoreboard_type penalty_time",
    "judgement-types": "id name penalty solved",
    "languages": "id name",
    "problems": "id label name ordinal color rgb test_data_count time_limit",
    "groups": "id name hidden",
    "organizations": "id name formal_name country",
    "teams": "id label name display_name group_ids organization_id hidden shortname test",
    "submissions": "id team_id problem_id language_id time contest_time",
    "judgements": "id submission_id judgement_type_id start_time end_time start_contest_time end_contest_time valid rejudging",
    "awards": "id citation team_ids",
    "state": "started frozen ended thawed finalized end_of_updates",
}


def _id(value):
    if type(value) not in (str, int) or not re.fullmatch(r"[A-Za-z0-9_.-]+", str(value)):
        raise ValueError("对象 ID 无效")
    return str(value)


def _read(source):
    db = {kind: {} for kind in FIELDS}
    count = 0
    with source.open(encoding="utf-8-sig") as stream:
        for n, line in enumerate(stream, 1):
            if not line.strip():
                continue
            count += 1
            try:
                event = json.loads(line)
                kind, data = event["type"], event["data"]
                if kind == "contests":
                    kind = "contest"
                if kind not in db:
                    continue
                table = db[kind]
                if kind == "state":
                    table.clear()
                    if data is not None:
                        state = {k: data[k] for k in FIELDS[kind].split() if data.get(k)}
                        for value in state.values():
                            if datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is None:
                                raise ValueError
                        table["state"] = state
                    continue
                if isinstance(data, list):
                    table.clear()
                for row in data if isinstance(data, list) else [data]:
                    if row is None or event.get("op") == "delete":
                        key = event.get("id") if not row else row["id"]
                        table.pop(_id(key), None)
                        continue
                    key = _id(row["id"])
                    if "op" not in event and "id" in event and _id(event["id"]) != key:
                        raise ValueError
                    record = {k: row[k] for k in FIELDS[kind].split() if row.get(k) is not None}
                    for k, v in record.items():
                        if k.endswith("_ids"):
                            if not isinstance(v, list):
                                raise ValueError
                            record[k] = [_id(x) for x in v]
                        elif k == "id" or k.endswith("_id"):
                            record[k] = _id(v)
                        elif isinstance(v, (dict, list)):
                            raise ValueError
                    table.pop(key, None)
                    table[key] = record
            except (KeyError, TypeError, ValueError, AttributeError, RecursionError):
                raise ValueError(f"事件流第 {n} 行无效") from None
    if len(db["contest"]) != 1 or not db["problems"] or not db["teams"]:
        raise ValueError("需要一场比赛及其题目和队伍")
    return db, count


def _seconds(value):
    if not isinstance(value, str) or not re.fullmatch(r"-?\d+:[0-5]\d:[0-5]\d(?:\.\d+)?", value):
        raise ValueError("比赛相对时间无效")
    h, m, s = value.lstrip("-").split(":")
    total = int(h) * 3600 + int(m) * 60 + Decimal(s)
    return -total if value.startswith("-") else total


def _select(db, cfg, scope, kind, report):
    names = {g: r["name"] for g, r in db["groups"].items()}
    choices = {g: r["label"] for g, r in cfg["groups"].items()}
    choices.update(names)
    if scope not in ("official", "all") and scope not in choices:
        raise ValueError("未知组别")
    banned = {str(x).casefold() for x in cfg["exclude_teams"]}
    stars, used, rows = set(), set(), []
    for tid, t in db["teams"].items():
        keys, ids, labels = group_info(t, names, cfg)
        if any(g not in names for g in ids):
            raise ValueError("队伍引用了缺失的组别")
        if t.get("hidden") or t.get("test") or any(db["groups"][g].get("hidden") for g in ids):
            continue
        if any(str(t.get(k, "")).strip().casefold() in banned
               for k in ("id", "name", "display_name", "label", "shortname")):
            continue
        star = any(is_star(name, ids, labels, cfg, kind)
                   for name in (t["name"], t.get("display_name", "")))
        if star:
            stars.add(tid)
        groups = list(dict.fromkeys(keys + ids))
        used.update(groups)
        if scope != "all" and (star or (scope != "official" and scope not in groups)):
            continue
        rows.append(dict(id=tid, name=t["name"], groups=groups, star=star,
                         solved=0, penalty=0, ranks={}))
    report["groups"] = [dict(id=k, name=v) for k, v in choices.items() if k in used]
    report["excluded"] = len(db["teams"]) - len(rows)
    report["teams"] = rows
    if not rows:
        report["blocking"].append("筛选后没有队伍")
    if stars.intersection(t for a in db["awards"].values() if "medal" in a["id"]
                          for t in a.get("team_ids", [])):
        report["warnings"].append("原奖牌包含打星队，已按当前规则重算")
    return {t["id"]: t for t in rows}


def _score(db, contest, selected, report):
    duration = _seconds(contest["duration"])
    freeze = _seconds(contest.get("scoreboard_freeze_duration", "0:00:00"))
    penalty = contest.get("penalty_time", 20)
    if duration <= 0 or not 0 <= freeze <= duration or type(penalty) is not int or penalty < 0:
        raise ValueError("赛长、封榜时长或罚时无效")
    latest = {}
    for row in db["judgements"].values():
        if row["submission_id"] not in db["submissions"]:
            raise ValueError("判题记录引用了缺失的提交")
        if row.pop("valid", True) is True:
            if row.pop("rejudging", False):
                row.pop("judgement_type_id", None)
            latest[row["submission_id"]] = row
    attempts = []
    outside = 0
    for sid, s in db["submissions"].items():
        if s["team_id"] not in db["teams"] or s["problem_id"] not in db["problems"]:
            raise ValueError("提交引用了缺失的队伍或题目")
        if s["team_id"] not in selected:
            continue
        if s.get("language_id") and s["language_id"] not in db["languages"]:
            raise ValueError("提交引用了缺失的语言")
        seconds = _seconds(s["contest_time"])
        if not 0 <= seconds < duration:
            outside += 1
            continue
        attempts.append((seconds, sid, s))
    if outside:
        report["warnings"].append(f"已排除 {outside} 次比赛时间以外的提交")
    report["submissions"] = len(attempts)
    report["frozen"] = sum(ts >= duration - freeze for ts, _, _ in attempts)
    db["submissions"] = {}
    db["judgements"] = {}
    wrong, solved, first = defaultdict(int), set(), {}
    pending = 0
    for ts, sid, s in sorted(attempts, key=lambda a: a[0]):
        db["submissions"][sid] = s
        judgement = latest.get(sid)
        if not judgement or not judgement.get("judgement_type_id"):
            pending += 1
            continue
        db["judgements"][judgement["id"]] = judgement
        verdict = db["judgement-types"].get(judgement["judgement_type_id"])
        if not verdict or any(type(verdict.get(k)) is not bool for k in ("solved", "penalty")):
            raise ValueError("判题类型缺失或计分标记无效")
        pair = tid, pid = s["team_id"], s["problem_id"]
        if pair in solved:
            continue
        if verdict["solved"]:
            solved.add(pair)
            team = selected[tid]
            team["solved"] += 1
            team["penalty"] += int(ts // 60) + wrong[pair] * penalty
            if not team["star"]:
                first.setdefault(pid, tid)
        elif verdict["penalty"]:
            wrong[pair] += 1
    if pending:
        report["blocking"].append(f"尚有 {pending} 次提交缺少最终判定")
    return first


def _awards(db, teams, first, options, report):
    count = options.get("rank_count", 0)
    if type(count) is not int or count < 0 or type(options.get("fts", True)) is not bool:
        raise ValueError("名次或一血选项无效")
    awards = {}
    for t in teams.values():
        t.update(t.pop("ranks")["all"])
        if t["medal"]:
            color = t["medal"]
            key = color + "-medal"
            award = awards.setdefault(key, dict(id=key, citation=color.title() + " Medal", team_ids=[]))
            award["team_ids"].append(t["id"])
        if t["rank"] and t["rank"] <= count and t["solved"]:
            key = f'rank-{t["rank"]}'
            award = awards.setdefault(key, dict(id=key, citation=f'第 {t["rank"]} 名', team_ids=[]))
            award["team_ids"].append(t["id"])
    if options.get("fts", True):
        for pid, tid in first.items():
            key = "first-to-solve-" + pid
            label = db["problems"][pid]["label"]
            awards[key] = dict(id=key, citation=f"First to solve problem {label}", team_ids=[tid])
    old = {k: set(a.get("team_ids", [])) for k, a in db["awards"].items() if "medal" in k}
    new = {k: set(a["team_ids"]) for k, a in awards.items() if "medal" in k}
    if old and old != new:
        report["warnings"].append("当前奖牌与原事件流不一致，请核对名额及组别")
    custom = options.get("custom", [])
    if not isinstance(custom, list):
        raise ValueError("自定义奖项必须是列表")
    for item in custom:
        key, title, ids = _id(item["id"]), item["citation"], item["team_ids"]
        if (key in awards or re.search(r"(?i)medal|^rank-|^first-to-solve-", key)
                or not isinstance(title, str) or not title.strip()
                or not isinstance(ids, list) or not ids or any(t not in teams or teams[t]["star"] for t in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError("自定义奖项重复、使用保留名称或获奖队伍无效")
        awards[key] = dict(id=key, citation=title.strip(), team_ids=ids)
    db["awards"] = awards
    report["awards"] = list(awards.values())


def _export(db, selected, output):
    contest = next(iter(db["contest"].values()))
    contest.pop("shortname", None)
    contest.pop("cid", None)
    db["teams"] = {tid: db["teams"][tid] for tid in selected}
    refs = set()
    groups = set()
    for team in db["teams"].values():
        team.pop("shortname", None)
        team.pop("test", None)
        groups.update(team.get("group_ids", []))
        if team.get("organization_id") in db["organizations"]:
            refs.add(team["organization_id"])
        else:
            team.pop("organization_id", None)
    db["groups"] = {k: v for k, v in db["groups"].items() if k in groups}
    db["organizations"] = {k: v for k, v in db["organizations"].items() if k in refs}
    output.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile("w", encoding="utf-8", dir=output.parent, delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            token = 0
            for kind, table in db.items():
                for key, data in table.items():
                    token += 1
                    event = dict(type=kind, token=str(token), data=data)
                    if kind != "state":
                        event["id"] = key
                    stream.write(json.dumps(event, ensure_ascii=False, allow_nan=False) + "\n")
        tmp.replace(output)
    finally:
        tmp.unlink(missing_ok=True)


def star_results(source, cfg, scope):
    db, _ = _read(source)
    contest = next(iter(db["contest"].values()))
    kind = contest_rule(contest, cfg).get("kind", "custom")
    audit = dict(blocking=[], warnings=[])
    entries = _select(db, cfg, "all", kind, audit)
    stars = {k: t for k, t in entries.items() if t["star"] and
             (scope in ("official", "all") or scope in t["groups"])}
    if not stars:
        return []
    _score(db, contest, stars, audit)
    if audit["blocking"]:
        raise ValueError("打星队还有未判提交，请核实后再导出打星表或工作簿")
    return sorted(stars.values(), key=lambda t: (-t["solved"], t["penalty"], t["id"]))


def prepare(source: Path, cfg: dict, options: dict, dest: Path, presets=None) -> dict:
    """Return a local report. A blocked run creates no show file."""
    output = dest / "show.ndjson"
    if output.resolve() == source.resolve():
        raise ValueError("输出不能覆盖原始事件流")
    try:
        db, count = _read(source)
    except UnicodeError:
        raise ValueError("事件流必须使用 UTF-8 编码") from None
    try:
        contest = next(iter(db["contest"].values()))
        if presets and contest["id"] in presets:
            options = {**presets[contest["id"]], **options}
            scope = options.get("scope")
            if scope not in ("official", "all") and scope not in cfg["groups"] and scope not in db["groups"]:
                raise ValueError("方案组别在当前事件流中不存在，请核对比赛 ID 并换用正确方案")
        state = db["state"].get("state", {})
        finalized = bool(state.get("finalized"))
        report = dict(contest_id=contest["id"], events=count, finalized=finalized,
                      scope=options.get("scope", "official"), rank_count=options.get("rank_count", 0),
                      fts=options.get("fts", True), warnings=[], blocking=[])
        if contest.get("scoreboard_type", "pass-fail") != "pass-fail":
            raise ValueError("仅支持 ICPC pass-fail 计分")
        if not state.get("ended"):
            report["blocking"].append("缺少比赛结束状态")
        if finalized and state.get("ended"):
            end = datetime.fromisoformat(state["ended"].replace("Z", "+00:00"))
            final = datetime.fromisoformat(state["finalized"].replace("Z", "+00:00"))
            if final < end or final > datetime.now(final.tzinfo):
                report["blocking"].append("最终确认时间异常")
        if not finalized:
            report["warnings"].append("原事件流未标记 finalized，仅供复核和彩排")
        rule = contest_rule(contest, cfg)
        kind = rule.get("kind", "custom")
        if kind == "test":
            report["blocking"].append("测试赛不能颁奖")
        selected = _select(db, cfg, options.get("scope", "official"), kind, report)
        first = _score(db, contest, selected, report)
        medals = options.get("medals", rule.get("medals", cfg["medals"]))
        report["medals"] = medals
        rank_tabs(report["teams"], cfg, kind, {"mode": "count", **medals})
        old = {k: set(a.get("team_ids", [])) for k, a in db["awards"].items()}
        _awards(db, selected, first, options, report)
        new = {k: set(a["team_ids"]) for k, a in db["awards"].items()}
        report["changes"] = [dict(id=k, removed=sorted(old.get(k,set()) - new.get(k,set())),
                                  added=sorted(new.get(k,set()) - old.get(k,set())))
                             for k in sorted(old.keys() | new.keys()) if old.get(k) != new.get(k)]
    except (KeyError, TypeError, AttributeError, InvalidOperation, re.error):
        raise ValueError("事件流或颁奖配置字段无效") from None
    if not report["blocking"]:
        _export(db, selected, output)
    return report
