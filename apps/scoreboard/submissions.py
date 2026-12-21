import logging
import re
from collections import Counter
from datetime import datetime
from decimal import Decimal
from urllib.parse import quote

QUEUE_ENDPOINTS = ("submissions", "judgements")
VERDICTS = {"AC", "WA", "TLE", "RTE", "MLE", "OLE", "CE", "PE", "NO", "RE"}


def queue_options(cfg):
    options = cfg.get("queue", {})
    if not isinstance(options, dict) or type(options.get("enabled", False)) is not bool:
        raise ValueError("queue.enabled 必须是布尔值")
    limit = options.get("limit", 60)
    if type(limit) is not int or not 20 <= limit <= 200:
        raise ValueError("queue.limit 必须是 20 到 200 的整数")
    return options.get("enabled", False), limit


def contest_seconds(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+:[0-5][0-9]:[0-5][0-9](?:\.[0-9]+)?", value):
        raise ValueError("比赛时间格式无效")
    h, m, s = value.split(":")
    return int(h) * 3600 + int(m) * 60 + Decimal(s)


def instant(value):
    if not isinstance(value, str):
        raise ValueError("比赛状态时间缺失")
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("比赛状态时间缺少时区")
    return dt.timestamp()


def verdict_cutoff(contest, src, now, duration):
    # The scoreboard and state are separate reads. A stale thaw must never win.
    try:
        a, b = src["scoreboard"]["state"], src["state"]
        for key in ("started", "frozen", "thawed", "ended"):
            if a[key] != b[key]:
                return 0
        start = instant(a["started"])
        if start > now or (contest.get("start_time") and instant(contest["start_time"]) != start):
            return 0
        freeze = contest["scoreboard_freeze_duration"]
        offset = contest_seconds(freeze) if freeze is not None else 0
        if offset > duration:
            return 0
        if a["ended"] is not None and not start <= instant(a["ended"]) <= now:
            return 0
        if a["thawed"] is not None:
            thaw = instant(a["thawed"])
            if (start <= instant(a["frozen"]) < thaw <= now
                    and (not offset or thaw >= start + float(duration - offset))):
                return duration
            return 0
        if a["frozen"] is not None:
            return 0
        return duration - offset
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return 0


def public_id(value):
    if type(value) in (str, int) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", str(value)):
        return str(value)
    return None


def project_queue(contest, src, board, limit):
    duration = contest_seconds(contest["duration"])
    cutoff = verdict_cutoff(contest, src, board["updated"], duration)
    teams = {t["id"]: t["cells"] for t in board["teams"]}
    problems = {p["id"] for p in board["problems"]}
    verdicts = {}
    judgement_counts = Counter(public_id(j.get("id")) for j in src["judgements"])
    for j in src["judgements"]:
        key = public_id(j.get("submission_id"))
        code = j.get("judgement_type_id")
        jid = public_id(j.get("id"))
        if (not jid or judgement_counts[jid] != 1 or key in verdicts
                or j.get("valid", True) is not True or j.get("hidden") or j.get("rejudging")
                or ("end_time" in j and not j["end_time"])
                or not isinstance(code, str) or code not in VERDICTS):
            code = "PENDING"
        if cutoff < duration and "end_contest_time" in j:
            try:
                if contest_seconds(j["end_contest_time"]) >= cutoff:
                    code = "PENDING"
            except ValueError:
                code = "PENDING"
        verdicts[key] = code
    counts = Counter(public_id(s.get("id")) for s in src["submissions"])
    items = []
    for s in src["submissions"]:
        key = public_id(s.get("id"))
        team, problem = public_id(s.get("team_id")), public_id(s.get("problem_id"))
        if (not key or counts[key] != 1 or s.get("hidden") or team not in teams
                or problem not in problems or problem not in teams[team]):
            continue
        try:
            at = contest_seconds(s.get("contest_time"))
        except ValueError:
            continue
        if at >= duration:
            continue
        cell = teams[team][problem]
        status = verdicts.get(key, "PENDING")
        if at >= cutoff:
            status = "FROZEN"
        elif (cell["judged"] <= 0 or s.get("rejudging") or (status == "AC" and not cell["solved"])):
            status = "PENDING"
        items.append((at, dict(id=key, team_id=team, problem_id=problem, seconds=int(at), status=status)))
    items.sort(key=lambda pair: (pair[0], pair[1]["id"]), reverse=True)
    return [item for _, item in items[:limit]]


def read_queue(contest, src, board, limit, get):
    cid = board["id"]
    if get is not None:
        for endpoint in QUEUE_ENDPOINTS:
            try:
                records = get("/" + quote(cid, safe="") + "/" + endpoint)
                if not isinstance(records, list) or not all(isinstance(r, dict) for r in records):
                    raise ValueError("响应结构无效")
                src[endpoint] = records
            except Exception as exc:
                logging.warning("%s /%s: %s", cid, endpoint, getattr(exc, "code", type(exc).__name__))
    try:
        items = project_queue(contest, src, board, limit)
        return dict(mode="live" if get is not None else "mock", items=items)
    except (KeyError, ValueError, TypeError, OverflowError, ArithmeticError):
        logging.warning("%s 逐笔队列不可用，保留公开榜单", cid)
        return dict(mode="fallback", items=[])


def mock_queue(src, elapsed):
    submissions, judgements = [], []
    for row in src["scoreboard"]["rows"]:
        for cell in row["problems"]:
            for i in range(cell["num_judged"] + cell["num_pending"]):
                sid = str(len(submissions) + 1)
                if i >= cell["num_judged"]:
                    at = elapsed - int(sid) % 300
                elif cell["solved"]:
                    at = cell["time"] * 60 - 90 * (cell["num_judged"] - i - 1)
                else:
                    at = (int(sid) * 73) % min(elapsed, 8900)
                when = f"{at//3600}:{at//60%60:02d}:{at%60:02d}"
                submissions.append(dict(id=sid, team_id=row["team_id"], problem_id=cell["problem_id"],
                                        contest_time=when))
                if i < cell["num_judged"]:
                    solved = cell["solved"] and i == cell["num_judged"] - 1
                    judgements.append(dict(id=sid, submission_id=sid, judgement_type_id="AC" if solved else "WA"))
    src.update(submissions=submissions, judgements=judgements, state=src["scoreboard"]["state"].copy())
