import hashlib
import os
import platform
import secrets
import shutil
import subprocess
from pathlib import Path

from apps.resolver import events, results

VERIFY = Path(__file__).resolve().with_name("Verify.java")


def digest(path):
    return hashlib.sha256(path.read_bytes()).digest()


def compare_engine(folder, report):
    header, *rows = (folder / "engine.tsv").read_text(encoding="utf8").splitlines()
    steps, n = map(int, header.split("\t"))
    scores = {}
    for row in rows:
        tid, solved, millis, rank = row.split("\t")
        scores[tid] = int(solved), int(millis), rank
    records = (folder / "awards.tsv").read_text(encoding="utf8").splitlines()
    awards = {key: set(ids.split(",")) for key, ids in (row.split("\t") for row in records)}
    if awards != {a["id"]: set(a["team_ids"]) for a in report["awards"]}:
        raise ValueError("官方引擎与当前名单的获奖队伍不一致")
    teams = report["teams"]
    if set(scores) != {t["id"] for t in teams} or steps <= 0 or n != len(report["awards"]):
        raise ValueError("官方引擎读取的队伍或奖项数量不一致")
    diffs = []
    for t in teams:
        solved, millis, rank = scores[t["id"]]
        if (solved, millis) != (t["solved"], t["penalty"] * 60000):
            raise ValueError("官方引擎计分不同，请核查罚时和比赛时间")
        if rank != str(t["rank"]):
            diffs.append(dict(id=t["id"], rank=rank))
    return dict(steps=steps, differences=diffs)


def compare_reference(teams, text):
    expected = {t["id"]: (str(t["rank"]), str(t["solved"]), str(t["penalty"]), t["medal"] or "-")
                for t in teams if not t["star"]}
    submitted = {}
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.replace(",", " ").split()
        if len(fields) != 5 or fields[0] in submitted:
            raise ValueError("核准名单应为五列且队伍 ID 不重复")
        submitted[fields[0]] = tuple(fields[1:])
    return sorted(k for k in expected.keys() | submitted.keys() if expected.get(k) != submitted.get(k))


class Ceremony:
    def __init__(self, root, cfg, resolver, live):
        self.root = root
        self.cfg = cfg
        self.live = live
        self.lib = resolver.resolve() / "lib"
        self.java = shutil.which("java")
        self.presets = {}
        self.source = root / "original.ndjson"
        self.process = self.revision = self.engine = None

    def ready(self):
        return bool(self.java and all((self.lib / name).is_file() for name in
                    ("resolver.jar", "contestModel.jar", "swtLauncher.jar")))

    def awards_command(self):
        targets = {"Windows": "win32-win32-x86_64", "Linux": "gtk-linux-x86_64",
                   "Darwin": "cocoa-macosx-" + ("aarch64" if platform.machine() == "arm64" else "x86_64")}
        system = platform.system()
        swt = self.lib / ("swt-" + targets.get(system, "unsupported") + ".jar")
        if not swt.is_file():
            raise ValueError("当前系统缺少兼容的 SWT 库")
        classpath = os.pathsep.join(map(str, (swt, self.lib / "*")))
        flags = ["-XstartOnFirstThread"] if system == "Darwin" else []
        return [self.java, f"-Djava.io.tmpdir={self.root}", *flags, "-cp", classpath, "org.icpc.tools.resolver.awards.Awards"]

    def busy(self):
        return self.process is not None and self.process.poll() is None

    def prepare(self, options, raw=None):
        if self.busy():
            raise ValueError("请先退出官方工具")
        if raw is None and (not self.revision or self.revision != options.get("revision")):
            raise ValueError("批次已失效，请重新载入")
        self.engine = self.signature = None
        if raw is not None:
            self.revision = None
            self.source.write_bytes(raw)
            self.source_digest = digest(self.source)
        elif digest(self.source) != self.source_digest:
            raise ValueError("本机原始副本有变化，请重新导入")
        revision = secrets.token_hex(12)
        self.folder = self.root / revision
        self.show = self.folder / "show.ndjson"
        report = events.prepare(self.source, self.cfg, options, self.folder, self.presets if raw is not None else None)
        reference = options.get("reference", "").strip()
        report["mismatch"] = compare_reference(report["teams"], reference) if reference else None
        self.report = report
        self.revision = revision
        self.signature = digest(self.show) if not report["blocking"] else None
        report["revision"] = revision
        issues = list(report["blocking"])
        if not self.live:
            issues.append("演示模式仅供核查和彩排")
        if not report["finalized"]:
            issues.append("事件流缺少 finalized，请向主裁索取最终版本")
        if report["mismatch"]:
            issues.append("与主裁核准名单不符")
        if report["scope"] == "all" or any(t["star"] for t in report["teams"]):
            issues.append("请将参评范围改为正式队或单个正式组")
        report["issues"] = issues
        report["formal"] = not issues
        return report

    def check_batch(self, body):
        if not self.revision or self.revision != body.get("revision") or not self.signature:
            raise ValueError("批次已失效，请重新生成")
        if digest(self.show) != self.signature or digest(self.source) != self.source_digest:
            raise ValueError("本机副本有变化，请重新导入")

    def issues(self):
        issues = self.report["issues"].copy()
        if not self.engine:
            issues.append("尚未通过官方引擎校验")
        elif self.engine["differences"]:
            issues.append(f'引擎名次不一致（{len(self.engine["differences"])} 队），请主裁核对并列规则')
        return issues

    def require_final(self, body):
        if self.issues() or body.get("reviewed") is not True or body.get("confirm") != self.report["contest_id"]:
            raise ValueError("未满足正式滚榜条件，请核对比赛 ID 和校验结果")

    def download(self, body):
        self.check_batch(body)
        fmt = body.get("format")
        table = body.get("table", "official")
        if fmt not in ("csv", "xlsx"):
            raise ValueError("请选择 Excel 或 CSV")
        if body.get("edition") == "final":
            self.require_final(body)
            reasons = []
        elif body.get("edition") == "review":
            reasons = self.issues() or ["待人工核准"]
        else:
            raise ValueError("请选择核查稿或正式版")
        stars = []
        if fmt == "xlsx" or table == "stars":
            stars = events.star_results(self.source, self.cfg, self.report["scope"])
        self.check_batch(body)
        return results.render(self.report, stars, reasons, fmt, table)

    def action(self, action, body):
        if self.busy():
            raise ValueError("官方工具仍在运行")
        self.check_batch(body)
        if not self.ready():
            raise ValueError("未找到 Java 或 ICPC Tools，请检查 --resolver 参数")
        command = [self.java, f"-Djava.io.tmpdir={self.root}", "-Xmx4096m", "-cp", str(self.lib / "*")]
        options = dict(cwd=self.folder, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL)
        if action == "verify":
            self.engine = None
            (self.folder / "engine.tsv").unlink(missing_ok=True)
            result = subprocess.run(command + [str(VERIFY)], timeout=120, **options)
            if result.returncode == 3:
                raise ValueError("官方引擎校验未通过，请检查事件流完整性和题目测试点数量")
            if result.returncode or not (self.folder / "engine.tsv").is_file():
                raise ValueError("引擎校验失败，需 JDK 17+、兼容版本和完整事件流")
            if digest(self.show) != self.signature:
                raise ValueError("校验期间副本发生变化，请重新生成")
            self.engine = compare_engine(self.folder, self.report)
            return {**self.engine, "issues": self.issues()}
        if action == "awards":
            copy = self.folder / "review.ndjson"
            if not copy.exists():
                shutil.copyfile(self.show, copy)
            command = self.awards_command()
        elif action in ("rehearse", "present"):
            if not self.engine:
                raise ValueError("请先完成引擎校验")
            if action == "present":
                self.require_final(body)
            display = body.get("display", 1)
            if type(display) is not int or not 1 <= display <= 9:
                raise ValueError("显示器编号无效")
            command += ["org.icpc.tools.resolver.Resolver", str(self.show), "--display", str(display)]
            if action == "rehearse":
                command.append("--test")
        else:
            raise ValueError("未知操作")
        self.process = subprocess.Popen(command, **options)
        try:
            self.process.wait(timeout=0.6)
            raise ValueError("工具提前退出，请核查 Java、图形桌面和工具版本")
        except subprocess.TimeoutExpired:
            pass
        return {"review": str(copy)} if action == "awards" else {"started": True}
