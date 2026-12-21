import hashlib
import json
import math
import re
import secrets
import shutil
import tempfile
import time
from contextlib import suppress
from pathlib import Path

from apps.desk.presentation import Room, item, media_type


ID = re.compile("[0-9a-f]{24}")


def metadata(key, plan):
    return dict(id=key, name=plan["name"], saved=plan["saved"],
                count=len(plan["rooms"]), media=len(plan["media"]))


def plan_name(name):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
        raise ValueError("请输入 1 至 60 字的方案名称")
    return name.strip()


def validate(plan):
    if (not isinstance(plan, dict) or set(plan) != {"name", "saved", "version", "rooms", "media", "options"}
            or type(plan["version"]) is not int or plan["version"] != 1
            or type(plan["saved"]) not in (float, int) or not 0 < plan["saved"] < 253402300800
            or not isinstance(plan["options"], dict) or not isinstance(plan["media"], dict)
            or not isinstance(plan["rooms"], list) or not plan["rooms"]):
        raise ValueError("方案格式或版本无效")
    plan_name(plan["name"])
    for key, digest in plan["media"].items():
        if not ID.fullmatch(key) or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ValueError("方案素材清单无效")
    for number, room in enumerate(plan["rooms"], 1):
        if (not isinstance(room, dict) or set(room) != {"id", "name", "items"}
                or room["id"] != f"room{number}" or not isinstance(room["name"], str)
                or not 1 <= len(room["name"].strip()) <= 20
                or not isinstance(room["items"], list) or not 1 <= len(room["items"]) <= 12):
            raise ValueError("方案教室或轮播列表无效")
        for entry in room["items"]:
            if item(entry, plan["media"]) != entry:
                raise ValueError("方案节目不完整")


def copy_media(source, target, key, digest=None):
    if not isinstance(key, str) or not ID.fullmatch(key):
        raise ValueError("素材编号无效")
    path = source / key
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("素材缺失或无效")
    raw = path.read_bytes()
    mime = media_type(raw)
    actual = hashlib.sha256(raw).hexdigest()
    if digest is not None and actual != digest:
        raise ValueError("方案素材校验失败")
    (target / key).write_bytes(raw)
    return actual, dict(id=key, size=len(raw), mime=mime)


class Plans:
    def __init__(self, root: Path):
        self.root = root.parent.parent.resolve() / root.parent.name / root.name
        self.last = 0

    def _read(self, key):
        if not isinstance(key, str) or not ID.fullmatch(key):
            raise ValueError("方案编号无效")
        path = self.root / key / "plan.json"
        try:
            if not path.is_file() or path.resolve() != path:
                raise ValueError
            plan = json.loads(path.read_text(encoding="utf-8"))
            validate(plan)
            json.dumps(plan, ensure_ascii=False, allow_nan=False).encode("utf-8")
            return plan
        except (OSError, ValueError, RuntimeError):
            raise ValueError("找不到方案、格式损坏或版本不支持") from None

    def list(self):
        entries = []
        if self.root.is_dir() and self.root.resolve() == self.root:
            for path in self.root.iterdir():
                if ID.fullmatch(path.name):
                    try:
                        entries.append(metadata(path.name, self._read(path.name)))
                    except ValueError:
                        continue
        return sorted(entries, key=lambda entry: entry["saved"], reverse=True)

    def options(self, key):
        return self._read(key)["options"]

    def save(self, name, presentation, options):
        name = plan_name(name)
        with presentation.lock:
            key = secrets.token_hex(12)
            saved = max(time.time(), math.nextafter(self.last, math.inf))
            rooms = [dict(id=r.id, name=r.name, items=r.items) for r in presentation.rooms.values()]
            plan = dict(version=1, name=name, saved=saved, rooms=rooms, options=options, media={})
            if self.root.resolve() != self.root:
                raise ValueError("方案目录无效")
            self.root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.root.mkdir(mode=0o700, exist_ok=True)
            stage = Path(tempfile.mkdtemp(prefix=".saving-", dir=self.root))
            try:
                for media_id in presentation.media:
                    plan["media"][media_id], _ = copy_media(presentation.folder, stage, media_id)
                validate(plan)
                payload = json.dumps(plan, ensure_ascii=False, allow_nan=False)
                (stage / "plan.json").write_text(payload, encoding="utf-8")
                stage.rename(self.root / key)
            except Exception:
                shutil.rmtree(stage, ignore_errors=True)
                raise
            self.last = saved
            return metadata(key, plan)

    def load(self, key, presentation, expected_options=None):
        with presentation.lock:
            plan = self._read(key)
            if expected_options is not None and (json.dumps(plan["options"], sort_keys=True)
                                                 != json.dumps(expected_options, sort_keys=True)):
                raise ValueError("方案已变更，请重新选择")
            rooms = {}
            for spec in plan["rooms"]:
                room = Room(spec["id"], spec["name"])
                if room.id in presentation.rooms:
                    room.rev = presentation.rooms[room.id].rev
                room.play(spec["items"], 0)
                room.command("blank", 0, item(dict(mode="blank"), {}), "")
                rooms[room.id] = room
            media = {}
            stage = Path(tempfile.mkdtemp(prefix="media-", dir=presentation.folder.parent))
            try:
                for media_id, digest in plan["media"].items():
                    _, media[media_id] = copy_media(self.root / key, stage, media_id, digest)
            except Exception:
                shutil.rmtree(stage, ignore_errors=True)
                raise
            previous, old_media = presentation.folder, presentation.media
            presentation.rooms, presentation.media, presentation.folder = rooms, media, stage
            for old_id in old_media:
                if isinstance(old_id, str) and ID.fullmatch(old_id):
                    with suppress(OSError):
                        (previous / old_id).unlink()
            with suppress(OSError):
                previous.rmdir()
            return plan["options"]
