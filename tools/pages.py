from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def build(destination):
    destination.mkdir()
    files = (
        ("apps/scoreboard/web", "web", ("index.html", "board.js", "style.css")),
        ("apps/display", "web", ("screen.html", "screen.js", "screen.css")),
        ("assets", "assets", ("favicon.png", "acm.webp", "school.webp")),
    )
    for source, target, names in files:
        (destination / target).mkdir(exist_ok=True)
        for name in names:
            shutil.copyfile(ROOT / source / name, destination / target / name)
    subprocess.run([sys.executable, "-B", str(ROOT / "sync.py"), "--mock", "--out",
                    str(destination / "data")], check=True)
    (destination / "index.html").write_text(
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<title>CDUTETC ACM</title><a href="web/">查看演示榜单</a>'
        '<script>location.replace("web/"+location.search)</script></html>', encoding="utf8")


if __name__ == "__main__":
    build(Path("_site"))
