import argparse
import hashlib
import json
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import webbrowser
from contextlib import contextmanager
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from apps import ROOT
from apps.rules import medal_lines
from apps.desk import preflight
from apps.desk.plans import Plans
from apps.desk.presentation import Presentation
from apps.desk.source import LocalSync, probe, settings
from apps.resolver.launcher import Ceremony
from apps.resolver.sample import sample
from apps.scoreboard import sync
from apps.scoreboard.preview import Preview

ROOM_ACTIONS = {"rooms", "listen", "enroll", "revoke", "discard", "cast", "command", "preview", "upload"}
VIEWS = ("board", "queue", "stats", "clock", "notice", "welcome")
DEFAULT_RESOLVER = Path.home() / "Desktop" / "resolver-2.6.1331"


def reject_credentials(data):
    if isinstance(data, dict):
        for key, value in data.items():
            if re.search(r"(?i)(password|passwd|token|authorization|cookie|secret|api[_-]?key)$", key):
                raise ValueError("请先移除方案中的凭证字段")
            reject_credentials(value)
    elif isinstance(data, list):
        for value in data:
            reject_credentials(value)


def validate_options(options):
    reject_credentials(options)
    cfg = options["cfg"]
    sync._validate_base_url(cfg["base_url"])
    if options["board_url"]:
        sync._validate_base_url(options["board_url"])
    if not isinstance(options["contest"], str) or not isinstance(options["awards"], dict):
        raise ValueError("场次或奖项配置无效")
    if set(cfg) - set(sync.read(sync.EXAMPLE)):
        raise ValueError("请使用配置模板支持的字段，移除额外字段后保存")
    if not 1 <= cfg["interval"] <= 86400 or not 0 < cfg["timeout"] <= 120:
        raise ValueError("方案中的刷新间隔或超时无效")
    for link in cfg["brand"]["links"]:
        if not sync.valid_url(link["url"]):
            raise ValueError("方案中的公开链接无效")
    for k, preset in options["awards"].items():
        if (not isinstance(k, str) or set(preset) != {"scope", "rank_count", "fts", "medals"}
                or not isinstance(preset["scope"], str) or type(preset["fts"]) is not bool
                or type(preset["rank_count"]) is not int or preset["rank_count"] < 0):
            raise ValueError("方案中的奖项无效")
        medal_lines([], preset["medals"])
    medal_lines([], cfg["medals"])
    re.compile(cfg["star"]["team_regex"], re.I)
    sync.queue_options(cfg)


class Desk:
    def __init__(self, folder, out, cfg, resolver, live, public, config_path=None):
        self.folder, self.resolver = folder, resolver
        self.source = LocalSync(folder)
        self.plans = Plans(ROOT / ".staff" / "plans")
        self.plan = {}
        self.board_url = ""
        self.selected = ""
        self.rooms = Presentation(out, folder)
        self.preview = None
        self.config_path = config_path
        self.out, self.live, self.public = out, live, public
        self.lock = threading.Lock()
        self.token = secrets.token_urlsafe(32)
        self.ceremony = Ceremony(folder, cfg, resolver, live)
        self.ledger = (ROOT / ".staff" if live else folder) / "balloons.json"
        self.control = out / "screens.json"

    def read_screens(self):
        return sync.read(self.control)["screens"] if self.control.is_file() else {}

    def inventory(self):
        if not (self.out / "index.json").is_file():
            return []
        index = sync.read(self.out / "index.json")
        if bool(index.get("mock")) == self.live:
            raise ValueError("演示与实况目录不匹配")
        return index["contests"]

    def status(self):
        try:
            contests = self.inventory()
            if not isinstance(contests, list) or any(not isinstance(c, dict) or not c.get("id") for c in contests):
                raise ValueError
            healthy = bool(contests) and (not self.live or sync.healthy(self.out))
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            contests, healthy = [], False
        rooms = self.rooms.handle("rooms", {})["rooms"]
        return dict(plan=self.plan, selected=self.selected, board_url=self.board_url,
                    rooms=len(rooms), online=sum(r["online"] for r in rooms), live=self.live, public=self.public, contests=contests,
                    healthy=healthy,
                    screens=self.read_screens(), local_sync=bool(self.source.thread),
                    ready=self.ceremony.ready(), busy=self.ceremony.busy())

    def screen(self, data):
        key = data["key"]
        if not re.fullmatch("[a-zA-Z0-9_-]{1,32}", key):
            raise ValueError("屏幕名限定为英文、数字、短横线和下划线")
        screens = self.read_screens()
        if data.get("remove") is True:
            screens.pop(key, None)
        else:
            item = {k: data[k] for k in ("contest", "mode", "seconds", "rotation", "announcement")}
            if (item["contest"] not in [m["id"] for m in self.inventory()]
                    or item["mode"] not in VIEWS + ("rotate",)
                    or type(item["seconds"]) is not int or not 1 <= item["seconds"] <= 3600
                    or not isinstance(item["rotation"], list) or not 1 <= len(item["rotation"]) <= 12
                    or any(x not in VIEWS for x in item["rotation"])
                    or not isinstance(item["announcement"], str) or len(item["announcement"]) > 300):
                raise ValueError("请检查场次、轮播与公告")
            screens[key] = item
        sync.atomic_write(self.control, {"screens": screens})
        return screens

    def balloons(self, data):
        meta = next((m for m in self.inventory() if m["id"] == data["contest"]), None)
        if not meta or not re.fullmatch(r"[a-zA-Z0-9_-]+", meta["slug"]):
            raise ValueError("场次已撤下")
        board = sync.read(self.out / "contests" / (meta["slug"] + ".json"))
        if board["id"] != meta["id"]:
            raise ValueError("场次已变更")
        done = set(sync.read(self.ledger)) if self.ledger.exists() else set()
        rows = []
        for team in board["teams"]:
            for problem in board["problems"]:
                cell = team["cells"].get(problem["id"])
                if not cell or not cell["solved"]:
                    continue
                ids = [board["id"], board["start"], team["id"], problem["id"]]
                key = hashlib.sha256(json.dumps(ids).encode()).hexdigest()
                rows.append(dict(key=key, team=team["name"], number=team["number"], star=team["star"],
                                 problem=problem["label"], time=cell["time"], fb=cell["fb"]))
        if "key" in data:
            if type(data["done"]) is not bool or data["key"] not in {r["key"] for r in rows}:
                raise ValueError("任务不存在")
            (done.add if data["done"] else done.discard)(data["key"])
            self.ledger.parent.mkdir(mode=0o700, exist_ok=True)
            sync.atomic_write(self.ledger, sorted(done))
        for row in rows:
            row["done"] = row["key"] in done
        return sorted(rows, key=lambda r: (r["done"], r["time"] or 0))

    def template(self):
        path = ROOT / "config.json"
        if not self.plan and not self.live and self.config_path == sync.EXAMPLE and path.is_file():
            return sync.read(path)
        return self.ceremony.cfg

    def save_plan(self, data):
        cfg = self.template()
        if not self.live and data.get("settings"):
            cfg = settings(cfg, data["settings"])
        addr = data.get("board_url", self.board_url).strip()
        options = dict(cfg=cfg, board_url=addr, contest=data.get("contest", self.selected),
                       awards=self.ceremony.presets)
        validate_options(options)
        saved = self.plans.save(data["name"], self.rooms, options)
        self.board_url = addr
        self.selected = options["contest"]
        return saved

    def restore(self, key):
        if self.ceremony.busy():
            raise ValueError("请先关闭官方工具")
        options = self.plans.options(key)
        validate_options(options)
        cfg = options["cfg"]
        if self.live and cfg != self.ceremony.cfg:
            raise ValueError("正在同步另一份配置。请重启赛务台，在演示模式恢复方案后再接入")
        ceremony = Ceremony(self.folder, cfg, self.resolver, self.live)
        ceremony.presets = options["awards"]
        meta = next((r for r in self.plans.list() if r["id"] == key), None)
        if not meta:
            raise ValueError("方案已失效")
        self.plans.load(key, self.rooms, expected_options=options)
        self.ceremony = ceremony
        self.plan = meta
        self.selected = options["contest"]
        self.board_url = options["board_url"]
        return dict(live=self.live, configured=cfg["base_url"] != "https://judge.example.org")

    def setup(self, action, data):
        cfg = self.template()
        if action == "defaults":
            url = sync._validate_base_url(cfg["base_url"])
            return dict(address="" if url == "https://judge.example.org" else url,
                        exclude_contests=cfg["exclude_contests"], star_ids=cfg["star"]["group_ids"],
                        queue=cfg.get("queue", {}).get("enabled", False), interval=cfg["interval"], contest=cfg.get("contest"))
        cfg = settings(cfg, data)
        if action == "probe":
            return probe(cfg)
        if action == "export":
            return cfg
        if self.live or self.ceremony.busy():
            raise ValueError("已接入实况或官方工具运行中，请先退出并重启赛务台")
        self.source.start(cfg)
        presets = self.ceremony.presets if self.plan and cfg == self.ceremony.cfg else {}
        self.rooms.set_source(self.source.out, keep_programs=bool(self.plan))
        self.out = self.preview.data = self.source.out
        self.config_path = self.source.path
        self.live = True
        self.control = self.out / "screens.json"
        self.ledger = ROOT / ".staff" / "balloons.json"
        self.ceremony = Ceremony(self.folder, cfg, self.resolver, True)
        self.ceremony.presets = presets
        return self.status()

    def handle(self, action, body):
        if action == "upload":
            return self.rooms.handle(action, body)
        if action == "sample" and not self.live:
            return self.ceremony.prepare({}, sample())
        if action == "load":
            return self.ceremony.prepare({}, body)
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError("需要 JSON 对象")
        if action in ("defaults", "probe", "export", "connect"):
            return self.setup(action, data)
        if action == "plans":
            return self.plans.list()
        if action == "save-plan":
            return self.save_plan(data)
        if action == "restore-plan":
            return self.restore(data["id"])
        if action == "preflight":
            return preflight.run(self, data.get("board_url", self.board_url).strip())
        if action == "results":
            return self.ceremony.download(data), data["format"]
        if action == "preview":
            return self.rooms.preview(data["media"])
        if action in ROOM_ACTIONS:
            return self.rooms.handle(action, data)
        if action == "status":
            return self.status()
        if action == "check" and self.live and self.config_path:
            command = [sys.executable, "-X", "utf8", "-B", str(ROOT / "sync.py"),
                       "--config", str(self.config_path), "--check"]
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
            return dict(ok=result.returncode == 0, output=(result.stdout + result.stderr)[:32768].decode("utf8", "replace"))
        if action == "screen":
            return self.screen(data)
        if action == "balloons":
            return self.balloons(data)
        if action == "prepare":
            report = self.ceremony.prepare(data)
            if not report["blocking"]:
                self.ceremony.presets[report["contest_id"]] = {
                    k: report[k] for k in ("scope", "rank_count", "fts", "medals")}
            return report
        return self.ceremony.action(action, data)


class Local(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, payload, mime="application/json", attachment=None):
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(code)
        if attachment:
            self.send_header("Content-Disposition", f'attachment; filename="{attachment}"')
        self.send_header("Content-Type", mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; "
                         "object-src 'none'; base-uri 'none'; form-action 'none'; "
                         "style-src 'self' 'unsafe-inline'; img-src 'self' blob:; media-src blob:")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def valid_host(self):
        return self.headers.get_all("Host") == [f"127.0.0.1:{self.server.server_port}"]

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {})
        files = {"/": ("apps/desk/web/index.html", "text/html"), "/app.js": ("apps/desk/web/app.js", "text/javascript"),
                 "/style.css": ("apps/desk/web/style.css", "text/css"), "/logo.webp": ("assets/acm.webp", "image/webp"),
                 "/favicon.ico": ("assets/favicon.png", "image/png")}
        for ext, mime in (("css", "text/css"), ("js", "text/javascript"), ("html", "text/html")):
            files["/control." + ext] = ("apps/desk/web/control." + ext, mime)
        if self.path not in files:
            return self.reply(404, {})
        name, mime = files[self.path]
        self.reply(200, (ROOT / name).read_bytes(), mime)

    def do_POST(self):
        desk = self.server.desk
        if (not self.valid_host() or self.headers.get("Origin") != "http://" + self.headers["Host"]
                or not secrets.compare_digest(self.headers.get("X-Desk", "").encode(), desk.token.encode())):
            return self.reply(403, {})
        if not self.path.startswith("/api/"):
            return self.reply(404, {})
        action = self.path.removeprefix("/api/")
        binary = action in ("load", "upload")
        limit = 64 * 1024 * 1024 if binary else 256 * 1024
        mime = "application/octet-stream" if binary else "application/json"
        try:
            n = int(self.headers["Content-Length"])
            if self.headers.get_content_type() != mime or not 0 < n <= limit:
                raise ValueError("文件类型或大小无效，单个文件上限 64 MiB")
            raw = self.rfile.read(n)
            if len(raw) != n:
                raise ValueError("读取中断")
            if action in ROOM_ACTIONS:
                result = desk.handle(action, raw)
            else:
                with desk.lock:
                    result = desk.handle(action, raw)
        except (UnicodeError, json.JSONDecodeError):
            return self.reply(400, {"error": "输入编码或格式无效"})
        except ValueError as exc:
            return self.reply(400, {"error": str(exc)[:160]})
        except Exception:
            return self.reply(400, {"error": "操作失败，请检查数据、目录权限和工具版本"})
        if action == "preview":
            return self.reply(200, *result)
        if action == "results":
            content, fmt = result
            mime = "text/csv" if fmt == "csv" else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            return self.reply(200, content, mime, "results." + fmt)
        self.reply(200, result)


@contextmanager
def session_folder():
    base = tempfile.gettempdir()
    prefix = "\\\\?\\"
    if sys.platform == "win32" and base[1:3] == ":\\":
        base = prefix + base
    with tempfile.TemporaryDirectory(dir=base, prefix="acm-") as tmp:
        yield Path(tmp.removeprefix(prefix))


def main():
    parser = argparse.ArgumentParser(description="CDUTETC ACM 本机赛务台")
    parser.add_argument("--live", action="store_true", help="接入本机运行中的外榜数据")
    parser.add_argument("--out", type=Path, default=ROOT / "data/live")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--resolver", type=Path, default=DEFAULT_RESOLVER)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    config_path = args.config or (ROOT / "config.json" if args.live else sync.EXAMPLE)
    cfg = sync.read(config_path)
    address = ("127.0.0.1", 0)
    with session_folder() as folder, \
            ThreadingHTTPServer(address, partial(Preview, directory=str(ROOT))) as preview, \
            ThreadingHTTPServer(address, Local) as server:
        preview.data = args.out.resolve() if args.live else folder / "demo"
        if not args.live:
            sync.run(sync.read(sync.EXAMPLE), preview.data, mock=True)
        public = f"http://127.0.0.1:{preview.server_port}/"
        server.desk = Desk(folder, preview.data, cfg, args.resolver, args.live, public, config_path)
        server.desk.preview = preview
        server.desk.rooms.start()
        threading.Thread(target=preview.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/#" + server.desk.token
        print("本机赛务台，链接仅供本人，勿投屏或分享", url, flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            preview.shutdown()
        finally:
            server.desk.rooms.close()
            with server.desk.lock:
                server.desk.source.close()
                if server.desk.ceremony.busy():
                    print("请退出官方工具以清理临时文件")
                    server.desk.ceremony.process.wait()


if __name__ == "__main__":
    main()
