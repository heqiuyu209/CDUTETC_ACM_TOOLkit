import json
import re
import secrets
import socket
import threading
import time
from functools import partial
from http.server import ThreadingHTTPServer
from ipaddress import IPv4Address
from urllib.parse import urlsplit

from apps import ROOT
from apps.scoreboard.preview import Preview


DEFAULT = dict(mode="combo", contest="", seconds=20, theme="dark", text="", media="",
               x=50, y=50, size=7, color="#ffffff", countdown=False, speed=28, split=65)
RANGES = dict(seconds=(2, 3600), x=(0, 100), y=(0, 100), size=(2, 20), speed=(0, 120), split=(45, 80))


def item(raw, media):
    if not isinstance(raw, dict):
        raise ValueError("节目格式无效")
    result = {k: raw.get(k, v) for k, v in DEFAULT.items()}
    if (any(type(result[k]) is not type(v) for k, v in DEFAULT.items())
            or result["mode"] not in ("combo", "board", "queue", "stats", "clock", "welcome", "notice", "poster", "blank")
            or result["theme"] not in ("dark", "light") or len(result["text"]) > 300
            or not re.fullmatch("#[a-fA-F0-9]{6}", result["color"])
            or any(not low <= result[k] <= high for k, (low, high) in RANGES.items())):
        raise ValueError("请检查节目类型、文字和显示参数")
    if result["mode"] != "poster":
        result["media"] = ""
    elif result["media"] not in media:
        raise ValueError("请先选择素材")
    return result


def media_type(raw):
    if not isinstance(raw, bytes) or len(raw) > 64 * 1024 * 1024:
        raise ValueError("单个素材上限 64 MiB")
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw[4:8] == b"ftyp" and raw[8:12] in (b"isom", b"iso2", b"mp41", b"mp42", b"avc1", b"M4V "):
        return "video/mp4"
    if raw.startswith(b"\x1aE\xdf\xa3") and b"webm" in raw[:128]:
        return "video/webm"
    raise ValueError("请上传 PNG、JPEG、GIF、WebP、MP4 或 WebM")


class Room:
    def __init__(self, key, name):
        self.id, self.name = key, name
        self.rev = self.refresh = 0
        self.revoke()
        self.play([DEFAULT], 0)

    def revoke(self):
        self.token = secrets.token_urlsafe(32)
        self.report = dict(last=0, width=0, height=0, ack=0, error="", ready="")

    def play(self, items, start):
        self.items, self.start = items, start
        self.pending = None
        self.frozen = None
        self.overlay = None
        self.preload = ""
        self.report["ready"] = ""
        self.index = 0
        self.rev += 1

    def tick(self, now):
        if self.pending and self.pending[1] <= now:
            self.play(*self.pending)
        if self.frozen is not None or len(self.items) == 1:
            return
        elapsed = max(0, now - self.start) % (1000 * sum(i["seconds"] for i in self.items))
        for index, entry in enumerate(self.items):
            elapsed -= 1000 * entry["seconds"]
            if elapsed < 0:
                if index != self.index:
                    self.index = index
                    self.rev += 1
                break

    @property
    def current(self):
        return self.overlay or self.items[self.index]

    def assigned(self, key):
        return key == self.preload or any(i["media"] == key for i in self.items)

    def command(self, op, now, overlay, preload):
        if op in ("blank", "notice", "pause"):
            if self.frozen is None:
                self.frozen = now
            if overlay:
                self.overlay = overlay
                self.rev += 1
        elif op == "resume" and self.frozen is not None:
            self.start += now - self.frozen
            self.frozen = None
            if self.overlay:
                self.overlay = None
                self.rev += 1
        elif op == "refresh":
            self.refresh += 1
        elif op == "cancel":
            self.pending = None
        elif op == "preload":
            self.preload = preload
            self.report["ready"] = ""

    def status(self, url, now):
        link = f"{url}/screen.html?room={self.id}#{self.token}"
        last = self.report["last"]
        return dict(id=self.id, name=self.name, link=link, online=bool(last and now - last < 8000),
                    rev=self.rev, current=self.current, items=self.items, paused=self.frozen is not None,
                    at=self.pending[1] if self.pending else 0, **self.report)


class Receiver(ThreadingHTTPServer):
    allow_reuse_address = False

    @property
    def data(self):
        return self.presentation.out


class Presentation:
    def __init__(self, out, folder):
        self.out, self.folder = out, folder / "media"
        self.lock = threading.RLock()
        self.server = None
        self.url = ""
        self.rooms = {f"room{i}": Room(f"room{i}", f"教室 {i}") for i in range(1, 4)}
        self.media = {}
        self.hosts = ["127.0.0.1"]
        try:
            self.hosts.extend(sorted(set(socket.gethostbyname_ex(socket.gethostname())[2]) - set(self.hosts)))
        except OSError:
            pass

    def start(self, host="127.0.0.1", port=0):
        if not isinstance(host, str) or type(port) is not int or not 0 <= port <= 65535:
            raise ValueError("请选择本机 IPv4 地址和有效端口")
        try:
            host = str(IPv4Address(host))
            if host == "0.0.0.0":
                raise ValueError
        except ValueError:
            raise ValueError("请输入有效的 IPv4 地址") from None
        with self.lock:
            if self.server and self.server.server_address == (host, port):
                return
            try:
                server = Receiver((host, port), partial(Teacher, directory=str(ROOT)))
            except OSError:
                raise ValueError("监听失败，请检查本机地址和端口占用") from None
            self.close()
            server.presentation = self
            self.server = server
            self.url = f"http://{host}:{server.server_port}"
            if host not in self.hosts:
                self.hosts.append(host)
            for room in self.rooms.values():
                room.report["last"] = 0
            threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True).start()

    def close(self):
        with self.lock:
            if self.server:
                self.server.shutdown()
                self.server.server_close()
                self.server = None
                self.url = ""

    def set_source(self, out, keep_programs=False):
        with self.lock:
            for room in self.rooms.values():
                room.revoke()
                if keep_programs:
                    room.play(room.items, 0)
                    room.command("blank", 0, dict(DEFAULT, mode="blank"), "")
                else:
                    room.play([dict(DEFAULT, mode="blank")], 0)
            self.out = out

    def preview(self, key):
        with self.lock:
            if not isinstance(key, str) or key not in self.media:
                raise ValueError("素材不存在")
            return (self.folder / key).read_bytes(), self.media[key]["mime"]

    def handle(self, action, data):
        with self.lock:
            now = int(time.time() * 1000)
            for room in self.rooms.values():
                room.tick(now)
            if action == "upload":
                mime = media_type(data)
                key = secrets.token_hex(12)
                self.folder.mkdir(mode=0o700, exist_ok=True)
                (self.folder / key).write_bytes(data)
                self.media[key] = dict(id=key, mime=mime, size=len(data))
            elif not isinstance(data, dict):
                raise ValueError("需要 JSON 对象")
            elif action == "listen":
                self.start(data.get("host"), data.get("port"))
            elif action == "enroll":
                name = data.get("name")
                if not isinstance(name, str) or not 1 <= len(name.strip()) <= 20:
                    raise ValueError("请输入 1 至 20 字的教室名称")
                key = f"room{len(self.rooms) + 1}"
                self.rooms[key] = Room(key, name.strip())
            elif action == "discard":
                key = data.get("media")
                if not isinstance(key, str) or key not in self.media:
                    raise ValueError("素材不存在")
                for room in self.rooms.values():
                    if room.assigned(key) or (room.pending and any(i["media"] == key for i in room.pending[0])):
                        raise ValueError(f"{room.name} 仍在使用这份素材")
                (self.folder / key).unlink()
                del self.media[key]
            elif action != "rooms":
                self.control(action, data, now)
            return dict(url=self.url, hosts=self.hosts,
                        rooms=[room.status(self.url, now) for room in self.rooms.values()],
                        media=list(self.media.values()))

    def control(self, action, data, now):
        ids = data.get("ids")
        if (not isinstance(ids, list) or not ids
                or any(not isinstance(k, str) or k not in self.rooms for k in ids)):
            raise ValueError("请选择有效的教室")
        rooms = [self.rooms[k] for k in dict.fromkeys(ids)]
        if action == "revoke":
            for room in rooms:
                room.revoke()
        elif action == "cast":
            entries = data.get("items")
            at = data.get("at", 0)
            if not isinstance(entries, list) or not 1 <= len(entries) <= 12:
                raise ValueError("请选择 1 至 12 个节目")
            if type(at) is not int or not 0 <= at <= 8640000000000000:
                raise ValueError("定时时间无效")
            items = [item(entry, self.media) for entry in entries]
            for room in rooms:
                if at > now:
                    room.pending = (items, at)
                else:
                    room.play(items, now)
        elif action == "command":
            op = data.get("op")
            overlay = None
            preload = data.get("media", "")
            if op in ("notice", "blank"):
                overlay = item(dict(mode=op, text=data.get("text", "")), self.media)
            elif op == "preload":
                if not isinstance(preload, str) or (preload and preload not in self.media):
                    raise ValueError("素材不存在")
            elif op not in ("pause", "resume", "refresh", "cancel"):
                raise ValueError("未知的投屏指令")
            for room in rooms:
                room.command(op, now, overlay, preload)
        else:
            raise ValueError("未知的投屏操作")

    def poll(self, token, data):
        with self.lock:
            key = data.get("id")
            room = self.rooms.get(key) if isinstance(key, str) else None
            if not room or not secrets.compare_digest(room.token.encode(), token):
                raise PermissionError
            report = {k: data.get(k, 0) for k in ("width", "height", "ack")}
            error, ready = data.get("error", ""), data.get("ready", "")
            if (any(type(v) is not int or not 0 <= v <= 2**31 for v in report.values())
                    or not isinstance(error, str) or not isinstance(ready, str)):
                raise ValueError("屏幕状态无效")
            now = int(time.time() * 1000)
            room.tick(now)
            room.report = dict(last=now, error=error[:300], ready=ready if ready == room.preload else "", **report)
            return dict(rev=room.rev, current=room.current, preload=room.preload, refresh=room.refresh, now=now)

    def download(self, token, key):
        with self.lock:
            for room in self.rooms.values():
                if secrets.compare_digest(room.token.encode(), token):
                    room.tick(int(time.time() * 1000))
                    if room.assigned(key):
                        return self.preview(key)
            raise PermissionError


class Teacher(Preview):
    timeout = 10

    def log_message(self, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                         "img-src 'self' blob:; media-src 'self' blob:; frame-src 'self'; frame-ancestors 'self'; "
                         "base-uri 'none'; object-src 'none'; form-action 'none'")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404)

    def send_head(self):
        path = urlsplit(self.path).path
        if not re.fullmatch(r"/(?:index\.html|board\.js|style\.css|screen\.(?:html|js|css)|assets/[\w.-]+|"
                            r"data/(?:index|contests/[\w-]+)\.json)?", path, re.ASCII):
            self.send_error(404)
            return None
        return super().send_head()

    def token(self):
        host, port = self.server.server_address
        authority = host if port == 80 else f"{host}:{port}"
        if (self.headers.get_all("Host") != [authority]
                or self.headers.get("Origin", "http://" + authority) != "http://" + authority
                or len(self.headers.get_all("X-Room", [])) != 1):
            raise PermissionError
        return self.headers["X-Room"].encode()

    def reply(self, raw, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if not self.path.startswith("/media/"):
            return super().do_GET()
        try:
            self.reply(*self.server.presentation.download(self.token(), self.path[7:]))
        except PermissionError:
            self.send_error(403)
        except (ValueError, FileNotFoundError):
            self.send_error(404)

    def do_POST(self):
        if self.path != "/room":
            return self.send_error(404)
        try:
            token = self.token()
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < size <= 8192:
                raise ValueError
            raw = self.rfile.read(size)
            data = json.loads(raw)
            if len(raw) != size or not isinstance(data, dict):
                raise ValueError
            result = self.server.presentation.poll(token, data)
        except PermissionError:
            return self.send_error(403)
        except (ValueError, RecursionError):
            return self.send_error(400)
        self.reply(json.dumps(result).encode(), "application/json")
