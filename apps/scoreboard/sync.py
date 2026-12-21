"""Anonymous DOMjudge v4 reader. Only explicitly selected public fields leave here."""
import argparse
import gzip
import json
import logging
import random
import os
import re
import tempfile
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from apps import ROOT
from apps.rules import contest_rule, group_info, identifiers, is_star, rank_tabs
from apps.scoreboard.submissions import instant, mock_queue, queue_options, read_queue

EXAMPLE = ROOT / "config.example.json"
ENDPOINTS = ("scoreboard", "problems", "teams", "groups", "organizations", "state")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def atomic_write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False,
                                     mode="w", encoding="utf-8") as f:
        tmp = Path(f.name)
        try:
            json.dump(value, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        tmp.chmod(0o644)
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32) or attempt == 4:
                    raise
                time.sleep(0.025 * 2**attempt)
    finally:
        tmp.unlink(missing_ok=True)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def valid_url(url):
    parts = urlsplit(url)
    return (parts.scheme in ("http", "https") and parts.hostname and parts.username is None
            and "\\" not in url and not re.search(r"\s", url))


def _validate_base_url(raw: str) -> str:
    url = raw.rstrip("/")
    if not valid_url(url) or "?" in url or "#" in url:
        raise ValueError("base_url 仅允许无凭证、无查询参数的 HTTP(S) 站点根地址")
    return url


def api_reader(cfg, check):
    url = _validate_base_url(cfg["base_url"])
    opener = build_opener(ProxyHandler({}), NoRedirect())

    def get(path):
        code = "连接失败"
        try:
            req = Request(url + "/api/v4/contests" + path,
                          headers={"Accept-Encoding": "gzip", "Accept": "application/json"})
            with opener.open(req, timeout=cfg["timeout"]) as resp:
                code = resp.status
                data = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip":
                    data = gzip.decompress(data)
                return json.loads(data)
        except HTTPError as e:
            code = e.code
            e.close()
            raise
        finally:
            if check:
                print(f"  /contests{path}  HTTP {code}")
    return get


def discover(contests, cfg):
    excluded = set(map(str, cfg["exclude_contests"]))
    lock = cfg.get("contest")
    matches = [c for c in contests if not excluded.intersection(identifiers(c))
               and (lock is None or str(lock) in identifiers(c))]
    if lock is not None and len(matches) > 1:
        raise ValueError("锁定比赛标识不唯一")
    return matches


def warnings_for(teams, groups, rule, cfg):
    warnings = []
    expected = set(rule.get("expected_groups", []))
    for g in groups:
        if str(g.get("sortorder")) == "0" and is_star(
                "", [str(g["id"])], [g["name"]], cfg, "reg"):
            warnings.append(f'{g["name"]} sortorder == 0，原生 /public 可能混排')
    unknown = sum(not t["groups"] for t in teams)
    if unknown:
        warnings.append(f"{unknown} 队未分组或未匹配映射")
    cross = sum(bool(set(t["groups"]) - expected) for t in teams) if expected else 0
    if cross:
        warnings.append(f"{cross} 队疑似跨组，请检查 Open to all teams")
    return warnings


def seconds(value):
    if not value:
        return 0
    h, m, s = str(value).split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def slug_for(cid):
    if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid) and not re.fullmatch(
            r"(?i:con|prn|aux|nul|com\d|lpt\d)", cid):
        return cid
    return "id-" + cid.encode().hex()


def build(contest, src, cfg, now):
    rule = contest_rule(contest, cfg)
    kind = rule.get("kind", "custom")
    cid = identifiers(contest)[0]
    board = src["scoreboard"]
    state = {**(board.get("state") or {}), **(src.get("state") or {})}
    frozen = bool(state.get("frozen") and not state.get("thawed"))
    names = {str(g["id"]): g["name"] for g in src["groups"]}
    hidden_groups = {str(g["id"]) for g in src["groups"] if g.get("hidden")}
    orgs = {str(o["id"]): o.get("formal_name") or o.get("name") or "" for o in src["organizations"]}
    rows = {str(r["team_id"]): r for r in board["rows"]}
    if rows and not src["teams"]:
        raise ValueError("有榜单成绩但未返回公开队伍")
    problems = [dict(id=str(p["id"]), label=p["label"], name=p.get("name", ""),
                     color=p.get("rgb") or p.get("color") or "") for p in src["problems"]]
    excluded = {str(x).casefold() for x in cfg["exclude_teams"]}
    teams = []
    for t in src["teams"]:
        tid = str(t["id"])
        if t.get("hidden") or t.get("test") or any(str(t.get(k, "")).strip().casefold() in excluded
                                  for k in ("id", "name", "display_name", "label", "shortname")):
            continue
        keys, ids, labels = group_info(t, names, cfg)
        if hidden_groups.intersection(ids):
            continue
        star = any(is_star(name, ids, labels, cfg, kind)
                   for name in (t["name"], t.get("display_name") or ""))
        row = rows.get(tid) if problems else None
        score = row["score"] if row else {"num_solved": 0, "total_time": 0}
        cells = {}
        for p in row["problems"] if row else []:
            cells[str(p["problem_id"])] = dict(
                solved=bool(p["solved"]), fb=bool(p.get("first_to_solve")),
                judged=int(p["num_judged"]), pending=int(p["num_pending"]),
                time=p.get("time"))
        teams.append(dict(id=tid, number=str(t.get("label") or tid), name=t["name"],
                          school=orgs.get(str(t.get("organization_id")), ""),
                          groups=keys, star=star, solved=int(score["num_solved"]),
                          penalty=int(score["total_time"]), cells=cells, ranks={}))
    tabs = rank_tabs(teams, cfg, kind, rule.get("medals", cfg["medals"]))
    return dict(id=cid, slug=slug_for(cid), kind=kind,
                label=rule.get("label") or contest.get("name") or cid,
                start=state.get("started") or contest.get("start_time"),
                duration=seconds(contest.get("duration")),
                freeze_duration=seconds(contest.get("scoreboard_freeze_duration")),
                frozen=frozen, ended=bool(state.get("ended")), updated=now,
                count=len(teams), teams=teams, problems=problems, tabs=tabs)


def fetch(contest, get):
    cid = identifiers(contest)[0]
    if cid in ("", ".", ".."):
        raise ValueError("比赛 ID 无效")
    src = {}
    failed = []
    for endpoint in ENDPOINTS:
        try:
            value = get("/" + quote(cid, safe="") + "/" + endpoint)
            expected = dict if endpoint in ("scoreboard", "state") else list
            if not isinstance(value, expected):
                raise ValueError("响应结构无效")
            src[endpoint] = value
        except Exception as exc:
            code = getattr(exc, "code", type(exc).__name__)
            logging.warning("%s /%s: %s", cid, endpoint, code)
            if endpoint == "state":
                src[endpoint] = {}
            elif endpoint in ("groups", "organizations") and code in (401, 403, 404, 405):
                src[endpoint] = []
            else:
                failed.append(endpoint)
    if failed:
        raise ValueError("抓取失败 " + ", ".join(failed))
    if not src["state"] and not isinstance(src["scoreboard"].get("state"), dict):
        raise ValueError("缺少公开比赛状态")
    return src


def iso(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")


def mock_data(now):
    data = {}
    colors = ["#ec484a", "#f6b52a", "#30b380", "#4190ec", "#9463de",
              "#e35da3", "#1cbac5", "#fb8430", "#98bf39", "#5264c7"]
    titles = ["Hello World", "Bridge", "Counting", "Dawn", "Echo", "Forest",
              "Geometry", "Horizon", "Island", "Journey"]
    names = ["二分答案", "★ 星轨观测站", "一遍就过", "蜀道不难", "今天不罚时", "栈顶风景",
             "无穷小分队", "随机漫步", "云端漫游者", "空格也算错", "小黄鸭调试组", "图论研究所",
             "枚举宇宙", "编译成功", "向量空间", "月球补给站", "再交一次", "递归出口",
             "零号队列", "树上开花", "取模小队", "动态规划中", "第七维度", "代码与诗"]
    schools = ["工程技术学院", "云川学院", "青山大学", "星河理工学院"]
    for cid, elapsed, duration, size, count in (("test", 5400, 3600, 4, 8),
                                                 ("reg", 9300, 10800, 10, 24),
                                                 ("pro", -3600, 14400, 0, 12)):
        start = now - elapsed
        c = dict(id=cid, start_time=iso(start), duration=f"{duration//3600}:00:00",
                 scoreboard_freeze_duration="0:30:00" if cid != "test" else None)
        state = dict(started=iso(start) if elapsed >= 0 else None,
                     ended=iso(start + duration) if elapsed >= duration else None,
                     frozen=iso(start + duration - 1800) if cid == "reg" else None, thawed=None)
        problems = [dict(id=str(i), label=chr(65+i), name=titles[i], rgb=colors[i])
                    for i in range(size)]
        teams, rows = [], []
        rng = random.Random(2026)
        for i in range(count):
            group = "A2" if cid == "pro" else ("A3" if i in (1, 8, 16) else "A1")
            tid = str(101+i)
            teams.append(dict(id=tid, name=names[i].lstrip("★ ") if group != "A3" else names[i], group_ids=[group],
                              organization_id=str(i % 4)))
            if not size:
                continue
            solved = min(size, [8, 8, 7, 7, 7, 6, 6, 6, 5, 5, 5, 4,
                                4, 4, 3, 3, 3, 2, 2, 2, 1, 1, 0, 0][i])
            cells, penalty = [], 0
            order = list(range(size))
            rng.shuffle(order)
            for j in range(size):
                attempt = order.index(j)
                ac = attempt < solved
                minute = (6 + attempt * 12 + i * 2) if size == 10 else (4 + attempt * 9 + i)
                if i == 3:
                    minute -= 2 if size == 10 else 1
                wrong = int((attempt + (2 if i == 3 else i)) % 4 == 2) if ac else rng.choice([0,0,0,1,2,3])
                if ac:
                    penalty += minute + 20 * wrong
                pending = int(not ac and cid == "reg" and (i+j)%5 == 0)
                cells.append(dict(problem_id=str(j), solved=ac, first_to_solve=False,
                                  num_judged=wrong + int(ac), num_pending=pending,
                                  time=minute if ac else None))
            rows.append(dict(team_id=tid, problems=cells,
                             score=dict(num_solved=solved, total_time=penalty)))
        for j in range(size):
            passed = [r["problems"][j] for r in rows if r["problems"][j]["solved"]]
            if passed:
                min(passed, key=lambda cell: cell["time"])["first_to_solve"] = True
        data[cid] = (c, dict(teams=teams, problems=problems, scoreboard=dict(rows=rows, state=state),
                            groups=[dict(id=k, name=v) for k, v in zip(("A1","A2","A3"), ("普通组","专业组","打星组"))],
                            organizations=[dict(id=str(i), name=n) for i,n in enumerate(schools)]))
    return data


def retire_unlisted(out, active):
    folder = out / "contests"
    if folder.is_symlink():
        raise ValueError("contests 不允许链接目录")
    for path in folder.glob("*.json"):
        if path.stem in active or not re.fullmatch(r"[a-zA-Z0-9_-]+", path.stem):
            continue
        if not path.is_file() and not path.is_symlink():
            continue
        private = out / ".retired"
        if private.is_symlink():
            raise ValueError("归档路径不允许链接目录")
        private.mkdir(mode=0o700, exist_ok=True)
        os.replace(path, private / f"{time.time_ns()}-{path.name}")


def healthy(out):
    index = read(out / "index.json")
    if index.get("mock") or not index["contests"]:
        return False
    now = time.time()
    limit = max(60, 3 * index["interval"])
    for item in index["contests"]:
        if item.get("stale") or not -5 <= now - item["updated"] <= limit:
            return False
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", item["slug"]):
            return False
        board = read(out / "contests" / (item["slug"] + ".json"))
        if board["id"] != item["id"] or board["updated"] < item["updated"]:
            return False
    return True



def run(cfg, out, check=False, mock=False):
    now = int(time.time())
    enabled, limit = queue_options(cfg)
    announcement = cfg.get("announcement", "")
    if not isinstance(announcement, str):
        raise ValueError("announcement 必须是文本")
    if not check and (out / "contests").is_symlink():
        raise ValueError("contests 不允许链接目录")
    if mock:
        samples = mock_data(now)
        contests = [c for c, _ in samples.values()]
    else:
        get = api_reader(cfg, check)
        contests = get("")
    if check:
        for c in contests:
            print("发现比赛", *identifiers(c), c.get("name", ""))
    if not isinstance(contests, list) or any(
            not isinstance(c, dict) or not identifiers(c) or not identifiers(c)[0] for c in contests):
        raise ValueError("比赛列表结构无效")
    selected = discover(contests, cfg)
    slugs = {slug_for(identifiers(c)[0]).casefold() for c in selected}
    if (not selected and (check or mock)) or len(slugs) != len(selected):
        raise ValueError("没有可同步的比赛或文件名冲突")
    index = out / "index.json"
    old = read(index) if index.exists() and not check else {}
    if old and old.get("mock", False) != mock:
        raise ValueError("演示与正式数据必须使用不同的 --out 目录")
    previous = {m["id"]: m for m in old.get("contests", [])} if not old.get("mock") else {}
    meta = []
    ok = True
    for c in selected:
        cid = identifiers(c)[0]
        try:
            src = samples[cid][1] if mock else fetch(c, get)
            board = build(c, src, cfg, now)
            if mock:
                elapsed = int(now - instant(board["start"]))
                mock_queue(src, min(int(board["duration"]), elapsed))
            board["queue"] = (read_queue(c, src, board, limit, None if mock else get)
                              if enabled or mock else dict(mode="disabled", items=[]))
            if check:
                print(f'{cid} 逐笔队列 {board["queue"]["mode"]}，{len(board["queue"]["items"])} 条')
                counts = Counter(g for t in board["teams"] for g in (t["groups"] or ["未映射"]))
                print(f'{cid} {board["label"]} | {board["count"]} 队 | 打星 {sum(t["star"] for t in board["teams"])} | {dict(counts)}')
                for warning in warnings_for(board["teams"], src["groups"], contest_rule(c, cfg), cfg):
                    print("警告", warning)
                if not board["problems"]:
                    print("提示 题目尚未公开，请核对开赛时间和 Visible")
                if not board["count"]:
                    print("警告 无公开队伍，请检查参赛范围和 Visible")
                if src["groups"] and not any("sortorder" in g for g in src["groups"]):
                    print("提示 API 未提供 sortorder，请在后台核对")
                continue
            if cid in previous and (not board["count"] and previous[cid]["count"]
                                    or not board["problems"] and previous[cid].get("published")
                                    or board["problems"] and not src["scoreboard"]["rows"]
                                    and previous[cid].get("scored")):
                raise ValueError("公开数据异常清空")
            atomic_write(out / "contests" / (board["slug"] + ".json"), board)
            meta.append({k: v for k, v in board.items() if k not in ("teams", "tabs", "problems", "queue")})
            meta[-1].update(published=bool(board["problems"]), scored=bool(src["scoreboard"]["rows"]))
        except Exception as exc:
            ok = False
            logging.error("%s 同步失败，保留原快照: %s", cid, exc)
            if cid in previous:
                meta.append({**previous[cid], "stale": True})
    if not check:
        if not selected:
            logging.warning("没有符合规则的公开比赛，撤下旧榜")
            ok = False
        brand = {key:cfg["brand"][key] for key in ("title","subtitle","school_logo","acm_logo","footer")}
        brand["links"] = [dict(label=x["label"], url=x["url"]) for x in cfg["brand"]["links"]
                          if valid_url(x["url"])]
        atomic_write(index, dict(mock=mock, updated=now, interval=cfg["interval"],
                                 timezone=cfg["timezone"], brand=brand, contests=meta, announcement=announcement,
                                 show_group_rank=cfg["show_group_rank"], activity=cfg.get("activity", True)))
        retire_unlisted(out, {m["slug"] for m in meta})
        if mock:
            print("演示数据", index, [x["slug"] for x in meta])
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--out", type=Path, default=Path("data"))
    choice = parser.add_mutually_exclusive_group()
    for flag in ("once", "mock", "check", "health", "offline"):
        choice.add_argument("--" + flag, action="store_true")
    args = parser.parse_args()
    logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.health:
            return int(not healthy(args.out))
        if args.offline:
            old = read(args.out / "index.json")
            atomic_write(args.out / "index.json", {**old, "contests": [], "updated": int(time.time())})
            retire_unlisted(args.out, set())
            return 0
        cfg = read(args.config or (EXAMPLE if args.mock else "config.json"))
        queue_options(cfg)
        if not 1 <= cfg["interval"] <= 86400 or not 0 < cfg["timeout"] <= 120:
            raise ValueError("interval 或 timeout 超出范围")
        re.compile(cfg["star"]["team_regex"],re.I)
        if not args.mock:
            if cfg.get("base_url") == "https://judge.example.org":
                raise ValueError("请先填写真实的 DOMjudge 根地址")
            _validate_base_url(cfg["base_url"])
        if not args.mock and (args.out / "index.json").exists() and not args.check:
            if read(args.out / "index.json").get("mock"):
                raise ValueError("请为正式数据指定独立目录，例如 --out data/live")
        if args.mock and (args.out / "index.json").exists() and not read(args.out / "index.json").get("mock"):
            raise ValueError("目录已有非演示索引，请另选 --out")
    except Exception as exc:
        logging.error("配置错误: %s", exc)
        return 1
    while True:
        try:
            ok = run(cfg, args.out, args.check, args.mock)
        except Exception as exc:
            logging.error("同步失败，保留上次数据: %s", exc)
            ok = False
        if args.once or args.check or args.mock:
            return int(not ok)
        time.sleep(cfg["interval"])


if __name__ == "__main__":
    raise SystemExit(main())
