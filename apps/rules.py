import re
from decimal import Decimal, ROUND_CEILING

MEDALS = ("gold", "silver", "bronze")


def identifiers(contest):
    return [str(contest[k]) for k in ("id", "shortname", "cid") if contest.get(k) is not None]


def contest_rule(contest, cfg):
    overrides = cfg["contest_overrides"]
    return next((overrides[k] for k in identifiers(contest) if k in overrides), {})


def group_info(team, group_names, cfg):
    ids = list(map(str, team.get("group_ids") or []))
    names = [group_names[i] for i in ids if i in group_names]
    if team.get("group"):
        names.append(str(team["group"]))
    keys = []
    for key, item in cfg["groups"].items():
        if key in ("all", "official", "star"):
            raise ValueError("组别键与内置 Tab 重名")
        if (set(ids).intersection(map(str, item["ids"])) or
                set(names).intersection([item["label"], *item.get("names", [])])):
            keys.append(key)
    return keys, ids, names


def is_star(name, ids, names, cfg, kind):
    star = cfg["star"]
    if kind == "test" and not star.get("in_test"):
        return False
    return bool(set(ids).intersection(map(str, star["group_ids"]))
                or any(k.casefold() in n.casefold() for k in star["keywords"] if k for n in names)
                or (star["team_regex"] and re.search(star["team_regex"], name.strip(), re.I)))


def medal_lines(teams, medals):
    mode = medals["mode"]
    base = medals.get("base", "solved")
    if mode not in ("count", "ratio") or base not in ("solved", "all"):
        raise ValueError("奖牌模式或基数无效")
    n = sum(not t["star"] and (base == "all" or t["solved"] > 0) for t in teams)
    limits = {}
    end = 0
    for color in MEDALS:
        value = Decimal(str(medals[color]))
        if value < 0 or (value > 1 if mode == "ratio" else value != int(value)):
            raise ValueError("奖牌配额无效")
        end += int((value * n).to_integral_value(rounding=ROUND_CEILING) if mode == "ratio" else value)
        limits[color] = end
    return limits


def rank_tabs(teams, cfg, kind, medals):
    teams.sort(key=lambda t: (-t["solved"], t["penalty"], t["id"]))
    views = [("all", "总榜", teams)]
    if any(t["star"] for t in teams):
        for key, label in (("official", "正式队"), ("star", "打星组")):
            views.append((key, label, [t for t in teams if t["star"] == (key == "star")]))
    official = [t for t in teams if not t["star"]]
    for key, item in cfg["groups"].items():
        if kind == "test":
            break
        subset = [t for t in official if key in t["groups"]]
        if subset and (len(subset) < len(official) or cfg["show_group_rank"] or kind == "custom"):
            views.append((key, item["label"], subset))
    tabs = []
    for key, label, subset in views:
        lines = {} if kind == "test" or key == "star" else medal_lines(subset, medals)
        tabs.append(dict(key=key, label=label, count=len(subset), lines=lines))
        pos = rank = 0
        previous = None
        for team in subset:
            score = team["solved"], team["penalty"]
            if not team["star"]:
                pos += 1
                if score != previous:
                    rank = pos
                previous = score
            r = None if team["star"] else rank
            medal = next((c for c, end in lines.items() if r and r <= end and score[0]), None)
            team["ranks"][key] = dict(rank=r, medal=medal)
    return tabs
