import json
import re
import subprocess
import time
from ipaddress import ip_address
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

from apps.scoreboard import sync


def _index(data, live):
    interval = data["interval"]
    contests = data["contests"]
    if (data["mock"] is not (not live) or type(interval) not in (int, float)
            or not 1 <= interval <= 86400 or not isinstance(contests, list) or not contests):
        raise ValueError
    frozen = {}
    for meta in contests:
        cid = meta["id"]
        if not isinstance(cid, str) or not cid or cid in frozen or type(meta["frozen"]) is not bool:
            raise ValueError
        frozen[cid] = meta["frozen"]
    return frozen, max(60, interval * 3)


def _fresh(record, limit):
    return (not record.get("stale") and type(record.get("updated")) in (int, float)
            and -5 <= time.time() - record["updated"] <= limit)


def _contest(desk, meta, limit, title, add):
    slug = meta["slug"]
    if slug != sync.slug_for(meta["id"]):
        raise ValueError
    path = desk.out / "contests" / (slug + ".json")
    if path.parent.is_symlink() or path.is_symlink():
        raise ValueError
    board = sync.read(path)
    if (board["id"] != meta["id"] or board["slug"] != slug or not isinstance(board["teams"], list)
            or len(board["teams"]) != board["count"] or not isinstance(board["problems"], list)
            or any(type(t["star"]) is not bool for t in board["teams"])
            or type(board["ended"]) is not bool or type(board["frozen"]) is not bool):
        raise ValueError
    state = "已结束" if board["ended"] else "进行中"
    if not board["ended"] and (not board["start"] or sync.instant(board["start"]) > time.time()):
        state = "未开始"
    state += "，已封榜" if board["frozen"] else "，未封榜"
    if board["frozen"] != meta["frozen"]:
        add(title, "error", "本机索引和榜单的封榜状态不一致，请等待同步完成后复查。")
        return
    stars = sum(team["star"] for team in board["teams"])
    detail = f"{state}。共 {len(board['teams'])} 队，打星 {stars} 队。"
    level = "ok"
    if not board["teams"] or not board["problems"]:
        level = "warn"
        detail += "队伍或题目尚未公开，请核对开赛时间和可见范围。"
    if (not _fresh(meta, limit) or not _fresh(board, limit) or board["updated"] < meta["updated"]):
        level = "error" if desk.live else "warn"
        detail += "快照过期或时间异常，请检查同步进程和系统时间。"
    add(title, level, detail)
    queue = board.get("queue")
    mode = queue.get("mode") if isinstance(queue, dict) else None
    title += " · 逐笔队列"
    if mode in ("disabled", "fallback"):
        message = "未启用，若需逐笔展示请在接入时开启。" if mode == "disabled" else "接口不可用，请检查匿名提交与判题权限。"
        add(title, "warn", message + "当前只展示最近过题。")
    elif mode == ("live" if desk.live else "mock") and isinstance(queue.get("items"), list):
        source = "实况" if desk.live else "演示"
        add(title, "ok", f"{source}队列可用，共 {len(queue['items'])} 条。")
    else:
        add(title, "error", "队列缺失或模式不符，请重新同步。")


def _local(desk, add):
    title = "本机公开索引"
    try:
        path = desk.out / "index.json"
        if path.is_symlink():
            raise ValueError
        index = sync.read(path)
        frozen, limit = _index(index, desk.live)
    except Exception:
        add(title, "error", "没有可用场次或模式不符，请检查同步目录、比赛选择和演示开关。")
        return None
    if _fresh(index, limit):
        add(title, "ok", f"共 {len(frozen)} 场，索引更新时间在 {limit:g} 秒内。")
    else:
        add(title, "error" if desk.live else "warn", "索引过期或时间异常，请检查同步进程和系统时间。")
    for i, meta in enumerate(index["contests"], 1):
        cid = meta["id"]
        label = f"场次 {cid}" if re.fullmatch(r"[A-Za-z0-9_-]{1,80}", cid) else f"第 {i} 场"
        try:
            _contest(desk, meta, limit, label, add)
        except Exception:
            add(label, "error", "场次文件缺失、内容无效或 ID 不符，请重新同步后复查。")
    return frozen


def _external(url, live, local_frozen, add):
    title = "外榜公开索引"
    if url == "":
        add(title, "manual", "如需发布外榜，请填入站点根地址后重查。")
        return
    try:
        base = sync._validate_base_url(url)
        parts = urlsplit(base)
        if parts.port == 0 or "%" in parts.netloc or re.search(r"[\x00-\x1f\x7f]", base):
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        add(title, "error", "请填入无账号、密码、查询参数或片段的 HTTP(S) 站点地址。")
        return
    try:
        opener = build_opener(ProxyHandler({}), sync.NoRedirect())
        with opener.open(base + "/data/index.json", timeout=5) as response:
            raw = response.read(1024 * 1024 + 1)
            if response.status != 200 or len(raw) > 1024 * 1024:
                raise ValueError
        data = json.loads(raw)
        frozen, limit = _index(data, live)
        if not local_frozen or frozen.keys() != local_frozen.keys():
            add(title, "error", "无法匹配本机场次 ID，请核对两端配置和本机索引。")
        elif frozen != local_frozen:
            add(title, "error", "外榜与本机封榜状态不一致，请立即核对观众页面、解封时间和同步进程。")
        elif not _fresh(data, limit) or not all(_fresh(m, limit) for m in data["contests"]):
            add(title, "error", "外榜快照过期或时间异常，请检查服务器同步进程和系统时间。")
        else:
            add(title, "ok", f"外榜与本机的 {len(frozen)} 个场次 ID、模式和封榜状态一致，索引未过期。")
    except Exception:
        add(title, "error", "请确认 /data/index.json 可直接匿名访问、大小不超过 1 MiB，且演示或实况模式与本机一致。")


def _receivers(service, local_frozen, add):
    with service.lock:
        url = service.url
        now = int(time.time() * 1000)
        rooms = [r.status(url, now) for r in service.rooms.values()]
        media = service.media.copy()
        assigned = {r.preload for r in service.rooms.values() if r.preload}
        for room in service.rooms.values():
            for item in room.items + (room.pending[0] if room.pending else []):
                if item["media"]:
                    assigned.add(item["media"])
    contests = {it["contest"] for room in rooms for it in room["items"] if it["contest"]}
    missing = contests.difference(local_frozen or ())
    if missing:
        add("节目场次", "error", f"{len(missing)} 个指定场次不可用，请重新选场并投放。")
    if not url:
        add("教师机监听", "warn", "尚未启动接收服务，请在机房主控设置中选择本机网卡。")
    elif ip_address(urlsplit(url).hostname).is_loopback:
        add("教师机监听", "warn", "当前仅本机可用。跨机投屏请选择局域网网卡并重新分发链接。")
    else:
        add("教师机监听", "ok", "已绑定非回环网卡，请在可信局域网内核实教师机能访问。")
    online = sum(r["online"] for r in rooms)
    ack = sum(r["online"] and r["ack"] == r["rev"] for r in rooms)
    errors = sum(bool(r["error"]) for r in rooms)
    detail = f"在线 {online}/{len(rooms)}，已确认当前版本 {ack}/{len(rooms)}，报错 {errors}。"
    if errors:
        add("教师机回执", "error", detail + "请在机房主控逐间排查播放错误。")
    elif not rooms or ack != len(rooms):
        add("教师机回执", "warn", detail + "请打开专属链接，等待心跳后重查。")
    else:
        add("教师机回执", "ok", detail)
    missing = assigned - media.keys()
    for key, item in media.items():
        path = service.folder / key
        try:
            if (not re.fullmatch(r"[a-f0-9]{24}", key) or path.is_symlink() or not path.is_file()
                    or not 0 < item["size"] == path.stat().st_size <= 64 * 1024 * 1024):
                missing.add(key)
        except OSError:
            missing.add(key)
    if missing:
        add("投屏素材", "error", f"{len(missing)} 份素材缺失或大小异常，请重新上传并替换节目中的素材。")
    else:
        add("投屏素材", "ok", f"已核对 {len(media)} 份素材的文件和大小。解码效果请在教师机试播。")


def _tools(ceremony, add):
    try:
        result = subprocess.run([ceremony.java, "--list-modules"], timeout=5, stdin=subprocess.DEVNULL,
                                capture_output=True, check=True)
        version = re.search(rb"^jdk\.compiler@(\d{1,3})\b", result.stdout, re.M)
        if not version or int(version[1]) < 17:
            raise ValueError
        add("JDK", "ok", f"已检测到 JDK {int(version[1])} 的编译器模块。")
    except Exception:
        add("JDK", "error", "未检测到可用的 JDK 17+ 编译器模块，请安装完整 JDK 并检查 PATH。")
    try:
        if not ceremony.ready():
            raise ValueError
        ceremony.awards_command()
        add("Resolver", "ok", "核心文件和本机 SWT 库已找到，导入后自动校验，彩排可选。")
    except Exception:
        add("Resolver", "error", "请检查 Java、--resolver 目录和当前平台的 SWT 库。")


def run(desk, board_url=""):
    rows = []

    def add(title, level, detail):
        rows.append(dict(title=title, level=level, detail=detail))

    if desk.live:
        try:
            result = desk.handle("check", b"{}")
            if result["ok"] is not True:
                raise ValueError
            if re.search(r"^警告 |逐笔队列 fallback", result.get("output", ""), re.M):
                add("匿名接口", "warn", "抓取成功但有告警，请运行匿名接口自检核对分组与逐笔队列。")
            else:
                add("匿名接口", "ok", "匿名抓取通过。请按报名表核对各场队数和打星队数。")
        except Exception:
            add("匿名接口", "error", "匿名抓取失败，请核对 DOMjudge 地址、比赛选择和公开权限。")
    else:
        add("匿名接口", "manual", "当前为演示模式。接入实况后请重新检查匿名接口。")
    frozen = _local(desk, add)
    _external(board_url, desk.live, frozen, add)
    try:
        _receivers(desk.rooms, frozen, add)
    except Exception:
        add("机房主控", "error", "无法读取回执或素材，请检查接收服务及素材目录。")
    _tools(desk.ceremony, add)
    add("封榜与解封", "manual", "请主裁核对封榜、解封时间。用演练赛确认封榜后结果隐藏，解封后与裁判榜一致。")
    add("现场投影", "manual", "请各机房老师核实投影仪、全屏画面和文字可读性。浏览器回执不能确认实际投影。")
    return rows
