import logging
import re
import tempfile
import threading
from copy import deepcopy
from pathlib import Path
from urllib.parse import quote, urlsplit

from apps.scoreboard import sync


def settings(template, data):
    cfg = deepcopy(template)
    address = data["address"].strip().rstrip("/")
    if "://" not in address:
        address = "http://" + address
    if address.endswith("/api/v4"):
        address = address[:-7]
    address = sync._validate_base_url(address)
    parts = urlsplit(address)
    if parts.hostname == "judge.example.org" or parts.port == 0:
        raise ValueError("请填写实际的 DOMjudge 地址")
    cfg["base_url"] = address
    for key in ("exclude_contests", "star_ids"):
        values = data[key]
        if not isinstance(values, list) or not all(isinstance(x, str) and x.strip() for x in values):
            raise ValueError("组别和排除项应为非空标识")
    cfg["exclude_contests"] = data["exclude_contests"]
    cfg["star"]["group_ids"] = data["star_ids"]
    if type(data["queue"]) is not bool:
        raise ValueError("请确认队列设置")
    cfg.setdefault("queue", {})["enabled"] = data["queue"]
    if not 1 <= cfg["interval"] <= 86400 or not 0 < cfg["timeout"] <= 120:
        raise ValueError("刷新间隔或超时设置无效")
    re.compile(cfg["star"]["team_regex"], re.I)
    sync.queue_options(cfg)
    return cfg


def probe(cfg):
    get = sync.api_reader(cfg, False)
    try:
        contests = get("")
    except OSError as exc:
        raise ValueError("无法匿名连接，请检查协议、端口、子目录和公开权限") from exc
    if not isinstance(contests, list):
        raise ValueError("接口未返回比赛列表")
    result = []
    for contest in sync.discover(contests, cfg):
        cid = sync.identifiers(contest)[0]
        if cid in ("", ".", ".."):
            raise ValueError("比赛 ID 无效")
        try:
            groups = get("/" + quote(cid, safe="") + "/groups")
            labels = [f'{g["name"]} ({g["id"]})' for g in groups if not g.get("hidden")]
        except (OSError, ValueError, KeyError, TypeError):
            labels = []
        result.append(dict(id=cid, name=contest.get("name") or cid, groups=labels))
    return dict(contests=result, total=len(contests))


class LocalSync:
    def __init__(self, folder):
        self.folder = folder
        self.out = None
        self.path = folder / "config.json"
        self.stop = threading.Event()
        self.thread = None

    def start(self, cfg):
        if self.thread:
            raise ValueError("当前会话已接入实况")
        self.out = Path(tempfile.mkdtemp(dir=self.folder, prefix="scores-"))
        if not sync.run(cfg, self.out):
            raise ValueError("未能完整抓取，请核对选定场次的匿名接口和排除项")
        sync.atomic_write(self.path, cfg)
        self.thread = threading.Thread(target=self.poll, args=(cfg,), daemon=True)
        self.thread.start()

    def poll(self, cfg):
        while not self.stop.wait(cfg["interval"]):
            try:
                sync.run(cfg, self.out)
            except Exception as exc:
                logging.warning("本机同步失败，保留上次榜单（%s）", type(exc).__name__)

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join()
